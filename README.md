# Football Relation Knowledge Graph

## Kiểm tra riêng một bài Wikipedia

Trên nhánh `feature/wikipedia-article-inspector`, nhấp đúp `START_UI.bat`, nhập một URL English
Wikipedia và xem từng kết quả discovery tại `http://127.0.0.1:8765/inspect`. Công cụ không ghi
vào snapshot production. Xem [hướng dẫn Article Inspector](docs/ARTICLE_INSPECTOR.md).

Pipeline xây dựng knowledge graph cầu thủ–huấn luyện viên bóng đá chỉ từ Wikipedia.
Toàn bộ relation extraction dùng **spaCy Matcher/PhraseMatcher/DependencyMatcher,
luật ngữ nghĩa, Infobox và suy diễn thời gian**; dự án không gọi hoặc phụ thuộc LLM.

## Mở giao diện không cần lệnh

Sau khi đã cài đặt môi trường, nhấp đúp file **`START_UI.bat`** ở thư mục gốc. Trình duyệt sẽ
tự mở tại `http://127.0.0.1:8765`. Trong giao diện:

- **Khám phá đợt tiếp**: lấy thêm đúng số trang chưa có trong checkpoint rồi dựng lại graph cộng dồn.
- **Quan hệ ưu tiên**: tích `Tactically influenced by`, `Conflicted with` hoặc cả hai; batch mới chỉ lấy trang phục vụ các lựa chọn này và chia lượt giữa các loại đã tích.
- Ứng viên từ Wikipedia Search được pre-screen; trang không có liên kết mang tín hiệu quan hệ đã chọn sẽ không chiếm chỗ trong batch.
- **Xử lý lại snapshot**: áp dụng parser/luật mới từ dữ liệu raw hiện có, không crawl Wikipedia.
- **Tạo lại từ đầu**: bỏ frontier cũ và chạy tuần tự toàn bộ 8 bước.
- **Chạy bước này**: chỉ chạy một bước được chọn.
- **Dừng**: kết thúc tác vụ hiện tại; log và file đã tạo vẫn được giữ lại.
- **Đồng bộ Neo4j**: thay graph `Entity` cũ bằng snapshot mới trong `data/processed`.
- **Mở Neo4j Browser**: mở giao diện truy vấn graph tại `http://localhost:7474`.

Giao diện cũng hiển thị log, trạng thái từng bước và cho phép mở trực tiếp các thư mục kết quả.

## Trạng thái triển khai

- Offline fixture pipeline: triển khai, kiểm thử độc lập Internet/Neo4j.
- MediaWiki client: retry/backoff, User-Agent bắt buộc, cache theo revision, checkpoint/resume.
- 10 nhóm luật source-backed + 2 luật temporal inference: triển khai.
- CSV/Parquet, quality gates, NetworkX analytics, annotation workflow: triển khai.
- Neo4j schema/import idempotent: đã xác nhận runtime với 945 node/933 cạnh, 0 cạnh thiếu nguồn.
- KPI 2.000 nodes/5.000 edges/10 populated types và precision ≥90%: **mục tiêu**, chưa phải kết quả.

Xem [PROGRESS.md](docs/PROGRESS.md) để biết phần đã chạy và blocker thực tế.

Tài liệu vận hành chi tiết và giải thích vai trò từng thành phần nằm tại
[Hướng dẫn sử dụng và kiến trúc](docs/HUONG_DAN_SU_DUNG_VA_KIEN_TRUC.md).

## Cài đặt

Yêu cầu Python 3.10–3.13. Trên PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e .
python -m spacy download en_core_web_sm
Copy-Item .env.example .env
```

Sửa `WIKI_USER_AGENT` trong `.env` thành tên ứng dụng và địa chỉ liên hệ thật trước khi
chạy Internet. Không commit `.env`. Nếu chưa cài model `en_core_web_sm`, fixture vẫn dùng
English tokenizer deterministic; production extraction nên cài model để có POS/DEP/NER.

## Chạy demo offline

```powershell
python -m pytest -q
powershell -ExecutionPolicy Bypass -File scripts/run_fixture_demo.ps1
```

Hoặc trên Bash:

```bash
bash scripts/run_fixture_demo.sh
```

Kết quả nằm riêng ở `outputs/demo/`: `nodes`, `edges`, `evidence`, `candidates` ở CSV và
Parquet, cùng `metrics/graph_summary.json` và `relation_summary.csv`. Đây là fixture hư cấu,
được đánh dấu `fixture_only=true`, không được nhập vào production graph.

## Pipeline dữ liệu thật

```powershell
# Thu thập 3 trang smoke test được cấu hình; cache và resume mặc định bật
python -m football_kg.cli crawl wikipedia --limit 3 --resume

