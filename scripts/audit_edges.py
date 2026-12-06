from __future__ import annotations

import argparse
import csv
import json
import os
import re
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT_DIR = PROJECT_ROOT / "outputs" / "audit"

RELATION_DEFINITIONS = """
1. PLAYED_FOR (Person[player] -> Club): Person played for Club as a footballer (senior/youth/loan/regular).
2. MANAGED_CLUB (Person[coach] -> Club): Person served as head coach / manager of Club.
3. LOANED_TO (Person[player] -> Club): Person was loaned to Club (must be a loan move, not a permanent transfer or trial).
4. TRANSFERRED_TO (Person[player] -> Club): Person transferred to, signed for, or joined Club (phrases like "signed for Club" or "joined Club" are valid TRANSFERRED_TO unless explicitly described as a loan, trial, youth move, rumor, or rejected bid).
5. TEAMMATE_OF (Person[player] <-> Person[player], context_club): Two players played for the SAME Club during overlapping time (year ranges [s1, e1] and [s2, e2] overlap whenever max(s1, s2) <= min(e1, e2), e.g., 2015-2020 and 2016-2017 overlap; 2012-2015 and 2015 overlap).
6. COACHED_PLAYER (Person[coach] -> Person[player], context_club): Coach managed Club while Player played for that SAME Club during overlapping time (max(s1, s2) <= min(e1, e2)).
7. ASSISTANT_TO (Person[coach] -> Person[coach]): First coach worked as assistant coach under second coach.
8. TACTICALLY_INFLUENCED_BY (Person[coach] -> Person[coach]): First coach was tactically/philosophically influenced by second coach (not merely played under or faced as opponent).
9. REPRESENTED_BY (Person[player/coach] -> Person[agent]): Player/coach is represented by football agent.
10. BROKERED_TRANSFER (Person[agent] -> Person[player]): Agent brokered/negotiated a transfer for Player.
11. CONFLICTED_WITH (Person[player/coach] <-> Person[player/coach]): Documented personal/professional conflict/dispute between the two people (not normal on-pitch rivalry or match competition).
12. LEFT_CLUB_DUE_TO_CONFLICT (Person[player/coach] -> Club): Person left Club specifically because of a conflict/dispute.
""".strip()

ERROR_CATEGORIES = (
    "none",
    "reversed_direction",
    "wrong_entity",
    "false_positive_context",
    "role_mismatch",
    "temporal_mismatch",
    "insufficient_evidence",
    "other",
)

SYSTEM_PROMPT = f"""You are an expert Football Knowledge Graph Semantic Auditor.
Your job is to independently verify whether each candidate edge is semantically supported by its evidence (and underlying base records for inferred edges).

Relation semantics in this Knowledge Graph:
{RELATION_DEFINITIONS}

Verdict rules:
- "Correct": Evidence (or base_records for inferred edges) supports the exact relation type, direction (source -> target), entities, roles, and time/overlap. Note: for infobox/squad-table edges with valid structured metadata + matching career/squad table evidence, mark "Correct" unless the text contradicts it; if the evidence is ONLY a generic header with no club/time confirmation, mark "Uncertain" (never "Incorrect").
- "Incorrect": Evidence actively contradicts the edge or shows a clear semantic extraction error, such as:
  * reversed_direction: source and target are swapped (e.g. A -> B should be B -> A).
  * wrong_entity: matched entity/club does not match the subject/object in the sentence (e.g., sentence says loaned to Yeovil, edge says Tranmere Rovers).
  * false_positive_context: sentence is a rumor, rejected offer, contract expiration without joining, match commentary, or unrelated event misclassified as a relation.
  * role_mismatch: e.g. player treated as manager or vice versa, loan vs permanent move mismatch, youth/reserve team only when edge claims senior first-team club without evidence.
  * temporal_mismatch: inferred TEAMMATE_OF / COACHED_PLAYER where base_records have strictly disjoint years/seasons at the context club (e.g. 2010-2013 vs 2015-2018), or a base record itself is invalid.
- "Uncertain": Evidence is ambiguous, truncated, only a generic table header (e.g., "Career table for ..."), or lacks enough context (even with section/source_url) to confirm or deny. NEVER use "Incorrect" solely because evidence is brief or missing details; use "Uncertain" with error_category "insufficient_evidence".

Allowed error_category values: {", ".join(ERROR_CATEGORIES)}.
If verdict is "Correct", error_category MUST be "none".
If verdict is "Uncertain", error_category should usually be "insufficient_evidence".

Output MUST be a valid JSON object with a single key "results", containing an array with ONE entry per input edge_id:
{{
  "results": [
    {{
      "edge_id": "<exact edge_id>",
      "verdict": "Correct" | "Incorrect" | "Uncertain",
      "error_category": "<one of allowed categories>",
      "reason": "<concise 1-2 sentence explanation citing the evidence>"
    }}
  ]
}}
Return EVERY edge_id provided in the input. Do not omit or invent edge_ids."""

