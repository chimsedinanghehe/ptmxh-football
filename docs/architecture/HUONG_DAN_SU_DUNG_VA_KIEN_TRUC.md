# Hướng dẫn sử dụng và phân tích vai trò các thành phần

Tài liệu này là hướng dẫn vận hành chính của dự án **Football Relation Knowledge Graph**.
Nó mô tả cách chạy hệ thống từ demo offline đến dữ liệu thật, cách đọc kết quả và vai trò
của từng thành phần trong repository.

> Nguyên tắc bất biến: pipeline chỉ dùng spaCy, luật thủ công, dữ liệu cấu trúc và suy diễn
> thời gian. Không sử dụng LLM để trích xuất, xác minh hoặc tạo quan hệ.

## 1. Hệ thống giải quyết bài toán gì?

Hệ thống thu thập tài liệu bóng đá có nguồn, chuẩn hóa thực thể, trích xuất quan hệ và tạo
knowledge graph gồm hai loại nút logic:

- `Person`: cầu thủ, huấn luyện viên hoặc người đại diện. Một người có thể có nhiều vai trò.
- `Club`: câu lạc bộ hoặc đội bóng, có thể phân biệt cấp đội bằng `team_level`.

Mười hai quan hệ được hỗ trợ:

| Quan hệ | Ý nghĩa | Cách tạo |
|---|---|---|
| `PLAYED_FOR` | Cầu thủ từng thuộc/chơi cho CLB | Infobox hoặc luật văn bản mạnh |
| `MANAGED_CLUB` | HLV trưởng/quyền HLV quản lý CLB | Infobox hoặc luật văn bản mạnh |
| `LOANED_TO` | Cầu thủ được cho mượn tới CLB | Tín hiệu `loan` rõ ràng |
| `TRANSFERRED_TO` | Cầu thủ chuyển chính thức tới CLB | Sự kiện hoàn tất; loại tin đồn |
| `TEAMMATE_OF` | Hai cầu thủ cùng đội một trong cùng mùa | Suy diễn từ roster đã xác nhận |
| `COACHED_PLAYER` | HLV quản lý CLB khi cầu thủ thuộc đội một | Giao thời gian spell–roster |
| `ASSISTANT_TO` | Một HLV làm trợ lý cho HLV khác | Matcher và kiểm tra chiều câu |
| `TACTICALLY_INFLUENCED_BY` | HLV chịu ảnh hưởng chiến thuật từ HLV khác | Luật mạnh + role/context gate |
| `REPRESENTED_BY` | Cầu thủ/HLV được một Agent đại diện | Anchor/luật đại diện rõ ràng |
| `BROKERED_TRANSFER` | Người đại diện môi giới thương vụ của cầu thủ | Luật mạnh, bắt buộc có CLB đích |
| `CONFLICTED_WITH` | Hai người có mâu thuẫn nghề nghiệp được mô tả rõ | Luật mạnh + ngữ cảnh bóng đá |
| `LEFT_CLUB_DUE_TO_CONFLICT` | Một người rời CLB do mâu thuẫn với người khác | Luật nhân quả + career/context |

Các mẫu đủ endpoint, role, ngữ cảnh và không có phủ định/giả định/tin đồn được tự động
`accepted`. Mẫu thiếu điều kiện vẫn là `candidate` hoặc `rejected`; đây không phải tuyên bố
precision ≥90% khi chưa có tập gán nhãn độc lập.

## 2. Luồng xử lý tổng thể

```mermaid
flowchart LR
    A[Wikipedia seeds và frontier tự động] --> B[Ingestion]
    B --> C[data/raw]
    C --> D[Preprocessing]
    D --> E[data/interim/pages.jsonl]
    E --> F[Structured extraction]
    E --> G[spaCy rule extraction]
    H[Roster + manager spells đã xác nhận] --> I[Temporal inference]
    F --> J[Candidates]
    G --> J
    I --> J
    J --> K[Dedupe + quality gates]
    K --> L[data/processed]
    L --> M[CSV / Parquet]
    L --> N[Neo4j]
    L --> O[NetworkX + metrics + plots]
    L --> P[Human evaluation]
```

Mỗi tầng có trách nhiệm riêng:

- `raw`: giữ nội dung và metadata nguồn gần với dữ liệu thu thập nhất.
- `interim`: dữ liệu đã phân đoạn, facts/candidates và bản ghi temporal chưa xuất bản.
- `processed`: nodes, edges và evidence đã qua quality gates.
- `outputs`: báo cáo, biểu đồ, annotation và demo; không phải nguồn dữ liệu đầu vào.

