# Khảo sát relation trên snapshot Wikipedia đã preprocess

Ngày khảo sát: 2026-11-12  
Snapshot: `data/interim/pages.jsonl`, 499 trang  
Phạm vi: chỉ đọc dữ liệu và artifact hiện có; không chạy lại pipeline, không sửa
`data/interim`, `data/processed` hoặc Neo4j.

## 1. Cách đọc các con số

- **M — đo trực tiếp:** đếm từ snapshot/artifact hoặc từ một phép quét có tiêu chí quan
  hệ rõ ràng.
- **S — đo trên mẫu:** đánh giá thủ công bằng câu/trường bằng chứng trong dữ liệu đã
  preprocess. Đây là độ chính xác của mẫu, không phải độ chính xác đã kiểm chứng trên
  toàn corpus hay đối chiếu nguồn ngoài Wikipedia.
- **E — ước tính:** `số candidate × độ chính xác mẫu`, làm tròn đến candidate gần nhất.

Candidate của 12 relation hiện có được gộp và deduplicate trong bộ nhớ từ
`structured_candidates.parquet`, `text_candidates.parquet` và
`inferred_candidates.parquet`. Đếm bao gồm mọi trạng thái `accepted`, `candidate` và
`rejected`, vì mục tiêu là đánh giá đầu ra extraction trước quality gate.

“Đủ 2 endpoint” trong bảng nghĩa là cả `source_id` và `target_id` đều tra được trong
`nodes.parquet`; nó không khẳng định endpoint đã `accepted` hoặc quan hệ đúng ngữ nghĩa.

Với năm relation đề xuất, “candidate” là cặp khác nhau qua phép quét bảo thủ có cấu trúc
quan hệ, không phải đếm từ khóa:

- `PLAYED_FOR_NATIONAL_TEAM`: có động từ debut/represented/capped/played và tên đội
  tuyển; gồm cả cấp trẻ và senior, không tính call-up chưa ra sân.
- `PLAYED_FOR_YOUTH_CLUB`: có hành vi joined/played/developed và ngữ cảnh academy/youth;
  không chủ ý tính youth coach.
- `WON_TROPHY_WITH`: có hành vi won/lifted/helped/led/guided gắn với club và danh hiệu;
  không chủ ý tính giải thưởng cá nhân, chỉ vào chung kết hoặc thăng hạng.
- `MANAGED_BY`: đảo chiều xác định từ `MANAGED_CLUB`, tức Club → Coach.
- `SUCCEEDED_BY`: Predecessor coach → Successor coach từ câu thay thế/kế nhiệm có hai
  tên. Các hit thay cầu thủ, chủ tịch, nhà tài trợ… là lỗi và được phản ánh trong mẫu.

Mẫu dùng seed cố định `20261112` (nhóm quan hệ phổ biến dùng seed tách nhóm để tránh phụ
thuộc thứ tự). Lấy 20 candidate mỗi loại; nếu tổng số dưới 20 thì duyệt toàn bộ.

## 2. Kết quả so sánh

