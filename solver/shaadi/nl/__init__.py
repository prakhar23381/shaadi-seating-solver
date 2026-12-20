"""Natural-language notes: an extractor (a model on Bedrock, or the rule-based fallback) proposes rules, deterministic
checks reject or flag them, and a planner confirms each one before it becomes an action."""
from .checks import Checked, Context, check
from .llm import BedrockExtractor, Cached, DirCache, ExtractError, Extraction, MemoryCache
from .baseline import RuleExtractor
from .pipeline import NoteParse, confirm, parse_note
from .schema import PROMPT_VERSION, RawProposal

__all__ = ["BedrockExtractor", "Cached", "Checked", "Context", "DirCache", "ExtractError", "Extraction",
           "MemoryCache", "NoteParse", "PROMPT_VERSION", "RawProposal", "RuleExtractor", "check", "confirm",
           "parse_note"]
