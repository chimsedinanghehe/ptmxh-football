from dataclasses import dataclass, replace
from types import SimpleNamespace

import pytest

from football_kg.api.schemas import (
    ChatEntitySelection,
    ChatRequest,
    ChatTurn,
    EntitySummary,
    EvidenceItem,
    GraphEdge,
    PathResult,
)
from football_kg.chat.entity_resolution import EntityNameIndex
from football_kg.chat.neo4j_repository import EvidenceBackedEdge, RetrievedEntity
from football_kg.chat.retrieval import retrieve_graph_context
from football_kg.chat.service import ChatService
from football_kg.chat import messages
from football_kg.chat.understanding import (
    SemanticClassification,
    deterministic_plan,
    parse_classification,
    plan_from_semantic,
    understand_question,
)
from football_kg.config import load_chat_settings


def _evidence(identifier: str, sentence: str) -> EvidenceItem:
    return EvidenceItem(
        evidence_id=identifier,
        source_url=f"https://example.test/{identifier}",
        section="Career",
        sentence=sentence,
        retrieved_at="2026-11-30T00:00:00+00:00",
    )


def _edge(
    source: EntitySummary,
    target: EntitySummary,
    relation_type: str,
    identifier: str,
) -> EvidenceBackedEdge:
    evidence = _evidence(identifier, f"{source.name} {relation_type} {target.name}.")
    return EvidenceBackedEdge(
        source=source,
        edge=GraphEdge(
            edge_id=f"edge:{identifier}",
            source_id=source.entity_id,
            target_id=target.entity_id,
            relation_type=relation_type,
            evidence_count=1,
            source_urls=[evidence.source_url],
        ),
        target=target,
        evidence=[evidence],
    )


@dataclass
class IntentRepository:
    entity: EntitySummary
    rows: list[EvidenceBackedEdge]
    snapshot_id: str = "snapshot:intent-tests"
    metric_rows: tuple[dict, ...] = ()

    def __post_init__(self) -> None:
        self.entity_name_index = EntityNameIndex([RetrievedEntity(self.entity, {})])
        self.search_terms = ""
        self.requested_relation_types: set[str] = set()

    def search_entities(self, terms: str, *, limit: int) -> list[RetrievedEntity]:
        self.search_terms = terms
        return [RetrievedEntity(self.entity, {"entity_id": self.entity.entity_id})][:limit]

    def paths(self, *_args, **_kwargs):
        return []

    def context_edges(self, *_args, relation_types: set[str], **_kwargs):
        self.requested_relation_types = relation_types
        return self.rows

    def graph_analytics(self, **_kwargs):
        raise AssertionError("A relationship question must not request graph analytics")

    def metric_results(self, query):
        rows = sorted(self.metric_rows, key=lambda row: row["value"], reverse=query.descending)
        return [row for row in rows if row["metric"] == query.metric][:query.limit]


def _scripted_service(classification: str, answer: str = "") -> tuple[ChatService, list[str]]:
    """ChatService whose classifier returns ``classification`` and writer returns ``answer``."""
    calls: list[str] = []

    def create(**kwargs):
        calls.append(kwargs["input"])
        return SimpleNamespace(
            output_text=classification if "allowed_intents" in kwargs["input"] else answer,
        )

    service = ChatService(
        client=SimpleNamespace(responses=SimpleNamespace(create=create)),
        model="test-model", provider="openai",
    )
    return service, calls


@pytest.mark.parametrize(
    "question",
    [
        "Daniel James chơi cho những câu lạc bộ nào?",
        "Daniel James từng chơi cho CLB nào?",
        "Daniel James từng khoác áo CLB nào?",
    ],
)
def test_daniel_james_club_questions_filter_out_unrelated_neighbors(
    question: str,
) -> None:
    daniel = EntitySummary(
        entity_id="wd:daniel",
        entity_type="Person",
        name="Daniel James (footballer)",
        aliases=["Daniel James", "Dan James"],
        roles=["player"],
    )
    manchester = EntitySummary(
        entity_id="wd:manchester-united",
        entity_type="Club",
        name="Manchester United F.C.",
        roles=["club"],
    )
    fulham = EntitySummary(
        entity_id="wd:fulham",
        entity_type="Club",
        name="Fulham F.C.",
        roles=["club"],
    )
    teammate = EntitySummary(
        entity_id="wd:teammate",
        entity_type="Person",
        name="Unrelated Teammate",
        roles=["player"],
    )
    repo = IntentRepository(
        daniel,
        [
            _edge(daniel, manchester, "PLAYED_FOR", "played"),
            _edge(daniel, fulham, "LOANED_TO", "loaned"),
            _edge(daniel, teammate, "TEAMMATE_OF", "teammate"),
        ],
    )

    context = retrieve_graph_context(question, repo, load_chat_settings().retrieval)

    assert repo.search_terms == "daniel james"
    assert repo.requested_relation_types == {"PLAYED_FOR", "LOANED_TO"}
    assert context.fact_count == 2
    assert "Manchester United F.C." in context.text
    assert "Fulham F.C." in context.text
    assert "Unrelated Teammate" not in context.text
    assert {citation.index for citation in context.citations} == {1, 2}
    assert context.fallback_answer is not None
    assert "Manchester United F.C. [1]" in context.fallback_answer
    assert "Fulham F.C. [2]" in context.fallback_answer


def test_hlv_and_clb_abbreviations_expand_without_mixing_player_relations() -> None:
    pep = EntitySummary(
        entity_id="wd:pep",
        entity_type="Person",
        name="Pep Guardiola",
        roles=["coach"],
    )
    city = EntitySummary(
        entity_id="wd:city",
        entity_type="Club",
        name="Manchester City F.C.",
        roles=["club"],
    )
    repo = IntentRepository(
        pep,
        [
            _edge(pep, city, "MANAGED_CLUB", "managed"),
            _edge(pep, city, "PLAYED_FOR", "played"),
        ],
    )

    context = retrieve_graph_context(
        "HLV Pep Guardiola dẫn dắt CLB nào?",
        repo,
        load_chat_settings().retrieval,
    )

    assert "hlv" not in repo.search_terms
    assert "clb" not in repo.search_terms
    assert "pep guardiola" in repo.search_terms
    assert repo.requested_relation_types == {"MANAGED_CLUB"}
    assert context.fact_count == 1
    assert "MANAGED_CLUB" in context.text
    assert "PLAYED_FOR" not in context.text


def test_relation_list_uses_grounded_fallback_when_small_model_omits_citations() -> None:
    daniel = EntitySummary(
        entity_id="wd:daniel",
        entity_type="Person",
        name="Daniel James",
        aliases=["Dan James"],
        roles=["player"],
    )
    united = EntitySummary(
        entity_id="wd:united",
        entity_type="Club",
        name="Manchester United F.C.",
        roles=["club"],
    )
    fulham = EntitySummary(
        entity_id="wd:fulham",
        entity_type="Club",
        name="Fulham F.C.",
        roles=["club"],
    )
    repo = IntentRepository(
        daniel,
        [
            _edge(daniel, united, "PLAYED_FOR", "united"),
            _edge(daniel, fulham, "LOANED_TO", "fulham"),
        ],
    )

    class CitationOmittingResponses:
        def create(self, **_kwargs):
            return SimpleNamespace(
                output_text="Daniel James từng chơi cho Manchester United và Fulham."
            )

    service = ChatService(
        client=SimpleNamespace(responses=CitationOmittingResponses()),
        model="small-test-model",
        provider="openai",
    )
    response = service.answer(
        ChatRequest(message="Daniel James từng chơi cho CLB nào?"),
        repo,
    )

    assert response.grounding_status == "fully_grounded"
    assert response.grounded is True
    assert response.answer == (
        "Daniel James:\n"
        "- Từng thi đấu cho: Manchester United F.C. [1].\n"
        "- Từng được cho mượn đến: Fulham F.C. [2]."
    )


