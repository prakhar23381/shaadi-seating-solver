"""Measure the note parser.

Two separate questions, measured separately:

1. How good are the checks? (mutation harness) Take known-correct proposals from the labelled set, break each one in a
   known way (flip apart/together, swap the guest, invent a quote, ...) and count how often the checks reject or
   flag the broken proposal. Also count how often a correct proposal is flagged anyway (false flags).
2. How good is an extractor? (labelled eval) Run the extractor on every note and compare what survives the checks
   with the gold rules: recall, precision, and how many of its real mistakes the checks caught.

    python -m shaadi.nl.eval                                  # rule-based extractor + mutation harness
    python -m shaadi.nl.eval --bedrock --record               # call Bedrock, store answers as cassettes
    python -m shaadi.nl.eval --bedrock                        # replay stored answers only (no model calls)
"""
from __future__ import annotations

import argparse
import random
from collections import Counter, defaultdict
from pathlib import Path

from ..model import Guest
from ..resolve import NameIndex
from .baseline import RuleExtractor
from .checks import Checked, Context, check
from .evalset import CASES, HELDOUT, ROSTER, Case, Gold
from .llm import COMPARE_MODEL, PRIMARY_MODEL, SECOND_MODEL, BedrockExtractor, Cached, DirCache
from .pipeline import parse_note, uncovered
from .schema import RawProposal

CASSETTES = Path(__file__).resolve().parents[3] / "tests" / "cassettes" / "nl"
# Flags that are raised on purpose for a kind of input, not because something looks wrong.
BY_DESIGN = {"RELATIONSHIP_WORD", "AMBIGUOUS_NAME", "PARTIAL_NAME", "KIN_AGE", "KIN_OTHER_FAMILY", "INSTRUCTION_LIKE",
             "PLUS_ONE_APART"}
FLAGS = ["wheelchair", "walker", "health_sensitive", "infant", "pregnant", "vip"]


def gold_key(g: Gold, owner: str) -> tuple:
    subj = g.subject or owner
    if g.kind in ("together", "apart"):
        return ("rel", frozenset((subj, g.other)))
    value = {"flag": g.flag, "diet": g.diet, "age": g.age,
             "language": tuple(sorted(x.casefold() for x in (g.languages or [])))}[g.kind]
    return (g.kind, subj, value)


def correct(c: Checked, g: Gold) -> bool:
    return c.raw.kind == g.kind and (g.kind not in ("together", "apart") or c.raw.strength == g.strength)


def _ctx(case: Case, index: NameIndex, gmap: dict[str, Guest]) -> Context:
    return Context(note=case.note, owner=gmap[case.owner], guests=gmap, index=index)


# ------------------------------------------------------------------------------------------------------ mutations


def mutations(p: RawProposal, case: Case, rng: random.Random, guests: list[Guest]) -> list[tuple[str, RawProposal]]:
    out = []
    upd = p.model_copy
    live = [g for g in guests if g.rsvp != "declined"]
    if p.kind in ("together", "apart"):
        out.append(("flip_polarity", upd(update={"kind": "apart" if p.kind == "together" else "together"})))
        others = [g for g in live if g.id not in (p.other_id, p.subject_id, case.owner)]
        g = rng.choice(others)
        out.append(("swap_guest_id", upd(update={"other_id": g.id})))
        out.append(("swap_guest_and_name", upd(update={"other_id": g.id, "other_as_written": g.name})))
        out.append(("invent_quote", upd(update={"quote": f"{p.other_as_written} ke saath zaroor bithana"})))
        out.append(("change_strength", upd(update={"strength": "prefer" if p.strength == "must" else "must",
                                                   "weight": 3 if p.strength == "must" else None})))
    elif p.kind == "flag":
        out.append(("wrong_flag", upd(update={"flag": rng.choice([f for f in FLAGS if f != p.flag])})))
        out.append(("invent_quote", upd(update={"quote": "unko special care chahiye"})))
    elif p.kind == "diet":
        out.append(("wrong_value", upd(update={"diet": {"veg": "nonveg", "nonveg": "jain", "jain": "nonveg"}[p.diet]})))
    elif p.kind == "age":
        out.append(("wrong_value", upd(update={"age": (p.age + 7) % 120})))
    elif p.kind == "language":
        out.append(("wrong_value", upd(update={"languages": ["kannada" if "kannada" not in p.languages else "odia"]})))
    return out


