from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

from football_kg.analysis.batch import run_analytics_batch
from football_kg.api.main import create_app
from football_kg.api.schemas import (
    ChatRequest,
    EntitySummary,
    EvidenceItem,
    GraphEdge,
    PathResult,
)
from football_kg.chat.entity_resolution import EntityNameIndex
from football_kg.chat.neo4j_repository import EvidenceBackedEdge, RetrievedEntity
from football_kg.chat.service import ChatService
from football_kg.chat.question_plan import QuestionPlan
from football_kg.chat.retrieval import retrieve_graph_context
from football_kg.config import load_chat_settings
from chat_fakes import is_planner_call, relations
from football_kg.models.entity import Entity
from football_kg.models.evidence import Evidence
from football_kg.models.relation import Relation
from football_kg.snapshot import build_snapshot
from football_kg.storage.parquet_store import write_table


def _write_graph(root: Path) -> tuple[str, str]:
    entities = [
        Entity(
            entity_id="wd:player",
            entity_type="Person",
            name="Álvaro Player",
            canonical_title="Alvaro Player",
            aliases=["A. Player"],
            roles=["player"],
            wikipedia_url="https://en.wikipedia.org/wiki/Alvaro_Player",
        ),
        Entity(
            entity_id="wd:club",
            entity_type="Club",
            name="Northbridge FC",
            roles=["club"],
            team_level="senior",
            wikipedia_url="https://en.wikipedia.org/wiki/Northbridge_FC",
            founded="1890-08-26",
            capacity=6669,
            profile_page_id="77",
            profile_revision_id="123",
        ),
        Entity(
            entity_id="wd:coach",
            entity_type="Person",
            name="Mina Coach",
            roles=["coach"],
            wikipedia_url="https://en.wikipedia.org/wiki/Mina_Coach",
        ),
        Entity(
            entity_id="unresolved:hidden",
            entity_type="Club",
            name="Hidden Candidate",
            roles=["club"],
            verification_status="candidate",
        ),
    ]
    evidence = [
        Evidence(
            source_url="https://en.wikipedia.org/wiki/Alvaro_Player",
            page_id="1",
            revision_id="11",
            section="Career",
            sentence="Álvaro Player played for Northbridge FC.",
            retrieved_at="2026-01-01T00:00:00+00:00",
            source_type="wikipedia",
        ),
        Evidence(
            source_url="https://en.wikipedia.org/wiki/Mina_Coach",
            page_id="2",
            revision_id="22",
            section="Management",
            sentence="Mina Coach managed Northbridge FC.",
            retrieved_at="2026-01-01T00:00:00+00:00",
            source_type="wikipedia",
        ),
    ]
    relations = [
        Relation(
            source_id="wd:player",
            target_id="wd:club",
            relation_type="PLAYED_FOR",
            method="infobox",
            confidence_tier="structured_high",
            verification_status="accepted",
            evidence_refs=[str(evidence[0].evidence_id)],
            source_urls=[evidence[0].source_url],
        ),
        Relation(
            source_id="wd:coach",
            target_id="wd:club",
            relation_type="MANAGED_CLUB",
            method="infobox",
            confidence_tier="structured_high",
            verification_status="accepted",
            evidence_refs=[str(evidence[1].evidence_id)],
            source_urls=[evidence[1].source_url],
        ),
    ]
    write_table(entities, root / "nodes.parquet", model=Entity)
    write_table(relations, root / "edges.parquet", model=Relation)
    write_table(evidence, root / "evidence.parquet", model=Evidence)
    return str(relations[0].edge_id), str(relations[1].edge_id)


