"""Đo tầng hiểu câu hỏi của chatbot trên config/eval/paraphrase_cases.yaml.

Mỗi câu chạy qua ChatService.plan() (fast path + planner LLM có ép schema + retry) và được
chấm theo nhãn gold. Số liệu của planner legacy (nhánh R/L/P cũ) nằm ở các báo cáo đã lưu
trong .audit/eval_understanding/ trước khi planner legacy bị xóa.

Output LLM được cache theo (provider, model, prompt, input, schema): chạy lại sau khi sửa
binding không gọi lại model. Cần Neo4j (để dựng index thực thể) và provider trong .env.

    python scripts/eval_understanding.py [--cases config/eval/holdout_cases.yaml] [--out holdout]
                                         [--limit N] [--cached-only] [--offline]

--offline dựng index thực thể từ data/snapshots/<snapshot>/*.parquet thay vì Neo4j
(chỉ dùng được cùng --cached-only; lập kế hoạch không cần truy vấn đồ thị).
"""

from __future__ import annotations

import argparse
import collections
import hashlib
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
os.chdir(ROOT)

import yaml  # noqa: E402

import football_kg.api  # noqa: E402,F401  (nạp api trước: football_kg.chat import vòng qua api)
from football_kg.api.schemas import ChatRequest, ChatStateEntity, ChatTurn  # noqa: E402
from football_kg.chat.planner import next_state  # noqa: E402
from football_kg.chat import messages  # noqa: E402
from football_kg.chat.club_teammates import asks_for_shared_club  # noqa: E402
from football_kg.chat.entity_resolution import contains_phrase, normalize  # noqa: E402
from football_kg.chat.handlers import HANDLERS  # noqa: E402
from football_kg.chat.entity_resolution import EntityNameIndex  # noqa: E402
from football_kg.chat.neo4j_repository import Neo4jChatRepository, RetrievedEntity, _entity_summary  # noqa: E402
from football_kg.chat.service import ChatProviderError, ChatService  # noqa: E402
from football_kg.chat.question_plan import QuestionPlan  # noqa: E402
from football_kg.storage.neo4j_client import driver_from_env  # noqa: E402
from football_kg.storage.neo4j_queries import Neo4jQueryService  # noqa: E402

CASES = ROOT / "config/eval/paraphrase_cases.yaml"
OUT = ROOT / ".audit/eval_understanding"
CASE_GOLD_KEYS = ("metric", "entity_type", "limit", "descending", "exact_degree")
FIELDS = ("years", "country", "limit", "excluded", "seasons", "compare_tenures", "metric",
          "entity_type", "descending", "exact_degree", "wants_list", "time_question",
          "needs_clarification", "count", "turn", "relation", "node_type")
# Heuristic retrieval dùng để chọn đường đi khi plan không mang semantic_intent (retrieval.py).
PATH_TERMS = ("duong di", "duong lien ket", "lien he")


