"""Offline network guard ensuring zero external network calls in competition mode."""

from contextlib import contextmanager
import socket
from typing import Any, Iterator


class OfflineNetworkBlockedError(RuntimeError):
    """Raised when code attempts an outbound network connection in offline mode."""


class OfflinePolicy:
    """Context manager blocking outbound socket connections during offline simulation."""

    def __init__(self, allow_loopback: bool = False) -> None:
        self.allow_loopback = allow_loopback

    @contextmanager
    def assert_offline(self) -> Iterator[None]:
        orig_create_connection = socket.create_connection
        orig_connect = socket.socket.connect
        allow_loopback = self.allow_loopback

        def _is_loopback(address: Any) -> bool:
            if not allow_loopback or not isinstance(address, tuple) or not address:
                return False
            host = str(address[0])
            return host in {"127.0.0.1", "localhost", "::1"}

        def _blocked_create_connection(address: Any, *args: Any, **kwargs: Any) -> Any:
            if _is_loopback(address):
                return orig_create_connection(address, *args, **kwargs)
            raise OfflineNetworkBlockedError(
                f"Outbound network connection to {address!r} blocked by OfflinePolicy."
            )

        def _blocked_connect(self_sock: socket.socket, address: Any) -> Any:
            if _is_loopback(address):
                return orig_connect(self_sock, address)
            raise OfflineNetworkBlockedError(
                f"Outbound socket connect to {address!r} blocked by OfflinePolicy."
            )

        socket.create_connection = _blocked_create_connection  # type: ignore[assignment]
        socket.socket.connect = _blocked_connect  # type: ignore[method-assign]
        try:
            yield
        finally:
            socket.create_connection = orig_create_connection  # type: ignore[assignment]
            socket.socket.connect = orig_connect  # type: ignore[method-assign]