| Relation | Trang liên quan M | Candidate M | Đủ 2 endpoint M | Mẫu đúng S | Candidate hợp lệ E/M | Nguồn bằng chứng chính | Độ khó |
|---|---:|---:|---:|---:|---:|---|---|
| `PLAYED_FOR` | 424 | 1.761 | 1.761 | 17/20 (85%) | ≈1.497 E | Infobox senior career, current squad, prose | Thấp |
| `MANAGED_CLUB` | 127 | 539 | 539 | 19/20 (95%) | ≈512 E | Infobox managerial career, club manager, prose | Thấp |
| `LOANED_TO` | 352 | 1.406 | 1.406 | 16/20 (80%) | ≈1.125 E | Dòng `(loan)` trong infobox, câu “on loan” | Trung bình |
| `TRANSFERRED_TO` | 349 | 956 | 956 | 10/20 (50%) | ≈478 E | Prose signed/joined/transferred | Cao |
| `TEAMMATE_OF` | 21 | 318 | 318 | 20/20 (100%) | ≈318 E | Hai roster membership cùng club-season | Trung bình |
| `COACHED_PLAYER` | 22 | 63 | 63 | 20/20 (100%) | ≈63 E | Manager spell giao với roster club-season | Trung bình |
| `ASSISTANT_TO` | 24 | 28 | 28 | 16/20 (80%) | ≈22 E | Prose assistant/deputy | Trung bình–cao |
| `TACTICALLY_INFLUENCED_BY` | 9 | 18 | 18 | 14/18 (77,8%) | 14 M | Prose tactical/style/mentor | Cao |
| `REPRESENTED_BY` | 8 | 9 | 9 | 8/9 (88,9%) | 8 M | Agent anchor và prose representation | Trung bình |
| `BROKERED_TRANSFER` | 4 | 13 | 13 | 11/13 (84,6%) | 11 M | Prose brokered/negotiated/arranged | Cao |
| `CONFLICTED_WITH` | 8 | 11 | 11 | 8/11 (72,7%) | 8 M | Prose dispute/clash/falling out | Cao |
| `LEFT_CLUB_DUE_TO_CONFLICT` | 1 | 1 | 1 | 1/1 (100%) | 1 M | Câu nhân quả + club trước đó | Rất cao |
| **`PLAYED_FOR_NATIONAL_TEAM` đề xuất** | **230** | **357** | **40** | **14/20 (70%)** | **≈250 E** | Prose international/debut/caps; international infobox đã bị bỏ khỏi preprocess | Cao |
| **`PLAYED_FOR_YOUTH_CLUB` đề xuất** | **138** | **152** | **152** | **16/20 (80%)** | **≈122 E** | Prose academy/youth; youth infobox đã bị bỏ khỏi preprocess | Trung bình–cao |
| **`WON_TROPHY_WITH` đề xuất** | **84** | **125** | **125** | **14/20 (70%)** | **≈88 E** | Prose thắng danh hiệu; danh sách honours không được preprocess | Rất cao |
| **`MANAGED_BY` đề xuất** | **127** | **539** | **539** | **19/20 (95%)** | **≈512 E** | Đảo chiều `MANAGED_CLUB` | Rất thấp nhưng dư thừa |
| **`SUCCEEDED_BY` đề xuất** | **39** | **67** | **1** | **12/20 (60%)** | **≈40 E** | Prose club history, replaced/succeeded/took over | Rất cao |

Lưu ý cho năm dòng đề xuất: số trang/candidate là **M của phép quét khảo sát**, không phải
số output mà pipeline hiện có. Cột E không nên dùng như cam kết production; mẫu 20 nhỏ và
candidate không độc lập hoàn toàn theo page.

## 3. Kết quả duyệt mẫu thủ công

Các quyết định được đưa ra từ bằng chứng đã lưu, không chỉ từ tên rule hay trạng thái mà
pipeline gán.

### Relation hiện có

- `PLAYED_FOR`: 17/20 đúng. Ba lỗi gồm câu nói về anh/em sinh đôi, target là page mùa
  giải thay vì club, và câu trẻ em có target bị linker chọn sai.
- `MANAGED_CLUB`: 19/20 đúng. Một lỗi lấy cầu thủ trong câu nói “managed by Martin
  O'Neill” làm manager của Celtic.
- `LOANED_TO`: 16/20 đúng. Lỗi chủ yếu do rule `joined` bắt chuyển nhượng thường, academy
  hoặc chủ thể khác trong câu.
- `TRANSFERRED_TO`: 10/20 đúng. Sáu lỗi rõ ràng là loan bị gán thành transfer; các lỗi còn
  lại do academy, chủ thể khác và target lấy từ ngữ cảnh xa.
- `TEAMMATE_OF`: 20/20 đúng trên bằng chứng cùng roster và season.
- `COACHED_PLAYER`: 20/20 đúng trên giao manager spell–roster.
- `ASSISTANT_TO`: 16/20 đúng. Lỗi gồm đảo chiều assistant, nhận “vice-captain/deputy” là
  trợ lý HLV, target là club và một câu chỉ nói đang tìm trợ lý chứ chưa xác nhận bổ nhiệm.
- `TACTICALLY_INFLUENCED_BY`: 14/18 đúng. Bốn lỗi lấy club/khái niệm `Total Football`
  làm Person hoặc nhầm ảnh hưởng man-management thành ảnh hưởng chiến thuật.
- `REPRESENTED_BY`: 8/9 đúng. Một lỗi dùng node nghề nghiệp chung `Sports agent` làm
  agent cụ thể.
