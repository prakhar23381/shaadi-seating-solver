"""Extractors: something that turns (note, owner, roster) into raw proposals.

- BedrockExtractor calls Claude on Amazon Bedrock (Converse API, one tool whose schema is the proposal list).
- Cached wraps any extractor with a content-addressed cache: the same note, owner, roster, model and prompt version
  always replay the same answer, so a parse can be reproduced and CI never calls a model ("cassettes").
- RuleExtractor (baseline.py) is the deterministic fallback when no model is reachable.

The default model is Claude Sonnet 5 through an India-only inference profile (`in.`), so guest names stay in India.
A second, independent extraction is off by default (set SHAADI_NL_SECOND to turn it on). See docs/nl-eval.md for
how the choice was measured.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from pydantic import ValidationError

from .schema import (PROMPT_VERSION, SYSTEM_PROMPT, TOOL_DESCRIPTION, TOOL_NAME, RawProposal, tool_input_schema,
                     user_message)

PRIMARY_MODEL = os.environ.get("SHAADI_NL_PRIMARY", "in.anthropic.claude-sonnet-5")
SECOND_MODEL = os.environ.get("SHAADI_NL_SECOND") or None             # optional second extraction
COMPARE_MODEL = "in.anthropic.claude-haiku-5-5"                       # what the eval compares against
REGION = os.environ.get("SHAADI_NL_REGION", "ap-south-1")


class ExtractError(Exception):
    """The extractor could not produce an answer (model unreachable, no tool call, cut off, refused)."""


@dataclass
class Extraction:
    model: str
    proposals: list[RawProposal]
    invalid: list[dict] = field(default_factory=list)    # items that failed the schema: {"item", "error"}
    cached: bool = False
    usage: dict = field(default_factory=dict)
    seconds: float = 0.0

    def to_json(self) -> dict:
        return {"model": self.model, "proposals": [p.model_dump(exclude_none=True) for p in self.proposals],
                "invalid": self.invalid, "usage": self.usage, "seconds": round(self.seconds, 3)}


class Extractor(Protocol):
    model: str

    def extract(self, note: str, owner: dict, roster: list[dict]) -> Extraction: ...


def parse_items(model: str, payload: object) -> Extraction:
    """Validate each proposed item on its own: one malformed item doesn't discard the rest."""
    items = payload.get("proposals") if isinstance(payload, dict) else None
    if not isinstance(items, list):
        raise ExtractError(f"{model}: tool input has no 'proposals' list")
    good, bad = [], []
    for it in items[:30]:
        try:
            good.append(RawProposal.model_validate(it))
        except ValidationError as e:
            bad.append({"item": it, "error": e.errors(include_url=False, include_context=False)[0]["msg"]})
    return Extraction(model=model, proposals=good, invalid=bad)


class BedrockExtractor:
    def __init__(self, model: str = PRIMARY_MODEL, region: str = REGION, client=None, max_tokens: int = 4000,
                 request_fields: dict | None = None):
        self.model = model
        self.max_tokens = max_tokens
        self.request_fields = request_fields
        if client is None:
            import boto3
            from botocore.config import Config
            client = boto3.client("bedrock-runtime", region_name=region,
                                  config=Config(read_timeout=25, retries={"max_attempts": 2, "mode": "standard"}))
        self.client = client

    def extract(self, note: str, owner: dict, roster: list[dict]) -> Extraction:
        # toolChoice "auto": several Claude 5.x models reject a forced tool choice, and with thinking on a forced
        # choice isn't allowed anyway. The prompt asks for exactly one call; no call is an error.
        kw = dict(modelId=self.model,
                  system=[{"text": SYSTEM_PROMPT}],
                  messages=[{"role": "user", "content": [{"text": user_message(note, owner, roster)}]}],
                  toolConfig={"tools": [{"toolSpec": {"name": TOOL_NAME, "description": TOOL_DESCRIPTION,
                                                      "inputSchema": {"json": tool_input_schema()}}}],
                              "toolChoice": {"auto": {}}},
                  inferenceConfig={"maxTokens": self.max_tokens})
        if self.request_fields:
            kw["additionalModelRequestFields"] = self.request_fields
        t = time.monotonic()
        try:
            r = self.client.converse(**kw)
        except Exception as e:                               # botocore ClientError, timeouts, access denied
            raise ExtractError(f"{self.model}: {type(e).__name__}: {str(e)[:200]}") from e
        stop = r.get("stopReason")
        if stop == "max_tokens":
            raise ExtractError(f"{self.model}: answer was cut off (max_tokens)")
        uses = [b["toolUse"] for b in r["output"]["message"]["content"] if "toolUse" in b]
        uses = [u for u in uses if u.get("name") == TOOL_NAME]
        if len(uses) != 1:
            raise ExtractError(f"{self.model}: expected one {TOOL_NAME} call, got {len(uses)} (stop: {stop})")
        out = parse_items(self.model, uses[0]["input"])
        out.usage = {k: r.get("usage", {}).get(k, 0) for k in ("inputTokens", "outputTokens")}
        out.seconds = time.monotonic() - t
        return out


# ---------------------------------------------------------------------------------------------------------- cache


def cache_key(model: str, note: str, owner: dict, roster: list[dict]) -> str:
    blob = json.dumps({"model": model, "prompt": PROMPT_VERSION, "note": note, "owner": owner, "roster": roster},
                      sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(blob.encode()).hexdigest()


class Cache(Protocol):
    def get(self, key: str) -> dict | None: ...
    def put(self, key: str, value: dict) -> None: ...


class DirCache:
    """One JSON file per answer. Used for cassettes in tests and the eval."""

    def __init__(self, path: str | Path):
        self.path = Path(path)

    def _f(self, key: str) -> Path:
        return self.path / key[:2] / f"{key}.json"

    def get(self, key: str) -> dict | None:
        f = self._f(key)
        return json.loads(f.read_text()) if f.exists() else None

    def put(self, key: str, value: dict) -> None:
        f = self._f(key)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(value, ensure_ascii=False, indent=1, sort_keys=True))


class MemoryCache(dict):
    def put(self, key: str, value: dict) -> None:
        self[key] = value


class Cached:
    """Replays a stored answer when there is one; otherwise asks the inner extractor and stores its answer.
    With replay_only, a cache miss is an error (CI must never reach a model)."""

    def __init__(self, inner: Extractor | None, cache: Cache, model: str | None = None, replay_only: bool = False):
        self.inner = inner
        self.cache = cache
        self.model = model or inner.model
        self.replay_only = replay_only

    def extract(self, note: str, owner: dict, roster: list[dict]) -> Extraction:
        key = cache_key(self.model, note, owner, roster)
        hit = self.cache.get(key)
        if hit is not None:
            out = parse_items(self.model, {"proposals": hit["proposals"] + [b["item"] for b in hit.get("invalid", [])]})
            out.cached, out.usage = True, hit.get("usage", {})
            return out
        if self.replay_only or self.inner is None:
            raise ExtractError(f"{self.model}: no recorded answer for this note (replay only)")
        out = self.inner.extract(note, owner, roster)
        self.cache.put(key, out.to_json())
        return out
