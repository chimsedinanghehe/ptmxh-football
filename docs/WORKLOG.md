# Nhật ký công việc

## Công việc hiện tại

| ID | Công việc | Ưu tiên | Trạng thái | Điều kiện hoàn thành |
|---|---|---:|---|---|
| `DOC-001` | Dọn tài liệu và tạo worklog | P1 | done | Không còn liên kết tới tài liệu đã xóa |
| `DATA-001` | Đối chiếu processed data với active snapshot | P1 | todo | Xác định đúng snapshot và quy trình publish |
| `CHAT-001` | Siết điều kiện `fully_grounded` | P1 | done | Fact thiếu citation không được báo fully grounded |
| `CHAT-003` | Chuyển truy xuất chatbot sang Neo4j | P1 | done | Active snapshot khớp, relation thiếu evidence bị loại |
| `CHAT-004` | Nhận diện ý định và tên gần đúng trước truy xuất | P1 | done | Tên sai chính tả, câu diễn đạt lại và yêu cầu xác nhận tên mơ hồ qua kiểm thử API |
| `CHAT-005` | Rà soát phân loại dự phòng với LLM thật | P2 | todo | Giải thích và kiểm thử ca diễn đạt tự do vẫn trả thiếu dẫn chứng trên OpenRouter |
| `CHAT-006` | Tra chỉ số theo chiều ngược và giữ phạm vi hội thoại | P1 | done | Xếp tăng dần, đảo đúng danh sách trước, lọc theo bậc và phạm vi đồng đội qua kiểm thử Neo4j |
| `CHAT-007` | Chạy đủ 100 kịch bản và sửa lỗi truy xuất/ngữ cảnh | P1 | done | So sánh kết quả trước và sau trên cùng snapshot, để riêng ca còn thiếu dữ liệu |
| `CHAT-008` | Tách liên kết gián tiếp khỏi đồng đội và tra đúng theo CLB/mùa | P1 | done | Messi–Ronaldo không bị diễn giải là từng đá cùng PSG, Haaland trả đồng đội đúng CLB và nguồn đúng mùa |
| `CHAT-009` | Đối chiếu hồ sơ cho câu hỏi hai cầu thủ cùng thi đấu ở CLB nào | P1 | done | Tách CLB trùng thời gian, trùng tên CLB nhưng khác giai đoạn, và chưa ghi nhận CLB chung |
| `DATA-002` | Rà soát relation sai trong accepted graph | P1 | todo | Có test và loại được relation sai đã biết |
| `CHAT-002` | Thêm lựa chọn model chatbot | P2 | todo | Chọn model hợp lệ mà không lộ API key |
| `TEST-001` | Chạy lại toàn bộ test | P2 | todo | Dev dependencies đầy đủ và test pass |
| `TEST-002` | Tạo bộ 100 kịch bản người dùng | P1 | done | Đủ sáu nhóm với 30 ca tiếp nối, kiểm tra danh mục và chạy nhóm đại diện |
| `REPORT-001` | Cập nhật báo cáo theo snapshot cuối | P2 | todo | Số liệu kèm snapshot ID và lệnh kiểm chứng |

## Nhật ký

### 2026-12-05

