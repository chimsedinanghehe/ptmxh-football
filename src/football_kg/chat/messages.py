"""Câu trả lời cố định (tiếng Việt) của chatbot.

Gom về một chỗ để logic không lẫn với văn bản hiển thị, và để đổi giọng văn
hoặc ngôn ngữ mà không phải sửa luồng xử lý.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass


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
NOT_STORED = (
    "Đồ thị hiện lưu quan hệ giữa cầu thủ, HLV và CLB (thi đấu, dẫn dắt, chuyển nhượng, "
    "đồng đội...) cùng hồ sơ infobox (ngày sinh, chiều cao, vị trí, năm thành lập, sân nhà...), "
    "nhưng không lưu thông tin này (   danh hiệu, quốc tịch, quốc gia hay giải đấu của CLB)."
)
_EXAMPLE = "Ví dụ: “Rooney từng đá cho những CLB nào?” hoặc “Zidane có từng huấn luyện Ronaldo không?”"
GREETING = (
    "Chào bạn! Mình trả lời câu hỏi về cầu thủ, HLV và CLB trong đồ thị bóng đá: từng đá cho đội nào, "
    f"dẫn dắt đội nào, là đồng đội của ai, hai người liên quan thế nào. {_EXAMPLE}"
)
NO_OPINIONS = (
    "Mình không đưa ra nhận định ai giỏi hơn hay ai hay nhất. Mình có thể so sánh bằng dữ liệu đồ thị, "
    "ví dụ “So sánh PageRank của Messi và Ronaldo” hoặc “Messi hay Ronaldo đá cho nhiều CLB hơn?”."
)
OFF_TOPIC = (
    "Câu này nằm ngoài phạm vi của mình: mình chỉ tra cứu cầu thủ, HLV và CLB trong đồ thị bóng đá. "
    f"{_EXAMPLE}"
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


# Mỗi quan hệ: (nhãn khi đếm cho CLB, nhãn khi đếm cho người).
COUNT_LABELS = {
    "played_for": ("cầu thủ từng thi đấu", "CLB từng thi đấu"),
    "managed": ("HLV từng dẫn dắt", "CLB từng dẫn dắt"),
    "teammate": ("đồng đội", "đồng đội"),
    "transferred": ("cầu thủ chuyển đến theo chuyển nhượng", "CLB chuyển đến theo chuyển nhượng"),
    "loaned": ("cầu thủ đến theo dạng cho mượn", "CLB từng được cho mượn tới"),
    "coached": ("người liên quan qua quan hệ huấn luyện", "cầu thủ/HLV liên quan qua quan hệ huấn luyện"),
    "conflict": ("người có mâu thuẫn được ghi nhận", "người có mâu thuẫn được ghi nhận"),
    "assistant": ("người liên quan qua vai trò trợ lý", "người liên quan qua vai trò trợ lý"),
    "influenced": ("người liên quan về ảnh hưởng chiến thuật", "người liên quan về ảnh hưởng chiến thuật"),
    "agent": ("người liên quan qua người đại diện", "người liên quan qua người đại diện"),
    "any": ("kết nối", "kết nối"),
}


def count_label(relation: str, entity_type: str | None) -> str:
    club, person = COUNT_LABELS[relation]
    return club if entity_type == "Club" else person


def aggregate_heading(relation: str, node_type: str | None, descending: bool) -> str:
    subject = {"Club": "CLB", "Person": "Người"}.get(node_type or "", "Thực thể")
    order = "nhiều" if descending else "ít"
    return (
        f"{subject} có {order} {count_label(relation, node_type)} nhất "
        "(đếm theo cạnh trong đồ thị, mỗi thực thể liên quan tính một lần):"
    )


def aggregate_row(index: int, name: str, total: int) -> str:
    return f"{index}. {name}: {total}"


def entity_count(name: str, relation: str, entity_type: str | None, total: int) -> str:
    return f"{name}: {total} {count_label(relation, entity_type)} trong đồ thị."


@dataclass(frozen=True)
class ComparedCount:
    name: str
    entity_type: str | None
    items: Sequence[str]  # các mục đã kèm citation
    capped: bool  # truy xuất chạm hạn mức: con số chỉ là cận dưới


def count_comparison(relation: str, rows: Sequence[ComparedCount]) -> str:
    lines = [f"So sánh số {count_label(relation, rows[0].entity_type)} (đếm theo cạnh có dẫn chứng trong đồ thị):"]
    for row in rows:
        if row.items:
            amount = f"ít nhất {len(row.items)}" if row.capped else str(len(row.items))
            lines.append(f"- {row.name}: {amount} ({', '.join(row.items)}).")
        else:
            lines.append(f"- {row.name}: đồ thị không ghi nhận {count_label(relation, row.entity_type)} nào.")
    first, second = rows
    if not first.items and not second.items:
        lines.append("Đồ thị chưa có dữ liệu để so sánh hai người ở mục này.")
        return "\n".join(lines)
    more, less = (first, second) if len(first.items) >= len(second.items) else (second, first)
    if less.capped or (len(more.items) == len(less.items) and more.capped):
        lines.append("Dữ liệu trích dẫn bị giới hạn nên chưa đủ để kết luận ai nhiều hơn.")
    elif len(more.items) == len(less.items):
        lines.append(f"Hai người bằng nhau trong dữ liệu đồ thị ({len(more.items)}).")
    else:
        lines.append(f"Theo dữ liệu đồ thị, {more.name} nhiều hơn {less.name}.")
    return "\n".join(lines)


NO_AGGREGATE_MATCH = "Đồ thị không có cạnh nào thuộc loại quan hệ này."


def find_heading(conditions: Sequence[str]) -> str:
    return "Thực thể thỏa cả " + " và ".join(conditions) + ":"


def find_uncited(count: int) -> str:
    return f"Đồ thị còn {count} thực thể khác thỏa điều kiện nhưng chưa có câu nguồn để trích dẫn."


def find_empty(conditions: Sequence[str]) -> str:
    return "Đồ thị không ghi nhận thực thể nào thỏa cả " + " và ".join(conditions) + "."


FIND_CONDITION = {
    "played_for": "từng thi đấu cho {}", "managed": "từng dẫn dắt {}", "teammate": "là đồng đội của {}",
    "transferred": "chuyển đến {}", "loaned": "được cho mượn tới {}", "coached": "có quan hệ huấn luyện với {}",
    "conflict": "có mâu thuẫn với {}", "assistant": "làm trợ lý liên quan tới {}",
    "influenced": "có ảnh hưởng chiến thuật liên quan tới {}", "agent": "có quan hệ người đại diện với {}",
    "any": "có liên kết với {}",
}


def metric_value(name: str, label: str, value: float) -> str:
    return f"{name} có {label} {value}."


AGE_NOT_COMPUTED = "Đồ thị không tính tuổi; dưới đây là ngày sinh theo infobox Wikipedia."
PROFILE_LABELS = {
    "full_name": "tên đầy đủ",
    "birth_date": "ngày sinh",
    "birth_place": "nơi sinh",
    "death_date": "ngày mất",
    "death_place": "nơi mất",
    "height_cm": "chiều cao",
    "positions": "vị trí",
    "nationality": "đội tuyển quốc gia",
    "nicknames": "biệt danh",
    "founded": "năm thành lập",
    "ground": "sân nhà",
    "capacity": "sức chứa",
    "league": "giải đấu",
}


def _partial_date(value: str) -> str:
    """"1981-11-25" → "25/11/1981", "2026-05" → "tháng 05/2026", "1901" → "năm 1901"."""
    parts = value.split("-")
    if len(parts) == 3:
        return "/".join(reversed(parts))
    if len(parts) == 2:
        return f"tháng {parts[1]}/{parts[0]}"
    return f"năm {value}"


def _profile_value(fact: str, value: object) -> str:
    if fact in {"birth_date", "death_date", "founded"}:
        return _partial_date(str(value))
    if fact == "height_cm":
        return f"{value} cm"
    if fact == "capacity":
        return f"{int(value):,}".replace(",", ".") + " chỗ"
    if isinstance(value, list):
        return "; ".join(str(item) for item in value)
    return str(value)


def profile_line(name: str, stated: Sequence[tuple[str, object]], missing: Sequence[str], citation: int | None) -> str:
    """Một dòng mỗi thực thể; trường không có trong infobox được nói rõ, không suy ra gì thêm."""
    parts = [f"{PROFILE_LABELS[fact]}: {_profile_value(fact, value)}" for fact, value in stated]
    if missing:
        parts.append(
            "infobox Wikipedia không ghi " + ", ".join(PROFILE_LABELS[fact] for fact in missing)
        )
    cite = f" [{citation}]" if citation is not None else ""
    return f"- {name} — " + "; ".join(parts) + cite


def profile_unavailable(name: str) -> str:
    return f"- {name} — snapshot chưa có hồ sơ infobox của thực thể này."


# --- Gợi ý hỏi tiếp ------------------------------------------------------------
# Mỗi cách hỏi đã chạy thử trên chatbot thật và trả lời có dẫn chứng; thêm cách hỏi mới thì thử
# như vậy. Đã thử và bỏ: "Ai từng huấn luyện <cầu thủ>?" (thiếu cạnh), "X có bao nhiêu cầu thủ?",
# "A và B từng cùng chơi cho CLB nào?" (thường chỉ có dẫn chứng một phần).

FOLLOW_UPS: dict[str, tuple[str, ...]] = {
    "played_for": (
        "{name} từng chơi cho những câu lạc bộ nào?",
        "Sự nghiệp CLB của {name} gồm những đội nào?",
    ),
    "managed": (
        "{name} từng huấn luyện những CLB nào?",
        "{name} đã dẫn dắt những đội bóng nào?",
    ),
    "transferred": (
        "{name} từng chuyển đến những CLB nào?",
        "{name} đã chuyển nhượng sang những đội nào?",
    ),
    "club_players": (
        "Những cầu thủ nào từng chơi cho {name}?",
        "Kể tên vài cầu thủ từng khoác áo {name}",
    ),
    "club_managers": (
        "Ai từng huấn luyện {name}?",
        "Những HLV nào từng dẫn dắt {name}?",
    ),
    "birth_date": ("{name} sinh năm nào?", "Ngày sinh của {name} là khi nào?"),
    "birth_place": ("{name} sinh ở đâu?", "Quê của {name} ở đâu?"),
    "positions": ("{name} đá ở vị trí nào?", "{name} chơi ở vị trí gì?"),
    "height_cm": ("{name} cao bao nhiêu?", "Chiều cao của {name} là bao nhiêu?"),
    "founded": ("{name} được thành lập năm nào?", "{name} ra đời khi nào?"),
    "ground": ("Sân nhà của {name} là gì?", "{name} thi đấu trên sân nào?"),
    "capacity": ("Sân của {name} có sức chứa bao nhiêu?",),
    "nicknames": ("Biệt danh của {name} là gì?",),
    "pagerank": ("PageRank của {name} là bao nhiêu?", "{name} có PageRank bao nhiêu?"),
    "degree": ("{name} có bao nhiêu kết nối trong đồ thị?",),
    "relationship": ("{a} và {b} có quan hệ gì?", "Mối quan hệ giữa {a} và {b} là gì?"),
    "compare_pagerank": ("So sánh PageRank của {a} và {b}", "{a} hay {b} có PageRank cao hơn?"),
    "compare_clubs": ("{a} và {b} ai từng chơi cho nhiều CLB hơn?",),
    "shared_players": ("Những cầu thủ nào từng chơi cho cả {a} và {b}?",),
}