@pytest.mark.parametrize(
    ("question", "history", "mention"),
    [
        ("Rivlado từng đá cho CLB nào?", [], "Rivlado"),
        ("rivaldo clb nao", [], "rivaldo"),
        ("Thế còn Rivaldo?", [{"role": "user", "content": "Messi từng đá cho đội nào?"}], "Rivaldo"),
        ("Anh ấy từng chơi cho CLB nào?", [{"role": "user", "content": "Rivlado là ai?"}], "Rivlado"),
        ("Những đội nào từng có Rivlado trong đội hình?", [], "Rivlado"),
    ],
)
def test_chat_understands_typo_follow_up_and_semantic_intent(question, history, mention) -> None:
    rivaldo = EntitySummary(entity_id="rivaldo", entity_type="Person", name="Rivaldo")
    club = EntitySummary(entity_id="club", entity_type="Club", name="Example FC")
    repo = IntentRepository(rivaldo, [_edge(rivaldo, club, "PLAYED_FOR", "career")])
    columbus = EntitySummary(entity_id="columbus", entity_type="Club", name="Columbus Crew", aliases=["CLB"])
    vlado = EntitySummary(entity_id="vlado", entity_type="Person", name="Vlado Lemić")
    repo.entity_name_index = EntityNameIndex([
        RetrievedEntity(rivaldo, {}), RetrievedEntity(columbus, {}), RetrievedEntity(vlado, {}),
    ])
    calls: list[str] = []

    def create(**kwargs):
        calls.append(kwargs["input"])
        if "allowed_intents" in kwargs["input"]:
            return SimpleNamespace(output_text=(
                '{"intent":"played_for_club","entities":["' + mention
                + '"],"country":"brazil","result_limit":10}'
            ))
        return SimpleNamespace(output_text="Rivaldo từng chơi cho Example FC. [1]")

    service = ChatService(
        client=SimpleNamespace(responses=SimpleNamespace(create=create)),
        model="test-model", provider="openai",
    )
    result = service.answer(ChatRequest(message=question, history=history), repo)

    assert [entity.entity_id for entity in result.entities] == ["rivaldo"]
    assert result.grounded
    assert repo.requested_relation_types == {"PLAYED_FOR", "LOANED_TO"}
    assert "allowed_intents" in calls[0]
    assert "Example FC" in result.answer


def test_chat_uses_valid_unknown_plan_even_when_question_contains_relation_terms() -> None:
    player = EntitySummary(entity_id="rivaldo", entity_type="Person", name="Rivaldo")
    club = EntitySummary(entity_id="club", entity_type="Club", name="Example FC")
    repo = IntentRepository(player, [_edge(player, club, "PLAYED_FOR", "career")])
    calls = []

    def create(**kwargs):
        calls.append(kwargs["input"])
        return SimpleNamespace(output_text='{"intent":"unknown","entities":[]}')

    service = ChatService(
        client=SimpleNamespace(responses=SimpleNamespace(create=create)),
        model="test-model", provider="openai",
    )
    result = service.answer(ChatRequest(message="Viết bài thơ có cụm từ Rivaldo từng thi đấu cho."), repo)

    assert not result.grounded
    assert not result.entities
    assert len(calls) == 1 and "allowed_intents" in calls[0]


def test_invalid_semantic_output_cannot_choose_an_entity_or_relation() -> None:
    rivaldo = EntitySummary(entity_id="rivaldo", entity_type="Person", name="Rivaldo")
    repo = IntentRepository(rivaldo, [])
    calls: list[str] = []

    def create(**kwargs):
        calls.append(kwargs["input"])
        return SimpleNamespace(output_text='{"intent":"arbitrary","entities":["Rivaldo"]}')

    service = ChatService(
        client=SimpleNamespace(responses=SimpleNamespace(create=create)),
        model="test-model", provider="openai",
    )
    result = service.answer(ChatRequest(message="Zxytq từng chơi cho CLB nào?"), repo)

    assert not result.grounded
    assert result.entities == []
    assert len(calls) == 1
    assert repo.requested_relation_types == set()


def _chat_entity(entity_id: str, name: str, entity_type: str = "Person", **kwargs) -> RetrievedEntity:
    return RetrievedEntity(
        EntitySummary(entity_id=entity_id, name=name, entity_type=entity_type, **kwargs), {},
    )


@pytest.mark.parametrize("question", [
    "messi và ronaldo có quan hệ gì",
    "messi và ronaldo có mối quan hệ là gì",
    "Mối quan hệ giữa Messi và Ronaldo là gì?",
])
@pytest.mark.parametrize(("mode", "expected_calls"), [("when_ambiguous", 0), ("always", 2)])
def test_explicit_relationship_paraphrases_prompt_for_the_same_entity(
    question: str, mode: str, expected_calls: int,
) -> None:
    messi = _chat_entity("messi", "Lionel Messi")
    cristiano = _chat_entity("cr7", "Cristiano Ronaldo")
    ronaldo_brazil = _chat_entity("r9", "Ronaldo (Brazilian footballer)")
    ronaldinho = _chat_entity("ronaldinho", "Ronaldinho", aliases=["Ronaldo de Assis Moreira"])
    di_maria = _chat_entity("di-maria", "Ángel Di María")
    path_rows = [
        _edge(messi.summary, di_maria.summary, "TEAMMATE_OF", "messi-di-maria"),
        _edge(cristiano.summary, di_maria.summary, "TEAMMATE_OF", "cr7-di-maria"),
    ]
    repo = IntentRepository(messi.summary, path_rows)
    repo.entity_name_index = EntityNameIndex([messi, cristiano, ronaldo_brazil, ronaldinho, di_maria])
    repo.paths = lambda *_args, **_kwargs: [PathResult(
        hops=2,
        nodes=[messi.summary, di_maria.summary, cristiano.summary],
        edges=[row.edge for row in path_rows],
    )]
    calls = []

    def create(**kwargs):
        calls.append(kwargs["input"])
        return SimpleNamespace(output_text='{"intent":"unknown","entities":[]}')

    settings = load_chat_settings()
    settings.generation.classifier_mode = mode
    service = ChatService(
        client=SimpleNamespace(responses=SimpleNamespace(create=create)),
        model="test-model", provider="openai", settings=settings,
    )

    first = service.answer(ChatRequest(message=question), repo)
    assert first.clarification is not None
    assert first.clarification.mention == "ronaldo"
    assert [item.entity_id for item in first.clarification.choices] == ["cr7", "r9"]

    selected = service.answer(ChatRequest(
        message=question,
        entity_selections=[ChatEntitySelection(mention="ronaldo", entity_id="cr7")],
    ), repo)
    assert selected.clarification is None
    assert selected.grounded
    assert selected.reasoning_type == "multi_hop"
    assert [item.entity_id for item in selected.entities] == ["messi", "cr7"]
    assert len(calls) == expected_calls


def test_short_names_and_aliases_preserve_both_subjects() -> None:
    index = EntityNameIndex([
        _chat_entity("wd:Q615", "Lionel Messi"),
        _chat_entity("wd:Q483020", "Paris Saint-Germain FC", "Club"),
        _chat_entity("wd:Q7156", "FC Barcelona", "Club", aliases=["Barcelona"]),
        _chat_entity("barcelona-women", "FC Barcelona Femení", "Club", aliases=["Barcelona"]),
    ])
    settings = load_chat_settings().retrieval
    questions = {
        "PSG với Messi có liên quan gì?": {"wd:Q615", "wd:Q483020"},
        "Messi từng đá cho Barcelona không?": {"wd:Q615", "wd:Q7156"},
        "FC Barcelona Femení có liên quan gì?": {"barcelona-women"},
    }
    for question, expected in questions.items():
        plan = understand_question(ChatRequest(message=question), index, settings, [])
        assert plan.clarification is None
        assert {entity.summary.entity_id for entity in plan.entities} == expected