- Hoàn thành `CHAT-004`. Chatbot dùng luật YAML trước, gọi LLM khi chưa nhận diện được ý định hoặc tên. Ý định của LLM được đối chiếu cấu hình và tên được xác thực trên danh mục tên chuẩn, bí danh của snapshot Neo4j.
- Tên chưa rõ được đưa ra để người dùng xác nhận ngay trong chat. API tra lại câu gốc với ID đã chọn. Câu hỏi nối như “anh ấy” có thể dùng lượt trước nếu chỉ nhận ra một thực thể.
- Kiểm chứng trên Neo4j snapshot `44f8ed7df757859b` qua `/api/chat`, dùng phản hồi model mô phỏng. `Rivlado`, `Lionel Mesi`, `Lionle Mesi` và `Mesi` được gắn đúng ID, có dẫn chứng. Câu hỏi `Ronaldo` yêu cầu chọn trước, sau khi chọn Cristiano Ronaldo thì trả về kết quả có dẫn chứng.
- Kiểm thử tập trung `test_chat_vietnamese_intents.py`, `test_chat_analytics.py`, `test_api.py` và `test_neo4j_snapshot.py` đạt 33 test. Kiểm tra kiểu TypeScript và Ruff đạt.
- `pytest` toàn dự án còn 115 lỗi, 471 test qua. Lỗi nằm ở kiểm toán dữ liệu/ngữ nghĩa và một ca luật `ASSISTANT_TO`. Để lại cho `DATA-002` và `TEST-001`.
- Kiểm thử tiếp với OpenRouter `google/gemma-3-4b-it` và cùng snapshot `44f8ed7df757859b`. Câu “lionel mesi thi đấu cho clb nào” gửi vào API cổng 8000 đang chạy bản cũ trả `insufficient_evidence` và nhận nhầm thêm Christoph Daum, Ferdinand Daučík. Mã mới chạy riêng nhận đúng Lionel Messi, trả `fully_grounded` với 4 nguồn. Phiên cổng 8000 cần được khởi động lại để nạp bản mới.
- Với model thật, câu “Rivlado từng đá cho CLB nào?” có dẫn chứng. Câu “Những đội bóng nào từng có Rivlado trong đội hình?” vẫn trả `insufficient_evidence` dù nhận đúng Rivaldo. Chuyển ca này sang `CHAT-005` để chẩn đoán riêng.
- `TEST-002`: thêm `tests/fixtures/chat_user_scenarios.yaml` và `tests/test_chat_user_scenarios.py`, giữ `tests/test_chat_queries_100.py`. Danh mục có 100 câu khác nhau, 30 ca tiếp nối, có ca phát lại hội thoại thật. Chấm tự động các điều kiện có thể đối chiếu với ID, loại quan hệ, số liệu và tệp Parquet. Các khẳng định tự do vẫn cần đọc lại cùng nguồn.
- `CHAT-006`: Neo4j truy vấn PageRank và degree theo chiều tăng dần, giữ phạm vi người/CLB/đồng đội khi xác định được, tra ngược đúng giá trị bậc và đảo thứ tự danh sách đã trả. Giữ bộ lọc CLB khi hỏi “Thế còn Neymar?” và trả trực tiếp số lượng quan hệ đồng đội từ thống kê.
- Với snapshot `44f8ed7df757859b` và OpenRouter `google/gemma-3-4b-it`, thử 17 kịch bản đại diện. Các ca đảo chiều đạt, bậc 126 trả Aston Villa và Sunderland, câu đếm đồng đội trả 6.107. Lượt nhóm đạt 16/17 kịch bản, ca F02 gặp HTTP 502 và đạt khi chạy lại riêng. Các test tập trung và kiểm tra danh mục đạt 35 test. Chưa chạy toàn bộ 100 kịch bản với model thật.
- Kiểm tra thêm các đội/người được nêu trong câu trả lời về một chủ thể so với quan hệ có nguồn trong Parquet. Chạy lại 5 kịch bản liên quan và kiểm tra danh mục, đạt 6 test.
- Khi đọc câu trả lời F02, một số nút mùa giải Manchester City xuất hiện như tên CLB vì snapshot chứa cạnh `MANAGED_CLUB` tới các nút đó. Để lại vấn đề chất lượng dữ liệu cho `DATA-002`.
- `CHAT-007`: chạy toàn bộ 100 kịch bản với Neo4j snapshot `44f8ed7df757859b` và OpenRouter `google/gemma-3-4b-it`. Lượt gốc đạt 40/100, lượt sửa đầu đạt 74/100. Đã bổ sung bí danh và tách tên rút gọn, giữ các tham chiếu hội thoại, phân biệt cạnh trực tiếp với đường đi, kiểm tra điều kiện thời gian và bỏ các nút mùa giải khỏi kết quả hỏi CLB. Số đồng đội được đếm theo ID duy nhất.
- Không sửa snapshot trong lượt này. Các nút CLB chưa có trường `country`; câu hỏi lọc theo quốc gia chỉ dùng được khi câu nguồn xác nhận vị trí của CLB. Không có cạnh `TRANSFERRED_TO` từ Bruno Fernandes đến Manchester United hay cạnh `TEAMMATE_OF` giữa Bruno Fernandes và Cristiano Ronaldo trong snapshot này.
- Kết quả lượt chạy đầy đủ sau sửa là 84/100, gồm 30/30 ca tiếp nối. Hai ca N05 và G04 đạt khi chạy lại sau khi gộp tên có chữ gõ sai và lấy số cộng đồng trực tiếp từ thống kê Neo4j. 38 test tập trung, Ruff và `git diff --check` đạt. Còn 14 ca chưa đạt kỳ vọng: D08, D09, D11–D16, D19, D20, D24, D30, C04 và C10. D16 cần hỏi lại Henry nào. Các ca còn lại thiếu dữ liệu quốc gia hoặc bằng chứng quan hệ và thuộc phạm vi `DATA-002`.
- `CHAT-008`: kết quả đường gián tiếp do backend diễn giải theo chiều, loại và nguồn của từng cạnh. Test hồi quy cấp model cho sẵn khẳng định sai về Messi–Ronaldo gắn `[1, 2]` và xác nhận nhánh đường gián tiếp không sử dụng câu đó.
- Truy vấn đồng đội lọc cạnh `TEAMMATE_OF` theo `context_club_id`; nguồn dẫn mùa giải phải khớp với mùa được nêu. Nếu chỉ có mốc năm thi đấu cùng CLB, nhánh dự phòng trả `partially_grounded` và không suy ra họ cùng đội hình hoặc cùng ra sân.
- Đạt 41 test tập trung và 10/10 ca qua cổng giao diện trên snapshot `44f8ed7df757859b`. Messi–Ronaldo hiện đường gián tiếp 3 bước; Messi tại PSG có 7 hồ sơ chồng mốc năm; Haaland tại Man City trả 21 đồng đội, riêng 2022/23 trả 10 người với nguồn đội hình 2022/23. Ca Ronaldo ở PSG và ca Haaland–De Bruyne ở Chelsea báo chưa đủ dữ liệu. Đã nạp bản sửa vào FastAPI.
- `CHAT-009`: tái hiện nguyên văn hai câu qua API đang chạy ở cổng giao diện, gồm bước xác nhận Cristiano Ronaldo. Cả hai trước sửa báo thiếu dữ liệu vì chỉ truy vấn cạnh đồng đội trực tiếp. Bổ sung đối chiếu các cạnh `PLAYED_FOR`/`LOANED_TO` có nguồn và mốc năm khi thiếu cạnh đồng đội.
- Sau khởi động lại FastAPI, đạt 5/5 phép thử với snapshot `44f8ed7df757859b`: Cristiano Ronaldo–Messi chưa ghi nhận CLB chung, Ronaldinho–Messi chồng mốc năm 2004–2008 tại Barcelona, Rivaldo–Beckham cùng có hồ sơ AC Milan nhưng khác giai đoạn, Haaland–De Bruyne có chứng cứ đồng đội tại Manchester City, và đường gián tiếp Messi–Ronaldo vẫn hiển thị đúng. 44 test tập trung đạt. Kiểm chứng qua API của giao diện vì môi trường không mở được trình duyệt điều khiển.