CSV_FIELDS = [
    "batch_id",
    "edge_id",
    "relation_type",
    "method",
    "rule_ids",
    "source_id",
    "source_name",
    "target_id",
    "target_name",
    "context_club_id",
    "context_club_name",
    "start_year",
    "end_year",
    "seasons",
    "verdict",
    "error_category",
    "reason",
]

# Approximate per-1M token pricing (USD) for cost estimation
MODEL_PRICING_USD: dict[str, tuple[float, float]] = {
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4.1-nano": (0.10, 0.40),
    "gpt-4.1-mini": (0.40, 1.60),
    "gpt-5-nano": (0.05, 0.40),
    "gemini-2.5-flash-lite": (0.10, 0.40),
    "gemini-2.5-flash": (0.30, 2.50),
    "google/gemma-3-4b-it": (0.04, 0.05),
    "oc/mimo-v2.6-flash-free": (0.0, 0.0),
}


def load_env(path: Path = PROJECT_ROOT / ".env") -> None:
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())


def resolve_snapshot_dir(snapshot_arg: str | None) -> Path:
    snapshots_root = PROJECT_ROOT / "data" / "snapshots"
    if snapshot_arg:
        candidate = Path(snapshot_arg)
        if candidate.is_dir():
            return candidate
        named = snapshots_root / snapshot_arg
        if named.is_dir():
            return named
        raise FileNotFoundError(f"Snapshot directory not found: {snapshot_arg}")
    latest_file = snapshots_root / "latest.json"
    if not latest_file.is_file():
        raise FileNotFoundError(f"Missing {latest_file}")
    latest = json.loads(latest_file.read_text(encoding="utf-8"))
    return snapshots_root / latest["snapshot_id"]


def _as_list(value: Any) -> list[str]:
    if value is None:
        return []
    if hasattr(value, "tolist"):
        value = value.tolist()
    if isinstance(value, (list, tuple, set)):
        return [str(item) for item in value if item is not None and str(item) != ""]
    return [str(value)] if str(value) != "" else []


def _clean_year(value: Any) -> int | None:
    if value is None or pd.isna(value):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _truncate(text: str, limit: int = 450) -> str:
    cleaned = " ".join(text.split())
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: limit - 3] + "..."


