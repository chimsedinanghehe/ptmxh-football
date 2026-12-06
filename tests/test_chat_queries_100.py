"""100 câu hỏi tiếng Việt để đánh giá chatbot trên Neo4j và model đang cấu hình.

Mỗi nhóm có 25 câu. Chỉ gọi API khi được bật rõ ràng:
    $env:FOOTBALL_KG_RUN_CHAT_EVAL = '1'
    python -m pytest -q -s --tb=short tests/test_chat_queries_100.py

Cần chạy FastAPI bản mới ở cổng 8000 với snapshot bên dưới.
Mỗi ca in câu hỏi, câu trả lời thực tế và thông tin dẫn chứng để đọc lại.
"""

import os
import re
import unicodedata
from dataclasses import dataclass

import httpx
import pytest

from football_kg.api.schemas import ChatResponse


BASELINE_SNAPSHOT = "44f8ed7df757859b"
pytestmark = pytest.mark.skipif(
    os.getenv("FOOTBALL_KG_RUN_CHAT_EVAL") != "1",
    reason="Chỉ chạy đánh giá qua API khi bật FOOTBALL_KG_RUN_CHAT_EVAL=1.",
)


# 01–25. Quan hệ trực tiếp. Mỗi dòng gồm câu hỏi, tên cần nhận diện và
# một chi tiết trong câu trả lời cần có (None chỉ kiểm tra thực thể và nguồn).
RELATION_QUESTIONS = [
    ("lionel mesi thi đấu cho clb nào", "Lionel Messi", "FC Barcelona"),
    ("Rivlado từng đá cho CLB nào?", "Rivaldo", "FC Barcelona"),
    ("Những đội bóng nào từng có Rivlado trong đội hình?", "Rivaldo", "FC Barcelona"),
    ("Daniel James từng khoác áo những câu lạc bộ nào?", "Daniel James (footballer)", "Leeds United"),
    ("Cristiano Ronaldo từng chơi cho những đội nào ở cấp CLB?", "Cristiano Ronaldo", "Real Madrid"),
    ("Neymar từng đầu quân cho những đội bóng nào?", "Neymar", "Santos"),
    ("Kể tên các CLB Mohamed Salah đã từng thi đấu cho.", "Mohamed Salah", "Liverpool"),
    ("David Beckham từng khoác áo những đội nào trong sự nghiệp?", "David Beckham", "LA Galaxy"),
    ("Ronaldinho đã chơi cho các CLB nào?", "Ronaldinho", "AC Milan"),
    ("Thierry Henry từng đá cho những CLB nào?", "Thierry Henry", "Arsenal"),
    ("Kevin De Bruyne đã từng thi đấu cho đội nào?", "Kevin De Bruyne", "Manchester City"),
    ("Erling Haaland từng chơi cho những câu lạc bộ nào?", "Erling Haaland", "Borussia Dortmund"),
    ("Bruno Fernandes đã khoác áo CLB nào rồi?", "Bruno Fernandes", "Sporting CP"),
    ("Thời còn là cầu thủ, Zinedine Zidane từng chơi cho đội nào?", "Zinedine Zidane", "Juventus"),
    ("Pep Guardiola từng dẫn dắt các CLB nào?", "Pep Guardiola", "Manchester City"),
    ("Carlo Ancelotti đã làm HLV của những đội bóng nào?", "Carlo Ancelotti", "Real Madrid"),
    ("Zinedine Zidane từng dẫn dắt những đội nào ở cấp CLB?", "Zinedine Zidane", "Real Madrid"),
    ("Xavi từng là huấn luyện viên của những CLB nào?", "Xavi (footballer, born 1980)", "Al Sadd"),
    ("Neo4j ghi Neymar từng chuyển đến CLB nào?", "Neymar", "Paris Saint-Germain"),
    ("Rivaldo từng chuyển đến những đội bóng nào?", "Rivaldo", "Bunyodkor"),
    ("Kevin De Bruyne có vụ chuyển nhượng đến đội nào?", "Kevin De Bruyne", "Napoli"),
    ("Những đích đến chuyển nhượng nào của Mohamed Salah có trong dữ liệu?", "Mohamed Salah", "Liverpool"),
    ("Ai từng là đồng đội của Daniel James?", "Daniel James (footballer)", None),
    ("Erling Haaland từng chơi cùng những cầu thủ nào?", "Erling Haaland", None),
    ("Nêu một vài đồng đội của Kevin De Bruyne mà đồ thị có ghi nhận.", "Kevin De Bruyne", None),
]