def mutation_harness(seed: int = 7) -> dict:
    rng = random.Random(seed)
    gmap = {g.id: g for g in ROSTER}
    index = NameIndex(ROSTER)
    caught: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    false_flags, gold_rejected, gold_total, by_code = 0, [], 0, Counter()
    for case in CASES:
        ctx = _ctx(case, index, gmap)
        props = [g.proposal(case.note) for g in case.gold]
        checked = [check(p, "gold", ctx) for p in props]
        for p, c in zip(props, checked):
            gold_total += 1
            if c.status == "rejected":
                gold_rejected.append((case.id, p.kind, [r.code for r in c.reasons if r.level == "reject"]))
            codes = {r.code for r in c.reasons if r.level == "flag"} - BY_DESIGN
            if codes:
                false_flags += 1
                by_code.update(codes)
            for name, m in mutations(p, case, rng, ROSTER):
                mc = check(m, "mutant", ctx)
                caught[name][1] += 1
                caught[name][0] += mc.status != "no_issues"
        # dropped rule: is its clause reported as not used?
        for i, c in enumerate(checked):
            if c.span is None:
                continue
            rest = [x.span for j, x in enumerate(checked) if j != i and x.span]
            refs = [(x.span, {x.subject, x.other} - {None}) for j, x in enumerate(checked) if j != i and x.span]
            unc = uncovered(case.note, rest, refs, index)
            caught["drop_rule"][1] += 1
            caught["drop_rule"][0] += any(u["span"][0] <= c.span[0] < u["span"][1] or
                                          c.span[0] <= u["span"][0] < c.span[1] for u in unc)
    return {"caught": dict(caught), "false_flags": false_flags, "gold_total": gold_total,
            "gold_rejected": gold_rejected, "false_flag_codes": by_code}


# ------------------------------------------------------------------------------------------------ extractor eval


def run_extractor(primary, second=None, jobs: int = 1, cases: list[Case] | None = None) -> dict:
    cases = CASES if cases is None else cases
    from concurrent.futures import ThreadPoolExecutor
    index = NameIndex(ROSTER)
    tot = Counter()
    per_cat: dict[str, Counter] = defaultdict(Counter)
    errors: list[str] = []
    timing: list[float] = []
    usage = Counter()
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        results = list(pool.map(lambda case: parse_note(case.note, case.owner, ROSTER, primary, second=second,
                                                        index=index), cases))
    for case, res in zip(cases, results):
        for m, log in res.extractors.items():
            if not log["ok"]:
                errors.append(f"{case.id} {m}: {log['error']}")
            elif m == primary.model:
                usage.update(log.get("usage") or {})
        golds = {gold_key(g, case.owner): g for g in case.gold}
        matched = set()
        k = per_cat[case.cat]
        for c in res.proposals:
            if c.model != primary.model and not any(r.code == "ONLY_SECOND" for r in c.reasons):
                continue
            g = golds.get(c.key()) if c.status != "rejected" else None
            right = g is not None and correct(c, g)
            if c.status == "rejected":
                tot["rejected"] += 1
                tot["rejected_wrong"] += golds.get(c.key()) is None or not correct(c, golds[c.key()])
                continue
            tot["shown"] += 1
            k["shown"] += 1
            if right:
                matched.add(c.key())
                tot["right"] += 1
                k["right"] += 1
                if {r.code for r in c.reasons if r.level == "flag"} - BY_DESIGN:
                    tot["right_flagged"] += 1
            else:
                tot["wrong"] += 1
                k["wrong"] += 1
                tot["wrong_flagged"] += c.status == "flagged"
            tot["no_issues"] += c.status == "no_issues"
            tot["no_issues_right"] += c.status == "no_issues" and right
        tot["gold"] += len(golds)
        tot["found"] += len(matched)
        k["gold"] += len(golds)
        k["found"] += len(matched)
    return {"tot": tot, "per_cat": per_cat, "errors": errors, "usage": usage,
            "results": {c.id: r for c, r in zip(cases, results)}}


def _pct(a: int, b: int) -> str:
    return f"{100 * a / b:.0f}% ({a}/{b})" if b else "–"