class StubChatRepository:
    snapshot_id = "test-snapshot"

    def __init__(self, entities: list[EntitySummary] | None = None) -> None:
        self.player = EntitySummary(
            entity_id="wd:player",
            entity_type="Person",
            name="Álvaro Player",
            canonical_title="Alvaro Player",
            aliases=["A. Player"],
            roles=["player"],
        )
        self.club = EntitySummary(
            entity_id="wd:club",
            entity_type="Club",
            name="Northbridge FC",
            roles=["club"],
        )
        self.entities = entities or [self.player, self.club]
        self.entity_name_index = EntityNameIndex(self.search_entities("", limit=len(self.entities)))
        self.edge = GraphEdge(
            edge_id="edge:played-for",
            source_id=self.player.entity_id,
            target_id=self.club.entity_id,
            relation_type="PLAYED_FOR",
            evidence_count=1,
            source_urls=["https://example.test/alvaro"],
        )
        self.evidence = EvidenceItem(
            evidence_id="ev:played-for",
            source_url="https://example.test/alvaro",
            section="Career",
            sentence="Álvaro Player played for Northbridge FC.",
            retrieved_at="2026-01-01T00:00:00+00:00",
        )
        self.second_evidence = EvidenceItem(
            evidence_id="ev:played-for-2",
            source_url="https://example.test/northbridge",
            section="Players",
            sentence="Northbridge FC listed Álvaro Player in its squad.",
            retrieved_at="2026-01-01T00:00:00+00:00",
        )

    def search_entities(self, _terms: str, *, limit: int) -> list[RetrievedEntity]:
        return [
            RetrievedEntity(summary=entity, metrics={"entity_id": entity.entity_id})
            for entity in self.entities[:limit]
        ]

    def paths(self, *_args, **_kwargs) -> list[PathResult]:
        return [
            PathResult(hops=1, nodes=[self.player, self.club], edges=[self.edge])
        ]

    def context_edges(self, *_args, limit: int, **_kwargs) -> list[EvidenceBackedEdge]:
        return [
            EvidenceBackedEdge(
                source=self.player,
                edge=self.edge,
                target=self.club,
                evidence=[self.evidence, self.second_evidence],
            )
        ][:limit]


def test_api_exposes_only_accepted_graph_and_placeholder_analytics(tmp_path: Path) -> None:
    _write_graph(tmp_path)
    with TestClient(create_app(tmp_path, connect_chat_backend=False)) as client:
        overview = client.get("/api/overview").json()
        search = client.get("/api/search", params={"q": "alvaro"}).json()
        hidden = client.get("/api/search", params={"q": "Hidden"}).json()
        portrait = client.get("/api/nodes/wd:player").json()

    assert overview["nodes"] == 3
    assert overview["edges"] == 2
    assert overview["data_status"]["analytics"]["status"] == "placeholder"
    assert search["results"][0]["entity_id"] == "wd:player"
    assert hidden["results"] == []
    assert portrait["direct_connections"] == 1
    assert portrait["analytics"]["available_metrics"] == []
    assert portrait["profile"] is None
    assert "profile" in portrait["data_gaps"]


def test_api_portrait_returns_infobox_profile_with_revision_link(tmp_path: Path) -> None:
    _write_graph(tmp_path)
    with TestClient(create_app(tmp_path, connect_chat_backend=False)) as client:
        portrait = client.get("/api/nodes/wd:club").json()

    assert portrait["profile"]["founded"] == "1890-08-26"
    assert portrait["profile"]["capacity"] == 6669
    assert portrait["profile"]["source_url"] == "https://en.wikipedia.org/w/index.php?oldid=123"
    assert "profile" not in portrait["data_gaps"]


def test_api_serves_player_insights_and_rejects_bad_parameters(tmp_path: Path) -> None:
    _write_graph(tmp_path)
    with TestClient(create_app(tmp_path, connect_chat_backend=False)) as client:
        pairs = client.get("/api/insights/shared-players", params={"min_shared": 1})
        ages = client.get("/api/insights/recruitment-age", params={"min_signings": 4})
        unknown_club = client.get("/api/insights/shared-players", params={"club_id": "wd:nope"})
        person_as_club = client.get("/api/insights/shared-players", params={"club_id": "wd:player"})
        reversed_window = client.get(
            "/api/insights/recruitment-age", params={"from_year": 2020, "to_year": 2010}
        )
        quality = client.get("/api/quality")

    assert pairs.status_code == 200
    assert pairs.json()["pairs"] == []
    assert pairs.json()["include_loans"] is True
    assert ages.status_code == 200
    assert ages.json()["youngest_clubs"] == []
    assert unknown_club.status_code == 404
    assert person_as_club.status_code == 404
    assert reversed_window.status_code == 422
    assert quality.status_code == 404


def test_api_returns_graph_paths_and_edge_evidence(tmp_path: Path) -> None:
    played_for_id, _ = _write_graph(tmp_path)
    with TestClient(create_app(tmp_path, connect_chat_backend=False)) as client:
        graph = client.get("/api/nodes/wd:club/graph", params={"hops": 1}).json()
        paths = client.get(
            "/api/paths",
            params={
                "source_id": "wd:player",
                "target_id": "wd:coach",
                "max_hops": 3,
                "direction": "both",
            },
        ).json()
        directed = client.get(
            "/api/paths",
            params={
                "source_id": "wd:player",
                "target_id": "wd:coach",
                "max_hops": 3,
                "direction": "outgoing",
            },
        ).json()
        detail = client.get(f"/api/edges/{played_for_id}").json()

    assert len(graph["nodes"]) == 3
    assert len(graph["edges"]) == 2
    assert paths["paths"][0]["hops"] == 2
    assert directed["paths"] == []
    assert detail["evidence"][0]["sentence"].startswith("Álvaro Player")


