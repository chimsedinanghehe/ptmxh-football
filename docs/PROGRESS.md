# Tiến độ và bằng chứng chạy

Ngày cập nhật: 2026-11-09 (Asia/Saigon).

| Milestone | Trạng thái | Bằng chứng / giới hạn |
|---|---|---|
| M0 — scaffold, schema, ontology | Implemented + verified | `pyproject.toml`, `config/`, Pydantic models, docs; config validation forbids `use_llm=true` |
| M1 — MediaWiki + parse | Implemented + live verified | Crawl 3 trang Wikipedia thành công, lưu page/revision ID; lần chạy lại đạt 3/3 cache hits |
| M2 — NLP rule extraction | Implemented + verified | 8 YAML rule groups, positive/negative fixtures, manual-review gate; spaCy model 3.8.0 installed locally |
| M3 — temporal + Neo4j | Offline verified, DB check pending | inference/export/integrity có tests; Docker daemon chưa chạy nên chưa xác nhận import runtime |
| M4 — scale + manual QA | Not completed | Chưa crawl diện rộng; không có tuyên bố KPI/precision |
| M5 — report ≥10 pages | Outline only | Cần tên thành viên, số liệu production và nội dung báo cáo thật |

Các số trong `outputs/demo` chỉ thuộc fixture hư cấu và không phải kết quả nghiên cứu.
`outputs/metrics` chỉ được cập nhật từ lần chạy thật tương ứng. Không có LLM dependency/API
trong extraction pipeline.

## Verification log

- `python -m ruff check src tests`: passed.
- `python -m pytest -q`: **30 passed**.
- `python -m compileall -q src`: passed.
- `bash scripts/run_fixture_demo.sh`: passed under Windows/WSL interoperability.
- Fixture demo run twice: `outputs/demo/edges.csv` SHA-256 remained
  `619DAFA65707BADD533DE6D03C72A9834210B4D25F0E4292A449DB64D7BB999B`.
- Demo integrity: 8 nodes, 8 accepted edges, 7 populated types, 0 integrity errors.
  The 3 rare semantic types are implemented and emitted as review candidates, deliberately
  excluded from accepted edges until a human review exists.
- Source/dependency scan found no OpenAI/Gemini/Claude/Ollama/vLLM import or dependency.
- Live smoke crawl 2026-11-09: Pep Guardiola (`page_id=2396553`,
  `revision_id=1383839613`), Kevin De Bruyne (`page_id=19570009`,
  `revision_id=1384494052`) và Manchester City F.C. (`page_id=165813`,
  `revision_id=1383213267`); 3 thành công, 0 thất bại. Lần chạy lại đọc cache 3/3.

## Blockers cần người dùng xử lý

- Điền tên thành viên thật trong `TEAM_ASSIGNMENTS.md`.
- Xác nhận với giảng viên KPI “2.000” hay “2.000.000” nodes.
- Khởi động Docker Desktop/Neo4j để xác nhận import runtime; lần kiểm tra 2026-11-02 không
  kết nối được Docker daemon.
