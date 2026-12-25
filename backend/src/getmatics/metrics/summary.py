"""Intelligence summaries: one short, page-specific read of the period.

  overview     the whole business: store sales (when Shopify is connected), ad spend
               and results, and what needs attention first
  advertising  the ad platforms only: spend at issue, or what is working
  sales        Shopify only: net sales, orders, average order, products

When the person picked one ad platform (inp["platform"]), the overview and advertising
summaries cover that platform alone: no store sales, no other platform.

Built from the insights inputs and result (see insights.build), so the summaries use
the same rules, thresholds and wording as the rest of the app. No model call is
involved. Google Ads conversions are never called sales; a figure that is missing is
left out, never shown as zero.

Each summary:
  status     "ok", "no_data" (nothing in the period), "needs_source" (connect
             something first) or "mixed_currency"
  tone       "bad", "warn", "good" or "neutral" (colours the highlight)
  headline   one sentence; body: one or two more
  highlight  {label, value, note} or None
  rows       up to three {label, value, tab} lines; tab is the app page to open
  notes      data quality notes that affect the summary
"""

from __future__ import annotations

from typing import Any

PAGES = ("overview", "advertising", "sales")


def _f(v: Any) -> float | None:
    return None if v is None else float(v)


def _chg(now: float | None, before: float | None) -> float | None:
    if now is None or not before:
        return None
    return (now - before) / abs(before) * 100


def _updown(p: float | None, what: str = "on the previous period") -> str:
    if p is None:
        return ""
    if abs(p) < 1:
        return f", flat {what}"
    return f", {'up' if p > 0 else 'down'} {abs(p):.0f}% {what}"


def _ads_name(inp: dict[str, Any]) -> str:
    """ "Google Ads", "Meta Ads" or "Google Ads and Meta Ads"."""
    names = {"google_ads": "Google Ads", "meta_ads": "Meta Ads"}
    found = [names[p] for p in inp.get("ad_platforms") or ["google_ads"] if p in names]
    return " and ".join(found) or "Google Ads"


def _reporter(inp: dict[str, Any]) -> str:
    """Who reports the conversions: "Google", "Meta" or "the ad platforms"."""
    platforms = inp.get("ad_platforms") or ["google_ads"]
    if len(platforms) > 1:
        return "the ad platforms"
    return "Meta" if platforms[0] == "meta_ads" else "Google"


def _reported(inp: dict[str, Any]) -> str:
    r = _reporter(inp)
    return "Platform-reported" if r == "the ad platforms" else f"{r}-reported"


def _empty(page: str, status: str, headline: str, body: str = "", tab: str | None = None):
    return {
        "page": page,
        "status": status,
        "tone": "neutral",
        "headline": headline,
        "body": body,
        "highlight": None,
        "rows": [],
        "notes": [],
        "action": {"tab": tab} if tab else None,
    }


# --- advertising ---------------------------------------------------------------------


