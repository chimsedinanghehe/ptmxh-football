"""Start local Ollama if needed and preload the chatbot model."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from time import monotonic, sleep
from urllib.parse import urlsplit

import httpx

from football_kg.api.main import PROJECT_ROOT
from football_kg.chat.service import ChatService
from football_kg.config import load_chat_settings


def ollama_ready(client: httpx.Client) -> bool:
    try:
        response = client.get("api/version", timeout=2)
        if not response.is_success:
            return False
        status = response.json()
        return isinstance(status, dict) and bool(status.get("version"))
    except (httpx.HTTPError, ValueError):
        return False


def start_ollama() -> None:
    executable = shutil.which("ollama")
    if not executable:
        raise RuntimeError("Ollama was not found on PATH.")
    desktop = Path(executable).with_name("ollama app.exe")
    command = [str(desktop)] if desktop.is_file() else [executable, "serve"]
    subprocess.Popen(
        command,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        start_new_session=os.name != "nt",
    )


def main() -> None:
    config_path = PROJECT_ROOT / os.getenv("CHAT_CONFIG_PATH", "config/chat.yaml")
    service = ChatService(settings=load_chat_settings(config_path))
    config = service.provider_settings
    if service.provider != "ollama" or config is None or not service.model:
        return

    configured_url = os.getenv(config.base_url_env) if config.base_url_env else None
    base_url = (configured_url or config.default_base_url or "").rstrip("/").removesuffix("/v1")
    address = urlsplit(base_url)
    if address.hostname not in {"127.0.0.1", "localhost", "::1"}:
        print("Skipping warmup for a non-local Ollama server.")
        return

    with httpx.Client(base_url=base_url + "/", timeout=120, trust_env=False) as client:
        if not ollama_ready(client):
            if address.port != 11434:
                raise RuntimeError("The configured local Ollama endpoint is unavailable.")
            print("Starting Ollama.", flush=True)
            start_ollama()
            deadline = monotonic() + 30
            while not ollama_ready(client):
                if monotonic() >= deadline:
                    raise RuntimeError("Ollama did not become ready within 30 seconds.")
                sleep(0.5)

        print(f"Preloading {service.model}.", flush=True)
        response = client.post(
            "api/generate",
            json={"model": service.model, "keep_alive": "15m", "stream": False},
        )
        response.raise_for_status()
        print(f"{service.model} is loaded. Initial keep-alive is 15 minutes.")


if __name__ == "__main__":
    main()