class AuditData:
    def __init__(self, snapshot_dir: Path) -> None:
        self.snapshot_dir = snapshot_dir
        self.snapshot_id = snapshot_dir.name
        nodes_df = pd.read_parquet(snapshot_dir / "nodes.parquet")
        edges_df = pd.read_parquet(snapshot_dir / "edges.parquet")
        ev_df = pd.read_parquet(snapshot_dir / "evidence.parquet")

        self.nodes: dict[str, dict[str, Any]] = {}
        for row in nodes_df.to_dict("records"):
            self.nodes[row["entity_id"]] = {
                "entity_id": row["entity_id"],
                "name": row.get("name", row["entity_id"]),
                "entity_type": str(row.get("entity_type", "")),
                "roles": _as_list(row.get("roles")),
            }

        self.evidence: dict[str, dict[str, Any]] = {}
        for row in ev_df.to_dict("records"):
            ev_id = row.get("evidence_id")
            if ev_id:
                self.evidence[str(ev_id)] = {
                    "sentence": str(row.get("sentence") or ""),
                    "section": str(row.get("section") or ""),
                    "source_url": str(row.get("source_url") or ""),
                }

        edges_df = edges_df.sort_values("edge_id", kind="mergesort").reset_index(drop=True)
        self.edges: list[dict[str, Any]] = edges_df.to_dict("records")

        self.base_index: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
        for edge in self.edges:
            rel = str(edge["relation_type"])
            if rel in {"PLAYED_FOR", "LOANED_TO", "MANAGED_CLUB"}:
                self.base_index[(edge["source_id"], edge["target_id"])].append(edge)

    def _evidence_items(self, refs: list[str], max_items: int = 3) -> list[dict[str, str]]:
        items: list[dict[str, str]] = []
        seen_sentences: set[str] = set()
        for ref in refs:
            ev = self.evidence.get(ref)
            if not ev:
                continue
            sentence = _truncate(ev["sentence"])
            if sentence in seen_sentences:
                continue
            seen_sentences.add(sentence)
            page_title = ev["source_url"].rsplit("/", 1)[-1].replace("_", " ") if ev["source_url"] else ""
            items.append(
                {
                    "section": ev["section"],
                    "page": page_title,
                    "sentence": sentence,
                }
            )
            if len(items) >= max_items:
                break
        return items

    def _base_records(
        self, person_id: str, club_id: str, allowed_relations: set[str]
    ) -> list[dict[str, Any]]:
        records: list[dict[str, Any]] = []
        for edge in self.base_index.get((person_id, club_id), []):
            rel = str(edge["relation_type"])
            if rel not in allowed_relations:
                continue
            records.append(
                {
                    "relation": rel,
                    "method": edge.get("method"),
                    "start_year": _clean_year(edge.get("start_year")),
                    "end_year": _clean_year(edge.get("end_year")),
                    "seasons": _as_list(edge.get("seasons")),
                    "evidence": self._evidence_items(_as_list(edge.get("evidence_refs")), max_items=2),
                }
            )
        return records[:3]

    def build_packet(self, edge: dict[str, Any]) -> dict[str, Any]:
        src_id = edge["source_id"]
        tgt_id = edge["target_id"]
        ctx_club_id = edge.get("context_club_id")
        if pd.isna(ctx_club_id):
            ctx_club_id = None
        src = self.nodes.get(src_id, {"name": src_id, "entity_type": "?", "roles": []})
        tgt = self.nodes.get(tgt_id, {"name": tgt_id, "entity_type": "?", "roles": []})
        rel = str(edge["relation_type"])

        packet: dict[str, Any] = {
            "edge_id": edge["edge_id"],
            "relation_type": rel,
            "source": f"{src['name']} ({src['entity_type']}; roles={','.join(src['roles']) or 'none'})",
            "target": f"{tgt['name']} ({tgt['entity_type']}; roles={','.join(tgt['roles']) or 'none'})",
            "method": edge.get("method"),
            "rule_ids": _as_list(edge.get("rule_ids")),
            "start_year": _clean_year(edge.get("start_year")),
            "end_year": _clean_year(edge.get("end_year")),
            "seasons": _as_list(edge.get("seasons")),
            "evidence": self._evidence_items(_as_list(edge.get("evidence_refs")), max_items=3),
        }
        if ctx_club_id:
            club = self.nodes.get(ctx_club_id, {"name": ctx_club_id})
            packet["context_club"] = club["name"]
            if edge.get("method") == "temporal_inference":
                if rel == "TEAMMATE_OF":
                    packet["base_records"] = {
                        src["name"]: self._base_records(src_id, ctx_club_id, {"PLAYED_FOR", "LOANED_TO"}),
                        tgt["name"]: self._base_records(tgt_id, ctx_club_id, {"PLAYED_FOR", "LOANED_TO"}),
                    }
                elif rel == "COACHED_PLAYER":
                    packet["base_records"] = {
                        f"coach:{src['name']}": self._base_records(src_id, ctx_club_id, {"MANAGED_CLUB"}),
                        f"player:{tgt['name']}": self._base_records(tgt_id, ctx_club_id, {"PLAYED_FOR", "LOANED_TO"}),
                    }
        return packet