def test_absent_direct_relation_does_not_invoke_model_for_an_indirect_path() -> None:
    messi = _chat_entity("messi", "Lionel Messi")
    madrid = _chat_entity("madrid", "Real Madrid CF", "Club", aliases=["Real Madrid"])
    repo = IntentRepository(messi.summary, [])
    repo.entity_name_index = EntityNameIndex([messi, madrid])

    def no_path(*_args, **_kwargs):
        pytest.fail("A direct relationship check must not search indirect paths.")

    repo.paths = no_path
    service = ChatService(client=SimpleNamespace(), model="test-model", provider="openai")
    result = service.answer(ChatRequest(message="Messi từng đá cho Real Madrid không?"), repo)

    assert not result.grounded
    assert {entity.entity_id for entity in result.entities} == {"messi", "madrid"}
    assert result.citations == []
    assert repo.requested_relation_types == {"PLAYED_FOR", "LOANED_TO"}


def test_follow_up_keeps_club_from_prior_question_but_replaces_player() -> None:
    index = EntityNameIndex([
        _chat_entity("messi", "Lionel Messi"),
        _chat_entity("neymar", "Neymar"),
        _chat_entity("wd:Q7156", "FC Barcelona", "Club", aliases=["Barcelona"]),
    ])
    request = ChatRequest(
        message="Neymar cũng đá cho đội đó à?",
        history=[{"role": "user", "content": "Messi từng chơi cho Barcelona không?"}],
    )
    plan = understand_question(request, index, load_chat_settings().retrieval, request.history)
    assert {item.summary.entity_id for item in plan.entities} == {"neymar", "wd:Q7156"}
    assert plan.relation_types == {"PLAYED_FOR", "LOANED_TO"}


def test_indirect_path_does_not_accept_a_made_up_claim_with_valid_citation_numbers() -> None:
    messi = _chat_entity("messi", "Lionel Messi")
    psg = _chat_entity("psg", "Paris Saint-Germain FC", "Club")
    diarra = _chat_entity("diarra", "Lassana Diarra")
    ronaldo = _chat_entity("ronaldo", "Cristiano Ronaldo")
    rows = [
        _edge(messi.summary, psg.summary, "PLAYED_FOR", "messi-psg"),
        _edge(diarra.summary, psg.summary, "TRANSFERRED_TO", "diarra-psg"),
        _edge(ronaldo.summary, diarra.summary, "TEAMMATE_OF", "cr-diarra"),
    ]
    repo = IntentRepository(messi.summary, rows)
    repo.entity_name_index = EntityNameIndex([messi, psg, diarra, ronaldo])
    repo.paths = lambda *_a, **_kw: [
        PathResult(
            hops=3, nodes=[messi.summary, psg.summary, diarra.summary, ronaldo.summary],
            edges=[row.edge for row in rows],
        ),
    ]
    calls = []

    def false_claim(**kwargs):
        calls.append(kwargs)
        if "allowed_intents" in kwargs["input"]:
            return SimpleNamespace(output_text='{"intent":"relationship","entities":["Messi","Cristiano Ronaldo"]}')
        return SimpleNamespace(output_text="Messi và Cristiano Ronaldo từng thi đấu cùng nhau tại PSG [1, 2].")

    service = ChatService(
        client=SimpleNamespace(responses=SimpleNamespace(create=false_claim)),
        model="test-model", provider="openai",
    )
    result = service.answer(
        ChatRequest(message="Messi và Cristiano Ronaldo có mối quan hệ như nào?"), repo,
    )

    assert result.grounded and result.hops == 3
    assert len(calls) == 1 and "allowed_intents" in calls[0]["input"]
    assert "liên kết gián tiếp" in result.answer
    assert "Messi từng thi đấu cho Paris Saint-Germain FC. [1]" in result.answer
    assert "Lassana Diarra từng chuyển đến Paris Saint-Germain FC. [2]" in result.answer
    assert "Cristiano Ronaldo từng là đồng đội của Lassana Diarra. [3]" in result.answer
    assert "thi đấu cùng nhau" not in result.answer


def test_explicit_teammate_lookup_confirms_short_names_and_preserves_the_club() -> None:
    cristiano = _chat_entity("cr7", "Cristiano Ronaldo")
    ronaldo_brazil = _chat_entity("r9", "Ronaldo (Brazilian footballer)")
    ronaldinho = _chat_entity("ronaldinho", "Ronaldinho", aliases=["Ronaldo de Assis Moreira"])
    madrid = _chat_entity("madrid", "Real Madrid CF", "Club", aliases=["Real Madrid"])
    sociedad = _chat_entity("sociedad", "Real Sociedad", "Club")
    betis = _chat_entity("betis", "Real Betis", "Club")
    benzema = _chat_entity("benzema", "Karim Benzema")
    row = _edge(cristiano.summary, benzema.summary, "TEAMMATE_OF", "madrid-teammate")
    repo = IntentRepository(cristiano.summary, [])
    repo.entity_name_index = EntityNameIndex([
        cristiano, ronaldo_brazil, ronaldinho, sociedad, betis,
        replace(madrid, metrics={"pagerank": 0.01}),
    ])
    calls = []

    def club_teammates(player_id, club_id, **_kwargs):
        calls.append((player_id, club_id))
        return [row]

    repo.club_teammates = club_teammates
    service = ChatService(
        client=SimpleNamespace(responses=SimpleNamespace(
            create=lambda **_: pytest.fail("Explicit club questions should skip the classifier"),
        )),
        model="test-model", provider="openai",
    )
    request = ChatRequest(message="Ronaldo thi đấu cùng với ai ở Real?")

    player_question = service.answer(request, repo)
    assert player_question.clarification is not None
    assert player_question.clarification.mention == "ronaldo"
    assert [choice.entity_id for choice in player_question.clarification.choices] == ["cr7", "r9"]

    # "Real" không cần hỏi lại: Real Madrid nổi trội hẳn các CLB trùng tên.
    request.entity_selections.append(ChatEntitySelection(mention="ronaldo", entity_id="cr7"))
    response = service.answer(request, repo)
    assert response.clarification is None
    assert response.grounded and response.citations
    assert "Karim Benzema" in response.answer
    assert calls == [("cr7", "madrid")]

    plan = service.plan(ChatRequest(
        message="Cristiano Ronaldo thi đấu cùng với ai ở Real Sociedad?",
    ), repo, [])
    assert [item.summary.entity_id for item in plan.entities] == ["cr7", "sociedad"]


@pytest.mark.parametrize(("rico_pagerank", "expected"), [
    (0.0001, "thierry"),  # Thierry Henry nổi trội: trả lời luôn
    (0.0002, None),       # hai người ngang nhau: hỏi lại
])
@pytest.mark.parametrize("classification", [
    '{"intent":"played_for_club","entities":["Henry"]}',
    '{"intent":"arbitrary"}',  # classifier hỏng, rule dự phòng cũng phải chọn như vậy
])
def test_a_shared_surname_resolves_to_the_prominent_person_or_asks(
    rico_pagerank, expected, classification,
) -> None:
    thierry = replace(_chat_entity("thierry", "Thierry Henry"), metrics={"pagerank": 0.0003})
    rico = replace(_chat_entity("rico", "Rico Henry"), metrics={"pagerank": rico_pagerank})
    repo = IntentRepository(thierry.summary, [])
    repo.entity_name_index = EntityNameIndex([rico, thierry])
    service, _calls = _scripted_service(classification)

    plan = service.plan(ChatRequest(message="Henry từng chơi cho những CLB nào?"), repo, [])

    if expected:
        assert plan.clarification is None
        assert [item.summary.entity_id for item in plan.entities] == [expected]
    else:
        assert plan.clarification is not None
        assert [choice.entity_id for choice in plan.clarification.choices] == ["thierry", "rico"]


