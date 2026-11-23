"""Local operations console for inspecting and running the data pipeline."""

from football_kg.console.app import (
    build_commands,
    build_neo4j_import_commands,
    dashboard_summary,
    discovered_pages,
    list_outputs,
    main,
    pipeline_status,
)

__all__ = [
    "build_commands",
    "build_neo4j_import_commands",
    "dashboard_summary",
    "discovered_pages",
    "list_outputs",
    "main",
    "pipeline_status",
]
