"""Run the sync engine.

python -m getmatics.sync run [--max-minutes 50]
    Plan whatever is due (intraday / daily / weekly), then work through the
    queue until it is empty or time runs out. For a Cloud Run job started hourly
    by Cloud Scheduler.

python -m getmatics.sync loop [--poll-seconds 30]
    Keep running: work the queue as jobs appear (e.g. right after a user picks
    accounts) and plan on schedule. For docker compose locally.

python -m getmatics.sync plan [--mode manual|intraday|daily|weekly]
    Queue jobs now, without running them.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import time

from getmatics import demo_data
from getmatics.config import get_settings
from getmatics.db import get_engine
from getmatics.integrations.google_ads.gateway import GoogleAdsRest
from getmatics.logging_setup import configure_logging
from getmatics.sync import planner
from getmatics.sync.worker import Worker

log = logging.getLogger("getmatics.sync")


DEMO_REFRESH_SECONDS = 3600


async def _refresh_demo_data() -> None:
    """Keep sample-data accounts (getmatics.demo_data) up to yesterday."""
    try:
        await demo_data.refresh_all()
    except Exception:  # noqa: BLE001 - sample data must never stop real syncs
        log.exception("sample data refresh failed")


async def _run(max_minutes: float) -> None:
    await _refresh_demo_data()
    await planner.plan_due()
    await Worker(GoogleAdsRest(get_settings())).run(max_seconds=max_minutes * 60)


async def _loop(poll_seconds: float) -> None:
    worker = Worker(GoogleAdsRest(get_settings()))
    log.info("sync loop started", extra={"poll_seconds": poll_seconds})
    last_demo = 0.0
    while True:
        if time.monotonic() - last_demo > DEMO_REFRESH_SECONDS:
            await _refresh_demo_data()
            last_demo = time.monotonic()
        try:
            await planner.plan_due()
            await worker.run(max_seconds=600)
        except Exception:  # noqa: BLE001 - keep the loop alive (e.g. database restarting)
            log.exception("sync loop iteration failed")
        await asyncio.sleep(poll_seconds)


async def _main(args: argparse.Namespace) -> None:
    try:
        if args.command == "run":
            await _run(args.max_minutes)
        elif args.command == "loop":
            await _loop(args.poll_seconds)
        else:
            print(f"queued {await planner.plan(args.mode)} jobs")
    finally:
        await get_engine().dispose()


def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level)
    parser = argparse.ArgumentParser(prog="python -m getmatics.sync")
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run")
    run.add_argument("--max-minutes", type=float, default=50)
    loop = sub.add_parser("loop")
    loop.add_argument("--poll-seconds", type=float, default=30)
    plan = sub.add_parser("plan")
    plan.add_argument("--mode", choices=sorted(planner.MODES), default="manual")
    args = parser.parse_args()
    if settings.google_ads_missing_settings:
        log.warning(
            "Google Ads settings missing; nothing can sync",
            extra={"missing": settings.google_ads_missing_settings},
        )
    asyncio.run(_main(args))


if __name__ == "__main__":
    main()