@pytest.mark.parametrize("question", [
    "Cristiano Ronaldo thi đấu cùng với ai ở Real Madrid mùa 2010/11?",
    "Viết một bài thơ có câu Cristiano Ronaldo thi đấu cùng với ai ở Real Madrid",
])
def test_teammate_fast_path_leaves_extra_scope_to_the_existing_planner(question: str) -> None:
    index = EntityNameIndex([
        _chat_entity("cr7", "Cristiano Ronaldo"),
        _chat_entity("madrid", "Real Madrid CF", "Club", aliases=["Real Madrid"]),
    ])
    assert deterministic_plan(ChatRequest(message=question), index, load_chat_settings().retrieval, []) is None


def test_semantic_teammate_followup_recovers_the_person_from_history() -> None:
    index = EntityNameIndex([
        _chat_entity("messi", "Lionel Messi"),
        _chat_entity("psg", "Paris Saint-Germain FC", "Club", aliases=["PSG"]),
        _chat_entity("madrid", "Real Madrid CF", "Club", aliases=["Real Madrid"]),
    ])
    history = [
        ChatTurn(role="user", content="Messi từng đá cho những đội nào?"),
        ChatTurn(role="assistant", content="Lionel Messi từng chơi cho PSG."),
        ChatTurn(role="user", content="Anh ấy có từng chơi cho Real Madrid không?"),
        ChatTurn(role="assistant", content="Snapshot chưa ghi nhận quan hệ này."),
        ChatTurn(role="user", content="Thế còn Inter Miami?"),
        ChatTurn(role="assistant", content="Chưa tìm thấy tên khớp với Inter Miami."),
    ]
    semantic = SemanticClassification(intent="teammates", entities=["PSG"], seasons=["2022/23"])
    request = ChatRequest(message="Ở PSG anh ấy chơi cùng những ai mùa 2022/23?")
    settings = load_chat_settings().retrieval

    plan = plan_from_semantic(semantic, request, index, settings, history)

    assert [item.summary.entity_id for item in plan.entities] == ["messi", "psg"]
    assert plan.seasons == ("2022/23",)
    assert plan.response_note is None


@pytest.mark.parametrize("names", [["Ronaldo", "Rivaldo"], ["Ronaldo"], ["Rivaldo"]])
def test_semantic_group_followup_accepts_the_previously_selected_ronaldo(names: list[str]) -> None:
    index = EntityNameIndex([
        _chat_entity("cr7", "Cristiano Ronaldo"),
        _chat_entity("r9", "Ronaldo (Brazilian footballer)"),
        _chat_entity("rivaldo", "Rivaldo"),
    ])
    history = [
        ChatTurn(role="user", content="Ronaldo từng chơi cho CLB nào?"),
        ChatTurn(role="assistant", content="Cristiano Ronaldo từng chơi cho Real Madrid."),
        ChatTurn(role="user", content="Thế còn Rivaldo?"),
    ]
    request = ChatRequest(
        message="Họ cùng thi đấu ở CLB nào tại Tây Ban Nha?",
        entity_selections=[ChatEntitySelection(mention="ronaldo", entity_id="cr7")],
    )
    semantic = SemanticClassification(
        intent="shared_club", entities=names, country="tay ban nha",
    )

    plan = plan_from_semantic(semantic, request, index, load_chat_settings().retrieval, history)

    assert plan.clarification is None
    assert [item.summary.entity_id for item in plan.entities] == ["cr7", "rivaldo"]
    assert plan.scope is not None and plan.scope.country


def test_teammate_lookup_uses_club_and_season_as_filters() -> None:
    haaland = _chat_entity("haaland", "Erling Haaland")
    city = _chat_entity("city", "Manchester City F.C.", "Club", aliases=["Manchester City"])
    teammate = _chat_entity("de-bruyne", "Kevin De Bruyne")
    row = _edge(teammate.summary, haaland.summary, "TEAMMATE_OF", "squad")
    row = replace(
        row,
        edge=row.edge.model_copy(update={"seasons": ["2022/23", "2023/24"]}),
        evidence=[
            _evidence("squad-2324", "Manchester City F.C. squad table for the 2023/24 season."),
            _evidence("squad-2223", "Manchester City F.C. squad table for the 2022/23 season."),
        ],
    )
    repo = IntentRepository(haaland.summary, [])
    repo.entity_name_index = EntityNameIndex([haaland, city, teammate])

    def club_teammates(player_id, club_id, *, other_id, seasons):
        assert (player_id, club_id, other_id) == ("haaland", "city", None)
        assert "2022/23" in seasons
        return [row, row]

    repo.club_teammates = club_teammates
    service = ChatService(client=SimpleNamespace(), model="test-model", provider="openai")
    result = service.answer(
        ChatRequest(message="Haaland chơi cùng ai ở Manchester City mùa 2022/23?"), repo,
    )

    assert result.grounding_status == "fully_grounded"
    assert result.answer.count("Kevin De Bruyne") == 1
    assert "2022/23" in result.answer and "2023/24" not in result.answer
    assert len(result.citations) == 1
    assert "2022/23" in result.citations[0].sentence


def test_dated_club_overlap_is_partial_and_excludes_a_shared_boundary_year() -> None:
    messi = _chat_entity("messi", "Lionel Messi")
    psg = _chat_entity("wd:Q483020", "Paris Saint-Germain FC", "Club")
    neymar = _chat_entity("neymar", "Neymar")
    successor = _chat_entity("successor", "Later Arrival")
    repo = IntentRepository(messi.summary, [])
    repo.entity_name_index = EntityNameIndex([messi, psg, neymar, successor])

    def membership(person: RetrievedEntity, start: int, end: int) -> EvidenceBackedEdge:
        row = _edge(person.summary, psg.summary, "PLAYED_FOR", person.summary.entity_id)
        return replace(
            row, edge=row.edge.model_copy(update={"start_year": start, "end_year": end}),
            evidence=[_evidence(person.summary.entity_id, f"Career table for {person.summary.name}")],
        )

    repo.club_teammates = lambda *_a, **_kw: []
    repo.dated_club_memberships = lambda *_a, **_kw: [
        membership(messi, 2021, 2023),
        membership(neymar, 2017, 2023),
        membership(successor, 2023, 2026),
    ]
    service = ChatService(client=SimpleNamespace(), model="test-model", provider="openai")
    result = service.answer(ChatRequest(message="Messi chơi cùng ai ở PSG?"), repo)

    assert result.grounding_status == "partially_grounded"
    assert "Neymar" in result.answer and "2021–2023" in result.answer
    assert "Later Arrival" not in result.answer
    assert "chưa xác nhận họ cùng đội hình hoặc cùng ra sân" in result.answer
    assert len(result.citations) == 2


