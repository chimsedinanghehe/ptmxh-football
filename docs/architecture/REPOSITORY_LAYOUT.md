# Cấu trúc repository

Repository được tổ chức như một modular monorepo. Lõi Python, ứng dụng vận hành, dữ liệu,
tài liệu và báo cáo có ranh giới riêng nhưng cùng thay đổi theo một schema graph.

```text
.
├── apps/                       # Ứng dụng sản phẩm độc lập; frontend mới đặt tại đây
├── config/                     # Cấu hình pipeline và rule extraction
├── data/                       # raw → interim → processed → accepted snapshots
├── docs/                       # Tài liệu phân nhóm theo mục đích
├── outputs/                    # Metrics, plots, annotations và log sinh ra
├── report/                     # Báo cáo LaTeX
├── scripts/                    # Script vận hành và demo đa nền tảng
├── src/football_kg/
│   ├── analysis/               # Projection và thuật toán NetworkX
│   ├── api/                    # FastAPI read-only cho ứng dụng sản phẩm
│   ├── console/                # Console cục bộ để chạy/kiểm tra pipeline
│   ├── evaluation/             # Sampling và đánh giá thủ công
│   ├── extraction/             # Trích xuất và quality gates
│   ├── ingestion/              # MediaWiki, cache và discovery
│   ├── inspection/             # Kiểm tra bài viết riêng lẻ
│   ├── models/                 # Hợp đồng Entity/Relation/Evidence
│   ├── nlp/                    # Entity linking và rule matching
│   ├── preprocessing/          # Parse và chuẩn hóa dữ liệu nguồn
│   └── storage/                # Parquet và Neo4j
└── tests/                      # Kiểm thử Python hiện tại
```

## Quy ước

- Không đặt business logic trong `apps/` hoặc `console/`; các lớp này chỉ gọi vào package lõi.
- Không đưa LLM vào `extraction/`. GraphRAG trong tương lai phải là tầng truy vấn/diễn giải riêng.
- `data/processed` là đầu ra pipeline; `data/snapshots` là accepted contract bất biến cho ứng
  dụng và Neo4j. `outputs/` chỉ chứa artifact dẫn xuất.
- File cấu hình dùng đường dẫn tương đối từ repository root.
- `football_kg.webapp` chỉ là entry point tương thích; code console mới nằm trong
  `football_kg.console`.
