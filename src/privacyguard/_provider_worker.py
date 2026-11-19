"""Isolated provider process. Its only input is a bounded approved request."""

import sys
from contextlib import nullcontext

from ._llm_protocol import PROVIDER_READY, REQUEST_LIMIT, RESPONSE_LIMIT, mock_response
from ._parser_isolation import seal_network, verify_isolation
from ._provider_https import connect, post
from ._provider_routes import HTTPS_PROFILE


def main() -> int:
    try:
        profile = HTTPS_PROFILE
        verify_isolation(networked=profile is not None)
        with (nullcontext() if profile is None else connect(profile)) as channel:
            if channel is not None:
                seal_network()
            sys.stdout.buffer.write(PROVIDER_READY)
            sys.stdout.buffer.flush()
            payload = sys.stdin.buffer.read(REQUEST_LIMIT + 1)
            if not 0 < len(payload) <= REQUEST_LIMIT:
                return 3
            reply = mock_response(payload) if profile is None else post(channel, profile, payload)
        if len(reply) > RESPONSE_LIMIT:
            return 3
        sys.stdout.buffer.write(reply)
        sys.stdout.buffer.flush()
        return 0
    except Exception:
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