@pytest.mark.parametrize("question", [
    "messi từng thi đấu cùng với ai",
    "messi từng đá cùng với ai",
])
def test_teammate_list_uses_dated_memberships_when_direct_edges_are_missing(question) -> None:
    messi = _chat_entity("messi", "Lionel Messi")
    neymar = _chat_entity("neymar", "Neymar")
    successor = _chat_entity("successor", "Later Arrival")
    psg = _chat_entity("psg", "Paris Saint-Germain FC", "Club")
    barca = _chat_entity("barca", "FC Barcelona", "Club")
    repo = IntentRepository(messi.summary, [])
    repo.entity_name_index = EntityNameIndex([messi, neymar, successor, psg, barca])

    def membership(person, club, start, end):
        identifier = f"{person.summary.entity_id}-{club.summary.entity_id}"
        row = _edge(person.summary, club.summary, "PLAYED_FOR", identifier)
        return replace(
            row, edge=row.edge.model_copy(update={"start_year": start, "end_year": end}),
            evidence=[_evidence(identifier, f"Career table for {person.summary.name}")],
        )

    def dated_memberships(player_id, club_id, *, other_id):
        assert (player_id, club_id, other_id) == ("messi", None, None)
        return [
            membership(messi, psg, 2021, 2023),
            membership(neymar, psg, 2017, 2023),
            membership(neymar, barca, 2013, 2017),
            membership(successor, psg, 2023, 2026),
        ]

    repo.dated_club_memberships = dated_memberships
    def create(**kwargs):
        assert "allowed_intents" in kwargs["input"]
        return SimpleNamespace(output_text='{"intent":"teammates","entities":["messi"]}')

    service = ChatService(
        client=SimpleNamespace(responses=SimpleNamespace(create=create)),
        model="test-model", provider="openai",
    )
    result = service.answer(ChatRequest(message=question), repo)

    assert repo.requested_relation_types == {"TEAMMATE_OF"}
    assert result.grounding_status == "partially_grounded"
    assert result.answer.count("Neymar") == 1
    assert "2021–2023 tại Paris Saint-Germain FC" in result.answer
    assert "Later Arrival" not in result.answer
    assert len(result.citations) == 2


@pytest.mark.parametrize(("neymar_score", "expected"), [
    (0.01, "Lionel Messi và Neymar có cùng PageRank"),
    (0.02, "Neymar có PageRank cao hơn"),
    (None, "chưa có PageRank của Neymar"),
])
def test_follow_up_compares_only_the_metric_of_the_previous_question_entities(
    neymar_score, expected,
) -> None:
    messi = replace(_chat_entity("messi", "Lionel Messi"), metrics={"pagerank": 0.01})
    neymar = replace(_chat_entity("neymar", "Neymar"), metrics={"pagerank": neymar_score})
    chelsea = replace(_chat_entity("chelsea", "Chelsea F.C.", "Club"), metrics={"pagerank": 0.9})
    repo = IntentRepository(messi.summary, [])
    repo.entity_name_index = EntityNameIndex([messi, neymar, chelsea])

    def create(**kwargs):
        assert "allowed_intents" in kwargs["input"]
        return SimpleNamespace(output_text=(
            '{"intent":"metric_ranking","entities":["Chelsea F.C."],'
            '"ranking":{"metric":"pagerank","limit":1}}'
        ))

    service = ChatService(
        client=SimpleNamespace(responses=SimpleNamespace(create=create)),
        model="test-model", provider="openai",
    )
    result = service.answer(ChatRequest(
        message="ai có pagerank lớn hơn",
        history=[
            {"role": "user", "content": "cần bao nhiêu đường thì nối được messi với neymar"},
            {"role": "assistant", "content": "Có một đường qua Chelsea F.C."},
        ],
    ), repo)

    assert expected in result.answer
    assert "Chelsea" not in result.answer
    assert [entity.entity_id for entity in result.entities] == ["messi", "neymar"]
    assert result.grounded == (neymar_score is not None)
    assert result.paths == []


def test_explicit_path_request_keeps_both_endpoints_when_model_returns_unknown() -> None:
    messi = _chat_entity("messi", "Lionel Messi")
    neymar = _chat_entity("neymar", "Neymar")
    barca = _chat_entity("barca", "FC Barcelona", "Club")
    rows = [
        _edge(messi.summary, barca.summary, "PLAYED_FOR", "messi-barca"),
        _edge(neymar.summary, barca.summary, "PLAYED_FOR", "neymar-barca"),
    ]
    repo = IntentRepository(messi.summary, rows)
    repo.entity_name_index = EntityNameIndex([messi, neymar, barca])
    repo.paths = lambda *_args, **_kwargs: [PathResult(
        hops=2, nodes=[messi.summary, barca.summary, neymar.summary],
        edges=[row.edge for row in rows],
    )]

    def create(**kwargs):
        assert "allowed_intents" in kwargs["input"]
        return SimpleNamespace(output_text='{"intent":"unknown","entities":[]}')

    service = ChatService(
        client=SimpleNamespace(responses=SimpleNamespace(create=create)),
        model="test-model", provider="openai",
    )
    result = service.answer(
        ChatRequest(message="cần bao nhiêu đường thì nối được messi với neymar"), repo,
    )

    assert result.hops == 2 and result.grounded
    assert [entity.entity_id for entity in result.entities] == ["messi", "neymar"]


@pytest.mark.parametrize(
    ("right_club", "right_span", "expected"),
    [
        ("barca", (2003, 2008), "2004 đến 2008"),
        ("barca", (1995, 2000), "không trùng nhau"),
        ("milan", (2003, 2008), "chưa ghi nhận CLB chung"),
    ],
)
@pytest.mark.parametrize("question", ["Ronaldinho và messi cùng thi đấu ở clb nào", "ronaldinho messi chung clb nao"])
def test_shared_club_question_compares_two_playing_histories(right_club, right_span, expected, question) -> None:
    messi = _chat_entity("messi", "Lionel Messi")
    ronaldinho = _chat_entity("ronaldinho", "Ronaldinho")
    clubs = {
        "barca": _chat_entity("barca", "FC Barcelona", "Club"),
        "milan": _chat_entity("milan", "AC Milan", "Club"),
    }
    repo = IntentRepository(messi.summary, [])
    repo.entity_name_index = EntityNameIndex([messi, ronaldinho, *clubs.values()])

    def membership(person, club, years):
        row = _edge(person.summary, club.summary, "PLAYED_FOR", person.summary.entity_id)
        return replace(
            row,
            edge=row.edge.model_copy(update={"start_year": years[0], "end_year": years[1]}),
            evidence=[_evidence(person.summary.entity_id, f"Career table for {person.summary.name}")],
        )

    repo.playing_club_edges = lambda _ids: [
        membership(ronaldinho, clubs[right_club], right_span),
        membership(messi, clubs["barca"], (2004, 2021)),
    ]
    service = ChatService(client=SimpleNamespace(), model="test-model", provider="openai")
    response = service.answer(ChatRequest(message=question), repo)

    assert response.grounding_status == "partially_grounded"
    assert expected in response.answer
    assert len(response.citations) == 2


@pytest.mark.parametrize(
    ("country", "status"),
    [("Tây Ban Nha", "partially_grounded"), ("Anh", "insufficient_evidence")],
)
def test_shared_club_question_preserves_the_country_filter(country, status) -> None:
    messi = _chat_entity("messi", "Lionel Messi")
    ronaldinho = _chat_entity("ronaldinho", "Ronaldinho")
    barca = _chat_entity("barca", "FC Barcelona", "Club", country="Spain")
    repo = IntentRepository(messi.summary, [])
    repo.entity_name_index = EntityNameIndex([messi, ronaldinho, barca])

    rows = []
    for player, start, end in [(messi, 2004, 2021), (ronaldinho, 2003, 2008)]:
        row = _edge(player.summary, barca.summary, "PLAYED_FOR", player.summary.entity_id)
        rows.append(replace(
            row, edge=row.edge.model_copy(update={"start_year": start, "end_year": end}),
            evidence=[_evidence(player.summary.entity_id, f"Career table for {player.summary.name}")],
        ))
    repo.playing_club_edges = lambda _ids: rows
    service = ChatService(client=SimpleNamespace(), model="test-model", provider="openai")
    response = service.answer(
        ChatRequest(message=f"Ronaldinho và Messi cùng thi đấu ở CLB nào tại {country}?"), repo,
    )

    assert response.grounding_status == status
    assert ("FC Barcelona" in response.answer) == (country == "Tây Ban Nha")