## 3. Chuẩn bị môi trường

### 3.1 Yêu cầu

- Python 3.10–3.13.
- Kết nối Internet chỉ cần khi crawl hoặc tải model lần đầu.
- Docker Desktop chỉ cần khi sử dụng Neo4j.
- PowerShell hoặc Bash.

### 3.2 Cài đặt trên PowerShell

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e .
python -m spacy download en_core_web_sm
Copy-Item .env.example .env
```

Sau đó sửa `.env`:

```dotenv
WIKI_USER_AGENT=FootballKGStudentProject/0.1 (email-lien-he-that@example.com)
NEO4J_URI=bolt://localhost:7687
NEO4J_USER=neo4j
NEO4J_PASSWORD=MAT_KHAU_MANH_CUA_BAN
NEO4J_DATABASE=neo4j
LOG_LEVEL=INFO
```

Không commit `.env`. `WIKI_USER_AGENT` phải chứa thông tin liên hệ thật khi gọi Wikimedia;
không giữ chuỗi `YOUR_CONTACT_EMAIL` của file mẫu.

### 3.3 Xác nhận cài đặt

```powershell
python -m football_kg.cli --help
python -m pytest -q
python -m ruff check src tests
```

Nếu chưa cài `ruff`, chạy `python -m pip install ruff==0.14.3` hoặc cài nhóm dependency
development từ `pyproject.toml`.

## 4. Chạy nhanh demo offline

Demo dùng dữ liệu hư cấu trong `tests/fixtures/`, không cần Internet hoặc Neo4j.

PowerShell:

```powershell
powershell -ExecutionPolicy Bypass -File scripts/run_fixture_demo.ps1
```

Bash/WSL/Git Bash:

```bash
bash scripts/run_fixture_demo.sh
```

Có thể gọi trực tiếp:

```powershell
python -m football_kg.cli demo fixture --output outputs/demo
```

Các file quan trọng được sinh ra:

| File | Nội dung |
|---|---|
| `outputs/demo/nodes.csv` | Danh sách thực thể fixture |
| `outputs/demo/edges.csv` | Chỉ cạnh accepted/reviewed |
| `outputs/demo/evidence.csv` | Câu chứng cứ và provenance |
| `outputs/demo/candidates.csv` | Bao gồm accepted, rejected và needs-review |
| `outputs/demo/metrics/graph_summary.json` | Integrity và thống kê demo |
| `outputs/demo/metrics/relation_summary.csv` | Phân bố theo toàn bộ 12 kiểu quan hệ cấu hình |

Không sao chép các số liệu này vào phần kết quả nghiên cứu. Các file đều được đánh dấu là
fixture và chỉ chứng minh pipeline hoạt động.

## 5. Chạy pipeline với dữ liệu thật

### 5.1 Khám phá seed

```powershell
python -m football_kg.cli seeds discover `
  --config config/project.yaml `
  --seed-file config/seeds.yaml `
  --limit 1
```

Lệnh đọc các trang mùa giải và sinh club candidates tại
`data/interim/discovered_seeds.json`. Kết quả vẫn cần rà soát; hệ thống không xem mọi link
trong bảng là một CLB đã xác minh.

### 5.2 Crawl Wikipedia

Smoke test ba trang được cấu hình:

```powershell
python -m football_kg.cli crawl wikipedia --limit 3 --resume
```

Để mở rộng graph tự động, dùng `--auto-discover`. Frontier xen kẽ kết quả từ các truy vấn
Wikipedia chung theo loại quan hệ, Agent và HLV/cầu thủ được nhắc trực tiếp trong câu quan hệ,
trang club-season, infobox và đội hình hiện tại. Các truy vấn là cấu hình chung, không phải danh
sách bài viết chọn thủ công. Ví dụ tạo snapshot 20 trang mới:

```powershell
python -m football_kg.cli crawl wikipedia --limit 20 --no-resume --auto-discover
```

Sau lần đầu, giữ nguyên `--limit 20` và dùng `--resume` để lấy **20 trang mới tiếp theo**.
Thuật toán loại mọi title đã có trong `checkpoint.json`, tiếp tục frontier
Club/Player/Coach/Agent/người liên quan/trang giàu quan hệ và
giữ toàn bộ file của các đợt trước trong snapshot cộng dồn.

Trong giao diện:

- **Khám phá đợt tiếp**: crawl thêm batch mới rồi chạy toàn bộ phần sau trên snapshot cộng dồn.
- **Xử lý lại snapshot**: chạy từ preprocess đến analyze, không tải lại trang; dùng khi vừa sửa
  parser hoặc rule. Với snapshot 360 trang trên máy hiện tại, preprocess khoảng 52 giây và
  text extraction khoảng 129 giây.
- **Tạo lại từ đầu**: chỉ dùng khi thật sự muốn dựng lại frontier.

Các tùy chọn chính:

- `--group live_smoke`: chọn nhóm trong `config/seeds.yaml`.
- `--limit N`: giới hạn số trang cho lần chạy thử.
- `--resume`: bỏ qua trang đã có checkpoint.
- `--force-refresh`: yêu cầu tải lại thay vì dùng cache.
- `--output`: đổi thư mục raw mặc định.

Raw page lưu page ID, revision ID, URL, HTML, wikitext, links, thời điểm thu thập và giấy
phép. `outputs/metrics/crawl_summary.json` ghi số trang thành công/thất bại/cache hit.

### 5.3 Chính sách nguồn Wikipedia-only

Production không crawl bài báo; CLI chỉ cung cấp nguồn Wikipedia.
Agent, HLV, cầu thủ liên quan và trang club-season được frontier phát hiện từ liên kết có
ngữ cảnh trong các trang Wikipedia đã có.

### 5.4 Tiền xử lý

```powershell
python -m football_kg.cli preprocess --input data/raw/wikipedia
```

Đầu ra mặc định là `data/interim/pages.jsonl`, gồm:

- metadata trang và revision;
- sections/paragraphs đã làm sạch;
- anchors phục vụ entity linking;
- các hàng `Senior career` và `Managerial career` từ Infobox.

Raw không bị xóa hoặc ghi đè trong bước này.

### 5.5 Trích xuất facts cấu trúc

```powershell
python -m football_kg.cli extract structured
```

Đầu ra:

- `data/interim/nodes.parquet`;
- `data/interim/evidence.parquet`;
- `data/interim/structured_candidates.parquet`.

Thực thể trang có Wikidata QID dùng ID `wd:Q...`; nếu chỉ có page ID dùng `enwiki:...`.
Tên CLB chưa có ID chắc chắn dùng `unresolved:<hash>` và relation liên quan chỉ ở trạng thái
`candidate`, không tự xuất bản.

### 5.6 Trích xuất quan hệ văn bản

```powershell
python -m football_kg.cli extract text --rules config/rules
```

Trình tự xử lý một câu:

1. spaCy phân đoạn và phân tích token/POS/dependency.
2. `PhraseMatcher` liên kết alias với entity ID.
3. Rules tìm trigger và lấy source/target theo chiều câu.
4. Semantic filter chặn phủ định, giả định, câu hỏi và tin đồn.
5. Context validator kiểm tra role, loại thực thể và tín hiệu bắt buộc.
6. Candidate lưu rule ID, status, evidence và rejection reason.

Đầu ra là `text_candidates.parquet` và `text_evidence.parquet` trong `data/interim`.

### 5.7 Chuẩn bị roster và manager spells

Hai quan hệ temporal không được suy từ co-mention hoặc career history mơ hồ. Lệnh inference
đọc hai bảng đã được xác nhận:

`data/interim/roster_memberships.parquet` cần các trường:

| Trường | Ý nghĩa |
|---|---|
| `player_id` | ID cầu thủ đã resolve |
| `club_id` | ID CLB đã resolve |
| `season_id` | Dạng `2020/21` |
| `squad_level` | Phải là `senior` để suy diễn |
| `roster_status` | Phải là `confirmed` |
| `start_date`, `end_date` | Tùy chọn khi có ngày chính xác |
| `source_url` | Nguồn roster |
| `evidence_refs` | Ít nhất một evidence ID |

`data/interim/manager_spells.parquet` cần:

| Trường | Ý nghĩa |
|---|---|
| `coach_id` | ID HLV đã resolve |
| `club_id` | ID CLB đã resolve |
| `seasons` | Danh sách mùa được xác nhận |
| `start_date`, `end_date` | Khoảng nhiệm kỳ nếu có |
| `temporal_granularity` | `day`, `year` hoặc `season` |
| `role` | `head_coach`, `manager` hoặc `interim_manager` |
| `source_url` | Nguồn nhiệm kỳ |
| `evidence_refs` | Ít nhất một evidence ID |

Hiện CLI không tự nâng mọi squad table candidate thành `confirmed`. Nhóm phải rà soát và
tạo hai bảng này từ nguồn đáng tin trước khi suy diễn. Đây là chủ ý để tránh tạo clique đồng
đội sai hàng loạt.

