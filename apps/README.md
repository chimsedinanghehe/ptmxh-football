# Applications

Thư mục này dành cho các ứng dụng sản phẩm có vòng đời build riêng với package Python.

`apps/web/` là frontend React/TypeScript của Football Network Explorer. Ứng dụng có các màn
hình Overview, Node Explorer, graph Cytoscape, Multi-hop Explorer và trạng thái
loading/error/empty. Các analytics chưa được batch sẵn và AI Insights được hiển thị là
placeholder, không dùng dữ liệu giả.

Chạy backend từ repository root:

```powershell
python -m football_kg.cli snapshot build
python -m football_kg.cli analyze batch
python -m football_kg.api
```

Sau đó chạy frontend:

```powershell
Set-Location apps/web
npm install
npm run dev
```

Vite phục vụ frontend tại `http://127.0.0.1:5173` và proxy `/api` tới FastAPI tại
`http://127.0.0.1:8000`. Backend chỉ đọc `data/processed/*.parquet`, hoàn toàn tách khỏi
pipeline console trong `src/football_kg/console/`. FastAPI ưu tiên snapshot được trỏ bởi
`data/snapshots/latest.json`; đặt `FOOTBALL_KG_SNAPSHOT_DIR` để dùng snapshot ở vị trí khác.
