"""frame-studio serve [--config PATH]: start the web UI.

The server binds to a loopback address only. The UI has no login. Open it through an SSH tunnel:
    ssh -L 8765:localhost:8765 <host>
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from .settings import ENV, SettingsError, config_path

LOOPBACK = ("127.0.0.1", "localhost", "::1")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="frame-studio", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = ap.add_subparsers(dest="cmd", required=True)
    serve = sub.add_parser("serve", help="start the web UI")
    serve.add_argument(
        "--config", type=Path, default=None, help=f"config file (default: ${ENV} or ./frame-studio.yaml)"
    )
    args = ap.parse_args(argv)

    import uvicorn

    from .container import build
    from .web.app import create_app

    path = config_path(args.config)
    os.environ[ENV] = str(path)
    try:
        services = build(path)
    except (SettingsError, RuntimeError) as exc:
        print(f"frame-studio: {exc}", file=sys.stderr)
        return 2
    host, port = services.settings.host, services.settings.port
    if host not in LOOPBACK:
        print(
            f"frame-studio: host {host} is not a loopback address. The UI has no login. "
            "Use 127.0.0.1 and an SSH tunnel",
            file=sys.stderr,
        )
        return 2
    uvicorn.run(create_app(path, services), host=host, port=port, log_level="info")
    return 0


if __name__ == "__main__":
    sys.exit(main())
