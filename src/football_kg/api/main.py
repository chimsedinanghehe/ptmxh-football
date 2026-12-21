from __future__ import annotations

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from threading import Lock
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware

from football_kg.analysis.batch import run_analytics_batch
from football_kg.api.repository import GraphRepository
from football_kg.api.schemas import (
    AnalyticsReady,
    AnalyticsStatusResponse,
    ChatRequest,
    ChatResponse,
    ChatStatusResponse,
    CommunitiesResponse,
    CommunityFlowDetailResponse,
    CommunityFlowsResponse,
    CommunityCoreResponse,
    CommunityGraphResponse,
    CommunityInsightsResponse,
    EdgeDetailResponse,
    ExpandRequest,
    ExpandResponse,
    GraphResponse,
    NodePortraitResponse,
    OverviewResponse,
    PathsResponse,
    RecruitmentAgeResponse,
    SearchResponse,
    SharedPlayersResponse,
)
from football_kg.chat import ChatNotConfiguredError, ChatProviderError, ChatService
from football_kg.chat.neo4j_repository import Neo4jChatRepository
from football_kg.config import load_chat_settings
from football_kg.storage.neo4j_client import driver_from_env
from football_kg.storage.neo4j_queries import Neo4jQueryService


PROJECT_ROOT = Path(__file__).resolve().parents[3]


def _load_env(path: Path = PROJECT_ROOT / ".env") -> None:
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())


def require_community(repo: GraphRepository, community_id: str) -> None:
    if not repo.analytics_manifest:
        raise HTTPException(status_code=409, detail="Snapshot chưa có analytics batch")
    if community_id not in repo.community_ids():
        raise HTTPException(status_code=404, detail="Không tìm thấy cộng đồng")