PSG_HISTORY = [
    ChatTurn(role="user", content="Messi từng đá cho những đội nào?"),
    ChatTurn(role="assistant", content="Lionel Messi: Paris Saint-Germain *(FC) (2021–2023)* [1]."),
]


@pytest.mark.parametrize(
    ("message", "classification", "entities", "seasons", "years", "excluded"),
    [
        # Season and years copied from the assistant's answer, not asked for by the user.
        (
            "Ở PSG anh ấy chơi cùng những ai?",
            '{"intent":"teammates","entities":["PSG"],"seasons":["2021/22"],'
            '"start_year":2021,"end_year":2023}',
            {"messi", "psg"}, (), None, set(),
        ),
        # An exclusion the user never wrote must not drop PSG from the plan.
        (
            "Ở PSG anh ấy chơi cùng những ai?",
            '{"intent":"teammates","entities":["PSG"],"excluded_entities":["Paris Saint-Germain"]}',
            {"messi", "psg"}, (), None, set(),
        ),
        # The club the user named in this question must not be dropped.
        (
            "Ở PSG anh ấy chơi cùng những ai?",
            '{"intent":"teammates","entities":["Messi"]}',
            {"messi", "psg"}, (), None, set(),
        ),
        (
            "Anh ấy có từng chơi cho PSG không?",
            '{"intent":"played_for_club","entities":["Messi"]}',
            {"messi", "psg"}, (), None, set(),
        ),
        # Filters the user did write are kept.
        (
            "Ở PSG anh ấy chơi cùng những ai mùa 2022/23?",
            '{"intent":"teammates","entities":["PSG"],"seasons":["2022/23"],"start_year":2022}',
            {"messi", "psg"}, ("2022/23",), (2022, None), set(),
        ),
        (
            "Messi nối với Neymar thế nào nếu không đi qua PSG?",
            '{"intent":"path","entities":["Messi","Neymar"],"excluded_entities":["PSG"]}',
            {"messi", "neymar"}, (), None, {"psg"},
        ),
    ],
)
def test_classifier_filters_must_come_from_the_users_words(
    message, classification, entities, seasons, years, excluded,
) -> None:
    repo = IntentRepository(_chat_entity("messi", "Lionel Messi").summary, [])
    repo.entity_name_index = EntityNameIndex([
        _chat_entity("messi", "Lionel Messi"),
        _chat_entity("neymar", "Neymar"),
        _chat_entity("psg", "Paris Saint-Germain FC", "Club", aliases=["PSG"]),
    ])
    service, _calls = _scripted_service(classification)

    plan = service.plan(ChatRequest(message=message, history=PSG_HISTORY), repo, PSG_HISTORY)

    assert {item.summary.entity_id for item in plan.entities} == entities
    assert plan.excluded_ids == excluded
    assert plan.seasons == seasons
    assert (plan.scope.years if plan.scope else None) == years


PEP_MESSI_HISTORY = [
    ChatTurn(role="user", content="Pep Guardiola từng huấn luyện những cầu thủ nào?"),
    ChatTurn(role="assistant", content="Pep Guardiola: Lionel Messi [1]."),
    ChatTurn(role="user", content="Messi có từng chơi cho Real Madrid không?"),
    ChatTurn(role="assistant", content="Không thấy dẫn chứng."),
]


@pytest.mark.parametrize(("message", "classification", "observed"), [
    # A source lookup the user never asked for.
    (
        "Cộng đồng lớn nhất trong đồ thị là gì?",
        '{"intent":"analytics:community","entities":[],"source_number":1}',
        lambda plan: plan.response_note is None and plan.analytics_categories == {"community"},
    ),
    # The relation the user wrote wins over the one kept from the previous turn.
    (
        "Ông ấy từng chơi cho CLB nào?",
        '{"intent":"coached_players","entities":["Pep Guardiola"]}',
        lambda plan: plan.relation_types == {"PLAYED_FOR", "LOANED_TO"},
    ),
    # A ranking needs a ranking word in the question.
    (
        "Đổi chủ đề: đồ thị có bao nhiêu cạnh?",
        '{"intent":"metric_ranking","entities":[],"ranking":{"metric":"pagerank","limit":1}}',
        lambda plan: plan.metric_query is None and plan.analytics_categories == {"overview"},
    ),
    # The analytics topic the user wrote wins over the one kept from the previous turn.
    (
        "Thế còn số đỉnh?",
        '{"intent":"analytics:degree","entities":[],"wants_list":true,"result_limit":10}',
        lambda plan: plan.analytics_categories == {"overview"},
    ),
    # An unrequested exclusion is dropped; the unknown club is still reported as unknown.
    (
        "Thế còn Inter Miami?",
        '{"intent":"played_for_club","entities":["Inter Miami"],"excluded_entities":["Messi"]}',
        lambda plan: plan.missing_mention == "Inter Miami" and not plan.excluded_ids,
    ),
    # A leading "Vậy" does not hide an explicit relationship question.
    (
        "Vậy Pep Guardiola với Messi có quan hệ gì?",
        '{"intent":"teammates","entities":["Messi"]}',
        lambda plan: plan.semantic_intent == "relationship"
        and {item.summary.entity_id for item in plan.entities} == {"pep", "messi"},
    ),
    # A classification with the entity list left out is still a valid classification.
    (
        "Dữ liệu được cập nhật vào ngày nào?",
        '{"intent":"snapshot_date"}',
        lambda plan: plan.snapshot_date_requested,
    ),
    # The metric the user wrote wins over the metric of the previous comparison.
    (
        "Còn degree thì sao?",
        '{"intent":"compare_metric","comparison_metric":"pagerank","entities":["Pep Guardiola","Messi"]}',
        lambda plan: plan.metric_comparison == "degree",
    ),
    # A teammate count is not a metric comparison.
    (
        "Messi có bao nhiêu đồng đội?",
        '{"intent":"compare_metric","comparison_metric":"degree","entities":["Messi","Pep Guardiola"]}',
        lambda plan: plan.teammate_counts and plan.metric_comparison is None
        and [item.summary.entity_id for item in plan.entities] == ["messi"],
    ),
    # Goal tallies are out of the graph's scope even when the model calls them unknown.
    (
        "Messi ghi bao nhiêu bàn ở World Cup 2022?",
        '{"intent":"unknown"}',
        lambda plan: plan.response_note == messages.NO_MATCH_STATISTICS,
    ),
    # "X là ai?" with a misspelt name looks the person up instead of refusing.
    (
        "Lionel Mesi là ai?",
        '{"intent":"unknown","entities":["Lionel Mesi"]}',
        lambda plan: plan.semantic_intent == "relationship"
        and [item.summary.entity_id for item in plan.entities] == ["messi"],
    ),
    (
        "Lionel Mesi là ai?",
        '{"intent":"unknown"}',
        lambda plan: [item.summary.entity_id for item in plan.entities] == ["messi"],
    ),
    # A long list of exclusions copied from the previous answer does not void the classification.
    (
        "Họ cùng thi đấu ở CLB nào?",
        '{"intent":"shared_club","entities":["Pep Guardiola","Messi"],"excluded_entities":'
        '["A","B","C","D","E","F","G"]}',
        lambda plan: plan.semantic_intent == "shared_club" and not plan.excluded_ids,
    ),
    # A source question is not a metric comparison, whatever the model kept from before.
    (
        "Nguồn số 1 nói gì?",
        '{"intent":"compare_metric","comparison_metric":"pagerank","entities":["Pep Guardiola","Messi"]}',
        lambda plan: plan.metric_comparison is None,
    ),
    # "Thế còn X?" asks the relation the user last wrote, not one the model kept.
    (
        "Thế còn Pep Guardiola thì sao?",
        '{"intent":"coached_players","entities":["Pep Guardiola"]}',
        lambda plan: plan.relation_types == {"PLAYED_FOR", "LOANED_TO"},
    ),
])
def test_the_users_words_override_the_classifier(message, classification, observed) -> None:
    repo = IntentRepository(_chat_entity("pep", "Pep Guardiola").summary, [])
    repo.entity_name_index = EntityNameIndex([
        _chat_entity("pep", "Pep Guardiola"),
        _chat_entity("messi", "Lionel Messi"),
        _chat_entity("real", "Real Madrid CF", "Club"),
    ])
    service, _calls = _scripted_service(classification)

    plan = service.plan(
        ChatRequest(message=message, history=PEP_MESSI_HISTORY), repo, PEP_MESSI_HISTORY,
    )

    assert observed(plan)


