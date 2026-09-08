"""Development entrypoint: `python run.py` boots the Genesis API with uvicorn."""

from __future__ import annotations

import os


def main() -> None:
    import uvicorn

    host = os.environ.get("HOST", "127.0.0.1")
    try:
        port = int(os.environ.get("PORT", "8000"))
    except ValueError:
        port = 8000
    reload = os.environ.get("UVICORN_RELOAD", "false").strip().lower() in ("1", "true", "yes")
    uvicorn.run("genesis_api.main:app", host=host, port=port, reload=reload)


if __name__ == "__main__":
    main()