# Mở rộng tự động: season -> Club -> manager/head coach + current-squad Player
python -m football_kg.cli crawl wikipedia --limit 20 --no-resume --auto-discover

# Lấy 20 trang CHƯA CÓ tiếp theo; checkpoint hiện tại được giữ và graph sẽ cộng dồn
python -m football_kg.cli crawl wikipedia --limit 20 --resume --auto-discover

# Chỉ mở rộng hai quan hệ ưu tiên; có thể bỏ một cặp option để tập trung vào một loại
python -m football_kg.cli crawl wikipedia --limit 20 --resume --auto-discover `
  --priority-relation TACTICALLY_INFLUENCED_BY `
  --priority-relation CONFLICTED_WITH

# Chuẩn hóa HTML/sections/anchors/Infobox
python -m football_kg.cli preprocess --input data/raw/wikipedia

# Facts cấu trúc và luật văn bản
python -m football_kg.cli extract structured
python -m football_kg.cli extract text --rules config/rules

# Chỉ tạo nếu có roster/spell đã xác nhận
python -m football_kg.cli infer social

# Dedupe, quality gates, production export
python -m football_kg.cli validate
python -m football_kg.cli export graph --format parquet
python -m football_kg.cli export graph --format csv
python -m football_kg.cli analyze stats
```

`evidence.csv` giữ schema evidence chuẩn. Để kiểm tra mà không phải tự join ID, dùng
`evidence_review.csv`; hai bảng nhỏ `evidence_conflicted_with.csv` và
`evidence_tactically_influenced_by.csv` đặt tên hai đầu quan hệ, trạng thái, rule, lý do
loại, câu dẫn chứng và URL cạnh nhau. Các bảng review là view dẫn xuất và được tạo lại bởi
`validate` hoặc `export graph`.

Các club chỉ suy ra từ tên Infobox được giữ ở trạng thái `unresolved:*`/`candidate`; chúng
không tự động vào `edges.parquet` trước khi entity linking được duyệt. Dữ liệu roster phải
có `squad_level=senior`, `roster_status=confirmed`, season và evidence refs.

## Seed discovery Wikipedia

```powershell
python -m football_kg.cli seeds discover --config config/project.yaml --limit 1
```

Production không crawl bài báo hoặc URL ngoài Wikipedia. Các trang Agent, HLV và cầu thủ
liên quan được phát hiện từ liên kết có ngữ cảnh trong chính các trang Wikipedia đã crawl.
Frontier còn chạy các truy vấn Wikipedia chung theo loại quan hệ trong `config/seeds.yaml`;
đây là kết quả tìm kiếm động, không phải danh sách bài viết chọn thủ công.

## Neo4j

Đặt mật khẩu mạnh trong `.env`, rồi:

```powershell
docker compose up -d
python -m football_kg.cli neo4j init
python -m football_kg.cli neo4j import --batch-size 500
python -m football_kg.cli analyze stats
```

Importer chỉ dispatch 12 relationship type trong whitelist, dùng parameterized Cypher và
`MERGE` theo `entity_id`/`edge_id`. Chạy lại không tạo bản sao. GDS không phải dependency;
analytics cơ bản dùng NetworkX khi GDS vắng mặt.

## Đánh giá thủ công

```powershell
python -m football_kg.cli evaluate sample --target 200 --seed 42
python -m football_kg.cli evaluate score --annotations outputs/annotations/reviewed.csv
```

Các nhãn hợp lệ: `correct`, `incorrect`, `uncertain`. Báo cáo có micro/macro precision và
Wilson 95%; recall được để trống đến khi có corpus gán nhãn đầy đủ, độc lập với candidates.

## Bảo đảm dữ liệu

Mỗi production edge phải có endpoint tồn tại, ID deterministic, nguồn/evidence hoặc
`derived_from`, không self-loop và đúng role endpoint. Luật mạnh cho quan hệ chiến thuật,
đại diện và mâu thuẫn được tự chấp nhận khi đủ role/ngữ cảnh; quan hệ phủ định, giả định,
tin đồn hoặc thiếu đối số được lưu candidate/rejected cùng lý do và không xuất vào graph.