ENCISO_HISTORY = [
    ChatTurn(role="user", content="ai là người có pagerank cao nhất"),
    ChatTurn(role="assistant", content="1. Julio Enciso có PageRank 0.001232733495."),
]


@pytest.mark.parametrize(("message", "classification", "observed"), [
    # The relation the user wrote beats a ranking the user never asked for.
    (
        "anh ấy là đồng đội của ai",
        '{"intent":"reverse_ranking","entities":["Julio Enciso"],'
        '"ranking":{"metric":"pagerank","descending":false,"limit":1}}',
        lambda plan: plan.relation_types == {"TEAMMATE_OF"} and plan.metric_query is None
        and [item.summary.entity_id for item in plan.entities] == ["enciso"],
    ),
    # A null optional field means "not set"; it must not discard the classification.
    (
        "Julio Enciso",
        '{"intent":"teammates","entities":["Julio Enciso"],"seasons":null,"country":null}',
        lambda plan: plan.semantic_intent == "teammates",
    ),
    # A general question asks for every relation, not the one the model guessed.
    (
        "anh ấy có những mối quan hệ gì",
        '{"intent":"teammates","entities":["Julio Enciso"],"wants_list":true}',
        lambda plan: plan.semantic_intent == "relationship" and not plan.relation_types,
    ),
    # "anh ấy" still points at the ranked player when the model leaves the entity out.
    (
        "anh ấy là đồng đội của  ai",
        '{"intent":"metric_ranking","entities":[],"ranking":{"metric":"pagerank","descending":true,"limit":1}}',
        lambda plan: plan.relation_types == {"TEAMMATE_OF"}
        and [item.summary.entity_id for item in plan.entities] == ["enciso"],
    ),
])
def test_follow_ups_about_a_ranked_player(message, classification, observed) -> None:
    enciso = _chat_entity("enciso", "Julio Enciso")
    repo = IntentRepository(enciso.summary, [])
    repo.entity_name_index = EntityNameIndex([enciso])
    service, _calls = _scripted_service(classification)

    plan = service.plan(ChatRequest(message=message, history=ENCISO_HISTORY), repo, ENCISO_HISTORY)

    assert observed(plan)


def test_graph_list_names_the_relation_from_the_asked_entitys_side() -> None:
    pep = _chat_entity("pep", "Pep Guardiola").summary
    haaland = _chat_entity("haaland", "Erling Haaland").summary
    repo = IntentRepository(haaland, [_edge(pep, haaland, "COACHED_PLAYER", "coach")])
    service, _calls = _scripted_service(
        '{"intent":"coached_players","entities":["Haaland"],"wants_list":true}',
    )

    result = service.answer(ChatRequest(message="Ai từng huấn luyện Haaland?"), repo)

    assert result.answer == "Erling Haaland từng được huấn luyện bởi: Pep Guardiola [1]."


def test_self_contained_ranking_question_ignores_the_previous_analytics_topic() -> None:
    repo = IntentRepository(_chat_entity("messi", "Lionel Messi").summary, [])
    history = [
        ChatTurn(role="user", content="Loại quan hệ nào phổ biến nhất?"),
        ChatTurn(role="assistant", content="Quan hệ phổ biến nhất là PLAYED_FOR."),
    ]
    service, calls = _scripted_service(
        '{"intent":"analytics:overview","entities":[],"source_number":3}',
    )

    ranking = service.plan(
        ChatRequest(message="Top 5 cầu thủ có PageRank cao nhất?", history=history), repo, history,
    )
    follow_up = service.plan(
        ChatRequest(message="Còn thấp nhất thì sao?", history=history), repo, history,
    )

    assert ranking.metric_query is not None
    assert (ranking.metric_query.metric, ranking.metric_query.limit) == ("pagerank", 5)
    assert ranking.metric_query.players_only
    assert len(calls) == 1  # only the follow-up, which names no metric, reached the model
    assert follow_up.metric_query is None


@pytest.mark.parametrize(("message", "players_only", "entity_type"), [
    ("Top 5 cầu thủ có PageRank cao nhất?", True, "Person"),
    ("Top 5 CLB có PageRank cao nhất?", False, "Club"),
])
def test_ranking_keeps_the_entity_filter_the_user_wrote(message, players_only, entity_type) -> None:
    repo = IntentRepository(_chat_entity("messi", "Lionel Messi").summary, [])
    service, _calls = _scripted_service(
        '{"intent":"metric_ranking","entities":[],"ranking":{"metric":"pagerank","limit":5}}',
    )

    plan = service.plan(ChatRequest(message=message), repo, [])

    assert plan.metric_query is not None
    assert (plan.metric_query.players_only, plan.metric_query.entity_type) == (
        players_only, entity_type,
    )


@pytest.mark.parametrize("classification", [
    '{"intent":"conflicts","entities":["Pep Guardiola"]}',
    "classifier unavailable",
])
def test_conflict_question_retrieves_conflicted_with_edges(classification: str) -> None:
    pep = _chat_entity("pep", "Pep Guardiola", roles=["coach"]).summary
    zlatan = _chat_entity("zlatan", "Zlatan Ibrahimović").summary
    repo = IntentRepository(pep, [_edge(pep, zlatan, "CONFLICTED_WITH", "conflict")])
    service, _calls = _scripted_service(
        classification, "Pep Guardiola từng có mâu thuẫn với Zlatan Ibrahimović [1].",
    )

    result = service.answer(ChatRequest(message="Pep Guardiola có xung đột với ai không?"), repo)

    assert repo.requested_relation_types == {"CONFLICTED_WITH"}
    assert [entity.entity_id for entity in result.entities] == ["pep"]
    assert result.grounding_status == "fully_grounded"
    assert "Zlatan Ibrahimović" in result.answer


@pytest.mark.parametrize(("snapshot_floor", "expected"), [
    (0.0001704123399, "không phân biệt"),
    (0.0000500000000, "có cùng PageRank (0.0001704123399)"),
])
def test_pagerank_tie_at_the_snapshot_floor_is_not_reported_as_meaningful(
    snapshot_floor, expected,
) -> None:
    value = 0.0001704123399
    messi = replace(_chat_entity("messi", "Lionel Messi"), metrics={"pagerank": value})
    ronaldo = replace(_chat_entity("cr7", "Cristiano Ronaldo"), metrics={"pagerank": value})
    repo = IntentRepository(
        messi.summary, [],
        metric_rows=(
            {"metric": "pagerank", "entity_id": "floor", "name": "Floor", "value": snapshot_floor},
            {"metric": "pagerank", "entity_id": "messi", "name": "Lionel Messi", "value": value},
        ),
    )
    repo.entity_name_index = EntityNameIndex([messi, ronaldo])
    service, _calls = _scripted_service(
        '{"intent":"compare_metric","entities":["Messi","Cristiano Ronaldo"],'
        '"comparison_metric":"pagerank"}',
    )

    request = ChatRequest(message="So sánh PageRank của Messi và Cristiano Ronaldo")
    result = service.answer(request, repo)

    assert expected in result.answer
    assert ("bậc kết nối" in result.answer) == (expected == "không phân biệt")


