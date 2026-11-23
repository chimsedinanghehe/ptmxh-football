"""Local, dependency-free web interface for running the pipeline safely."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import threading
import uuid
import webbrowser
from dataclasses import dataclass, field
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from football_kg.extraction.text_relations import TextRelationExtractor
from football_kg.inspection.article_inspector import inspect_wikipedia_article
from football_kg.ingestion.seed_discovery import normalize_priority_relations
from football_kg.models.entity import Entity
from football_kg.preprocessing.pipeline import read_preprocessed
from football_kg.storage.parquet_store import read_table


PROJECT_ROOT = Path(__file__).resolve().parents[3]
STATIC_ROOT = Path(__file__).resolve().parent / "static"
MAX_CRAWL_BATCH_SIZE = 1000

STEP_DEFINITIONS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    (
        "crawl",
        "Thu thập Wikipedia",
        (
            "-m",
            "football_kg.cli",
            "crawl",
            "wikipedia",
            "--resume",
            "--auto-discover",
        ),
    ),
    (
        "preprocess",
        "Tiền xử lý",
        ("-m", "football_kg.cli", "preprocess", "--input", "data/raw/wikipedia"),
    ),
    (
        "structured",
        "Trích xuất cấu trúc",
        ("-m", "football_kg.cli", "extract", "structured"),
    ),
    (
        "text",
        "Trích xuất văn bản",
        ("-m", "football_kg.cli", "extract", "text", "--rules", "config/rules"),
    ),
    (
        "infer",
        "Suy diễn thời gian",
        ("-m", "football_kg.cli", "infer", "social"),
    ),
    ("validate", "Kiểm định graph", ("-m", "football_kg.cli", "validate")),
    (
        "export",
        "Xuất CSV",
        ("-m", "football_kg.cli", "export", "graph", "--format", "csv"),
    ),
    ("analyze", "Tạo thống kê", ("-m", "football_kg.cli", "analyze", "stats")),
)

OUTPUT_LOCATIONS = {
    "raw": PROJECT_ROOT / "data" / "raw" / "wikipedia",
    "interim": PROJECT_ROOT / "data" / "interim",
    "processed": PROJECT_ROOT / "data" / "processed",
    "metrics": PROJECT_ROOT / "outputs" / "metrics",
    "plots": PROJECT_ROOT / "outputs" / "plots",
}


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _load_env(path: str | Path = ".env") -> None:
    env_path = Path(path)
    if not env_path.exists():
        return
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())


def _exists_all(root: Path, *relative_paths: str) -> bool:
    return all((root / path).exists() for path in relative_paths)


def pipeline_status(root: Path = PROJECT_ROOT) -> list[dict[str, Any]]:
    raw_pages = list((root / "data/raw/wikipedia").glob("*.json"))
    raw_pages = [path for path in raw_pages if path.name != "checkpoint.json"]
    checks = {
        "crawl": bool(raw_pages),
        "preprocess": _exists_all(root, "data/interim/pages.jsonl"),
        "structured": _exists_all(
            root,
            "data/interim/nodes.parquet",
            "data/interim/evidence.parquet",
            "data/interim/structured_candidates.parquet",
        ),
        "text": _exists_all(
            root,
            "data/interim/text_candidates.parquet",
            "data/interim/text_evidence.parquet",
        ),
        "infer": _exists_all(root, "data/interim/inferred_candidates.parquet"),
        "validate": _exists_all(
            root,
            "data/processed/nodes.parquet",
            "data/processed/edges.parquet",
            "data/processed/evidence.parquet",
            "data/processed/candidates.parquet",
        ),
        "export": _exists_all(
            root,
            "data/processed/nodes.csv",
            "data/processed/edges.csv",
            "data/processed/evidence.csv",
        ),
        "analyze": _exists_all(
            root,
            "outputs/metrics/graph_summary.json",
            "outputs/metrics/relation_summary.csv",
        ),
    }
    batch = load_json_file(root / "outputs/metrics/crawl_batch.json")
    if batch.get("status") in {"crawling", "awaiting_processing"}:
        for key in checks.keys() - {"crawl"}:
            checks[key] = False
    result = []
    for key, label, _ in STEP_DEFINITIONS:
        result.append({"key": key, "label": label, "done": checks[key]})
    return result


def build_commands(
    mode: str,
    limit: int = 3,
    step: str | None = None,
    root: Path = PROJECT_ROOT,
    priority_relations: list[str] | None = None,
) -> list[dict[str, Any]]:
    if not 1 <= limit <= MAX_CRAWL_BATCH_SIZE:
        raise ValueError(f"Giới hạn crawl phải từ 1 đến {MAX_CRAWL_BATCH_SIZE}")
    try:
        selected_relations = normalize_priority_relations(priority_relations)
    except ValueError as exc:
        raise ValueError(str(exc)) from exc
    definitions = list(STEP_DEFINITIONS)
    if mode == "crawl":
        definitions = definitions[:1]
    elif mode in {"process", "reprocess"}:
        if not (root / "data/raw/wikipedia/checkpoint.json").exists():
            raise ValueError("Chưa có snapshot để xử lý; hãy crawl dữ liệu trước")
        definitions = definitions[1:]
    elif mode == "step":
        definitions = [item for item in definitions if item[0] == step]
        if not definitions:
            raise ValueError("Bước pipeline không hợp lệ")
    elif mode == "remaining":
        states = {item["key"]: item["done"] for item in pipeline_status(root)}
        if not all(states.values()):
            first_pending = next(
                (index for index, item in enumerate(definitions) if not states[item[0]]),
                len(definitions),
            )
            definitions = definitions[first_pending:]
        # When the previous pipeline is complete, "remaining" means discover the next
        # incremental batch and rebuild downstream artifacts over the cumulative snapshot.
    elif mode != "full":
        raise ValueError("Chế độ chạy không hợp lệ")

    commands: list[dict[str, Any]] = []
    for key, label, arguments in definitions:
        args = list(arguments)
        if key == "crawl":
            if mode == "full":
                args[args.index("--resume")] = "--no-resume"
            for relation in selected_relations:
                args.extend(["--priority-relation", relation])
            args.extend(["--limit", str(limit)])
        commands.append(
            {
                "key": key,
                "label": label,
                "command": [sys.executable, *args],
            }
        )
    return commands


def build_neo4j_import_commands(root: Path = PROJECT_ROOT) -> list[dict[str, Any]]:
    required = (
        "data/processed/nodes.parquet",
        "data/processed/edges.parquet",
        "data/processed/evidence.parquet",
    )
    missing = [path for path in required if not (root / path).exists()]
    if missing:
        raise ValueError("Chưa có graph đã xử lý. Hãy chạy pipeline trước khi import Neo4j")
    return [
        {
            "key": "snapshot",
            "label": "Tạo accepted snapshot",
            "command": [
                sys.executable,
                "-m",
                "football_kg.cli",
                "snapshot",
                "build",
            ],
        },
        {
            "key": "analytics",
            "label": "Tính analytics batch",
            "command": [
                sys.executable,
                "-m",
                "football_kg.cli",
                "analyze",
                "batch",
            ],
        },
        {
            "key": "neo4j",
            "label": "Đồng bộ snapshot vào Neo4j",
            "command": [
                sys.executable,
                "-m",
                "football_kg.cli",
                "neo4j",
                "sync",
                "--batch-size",
                "500",
                "--replace",
            ],
        }
    ]


def load_json_file(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def dashboard_summary(root: Path = PROJECT_ROOT) -> dict[str, Any]:
    crawl = load_json_file(root / "outputs/metrics/crawl_summary.json")
    graph = load_json_file(root / "outputs/metrics/graph_summary.json")
    batch = load_json_file(root / "outputs/metrics/crawl_batch.json")
    growth = load_json_file(root / "outputs/metrics/batch_relation_growth.json")
    growth_is_current = growth.get("batch_id") == batch.get("batch_id")
    return {
        "crawl": {
            "requested": crawl.get("requested", 0),
            "succeeded": crawl.get("succeeded", 0),
            "failed": crawl.get("failed", 0),
            "cache_hits": crawl.get("cache_hits", 0),
            "active_files": crawl.get("active_files", 0),
            "seeds": crawl.get("seeds", {}),
        },
        "graph": {
            "nodes": graph.get("total_nodes"),
            "edges": graph.get("total_edges"),
            "relation_types": graph.get("populated_relation_types"),
        },
        "batch": {
            "status": batch.get("status"),
            "new_pages": batch.get("new_pages", 0),
            "new_relations": growth.get("new_relations") if growth_is_current else None,
            "removed_relations": growth.get("removed_relations") if growth_is_current else None,
            "net_change": growth.get("net_change") if growth_is_current else None,
        },
    }


def discovered_pages(root: Path = PROJECT_ROOT) -> list[dict[str, Any]]:
    raw_dir = root / "data/raw/wikipedia"
    checkpoint = load_json_file(raw_dir / "checkpoint.json")
    rows: list[dict[str, Any]] = []
    for filename in checkpoint.get("files", []):
        page = load_json_file(raw_dir / str(filename))
        if not page:
            continue
        rows.append(
            {
                "title": page.get("title", filename),
                "page_id": page.get("page_id"),
                "revision_id": page.get("revision_id"),
                "retrieved_at": page.get("retrieved_at"),
            }
        )
    if not rows:
        rows = [{"title": title} for title in checkpoint.get("completed", [])]
    return sorted(rows, key=lambda row: str(row["title"]).casefold())


def list_outputs(root: Path = PROJECT_ROOT) -> list[dict[str, Any]]:
    locations = {
        "Dữ liệu thô": root / "data/raw/wikipedia",
        "Dữ liệu trung gian": root / "data/interim",
        "Graph đã kiểm định": root / "data/processed",
        "Thống kê": root / "outputs/metrics",
        "Biểu đồ": root / "outputs/plots",
    }
    allowed_suffixes = {".json", ".jsonl", ".csv", ".parquet", ".png", ".svg"}
    rows: list[dict[str, Any]] = []
    for group, directory in locations.items():
        if not directory.exists():
            continue
        for path in directory.rglob("*"):
            if not path.is_file() or path.suffix.lower() not in allowed_suffixes:
                continue
            stat = path.stat()
            rows.append(
                {
                    "group": group,
                    "name": path.name,
                    "path": str(path.relative_to(root)).replace("\\", "/"),
                    "size": stat.st_size,
                    "modified": datetime.fromtimestamp(stat.st_mtime).isoformat(timespec="seconds"),
                }
            )
    return sorted(rows, key=lambda row: row["modified"], reverse=True)[:40]


@dataclass
class PipelineJob:
    job_id: str
    commands: list[dict[str, Any]]
    state: str = "queued"
    current_step: str | None = None
    current_label: str | None = None
    started_at: str | None = None
    ended_at: str | None = None
    completed_steps: list[str] = field(default_factory=list)
    logs: list[str] = field(default_factory=list)
    error: str | None = None
    stop_requested: bool = False
    process: subprocess.Popen[str] | None = field(default=None, repr=False)

    def public(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "state": self.state,
            "current_step": self.current_step,
            "current_label": self.current_label,
            "started_at": self.started_at,
            "ended_at": self.ended_at,
            "completed_steps": list(self.completed_steps),
            "logs": self.logs[-800:],
            "error": self.error,
        }


class JobManager:
    def __init__(self, root: Path = PROJECT_ROOT) -> None:
        self.root = root
        self.lock = threading.Lock()
        self.current: PipelineJob | None = None

    def start(self, commands: list[dict[str, Any]]) -> PipelineJob:
        if not commands:
            raise ValueError("Tất cả bước đã hoàn thành")
        with self.lock:
            if self.current and self.current.state in {"queued", "running"}:
                raise RuntimeError("Pipeline khác đang chạy")
            job = PipelineJob(job_id=str(uuid.uuid4()), commands=commands)
            self.current = job
        threading.Thread(target=self._run, args=(job,), daemon=True).start()
        return job

    def stop(self) -> bool:
        with self.lock:
            job = self.current
            if not job or job.state not in {"queued", "running"}:
                return False
            job.stop_requested = True
            process = job.process
        if process and process.poll() is None:
            process.terminate()
        return True

    def status(self) -> dict[str, Any] | None:
        with self.lock:
            return self.current.public() if self.current else None

    def _append(self, job: PipelineJob, line: str) -> None:
        with self.lock:
            job.logs.append(line.rstrip())
            if len(job.logs) > 1200:
                del job.logs[:200]

    def _run(self, job: PipelineJob) -> None:
        with self.lock:
            job.state = "running"
            job.started_at = utc_now()
        for item in job.commands:
            if job.stop_requested:
                break
            with self.lock:
                job.current_step = item["key"]
                job.current_label = item["label"]
            self._append(job, f"\n[{item['label']}] Bắt đầu")
            flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
            try:
                process = subprocess.Popen(
                    item["command"],
                    cwd=self.root,
                    env={**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"},
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    bufsize=1,
                    creationflags=flags,
                )
                with self.lock:
                    job.process = process
                assert process.stdout is not None
                for line in process.stdout:
                    self._append(job, line)
                return_code = process.wait()
            except OSError as exc:
                return_code = -1
                self._append(job, f"Không thể khởi chạy: {exc}")
            finally:
                with self.lock:
                    job.process = None
            if job.stop_requested:
                break
            if return_code != 0:
                with self.lock:
                    job.state = "failed"
                    job.error = f"{item['label']} thất bại với mã {return_code}"
                    job.ended_at = utc_now()
                self._append(job, f"[{item['label']}] Thất bại")
                return
            with self.lock:
                job.completed_steps.append(item["key"])
            self._append(job, f"[{item['label']}] Hoàn thành")

        with self.lock:
            job.state = "stopped" if job.stop_requested else "succeeded"
            job.current_step = None
            job.current_label = None
            job.ended_at = utc_now()
        self._append(job, "Pipeline đã dừng" if job.stop_requested else "Pipeline hoàn thành")


JOB_MANAGER = JobManager()


def open_output_location(key: str) -> None:
    path = OUTPUT_LOCATIONS.get(key)
    if not path:
        raise ValueError("Thư mục không hợp lệ")
    path.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        os.startfile(path)  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path)])


class PipelineHandler(BaseHTTPRequestHandler):
    server_version = "FootballKGLocalUI/0.1"

    def log_message(self, format: str, *args: object) -> None:
        return

    def _json(self, payload: object, status: int = HTTPStatus.OK) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        if length < 1 or length > 16_384:
            raise ValueError("Request không hợp lệ")
        value = json.loads(self.rfile.read(length).decode("utf-8"))
        if not isinstance(value, dict):
            raise ValueError("JSON phải là object")
        return value

    def _serve_static(self, name: str, content_type: str) -> None:
        path = STATIC_ROOT / name
        if not path.exists():
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        body = path.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path == "/":
            self._serve_static("index.html", "text/html; charset=utf-8")
        elif path == "/inspect":
            self._serve_static("inspector.html", "text/html; charset=utf-8")
        elif path == "/extract":
            self._serve_static("extractor.html", "text/html; charset=utf-8")
        elif path == "/app.css":
            self._serve_static("app.css", "text/css; charset=utf-8")
        elif path == "/app.js":
            self._serve_static("app.js", "text/javascript; charset=utf-8")
        elif path == "/inspector.css":
            self._serve_static("inspector.css", "text/css; charset=utf-8")
        elif path == "/inspector.js":
            self._serve_static("inspector.js", "text/javascript; charset=utf-8")
        elif path == "/extractor.css":
            self._serve_static("extractor.css", "text/css; charset=utf-8")
        elif path == "/extractor.js":
            self._serve_static("extractor.js", "text/javascript; charset=utf-8")
        elif path == "/api/status":
            self._json(
                {
                    "steps": pipeline_status(),
                    "summary": dashboard_summary(),
                    "discovered_pages": discovered_pages(),
                    "job": JOB_MANAGER.status(),
                    "outputs": list_outputs(),
                }
            )
        elif path == "/api/job":
            self._json({"job": JOB_MANAGER.status()})
        else:
            self.send_error(HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        try:
            payload = self._read_json()
            if path == "/api/run":
                raw_priority_relations = payload.get("priority_relations", [])
                if not isinstance(raw_priority_relations, list) or not all(
                    isinstance(item, str) for item in raw_priority_relations
                ):
                    raise ValueError("priority_relations phải là danh sách chuỗi")
                commands = build_commands(
                    mode=str(payload.get("mode", "remaining")),
                    limit=int(payload.get("limit", 3)),
                    step=str(payload.get("step")) if payload.get("step") else None,
                    priority_relations=raw_priority_relations,
                )
                job = JOB_MANAGER.start(commands)
                self._json({"job": job.public()}, HTTPStatus.ACCEPTED)
            elif path == "/api/inspect/wikipedia":
                result = inspect_wikipedia_article(
                    str(payload.get("url", "")),
                    force_refresh=bool(payload.get("force_refresh", False)),
                )
                self._json({"result": result})
            elif path == "/api/inspect/text-extraction":
                limit = int(payload.get("limit", 3))
                if not 1 <= limit <= 5:
                    raise ValueError("Batch phải có từ 1 đến 5 trang")
                pages_path = PROJECT_ROOT / "data/interim/pages.jsonl"
                nodes_path = PROJECT_ROOT / "data/interim/nodes.parquet"
                if not pages_path.exists() or not nodes_path.exists():
                    raise ValueError("Cần chạy preprocess và extract structured trước")

                pages = read_preprocessed(pages_path)[:limit]
                extractor = TextRelationExtractor(
                    read_table(nodes_path, Entity),
                    rules_dir=PROJECT_ROOT / "config/rules",
                )
                paragraphs = [
                    (str(paragraph), page, section)
                    for page in pages
                    for section in page.get("sections", [])
                    for paragraph in section.get("paragraphs", [])
                ]
                relations = []
                evidence = []
                sentence_count = 0
                docs = extractor.nlp.pipe(
                    (paragraph for paragraph, _, _ in paragraphs),
                    batch_size=64,
                )
                for doc, (_, page, section) in zip(docs, paragraphs, strict=True):
                    for sentence in doc.sents:
                        sentence_count += 1
                        found, items = extractor.extract(
                            sentence,
                            str(page.get("url")),
                            str(page.get("page_id")),
                            str(page.get("revision_id")),
                            str(section.get("heading")),
                            "wikipedia",
                            str(page.get("title")),
                            page.get("career", {}),
                        )
                        relations.extend(found)
                        evidence.extend(items)
                self._json(
                    {
                        "result": {
                            "pages": [str(page.get("title")) for page in pages],
                            "paragraphs": len(paragraphs),
                            "sentences": sentence_count,
                            "relations": [item.model_dump(mode="json") for item in relations],
                            "evidence": [item.model_dump(mode="json") for item in evidence],
                        }
                    }
                )
            elif path == "/api/neo4j/import":
                job = JOB_MANAGER.start(build_neo4j_import_commands())
                self._json({"job": job.public()}, HTTPStatus.ACCEPTED)
            elif path == "/api/neo4j/open":
                webbrowser.open("http://localhost:7474")
                self._json({"opened": True})
            elif path == "/api/stop":
                stopped = JOB_MANAGER.stop()
                self._json({"stopped": stopped})
            elif path == "/api/open":
                open_output_location(str(payload.get("location", "")))
                self._json({"opened": True})
            else:
                self.send_error(HTTPStatus.NOT_FOUND)
        except (TypeError, ValueError, RuntimeError, json.JSONDecodeError) as exc:
            self._json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
        except OSError as exc:
            self._json({"error": f"Không thể mở thư mục: {exc}"}, HTTPStatus.INTERNAL_SERVER_ERROR)


def main() -> None:
    parser = argparse.ArgumentParser(description="Football KG local pipeline interface")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--open", action="store_true", dest="open_browser")
    args = parser.parse_args()
    _load_env()
    if args.host not in {"127.0.0.1", "localhost"}:
        raise SystemExit("Giao diện chỉ được phép chạy trên localhost")
    server = ThreadingHTTPServer((args.host, args.port), PipelineHandler)
    base_url = f"http://{args.host}:{args.port}"
    url = base_url
    print(f"Football KG Pipeline Console đang chạy tại {url}")
    print("Đóng cửa sổ này hoặc nhấn Ctrl+C để dừng giao diện.")
    if args.open_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
