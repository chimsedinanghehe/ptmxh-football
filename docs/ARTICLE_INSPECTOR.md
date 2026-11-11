# Kiểm tra một bài Wikipedia

Article Inspector thuộc **Phase 1: Ingestion / Discovery**. Công cụ nhận đúng một URL English
Wikipedia, đọc bài qua MediaWiki và giải thích từng đầu ra. Nó có hiển thị preview của Phase 2
để người dùng thấy parser đã chuẩn hóa bài như thế nào.

## Mở giao diện

Nhấp đúp `START_UI.bat`. Trình duyệt sẽ mở trực tiếp:

```text
http://127.0.0.1:8765/inspect
```

Nhập URL dạng:

```text
https://en.wikipedia.org/wiki/Pep_Guardiola
```

Sau đó nhấn **Phân tích bài này**.

## Các phần kết quả

- **Đọc bài**: title, page ID, revision ID, Wikidata ID và trạng thái cache.
- **Phân loại**: Person, Club hoặc Unknown cùng các role player, coach, agent.
- **Khám phá**: từng trang liên quan, rule tạo candidate và câu làm bằng chứng.
- **Facts đọc từ bảng**: sự nghiệp cầu thủ, sự nghiệp huấn luyện viên và roster.
- **Graph preview**: entity, relation và evidence có thể tạo chỉ từ bài đang xem.
- **Sections và đoạn văn**: kết quả tiền xử lý theo từng section Wikipedia.

Nếu graph preview có ít cạnh hơn số facts, điều đó không nhất thiết là lỗi. Một relation chỉ được
tạo khi endpoint liên quan đã đủ thông tin để materialize hoặc xác minh. Inspector sẽ vẫn hiển thị
facts và candidate để biết dữ liệu đã được parser nhìn thấy.

## An toàn dữ liệu

Inspector không ghi vào `data/raw`, `data/interim`, `data/processed`, checkpoint hoặc Neo4j.
MediaWiki response chỉ được dùng trong request hiện tại và cache chung để tránh tải lại cùng revision.