### 5.8 Suy diễn temporal

```powershell
python -m football_kg.cli infer social
```

- `TEAMMATE_OF`: chỉ sinh khi hai cầu thủ cùng `club_id`, `season_id`, đội một và confirmed.
- `COACHED_PLAYER`: chỉ sinh khi manager spell và roster có cùng CLB, đồng thời có overlap
  season hoặc khoảng ngày xác định.

Đầu ra: `data/interim/inferred_candidates.parquet`.

### 5.9 Validate và tạo production graph

```powershell
python -m football_kg.cli validate
```

Validation thực hiện:

- gộp cùng relation event từ nhiều nguồn;
- kiểm tra endpoint tồn tại;
- cấm self-loop;
- kiểm tra role source/target theo ontology;
- kiểm tra evidence reference;
- loại `rejected` và `candidate` chưa review khỏi production edges.

Nếu có lỗi integrity nghiêm trọng, lệnh trả exit code khác 0 và ghi
`outputs/metrics/validation_summary.json`.

Đầu ra hợp lệ trong `data/processed/`:

- `nodes.parquet`;
- `edges.parquet`;
- `evidence.parquet`;
- `candidates.parquet`.

### 5.10 Export CSV hoặc Parquet

```powershell
python -m football_kg.cli export graph --format parquet
python -m football_kg.cli export graph --format csv
```

CSV mã hóa các trường danh sách như `roles`, `evidence_refs`, `seasons` bằng JSON. Không sửa
chúng thành chuỗi phân cách dấu phẩy nếu còn muốn round-trip chính xác.

### 5.11 Thống kê và biểu đồ

```powershell
python -m football_kg.cli analyze stats
```

Lệnh dùng NetworkX, không phụ thuộc Neo4j/GDS, và sinh:

- `graph_summary.json`;
- `entity_summary.csv`;
- `relation_summary.csv`;
- `source_summary.csv`;
- `temporal_summary.csv`;
- biểu đồ đếm nodes/edges trong `outputs/plots/`.

`social_people` chỉ dùng quan hệ người–người phù hợp; hệ thống không tính density hoặc
centrality trên toàn heterogeneous graph một cách thiếu ý nghĩa.

## 6. Sử dụng Neo4j

### 6.1 Khởi động database

Đặt mật khẩu trong `.env`, bật Docker Desktop rồi chạy:

```powershell
docker compose up -d
docker compose ps
```

Neo4j Browser mặc định tại `http://localhost:7474`, Bolt tại `bolt://localhost:7687`.

### 6.2 Tạo schema và import

```powershell
python -m football_kg.cli neo4j init
python -m football_kg.cli neo4j import --batch-size 500
```

Importer:

- dùng parameterized Cypher;
- chỉ chấp nhận 12 relation type trong whitelist;
- `MERGE` nodes bằng `entity_id` và edges bằng `edge_id`;
- gán thêm labels `Person`, `Club`, `Player`, `Coach`, `Agent`;
- in integrity counts sau import.

Chạy lại cùng dữ liệu phải giữ nguyên số node/edge.

### 6.3 Truy xuất chatbot

Luồng hỏi đáp hiện tại

```text
Câu hỏi và lịch sử → LLM lập kế hoạch JSON → kiểm tra kế hoạch và gắn ID thực thể
  → truy vấn Neo4j theo loại yêu cầu → lấy dẫn chứng → trả lời và kiểm tra trích dẫn
```

Kế hoạch JSON mô tả ý định, tên thực thể và các điều kiện như thời gian, mùa giải hoặc xếp hạng.
Backend kiểm tra các trường, đối chiếu tên với snapshot và gọi truy vấn có sẵn. Khi model
gặp lỗi hoặc trả kế hoạch không hợp lệ, chatbot dùng bộ phân tích theo luật để dự phòng.
Chatbot chỉ đọc active snapshot có `snapshot_id` trùng với snapshot Parquet của API.
Các giới hạn truy xuất, provider và độ dài sinh đặt trong `config/chat.yaml`. Prompt tạo
câu trả lời nằm ở `config/chat_prompt.txt`. Quan hệ đưa vào ngữ cảnh phải có dẫn chứng hợp lệ.

### 6.4 Truy vấn kiểm tra mẫu

```cypher
MATCH (n:Entity) RETURN count(n) AS total_nodes;
MATCH ()-[r]->() RETURN type(r), count(*) ORDER BY count(*) DESC;
MATCH (n:Entity) WHERE NOT (n)--() RETURN count(n) AS isolated_nodes;
MATCH ()-[r]->()
WHERE r.source_urls IS NULL OR size(r.source_urls) = 0
RETURN type(r), count(*);
```