def report(harness: dict, runs: dict[str, dict]) -> str:
    lines = ["# Note parser eval", "",
             f"{len(CASES)} labelled notes, {harness['gold_total']} gold rules, roster of {len(ROSTER)} guests "
             "(three Rohans, three Priyas, two Vikrams, a declined guest, a plus-one).", "",
             "## 1. Do the checks catch broken proposals?", "",
             "Each known-correct proposal is broken one way at a time; *caught* means the checks rejected or "
             "flagged it. This measures the checks alone, without a second model.", "",
             "| Mutation | Caught |", "|---|---|"]
    for name, (c, n) in sorted(harness["caught"].items()):
        lines.append(f"| {name} | {_pct(c, n)} |")
    lines += ["", f"Correct proposals rejected: {len(harness['gold_rejected'])} of {harness['gold_total']}.  ",
              f"Correct proposals flagged for a non-by-design reason: "
              f"{_pct(harness['false_flags'], harness['gold_total'])}"
              + (f" ({', '.join(f'{k}: {v}' for k, v in harness['false_flag_codes'].most_common())})"
                 if harness["false_flag_codes"] else "") + ".", "",
              "By-design flags (relationship words, ambiguous or partial names, instruction-like notes, a plus-one "
              "kept apart) are not counted as false: they ask the planner a question a person would need to answer.",
              "",
              "Caveat: the cue-word lists were tuned while looking at this set, so these rates are optimistic for "
              "unseen notes. The mutations are synthetic; the real test is the catch rate on a model's own mistakes "
              "(section 2, once Bedrock answers are recorded).", ""]
    if harness["gold_rejected"]:
        lines += ["Rejected gold:", ""] + [f"- {cid} {kind}: {codes}" for cid, kind, codes in harness["gold_rejected"]]
        lines.append("")
    lines += ["## 2. Extractors", "",
              f"Main set: the {len(CASES)} notes above. Held-out: {len(HELDOUT)} notes written after the checks were "
              "tuned. At their first scoring every held-out mistake was flagged except one from Claude Sonnet 5 "
              "(\"Kavya ki dadi sirf Telugu samajhti hain\" read as Kavya's own language); the subject check was "
              "then generalised, so the held-out set has now been seen once.", "",
              "Models marked `cli:` were run through the Claude Code CLI (same prompt and schema, structured output "
              "instead of a Bedrock tool call) while Bedrock access is pending. Token counts include the CLI's own "
              "overhead, so they overstate what Bedrock would bill.", ""]
    for name, r in runs.items():
        t = r["tot"]
        lines += [f"### {name}", "",
                  f"- Recall (gold rules found with the right reading): {_pct(t['found'], t['gold'])}",
                  f"- Precision of what the planner is shown: {_pct(t['right'], t['shown'])}",
                  f"- Wrong proposals flagged by the checks: {_pct(t['wrong_flagged'], t['wrong'])}; "
                  f"rejected outright: {t['rejected_wrong']}",
                  f"- 'No issues found' that were right: {_pct(t['no_issues_right'], t['no_issues'])}",
                  f"- Right proposals flagged anyway (not by design): {_pct(t['right_flagged'], t['right'])}", "",
                  "| Category | Recall | Precision |", "|---|---|---|"]
        for cat, k in sorted(r["per_cat"].items()):
            lines.append(f"| {cat} | {_pct(k['found'], k['gold'])} | {_pct(k['right'], k['shown'])} |")
        if r.get("usage"):
            lines.append(f"\nTokens for the primary model over all notes: {r['usage']['inputTokens']:,} in, "
                         f"{r['usage']['outputTokens']:,} out.")
        if r["errors"]:
            lines += ["", f"{len(r['errors'])} extractor errors, first: `{r['errors'][0][:160]}`"]
        lines.append("")
    return "\n".join(lines)


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(prog="python -m shaadi.nl.eval")
    ap.add_argument("--bedrock", action="store_true", help="also evaluate the Bedrock models (replay cassettes)")
    ap.add_argument("--record", action="store_true", help="call Bedrock on cache misses and store the answers")
    ap.add_argument("--cli", action="store_true", help="run the intended models through the Claude Code CLI "
                    "(developer subscription) instead of Bedrock; answers are cached as cli:<model>")
    ap.add_argument("--jobs", type=int, default=1)
    ap.add_argument("--primary")
    ap.add_argument("--second", default=SECOND_MODEL or COMPARE_MODEL)
    ap.add_argument("--out", default=None, help="write the report here (markdown)")
    a = ap.parse_args(argv)
    a.primary = a.primary or ("in.anthropic.claude-sonnet-5" if a.cli else PRIMARY_MODEL)
    runs = {"rule-based (rules-1)": run_extractor(RuleExtractor())}
    if a.bedrock or a.cli:
        cache = DirCache(CASSETTES)
        if a.cli:
            from .claude_cli import ClaudeCliExtractor
            mk = lambda m: (lambda x: Cached(x if a.record else None, cache, model=x.model,
                                             replay_only=not a.record))(ClaudeCliExtractor(m))
        else:
            mk = lambda m: Cached(BedrockExtractor(m) if a.record else None, cache, model=m,
                                  replay_only=not a.record)
        p, s = mk(a.primary), mk(a.second)
        a.primary, a.second = p.model, s.model
        for tag, cases in (("", CASES), (" — held-out notes", HELDOUT)):
            runs[f"{a.primary} alone{tag}"] = run_extractor(p, jobs=a.jobs, cases=cases)
            runs[f"{a.second} alone{tag}"] = run_extractor(s, jobs=a.jobs, cases=cases)
            runs[f"{a.primary} + second extraction {a.second}{tag}"] = run_extractor(p, s, jobs=a.jobs, cases=cases)
            runs[f"{a.second} + second extraction {a.primary}{tag}"] = run_extractor(s, p, jobs=a.jobs, cases=cases)
    text = report(mutation_harness(), runs)
    if a.out:
        Path(a.out).write_text(text + "\n")
    print(text)


if __name__ == "__main__":
    main()
