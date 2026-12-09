"""Đo tầng hiểu câu hỏi của chatbot trên tests/eval/paraphrase_cases.yaml.

Mỗi câu chạy qua bốn nhánh và được chấm theo cùng một nhãn gold:
  R  rule-only  understand_question()
  L  LLM thô    output classifier (SemanticClassification), chưa qua luật hậu kiểm
  P  hybrid     ChatService.plan() thật (planner legacy), dùng lại đúng output LLM của nhánh L
  N  LLM-first  ChatService.plan_llm_first(): fast-path + planner có ép schema + retry

Output LLM được cache theo (provider, model, prompt, input): chạy lại sau khi sửa rule
không gọi lại model. Cần Neo4j (để dựng index thực thể) và provider trong .env.

    python scripts/eval_understanding.py [--cases tests/eval/holdout_cases.yaml] [--out holdout]
                                         [--limit N] [--cached-only] [--offline]

--offline dựng index thực thể từ data/snapshots/<snapshot>/*.parquet thay vì Neo4j
(chỉ dùng được cùng --cached-only vì nhánh P không cần truy vấn đồ thị).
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
import football_kg.chat.service as service_module  # noqa: E402
from football_kg.api.schemas import ChatRequest, ChatStateEntity, ChatTurn  # noqa: E402
from football_kg.chat.planner import next_state  # noqa: E402
from football_kg.chat import messages  # noqa: E402
from football_kg.chat.club_teammates import asks_for_shared_club  # noqa: E402
from football_kg.chat.entity_resolution import contains_phrase, normalize  # noqa: E402
from football_kg.chat.handlers import HANDLERS  # noqa: E402
from football_kg.chat.entity_resolution import EntityNameIndex  # noqa: E402
from football_kg.chat.neo4j_repository import Neo4jChatRepository, RetrievedEntity, _entity_summary  # noqa: E402
from football_kg.chat.query_spec import RELATION_EDGES  # noqa: E402
from football_kg.chat.relation_scope import COUNTRY_CUES  # noqa: E402
from football_kg.chat.service import ChatProviderError, ChatService  # noqa: E402
from football_kg.chat.understanding import (  # noqa: E402
    QuestionPlan,
    SemanticClassification,
    classifier_input,
    parse_classification,
    understand_question,
)
from football_kg.storage.neo4j_client import driver_from_env  # noqa: E402
from football_kg.storage.neo4j_queries import Neo4jQueryService  # noqa: E402

CASES = ROOT / "tests/eval/paraphrase_cases.yaml"
OUT = ROOT / ".audit/eval_understanding"
CASE_GOLD_KEYS = ("metric", "entity_type", "limit", "descending", "exact_degree")
FIELDS = ("years", "country", "limit", "excluded", "seasons", "compare_tenures", "metric",
          "entity_type", "descending", "exact_degree", "detail", "wants_list", "time_question",
          "needs_clarification", "count", "turn", "relation", "node_type")
BRANCHES = "RLPN"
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

    def get(self, service: ChatService, generate, user_input: str, cached_only: bool) -> dict[str, Any] | None:
        key = hashlib.sha256(json.dumps(
            [service.provider, service.model, service.classifier_prompt, user_input],
            ensure_ascii=False,
        ).encode()).hexdigest()
        if key in self.entries or cached_only:
            return self.entries.get(key)
        started = time.perf_counter()
        try:
            raw, error = generate(service.classifier_prompt, user_input, 256), None
        except Exception as exc:  # noqa: BLE001 — lỗi provider là một kết quả cần ghi lại
            raw, error = None, f"{type(exc).__name__}: {exc}"
        entry = {"key": key, "model": service.model, "raw": raw, "error": error,
                 "seconds": round(time.perf_counter() - started, 2)}
        self._store(entry)
        return entry

    def call(self, service: ChatService, generate, instructions: str, user_input: str,
             max_tokens: int, schema: dict | None, cached_only: bool) -> dict[str, Any] | None:
        """Như get(), cho planner: khóa gồm cả prompt và schema."""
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

    def resolve(self, raw: str) -> str:
        mention = normalize(raw)
        found = (
            self.index.exact_names(mention, self.settings.entity_aliases, allow_fragments=True)
            or self.index.close_names(mention)
        )
        if len(found) == 1:
            return found[0].summary.name
        if not found:
            return f"MISSING:{raw}"
        return "AMBIGUOUS:" + "|".join([raw, *(item.summary.name for item in found)])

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
        if plan.teammate_counts:
            return {"teammate_count"}
        if plan.find:
            return {"find"}
        if plan.aggregate:
            if "TEAMMATE_OF" in plan.aggregate.edge_types:
                return {"teammate_count"}
            if plan.aggregate.entity_ids:  # "X có bao nhiêu ...": chấm như intent quan hệ + count
                return self.relation_intents(set(RELATION_EDGES[plan.aggregate.relation]))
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
        country = next((k for k, cues in COUNTRY_CUES.items() if scope and scope.country == cues), None)
        names = {e.summary.name for e in plan.entities}
        if plan.find:
            names |= {target for *_, target in plan.find.conditions}
        return {
            "route": route,
            "turn": turn,
            "count": bool(plan.teammate_counts or (aggregate and aggregate.entity_ids)),
            "relation": aggregate.relation if aggregate else None,
            "node_type": aggregate.node_type if aggregate else None,
            "intents": sorted(self.plan_intents(plan, question)),
            "entities": sorted(names - set(excluded)),
            "years": list(scope.years) if scope and scope.years else None,
            "country": country,
            "limit": (scope.result_limit if scope else None) or (query.limit if query else None)
                     or (aggregate.limit if aggregate and not aggregate.entity_ids else None),
            "excluded": excluded,
            "seasons": list(plan.seasons),
            "compare_tenures": plan.compare_tenures,
            "metric": query.metric if query else plan.metric_comparison,
            "entity_type": query.entity_type if query else None,
            "descending": query.descending if query else (aggregate.descending if aggregate else None),
            "exact_degree": query.exact_degree if query else None,
            "detail": plan.analytics_detail,
            "wants_list": plan.wants_list,
            "time_question": bool(scope and scope.time_question),
            "needs_clarification": route == "clarification",
        }

    def from_semantic(self, semantic: SemanticClassification) -> dict[str, Any]:
        ranking = semantic.ranking
        excluded = sorted(self.resolve(raw) for raw in semantic.excluded_entities)
        years = [semantic.start_year, semantic.end_year]
        return {
            "intents": [semantic.intent],
            "entities": sorted({self.resolve(raw) for raw in semantic.entities} - set(excluded)),
            "years": years if any(year is not None for year in years) else None,
            "country": semantic.country,
            "limit": semantic.result_limit or (ranking.limit if ranking else None),
            "excluded": excluded,
            "seasons": list(semantic.seasons),
            "compare_tenures": semantic.compare_tenures,
            "metric": ranking.metric if ranking else semantic.comparison_metric,
            "entity_type": ranking.entity_type if ranking else None,
            "descending": ranking.descending if ranking else None,
            "exact_degree": ranking.exact_degree if ranking else None,
            "detail": semantic.analytics_detail,
            "wants_list": semantic.wants_list,
            "time_question": semantic.time_question,
            "needs_clarification": None,
        }


def grade(gold: dict[str, Any], pred: dict[str, Any] | None) -> dict[str, Any]:
    if pred is None:
        return {"ok": False, "intent_ok": False, "entities_ok": False, "fields": {}}
    wanted = set(gold.get("intents") or [gold.get("intent")])
    intent_ok = set(pred["intents"]) == wanted
    # Nhánh L không thấy index: tên mơ hồ là tín hiệu để pipeline hỏi lại.
    if wanted & {"ambiguous_person", "ambiguous_club"} and any(
        name.startswith("AMBIGUOUS:") for name in pred["entities"]
    ):
        intent_ok = True
    # Nhánh L đo việc trích đúng tên; chọn giữa nhiều ứng viên là việc của index.
    gold_names = set(gold.get("entities", []))
    entities = []
    for name in pred["entities"]:
        if name.startswith("AMBIGUOUS:"):
            name = next((c for c in name.split("|")[1:] if c in gold_names), name)
        entities.append(name)
    unresolved = [normalize(name) for name in gold.get("unresolved", [])]
    found = {
        name for name in entities
        if not (name.startswith("MISSING:") and any(u in normalize(name[8:]) or normalize(name[8:]) in u
                                                     for u in unresolved))
    }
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
        if name not in gold or (name == "needs_clarification" and pred.get(name) is None):
            continue  # L không có khái niệm route nên không chấm needs_clarification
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
    và thực thi các truy vấn tất định (không gọi writer) để biết danh sách kết quả đã hiện."""
    out: list[ChatTurn] = []
    for turn in history:
        if turn.role == "assistant" and out and out[-1].role == "user":
            earlier = out[:-1]
            planned = service.plan_llm_first(ChatRequest(message=out[-1].content, history=earlier), repo, earlier)
            plan, rows = planned.plan, []
            if plan.metric_query:
                rows = repo.metric_results(plan.metric_query)[:plan.metric_query.limit]
            elif plan.aggregate and not plan.aggregate.entity_ids:
                rows = repo.relation_totals(plan.aggregate)
            elif plan.find:
                rows = repo.entities_matching_all(plan.find)
            results = [ChatStateEntity(entity_id=str(row["entity_id"]), name=row["name"]) for row in rows[:20]]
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

    # Ghi lại kết cục của bước hậu kiểm trong nhánh P: chấp nhận hay luật nào từ chối.
    outcome: dict[str, str] = {}
    real_plan_from_semantic = service_module.plan_from_semantic

    def traced_plan_from_semantic(*args, **kwargs):
        try:
            plan = real_plan_from_semantic(*args, **kwargs)
        except ValueError as exc:
            outcome["source"] = f"llm-rejected: {exc}"
            raise
        outcome["source"] = "llm-accepted"
        return plan

    service_module.plan_from_semantic = traced_plan_from_semantic
    real_generate = service._generate  # nhánh P thay _generate bằng output đã cache
    history_limit = settings.generation.history_limit
    results = []
    selected = cases[:limit] if limit else cases
    for number, case in enumerate(selected, 1):
        history = [ChatTurn(**turn) for turn in case["history"]][-history_limit:]
        payload = ChatRequest(message=case["q"], history=history)
        user_input = classifier_input(case["q"], settings.retrieval, history)
        entry = cache.get(service, real_generate, user_input, cached_only)

        llm_pred, llm_error = None, None
        if entry is None:
            llm_error = "not-cached"
        elif entry["raw"] is None:
            llm_error = entry["error"]
        else:
            try:
                llm_pred = scorer.from_semantic(parse_classification(entry["raw"]))
            except ValueError as exc:
                llm_error = f"invalid: {type(exc).__name__}: {str(exc)[:160]}"

        def cached_generate(instructions: str, text: str, max_tokens: int) -> str:
            outcome["source"] = "llm-invalid"  # bị ghi đè nếu tới được plan_from_semantic
            if entry is None or entry["raw"] is None:
                outcome["source"] = "llm-error"
                raise ChatProviderError(llm_error or "no output")
            return entry["raw"]

        n_calls: list[dict[str, Any]] = []

        def planner_generate(instructions: str, text: str, max_tokens: int, schema=None) -> str:
            entry = cache.call(service, real_generate, instructions, text, max_tokens, schema, cached_only)
            n_calls.append(entry or {"raw": None, "error": "not-cached", "seconds": 0, "cached": True})
            if entry is None or entry["raw"] is None:
                raise ChatProviderError((entry or {}).get("error") or "not-cached")
            return entry["raw"]

        service._generate = planner_generate
        try:
            n_history = with_states(service, repo, history) if with_state else history
            planned = service.plan_llm_first(ChatRequest(message=case["q"], history=n_history), repo, n_history)
            n_pred = scorer.from_plan(planned.plan, case["q"], planned.output.turn if planned.output else None)
            n_source = "fast-path" if planned.attempts == 0 else (
                f"planner attempt {planned.attempts}" if planned.output else f"planner failed: {planned.error}")
        except Exception as exc:  # noqa: BLE001
            n_pred, n_source = None, f"crash: {type(exc).__name__}: {str(exc)[:160]}"

        service._generate = cached_generate
        branch: dict[str, Any] = {}
        for name, build in (
            ("P", lambda: service.plan(payload, repo, history)),
            ("R", lambda: understand_question(payload, index, settings.retrieval, history)),
        ):
            outcome.clear()
            try:
                plan = build()
                branch[name] = scorer.from_plan(plan, case["q"])
                branch[name + "_source"] = outcome.get("source", "rule-deterministic")
            except Exception as exc:  # noqa: BLE001 — crash của planner là một kết quả
                branch[name] = None
                branch[name + "_source"] = f"crash: {type(exc).__name__}: {exc}"
        if branch["P_source"] == "llm-invalid":
            branch["P_source"] = "llm-invalid (fallback rule)"
        elif branch["P_source"].startswith("llm-rejected") or branch["P_source"] == "llm-error":
            branch["P_source"] += " (fallback rule)"

        result = {
            **case,
            "L": llm_pred, "L_error": llm_error, "L_raw": entry["raw"] if entry else None,
            "L_seconds": entry.get("seconds") if entry else None,
            "R": branch["R"], "R_source": branch["R_source"],
            "P": branch["P"], "P_source": branch["P_source"],
            "N": n_pred, "N_source": n_source,
            "N_raw": [call.get("raw") for call in n_calls],
            "N_calls": len(n_calls), "N_seconds": round(sum(call.get("seconds") or 0 for call in n_calls), 2),
            "grade": {name: grade(case["gold"], pred) for name, pred in
                      (("R", branch["R"]), ("L", llm_pred), ("P", branch["P"]), ("N", n_pred))},
        }
        results.append(result)
        marks = " ".join(f"{k}{'✓' if v['ok'] else '✗'}" for k, v in result["grade"].items())
        print(f"[{number}/{len(selected)}] {marks} {case['id']}: {case['q'][:60]}", flush=True)
    service_module.plan_from_semantic = real_plan_from_semantic
    return results