class LLMClient:
    def __init__(self, provider: str, model: str) -> None:
        self.provider = provider.casefold()
        self.model = model
        self._openai_client: Any = None
        self._google_client: Any = None

        if self.provider == "google":
            from google import genai

            api_key = os.getenv("GEMINI_API_KEY", "").strip()
            if not api_key:
                raise RuntimeError("GEMINI_API_KEY is empty in environment / .env")
            self._google_client = genai.Client(api_key=api_key)
        else:
            from openai import OpenAI

            if self.provider == "openai":
                api_key = (
                    os.getenv("OPENAI_API_KEY", "").strip()
                    or os.getenv("OPEN_AI_KEY", "").strip()
                )
                base_url = os.getenv("OPENAI_BASE_URL", "").strip() or None
            elif self.provider == "openrouter":
                api_key = os.getenv("OPENROUTER_API_KEY", "").strip()
                base_url = os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1").strip()
            elif self.provider == "9router":
                api_key = os.getenv("NINE_ROUTER_API_KEY", "").strip() or "9router"
                base_url = os.getenv("NINE_ROUTER_BASE_URL", "http://localhost:20128/v1").strip()
            elif self.provider == "ollama":
                api_key = "ollama"
                base_url = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434/v1").strip()
            else:
                raise ValueError(f"Unsupported provider: {provider}")

            if not api_key:
                raise RuntimeError(f"API key for provider '{self.provider}' is empty in .env")
            kwargs: dict[str, Any] = {"api_key": api_key, "timeout": 90.0, "max_retries": 2}
            if base_url:
                kwargs["base_url"] = base_url.rstrip("/")
            self._openai_client = OpenAI(**kwargs)

    def evaluate(self, packets: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int, int]:
        user_content = (
            "Audit each edge below independently against its evidence (and base_records if inferred). "
            f"Return JSON with exactly {len(packets)} items in 'results'.\n\n"
            + json.dumps(packets, ensure_ascii=False)
        )
        if self.provider == "google":
            from google.genai import types

            resp = self._google_client.models.generate_content(
                model=self.model,
                contents=user_content,
                config=types.GenerateContentConfig(
                    system_instruction=SYSTEM_PROMPT,
                    temperature=0.0,
                    response_mime_type="application/json",
                ),
            )
            raw_text = resp.text or "{}"
            usage = getattr(resp, "usage_metadata", None)
            in_tok = int(getattr(usage, "prompt_token_count", 0) or 0)
            out_tok = int(getattr(usage, "candidates_token_count", 0) or 0)
        else:
            kwargs: dict[str, Any] = {
                "model": self.model,
                "messages": [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": user_content},
                ],
                "temperature": 0.0,
            }
            if self.provider in {"openai", "openrouter"}:
                kwargs["response_format"] = {"type": "json_object"}
            resp = self._openai_client.chat.completions.create(**kwargs)
            raw_text = resp.choices[0].message.content or "{}"
            usage = getattr(resp, "usage", None)
            in_tok = int(getattr(usage, "prompt_tokens", 0) or 0)
            out_tok = int(getattr(usage, "completion_tokens", 0) or 0)

        parsed = _parse_json_results(raw_text)
        return parsed, in_tok, out_tok


