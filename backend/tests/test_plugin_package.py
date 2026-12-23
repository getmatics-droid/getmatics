"""The ChatGPT plugin directory package (chatgpt-plugin/) builds, meets the published
limits, and its review test cases name tools the MCP server really has."""

from __future__ import annotations

import importlib.util
import io
import json
import zipfile
from pathlib import Path

import pytest

from getmatics.mcp_service.main import build_server

PKG = Path(__file__).resolve().parents[2] / "chatgpt-plugin"
VALUES = {
    "SITE_URL": "https://www.example.com",
    "APP_URL": "https://app.example.com",
    "MCP_URL": "https://mcp.example.com",
    "DEVELOPER_NAME": "Example Developer",
    "CATEGORY": "Business",
    "DEMO_VIDEO_URL": "https://video.example.com/demo",
}


@pytest.fixture(scope="module")
def builder():
    spec = importlib.util.spec_from_file_location("plugin_build", PKG / "build.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_package_builds_without_errors(builder):
    data, errors = builder.build(VALUES)
    assert errors == []
    z = zipfile.ZipFile(io.BytesIO(data))
    names = set(z.namelist())
    assert {"plugin.json", "mcp.json", "assets/logo.svg", "assets/icon.svg"} <= names
    text = "".join(z.read(n).decode() for n in ("plugin.json", "mcp.json"))
    assert "${" not in text
    mcp = json.loads(z.read("mcp.json"))
    server = mcp["mcpServers"]["getmatics"]
    assert server["url"] == "https://mcp.example.com/mcp"
    assert server["extensions"]["com.openai"]["auth"]["tokenUrl"] == (
        "https://app.example.com/oauth/token"
    )


def test_missing_value_and_bad_urls_are_refused(builder):
    with pytest.raises(SystemExit):
        builder.build({**VALUES, "DEVELOPER_NAME": ""})
    _, errors = builder.build({**VALUES, "SITE_URL": "http://localhost:8000"})
    assert any("websiteURL" in e for e in errors)


async def test_test_cases_name_real_tools(builder):
    plugin = json.loads((PKG / "plugin.json").read_text())
    cases = plugin["extensions"]["com.openai"]["review"]["test_cases"]["positive"]
    tools = {t.name for t in await build_server().list_tools()}
    for case in cases:
        assert isinstance(case["tools_triggered"], str), case["prompt"]
        named = {name.strip() for name in case["tools_triggered"].split(",")}
        assert named <= tools, case["prompt"]


def test_production_addresses_are_the_defaults(builder, monkeypatch, tmp_path):
    for k in ("SITE_URL", "APP_URL", "MCP_URL"):
        monkeypatch.delenv(k, raising=False)
    out = tmp_path / "p.zip"
    rc = builder.main(
        [
            "--developer-name",
            "X",
            "--category",
            "Business",
            "--demo-video-url",
            "https://v.example.com",
            "--out",
            str(out),
        ]
    )
    assert rc == 0
    z = zipfile.ZipFile(out)
    mcp = json.loads(z.read("mcp.json"))["mcpServers"]["getmatics"]
    assert mcp["url"] == "https://mcp.getmatics.com/mcp"
    assert mcp["extensions"]["com.openai"]["auth"]["authorizationUrl"] == (
        "https://app.getmatics.com/oauth/authorize"
    )
    ui = json.loads(z.read("plugin.json"))["extensions"]["com.openai"]["interface"]
    assert ui["privacyPolicyURL"] == "https://getmatics.com/privacy/"
