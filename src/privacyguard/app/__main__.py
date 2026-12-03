"""Start PrivacyGuard: `pythonw -m privacyguard.app`."""

import argparse
import os
import sys
from pathlib import Path

from .launch import find_sandbox, open_window
from .server import AppState, make_server, serve_until_idle


def main() -> int:
    parser = argparse.ArgumentParser(description="PrivacyGuard")
    parser.add_argument("--no-window", action="store_true", help="Не открывать окно, напечатать адрес")
    parser.add_argument("--port", type=int, default=0, help="Порт на 127.0.0.1 (по умолчанию случайный)")
    parser.add_argument("--home", type=Path, help="Папка данных (по умолчанию %%LOCALAPPDATA%%\\PrivacyGuard\\data)")
    args = parser.parse_args()
    from ..protection import ProtectionError, Workspace, default_home

    workspace, label, error, home = None, "none", None, args.home
    try:
        home = home or default_home()
        sandbox, label = find_sandbox()
        workspace = Workspace(home, sandbox, session_limit=8)
    except LookupError:
        error = "SANDBOX_UNAVAILABLE"
    except ProtectionError as failure:
        error = failure.code
    except Exception:
        error = "VAULT_UNAVAILABLE"
    state = AppState(workspace, label, error, None if home is None else home / "settings.json")
    server = make_server(state, args.port)
    url = f"http://127.0.0.1:{server.server_address[1]}/#{state.token}"
    if args.no_window:
        if sys.stdout is not None:
            print(url, flush=True)
    else:
        base = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "PrivacyGuard"
        open_window(url, base / "window")
    serve_until_idle(server, state)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