def _parse_json_results(raw_text: str) -> list[dict[str, Any]]:
    text = raw_text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    data = json.loads(text)
    if isinstance(data, dict) and isinstance(data.get("results"), list):
        return data["results"]
    if isinstance(data, list):
        return data
    raise ValueError("LLM response JSON does not contain a 'results' list")


def _normalize_verdict(value: Any) -> str:
    text = str(value or "").strip().casefold()
    if text == "correct":
        return "Correct"
    if text == "incorrect":
        return "Incorrect"
    return "Uncertain"


def _normalize_category(value: Any, verdict: str) -> str:
    if verdict == "Correct":
        return "none"
    text = str(value or "").strip().casefold()
    if text in ERROR_CATEGORIES and text != "none":
        return text
    if verdict == "Uncertain":
        return "insufficient_evidence"
    return "other"


def evaluate_chunk_with_fallback(
    client: LLMClient, packets: list[dict[str, Any]], max_retries: int = 3
) -> tuple[dict[str, dict[str, str]], int, int]:
    total_in = 0
    total_out = 0
    results_by_id: dict[str, dict[str, str]] = {}

    last_exc: Exception | None = None
    for attempt in range(max_retries):
        try:
            items, in_tok, out_tok = client.evaluate(packets)
            total_in += in_tok
            total_out += out_tok
            for item in items:
                eid = str(item.get("edge_id") or "")
                if not eid:
                    continue
                verdict = _normalize_verdict(item.get("verdict"))
                results_by_id[eid] = {
                    "verdict": verdict,
                    "error_category": _normalize_category(item.get("error_category"), verdict),
                    "reason": " ".join(str(item.get("reason") or "").split()),
                }
            break
        except Exception as exc:
            last_exc = exc
            time.sleep(1.5 * (2**attempt))

    missing = [p for p in packets if p["edge_id"] not in results_by_id]
    if missing:
        if len(packets) == 1 and last_exc is not None:
            raise last_exc
        for packet in missing:
            for attempt in range(max_retries):
                try:
                    items, in_tok, out_tok = client.evaluate([packet])
                    total_in += in_tok
                    total_out += out_tok
                    if items:
                        verdict = _normalize_verdict(items[0].get("verdict"))
                        results_by_id[packet["edge_id"]] = {
                            "verdict": verdict,
                            "error_category": _normalize_category(items[0].get("error_category"), verdict),
                            "reason": " ".join(str(items[0].get("reason") or "").split()),
                        }
                        break
                except Exception as exc:
                    last_exc = exc
                    time.sleep(1.5 * (2**attempt))
            if packet["edge_id"] not in results_by_id:
                raise RuntimeError(
                    f"Failed to audit edge {packet['edge_id']} after fallback: {last_exc}"
                )

    return results_by_id, total_in, total_out


def load_existing_results(csv_path: Path) -> list[dict[str, str]]:
    if not csv_path.is_file():
        return []
    rows: list[dict[str, str]] = []
    seen: set[str] = set()
    with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            eid = row.get("edge_id", "")
            if eid and eid not in seen:
                seen.add(eid)
                rows.append(row)
    return rows


def append_batch_csv(csv_path: Path, rows: list[dict[str, Any]]) -> None:
    write_header = not csv_path.is_file() or csv_path.stat().st_size == 0
    with csv_path.open("a", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS)
        if write_header:
            writer.writeheader()
        writer.writerows(rows)
        handle.flush()


def estimate_cost_usd(model: str, in_tokens: int, out_tokens: int) -> float | None:
    for key, (in_rate, out_rate) in MODEL_PRICING_USD.items():
        if key in model.casefold():
            return round((in_tokens / 1_000_000) * in_rate + (out_tokens / 1_000_000) * out_rate, 6)
    return None