def test_api_reads_precomputed_snapshot_analytics(tmp_path: Path) -> None:
    processed = tmp_path / "processed"
    snapshots = tmp_path / "snapshots"
    _write_graph(processed)
    manifest = build_snapshot(processed, snapshots)
    run_analytics_batch(snapshots)

    with TestClient(create_app(snapshots, connect_chat_backend=False)) as client:
        overview = client.get("/api/overview").json()
        portrait = client.get("/api/nodes/wd:player").json()
        rerun = client.post("/api/analytics/run")

    assert overview["data_status"]["snapshot_id"] == manifest.snapshot_id
    assert overview["data_status"]["analytics"]["status"] == "ready"
    assert portrait["analytics"]["status"] == "ready"
    assert portrait["analytics"]["pagerank"] > 0
    assert "analytics" not in portrait["data_gaps"]
    assert rerun.status_code == 200
    assert rerun.json()["small_world"]["average_shortest_path"] > 0


def test_api_exposes_community_graph_and_local_nucleus(tmp_path: Path) -> None:
    processed = tmp_path / "processed"
    snapshots = tmp_path / "snapshots"
    _write_graph(processed)
    build_snapshot(processed, snapshots)
    run_analytics_batch(snapshots)

    with TestClient(create_app(snapshots, connect_chat_backend=False)) as client:
        catalog = client.get("/api/communities")
        community_id = catalog.json()["communities"][0]["community_id"]
        graph = client.get(f"/api/communities/{community_id}/graph")
        nucleus = client.get(
            f"/api/communities/{community_id}/graph",
            params={"nucleus_only": "true"},
        )

    assert catalog.status_code == 200
    assert catalog.json()["count"] >= 1
    assert graph.status_code == 200
    assert graph.json()["max_core_number"] >= 1
    assert all("community_core_number" in node for node in graph.json()["nodes"])
    assert nucleus.status_code == 200
    assert nucleus.json()["nucleus_only"] is True
    assert all(node["is_nucleus"] for node in nucleus.json()["nodes"])


def test_chat_status_and_missing_key_are_explicit(tmp_path: Path, monkeypatch) -> None:
    _write_graph(tmp_path)
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    with TestClient(create_app(tmp_path, chat_repository=StubChatRepository())) as client:
        status = client.get("/api/chat/status")
        response = client.post(
            "/api/chat", json={"message": "Álvaro có chơi cho Northbridge FC không?"},
        )

    assert status.status_code == 200
    assert status.json()["configured"] is False
    assert response.status_code == 503
    assert "OPENAI_API_KEY" in response.json()["detail"]


def test_chat_service_sends_grounded_context_and_returns_citations(tmp_path: Path) -> None:
    _write_graph(tmp_path)
    captured: dict[str, object] = {}

    class FakeResponses:
        def create(self, **kwargs):
            if is_planner_call(kwargs["input"]):
                return SimpleNamespace(output_text=relations("Álvaro", "Northbridge FC"))
            captured.update(kwargs)
            return SimpleNamespace(output_text="Álvaro chơi cho Northbridge FC. [1, 2]")

    fake_client = SimpleNamespace(responses=FakeResponses())
    service = ChatService(client=fake_client, model="test-model", provider="openai")
    repo = StubChatRepository()

    response = service.answer(ChatRequest(message="Álvaro có chơi cho Northbridge FC không?"), repo)

    assert response.grounded is True
    assert response.provider == "openai"
    assert response.model == "test-model"
    assert response.entities[0].entity_id == "wd:player"
    assert response.citations[0].url == "https://example.test/alvaro"
    assert "PLAYED_FOR" in str(captured["input"])


