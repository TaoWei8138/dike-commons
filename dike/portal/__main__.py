"""Run the local multi-account pilot on the loopback interface."""

import argparse
from pathlib import Path

import uvicorn

from ..llm import Planner
from .web import create_app


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path("runs/portal/commons.sqlite3"))
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument(
        "--llm", type=Path, help="Explicitly allow reviews of fictional shared requests through this provider"
    )
    parser.add_argument(
        "--live-reviews",
        action="store_true",
        help="Also use the configured provider for consented participant filings in running simulations",
    )
    args = parser.parse_args()
    if args.live_reviews and not args.llm:
        parser.error("--live-reviews requires --llm")
    try:
        planner = Planner.load(args.llm) if args.llm else None
    except ValueError as exc:
        parser.error(str(exc))
    print(
        f"Dike Commons  http://127.0.0.1:{args.port}  /  "
        + ("Configured model" if planner else "Local practice")
    )
    uvicorn.run(
        create_app(args.db, planner, live_reviews=args.live_reviews),
        host="127.0.0.1",
        port=args.port,
        proxy_headers=False,
        access_log=False,
    )


if __name__ == "__main__":
    main()