# 26–50. Đường liên kết. Kỳ vọng đường có nguồn, đúng hai đầu và tối đa 4 bước.
PATH_QUESTIONS = [
    ("Mối quan hệ giữa Lionel Messi và FC Barcelona là gì?", "Lionel Messi", "FC Barcelona"),
    ("Giải thích mối quan hệ giữa Cristiano Ronaldo và Real Madrid CF.", "Cristiano Ronaldo", "Real Madrid CF"),
    ("Tìm đường liên kết từ Rivaldo đến AC Milan.", "Rivaldo", "AC Milan"),
    ("Daniel James có liên hệ thế nào với Manchester United?", "Daniel James (footballer)", "Manchester United F.C."),
    ("Đồ thị nối Pep Guardiola với Manchester City bằng quan hệ gì?", "Pep Guardiola", "Manchester City F.C."),
    ("Carlo Ancelotti và Real Madrid CF có mối quan hệ gì?", "Carlo Ancelotti", "Real Madrid CF"),
    ("Cho mình đường đi từ Mohamed Salah đến Liverpool.", "Mohamed Salah", "Liverpool F.C."),
    ("Neymar có liên hệ gì với Santos FC trong đồ thị?", "Neymar", "Santos FC"),
    ("Erling Haaland và Borussia Dortmund được kết nối như thế nào?", "Erling Haaland", "Borussia Dortmund"),
    ("Tìm đường đi nối Kevin De Bruyne với KRC Genk.", "Kevin De Bruyne", "KRC Genk"),
    ("David Beckham có mối quan hệ nào với LA Galaxy?", "David Beckham", "LA Galaxy"),
    ("Hãy tìm đường liên kết giữa Ronaldinho và AC Milan.", "Ronaldinho", "AC Milan"),
    ("Thierry Henry có liên hệ gì với Arsenal?", "Thierry Henry", "Arsenal F.C."),
    ("Hiện đường đi từ Bruno Fernandes đến Sporting CP.", "Bruno Fernandes", "Sporting CP"),
    ("Juventus có mối quan hệ gì với Zinedine Zidane?", "Juventus FC", "Zinedine Zidane"),
    ("Lionel Messi và Neymar được nối qua những ai hoặc đội nào?", "Lionel Messi", "Neymar"),
    ("Đường đi ngắn nhất giữa Rivaldo và Ronaldinho là gì?", "Rivaldo", "Ronaldinho"),
    ("Tìm đường liên kết giữa Cristiano Ronaldo và Bruno Fernandes.", "Cristiano Ronaldo", "Bruno Fernandes"),
    ("Erling Haaland và Pep Guardiola có liên hệ ra sao?", "Erling Haaland", "Pep Guardiola"),
    ("Có đường kết nối giữa Kevin De Bruyne và Erling Haaland không?", "Kevin De Bruyne", "Erling Haaland"),
    ("Carlo Ancelotti liên hệ với Zinedine Zidane qua những nút nào?", "Carlo Ancelotti", "Zinedine Zidane"),
    ("Tìm đường đi có dẫn chứng giữa David Beckham và Lionel Messi.", "David Beckham", "Lionel Messi"),
    ("Đồ thị kết nối Mohamed Salah với Kevin De Bruyne theo chuỗi nào?", "Mohamed Salah", "Kevin De Bruyne"),
    ("Daniel James và Rivaldo có đường liên kết nào trong tối đa bốn bước?", "Daniel James (footballer)", "Rivaldo"),
    ("Thierry Henry và Neymar được kết nối trong đồ thị như thế nào?", "Thierry Henry", "Neymar"),
]