def write_progress(
    progress_path: Path,
    *,
    snapshot_id: str,
    provider: str,
    model: str,
    total_edges: int,
    rows: list[dict[str, Any]],
    last_batch_id: int,
    in_tokens: int,
    out_tokens: int,
) -> None:
    verdict_counts = Counter(r["verdict"] for r in rows)
    payload = {
        "snapshot_id": snapshot_id,
        "provider": provider,
        "model": model,
        "total_edges": total_edges,
        "processed_edges": len(rows),
        "remaining_edges": total_edges - len(rows),
        "completion_pct": round(100.0 * len(rows) / total_edges, 2) if total_edges else 100.0,
        "last_batch_id": last_batch_id,
        "verdict_counts": dict(sorted(verdict_counts.items())),
        "token_usage": {
            "input_tokens": in_tokens,
            "output_tokens": out_tokens,
            "total_tokens": in_tokens + out_tokens,
        },
        "estimated_cost_usd": estimate_cost_usd(model, in_tokens, out_tokens),
        "updated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
    }
    progress_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")


def write_filtered_and_report(output_dir: Path, total_edges: int, snapshot_id: str) -> None:
    all_rows = load_existing_results(output_dir / "edge_audit_results.csv")
    incorrect_rows = [r for r in all_rows if r["verdict"] == "Incorrect"]
    uncertain_rows = [r for r in all_rows if r["verdict"] == "Uncertain"]

    for fname, subset in (
        ("incorrect_edges.csv", incorrect_rows),
        ("uncertain_edges.csv", uncertain_rows),
    ):
        with (output_dir / fname).open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS)
            writer.writeheader()
            writer.writerows(subset)

    verdicts = Counter(r["verdict"] for r in all_rows)
    categories = Counter(r["error_category"] for r in incorrect_rows)
    by_rel: dict[str, Counter[str]] = defaultdict(Counter)
    by_method: dict[str, Counter[str]] = defaultdict(Counter)
    by_rule: dict[str, Counter[str]] = defaultdict(Counter)

    for r in all_rows:
        v = r["verdict"]
        by_rel[r["relation_type"]][v] += 1
        by_method[r["method"]][v] += 1
        rules = [x for x in (r.get("rule_ids") or "").split("|") if x]
        if not rules:
            rules = ["(no_rule_id)"]
        for rule_id in rules:
            by_rule[rule_id][v] += 1

    progress_file = output_dir / "audit_progress.json"
    progress = json.loads(progress_file.read_text(encoding="utf-8")) if progress_file.is_file() else {}

    lines = [
        f"# Football KG Semantic Audit Report ({snapshot_id})",
        "",
        f"- **Audited edges**: {len(all_rows)} / {total_edges}",
        f"- **Provider / Model**: `{progress.get('provider', '?')}` / `{progress.get('model', '?')}`",
        f"- **Correct**: {verdicts.get('Correct', 0)} ({100*verdicts.get('Correct', 0)/max(1, len(all_rows)):.2f}%)",
        f"- **Incorrect**: {verdicts.get('Incorrect', 0)} ({100*verdicts.get('Incorrect', 0)/max(1, len(all_rows)):.2f}%)",
        f"- **Uncertain**: {verdicts.get('Uncertain', 0)} ({100*verdicts.get('Uncertain', 0)/max(1, len(all_rows)):.2f}%)",
        f"- **Estimated Cost (USD)**: {progress.get('estimated_cost_usd')}",
        "",
        "## 1. Error Categories (Incorrect Edges)",
        "| Category | Count |",
        "| :--- | ---: |",
    ]
    for cat, cnt in categories.most_common():
        lines.append(f"| `{cat}` | {cnt} |")

    lines.extend(["", "## 2. Breakdown by Relation Type", "| Relation | Total | Correct | Incorrect | Uncertain | Error % |", "| :--- | ---: | ---: | ---: | ---: | ---: |"])
    for rel, cnt in sorted(by_rel.items(), key=lambda x: -sum(x[1].values())):
        tot = sum(cnt.values())
        inc = cnt.get("Incorrect", 0)
        lines.append(f"| `{rel}` | {tot} | {cnt.get('Correct', 0)} | {inc} | {cnt.get('Uncertain', 0)} | {100*inc/tot:.2f}% |")

    lines.extend(["", "## 3. Breakdown by Extraction Method", "| Method | Total | Correct | Incorrect | Uncertain | Error % |", "| :--- | ---: | ---: | ---: | ---: | ---: |"])
    for method, cnt in sorted(by_method.items(), key=lambda x: -sum(x[1].values())):
        tot = sum(cnt.values())
        inc = cnt.get("Incorrect", 0)
        lines.append(f"| `{method}` | {tot} | {cnt.get('Correct', 0)} | {inc} | {cnt.get('Uncertain', 0)} | {100*inc/tot:.2f}% |")

    lines.extend(["", "## 4. Rule Impact (by rule_id)", "| Rule ID | Total | Incorrect | Uncertain | Error % |", "| :--- | ---: | ---: | ---: | ---: |"])
    for rule_id, cnt in sorted(by_rule.items(), key=lambda x: (-x[1].get("Incorrect", 0), -sum(x[1].values()))):
        tot = sum(cnt.values())
        inc = cnt.get("Incorrect", 0)
        lines.append(f"| `{rule_id}` | {tot} | {inc} | {cnt.get('Uncertain', 0)} | {100*inc/tot:.2f}% |")

    if incorrect_rows:
        lines.extend(["", "## 5. Sample Incorrect Edges (Top 15)"])
        for r in incorrect_rows[:15]:
            lines.append(
                f"- `{r['relation_type']}` **{r['source_name']} -> {r['target_name']}** "
                f"(`{r['method']}`, rules=`{r['rule_ids']}`, cat=`{r['error_category']}`): {r['reason']}"
            )

    (output_dir / "audit_report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    load_env()
    parser = argparse.ArgumentParser(description="Full semantic audit for Football KG edges.")
    parser.add_argument("--snapshot", default=None, help="Snapshot ID or path (default: latest.json)")
    parser.add_argument("--provider", default=os.getenv("LLM_PROVIDER", "openai"))
    parser.add_argument("--model", default=None)
    parser.add_argument("--batch-size", type=int, default=100)
    parser.add_argument("--llm-chunk-size", type=int, default=20)
    parser.add_argument("--concurrency", type=int, default=3)
    parser.add_argument("--max-batches", type=int, default=None)
    parser.add_argument("--output-dir", default=str(DEFAULT_OUTPUT_DIR))
    parser.add_argument("--report-only", action="store_true")
    args = parser.parse_args()

    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    snapshot_dir = resolve_snapshot_dir(args.snapshot)
    data = AuditData(snapshot_dir)

    if args.report_only:
        write_filtered_and_report(output_dir, len(data.edges), data.snapshot_id)
        print(f"Report regenerated in {output_dir}")
        return

    provider = args.provider.casefold()
    default_models = {
        "openai": os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
        "google": os.getenv("GEMINI_MODEL", "gemini-2.5-flash-lite"),
        "openrouter": os.getenv("OPENROUTER_MODEL", "google/gemma-3-4b-it"),
        "9router": os.getenv("NINE_ROUTER_MODEL", "oc/mimo-v2.6-flash-free"),
        "ollama": os.getenv("OLLAMA_MODEL", "qwen2.5:7b"),
    }
    model = args.model or default_models.get(provider) or os.getenv("LLM_MODEL", "gpt-4o-mini")

    csv_path = output_dir / "edge_audit_results.csv"
    progress_path = output_dir / "audit_progress.json"
    existing_rows = load_existing_results(csv_path)
    processed_ids = {r["edge_id"] for r in existing_rows}

    prev_progress = (
        json.loads(progress_path.read_text(encoding="utf-8")) if progress_path.is_file() else {}
    )
    total_in = int(prev_progress.get("token_usage", {}).get("input_tokens", 0))
    total_out = int(prev_progress.get("token_usage", {}).get("output_tokens", 0))
    last_batch_id = int(prev_progress.get("last_batch_id", 0))

    pending_edges = [e for e in data.edges if e["edge_id"] not in processed_ids]
    print(
        f"Snapshot={data.snapshot_id} | Total={len(data.edges)} | Done={len(processed_ids)} | "
        f"Pending={len(pending_edges)} | Provider={provider} | Model={model}"
    )
    if not pending_edges:
        write_filtered_and_report(output_dir, len(data.edges), data.snapshot_id)
        print("All edges already audited. Report updated.")
        return

    client = LLMClient(provider, model)
    batches = [
        pending_edges[i : i + args.batch_size]
        for i in range(0, len(pending_edges), args.batch_size)
    ]
    if args.max_batches is not None:
        batches = batches[: args.max_batches]

    all_rows = list(existing_rows)
    for offset, batch in enumerate(batches, start=1):
        batch_id = last_batch_id + offset
        t0 = time.time()
        packets = [data.build_packet(edge) for edge in batch]
        chunks = [
            packets[i : i + args.llm_chunk_size]
            for i in range(0, len(packets), args.llm_chunk_size)
        ]

        batch_verdicts: dict[str, dict[str, str]] = {}
        with ThreadPoolExecutor(max_workers=max(1, args.concurrency)) as pool:
            futures = [pool.submit(evaluate_chunk_with_fallback, client, chunk) for chunk in chunks]
            for future in as_completed(futures):
                chunk_res, in_tok, out_tok = future.result()
                batch_verdicts.update(chunk_res)
                total_in += in_tok
                total_out += out_tok

        batch_rows: list[dict[str, Any]] = []
        for edge in batch:
            eid = edge["edge_id"]
            res = batch_verdicts[eid]
            src_name = data.nodes.get(edge["source_id"], {}).get("name", edge["source_id"])
            tgt_name = data.nodes.get(edge["target_id"], {}).get("name", edge["target_id"])
            ctx_id = edge.get("context_club_id")
            if pd.isna(ctx_id):
                ctx_id = ""
            ctx_name = data.nodes.get(ctx_id, {}).get("name", "") if ctx_id else ""
            batch_rows.append(
                {
                    "batch_id": batch_id,
                    "edge_id": eid,
                    "relation_type": str(edge["relation_type"]),
                    "method": str(edge.get("method") or ""),
                    "rule_ids": "|".join(_as_list(edge.get("rule_ids"))),
                    "source_id": edge["source_id"],
                    "source_name": src_name,
                    "target_id": edge["target_id"],
                    "target_name": tgt_name,
                    "context_club_id": ctx_id or "",
                    "context_club_name": ctx_name,
                    "start_year": _clean_year(edge.get("start_year")) or "",
                    "end_year": _clean_year(edge.get("end_year")) or "",
                    "seasons": "|".join(_as_list(edge.get("seasons"))),
                    "verdict": res["verdict"],
                    "error_category": res["error_category"],
                    "reason": res["reason"],
                }
            )

        append_batch_csv(csv_path, batch_rows)
        all_rows.extend(batch_rows)
        write_progress(
            progress_path,
            snapshot_id=data.snapshot_id,
            provider=provider,
            model=model,
            total_edges=len(data.edges),
            rows=all_rows,
            last_batch_id=batch_id,
            in_tokens=total_in,
            out_tokens=total_out,
        )
        counts = Counter(r["verdict"] for r in batch_rows)
        elapsed = time.time() - t0
        cost = estimate_cost_usd(model, total_in, total_out)
        print(
            f"[Batch {batch_id}] +{len(batch_rows)} edges in {elapsed:.1f}s | "
            f"C={counts['Correct']} I={counts['Incorrect']} U={counts['Uncertain']} | "
            f"Total={len(all_rows)}/{len(data.edges)} | Cost~=${cost}"
        )

    write_filtered_and_report(output_dir, len(data.edges), data.snapshot_id)
    print(f"Done. Outputs written to {output_dir}")


if __name__ == "__main__":
    main()
