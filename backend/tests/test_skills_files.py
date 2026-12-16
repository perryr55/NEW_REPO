"""The Hermes skills shipped with the repo: valid frontmatter, and every MCP tool
they name exists on the server (so a renamed tool cannot silently break a skill)."""
import asyncio
import json
import re
from pathlib import Path

import pytest
import yaml
from fastmcp import Client

import mcp_server

SKILLS = Path(__file__).resolve().parents[2] / "hermes_skills"
HERMES_TOOLS = {"delegate_task", "skill_view", "skill_manage", "memory", "cronjob"}


def _skills():
    return sorted(p for p in SKILLS.glob("*/SKILL.md")) if SKILLS.exists() else []


@pytest.mark.skipif(not _skills(), reason="hermes_skills folder not next to backend/")
def test_frontmatter_and_tool_names():
    async def names():
        async with Client(mcp_server.mcp) as c:
            return {t.name for t in await c.list_tools()}
    tools = asyncio.run(names())
    for path in _skills():
        text = path.read_text()
        front = yaml.safe_load(text.split("---")[1])
        assert front["name"] == path.parent.name and front["description"]
        assert "mcp-email_intelligence" in front["metadata"]["hermes"]["requires_toolsets"]
        # tools are named as list entries ("- `name`:") or as calls ("`name(...)`")
        mentioned = set(re.findall(r"^- `([a-z_]+)`:", text, re.M)) | set(re.findall(r"`([a-z_]+)\(", text))
        unknown = {m for m in mentioned if m not in tools and m not in HERMES_TOOLS}
        assert not unknown, f"{path.parent.name} names unknown tools: {unknown}"


@pytest.mark.skipif(not (SKILLS / "cover-letter").exists(), reason="no cover-letter skill")
def test_cover_letter_files():
    schema = json.loads((SKILLS / "cover-letter/references/reviewer-schema.json").read_text())
    assert {"verdict", "unsupported", "generic_sentences", "top_fix"} <= set(schema["required"])
    for t in ("letter.md", "email.md"):
        assert (SKILLS / "cover-letter/templates" / t).read_text().strip()