def _advertising(inp: dict[str, Any], res: dict[str, Any], fmt) -> dict[str, Any]:
    from getmatics.metrics.insights import RULES

    if res["status"] == "mixed_currency":
        return _empty(
            "advertising",
            "mixed_currency",
            "These accounts use different currencies.",
            "Pick one account to see its summary. Amounts in different currencies are "
            "never added together.",
        )
    if res["status"] != "ok":
        last = res.get("last_activity")
        return _empty(
            "advertising",
            "no_data",
            f"No {_ads_name(inp)} activity in this period."
            if inp.get("platform")
            else "No ad activity in this period.",
            f"The latest day with spend is {last}." if last else "",
        )
    h = res["headline"]
    cost, conv, value = h["cost"], h["conversions"], h["conversions_value"]
    ch = h["changes"]
    wasting = res["campaigns"]["wasting"]
    top = res["campaigns"]["top"]
    unconverted = h["spend_without_conversions"]
    excess = h["estimated_excess"]
    at_issue = unconverted + excess
    notes = []
    if not res["sample"]["enough"]:
        notes.append(res["sample"]["note"])
    if res["sample"].get("lag_days"):
        n = res["sample"]["lag_days"]
        notes.append(f"The last {n} day{'s' if n != 1 else ''} may still gain late conversions.")

    def eff(c: dict[str, Any]) -> str:
        if h["value_tracking"]:
            return fmt.x(c.get("roas"))
        return fmt.money(c.get("cost_per_conversion"))

    eff_name = "ROAS" if h["value_tracking"] else "cost per conversion"

    if not conv and cost:
        return {
            "page": "advertising",
            "status": "ok",
            "tone": "bad",
            "headline": f"{fmt.money(cost)} spent and {_reporter(inp)} reports no conversions.",
            "body": "Check that conversion tracking works before judging any campaign.",
            "highlight": {"label": "Spend at issue", "value": fmt.money(cost), "note": "all spend"},
            "rows": [],
            "notes": notes,
            "action": {"tab": "insights"},
        }

    sentences: list[str] = []
    rows: list[dict[str, Any]] = []
    if wasting:
        zero = [c for c in wasting if c["issue"] == "no_conversions"]
        weak = [c for c in wasting if c["issue"] != "no_conversions"]
        if unconverted:
            headline = f"{fmt.money(unconverted)} spent with no conversions."
        else:
            headline = f"About {fmt.money(excess)} went further than needed on weak campaigns."
        if zero:
            c = zero[0]
            sentences.append(
                f"{c['campaign']} took {fmt.pct(c['share_of_spend'])} of spend and recorded "
                "no conversions."
                if len(zero) == 1
                else f"{len(zero)} campaigns spent without a single conversion, led by "
                f"{c['campaign']} ({fmt.pct(c['share_of_spend'])} of spend)."
            )
        if weak:
            c = weak[0]
            basis = (
                "your target" if res.get("judged_against") == "target" else "the account average"
            )
            sentences.append(f"{c['campaign']} returns well below {basis} ({eff_name} {eff(c)}).")
        for c in zero[:2]:
            rows.append({"label": c["campaign"], "value": fmt.money(c["cost"]), "tab": "campaigns"})
        for c in weak[: 3 - len(rows)]:
            rows.append(
                {
                    "label": f"{c['campaign']} {'ROAS' if h['value_tracking'] else 'cost/conv.'}",
                    "value": eff(c),
                    "tab": "campaigns",
                }
            )
        n = len(wasting)
        return {
            "page": "advertising",
            "status": "ok",
            "tone": "bad" if unconverted >= RULES["critical_waste_share"] * cost else "warn",
            "headline": headline,
            "body": " ".join(sentences),
            "highlight": {
                "label": "Spend at issue",
                "value": fmt.money(at_issue),
                "note": f"across {n} campaign{'s' if n != 1 else ''}"
                + (" (part estimated)" if excess else ""),
            },
            "rows": rows[:3],
            "notes": notes,
            "action": {"tab": "insights"},
        }

    # Nothing crossed the thresholds: say what the money bought and what works best.
    if h["value_tracking"]:
        headline = f"ROAS {fmt.x(h['roas'])} on {fmt.money(cost)} of spend{_updown(ch['roas'])}."
        highlight = {
            "label": "Conversion value",
            "value": fmt.money(value),
            "note": _reported(inp) + _updown(ch["conversions_value"]),
        }
    else:
        headline = (
            f"{fmt.num(conv)} conversions at {fmt.money(h['cost_per_conversion'])} each"
            f"{_updown(ch['cost_per_conversion'])}."
        )
        highlight = {
            "label": "Conversions",
            "value": fmt.num(conv),
            "note": _reported(inp) + _updown(ch["conversions"]),
        }
    if top:
        c = top[0]
        sentences.append(f"{c['campaign']} leads with {eff_name} {eff(c)}.")
    sentences.append("No campaign crossed the waste thresholds in this period.")
    for c in top[:3]:
        rows.append({"label": c["campaign"], "value": eff(c), "tab": "campaigns"})
    return {
        "page": "advertising",
        "status": "ok",
        "tone": "good" if res["sample"]["enough"] else "neutral",
        "headline": headline,
        "body": " ".join(sentences),
        "highlight": highlight,
        "rows": rows,
        "notes": notes,
        "action": {"tab": "campaigns"},
    }