GDS là tùy chọn. Nếu không có GDS, dùng các module NetworkX trong `analysis/`.

## 7. Quy trình đánh giá thủ công

### 7.1 Sinh mẫu phân tầng

```powershell
python -m football_kg.cli evaluate sample --target 200 --seed 42
```

File `outputs/annotations/to_review.csv` có source/target, relation type, evidence sentence,
URL và các cột trống `label`, `reviewer`, `reason`.

Nhãn hợp lệ:

- `correct`: relation và chiều đúng, evidence đủ;
- `incorrect`: sai entity, chiều, thời gian, loại relation hoặc claim;
- `uncertain`: nguồn/ngữ cảnh chưa đủ để quyết định.

### 7.2 Tính precision

```powershell
python -m football_kg.cli evaluate score `
  --annotations outputs/annotations/reviewed.csv
```

Mặc định `uncertain` được tính như lỗi. Có thể dùng `--exclude-uncertain`, nhưng phải chốt
chính sách trước khi xem kết quả. Báo cáo gồm micro precision, macro precision, precision
theo type và Wilson 95%.

Không công bố recall/F1 cho đến khi có corpus độc lập được gán nhãn mọi relation hiện diện,
kể cả relation hệ thống không phát hiện.

## 8. Cách đọc các mô hình dữ liệu

### 8.1 Entity

Một node mẫu:

```json
{
  "entity_id": "wd:Q123",
  "entity_type": "Person",
  "name": "Example Person",
  "roles": ["player", "coach"],
  "verification_status": "accepted"
}
```

`roles` cho phép một người chuyển từ cầu thủ sang HLV mà không tạo hai node.

### 8.2 Evidence

Evidence lưu câu ngắn cần thiết cùng URL, page/revision, section, offsets, giấy phép và version
extractor. Evidence ID được hash deterministic từ nguồn và nội dung; nó là cầu nối để kiểm
tra một edge được tạo từ đâu.

### 8.3 Relation

Một edge hợp lệ có:

- `edge_id` deterministic;
- source/target ID;
- relation type và context club nếu có;
- thời gian và `temporal_granularity`;
- `method`, `rule_ids`;
- `verification_status`, `confidence_tier`;
- `evidence_refs`, `source_urls` hoặc `derived_from`.

Các status:

| Status | Có vào production graph? | Ý nghĩa |
|---|---:|---|
| `candidate` | Không | Cần thêm kiểm tra hoặc manual review |
| `accepted` | Có | Qua rule mạnh và quality gates |
| `reviewed` | Có | Đã được người đánh giá xác nhận |
| `rejected` | Không | Bị chặn, có `rejection_reason` |

`confidence_tier` là nhãn quy trình, không phải xác suất đã được hiệu chuẩn.

## 9. Vai trò từng thành phần trong mã nguồn

### 9.1 Entry points và cấu hình chung

| Thành phần | Vai trò |
|---|---|
| `src/football_kg/cli.py` | Hợp đồng CLI thống nhất; điều phối các module nhưng không chứa thuật toán trích xuất chính |
| `src/football_kg/demo.py` | Ghép toàn pipeline bằng fixture offline; xuất dữ liệu demo riêng và kiểm tra integrity |
| `src/football_kg/config.py` | Đọc YAML qua Pydantic; kiểm tra kiểu/ngưỡng và cấm `use_llm=true` |
| `src/football_kg/logging_config.py` | Cấu hình log nhất quán từ `LOG_LEVEL` |
| `src/football_kg/__init__.py` | Metadata package và version |

`cli.py` là lớp orchestration: thay đổi thuật toán nên thực hiện trong module chuyên trách để
unit test được độc lập.

### 9.2 `models/` — hợp đồng dữ liệu

| File | Vai trò |
|---|---|
| `entity.py` | Schema node, chuẩn hóa roles, cấm ID/tên rỗng |
| `evidence.py` | Schema provenance; tạo evidence ID ổn định và kiểm tra offsets |
| `membership.py` | Schema roster membership và manager spell; sinh ID nguồn temporal |
| `relation.py` | Schema edge; chuẩn hóa teammate order, evidence lists và sinh `edge_id` |
| `enums.py` | Whitelist entity/relation/status/granularity và endpoint constraints |

Đây là biên kiểm soát chất lượng đầu tiên. Dữ liệu không qua model validation không nên đi
sâu hơn vào pipeline.

### 9.3 `ingestion/` — thu thập dữ liệu

| File | Vai trò |
|---|---|
| `mediawiki_client.py` | MediaWiki Action API, User-Agent bắt buộc, serial delay, retry/backoff, maxlag |
| `cache.py` | Cache JSON atomic theo key; tránh tải lại revision |
| `crawler.py` | Crawl danh sách title, checkpoint từng trang, tiếp tục khi một trang lỗi |
| `seed_discovery.py` | Frontier Club/Player/Coach, Agent, người liên quan và trang club-season; loại title đã crawl |

Ingestion không quyết định relation. Nhiệm vụ của nó là lấy dữ liệu có provenance và giữ khả
năng chạy lại.

### 9.4 `preprocessing/` — chuyển raw thành dữ liệu có cấu trúc

| File | Vai trò |
|---|---|
| `pipeline.py` | Điều phối đọc raw JSON và ghi `pages.jsonl` |
| `wiki_parser.py` | Tách sections/paragraphs và anchors; bỏ navigation/citation marker |
| `infobox_parser.py` | Đọc Senior/Managerial career, loan mark và khoảng năm |
| `agent_parser.py` | Nhận diện Agent và Person đích trong câu trợ lý/chiến thuật/mâu thuẫn |
| `roster_parser.py` | Tạo roster candidates từ squad tables; chưa tự xác nhận chúng |
| `text_cleaner.py` | Chuẩn Unicode, khoảng trắng và citation marker mà không làm mất negation |
| `time_normalizer.py` | Chuẩn mùa giải, half-open intervals và phép kiểm tra overlap |

Preprocessing không được xóa raw. Nếu parser thay đổi, có thể chạy lại từ raw mà không crawl.

### 9.5 `nlp/` — nhận diện và kiểm tra câu

| File | Vai trò |
|---|---|
| `pipeline.py` | Nạp `en_core_web_sm`; fallback tokenizer cho demo nếu model vắng mặt |
| `entity_linker.py` | `PhraseMatcher` theo alias; longest match thắng, alias trùng người bị bỏ unresolved |
| `matcher_rules.py` | Nạp YAML rules, biên dịch phrases thành spaCy matcher và trả rule metadata |
| `argument_extractor.py` | Chọn source/target/context quanh trigger, xử lý chiều câu bị động |
| `negation_filter.py` | Chặn negation, modality, rumour và câu hỏi |
| `context_validator.py` | Kiểm tra role, endpoint type và tín hiệu loan/tactical/football context |

Các lớp này tách nhau để lỗi entity linking không bị trộn với lỗi semantic hoặc sai chiều.

### 9.6 `extraction/` — tạo, suy diễn và kiểm định relation

| File | Vai trò |
|---|---|
| `resolver.py` | Chiến lược ID `wd:` → `enwiki:` → `unresolved:` và index alias |
| `structured_relations.py` | Chuyển Infobox career rows thành `PLAYED_FOR`, `LOANED_TO`, `MANAGED_CLUB` |
| `text_relations.py` | Ghép entity linker, matcher, semantic/context validation thành candidates |
| `teammate_inference.py` | Tạo teammate theo confirmed senior roster cùng mùa, aggregate theo CLB |
| `coach_player_inference.py` | Giao manager spell với roster bằng season/ngày |
| `deduplicator.py` | Gộp cùng `edge_id`, union evidence/rules/seasons, chọn status mạnh hơn |
| `quality_gates.py` | Kiểm tra orphan, self-loop, evidence, role endpoints và chọn production edges |
| `export_graph.py` | Xuất đồng bộ nodes/edges/evidence sang CSV/Parquet |

Hai inference module chỉ đọc facts đã chấp nhận. Chúng không được dùng chính derived edges để
suy ngược facts nguồn, nhờ đó tránh suy diễn vòng tròn.

### 9.7 `storage/` — lưu trữ và Neo4j

| File | Vai trò |
|---|---|
| `parquet_store.py` | Đọc/ghi CSV, Parquet, JSONL; bảo toàn list fields khi round-trip |
| `export_graph.py` | Public wrapper cho graph exporter |
| `neo4j_schema.cypher` | Unique constraint `entity_id` và indexes tên Person/Club |
| `neo4j_client.py` | Đọc credentials từ env, kiểm tra kết nối, chạy schema |
| `neo4j_importer.py` | Batch import idempotent, relation whitelist, labels và integrity queries |

Neo4j là tầng phục vụ truy vấn, không phải nơi duy nhất giữ dữ liệu. Pipeline phải xuất được
Parquet ngay cả khi database tắt.

### 9.8 `analysis/` — thuật toán và báo cáo mạng

| File | Vai trò |
|---|---|
| `projections.py` | Tạo ba projection có ngữ nghĩa: social, coach influence, club movement |
| `statistics.py` | Node/edge counts, components, isolates, density, degree và breakdown nguồn |
| `centrality.py` | Degree, betweenness và shortest path |
| `communities.py` | Louvain communities và modularity |
| `link_prediction_baseline.py` | Jaccard/Adamic–Adar candidates, không tạo production facts |
| `export_visuals.py` | Xuất biểu đồ đếm entity và relation |

Projection là lớp bảo vệ ý nghĩa: không trộn Player→Club với Coach→Coach rồi diễn giải một
điểm centrality chung.

### 9.9 `evaluation/` — human-in-the-loop

| File | Vai trò |
|---|---|
| `sampling.py` | Lấy mẫu phân tầng deterministic và tạo bảng review |
| `annotation_io.py` | Kiểm tra columns và nhãn annotation |
| `precision_report.py` | Micro/macro precision và Wilson interval |
| `error_analysis.py` | Nhóm lỗi theo relation type/reason để ưu tiên sửa rule |

Evaluation đo chất lượng; nó không tự sửa nhãn hoặc nâng candidate thành reviewed.

## 10. Vai trò các thư mục ngoài mã nguồn

### 10.1 `config/`

| File/thư mục | Vai trò |
|---|---|
| `project.yaml` | Scope mùa giải, ngưỡng chất lượng, crawl/NLP/inference/output settings |
| `seeds.yaml` | Trang mùa giải và nhóm live smoke |
| `entity_aliases.yaml` | Alias đặc biệt đã curate; không merge chỉ vì cùng tên |
| `stop_patterns.yaml` | Từ phủ định, modal, hypothetical và rumour |
| `rules/*.yaml` | 10 relation rule groups, pattern IDs, validation và publication policy |

### 10.2 `tests/`

| Thành phần | Vai trò |
|---|---|
| `fixtures/offline_demo.json` | Dữ liệu hư cấu duy nhất cho demo/test |
| `test_wiki_parser.py` | Infobox, Unicode, loan và sections |
| `test_entity_linker.py` | Longest alias và tên trùng |
| `test_rule_matcher.py` | Hướng quan hệ, chủ ngữ tiểu sử, career context và publication policy |
| `test_negation.py` | Negation, hypothetical và speculative news |
| `test_temporal_inference.py` | Cùng/khác mùa và manager overlap |
| `test_deduplication.py` | Gộp evidence và idempotency |
| `test_storage.py` | Round-trip CSV/Parquet |
| `test_graph_integrity.py` | Orphan endpoint và quality report |
| `test_pipeline_smoke.py` | Chạy end-to-end offline hai lần |

### 10.3 `scripts/`

| Script | Vai trò |
|---|---|
| `run_fixture_demo.sh/.ps1` | Điểm chạy demo tái lập trên Bash/PowerShell |
| `run_production_pipeline.sh` | Chuỗi lệnh production cơ bản sau khi dữ liệu temporal đã sẵn sàng |
| `check_neo4j_gds.sh` | Kiểm tra GDS; trả hướng dẫn NetworkX fallback nếu thiếu |

### 10.4 `docs/`

| Tài liệu | Khi nào đọc |
|---|---|
| `planning/PROJECT_PLAN.md` | Đặc tả đầy đủ và acceptance criteria |
| `WORKLOG.md` | Công việc hiện tại, blocker và verification log |
| `data/DATA_SOURCES.md` | Chính sách nguồn, crawl và bản quyền |
| `architecture/DATA_DICTIONARY.md` | Ý nghĩa field của nodes/edges/evidence |
| `architecture/RELATION_ONTOLOGY.md` | Định nghĩa và điều kiện 12 relation types |
| `architecture/NLP_RULES.md` | Nguyên tắc thiết kế rules và semantic filters |
| `quality/EVALUATION.md` | Sampling, annotation và precision protocol |
| `architecture/DATA_SNAPSHOT_ANALYTICS.md` | Snapshot, projection và thuật toán mạng |
| `architecture/HUONG_DAN_SU_DUNG_VA_KIEN_TRUC.md` | Hướng dẫn vận hành và kiến trúc tổng hợp |

## 11. Cách mở rộng hệ thống an toàn

### 11.1 Thêm cách diễn đạt cho relation hiện có

1. Thêm positive và negative fixture vào test.
2. Bổ sung phrase/pattern với `rule_id` versioned trong `config/rules/*.yaml`.
3. Nếu cần, cập nhật argument/context validator thay vì chọn hai entity đầu tiên.
4. Chạy `pytest -q`.
5. Chạy error analysis trên sample thật.
6. Chỉ nâng candidate sau khi precision không giảm nghiêm trọng.

Không dùng một keyword đơn lẻ để tạo relation phức tạp.

### 11.2 Thêm alias

Chỉ thêm alias khi có QID/page ID hoặc nguồn xác nhận. Hai người có cùng alias phải để
unresolved; không ép merge theo string.

### 11.3 Thêm relation type mới

Cần cập nhật đồng bộ:

- `RelationType` và endpoint mapping trong `models/enums.py`;
- rule/structured/inference module;
- Neo4j whitelist;
- ontology và data dictionary;
- positive/negative/integrity tests;
- metrics/reporting.

Không thay nghĩa một trong 12 type hiện có chỉ để tăng số populated types.

## 12. Xử lý lỗi thường gặp

### `Set WIKI_USER_AGENT...`

Nguyên nhân: chưa có `.env`, hoặc còn placeholder. Tạo `.env` và điền tên ứng dụng + liên hệ
thật. Không sửa code để bỏ kiểm tra này.

### `spaCy model en_core_web_sm unavailable`

```powershell
python -m spacy download en_core_web_sm
```

Fallback tokenizer đủ cho fixture, nhưng production cần model để có POS/DEP/NER.

### Không tìm thấy `pages.jsonl` hoặc `nodes.parquet`

Bạn đã chạy sai thứ tự. Chạy `preprocess`, sau đó `extract structured`, rồi mới `extract text`.

### Inference sinh 0 cạnh

Kiểm tra:

- file roster/spell có tồn tại;
- `squad_level=senior`;
- `roster_status=confirmed`;
- `club_id` giống nhau;
- season đúng dạng `YYYY/YY`;
- evidence refs không rỗng;
- manager role thuộc whitelist.

Không hạ điều kiện chỉ để tạo thêm cạnh.

### `validate` trả exit code 2

Mở `outputs/metrics/validation_summary.json`. Các lỗi thường gặp là orphan endpoint,
missing evidence, entity type mismatch hoặc duplicate edge chưa được chuẩn hóa.

### Không kết nối được Neo4j

```powershell
docker compose ps
docker compose logs neo4j
```

Kiểm tra Docker daemon, `NEO4J_URI`, mật khẩu và port 7687. Pipeline CSV/Parquet vẫn dùng được
khi Neo4j tắt.

### Relation hiếm không xuất hiện trong `edges`

Kiểm tra `candidates.parquet`. Nếu status là `candidate`/`rejected`, xem `rejection_reason`:
thường là endpoint chưa được crawl, thiếu role/context hoặc câu bị phủ định/giả định. Bấm
**Khám phá đợt tiếp** để resolve seed mới; không hạ quality gate chỉ để tăng số cạnh.

## 13. Checklist trước khi nộp hoặc bàn giao

- [ ] `python -m pytest -q` thành công.
- [ ] Demo chạy hai lần không đổi IDs/counts.
- [ ] `.env` và raw copyrighted data không nằm trong Git.
- [ ] Live crawl có revision/source metadata.
- [ ] Mọi production edge có evidence hoặc `derived_from` hợp lệ.
- [ ] Không có self-loop/orphan endpoint.
- [ ] `relation_summary.csv` khớp graph hoặc Neo4j counts.
- [ ] Các loại vắng dữ liệu được ghi rõ, không tạo giả.
- [ ] Precision chỉ được công bố khi có annotation thật.
- [ ] Tên thành viên và phân công là thông tin thật.
- [ ] Báo cáo phân biệt target KPI, fixture metrics và production results.

## 14. Lộ trình đọc tài liệu đề nghị

Người mới nên đọc theo thứ tự:

1. Tài liệu này để hiểu cách vận hành và kiến trúc.
2. `RELATION_ONTOLOGY.md` để hiểu điều kiện tạo cạnh.
3. `DATA_DICTIONARY.md` để đọc output.
4. `NLP_RULES.md` nếu sửa extraction.
5. `EVALUATION.md` trước khi công bố precision.
6. `DATA_SNAPSHOT_ANALYTICS.md` trước khi chạy centrality/community/link prediction.
7. `WORKLOG.md` để biết phần nào đã được chạy thật và phần nào còn blocker.