- `BROKERED_TRANSFER`: 11/13 đúng. Hai lỗi linker chọn `Portuguese` thay vì cầu thủ được
  chuyển và gán giao dịch của người khác cho Jorge Mendes.
- `CONFLICTED_WITH`: 8/11 đúng. Ba lỗi chọn người chỉ can ngăn vụ va chạm, chọn club
  management thay Person và lấy nhà tài trợ cricket ngoài miền bóng đá.
- `LEFT_CLUB_DUE_TO_CONFLICT`: mẫu duy nhất có chuỗi nhân quả hợp lệ.

### Relation đề xuất

- `PLAYED_FOR_NATIONAL_TEAM`: 14/20 đúng. Lỗi lớn nhất là cùng surface “France/England/US”
  trỏ nhiều cấp đội tuyển, làm câu U16/U21 bị gắn vào đội senior; một trang cricket lọt
  frontier. Việc có 357 hit nhưng chỉ 40 cặp resolve vào node hiện tại cho thấy entity
  coverage là nút thắt chính.
- `PLAYED_FOR_YOUTH_CLUB`: 16/20 đúng. Lỗi là câu về anh trai, academy của đối thủ, youth
  coach chứ không phải youth player và một ca 16 tuổi không nói rõ đội trẻ.
- `WON_TROPHY_WITH`: 14/20 đúng. Lỗi gồm giải thưởng cá nhân, thăng hạng/trụ hạng, chỉ
  vào chung kết, club đối thủ và danh hiệu của người thân. Schema hiện chưa có nơi giữ
  trophy, season hoặc vai trò player/coach trong sự kiện.
- `MANAGED_BY`: dùng lại 20 cặp đảo chiều của mẫu `MANAGED_CLUB`, nên cùng kết quả 19/20.
  Relation không bổ sung fact mới và có thể truy vấn bằng chiều ngược của edge hiện tại.
- `SUCCEEDED_BY`: 12/20 đúng. Lỗi chủ yếu là thay cầu thủ/chủ tịch/nhà tài trợ và chọn sai
  hướng trong câu nhiều mệnh đề. Chỉ 1/67 cặp có cả hai Person node hiện tại, dù 67 cặp
  đều có hai tên bề mặt.

## 4. Đánh giá triển khai

### Nên ưu tiên

1. `PLAYED_FOR_YOUTH_CLUB`: độ phủ khá, endpoint club đã có đủ và precision mẫu 80%.
   Tuy nhiên cần lấy youth career rows từ infobox để vượt giới hạn của prose.
2. `PLAYED_FOR_NATIONAL_TEAM`: giá trị cao và có 230 trang liên quan, nhưng phải parse
   international career table và mô hình hóa `team_level` đúng Uxx/senior trước khi bật.
3. `WON_TROPHY_WITH`: chỉ nên làm sau khi có mô hình Trophy/Event; edge Person→Club đơn
   thuần làm mất tên danh hiệu và dễ gộp sai nhiều mùa.

### Không nên thêm như edge vật lý ngay

- `MANAGED_BY` là inverse của `MANAGED_CLUB`; nên truy vấn reverse hoặc expose trong API,
  tránh lưu hai edge cùng một fact.
- `SUCCEEDED_BY` cần entity coverage cho manager lịch sử, coreference và phân loại vai trò
  thay thế. Với 1/67 cặp resolve đầy đủ, thêm rule ngay lúc này sẽ tạo phần lớn endpoint
  chưa dùng được.

### Vấn đề hiện hữu cần lưu ý

- Rule `joined` đang quá rộng cho cả `LOANED_TO` và `TRANSFERRED_TO`; sample cho thấy đây
  là nguồn false positive lớn nhất.
- `nodes.parquet` có ID cho mọi candidate hiện có, nhưng nhiều node chỉ ở trạng thái
  `candidate`; kiểm tra endpoint tồn tại không thay thế kiểm tra type, role và chủ thể câu.
- Preprocess hiện chủ động bỏ qua `youth career`, `international career`, medal/honours
  trong infobox và chỉ giữ paragraph. Đây là lý do ba relation đề xuất phải dựa nhiều vào
  prose và không đạt coverage cấu trúc tối đa.
