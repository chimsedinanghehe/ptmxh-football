"""Câu trả lời cố định (tiếng Việt) của chatbot.

Gom về một chỗ để logic không lẫn với văn bản hiển thị, và để đổi giọng văn
hoặc ngôn ngữ mà không phải sửa luồng xử lý.
"""

from __future__ import annotations

from collections.abc import Sequence


# --- Hỏi lại / làm rõ -------------------------------------------------------

ASK_WHICH_PERSON = "Bạn đang nói tới cầu thủ nào?"
ASK_WHICH_CLUB = "Bạn đang nói tới CLB nào?"
ASK_WHICH_SOURCE = "Bạn đang nhắc tới nguồn trong câu trả lời nào?"
ASK_COMPARISON_ENTITIES = "Bạn muốn so sánh chỉ số của những cầu thủ hoặc CLB nào?"
ASK_ENTITY_NAME = (
    "Mình chưa xác định được cầu thủ, HLV hoặc CLB cần tra. Bạn ghi rõ tên giúp mình nhé."
)
METRIC_CLARIFICATIONS = {
    "metric": "Bạn muốn xếp theo PageRank hay số kết nối?",
    "scope": "Bạn muốn xếp hạng trong nhóm nào?",
    "list": "Bạn muốn đảo thứ tự danh sách nào? Bạn gửi lại các mục giúp mình nhé.",
}


def ask_which_entity(names: Sequence[str]) -> str:
    return f"Bạn đang hỏi về ai trong số này? {', '.join(names)}."


def missing_mention(mention: str) -> str:
    return f"Mình chưa tìm thấy tên khớp với ‘{mention}’. Bạn kiểm tra lại tên nhé."


# --- Ngoài phạm vi dữ liệu --------------------------------------------------

UNSUPPORTED_REQUEST = (
    "Mình chưa xác định được yêu cầu có thể tra trong đồ thị bóng đá. "
    "Bạn diễn đạt lại câu hỏi giúp mình nhé."
)
NO_MATCH_STATISTICS = "Dữ liệu hiện tại không có tỷ số hoặc thống kê bàn thắng để trả lời."
NO_CLUB_COUNTRY_EVIDENCE = "Snapshot hiện tại chưa có đủ dẫn chứng về quốc gia của các CLB này."


# --- Chỉ số mạng -------------------------------------------------------------

NO_METRIC_MATCH = "Snapshot hiện tại không có thực thể khớp điều kiện."


def metric_row(index: int, name: str, metric: str, value: float) -> str:
    shown = f"PageRank {float(value):.10g}" if metric == "pagerank" else f"{int(value)} kết nối"
    return f"{index}. {name} có {shown}."


def metric_truncated(limit: int) -> str:
    return f"Mình hiển thị {limit} kết quả đầu. Vẫn còn kết quả cùng giá trị."


def metric_label(metric: str) -> str:
    return "PageRank" if metric == "pagerank" else "bậc kết nối"


def metric_missing(label: str, names: Sequence[str]) -> str:
    return f"Snapshot chưa có {label} của {', '.join(names)} để so sánh."


def metric_tie(names: str, label: str, value: float) -> str:
    return f"{names} có cùng {label} ({value:.10g})."


def pagerank_floor_tie(names: str, value: float) -> str:
    return (
        f"{names} cùng có PageRank {value:.10g}, mức thấp nhất trong snapshot mà nhiều thực thể "
        "khác cũng có, nên PageRank không phân biệt được họ. "
        "Bạn có thể so sánh bậc kết nối thay thế."
    )


def metric_leader(names: str, label: str, verb: str, rows: str) -> str:
    return f"{names} có {label} {verb}.\n{rows}"


# --- Đồng đội / snapshot / nguồn ---------------------------------------------

def teammate_total(name: str, total: int) -> str:
    return f"{name} có {total} đồng đội được ghi nhận."


def teammate_people(count: int) -> str:
    formatted = f"{count:,}".replace(",", ".")
    return f"Có {formatted} người khác nhau xuất hiện trong các quan hệ đồng đội."


def snapshot_date(created: str | None) -> str:
    prefix = f"Bản dữ liệu đang dùng được tạo ngày {created}. " if created else ""
    return prefix + "Dữ liệu này không cập nhật trực tiếp nên chưa thể xác nhận CLB hiện tại."


def history_source(number: int, title: str) -> str:
    return (
        f"Trong câu trước, nguồn số {number} đi cùng thông tin về {title}. "
        "Đồ thị có dẫn chứng về quan hệ này [1]."
    )
