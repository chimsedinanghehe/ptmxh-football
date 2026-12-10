# API cho giao diện web

Tài liệu này dành cho người thay giao diện web (`apps/web`) bằng một giao diện khác. Mọi phép tính nằm ở backend FastAPI. Giao diện chỉ gọi các endpoint dưới đây và hiển thị JSON trả về, nên giao diện mới không cần chép lại logic nào.

## Chuyển sang giao diện mới

1. Chép hai file sau sang dự án mới. Hai file này không phụ thuộc React:
   - `apps/web/src/types.ts`: kiểu TypeScript của mọi response.
   - `apps/web/src/api.ts`: hàm gọi từng endpoint. Dòng `API_BASE` đọc `import.meta.env.VITE_API_URL`, chỉ chạy được trong Vite. Với framework khác, sửa dòng này thành địa chỉ backend.
2. Trỏ giao diện mới tới backend:
   - Dùng proxy `/api` tới `http://127.0.0.1:8000`, xem `apps/web/vite.config.ts`.
   - Hoặc đặt `VITE_API_URL=http://127.0.0.1:8000`, rồi thêm origin của giao diện mới vào biến `FOOTBALL_KG_CORS_ORIGINS` của backend.
3. Dựng lại từng màn hình theo bảng bên dưới. Mỗi màn hình hiện tại chỉ phụ thuộc `api.ts`, `types.ts` và `components/` dùng chung. Mở file trang tương ứng để xem cách dùng dữ liệu.

Khi backend đang chạy, schema đầy đủ có tại `http://127.0.0.1:8000/docs` (Swagger) và `http://127.0.0.1:8000/openapi.json`. Các công cụ như `openapi-typescript` sinh lại được `types.ts` từ `openapi.json`.

## Endpoint theo màn hình

| Màn hình (file hiện tại) | Endpoint |
|---|---|
| Tổng quan (`OverviewPage.tsx`) | `GET /api/overview`, `POST /api/analytics/run` |
| Khám phá thực thể (`NodeExplorerPage.tsx`) | `GET /api/search`, `GET /api/nodes/{id}`, `GET /api/nodes/{id}/graph`, `GET /api/edges/{id}` |
| Cộng đồng & insight (`CommunityExplorerPage.tsx`) | `GET /api/communities`, `GET /api/communities/flows`, `GET /api/communities/flows/detail`, `GET /api/communities/{id}/insights`, `GET /api/communities/{id}/graph`, `GET /api/insights/shared-players`, `GET /api/insights/recruitment-age` |
| Đường đi (`PathExplorerPage.tsx`) | `GET /api/paths` |
| Hỏi đáp AI (`InsightsPage.tsx`) | `GET /api/chat/status`, `POST /api/chat` |
| Thanh trạng thái | `GET /api/health` |

## Endpoint insight cầu thủ

Cả hai endpoint chỉ dùng cạnh `PLAYED_FOR` và `LOANED_TO` lấy từ infobox hoặc bảng đội hình trên trang CLB. Câu văn tự do bị bỏ qua vì bộ luật văn bản hay liên kết nhầm tên CLB. Mỗi response có trường `method_note`, câu giải thích phương pháp để giao diện hiển thị nguyên văn.

### `GET /api/insights/shared-players`

Các cặp CLB có nhiều cầu thủ từng thi đấu cho cả hai, xếp theo số cầu thủ chung.

| Tham số | Mặc định | Ý nghĩa |
|---|---|---|
| `club_id` | không có | Chỉ lấy các cặp có CLB này. Trả 404 nếu ID không tồn tại hoặc không phải CLB. |
| `community_id` | không có | Chỉ tính giai đoạn thi đấu ở CLB thuộc cộng đồng này. |
| `include_loans` | `true` | `false` thì chỉ tính `PLAYED_FOR`. |
| `min_shared` | `3` | Số cầu thủ chung tối thiểu. |
| `limit` | `20` | Số cặp tối đa, tối đa 100. |

Mỗi phần tử của `pairs` có hai CLB, `shared_count`, số cầu thủ của từng CLB, `jaccard` và `players`. Mỗi cầu thủ trong `players` kèm các giai đoạn ở từng CLB (`stints_at_a`, `stints_at_b`). Mỗi giai đoạn có `source_url` (trang nguồn) và `edge_id` (dùng với `GET /api/edges/{id}` để lấy câu dẫn chứng).

Danh sách đội hình trên trang CLB không ghi năm và không ghi cho mượn. Khi infobox của cầu thủ đã có giai đoạn ở CLB đó, backend bỏ bản ghi từ trang CLB, nên `include_loans=false` loại được cả các kỳ mượn chỉ được trang CLB liệt kê.

### `GET /api/insights/recruitment-age`

