# Tiến độ và bằng chứng chạy

Ngày cập nhật: **2026-11-11** (Asia/Saigon).

| Milestone | Trạng thái | Bằng chứng / giới hạn |
|---|---|---|
| M0 — scaffold, schema, ontology | Hoàn thành | Pydantic models, 12 relation types, endpoint gates, cấu hình cấm `use_llm=true` |
| M1 — MediaWiki + parse | Hoàn thành | Snapshot cộng dồn 360 trang; cache revision, checkpoint/resume và frontier không lặp title |
| M2 — NLP rule extraction | Hoàn thành về chức năng | 10 nhóm luật YAML, tự phát hiện Agent/HLV liên quan, role/context/negation gates |
| M3 — temporal + Neo4j | Hoàn thành về hạ tầng | Neo4j đã import 945 node/933 cạnh, `missing_source=0`; temporal inference hiện 0 vì chưa có roster/spell confirmed |
| M4 — scale + đánh giá | Đang thực hiện | 945/2.000 node, 933/5.000 cạnh, 9/10 loại mục tiêu đã có dữ liệu; chưa có precision study thủ công |
| M5 — báo cáo ≥10 trang | Chưa hoàn thành | Đã có hướng dẫn/kiến trúc và outline; còn thiếu báo cáo cuối, tên thành viên và kết quả đánh giá |

## Snapshot production hiện tại

- 360 trang Wikipedia trong checkpoint.
- 945 node: 341 `Person`, 604 `Club`.
- 933 cạnh accepted, 9 loại đã có dữ liệu:
  - `PLAYED_FOR`: 558
  - `LOANED_TO`: 181
  - `TRANSFERRED_TO`: 94
  - `MANAGED_CLUB`: 86
  - `ASSISTANT_TO`: 9
  - `TACTICALLY_INFLUENCED_BY`: 2
  - `REPRESENTED_BY`: 1
  - `CONFLICTED_WITH`: 1
  - `LEFT_CLUB_DUE_TO_CONFLICT`: 1
- `BROKERED_TRANSFER`, `TEAMMATE_OF`, `COACHED_PLAYER` chưa có cạnh accepted trong snapshot.
- Social projection: 341 node, 13 cạnh, 328 thành phần liên thông, 320 node cô lập.
- Neo4j: 945 node, 933 cạnh, 543 node cô lập, 0 cạnh thiếu nguồn.

## Thay đổi mới đã kiểm chứng

- Frontier tự lấy Agent được nêu trực tiếp và các HLV/cầu thủ nằm trong câu trợ lý, chiến thuật,
  mâu thuẫn; người dùng không cần tự thêm seed cho các trường hợp này.
- Thêm `REPRESENTED_BY` và `LEFT_CLUB_DUE_TO_CONFLICT`, cùng `context_person_id` cho người liên
  quan trong sự kiện rời CLB.
- Trang tiểu sử được dùng để khôi phục chủ ngữ viết bằng đại từ/họ; career row giúp xác định
  CLB rời đi và giữ CLB đến ở context.
- Giao diện có nút **Xử lý lại snapshot**: chạy từ preprocess đến analyze, không crawl lại.
- Tiền xử lý 360 trang giảm từ khoảng 258 giây xuống 52 giây; text extraction giảm từ khoảng
  279 giây xuống 129 giây trên máy hiện tại nhờ tái sử dụng parse HTML/spaCy.

## Verification log

- `python -m ruff check src tests`: passed.
- `python -m pytest -q`: **68 passed**.
- `python -m compileall -q src`: passed.
- `python -m football_kg.cli validate`: 933 accepted/reviewed edges, report hợp lệ.
- `python -m football_kg.cli neo4j import --batch-size 500 --replace`: 945 node, 933 cạnh,
  `missing_source=0`.
- Không có OpenAI/Gemini/Claude/Ollama/vLLM dependency trong extraction pipeline.

## Việc còn lại

- Tiếp tục bấm **Khám phá đợt tiếp** để frontier resolve các node `unresolved:*`, ưu tiên Agent
  và HLV liên quan; sau đó đồng bộ Neo4j.
- Bổ sung nguồn có thương vụ cụ thể để sinh `BROKERED_TRANSFER` thay vì hạ điều kiện.
- Chuẩn bị roster/spell confirmed nếu muốn có `TEAMMATE_OF` và `COACHED_PLAYER`.
- Gán nhãn một mẫu độc lập trước khi công bố precision; hiện chưa được phép khẳng định ≥90%.
- Điền tên thành viên thật và xác nhận KPI “2.000” hay “2.000.000” node với giảng viên.

Các số trong `outputs/demo` chỉ thuộc fixture hư cấu. Số production ở trên lấy từ
`outputs/metrics` và lần import Neo4j ngày 2026-11-11.