# --- sales ---------------------------------------------------------------------------


def _sales(inp: dict[str, Any], fmt_cls) -> dict[str, Any]:
    connected = inp.get("connected") or []
    store = inp.get("store")
    if "shopify" not in connected:
        return _empty(
            "sales",
            "needs_source",
            "Connect your Shopify store to see sales.",
            "Orders, net sales and products come from Shopify, never from the ad platforms.",
            "data",
        )
    if not store:
        return _empty(
            "sales",
            "mixed_currency",
            "Your stores use different currencies.",
            "Sales in different currencies are never added together; see each store below.",
        )
    f = fmt_cls(store["currency"])
    per = store["period"]
    t, p, bl = per["totals"], per["previous"], per.get("blended") or {}
    net, orders = _f(t.get("net_sales")), t.get("orders") or 0
    notes = list(store.get("warnings") or [])
    if not orders:
        return {
            **_empty("sales", "no_data", "No orders in this period."),
            "notes": notes,
        }
    ch = _chg(net, _f(p.get("net_sales")))
    headline = f"{f.money(net)} in net sales from {f.num(orders)} orders{_updown(ch)}."
    sentences = []
    aov = _f(t.get("average_order_value"))
    aov_ch = _chg(aov, _f(p.get("average_order_value")))
    if aov is not None:
        sentences.append(f"Average order {f.money(aov)}{_updown(aov_ch, 'on before')}.")
    tops = per.get("top_products") or []
    if tops and net:
        share = (_f(tops[0].get("net_sales")) or 0) / net
        sentences.append(f"{tops[0]['product']} brought {f.pct(share)} of net sales.")
    refunds = _f(t.get("refunds")) or 0
    gross = _f(t.get("gross_sales")) or 0
    if gross and refunds / gross >= 0.05:
        sentences.append(f"Refunds took {f.pct(refunds / gross)} of gross sales.")
    profit = _f(bl.get("estimated_profit"))
    roas = _f(bl.get("total_roas"))
    if profit is not None:
        highlight = {
            "label": "Estimated profit",
            "value": f.money(profit),
            "note": (per.get("profit") or {}).get("basis")
            or "after product cost and ad spend; other costs not included",
        }
    elif roas is not None:
        highlight = {
            "label": "Total ROAS",
            "value": f.x(roas),
            "note": f"net sales / {f.money(_f(bl.get('ad_spend')))} ad spend",
        }
    else:
        highlight = {"label": "Net sales", "value": f.money(net), "note": "from Shopify"}
    rows = [
        {"label": "New customers", "value": f.num(t.get("new_customers")), "tab": "sales"},
    ]
    if aov is not None:
        rows.append({"label": "Average order", "value": f.money(aov), "tab": "sales"})
    if roas is not None and highlight["label"] != "Total ROAS":
        rows.append({"label": "Total ROAS", "value": f.x(roas), "tab": "sales"})
    elif tops:
        rows.append(
            {
                "label": tops[0]["product"],
                "value": f.money(_f(tops[0]["net_sales"])),
                "tab": "sales",
            }
        )
    tone = "neutral" if ch is None else "good" if ch >= 0 else "warn"
    return {
        "page": "sales",
        "status": "ok",
        "tone": tone,
        "headline": headline,
        "body": " ".join(sentences),
        "highlight": highlight,
        "rows": rows[:3],
        "notes": notes,
        "action": {"tab": "sales"},
    }


# --- overview ------------------------------------------------------------------------


