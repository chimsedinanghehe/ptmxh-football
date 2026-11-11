# Tiến độ và bằng chứng chạy

Ngày cập nhật: **2026-11-11** (Asia/Saigon).

| Milestone | Trạng thái | Bằng chứng / giới hạn |
|---|---|---|
| M0 — scaffold, schema, ontology | Hoàn thành | Pydantic models, 12 relation types, endpoint gates, cấu hình cấm `use_llm=true` |
| M1 — MediaWiki + parse | Hoàn thành | Snapshot cộng dồn 439 trang; cache revision, checkpoint/resume và frontier Wikipedia-only |
| M2 — NLP rule extraction | Hoàn thành về chức năng | YAML thực thi phrase/lemma/dependency modes, tự phát hiện Agent/HLV liên quan, role/context/negation gates |
| M3 — temporal + Neo4j | Hoàn thành pipeline | 121 roster membership + 34 manager spell sinh từ Wikipedia; temporal inference tạo 306 cạnh accepted |
| M4 — scale + đánh giá | Đang thực hiện | 1.176/2.000 node, 1.403/5.000 cạnh, đủ 12 loại có dữ liệu; chưa có precision study thủ công |
| M5 — báo cáo ≥10 trang | Gần hoàn thành | Đã có `report/main.tex` gồm 12 chương/phụ lục và 7.000+ từ; còn phải điền tên/MSSV thật và biên dịch PDF trên máy có TeX |

## Snapshot production hiện tại

- 439 trang Wikipedia trong checkpoint; production không dùng bài báo ngoài Wikipedia.
- 1.176 node: 418 `Person`, 758 `Club`.
- 1.403 cạnh accepted, đủ 12 loại đã có dữ liệu:
  - `PLAYED_FOR`: 656
  - `LOANED_TO`: 189
  - `TRANSFERRED_TO`: 92
  - `MANAGED_CLUB`: 127
  - `TEAMMATE_OF`: 259
  - `COACHED_PLAYER`: 47
  - `ASSISTANT_TO`: 11
  - `TACTICALLY_INFLUENCED_BY`: 8
  - `REPRESENTED_BY`: 8
  - `BROKERED_TRANSFER`: 1
  - `CONFLICTED_WITH`: 4
  - `LEFT_CLUB_DUE_TO_CONFLICT`: 1
- Baseline 10 loại bắt buộc và hai loại bổ sung đều đã populated; quality gate không bị hạ.
- Social projection: 418 node, 333 cạnh, 349 thành phần liên thông, 336 node cô lập.
- Neo4j đã đồng bộ: 1.176 node, 1.403 cạnh, `missing_source=0`.

## Thay đổi mới đã kiểm chứng

- Frontier tự lấy Agent được nêu trực tiếp và các HLV/cầu thủ nằm trong câu trợ lý, chiến thuật,
  mâu thuẫn; người dùng không cần tự thêm seed cho các trường hợp này.
- Frontier dùng truy vấn Wikipedia chung theo từng loại quan hệ, không dùng danh sách bài viết chọn tay;
  kết quả được xen kẽ giữa quan hệ và đa dạng theo trang nguồn để quan hệ hiếm không bị bỏ đói.
- Frontier tự lấy trang club-season Wikipedia; bảng squad tạo roster membership xác nhận và
  managerial career tạo manager spell, sau đó mới suy diễn teammate/coach-player.
- `Matcher` dùng lemma và `DependencyMatcher` thật khi có `en_core_web_sm`; tokenizer-only vẫn
  có exact phrase fallback. Cấu trúc sở hữu Agent, assistant, dispute và danh sách phối hợp
  được phủ bởi regression tests từ cách diễn đạt Wikipedia.
- Endpoint chưa resolve không còn được xuất accepted; một đợt frontier đã resolve Mino Raiola
  thành `wd:Q2014379` trước khi xuất các cạnh `REPRESENTED_BY`.
- Thêm `REPRESENTED_BY` và `LEFT_CLUB_DUE_TO_CONFLICT`, cùng `context_person_id` cho người liên
  quan trong sự kiện rời CLB.
- Trang tiểu sử được dùng để khôi phục chủ ngữ viết bằng đại từ/họ; career row giúp xác định
  CLB rời đi và giữ CLB đến ở context.
- Giao diện có nút **Xử lý lại snapshot**: chạy từ preprocess đến analyze, không crawl lại.
- Text extraction dùng `nlp.pipe` theo batch; snapshot 439 trang gần nhất mất khoảng 305 giây
  trên máy hiện tại.

## Verification log

- `python -m ruff check src tests`: passed.
- `python -m pytest -q`: **86 passed**.
- `python -m compileall -q src`: passed.
- `python -m football_kg.cli validate`: 1.403 accepted/reviewed edges, report hợp lệ.
- `python -m football_kg.cli neo4j import --batch-size 500 --replace`: 1.176 node,
  1.403 cạnh, `missing_source=0`.
- Không có OpenAI/Gemini/Claude/Ollama/vLLM dependency trong extraction pipeline.

## Việc còn lại

- Tiếp tục bấm **Khám phá đợt tiếp** để frontier resolve các node `unresolved:*`, ưu tiên Agent
  và HLV liên quan; sau đó đồng bộ Neo4j.
- Tiếp tục frontier Wikipedia để resolve các Agent/HLV/cầu thủ còn candidate và tăng độ phủ
  các quan hệ hiếm; không dùng bài báo ngoài Wikipedia.
- Gán nhãn một mẫu độc lập trước khi công bố precision; hiện chưa được phép khẳng định ≥90%.
- Điền tên thành viên thật và xác nhận KPI “2.000” hay “2.000.000” node với giảng viên.

Các số trong `outputs/demo` chỉ thuộc fixture hư cấu. Số production ở trên lấy từ
`outputs/metrics` ngày 2026-11-11.
