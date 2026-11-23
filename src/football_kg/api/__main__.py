"""Run the product API with ``python -m football_kg.api``."""

import os

import uvicorn


def main() -> None:
    uvicorn.run(
        "football_kg.api.main:app",
        host=os.getenv("FOOTBALL_KG_API_HOST", "127.0.0.1"),
        port=int(os.getenv("FOOTBALL_KG_API_PORT", "8000")),
        reload=os.getenv("FOOTBALL_KG_API_RELOAD", "").casefold() in {"1", "true", "yes"},
    )


if __name__ == "__main__":
    main()
