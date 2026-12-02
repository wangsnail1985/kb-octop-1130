"""Entry point: ``school-kb`` (uvicorn)."""

from __future__ import annotations

import argparse
import logging


def main() -> None:
    from kb.app import create_app
    from kb.config import load_config

    logging.basicConfig(level=logging.INFO)
    parser = argparse.ArgumentParser(description="school-kb standalone knowledge service")
    parser.add_argument("--host", default=None)
    parser.add_argument("--port", type=int, default=None)
    args = parser.parse_args()

    import uvicorn

    config = load_config()
    app = create_app(config)
    uvicorn.run(
        app,
        host=args.host or config.host,
        port=args.port or config.port,
        log_level="info",
    )


if __name__ == "__main__":
    main()
