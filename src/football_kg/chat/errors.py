from __future__ import annotations


class ChatNotConfiguredError(RuntimeError):
    """Raised when chat runtime or its model credential is unavailable."""


class ChatProviderError(RuntimeError):
    """Raised when the configured model provider cannot complete a request."""
