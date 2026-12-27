"""Interrupt pending socket reads when the current UI operation is cancelled."""

from contextlib import contextmanager, suppress
from contextvars import ContextVar
import os
import socket
from threading import Event, Lock

current = ContextVar("jane_cancellation", default=None)


class Cancelled(Exception):
    """Private control flow. A cancelled job discards all further UI events."""


class Cancellation(Event):
    def __init__(self):
        super().__init__()
        self._lock = Lock()
        self._sockets = set()

    def set(self):
        super().set()
        # Wake the peer and interrupt active streams, including makefile() reads.
        with self._lock:
            for connection in self._sockets:
                with suppress(OSError):
                    connection.shutdown(socket.SHUT_RDWR)
                # On Windows shutdown alone can leave a pending select blocked
                # until the next byte. Only detach a plain, owned TCP socket.
                # TLS sockets keep their own lifetime and bounded timeout.
                if os.name == "nt" and type(connection) is socket.socket and connection.fileno() >= 0:
                    with suppress(OSError):
                        socket.close(connection.detach())
            self._sockets.clear()

    @contextmanager
    def track(self, connection):
        with self._lock:
            checkpoint(self)
            self._sockets.add(connection)
        try:
            yield
        finally:
            with self._lock:
                self._sockets.discard(connection)


def checkpoint(signal=None):
    signal = signal if signal is not None else current.get()
    if signal is not None and signal.is_set():
        raise Cancelled()


@contextmanager
def watching(connection, signal=None):
    signal = signal if signal is not None else current.get()
    if connection is not None and isinstance(signal, Cancellation):
        with signal.track(connection):
            yield
    else:
        yield