def _overview(inp, res, ads, sales, fmt) -> dict[str, Any]:
    if inp.get("platform"):  # one ad platform picked: the read of that platform only
        return {**ads, "page": "overview"}
    has_store = sales["status"] == "ok"
    has_ads = ads["status"] == "ok"
    if not has_store and not has_ads:
        if sales["status"] == "mixed_currency" or ads["status"] == "mixed_currency":
            return (
                {**ads, "page": "overview"}
                if ads["status"] == "mixed_currency"
                else {
                    **sales,
                    "page": "overview",
                }
            )
        return _empty(
            "overview",
            "no_data",
            "No ad activity or orders in this period.",
            "Try a longer period, or check Integrations.",
            "data",
        )
    issues = [
        a
        for a in (res.get("alerts") or []) + (res.get("recommendations") or [])
        if a.get("severity") in ("critical", "warning")
    ]
    seen: set[str] = set()
    issues = [a for a in issues if not (a["id"] in seen or seen.add(a["id"]))]
    h = res.get("headline") or {}
    sentences = []
    rows: list[dict[str, Any]] = []
    if has_store:
        headline = sales["headline"]
        store = inp["store"]
        bl = store["period"].get("blended") or {}
        if has_ads and bl.get("total_roas") is not None:
            sentences.append(
                f"{_ads_name(inp)} cost {fmt.money(h['cost'])}: total ROAS "
                f"{fmt.x(float(bl['total_roas']))} (store net sales / ad spend)."
            )
        rows.append({**sales["rows"][0], "tab": "sales"} if sales["rows"] else None)
        highlight = sales["highlight"]
    else:
        headline = ads["headline"]
        highlight = ads["highlight"]
    if has_ads:
        if has_store:
            rows.append({"label": "Ad spend", "value": fmt.money(h["cost"]), "tab": "campaigns"})
        if h.get("spend_without_conversions") or h.get("estimated_excess"):
            at_issue = h["spend_without_conversions"] + h["estimated_excess"]
            n = len(res["campaigns"]["wasting"])
            sentences.append(
                f"{fmt.money(at_issue)} of ad spend needs a look "
                f"({n} campaign{'s' if n != 1 else ''})."
            )
            if has_store:
                rows.append(
                    {"label": "Ad spend at issue", "value": fmt.money(at_issue), "tab": "insights"}
                )
            else:
                rows = list(ads["rows"])
        elif not has_store:
            rows = list(ads["rows"])
            if ads["body"]:
                sentences.append(ads["body"])
    if issues:
        sentences.append(f"First to check: {issues[0]['title'].rstrip('.')}.")
        rows.append({"label": "Needs attention", "value": str(len(issues)), "tab": "insights"})
    goals = (inp.get("goals") or {}).get("goals") or []
    behind = [g for g in goals if g.get("status") in ("behind", "off_track", "at_risk")]
    if behind:
        sentences.append(f"{len(behind)} goal{'s are' if len(behind) != 1 else ' is'} behind pace.")
    rows = [r for r in rows if r][:3]
    tone = (
        "bad"
        if any(a["severity"] == "critical" for a in issues)
        else ("warn" if issues else sales["tone"] if has_store else ads["tone"])
    )
    return {
        "page": "overview",
        "status": "ok",
        "tone": tone,
        "headline": headline,
        "body": " ".join(sentences),
        "highlight": highlight,
        "rows": rows,
        "notes": (ads.get("notes") or [])[:1] + (sales.get("notes") or [])[:1],
        "action": {"tab": "insights"},
    }


def build(inp: dict[str, Any], res: dict[str, Any], fmt_cls) -> dict[str, dict[str, Any]]:
    """Summaries for every page, from insights inputs and the insights result."""
    fmt = fmt_cls(inp.get("currency"))
    ads = _advertising(inp, res, fmt)
    sales = _sales(inp, fmt_cls)
    # The highlight keeps the colour of the page it comes from (profit on the overview
    # is not shown in warning colours because an ad campaign needs a look).
    for s in (ads, sales):
        if s.get("highlight"):
            s["highlight"]["tone"] = s["tone"]
    overview = _overview(inp, res, ads, sales, fmt)
    return {"overview": overview, "advertising": ads, "sales": sales}
