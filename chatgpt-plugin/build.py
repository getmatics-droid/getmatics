"""Build the ChatGPT plugin directory package (a ZIP) from this folder.

The templates (plugin.json, mcp.json) hold ${...} placeholders for things that
differ per deployment. Fill them from the command line or environment, check the
result against OpenAI's published submission limits, and write the ZIP:

    python chatgpt-plugin/build.py \\
        --developer-name "Your verified name" \\
        --category "Business" \\
        --demo-video-url https://...

Every value can also come from an environment variable of the same name in
capitals (SITE_URL, APP_URL, MCP_URL, DEVELOPER_NAME, CATEGORY, DEMO_VIDEO_URL).
SITE_URL, APP_URL and MCP_URL default to getmatics.com, app.getmatics.com and
mcp.getmatics.com.
Writes dist/getmatics-chatgpt-plugin.zip next to this file. Standard library only.

The package never holds secrets. Reviewer test-account details go in the
submission form's "Review details", not here.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import re
import sys
import zipfile
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
FILES = ["plugin.json", "mcp.json"]
ASSETS = HERE / "assets"
PLACEHOLDER = re.compile(r"\$\{([A-Z_]+)\}")
FIELDS = {
    "SITE_URL": "Public website (home, privacy, terms, support pages)",
    "APP_URL": "Public HTTPS address of the app service (portal, OAuth), no trailing slash",
    "MCP_URL": "Public HTTPS address of the mcp service, without /mcp",
    "DEVELOPER_NAME": "Name of your verified OpenAI developer identity",
    "CATEGORY": "Category title from the submission dashboard",
    "DEMO_VIDEO_URL": "Link to the demo video reviewers can open",
}

# The production addresses (docs/deploy-vps.md). MCP_URL is final: changing it after
# the listing is published needs OpenAI support.
DEFAULTS = {
    "SITE_URL": "https://getmatics.com",
    "APP_URL": "https://app.getmatics.com",
    "MCP_URL": "https://mcp.getmatics.com",
}

# Limits from OpenAI's plugin submission guide (Dec 2026).
LIMITS = {
    "displayName": 30,
    "shortDescription": 30,
    "longDescription": 4000,
    "developerName": 80,
}
URL_FIELDS = ("websiteURL", "supportURL", "privacyPolicyURL", "termsOfServiceURL")


def fill(text: str, values: dict[str, str]) -> str:
    def sub(m: re.Match[str]) -> str:
        key = m.group(1)
        if not values.get(key):
            raise SystemExit(f"Missing value for {key}: {FIELDS.get(key, '')}")
        return values[key]

    return PLACEHOLDER.sub(sub, text)


def _luminance(hex_color: str) -> float:
    rgb = [int(hex_color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def contrast(a: str, b: str) -> float:
    la, lb = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def check(plugin: dict[str, Any], mcp: dict[str, Any]) -> list[str]:
    """Problems that would make OpenAI's checks refuse the package."""
    errors: list[str] = []
    if (
        not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", plugin.get("name", ""))
        or len(plugin["name"]) > 64
    ):
        errors.append("name: lowercase letters, numbers and single hyphens, at most 64")
    oai = plugin.get("extensions", {}).get("com.openai", {})
    ui = oai.get("interface", {})
    for key, limit in LIMITS.items():
        value = ui.get(key) or ""
        if not value:
            errors.append(f"interface.{key} is required")
        elif len(value) > limit:
            errors.append(f"interface.{key} is {len(value)} characters (max {limit})")
    for key in ("MCP", "Plugin", "MCP Server"):
        if ui.get("displayName", "").endswith(key):
            errors.append(f"interface.displayName must not end with '{key}'")
    if not ui.get("category"):
        errors.append("interface.category is required")
    for key in URL_FIELDS:
        url = ui.get(key) or ""
        if not url.startswith("https://") or len(url) > 1024:
            errors.append(f"interface.{key} must be an HTTPS URL (got {url!r})")
    prompts = ui.get("defaultPrompt") or []
    if len(prompts) > 3 or len(set(prompts)) != len(prompts):
        errors.append("interface.defaultPrompt: up to 3 unique prompts")
    errors += [f"defaultPrompt too long: {p!r}" for p in prompts if len(p) > 128]
    errors += [f"defaultPrompt must not @mention: {p!r}" for p in prompts if "@" in p]
    caps = ui.get("capabilities") or []
    if len(caps) > 20 or any(len(c) > 120 for c in caps):
        errors.append("interface.capabilities: up to 20 items of 120 characters")
    if len(plugin.get("keywords") or []) > 25:
        errors.append("keywords: at most 25")
    if contrast(ui.get("brandColor", "#ffffff"), "#ffffff") < 2:
        errors.append("brandColor needs at least 2:1 contrast against white")
    if ui.get("brandColorDark") and contrast(ui["brandColorDark"], "#212121") < 2:
        errors.append("brandColorDark needs at least 2:1 contrast against #212121")
    for key in ("logo", "composerIcon"):
        path = ui.get(key)
        if not path or not (HERE / path).is_file():
            errors.append(f"interface.{key}: file {path!r} not found")
        elif (HERE / path).stat().st_size > 5 * 1024 * 1024:
            errors.append(f"interface.{key}: larger than 5 MiB")

    review = oai.get("review", {})
    cases = review.get("test_cases", {})
    pos, neg = cases.get("positive") or [], cases.get("negative") or []
    if len(pos) != 5 or len(neg) != 3:
        errors.append("review.test_cases: exactly 5 positive and 3 negative cases")
    for i, case in enumerate(pos):
        # OpenAI's validator wants plain strings here; tools_triggered is a
        # comma-separated list of tool names, not a JSON array.
        for key in ("description", "prompt", "tools_triggered", "expected_behavior"):
            if not case.get(key):
                errors.append(f"positive case {i + 1}: {key} is required")
            elif not isinstance(case[key], str):
                errors.append(f"positive case {i + 1}: {key} must be a string")
    for i, case in enumerate(neg):
        for key in ("description", "prompt"):
            if not case.get(key):
                errors.append(f"negative case {i + 1}: {key} is required")
            elif not isinstance(case[key], str):
                errors.append(f"negative case {i + 1}: {key} must be a string")
    if not isinstance(review.get("commerce", False), bool):
        errors.append("review.commerce must be true or false")
    notes = oai.get("publication", {}).get("release_notes")
    if not isinstance(notes, str) or not notes:
        errors.append("publication.release_notes must be a non-empty string")
    if not str(review.get("demo_recording_url", "")).startswith("https://"):
        errors.append("review.demo_recording_url must be an HTTPS URL")

    servers = mcp.get("mcpServers") or {}
    if len(servers) != 1:
        errors.append("mcp.json: exactly one MCP server")
    for name, server in servers.items():
        if not str(server.get("url", "")).startswith("https://"):
            errors.append(f"mcp server {name}: url must be HTTPS")
        if server.get("headers"):
            errors.append(f"mcp server {name}: public submissions cannot send headers")
        auth = server.get("extensions", {}).get("com.openai", {}).get("auth", {})
        if auth.get("type") != "oauth":
            errors.append(f"mcp server {name}: auth.type must be oauth")
        for key in ("authorizationUrl", "tokenUrl"):
            if not str(auth.get(key, "")).startswith("https://"):
                errors.append(f"mcp server {name}: auth.{key} must be HTTPS")
        if (auth.get("client") or {}).get("mode") not in ("cimd", "dcr", "provided"):
            errors.append(f"mcp server {name}: auth.client.mode must be cimd, dcr or provided")
    return errors


def build(values: dict[str, str]) -> tuple[bytes, list[str]]:
    texts = {f: fill((HERE / f).read_text(encoding="utf-8"), values) for f in FILES}
    plugin, mcp = json.loads(texts["plugin.json"]), json.loads(texts["mcp.json"])
    errors = check(plugin, mcp)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in texts.items():
            z.writestr(name, text)
        for asset in sorted(ASSETS.iterdir()):
            z.write(asset, f"assets/{asset.name}")
    return buf.getvalue(), errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    for key, help_text in FIELDS.items():
        parser.add_argument("--" + key.lower().replace("_", "-"), help=help_text)
    parser.add_argument("--out", default=str(HERE / "dist" / "getmatics-chatgpt-plugin.zip"))
    args = parser.parse_args(argv)
    values = {}
    for k in FIELDS:
        v = (getattr(args, k.lower()) or os.environ.get(k) or DEFAULTS.get(k, "")).strip()
        values[k] = v.rstrip("/") if k.endswith("_URL") else v
    data, errors = build(values)
    if errors:
        print("The package does not meet the submission rules:", file=sys.stderr)
        for e in errors:
            print(f"  - {e}", file=sys.stderr)
        return 1
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(data)
    print(f"Wrote {out} ({len(data):,} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