### 2026-11-29

- Tạo launcher khởi động Neo4j, FastAPI và React/Vite.
- Xác nhận API và chatbot OpenRouter hoạt động end-to-end.
- Phát hiện active API snapshot và `outputs/metrics` đang có số liệu khác nhau; tạo `DATA-001`.
- Loại tài liệu trùng/lỗi thời và dùng file này làm nguồn trạng thái duy nhất.
- Kiểm chứng: không còn tham chiếu file đã xóa, không có Markdown link cục bộ bị hỏng và
  `git diff --check` thành công.
- Chuyển chatbot sang truy xuất active snapshot Neo4j; cấu hình retrieval/generation đặt tại
  `config/chat.yaml`, prompt ngắn đặt tại `config/chat_prompt.txt`.
- Siết `fully_grounded` bằng citation thực sự xuất hiện trong câu trả lời; kiểm tra tập trung
  đạt 11 test và truy vấn live snapshot `2fa6c9e36b8c5147` thành công.

## Quy ước

- Trạng thái: `todo` → `doing` → `blocked` hoặc `done`.
- Chỉ đánh dấu `done` khi có test, commit hoặc kết quả kiểm chứng.
- Số liệu graph phải ghi nguồn và snapshot ID; không dùng số cũ như trạng thái hiện tại.
- Mỗi phiên chỉ cập nhật việc đã làm, bằng chứng, blocker và bước tiếp theo.