def create_app(
    data_dir: str | Path | None = None,
    *,
    chat_repository: Neo4jChatRepository | None = None,
    chat_service_instance: ChatService | None = None,
    connect_chat_backend: bool = True,
) -> FastAPI:
    default_snapshot_dir = PROJECT_ROOT / "data" / "snapshots"
    default_data_dir = (
        default_snapshot_dir
        if (default_snapshot_dir / "latest.json").is_file()
        else PROJECT_ROOT / "data" / "processed"
    )
    resolved_data_dir = Path(
        data_dir
        or os.getenv("FOOTBALL_KG_SNAPSHOT_DIR")
        or os.getenv("FOOTBALL_KG_PROCESSED_DIR", default_data_dir)
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        graph_repository = GraphRepository(resolved_data_dir)
        chat_config_path = Path(os.getenv("CHAT_CONFIG_PATH", "config/chat.yaml"))
        if not chat_config_path.is_absolute():
            chat_config_path = PROJECT_ROOT / chat_config_path
        chat_settings = load_chat_settings(chat_config_path)
        app.state.repository = graph_repository
        app.state.chat_service = chat_service_instance or ChatService(settings=chat_settings)
        app.state.chat_repository = chat_repository
        neo4j_driver = None
        if app.state.chat_repository is None and connect_chat_backend:
            neo4j_driver = driver_from_env()
            neo4j_driver.verify_connectivity()
            app.state.chat_repository = Neo4jChatRepository(
                Neo4jQueryService(neo4j_driver),
                expected_snapshot_id=graph_repository.snapshot_id,
                require_snapshot_match=chat_settings.runtime.require_snapshot_match,
            )
        try:
            yield
        finally:
            if neo4j_driver is not None:
                neo4j_driver.close()

    application = FastAPI(
        title="Football Network Explorer API",
        version="0.1.0",
        description="API over the accepted Football Knowledge Graph snapshot and its analytics cache.",
        lifespan=lifespan,
    )
    application.state.analytics_lock = Lock()
    origins = os.getenv(
        "FOOTBALL_KG_CORS_ORIGINS",
        "http://127.0.0.1:5173,http://localhost:5173,http://127.0.0.1:4173,http://localhost:4173",
    )
    application.add_middleware(
        CORSMiddleware,
        allow_origins=[item.strip() for item in origins.split(",") if item.strip()],
        allow_credentials=False,
        allow_methods=["GET", "POST"],
        allow_headers=["*"],
    )

    def repository(request: Request) -> GraphRepository:
        return request.app.state.repository

    def chat_service(request: Request) -> ChatService:
        return request.app.state.chat_service

    def chat_repository_dependency(request: Request) -> Neo4jChatRepository:
        repo = request.app.state.chat_repository
        if repo is None:
            raise HTTPException(
                status_code=503,
                detail="Neo4j chat repository chưa được kết nối",
            )
        return repo

    def require_entity(repo: GraphRepository, entity_id: str) -> None:
        if entity_id not in repo.entities:
            raise HTTPException(status_code=404, detail="Không tìm thấy accepted entity")

    @application.get("/api/health")
    def health(repo: GraphRepository = Depends(repository)) -> dict[str, object]:
        return {
            "status": "ok",
            "snapshot_id": repo.snapshot_id,
            "nodes": len(repo.entities),
            "edges": len(repo.edges),
        }

    @application.get("/api/overview", response_model=OverviewResponse)
    def overview(repo: GraphRepository = Depends(repository)) -> OverviewResponse:
        return repo.overview()

    @application.get("/api/search", response_model=SearchResponse)
    def search(
        q: str = Query(min_length=1, max_length=120),
        limit: int = Query(12, ge=1, le=30),
        entity_type: str | None = Query(None),
        repo: GraphRepository = Depends(repository),
    ) -> SearchResponse:
        return repo.search(q, limit, entity_type)

    @application.get("/api/nodes/{entity_id}", response_model=NodePortraitResponse)
    def node_portrait(
        entity_id: str, repo: GraphRepository = Depends(repository)
    ) -> NodePortraitResponse:
        require_entity(repo, entity_id)
        return repo.portrait(entity_id)

    @application.get("/api/nodes/{entity_id}/graph", response_model=GraphResponse)
    def node_graph(
        entity_id: str,
        hops: int = Query(1, ge=1, le=2),
        limit: int = Query(80, ge=5, le=200),
        relation_type: list[str] | None = Query(None),
        repo: GraphRepository = Depends(repository),
    ) -> GraphResponse:
        require_entity(repo, entity_id)
        return repo.neighborhood(entity_id, hops, limit, set(relation_type or []))

    @application.post("/api/nodes/{entity_id}/expand", response_model=ExpandResponse)
    def expand_node(
        entity_id: str,
        payload: ExpandRequest,
        repo: GraphRepository = Depends(repository),
    ) -> ExpandResponse:
        require_entity(repo, entity_id)
        return repo.expand(
            entity_id, set(payload.visible_ids), payload.limit, set(payload.relation_types)
        )

    @application.get("/api/edges/{edge_id}", response_model=EdgeDetailResponse)
    def edge_detail(
        edge_id: str, repo: GraphRepository = Depends(repository)
    ) -> EdgeDetailResponse:
        if edge_id not in repo.edges:
            raise HTTPException(status_code=404, detail="Không tìm thấy accepted edge")
        return repo.edge_detail(edge_id)

    @application.get("/api/paths", response_model=PathsResponse)
    def paths(
        source_id: str,
        target_id: str,
        max_hops: int = Query(4, ge=1, le=4),
        limit: int = Query(5, ge=1, le=10),
        direction: Literal["both", "outgoing"] = "both",
        repo: GraphRepository = Depends(repository),
    ) -> PathsResponse:
        require_entity(repo, source_id)
        require_entity(repo, target_id)
        if source_id == target_id:
            raise HTTPException(status_code=400, detail="Hai node phải khác nhau")
        return repo.paths(source_id, target_id, max_hops, limit, direction)

    @application.get("/api/analytics/status", response_model=AnalyticsStatusResponse)
    def analytics_status(
        repo: GraphRepository = Depends(repository),
    ) -> AnalyticsStatusResponse:
        return AnalyticsStatusResponse(
            analytics=repo.analytics_status(), source_snapshot_id=repo.snapshot_id
        )

    @application.get("/api/insights/shared-players", response_model=SharedPlayersResponse)
    def shared_players(
        club_id: str | None = Query(None),
        community_id: str | None = Query(None),
        include_loans: bool = Query(True),
        min_shared: int = Query(3, ge=1),
        limit: int = Query(20, ge=1, le=100),
        repo: GraphRepository = Depends(repository),
    ) -> SharedPlayersResponse:
        if club_id is not None and (
            club_id not in repo.entities or repo.entities[club_id].entity_type != "Club"
        ):
            raise HTTPException(status_code=404, detail="Không tìm thấy CLB")
        if community_id is not None:
            require_community(repo, community_id)
        return repo.shared_players(
            club_id=club_id,
            include_loans=include_loans,
            min_shared=min_shared,
            limit=limit,
            community_id=community_id,
        )

    @application.get("/api/insights/recruitment-age", response_model=RecruitmentAgeResponse)
    def recruitment_age(
        from_year: int = Query(2000, ge=1850, le=2100),
        to_year: int = Query(2025, ge=1850, le=2100),
        min_signings: int = Query(20, ge=4),
        limit: int = Query(10, ge=1, le=50),
        examples: int = Query(3, ge=0, le=10),
        repo: GraphRepository = Depends(repository),
    ) -> RecruitmentAgeResponse:
        if from_year > to_year:
            raise HTTPException(status_code=422, detail="from_year phải nhỏ hơn hoặc bằng to_year")
        return repo.recruitment_age(
            from_year=from_year,
            to_year=to_year,
            min_signings=min_signings,
            limit=limit,
            examples=examples,
        )

    @application.get("/api/communities", response_model=CommunitiesResponse)
    def communities(repo: GraphRepository = Depends(repository)) -> CommunitiesResponse:
        if not repo.analytics_manifest:
            raise HTTPException(status_code=409, detail="Snapshot chưa có analytics batch")
        return repo.communities()

    @application.get("/api/communities/flows", response_model=CommunityFlowsResponse)
    def community_flows(
        limit: int | None = Query(None, ge=1, le=1000),
        repo: GraphRepository = Depends(repository),
    ) -> CommunityFlowsResponse:
        if not repo.analytics_manifest:
            raise HTTPException(status_code=409, detail="Snapshot chưa có analytics batch")
        return repo.community_flows(limit=limit)

    @application.get("/api/communities/flows/detail", response_model=CommunityFlowDetailResponse)
    def community_flow_detail(
        source: str = Query(...),
        target: str = Query(...),
        offset: int = Query(0, ge=0),
        limit: int = Query(20, ge=1, le=100),
        repo: GraphRepository = Depends(repository),
    ) -> CommunityFlowDetailResponse:
        require_community(repo, source)
        require_community(repo, target)
        if source == target:
            raise HTTPException(status_code=422, detail="Nguồn và đích phải là hai cộng đồng khác nhau")
        return repo.community_flow_detail(source, target, offset=offset, limit=limit)

    @application.get(
        "/api/communities/{community_id}/insights", response_model=CommunityInsightsResponse
    )
    def community_insights(
        community_id: str,
        repo: GraphRepository = Depends(repository),
    ) -> CommunityInsightsResponse:
        require_community(repo, community_id)
        return repo.community_insights(community_id)

    @application.get(
        "/api/communities/{community_id}/core", response_model=CommunityCoreResponse
    )
    def community_core(
        community_id: str,
        size: int = Query(16, ge=6, le=30),
        repo: GraphRepository = Depends(repository),
    ) -> CommunityCoreResponse:
        require_community(repo, community_id)
        return repo.community_core(community_id, size=size)

    @application.get(
        "/api/communities/{community_id}/graph", response_model=CommunityGraphResponse
    )
    def community_graph(
        community_id: str,
        nucleus_only: bool = Query(False),
        limit: int = Query(300, ge=10, le=500),
        repo: GraphRepository = Depends(repository),
    ) -> CommunityGraphResponse:
        require_community(repo, community_id)
        return repo.community_graph(community_id, nucleus_only=nucleus_only, limit=limit)

    @application.post("/api/analytics/run", response_model=AnalyticsReady)
    def run_analytics(request: Request) -> AnalyticsReady:
        lock: Lock = request.app.state.analytics_lock
        if not lock.acquire(blocking=False):
            raise HTTPException(status_code=409, detail="Analytics batch đang được chạy")
        try:
            if not (
                (resolved_data_dir / "latest.json").is_file()
                or (resolved_data_dir / "manifest.json").is_file()
            ):
                raise HTTPException(
                    status_code=400,
                    detail="Cần có snapshot hợp lệ trước khi tính analytics batch",
                )
            run_analytics_batch(resolved_data_dir)
            refreshed_repository = GraphRepository(resolved_data_dir)
            request.app.state.repository = refreshed_repository
            analytics = refreshed_repository.analytics_status()
            if analytics.status != "ready":
                raise HTTPException(status_code=500, detail="Không đọc được analytics cache vừa tạo")
            return analytics
        except HTTPException:
            raise
        except (OSError, ValueError, RuntimeError) as exc:
            raise HTTPException(status_code=500, detail=f"Không thể chạy analytics batch: {exc}") from exc
        finally:
            lock.release()

    @application.get("/api/chat/status", response_model=ChatStatusResponse)
    def chat_status(
        request: Request,
        service: ChatService = Depends(chat_service),
    ) -> ChatStatusResponse:
        repo = request.app.state.chat_repository
        return ChatStatusResponse(
            configured=service.configured and repo is not None,
            provider=service.provider,
            model=service.model,
            snapshot_id=repo.snapshot_id if repo is not None else "",
            parameter_count_b=service.parameter_count_b,
            meets_9b_requirement=service.meets_9b_requirement,
        )

    @application.post("/api/chat", response_model=ChatResponse)
    def chat(
        payload: ChatRequest,
        repo: Neo4jChatRepository = Depends(chat_repository_dependency),
        service: ChatService = Depends(chat_service),
    ) -> ChatResponse:
        try:
            return service.answer(payload, repo)
        except ChatNotConfiguredError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except ChatProviderError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    return application


_load_env()
app = create_app()