def pct(ok: int, total: int) -> str:
    return f"{ok}/{total} ({100 * ok / total:.0f}%)" if total else "—"


def report(results: list[dict[str, Any]], model: str) -> str:
    lines = [f"# Eval tầng hiểu câu hỏi — {len(results)} câu, model `{model}`", ""]
    trusted = [r for r in results if not r["review"]]
    lines += ["## Độ chính xác (intent + entity)", "",
              "| Tập | R rule-only | L LLM thô | P hybrid | N LLM-first |", "|---|---|---|---|---|"]
    for label, subset in (
        ("Tất cả", results),
        ("Nhãn đã chắc (bỏ review)", trusted),
        ("Bỏ review và nickname", [r for r in trusted if r["style"] != "nickname"]),
    ):
        row = [pct(sum(r["grade"][b]["ok"] for r in subset), len(subset)) for b in BRANCHES]
        lines.append(f"| {label} | " + " | ".join(row) + " |")

    lines += ["", "## L so với P (nhãn đã chắc)", "",
              "| | P đúng | P sai |", "|---|---|---|"]
    cells = collections.Counter(
        ("L đúng" if r["grade"]["L"]["ok"] else "L lỗi/không parse" if r["L"] is None else "L sai",
         "P đúng" if r["grade"]["P"]["ok"] else "P sai")
        for r in trusted
    )
    for row in ("L đúng", "L sai", "L lỗi/không parse"):
        lines.append(f"| {row} | {cells[(row, 'P đúng')]} | {cells[(row, 'P sai')]} |")

    lines += ["", "## P lấy kết quả từ đâu (nhãn đã chắc)", "",
              "| Nguồn của plan P | Số câu | P đúng | L đúng trong số đó |", "|---|---|---|---|"]
    sources = collections.defaultdict(list)
    for r in trusted:
        sources[r["P_source"]].append(r)
    for source, rows in sorted(sources.items(), key=lambda item: -len(item[1])):
        lines.append(f"| {source} | {len(rows)} | {sum(r['grade']['P']['ok'] for r in rows)} "
                     f"| {sum(r['grade']['L']['ok'] for r in rows)} |")

    lines += ["", "## Theo kiểu diễn đạt (nhãn đã chắc)", "",
              "| style | n | R | L | P | N |", "|---|---|---|---|---|---|"]
    by_style = collections.defaultdict(list)
    for r in trusted:
        by_style[r["style"]].append(r)
    for style, rows in sorted(by_style.items(), key=lambda item: -len(item[1])):
        cols = [f"{100 * sum(r['grade'][b]['ok'] for r in rows) / len(rows):.0f}%" for b in BRANCHES]
        lines.append(f"| {style} | {len(rows)} | " + " | ".join(cols) + " |")

    lines += ["", "## Trường điều kiện (chỉ câu có trường đó trong gold, nhãn đã chắc)", "",
              "| trường | R | L | P | N |", "|---|---|---|---|---|"]
    for name in FIELDS:
        cols = []
        for branch in BRANCHES:
            scored = [r["grade"][branch]["fields"][name] for r in trusted if name in r["grade"][branch]["fields"]]
            cols.append(pct(sum(scored), len(scored)))
        if any(col != "—" for col in cols):
            lines.append(f"| {name} | " + " | ".join(cols) + " |")

    def listing(title: str, rows: list[dict[str, Any]]) -> None:
        nonlocal lines
        lines += ["", f"## {title} ({len(rows)})", ""]
        for r in rows:
            gold = r["gold"].get("intents") or r["gold"].get("intent")
            l_pred = r["L"] and (r["L"]["intents"], r["L"]["entities"])
            p_pred = r["P"] and (r["P"]["intents"], r["P"]["entities"])
            lines.append(f"- `{r['id']}` **{r['q']}** — gold `{gold}` {r['gold'].get('entities', '')}")
            lines.append(f"  - L: `{l_pred or r['L_error']}` · P: `{p_pred}` · nguồn P: {r['P_source']}")

    lines += ["", "## N so với P (nhãn đã chắc)", "", "| | N đúng | N sai |", "|---|---|---|"]
    cells = collections.Counter(
        ("P đúng" if r["grade"]["P"]["ok"] else "P sai", "N đúng" if r["grade"]["N"]["ok"] else "N sai")
        for r in trusted
    )
    for row in ("P đúng", "P sai"):
        lines.append(f"| {row} | {cells[(row, 'N đúng')]} | {cells[(row, 'N sai')]} |")
    sources = collections.Counter(r["N_source"].split(":")[0] for r in results)
    calls = [r["N_calls"] for r in results]
    seconds = sorted(r["N_seconds"] for r in results if r["N_calls"])
    lines += ["", "## Nhánh N: nguồn plan, số lần gọi LLM, thời gian", ""]
    lines += [f"- {source}: {count}" for source, count in sources.most_common()]
    if seconds:
        lines.append(f"- Gọi planner: tổng {sum(calls)} lần cho {len(results)} câu "
                     f"(trung bình {sum(calls) / len(results):.2f}); thời gian planner p50 "
                     f"{seconds[len(seconds) // 2]:.1f}s, p95 {seconds[int(len(seconds) * .95)]:.1f}s "
                     "(chỉ đúng khi không đọc từ cache).")

    def n_listing(title: str, rows: list[dict[str, Any]]) -> None:
        nonlocal lines
        lines += ["", f"## {title} ({len(rows)})", ""]
        for r in rows:
            gold = r["gold"].get("intents") or r["gold"].get("intent")
            n_pred = r["N"] and (r["N"]["intents"], r["N"]["entities"])
            lines.append(f"- `{r['id']}` **{r['q']}** — gold `{gold}` {r['gold'].get('entities', '')}")
            lines.append(f"  - N: `{n_pred}` · nguồn N: {r['N_source']} · raw: `{(r['N_raw'] or [''])[-1]!s:.220}`")

    n_listing("P đúng nhưng N sai — hồi quy", [r for r in trusted if r["grade"]["P"]["ok"] and not r["grade"]["N"]["ok"]])
    n_listing("N sai (mọi câu)", [r for r in trusted if not r["grade"]["N"]["ok"]])
    listing("L đúng nhưng P sai — rule làm hỏng", [r for r in trusted if r["grade"]["L"]["ok"] and not r["grade"]["P"]["ok"]])
    listing("L sai nhưng P đúng — rule cứu", [r for r in trusted if not r["grade"]["L"]["ok"] and r["grade"]["P"]["ok"]])
    seconds = [r["L_seconds"] for r in results if r["L_seconds"]]
    if seconds:
        lines += ["", f"Thời gian gọi classifier: trung bình {sum(seconds) / len(seconds):.1f}s, "
                  f"tối đa {max(seconds):.1f}s ({len(seconds)} lần gọi mới hoặc từ cache)."]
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
