# Football Relation Knowledge Graph

Pipeline xây dựng knowledge graph cầu thủ–huấn luyện viên bóng đá từ Wikipedia và các
URL tin tức đã duyệt. Toàn bộ relation extraction dùng **spaCy Matcher/PhraseMatcher,
luật ngữ nghĩa, Infobox và suy diễn thời gian**; dự án không gọi hoặc phụ thuộc LLM.

## Mở giao diện không cần lệnh

Sau khi đã cài đặt môi trường, nhấp đúp file **`START_UI.bat`** ở thư mục gốc. Trình duyệt sẽ
tự mở tại `http://127.0.0.1:8765`. Trong giao diện:

- **Chạy tiếp**: bắt đầu từ bước đầu tiên chưa có output.
- **Chạy lại toàn bộ**: tự tìm thêm seed, bỏ checkpoint crawl và chạy tuần tự toàn bộ 8 bước.
- **Chạy bước này**: chỉ chạy một bước được chọn.
- **Dừng**: kết thúc tác vụ hiện tại; log và file đã tạo vẫn được giữ lại.
- **Đồng bộ Neo4j**: thay graph `Entity` cũ bằng snapshot mới trong `data/processed`.
- **Mở Neo4j Browser**: mở giao diện truy vấn graph tại `http://localhost:7474`.

Giao diện cũng hiển thị log, trạng thái từng bước và cho phép mở trực tiếp các thư mục kết quả.

## Trạng thái triển khai

- Offline fixture pipeline: triển khai, kiểm thử độc lập Internet/Neo4j.
- MediaWiki client: retry/backoff, User-Agent bắt buộc, cache theo revision, checkpoint/resume.
- 8 nhóm luật source-backed + 2 luật temporal inference: triển khai.
- CSV/Parquet, quality gates, NetworkX analytics, annotation workflow: triển khai.
- Neo4j schema/import idempotent: triển khai; chỉ được xác nhận runtime khi có DB thật.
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

Các club chỉ suy ra từ tên Infobox được giữ ở trạng thái `unresolved:*`/`candidate`; chúng
không tự động vào `edges.parquet` trước khi entity linking được duyệt. Dữ liệu roster phải
có `squad_level=senior`, `roster_status=confirmed`, season và evidence refs.

## Seed discovery và bài báo

```powershell
python -m football_kg.cli seeds discover --config config/project.yaml --limit 1
python -m football_kg.cli crawl articles --input config/targeted_articles.yaml
```

Crawler tin tức chỉ đọc URL HTTPS trong allowlist, không tìm toàn web, không vượt paywall
hoặc anti-bot. Chỉ commit metadata/trích đoạn chứng cứ ngắn khi giấy phép cho phép.

## Neo4j

Đặt mật khẩu mạnh trong `.env`, rồi:

```powershell
docker compose up -d
python -m football_kg.cli neo4j init
python -m football_kg.cli neo4j import --batch-size 500
python -m football_kg.cli analyze stats
```

Importer chỉ dispatch 10 relationship type trong whitelist, dùng parameterized Cypher và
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
`derived_from`, không self-loop và đúng role endpoint. `TACTICALLY_INFLUENCED_BY`,
`BROKERED_TRANSFER`, `CONFLICTED_WITH` mặc định là candidate cần người duyệt. Quan hệ bị
phủ định, giả định hoặc tin đồn được lưu rejected cùng lý do, không xuất vào graph.
