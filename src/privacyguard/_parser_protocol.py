"""Resource limits, handshake and the single request of an isolated worker (AppContainer and Docker)."""

from collections.abc import Callable

from .document_ir import IngestionError, Issue

MEMORY_LIMIT = 768 * 1024 * 1024
CPU_SECONDS = 45
WALL_SECONDS = 90
READY = b"privacyguard-worker/stage4.v1\n"


def exchange(reader, writer, header: bytes, blob: bytes, *, exit_code: Callable[[float], int | None],
             stop: Callable[[], None], seconds: float, output_limit: int, greeting: tuple[float, Issue],
             ready: bytes = READY, exhausted: frozenset[int] = frozenset()) -> bytes:
    """Send one request after the worker's greeting and return its whole answer, or raise a coded error.

    No document byte leaves before the greeting. `greeting` is its deadline and the error when it is
    missed. `exit_code(seconds)` waits for the process and returns None while it still runs; `exhausted`
    are the exit codes of a reached resource limit. `stop` ends the process in every case.
    """
    import queue
    import threading
    import time

    deadline = time.monotonic() + seconds
    messages: queue.Queue = queue.Queue()
    sent: queue.Queue[bool] = queue.Queue(maxsize=1)

    def left() -> float:
        return max(0.0, deadline - time.monotonic())

    def receive() -> None:
        try:
            messages.put(reader.readline(len(ready) + 1))
            messages.put(reader.read(output_limit + 1))
        except OSError:
            messages.put(None)

    def send() -> None:
        try:
            with writer:
                writer.write(header)
                writer.write(blob)
        except OSError:
            sent.put(False)
        else:
            sent.put(True)

    receiver = threading.Thread(target=receive, daemon=True)
    sender = threading.Thread(target=send, daemon=True)
    receiver.start()
    try:
        try:
            first = messages.get(timeout=min(greeting[0], left()))
        except queue.Empty:
            raise IngestionError(greeting[1]) from None
        if first != ready:
            raise IngestionError(Issue.SANDBOX_UNAVAILABLE)
        sender.start()
        payload = messages.get(timeout=left())
        if payload is None:
            raise IngestionError(Issue.PARSER_FAILED)
        if len(payload) > output_limit:
            raise IngestionError(Issue.RESOURCE_LIMIT)
        code = exit_code(left())
        if code is None:
            raise IngestionError(Issue.PARSER_TIMEOUT)
        if code or not payload or not sent.get(timeout=left()):
            raise IngestionError(Issue.RESOURCE_LIMIT if code in exhausted else Issue.PARSER_FAILED)
        return payload
    except queue.Empty:
        raise IngestionError(Issue.PARSER_TIMEOUT) from None
    finally:
        stop()
        receiver.join(3)
        if sender.ident is not None:
            sender.join(3)