@pytest.mark.parametrize(("message", "classification", "expected"), [
    (
        "Messi từng đá cho những đội nào?",
        '{"intent":"played_for_club","entities":["Messi"],"wants_list":true}',
        "Lionel Messi từng thi đấu cho: FC Barcelona [1], Paris Saint-Germain FC [2].",
    ),
    # The wording asks for a list even when the classifier omits wants_list.
    (
        "Messi từng đá cho những đội nào?",
        '{"intent":"played_for_club","entities":["Messi"]}',
        "Lionel Messi từng thi đấu cho: FC Barcelona [1], Paris Saint-Germain FC [2].",
    ),
    (
        "Kể 1 đội Messi từng đá",
        '{"intent":"played_for_club","entities":["Messi"],"result_limit":1}',
        "Lionel Messi từng thi đấu cho: FC Barcelona [1].",
    ),
])
def test_list_question_answers_with_the_graph_list_instead_of_model_prose(
    message, classification, expected,
) -> None:
    messi = _chat_entity("messi", "Lionel Messi").summary
    barca = _chat_entity("barca", "FC Barcelona", "Club").summary
    psg = _chat_entity("psg", "Paris Saint-Germain FC", "Club").summary
    repo = IntentRepository(messi, [
        _edge(messi, barca, "PLAYED_FOR", "barca"),
        _edge(messi, psg, "PLAYED_FOR", "psg"),
    ])
    service, calls = _scripted_service(
        classification,
        "Lionel Messi chơi cho FC Barcelona từ 2004 đến 2019 [1] và Paris Saint-Germain FC [2].",
    )

    result = service.answer(ChatRequest(message=message), repo)

    assert result.answer == expected
    assert result.grounding_status == "fully_grounded"
    assert len(calls) == 1  # only the classifier ran; no model prose to invent dates


def test_a_pronoun_points_at_the_person_being_asked_about() -> None:
    pep, de_bruyne = _chat_entity("pep", "Pep Guardiola"), _chat_entity("kdb", "Kevin De Bruyne")
    repo = IntentRepository(pep.summary, [])
    repo.entity_name_index = EntityNameIndex([pep, de_bruyne])
    history = [
        ChatTurn(role="user", content="Pep Guardiola từng huấn luyện những cầu thủ nào?"),
        ChatTurn(role="assistant", content="Pep Guardiola từng huấn luyện: Kevin De Bruyne [1]."),
    ]
    service, _calls = _scripted_service('{"intent":"conflicts","entities":["Kevin De Bruyne"]}')

    plan = service.plan(ChatRequest(message="Ông ấy có xung đột với ai không?", history=history), repo, history)

    assert [item.summary.entity_id for item in plan.entities] == ["pep"]


def test_a_pair_reference_keeps_both_people() -> None:
    pep, messi = _chat_entity("pep", "Pep Guardiola"), _chat_entity("messi", "Lionel Messi")
    repo = IntentRepository(pep.summary, [])
    repo.entity_name_index = EntityNameIndex([pep, messi])
    history = [
        ChatTurn(role="user", content="Pep Guardiola và Lionel Messi từng ở CLB nào?"),
        ChatTurn(role="assistant", content="Cả hai: FC Barcelona [1]."),
        ChatTurn(role="user", content="Thế còn Lionel Messi?"),
        ChatTurn(role="assistant", content="Lionel Messi từng thi đấu cho: FC Barcelona [1]."),
    ]
    service, _calls = _scripted_service('{"intent":"teammates","entities":["Pep Guardiola","Lionel Messi"]}')

    plan = service.plan(
        ChatRequest(message="Hai người đó có từng là đồng đội không?", history=history), repo, history,
    )

    assert {item.summary.entity_id for item in plan.entities} == {"pep", "messi"}


def test_a_short_name_resolves_to_the_person_the_user_already_named() -> None:
    cristiano = _chat_entity("cr7", "Cristiano Ronaldo")
    repo = IntentRepository(cristiano.summary, [])
    repo.entity_name_index = EntityNameIndex([
        cristiano,
        _chat_entity("r9", "Ronaldo (Brazilian footballer)"),
        _chat_entity("juve", "Juventus FC", "Club"),
    ])
    history = [
        ChatTurn(role="user", content="Cristiano Ronaldo từng là đồng đội của ai?"),
        ChatTurn(role="assistant", content="Cristiano Ronaldo từng là đồng đội của: Karim Benzema [1]."),
        ChatTurn(role="user", content="Đổi chủ đề: đồ thị có bao nhiêu cạnh?"),
        ChatTurn(role="assistant", content="Đồ thị có 26.541 cạnh."),
    ]
    service, _calls = _scripted_service('{"intent":"played_for_club","entities":["Ronaldo","Juventus"]}')

    plan = service.plan(
        ChatRequest(message="Quay lại Ronaldo, anh ấy từng chơi ở Juventus không?", history=history),
        repo, history,
    )

    assert plan.clarification is None
    assert [item.summary.entity_id for item in plan.entities] == ["cr7", "juve"]


@pytest.mark.parametrize(("raw", "kept", "dropped"), [
    # Model chép key "country_keys" của input vào output: trường lạ bị bỏ qua.
    ('{"intent":"played_for_club","entities":["Messi"],"country_keys":["argentina"]}', "played_for_club", None),
    # Trường tùy chọn ngoài miền chỉ mất riêng trường đó.
    ('{"intent":"analytics:community","entities":[],"source_number":0}', "analytics:community", "source_number"),
    ('{"intent":"teammates","entities":["Messi"],"shared":"yes"}', "teammates", "shared"),
])
def test_one_bad_classifier_field_does_not_discard_the_classification(raw, kept, dropped) -> None:
    semantic = parse_classification(raw)

    assert semantic.intent == kept
    if dropped:
        assert dropped not in semantic.model_fields_set


def test_a_broken_intent_still_discards_the_classification() -> None:
    with pytest.raises(ValueError):
        parse_classification('{"intent":["teammates"],"entities":["Messi"]}')


def test_the_first_question_keeps_the_relation_the_model_chose() -> None:
    # Không dấu, "đã cho" trùng từ khóa "đá cho"; không có lịch sử thì không có intent nào
    # bị mang sang, nên intent của model được giữ.
    repo = IntentRepository(_chat_entity("messi", "Lionel Messi").summary, [])
    service, _calls = _scripted_service('{"intent":"coached_players","entities":["Messi"]}')

    plan = service.plan(ChatRequest(message="HLV nào đã cho Messi ra mắt?"), repo, [])

    assert plan.relation_types == {"COACHED_PLAYER"}


def test_a_full_name_from_the_model_resolves_through_the_part_the_user_typed() -> None:
    salah = _chat_entity("salah", "Mohamed Salah")
    repo = IntentRepository(salah.summary, [])
    service, _calls = _scripted_service('{"intent":"loans","entities":["Mohamed Salah"]}')

    plan = service.plan(ChatRequest(message="Salah được mượn tới đâu?"), repo, [])

    assert plan.relation_types == {"LOANED_TO"}
    assert [item.summary.entity_id for item in plan.entities] == ["salah"]


def test_a_negated_club_is_not_treated_as_an_exclusion() -> None:
    repo = IntentRepository(_chat_entity("salah", "Mohamed Salah").summary, [])
    repo.entity_name_index = EntityNameIndex([
        _chat_entity("salah", "Mohamed Salah"), _chat_entity("chelsea", "Chelsea F.C.", "Club"),
    ])
    service, _calls = _scripted_service(
        '{"intent":"played_for_club","entities":["Salah"],"excluded_entities":["Chelsea"]}',
    )

    plan = service.plan(ChatRequest(message="Salah không chơi cho Chelsea à?"), repo, [])

    assert not plan.excluded_ids