def test_chat_resolves_alias_ambiguity_before_retrieval(tmp_path: Path) -> None:
    _write_graph(tmp_path)
    calls = []

    class AmbiguousRepository(StubChatRepository):
        def __init__(self):
            super().__init__()
            self.player.aliases.append("Alvaro")
            other = EntitySummary(
                entity_id="wd:other", entity_type="Person", name="Álvaro Coach",
                aliases=["Alvaro"],
            )
            self.entity_name_index = EntityNameIndex([
                RetrievedEntity(self.player, {}), RetrievedEntity(other, {}),
            ])

        def context_edges(self, entity_ids, *args, **kwargs):
            calls.append(entity_ids)
            return super().context_edges(entity_ids, *args, **kwargs)

    responses = SimpleNamespace(create=lambda **kwargs: SimpleNamespace(
        output_text=relations("Alvaro") if is_planner_call(kwargs["input"])
        else "Álvaro Player từng chơi cho Northbridge FC. [1]",
    ))
    service = ChatService(client=SimpleNamespace(responses=responses), model="test", provider="openai")
    repo = AmbiguousRepository()
    request = {"message": "Alvaro từng thi đấu cho CLB nào?"}
    with TestClient(create_app(tmp_path, chat_repository=repo, chat_service_instance=service)) as client:
        result = client.post("/api/chat", json=request).json()
        assert result["clarification"]["mention"] == "alvaro"
        assert {row["entity_id"] for row in result["clarification"]["choices"]} == {
            "wd:player", "wd:other",
        }
        invalid = {**request, "entity_selections": [{"mention": "alvaro", "entity_id": "unknown"}]}
        assert client.post("/api/chat", json=invalid).json()["clarification"]
        assert calls == []

        selected = {**request, "entity_selections": [{"mention": "alvaro", "entity_id": "wd:player"}]}
        response = client.post("/api/chat", json=selected).json()

    assert response["clarification"] is None
    assert response["grounded"] is True
    assert calls == [["wd:player"]]


def test_chat_retrieval_prioritizes_edge_between_mentioned_entities(
    tmp_path: Path,
) -> None:
    _write_graph(tmp_path)
    repo = StubChatRepository()
    settings = load_chat_settings().retrieval.model_copy(update={"max_edges": 1})

    plan = QuestionPlan(
        semantic_intent="relationship",
        entities=[RetrievedEntity(repo.player, {}), RetrievedEntity(repo.club, {})],
    )
    context = retrieve_graph_context(
        "Mối quan hệ giữa Alvaro Player và Northbridge FC là gì?",
        repo,
        settings,
        plan=plan,
    )

    assert "Accepted" not in context.text
    assert "Álvaro Player --PLAYED_FOR--> Northbridge FC" in context.text
    assert "Mina Coach --MANAGED_CLUB--> Northbridge FC" not in context.text


def test_chat_service_supports_google_interactions(tmp_path: Path) -> None:
    _write_graph(tmp_path)
    captured: dict[str, object] = {}

    class FakeInteractions:
        def create(self, **kwargs):
            captured.update(kwargs)
            if is_planner_call(kwargs["input"]):
                return SimpleNamespace(output_text=relations("Álvaro"))
            return SimpleNamespace(output_text="Álvaro chơi cho Northbridge FC. [1]")

    fake_client = SimpleNamespace(interactions=FakeInteractions())
    service = ChatService(
        client=fake_client,
        model="gemini-test",
        provider="google",
    )
    response = service.answer(
        ChatRequest(message="Álvaro chơi cho CLB nào?"), StubChatRepository()
    )

    assert response.provider == "google"
    assert response.model == "gemini-test"
    assert response.grounded is True
    assert "SYSTEM INSTRUCTIONS" in str(captured["input"])


def test_chat_service_supports_9router_chat_completions(tmp_path: Path) -> None:
    _write_graph(tmp_path)
    captured: dict[str, object] = {}

    class FakeCompletions:
        def create(self, **kwargs):
            if is_planner_call(kwargs["messages"][1]["content"]):
                content = relations("Álvaro", "Northbridge FC")
            else:
                captured.update(kwargs)
                content = "Álvaro chơi cho Northbridge FC. [1]"
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content=content))]
            )

    fake_client = SimpleNamespace(
        chat=SimpleNamespace(completions=FakeCompletions())
    )
    service = ChatService(
        client=fake_client,
        model="combo-football",
        provider="9router",
    )
    response = service.answer(
        ChatRequest(message="Álvaro có chơi cho Northbridge FC không?"), StubChatRepository()
    )

    assert response.provider == "9router"
    assert response.model == "combo-football"
    assert response.grounded is True
    assert captured["model"] == "combo-football"
    assert captured["max_tokens"] == load_chat_settings().generation.max_tokens
    assert captured["temperature"] == 0
    assert captured["messages"][0]["role"] == "system"
    assert "PLAYED_FOR" in str(captured["messages"][1]["content"])
