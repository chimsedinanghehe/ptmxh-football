# Relation ontology

| Type | Direction | Publication gate |
|---|---|---|
| `PLAYED_FOR` | Player → Club | Infobox hoặc câu hoàn tất rõ ràng |
| `MANAGED_CLUB` | Coach → Club | Vai trò manager/head coach rõ ràng |
| `LOANED_TO` | Player → Club | Có tín hiệu cho mượn |
| `TRANSFERRED_TO` | Player → Club | Thương vụ hoàn tất; loại tin đồn/giả định |
| `TEAMMATE_OF` | Cặp Player đã chuẩn hóa | Cùng đội một đã xác nhận trong cùng mùa |
| `COACHED_PLAYER` | Coach → Player | Manager spell giao với roster đã xác nhận |
| `ASSISTANT_TO` | Coach → Coach | Câu nêu trực tiếp vai trò trợ lý/phó |
| `TACTICALLY_INFLUENCED_BY` | Coach → Coach | Câu có tín hiệu ảnh hưởng và ngữ cảnh chiến thuật rõ |
| `REPRESENTED_BY` | Player/Coach → Agent | Liên kết nêu trực tiếp agent/representation |
| `BROKERED_TRANSFER` | Agent → Player | Có thương vụ và CLB đích rõ |
| `CONFLICTED_WITH` | Player/Coach → Player/Coach | Sự kiện mâu thuẫn bóng đá được nêu trực tiếp |
| `LEFT_CLUB_DUE_TO_CONFLICT` | Player/Coach → Club | Có mâu thuẫn, hành động rời đi và người liên quan; có thể lưu CLB đến ở `context_club_id` |

Các luật mạnh, đủ endpoint/role/ngữ cảnh và không chứa phủ định, giả định hay tin đồn được tự
động gán `accepted`. Trường hợp thiếu đối số hoặc ngữ cảnh vẫn là `candidate`/`rejected`; việc
tự động chấp nhận không đồng nghĩa với tuyên bố precision ≥90% khi chưa có tập gán nhãn.

Không loại nào cho phép self-loop. Đồng xuất hiện, cảm xúc, cùng CLB ở hai thời kỳ khác nhau
hoặc việc từng làm trợ lý không tự suy ra một quan hệ chiến thuật khác.
