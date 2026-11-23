from __future__ import annotations

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware

from football_kg.api.repository import GraphRepository
from football_kg.api.schemas import (
    AnalyticsStatusResponse,
    EdgeDetailResponse,
    GraphResponse,
    NodePortraitResponse,
    OverviewResponse,
    PathsResponse,
    SearchResponse,
)


PROJECT_ROOT = Path(__file__).resolve().parents[3]


def create_app(data_dir: str | Path | None = None) -> FastAPI:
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
        app.state.repository = GraphRepository(resolved_data_dir)
        yield

    application = FastAPI(
        title="Football Network Explorer API",
        version="0.1.0",
        description="Read-only API over the accepted Football Knowledge Graph snapshot.",
        lifespan=lifespan,
    )
    origins = os.getenv(
        "FOOTBALL_KG_CORS_ORIGINS",
        "http://127.0.0.1:5173,http://localhost:5173,http://127.0.0.1:4173,http://localhost:4173",
    )
    application.add_middleware(
        CORSMiddleware,
        allow_origins=[item.strip() for item in origins.split(",") if item.strip()],
        allow_credentials=False,
        allow_methods=["GET"],
        allow_headers=["*"],
    )

    def repository(request: Request) -> GraphRepository:
        return request.app.state.repository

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

    return application


app = create_app()
