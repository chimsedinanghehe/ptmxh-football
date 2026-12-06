# Football Relation Knowledge Graph

## Kiểm tra riêng một bài Wikipedia

Trên nhánh `feature/wikipedia-article-inspector`, nhấp đúp `START_UI.bat`, nhập một URL English
Wikipedia và xem từng kết quả discovery tại `http://127.0.0.1:8765/inspect`. Công cụ không ghi
vào snapshot production. Xem [hướng dẫn Article Inspector](docs/operations/ARTICLE_INSPECTOR.md).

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

Xem [WORKLOG.md](docs/WORKLOG.md) để biết việc đang làm, blocker và bằng chứng kiểm chứng.

Tài liệu vận hành chi tiết và giải thích vai trò từng thành phần nằm tại
[Hướng dẫn sử dụng và kiến trúc](docs/architecture/HUONG_DAN_SU_DUNG_VA_KIEN_TRUC.md).

## Cấu trúc repository

- `src/football_kg/`: package Python và toàn bộ logic pipeline/domain.
- `src/football_kg/console/`: giao diện vận hành cục bộ; không chứa business logic mới.
- `apps/`: vị trí dành cho các ứng dụng sản phẩm có build riêng, như frontend React.
- `config/`: cấu hình dự án, seed và rule extraction.
- `data/`: dữ liệu theo ba tầng `raw`, `interim`, `processed`.
- `outputs/`: metrics, biểu đồ, annotation và log dẫn xuất.
- `docs/`: tài liệu đã phân nhóm theo kiến trúc, dữ liệu, vận hành, kế hoạch và chất lượng.
- `report/`: báo cáo LaTeX.

Xem [hướng dẫn kiến trúc](docs/architecture/HUONG_DAN_SU_DUNG_VA_KIEN_TRUC.md) hoặc
[mục lục tài liệu](docs/README.md) trước khi thêm thành phần mới.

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

## Chạy ứng dụng sản phẩm

FastAPI chỉ đọc accepted snapshot (fallback về `data/processed` khi chưa build snapshot); API
không khởi động hoặc điều khiển pipeline. AI Insights là lớp Graph-RAG tùy chọn: nó chỉ đọc
graph/evidence đã accepted và không tham gia trích xuất hay xác minh quan hệ.
Tạo accepted snapshot và analytics cache trước:

```powershell
python -m football_kg.cli snapshot build
python -m football_kg.cli analyze batch
```

Sau đó mở hai terminal PowerShell:

```powershell
# Terminal 1
python -m football_kg.api

# Terminal 2
Set-Location apps/web
npm install
npm run dev
```

Mở `http://127.0.0.1:5173`. Overview, tìm kiếm, Node Portrait, graph và multi-hop dùng dữ
liệu thật. PageRank, community và core number đọc từ `node_metrics.parquet`; nếu batch chưa
chạy, UI tự chuyển về placeholder. Để bật AI Insights, thêm vào `.env`:

```dotenv
OPENAI_API_KEY=your_api_key_here
OPENAI_MODEL=gpt-6.2-astra
```

API key chỉ được đọc ở backend; không đặt khóa trong biến `VITE_*` hoặc mã frontend. Khởi động
lại `python -m football_kg.api` sau khi thay đổi `.env`.

Để dùng Google AI Studio thay cho OpenAI:

```dotenv
LLM_PROVIDER=google
LLM_MODEL=gemini-3.8-flash
GEMINI_API_KEY=your_google_ai_studio_key
```
Xem thêm [hướng dẫn sử dụng và kiến trúc](docs/architecture/HUONG_DAN_SU_DUNG_VA_KIEN_TRUC.md).

## Pipeline dữ liệu thật

```powershell
# Pha 1: chỉ crawl, có thể lấy tối đa 1.000 trang trong một đợt
python -m football_kg.cli crawl wikipedia --limit 1000 --resume --auto-discover

# Pha 2: chỉ chạy sau khi đợt crawl đã hoàn tất
python -m football_kg.cli preprocess --input data/raw/wikipedia
python -m football_kg.cli extract structured
python -m football_kg.cli extract text --rules config/rules
python -m football_kg.cli infer social
python -m football_kg.cli validate
python -m football_kg.cli export graph --format csv
python -m football_kg.cli analyze stats

# validate in một dòng Relation growth và lưu báo cáo chi tiết tại:
# outputs/metrics/batch_relation_growth.json

# Có thể ưu tiên một hoặc cả hai loại quan hệ trong đợt 1.000 bài
python -m football_kg.cli crawl wikipedia --limit 1000 --resume --auto-discover `
  --priority-relation TACTICALLY_INFLUENCED_BY `
  --priority-relation CONFLICTED_WITH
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

Chatbot dùng active snapshot trong Neo4j để tìm thực thể, quan hệ, đường đi và evidence;
Parquet vẫn là nguồn snapshot chuẩn. `START_ALL.bat` kiểm tra snapshot và chỉ đồng bộ khi
Neo4j chưa cùng `snapshot_id`. Cấu hình truy xuất/model nằm tại `config/chat.yaml`, còn
quy tắc trả lời ngắn nằm tại `config/chat_prompt.txt`; thay đổi hành vi không cần sửa code.

Mỗi graph fact đưa cho model phải có evidence tồn tại, câu nguồn và URL HTTP(S). Chatbot
chỉ báo `fully_grounded` khi câu trả lời dùng citation hợp lệ đã có trong context.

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
