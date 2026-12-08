# Data Snapshot, Analytics và Neo4j Query Layer

## Luồng chuẩn

```text
data/processed/*.parquet
  -> snapshot build
  -> data/snapshots/<snapshot_id>/
  -> analyze batch
  -> node_metrics.parquet
  -> neo4j sync
  -> Neo4j query layer
```

`data/processed` là đầu ra pipeline. Snapshot là bản phát hành chỉ chứa node và edge có
`verification_status=accepted`; evidence được rút gọn còn các dòng được accepted edge tham
chiếu. Candidate, reviewed và rejected không đi vào snapshot.

## Data contract

Mỗi snapshot có `manifest.json` gồm contract version, `snapshot_id`, row counts, schema
fingerprint, checksum từng file và kết quả kiểm tra integrity. `snapshot_id` là SHA-256 rút
gọn của nội dung canonical của nodes, edges và evidence, nên không phụ thuộc thời gian tạo.

Validation dừng ngay khi có ID trùng, accepted edge mồ côi, evidence ref thiếu, schema sai,
checksum sai hoặc dữ liệu không còn khớp `snapshot_id`.

## Analytics batch

Projection `accepted_entity_graph` dùng toàn bộ accepted nodes/edges và không có trọng số:

- Directed simple graph: PageRank, `alpha=0.85`.
- Undirected simple graph: degree, degree centrality, core number và Leiden.
- Parallel relations giữa cùng một cặp node được collapse trong projection; dữ liệu edge gốc
  không bị thay đổi.
- Leiden dùng `RBConfigurationVertexPartition`, seed mặc định `42`, resolution `1.0`;
  community ID được đánh lại theo thứ tự
  entity ID để ổn định giữa các lần chạy cùng dữ liệu.

Kết quả node nằm trong `node_metrics.parquet`; modularity, tham số thuật toán và thống kê
projection nằm trong `analytics_manifest.json`.

Các projection chuyên biệt giữ đúng hướng và loại quan hệ:

- `social_people`: `TEAMMATE_OF`, `COACHED_PLAYER`, `ASSISTANT_TO`; dùng cho degree,
  betweenness, Louvain và shortest path.
- `coach_influence`: `ASSISTANT_TO`, `TACTICALLY_INFLUENCED_BY`; giữ hướng cạnh.
- `club_movement`: giữ riêng các cạnh Player/Coach → Club.

NetworkX là fallback bắt buộc. Link prediction chỉ tạo candidate, không tạo production fact.
Đánh giá theo thời gian phải dựng train graph trước cutoff để tránh data leakage.

## Neo4j

`neo4j sync` nhập accepted entities, domain relationships, evidence, node metrics và một node
`GraphSnapshot` đang active. `Neo4jQueryService` cung cấp search, neighborhood 1–2 hop,
multi-hop tối đa 4 hop và evidence theo edge ID. Parquet snapshot vẫn là nguồn sự thật;
Neo4j có thể xóa và dựng lại.

## Lệnh chạy

```powershell
python -m football_kg.cli snapshot build
python -m football_kg.cli analyze batch
python -m football_kg.cli snapshot validate
python -m football_kg.cli neo4j sync --replace
```

Lệnh cuối cần Neo4j đang chạy và các biến `NEO4J_URI`, `NEO4J_USER`, `NEO4J_PASSWORD`.