# 51–75. Xếp hạng và so sánh. Mỗi dòng có tên cần nhận diện nếu có,
# cùng các từ hoặc tên phải xuất hiện trong câu trả lời.
RANKING_QUESTIONS = [
    ("Thực thể nào có PageRank cao nhất?", (), ("Chelsea",)),
    ("Hai nút đứng đầu theo PageRank là những nút nào?", (), ("Chelsea", "West Ham")),
    ("Xếp hạng ba nút có PageRank cao nhất trong snapshot.", (), ("Chelsea", "West Ham", "Manchester City")),
    ("Liệt kê bốn nút dẫn đầu bảng PageRank.", (), ("Chelsea", "Manchester United")),
    ("Cho mình top 5 theo PageRank của đồ thị.", (), ("Chelsea", "Arsenal")),
    ("Ai có nhiều kết nối nhất theo degree?", (), ("Chelsea",)),
    ("Cho biết hai thực thể dẫn đầu về degree.", (), ("Chelsea", "West Bromwich")),
    ("Những ai nằm trong top 3 theo degree centrality?", (), ("Chelsea", "West Bromwich", "West Ham")),
    ("Xếp bốn nút có degree cao nhất trong đồ thị.", (), ("Chelsea", "Manchester City")),
    ("Cho mình top 5 nút có nhiều kết nối nhất.", (), ("Chelsea", "Manchester United")),
    ("PageRank của Lionel Messi là bao nhiêu?", ("Lionel Messi",), ("PageRank",)),
    ("Cho mình giá trị PageRank của Cristiano Ronaldo.", ("Cristiano Ronaldo",), ("PageRank",)),
    ("Trong snapshot này, Pep Guardiola có PageRank bao nhiêu?", ("Pep Guardiola",), ("PageRank",)),
    ("Đọc chỉ số PageRank của Rivaldo giúp mình.", ("Rivaldo",), ("PageRank",)),
    ("Neymar có PageRank là bao nhiêu trong mạng?", ("Neymar",), ("PageRank",)),
    ("Tìm chỉ số PageRank của Kevin De Bruyne.", ("Kevin De Bruyne",), ("PageRank",)),
    ("So sánh PageRank của Lionel Messi và Cristiano Ronaldo.", ("Lionel Messi", "Cristiano Ronaldo"), ("Messi", "Ronaldo")),
    ("Giữa Rivaldo và Ronaldinho, ai có PageRank cao hơn?", ("Rivaldo", "Ronaldinho"), ("Rivaldo", "Ronaldinho")),
    ("Đặt PageRank của Pep Guardiola cạnh PageRank của Carlo Ancelotti để so sánh.", ("Pep Guardiola", "Carlo Ancelotti"), ("Guardiola", "Ancelotti")),
    ("So sánh PageRank giữa Erling Haaland và Kevin De Bruyne.", ("Erling Haaland", "Kevin De Bruyne"), ("Haaland", "De Bruyne")),
    ("Bậc của Chelsea F.C. là bao nhiêu?", ("Chelsea F.C.",), (154,)),
    ("Manchester City F.C. có degree bao nhiêu?", ("Manchester City F.C.",), (133,)),
    ("Kiểm tra bậc của West Bromwich Albion F.C. trong đồ thị.", ("West Bromwich Albion F.C.",), (142,)),
    ("So sánh degree giữa Chelsea F.C. và West Bromwich Albion F.C.", ("Chelsea F.C.", "West Bromwich Albion F.C."), (154, 142)),
    ("Manchester City F.C. và Manchester United F.C. có độ trung tâm bậc khác nhau thế nào? Cho biết cả degree.", ("Manchester City F.C.", "Manchester United F.C."), (133, 129)),
]

