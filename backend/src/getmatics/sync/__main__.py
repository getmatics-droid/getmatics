"""Run the sync engine.

python -m getmatics.sync run [--max-minutes 50]
    Plan whatever is due (intraday / daily / weekly), then work through the
    queue until it is empty or time runs out. For a Cloud Run job started hourly
    by Cloud Scheduler.

python -m getmatics.sync loop [--poll-seconds 30]
    Keep running: work the queue as jobs appear (e.g. right after a user picks
    accounts) and plan on schedule; step every connected Shopify store (start or
    check its bulk export) and every Google Analytics / Search Console source.
    For docker compose locally.

python -m getmatics.sync plan [--mode manual|intraday|daily|weekly]
    Queue jobs now, without running them.

python -m getmatics.sync shopify [--max-minutes 15]
    Sync every connected Shopify store now and print each step, until every store
    is up to date (for testing from the terminal).
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import time

from getmatics import demo_data
from getmatics.billing import shopify as shopify_billing
from getmatics.config import get_settings
from getmatics.db import get_engine
from getmatics.integrations import health
from getmatics.integrations.google_ads.gateway import GoogleAdsRest
from getmatics.integrations.google_web import sync as web_sync
from getmatics.integrations.google_web.gateway import GoogleWebRest
from getmatics.integrations.meta_ads.gateway import MetaAdsRest
from getmatics.integrations.shopify import sync as shopify_sync
from getmatics.integrations.shopify.gateway import ShopifyRest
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


async def _check_logins() -> None:
    """Notice logins whose access was removed at Google or Meta."""
    settings = get_settings()
    try:
        await health.check_logins(
            health.Gateways(GoogleAdsRest(settings), GoogleWebRest(settings), MetaAdsRest(settings))
        )
    except Exception:  # noqa: BLE001 - a failed check must never stop real syncs
        log.exception("login check failed")


async def _run(max_minutes: float) -> None:
    await _refresh_demo_data()
    await _check_logins()
    await planner.plan_due()
    await shopify_sync.run_all(ShopifyRest(get_settings()))
    await shopify_billing.refresh_due(ShopifyRest(get_settings()))
    await _web_steps(GoogleWebRest(get_settings()), max_minutes * 60 / 5)
    await Worker(GoogleAdsRest(get_settings()), MetaAdsRest(get_settings())).run(
        max_seconds=max_minutes * 60
    )


async def _loop(poll_seconds: float) -> None:
    worker = Worker(GoogleAdsRest(get_settings()), MetaAdsRest(get_settings()))
    shopify = ShopifyRest(get_settings())
    web = GoogleWebRest(get_settings())
    log.info("sync loop started", extra={"poll_seconds": poll_seconds})
    last_demo = last_check = float("-inf")
    while True:
        if time.monotonic() - last_demo > DEMO_REFRESH_SECONDS:
            await _refresh_demo_data()
            last_demo = time.monotonic()
        if time.monotonic() - last_check > health.LOOP_EVERY_SECONDS:
            await _check_logins()
            last_check = time.monotonic()
        try:
            await planner.plan_due()
            # Shopify first: each store takes one short step (start or check an export).
            await shopify_sync.run_all(shopify)
            await shopify_billing.refresh_due(shopify)
            # Google Analytics and Search Console: one step per source.
            await web_sync.run_all(web)
            await worker.run(max_seconds=600)
        except Exception:  # noqa: BLE001 - keep the loop alive (e.g. database restarting)
            log.exception("sync loop iteration failed")
        await asyncio.sleep(poll_seconds)


async def _web_steps(gateway: GoogleWebRest, max_seconds: float) -> None:
    """Google Analytics and Search Console steps until every source is idle (hourly
    runs have no loop to carry the history import forward)."""
    stop = time.monotonic() + max_seconds
    while time.monotonic() < stop:
        results = await web_sync.run_all(gateway)
        done = ("idle", "not_connected", "reconnect", "error", "crashed")
        if all(r in done for r in results.values()):
            return


async def _shopify(max_minutes: float) -> None:
    import time

    gateway = ShopifyRest(get_settings())
    stop = time.monotonic() + max_minutes * 60
    while True:
        results = await shopify_sync.run_all(gateway)
        if not results:
            print("No connected Shopify store.")
            return
        for store_id, result in results.items():
            print(f"{store_id}: {result}", flush=True)
        if all(r in ("idle", "reconnect", "not_connected") for r in results.values()):
            print("Every store is up to date.")
            return
        if time.monotonic() > stop:
            print("Stopped: time is up (the sync loop will carry on).")
            return
        await asyncio.sleep(5)


async def _main(args: argparse.Namespace) -> None:
    try:
        if args.command == "run":
            await _run(args.max_minutes)
        elif args.command == "shopify":
            await _shopify(args.max_minutes)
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
    shop = sub.add_parser("shopify")
    shop.add_argument("--max-minutes", type=float, default=15)
    plan = sub.add_parser("plan")
    plan.add_argument("--mode", choices=sorted(planner.MODES), default="manual")
    args = parser.parse_args()
    if settings.google_ads_missing_settings and args.command != "shopify":
        log.warning(
            "Google Ads settings missing; nothing can sync",
            extra={"missing": settings.google_ads_missing_settings},
        )
    asyncio.run(_main(args))


if __name__ == "__main__":
    main()