def load_env(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        key, sep, value = line.partition("=")
        if sep and key.strip() and not key.lstrip().startswith("#"):
            os.environ.setdefault(key.strip(), value.strip())


def load_cases(path: Path = CASES) -> tuple[str, list[dict[str, Any]]]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    cases = []
    for meaning in data["meanings"]:
        for number, case in enumerate(meaning["cases"]):
            gold = {
                **meaning.get("gold", {}),
                **{key: case[key] for key in CASE_GOLD_KEYS if key in case},
                **case.get("gold", {}),
            }
            if "entities" in case:
                gold["entities"] = case["entities"]
            cases.append({
                "id": f"{meaning['id']}#{number}", "meaning": meaning["id"], "style": case["style"],
                "q": case["q"], "history": case.get("history", []), "gold": gold,
                "review": case.get("review"),
            })
    return data["snapshot"], cases


class LlmCache:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.entries: dict[str, dict[str, Any]] = {}
        if path.exists():
            for line in path.read_text(encoding="utf-8").splitlines():
                entry = json.loads(line)
                self.entries[entry["key"]] = entry

    def call(self, service: ChatService, generate, instructions: str, user_input: str,
             max_tokens: int, schema: dict | None, cached_only: bool) -> dict[str, Any] | None:
        """Output đã cache nếu có; không thì gọi model và ghi lại (kể cả lỗi)."""
        key = hashlib.sha256(json.dumps(
            [service.provider, service.model, instructions, user_input, schema],
            ensure_ascii=False, sort_keys=True,
        ).encode()).hexdigest()
        if key in self.entries or cached_only:
            entry = self.entries.get(key)
            return entry and {**entry, "cached": True}
        started = time.perf_counter()
        try:
            raw, error = generate(instructions, user_input, max_tokens, schema=schema), None
        except Exception as exc:  # noqa: BLE001
            raw, error = None, f"{type(exc).__name__}: {exc}"
        entry = {"key": key, "model": service.model, "raw": raw, "error": error,
                 "seconds": round(time.perf_counter() - started, 2)}
        self._store(entry)
        return {**entry, "cached": False}

    def _store(self, entry: dict[str, Any]) -> None:
        self.entries[entry["key"]] = entry
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")


class Scorer:
    def __init__(self, settings, index) -> None:
        self.settings = settings
        self.index = index
        self.relations = {
            name: frozenset(intent.relation_types)
            for name, intent in settings.relation_intents.items()
        }

    def relation_intents(self, types: set[str]) -> set[str]:
        covered = [name for name, rels in self.relations.items() if rels <= types]
        intents = {name for name in covered if not any(self.relations[name] < self.relations[o] for o in covered)}
        if intents:
            return intents
        wider = sorted((name for name, rels in self.relations.items() if types <= rels),
                       key=lambda name: len(self.relations[name]))
        return {wider[0]} if wider else {f"relations:{'+'.join(sorted(types))}"}

    def plan_intents(self, plan: QuestionPlan, question: str) -> set[str]:
        if plan.clarification:
            kinds = {choice.entity_type for choice in plan.clarification.choices}
            return {"ambiguous_club" if kinds == {"Club"} else "ambiguous_person"}
        note = plan.response_note
        by_note = {
            messages.NOT_STORED: "unknown",
            messages.ASK_WHICH_PERSON: "ambiguous_person",
            messages.ASK_WHICH_CLUB: "ambiguous_club",
            messages.NO_MATCH_STATISTICS: "match_statistics",
            messages.UNSUPPORTED_REQUEST: "unknown",
            messages.GREETING: "unknown",
            messages.NO_OPINIONS: "unknown",
            messages.OFF_TOPIC: "unknown",
        }
        if note in by_note:
            return {by_note[note]}
        if plan.metric_comparison:
            return {"compare_metric"}
        if plan.metric_clarification == "metric":
            return {"metric_unspecified"}
        if plan.metric_clarification == "list":
            return {"reverse_ranking"}
        if plan.metric_query or plan.metric_clarification == "scope":
            reverse = plan.semantic_intent == "reverse_ranking" or bool(
                plan.metric_query and plan.metric_query.displayed_ids
            )
            return {"reverse_ranking" if reverse else "metric_ranking"}
        if plan.snapshot_date_requested:
            return {"snapshot_date"}
        if plan.profile_facts:
            return {"profile"}
        if plan.teammate_counts:
            return {"teammate_count"}
        if plan.find:
            return {"find"}
        if plan.aggregate:
            if "TEAMMATE_OF" in plan.aggregate.edge_types:
                return {"teammate_count"}
            return {"aggregate"}
        if plan.semantic_intent in {"path", "relationship", "shared_club"}:
            return {plan.semantic_intent}
        intents: set[str] = set()
        if plan.relation_types:
            intents |= self.relation_intents(set(plan.relation_types))
        intents |= {f"analytics:{category}" for category in plan.analytics_categories}
        if intents:
            return intents
        if len(plan.entities) >= 2:
            if asks_for_shared_club(question):
                return {"shared_club"}
            normalized = normalize(question)
            return {"path" if any(contains_phrase(normalized, t) for t in PATH_TERMS) else "relationship"}
        if len(plan.entities) == 1:
            return {"relationship"}
        return {"unknown"}

    def from_plan(self, plan: QuestionPlan, question: str, turn: str | None = None) -> dict[str, Any]:
        route = next(handler.name for handler in HANDLERS if handler.matches(plan))
        excluded = sorted(self.index.by_id[i].summary.name for i in plan.excluded_ids if i in self.index.by_id)
        scope, query, aggregate = plan.scope, plan.metric_query, plan.aggregate
        names = {e.summary.name for e in plan.entities}
        if plan.find:
            names |= {target for *_, target in plan.find.conditions}
        return {
            "route": route,
            "turn": turn,
            "count": bool(plan.teammate_counts or plan.count_relation),
            "relation": aggregate.relation if aggregate else None,
            "node_type": aggregate.node_type if aggregate else None,
            "intents": sorted(self.plan_intents(plan, question)),
            "entities": sorted(names - set(excluded)),
            "years": list(scope.years) if scope and scope.years else None,
            "country": None,  # không hỗ trợ lọc theo quốc gia (dữ liệu CLB không có quốc gia)
            "limit": (scope.result_limit if scope else None) or (query.limit if query else None)
                     or (aggregate.limit if aggregate else None),
            "excluded": excluded,
            "seasons": list(plan.seasons),
            "compare_tenures": plan.compare_tenures,
            "metric": query.metric if query else plan.metric_comparison,
            "entity_type": query.entity_type if query else None,
            "descending": query.descending if query else (aggregate.descending if aggregate else None),
            "exact_degree": query.exact_degree if query else None,
            "wants_list": plan.wants_list,
            "time_question": bool(scope and scope.time_question),
            "needs_clarification": route == "clarification",
        }

def grade(gold: dict[str, Any], pred: dict[str, Any] | None) -> dict[str, Any]:
    if pred is None:
        return {"ok": False, "intent_ok": False, "entities_ok": False, "fields": {}}
    wanted = set(gold.get("intents") or [gold.get("intent")])
    intent_ok = set(pred["intents"]) == wanted
    unresolved = gold.get("unresolved", [])
    found = set(pred["entities"])
    entities_ok = True
    if wanted <= {"unknown", "match_statistics"}:
        pass  # câu bị từ chối không dùng thực thể nên không chấm phần nhận diện tên
    elif unresolved:
        # Tên không tồn tại: chỉ đòi không gán nhầm; dừng lại hỏi trước khi resolve hết là đúng.
        entities_ok = found <= set(gold.get("entities", []))
    elif "entities" in gold:
        entities_ok = found == set(gold["entities"])
    fields = {}
    for name in FIELDS:
        if name not in gold:
            continue
        expected, actual = gold[name], pred.get(name)
        if name == "years":
            fields[name] = list(expected) == list(actual or [])
        elif isinstance(expected, list):
            fields[name] = sorted(map(str, expected)) == sorted(map(str, actual or []))
        else:
            fields[name] = expected == actual
    return {"ok": intent_ok and entities_ok, "intent_ok": intent_ok, "entities_ok": entities_ok, "fields": fields}


def offline_repo(snapshot: str) -> Any:
    """Index thực thể dựng từ file snapshot, cùng trường như Neo4jQueryService.entity_catalog."""
    import pandas as pd
    from types import SimpleNamespace

    folder = ROOT / "data/snapshots" / snapshot
    nodes = pd.read_parquet(folder / "nodes.parquet")
    metrics = pd.read_parquet(folder / "node_metrics.parquet")[
        ["entity_id", "pagerank", "degree", "core_number", "community_id", "community_size"]
    ]
    merged = nodes.merge(metrics, on="entity_id", how="left").astype(object)
    rows = [
        {key: (value.tolist() if hasattr(value, "tolist") else None if pd.isna(value) else value)
         if not isinstance(value, (list, str)) else value for key, value in row.items()}
        for row in merged.to_dict("records")
    ]
    index = EntityNameIndex([RetrievedEntity(summary=_entity_summary(row), metrics=row) for row in rows])
    return SimpleNamespace(entity_name_index=index, snapshot_id=snapshot)


def with_states(service: ChatService, repo: Any, history: list[ChatTurn]) -> list[ChatTurn]:
    """Gắn state lên từng lượt assistant như frontend mới: chạy planner trên lượt user trước nó
    và thực thi các truy vấn tất định (không gọi writer) để biết danh sách kết quả đã hiện.

    App thật chỉ ghi vào state.results những thực thể đã hiện trong câu trả lời; lịch sử trong
    case là chữ viết tay, nên chỉ giữ các dòng kết quả có tên xuất hiện trong chữ đó."""
    out: list[ChatTurn] = []
    for turn in history:
        if turn.role == "assistant" and out and out[-1].role == "user":
            earlier = out[:-1]
            planned = service.plan(ChatRequest(message=out[-1].content, history=earlier), repo, earlier)
            plan, rows = planned.plan, []
            if plan.metric_query:
                rows = repo.metric_results(plan.metric_query)[:plan.metric_query.limit]
            elif plan.aggregate:
                rows = repo.relation_totals(plan.aggregate)
            elif plan.find:
                rows = repo.entities_matching_all(plan.find)
            shown = normalize(turn.content)
            results = [
                ChatStateEntity(entity_id=str(row["entity_id"]), name=row["name"])
                for row in rows if contains_phrase(shown, normalize(row["name"]))
            ][:20]
            turn = turn.model_copy(update={"state": next_state(planned, results)})
        out.append(turn)
    return out


def run(limit: int | None, cached_only: bool, offline: bool = False, cases_path: Path = CASES,
        out: Path = OUT, with_state: bool = False, ids: set[str] | None = None) -> list[dict[str, Any]]:
    load_env(ROOT / ".env")
    snapshot, cases = load_cases(cases_path)
    cases = [case for case in cases if ids is None or case["id"] in ids]
    service = ChatService()
    settings = service.settings
    repo = offline_repo(snapshot) if offline else Neo4jChatRepository(
        Neo4jQueryService(driver_from_env()), expected_snapshot_id=snapshot, require_snapshot_match=True,
    )
    index = repo.entity_name_index
    scorer = Scorer(settings.retrieval, index)
    out.mkdir(parents=True, exist_ok=True)
    cache = LlmCache(OUT / "llm_cache.jsonl")  # dùng chung một cache cho mọi bộ câu hỏi

    real_generate = service._generate
    history_limit = settings.generation.history_limit
    results = []
    selected = cases[:limit] if limit else cases
    for number, case in enumerate(selected, 1):
        history = [ChatTurn(**turn) for turn in case["history"]][-history_limit:]
        calls: list[dict[str, Any]] = []

        def planner_generate(instructions: str, text: str, max_tokens: int, schema=None) -> str:
            entry = cache.call(service, real_generate, instructions, text, max_tokens, schema, cached_only)
            calls.append(entry or {"raw": None, "error": "not-cached", "seconds": 0, "cached": True})
            if entry is None or entry["raw"] is None:
                raise ChatProviderError((entry or {}).get("error") or "not-cached")
            return entry["raw"]

        service._generate = planner_generate
        try:
            n_history = with_states(service, repo, history) if with_state else history
            planned = service.plan(ChatRequest(message=case["q"], history=n_history), repo, n_history)
            pred = scorer.from_plan(planned.plan, case["q"], planned.output.turn if planned.output else None)
            source = "fast-path" if planned.attempts == 0 else (
                f"planner attempt {planned.attempts}" if planned.output else f"planner failed: {planned.error}")
        except Exception as exc:  # noqa: BLE001 — crash của planner là một kết quả
            pred, source = None, f"crash: {type(exc).__name__}: {str(exc)[:160]}"

        result = {
            **case,
            "N": pred, "N_source": source,
            "N_raw": [call.get("raw") for call in calls],
            "N_calls": len(calls), "N_seconds": round(sum(call.get("seconds") or 0 for call in calls), 2),
            "grade": {"N": grade(case["gold"], pred)},
        }
        results.append(result)
        print(f"[{number}/{len(selected)}] {'✓' if result['grade']['N']['ok'] else '✗'} "
              f"{case['id']}: {case['q'][:60]}", flush=True)
    service._generate = real_generate
    return results


def pct(ok: int, total: int) -> str:
    return f"{ok}/{total} ({100 * ok / total:.0f}%)" if total else "—"


def report(results: list[dict[str, Any]], model: str) -> str:
    lines = [f"# Eval tầng hiểu câu hỏi — {len(results)} câu, model `{model}`", ""]
    trusted = [r for r in results if not r["review"]]

    def accuracy(rows: list[dict[str, Any]]) -> str:
        return pct(sum(r["grade"]["N"]["ok"] for r in rows), len(rows))

    lines += ["## Độ chính xác (intent + entity)", "", "| Tập | Đúng |", "|---|---|"]
    for label, subset in (
        ("Tất cả", results),
        ("Nhãn đã chắc (bỏ review)", trusted),
        ("Bỏ review và nickname", [r for r in trusted if r["style"] != "nickname"]),
    ):
        lines.append(f"| {label} | {accuracy(subset)} |")

    lines += ["", "## Theo kiểu diễn đạt (nhãn đã chắc)", "", "| style | n | Đúng |", "|---|---|---|"]
    by_style = collections.defaultdict(list)
    for r in trusted:
        by_style[r["style"]].append(r)
    for style, rows in sorted(by_style.items(), key=lambda item: -len(item[1])):
        lines.append(f"| {style} | {len(rows)} | {accuracy(rows)} |")

    lines += ["", "## Trường điều kiện (chỉ câu có trường đó trong gold, nhãn đã chắc)", "",
              "| trường | Đúng |", "|---|---|"]
    for name in FIELDS:
        scored = [r["grade"]["N"]["fields"][name] for r in trusted if name in r["grade"]["N"]["fields"]]
        if scored:
            lines.append(f"| {name} | {pct(sum(scored), len(scored))} |")

    sources = collections.Counter(r["N_source"].split(":")[0] for r in results)
    calls = [r["N_calls"] for r in results]
    seconds = sorted(r["N_seconds"] for r in results if r["N_calls"])
    lines += ["", "## Nguồn plan, số lần gọi LLM, thời gian", ""]
    lines += [f"- {source}: {count}" for source, count in sources.most_common()]
    if seconds:
        lines.append(f"- Gọi planner: tổng {sum(calls)} lần cho {len(results)} câu "
                     f"(trung bình {sum(calls) / len(results):.2f}); thời gian planner p50 "
                     f"{seconds[len(seconds) // 2]:.1f}s, p95 {seconds[int(len(seconds) * .95)]:.1f}s "
                     "(chỉ đúng khi không đọc từ cache).")

    wrong = [r for r in trusted if not r["grade"]["N"]["ok"]]
    lines += ["", f"## Câu sai, nhãn đã chắc ({len(wrong)})", ""]
    for r in wrong:
        gold = r["gold"].get("intents") or r["gold"].get("intent")
        pred = r["N"] and (r["N"]["intents"], r["N"]["entities"])
        lines.append(f"- `{r['id']}` **{r['q']}** — gold `{gold}` {r['gold'].get('entities', '')}")
        lines.append(f"  - N: `{pred}` · nguồn: {r['N_source']} · raw: `{(r['N_raw'] or [''])[-1]!s:.220}`")
    return "\n".join(lines) + "\n"


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--limit", type=int, help="chỉ chạy N câu đầu")
    parser.add_argument("--cached-only", action="store_true", help="không gọi LLM, chỉ dùng cache")
    parser.add_argument("--offline", action="store_true", help="dựng index từ parquet của snapshot, không cần Neo4j")
    parser.add_argument("--cases", type=Path, default=CASES, help="file câu hỏi (mặc định bộ dev)")
    parser.add_argument("--ids", type=Path, help="chỉ chạy các case id liệt kê trong file (mỗi dòng một id)")
    parser.add_argument("--with-state", action="store_true",
                        help="nhánh N: gắn state lên history như frontend mới (cần Neo4j)")
    parser.add_argument("--out", default="", help="thư mục con trong .audit/eval_understanding cho kết quả")
    args = parser.parse_args()
    if args.offline and not args.cached_only:
        parser.error("--offline chỉ dùng cùng --cached-only")
    out = OUT / args.out if args.out else OUT
    ids = set(args.ids.read_text(encoding="utf-8").split()) if args.ids else None
    results = run(args.limit, args.cached_only, args.offline, args.cases, out, args.with_state, ids)
    model = f"{os.getenv('LLM_PROVIDER', '?')}/{os.getenv('LLM_MODEL', '?')}"
    (out / "results.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in results), encoding="utf-8",
    )
    text = report(results, str(model))
    (out / "report.md").write_text(text, encoding="utf-8")
    print(f"\nĐã ghi {out / 'report.md'} và results.jsonl")


if __name__ == "__main__":
    main()