# 76–100. Thống kê toàn đồ thị. Các số lấy từ manifest, Parquet và
# analytics_manifest của snapshot 44f8ed7df757859b.
GRAPH_QUESTIONS = [
    ("Đồ thị hiện có bao nhiêu đỉnh?", (3540,)),
    ("Đồ thị có bao nhiêu cạnh gốc, trước khi gộp cạnh?", (26541,)),
    ("Cho mình số đỉnh và số cạnh gốc trong snapshot.", (3540, 26541)),
    ("Trong phần tổng quan đồ thị, có bao nhiêu bản ghi dẫn chứng?", (9993,)),
    ("Cho biết số đỉnh và số bản ghi dẫn chứng của đồ thị.", (3540, 9993)),
    ("Tổng quan đồ thị cho biết có bao nhiêu cạnh gốc và bản ghi dẫn chứng?", (26541, 9993)),
    ("Trong các loại quan hệ, loại PLAYED_FOR có bao nhiêu cạnh?", (9175,)),
    ("Đếm số cạnh thuộc loại quan hệ TEAMMATE_OF.", (6107,)),
    ("Loại quan hệ LOANED_TO xuất hiện trên bao nhiêu cạnh?", (4126,)),
    ("Thống kê số cạnh cho loại quan hệ MANAGED_CLUB.", (3687,)),
    ("Có bao nhiêu cạnh thuộc loại quan hệ TRANSFERRED_TO?", (2220,)),
    ("Số cạnh của loại quan hệ COACHED_PLAYER là bao nhiêu?", (866,)),
    ("Đồ thị ghi nhận bao nhiêu cạnh thuộc loại quan hệ ASSISTANT_TO?", (122,)),
    ("Đồ thị đã được chia thành bao nhiêu cộng đồng?", (159,)),
    ("Cộng đồng lớn nhất của đồ thị có bao nhiêu nút?", (1002,)),
    ("Giá trị modularity của phân cụm cộng đồng là bao nhiêu?", ("modularity", re.compile(r"\b0[.,](?:57\d*|58)\b"))),
    ("Đường kính đồ thị là bao nhiêu bước?", (9,)),
    ("Khoảng cách ngắn nhất trung bình giữa các nút là khoảng bao nhiêu?", (re.compile(r"\b3[.,](?:79\d*|80?)\b"),)),
    ("Hệ số phân cụm của đồ thị là bao nhiêu?", (re.compile(r"\b0[.,](?:09\d*|10?)\b"),)),
    ("Theo phân tích thế giới nhỏ, giá trị sigma của đồ thị là khoảng bao nhiêu?", (re.compile(r"\b26(?:[.,]\d+)?\b"),)),
    ("Trong phân tích small world, thành phần liên thông lớn nhất có bao nhiêu đỉnh?", (3389,)),
    ("Thành phần liên thông lớn nhất có bao nhiêu cạnh theo phần phân tích small world?", (19876,)),
    ("Tổng quan đồ thị: phép chiếu có bao nhiêu cạnh có hướng và vô hướng?", (19897, 19884)),
    ("Tổng quan đồ thị: bao nhiêu cạnh song song được gộp khi chiếu?", (6644,)),
    ("Trong tổng quan đồ thị, phép chiếu có bao nhiêu cạnh tự nối?", (0,)),
]


@dataclass(frozen=True)
class Case:
    group: str
    question: str
    entities: tuple[str, ...] = ()
    answer_contains: tuple[str | int | re.Pattern[str], ...] = ()


