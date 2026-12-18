"""Development-only extractor: runs the same prompt through the Claude Code CLI (`claude -p`), which uses the
developer's Claude subscription. Used to evaluate the intended models (Haiku 5.5, Sonnet 5) while Bedrock access is
pending. Never used by the deployed API.

Differences from BedrockExtractor: the answer comes back as CLI structured output (`--json-schema`) instead of a
Bedrock tool call; the system prompt, roster rendering and proposal schema are the same. Answers are cached under
"cli:<model>" so they're never mistaken for Bedrock answers.
"""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
import time

from .llm import ExtractError, Extraction, parse_items
from .schema import SYSTEM_PROMPT, tool_input_schema, user_message

# Bedrock inference-profile id -> Claude Code model name
CLI_MODELS = {"in.anthropic.claude-haiku-5-5": "claude-haiku-5-5", "in.anthropic.claude-sonnet-5": "claude-sonnet-5",
              "global.anthropic.claude-sonnet-5-5": "claude-sonnet-5-5"}


class ClaudeCliExtractor:
    def __init__(self, model: str, timeout: int = 180):
        self.cli_model = CLI_MODELS.get(model, model)
        self.model = f"cli:{self.cli_model}"
        self.timeout = timeout
        self.workdir = tempfile.mkdtemp(prefix="nl-cli-")       # no CLAUDE.md, no project settings

    def extract(self, note: str, owner: dict, roster: list[dict]) -> Extraction:
        cmd = ["claude", "-p", "--model", self.cli_model, "--system-prompt", SYSTEM_PROMPT, "--tools", "",
               "--setting-sources", "", "--no-session-persistence", "--output-format", "json",
               "--json-schema", json.dumps(tool_input_schema())]
        t = time.monotonic()
        try:
            r = subprocess.run(cmd, input=user_message(note, owner, roster), capture_output=True, text=True,
                               timeout=self.timeout, cwd=self.workdir, env={**os.environ, "NO_COLOR": "1"})
        except subprocess.TimeoutExpired as e:
            raise ExtractError(f"{self.model}: timed out") from e
        try:
            d = json.loads(r.stdout)
        except json.JSONDecodeError as e:
            raise ExtractError(f"{self.model}: no JSON from the CLI ({(r.stderr or r.stdout)[:200]})") from e
        if d.get("is_error") or d.get("structured_output") is None:
            raise ExtractError(f"{self.model}: {str(d.get('result') or d.get('subtype'))[:200]}")
        out = parse_items(self.model, d["structured_output"])
        u = d.get("usage", {})
        out.usage = {"inputTokens": u.get("input_tokens", 0) + u.get("cache_read_input_tokens", 0)
                     + u.get("cache_creation_input_tokens", 0), "outputTokens": u.get("output_tokens", 0)}
        out.seconds = time.monotonic() - t
        return out
