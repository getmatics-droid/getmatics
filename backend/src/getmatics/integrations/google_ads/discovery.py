"""Find every Google Ads account a Google user can reach, including accounts under
manager (MCC) accounts, and how to reach each one (its login-customer-id)."""

from __future__ import annotations

import logging
from dataclasses import dataclass

from getmatics.integrations.google_ads.gateway import GoogleAdsApiError, GoogleAdsGateway

log = logging.getLogger(__name__)

# For a manager account this lists itself (level 0) and every account below it;
# for a regular account, only itself.
HIERARCHY_QUERY = """
SELECT
  customer_client.id,
  customer_client.descriptive_name,
  customer_client.currency_code,
  customer_client.time_zone,
  customer_client.manager,
  customer_client.test_account,
  customer_client.status,
  customer_client.level
FROM customer_client
""".strip()


@dataclass
class DiscoveredAccount:
    customer_id: int
    login_customer_id: int
    manager_customer_id: int | None
    name: str | None
    currency_code: str | None
    time_zone: str | None
    is_manager: bool
    is_test_account: bool
    google_status: str | None
    level: int


@dataclass
class DiscoveryResult:
    accounts: list[DiscoveredAccount]
    # Directly accessible accounts we could not open (e.g. cancelled). Not fatal.
    skipped: dict[int, str]


async def discover_accounts(gateway: GoogleAdsGateway, access_token: str) -> DiscoveryResult:
    """Raises GoogleAdsApiError only for problems that affect every account."""
    roots = await gateway.list_accessible_customers(access_token)
    found: dict[int, DiscoveredAccount] = {}
    skipped: dict[int, str] = {}
    for root in roots:
        try:
            rows = await gateway.search(access_token, root, root, HIERARCHY_QUERY)
        except GoogleAdsApiError as exc:
            if exc.fatal:
                raise
            log.info("skipping account", extra={"customer_id": root, "reasons": exc.reasons})
            skipped[root] = str(exc)
            continue
        for row in rows:
            c = row.get("customerClient") or {}
            if "id" not in c:
                continue
            level = int(c.get("level", 0))
            account = DiscoveredAccount(
                customer_id=int(c["id"]),
                login_customer_id=root,
                manager_customer_id=root if level > 0 else None,
                name=c.get("descriptiveName") or None,
                currency_code=c.get("currencyCode"),
                time_zone=c.get("timeZone"),
                is_manager=bool(c.get("manager", False)),
                is_test_account=bool(c.get("testAccount", False)),
                google_status=c.get("status"),
                level=level,
            )
            current = found.get(account.customer_id)
            # Seen through several roots: prefer reaching it through a manager, which
            # is how agencies and MCC owners usually have access.
            if current is None or (current.level == 0 and account.level > 0):
                found[account.customer_id] = account
    for customer_id in found:
        skipped.pop(customer_id, None)
    ordered = sorted(
        found.values(),
        key=lambda a: (a.manager_customer_id or a.customer_id, a.level, (a.name or "").lower()),
    )
    return DiscoveryResult(accounts=ordered, skipped=skipped)
