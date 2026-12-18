"""Deterministic wording for a proposal: the planner reads this text, not the model's, next to the highlighted quote."""
from __future__ import annotations

from ..resolve import NameIndex
from .checks import Checked

FLAG_TEXT = {"wheelchair": "uses a wheelchair", "walker": "walks with difficulty (walker or stick)",
             "health_sensitive": "is sensitive to cold or unwell", "infant": "is an infant",
             "pregnant": "is pregnant", "vip": "is a VIP guest"}


def render(c: Checked, index: NameIndex) -> str:
    r = c.raw
    if c.status == "rejected" or c.subject is None or (r.kind in ("together", "apart") and c.other is None):
        return f"(not applied) {r.kind}: \"{r.quote}\""
    a = index.describe(c.subject)
    if r.kind in ("together", "apart"):
        b = index.describe(c.other)
        if r.strength == "must":
            return (f"{a} and {b} must sit at the same table (hard rule)." if r.kind == "together" else
                    f"Never seat {a} and {b} at the same table (hard rule).")
        w = r.weight or 3
        return (f"Prefer {a} and {b} at the same table (+{w})." if r.kind == "together" else
                f"Prefer {a} and {b} at different tables (-{w}).")
    if r.kind == "flag":
        return f"{a} {FLAG_TEXT[r.flag]}."
    if r.kind == "diet":
        return f"{a}'s diet: {r.diet}."
    if r.kind == "age":
        return f"{a} is {r.age}."
    return f"{a} speaks {', '.join(x.strip().title() for x in r.languages or [])}."