Tuổi cầu thủ lúc bắt đầu một giai đoạn `PLAYED_FOR`, gộp theo CLB.

| Tham số | Mặc định | Ý nghĩa |
|---|---|---|
| `from_year`, `to_year` | `2000`, `2025` | Chỉ tính các giai đoạn bắt đầu trong khoảng này. Trả 422 nếu `from_year > to_year`. |
| `min_signings` | `20` | CLB phải có ít nhất chừng này lượt, tối thiểu 4. |
| `limit` | `10` | Số CLB trong mỗi danh sách. |
| `examples` | `3` | Số cầu thủ ví dụ cho mỗi CLB. |

Một lượt là một giai đoạn thi đấu, nên một cầu thủ có thể có nhiều lượt ở cùng CLB. `overall_median_age` và `signings_used` tính trên mọi CLB, không áp ngưỡng `min_signings`. Mỗi CLB trong `youngest_clubs` và `oldest_clubs` có `median_age`, `q1_age`, `q3_age`, `signings` (số lượt), cùng các lượt trẻ nhất (`youngest`) và già nhất (`oldest`), mỗi lượt có `source_url`. Khi số CLB đủ điều kiện ít hơn `2 × limit`, hai danh sách có thể trùng nhau.

Code tính toán nằm ở `src/football_kg/analysis/insights.py`, gồm các hàm thuần không phụ thuộc FastAPI.

## Endpoint cộng đồng

Các endpoint này đọc kết quả Leiden của analytics batch và trả 409 khi snapshot chưa có analytics. Trang dùng chúng theo ba cấp: toàn mạng, một cộng đồng, một luồng giữa hai cộng đồng.

Một lượt di chuyển là hai giai đoạn `PLAYED_FOR` liên tiếp có ghi năm của cùng cầu thủ ở hai CLB khác nhau, lấy từ infobox hoặc trang CLB. Kỳ cho mượn và giai đoạn không ghi năm không được tính. Cộng đồng của lượt đó là cộng đồng của CLB cũ và CLB mới.

### `GET /api/communities`

Mỗi cộng đồng có `label` (ba CLB có PageRank cao nhất), `description` (đội tuyển quốc gia chiếm đa số, giải đấu chiếm ưu thế, thập niên) và `is_main`. Cộng đồng chính chứa ít nhất 1% số node; phần còn lại chủ yếu là node không có cạnh nào. `count`, `node_count` và `modularity` tính trên mọi cộng đồng; `main_count` và `main_node_count` chỉ tính cộng đồng chính.

### `GET /api/communities/flows`

Lượt di chuyển giữa mọi cặp cộng đồng. `pairs` liệt kê các cặp khác nhau, mỗi cặp có `moves`, `players` (số cầu thủ khác nhau) và `median_age`. `internal` cho số lượt ở lại trong từng cộng đồng. Tổng `moves` của `pairs` cộng tổng `internal` bằng `moves_total`. Tham số `limit` tùy chọn giới hạn số cặp.

### `GET /api/communities/flows/detail`

Các lượt từ cộng đồng `source` sang cộng đồng `target`, mới nhất trước, theo trang (`offset`, mặc định 0; `limit`, mặc định 20, tối đa 100). Trả 404 nếu một trong hai ID không tồn tại và 422 nếu hai ID trùng nhau.

`moves_total`, `players_total` và `median_age` khớp với cặp tương ứng trong `/api/communities/flows`. `reverse_moves` là số lượt theo chiều ngược lại. Mỗi lượt có CLB cũ, CLB mới, năm, tuổi và hai giai đoạn gốc (`left`, `joined`) kèm `source_url`. `careers` cho toàn bộ lịch sử thi đấu của các cầu thủ trong trang, tính cả cho mượn, mỗi giai đoạn kèm cộng đồng của CLB.

### `GET /api/communities/{id}/insights`

Cho một cộng đồng:

- `nationalities`, `leagues`: thành phần quốc tịch và giải đấu, tính trên các thành viên có thông tin trong infobox.
- `relation_types`: số cạnh có hai đầu trong cộng đồng, theo loại quan hệ.
- `moves_in`, `moves_out`, `moves_internal`, cùng tuổi trung vị lúc đến và lúc đi.
- `sources`, `destinations`: các cộng đồng gửi tới và nhận đi.
- `structural_bridges`: thành viên có từ 10 liên kết trở lên, xếp theo participation coefficient P = 1 − Σ(k_c/k)², trong đó k_c là số láng giềng thuộc cộng đồng c.
- `bridges`: cầu thủ từng chơi cho CLB thuộc từ ba cộng đồng trở lên.

Code tính toán nằm ở `src/football_kg/analysis/community_insights.py`.