CASES = [
    *(Case("quan-he", question, (entity,), (detail,) if detail else ())
      for question, entity, detail in RELATION_QUESTIONS),
    *(Case("duong-di", question, (source, target))
      for question, source, target in PATH_QUESTIONS),
    *(Case("xep-hang", question, entities, checks)
      for question, entities, checks in RANKING_QUESTIONS),
    *(Case("thong-ke", question, answer_contains=checks) for question, checks in GRAPH_QUESTIONS),
]


@pytest.fixture(scope="module")
def chat_api():
    with httpx.Client(base_url="http://127.0.0.1:8000", timeout=125) as client:
        status = client.get("/api/chat/status")
        status.raise_for_status()
        assert status.json()["configured"], "API chưa kết nối được chatbot/Neo4j."
        assert status.json()["snapshot_id"] == BASELINE_SNAPSHOT, (
            f"Bộ kỳ vọng dùng snapshot {BASELINE_SNAPSHOT}, "
            f"API đang dùng {status.json()['snapshot_id']}."
        )
        schema = client.get("/openapi.json")
        schema.raise_for_status()
        properties = schema.json()["components"]["schemas"]["ChatRequest"]["properties"]
        assert "entity_selections" in properties, "API còn chạy bản cũ. Khởi động lại FastAPI."
        yield client


def _normalize_text(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.casefold().replace("đ", "d"))
    plain = "".join(char for char in decomposed if not unicodedata.combining(char))
    return " ".join(re.findall(r"[a-z0-9]+", plain))


def _contains_expected(answer: str, expected: str | int | re.Pattern[str]) -> bool:
    if isinstance(expected, int):
        digits = str(expected)
        # Cho phép 26541, 26.541, 26,541 và 26 541.
        spaced = f"{expected:,}".replace(",", r"[.,\s]")
        return bool(re.search(rf"(?<![\d.,])(?:{digits}|{spaced})(?!\d|[.,]\d)", answer))
    if isinstance(expected, re.Pattern):
        return bool(expected.search(answer))
    return _normalize_text(expected) in _normalize_text(answer)


@pytest.mark.parametrize(
    ("number", "case"),
    [pytest.param(n, case, id=f"{n:03d}-{case.group}") for n, case in enumerate(CASES, 1)],
)
def test_chat_question(chat_api: httpx.Client, number: int, case: Case) -> None:
    print(f"\n[{number:03d} {case.group}] {case.question}", flush=True)
    response = chat_api.post("/api/chat", json={"message": case.question, "history": []})
    assert response.status_code == 200, f"API trả HTTP {response.status_code}."
    result = ChatResponse.model_validate(response.json())
    names = {entity.name for entity in result.entities}
    print(f"  Trả lời: {result.answer}")
    print(f"  Thực thể: {', '.join(sorted(names)) or '(không có)'}")
    print(f"  Trạng thái: {result.grounding_status}; nguồn: {len(result.citations)}")
    if result.paths:
        print("  Đường đi:", " → ".join(node.name for node in result.paths[0].nodes))

    assert result.snapshot_id == BASELINE_SNAPSHOT
    assert result.clarification is None, "Câu hỏi này kỳ vọng tên xác định được."
    assert result.grounded and result.grounding_status == "fully_grounded"
    assert names == set(case.entities), f"Thực thể kỳ vọng: {case.entities}"

    if case.group in {"quan-he", "duong-di"}:
        assert result.citations, "Truy vấn quan hệ/đường đi cần nguồn dẫn."
    if case.group == "duong-di":
        assert any(
            1 <= path.hops <= 4
            and len(path.nodes) == path.hops + 1
            and {path.nodes[0].name, path.nodes[-1].name} == set(case.entities)
            for path in result.paths
        ), "Không có đường tối đa 4 bước giữa hai thực thể kỳ vọng."
    if case.group in {"xep-hang", "thong-ke"}:
        assert result.reasoning_type == "network_analysis"

    for expected in case.answer_contains:
        assert _contains_expected(result.answer, expected), f"Câu trả lời thiếu {expected!r}."
