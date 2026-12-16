"""Start the front door:  uv run python -m harness"""

from __future__ import annotations

import logging

import uvicorn

from .app import create_app
from .config import load_settings


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    settings = load_settings()
    if not settings.secrets:
        logging.warning("SIMHOURS_SIGNING_SECRET is not set: only the handshake and `describe` will answer.")
    else:
        logging.info("%d signing secret(s) loaded; every call must be signed.", len(settings.secrets))
    app = create_app(settings)
    uvicorn.run(app, host=settings.host, port=settings.port, log_level="info", proxy_headers=True)


if __name__ == "__main__":
    main()
