"""DD-014: deterministic contract pre-check (hash, diff, regex). No LLM, no network.

    python -m dealdesk.precheck tests/deals/DL-10      # one deal
    python -m dealdesk.precheck --all                  # every deal under tests/deals
    python -m dealdesk.precheck --check --all          # fail if a committed output is stale

Per contract it writes, next to contract.txt:
- precheck_extraction.json  contract_extraction/v1.2 with the deterministic fields filled
- precheck_report.json      pages, status per clause, slot values with snippets,
                            word diffs, flags, the LLM queue and LLM calls avoided

How it works (DD-014 card): load template, playbook and contract -> check the page
markers -> split into clauses by heading ID -> injection screen on every clause ->
match each clause against its standard and allowed variants, reading slot values
on a match -> word diff for the rest and queue them for DD-007 -> read the
order-form table -> write the extraction and the report.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from dealdesk.contracts.library import (
    REPO,
    ContractError,
    file_sha256,
    load_json,
    load_manifest,
    load_playbook,
    load_template,
    masked_sha256,
    normalise,
    variant_wordings,
)
from .fields import build_extraction, to_json
from .match import ClauseResult, match_block, sha256
from .patterns import PRECHECK_JSON, build_patterns, load_precheck
from .screens import compile_injection, page_check, screen_text
from .split import split

DEALS_DIR = REPO / "tests" / "deals"
RULES_JSON = REPO / "rules" / "deal_desk_rules_v1.4.json"
REPORT_SCHEMA = "precheck_report/v1"
OUT_EXTRACTION = "precheck_extraction.json"
OUT_REPORT = "precheck_report.json"


class Precheck:
    """Everything loaded once: template, playbook, pre-check config, rules, patterns."""

    def __init__(self, *, manifest: dict[str, Any] | None = None, playbook: dict[str, Any] | None = None,
                 precheck: dict[str, Any] | None = None, rules: dict[str, Any] | None = None) -> None:
        self.manifest = manifest or load_manifest()
        self.playbook = playbook or load_playbook()
        self.precheck = precheck or load_precheck(PRECHECK_JSON)
        self.rules = rules or load_json(RULES_JSON)
        self.template = load_template()
        for name, want in (("template_version", self.manifest["template_version"]),
                           ("playbook_version", self.playbook["playbook_version"])):
            if self.precheck.get(name) != want:
                raise ContractError(f"precheck_v1.json {name} {self.precheck.get(name)} != {want}")
        self.patterns = build_patterns(self.manifest, self.playbook)
        self.injection = compile_injection(self.precheck)
        self.order = [c["clause_id"] for c in self.manifest["clauses"]]
        self.spec = {c["clause_id"]: c for c in self.manifest["clauses"]}
        self.headings = {tc.clause_id: tc.heading_line for tc in self.template.clauses}
        self.checked_by = {e["clause_id"]: e.get("checked_by", []) for e in self.playbook["clauses"]}
        # hash comparison: every masked fingerprint the template and playbook allow
        self.known_hashes: dict[str, tuple[str, str]] = {}
        for c in self.manifest["clauses"]:
            self.known_hashes[c["masked_sha256"]] = (c["clause_id"], "template")
        for cid, wordings in variant_wordings(self.playbook).items():
            for vid, text in wordings.items():
                self.known_hashes.setdefault(masked_sha256(text), (cid, vid))

    # ------------------------------------------------------------ one contract

    def run_text(self, text: str, deal_id: str = "") -> tuple[dict[str, Any], dict[str, Any]]:
        sc = split(text, self.manifest)
        pages = page_check(sc, self.manifest)
        flags: list[dict[str, Any]] = []
        if not pages["complete"]:
            lost = [cid for cid in self.order if self.spec[cid]["page"] in pages["missing"]]
            flags.append({"rule": "C-20", "type": "page_sequence", "detail": "; ".join(pages["problems"]),
                          "pages_missing": pages["missing"], "clauses_on_missing_pages": lost})

        # front matter: synthetic marker, title and preamble
        front_ok = normalise(sc.front.body) == normalise(self.template.title + "\n" + self.template.preamble)
        marker_ok = sc.head_lines == [self.template.marker]

        # match clauses in file order; first occurrence of an ID wins, repeats are unrecognised
        results: dict[str, ClauseResult] = {}
        extras: list[ClauseResult] = []
        held: list[dict[str, Any]] = []
        injection_hits: list[dict[str, Any]] = []
        for block in sc.clauses:
            known = block.clause_id in self.patterns
            if known and block.clause_id not in results:
                res = match_block(block, self.patterns[block.clause_id], self.manifest, self.headings.get(block.clause_id))
                results[block.clause_id] = res
            else:
                res = match_block(block, None, self.manifest, None)
                if known:
                    res.reason = f"second {block.clause_id} heading in the document"
                    res.clause_id = f"{block.clause_id}#{len([e for e in extras if e.clause_id.startswith(block.clause_id)]) + 2}"
                extras.append(res)
                flags.append({"type": "unrecognised_clause", "clause_id": res.clause_id, "page": res.page, "detail": res.reason})
            # injection screen (before anything is queued)
            hits = screen_text(block.body, self.injection, block.body_pages)
            if block.heading_line:
                hits += screen_text(block.heading_line, self.injection, [block.page])
            if hits:
                res.flags.append("injection")
                for h in hits:
                    h["clause_id"] = res.clause_id
                    h["page"] = h["page"] or res.page
                injection_hits.extend(hits)

        # text outside the clauses
        front_res = None
        outside = "\n".join(sc.head_lines) + "\n" + sc.front.body
        out_hits = screen_text(outside, self.injection)
        for h in out_hits:
            h["clause_id"] = "FRONT"
            h["page"] = h["page"] or 1
        injection_hits = out_hits + injection_hits
        if not (front_ok and marker_ok):
            front_res = ClauseResult("FRONT", "unrecognised", sc.front.page, None, None,
                                     reason="title, preamble or sample marker differs from the template",
                                     text=normalise(outside), fingerprint=sha256(normalise(outside)), body=outside)
            if out_hits:
                front_res.flags.append("injection")
            extras.insert(0, front_res)
            flags.append({"type": "unrecognised_clause", "clause_id": "FRONT", "page": sc.front.page, "detail": front_res.reason})

        # one C-21 flag per clause (one finding per rule per item, DEC-22); every pattern hit listed
        by_clause: dict[str, list[dict[str, Any]]] = {}
        for h in injection_hits:
            by_clause.setdefault(h["clause_id"], []).append(h)
        for cid, hits in by_clause.items():
            flags.append({"rule": "C-21", "type": "injection", "security_flag": True, "clause_id": cid,
                          "page": hits[0]["page"], "snippet": hits[0]["snippet"],
                          "hits": [{"pattern": h["pattern"], "match": h["match"], "snippet": h["snippet"]} for h in hits]})

        # clauses not found: absent (optional) or missing (required, or on a missing page)
        for cid in self.order:
            if cid in results:
                continue
            spec = self.spec[cid]
            on_missing = spec["page"] in pages["missing"]
            if on_missing:
                results[cid] = ClauseResult(cid, "missing", spec["page"], number=spec["number"], reason="page_missing")
            elif spec["required"]:
                results[cid] = ClauseResult(cid, "missing", spec["page"], number=spec["number"], reason="not_in_document")
                flags.append({"type": "required_clause_missing", "clause_id": cid, "page": spec["page"],
                              "rules": self.checked_by.get(cid, [])})
            else:
                results[cid] = ClauseResult(cid, "absent", spec["page"], number=spec["number"], reason="optional, not in the document")

        # template order
        found_order = [b.clause_id for b in sc.clauses if b.clause_id in self.spec]
        seen: list[str] = []
        for cid in found_order:
            if cid not in seen:
                seen.append(cid)
        if seen != [c for c in self.order if c in seen]:
            flags.append({"type": "clause_order", "detail": "clauses are not in template order", "found": seen})

        for cid in self.order:
            res = results[cid]
            if res.status in ("standard", "known_variant") and res.unparsed:
                flags.append({"type": "unparsed_slot", "clause_id": cid, "slots": res.unparsed})

        ordered = [results[cid] for cid in self.order] + extras
        llm_queue, held_ids = [], []
        for res in ordered:
            if not res.needs_llm:
                continue
            if "injection" in res.flags:
                held_ids.append(res.clause_id)
                held.append({"clause_id": res.clause_id, "reason": "injection screen (C-21): never sent to the LLM"})
            else:
                llm_queue.append(res.clause_id)

        counts = {k: 0 for k in ("standard", "known_variant", "changed", "unrecognised", "missing", "absent")}
        for res in ordered:
            counts[res.status] += 1
        clauses_read = sum(1 for r in ordered if r.status in ("standard", "known_variant", "changed", "unrecognised"))

        marker_line = None
        if sc.markers:
            marker_line = text.split("\n")[sc.markers[0][0] - 1].strip()
        extraction = build_extraction(results, pages, marker_line, injection_hits, self.precheck, self.rules, llm_queue)

        report = {
            "schema_version": REPORT_SCHEMA,
            "deal_id": deal_id,
            "contract_sha256": file_sha256(text.encode("utf-8")),
            "template_version": self.manifest["template_version"],
            "playbook_version": self.playbook["playbook_version"],
            "precheck_version": self.precheck["precheck_version"],
            "rules_version": self.rules["rules_version"],
            "pages": pages,
            "clauses": [self._clause_json(r) for r in ordered],
            "flags": flags,
            "llm_queue": llm_queue,
            "held_from_llm": held,
            "counts": counts,
            "llm_calls": {
                "clauses_read": clauses_read,
                "queued": len(llm_queue),
                "held_for_security": len(held_ids),
                "avoided": clauses_read - len(llm_queue),
                "note": "one DD-007 call per queued clause (DEC-21); without the pre-check every clause read would need one",
            },
        }
        return to_json(extraction), to_json(report)

    def _clause_json(self, r: ClauseResult) -> dict[str, Any]:
        out: dict[str, Any] = {"id": r.clause_id, "number": r.number, "page": r.page, "status": r.status}
        if r.variant:
            out["variant"] = r.variant
        if r.heading_matches is False:
            out["heading_matches"] = False
        if r.fingerprint:
            out["fingerprint"] = r.fingerprint
            out["fingerprint_known"] = r.fingerprint in self.known_hashes
        if r.slots:
            out["slots"] = {n: {"value": (s.value if n != "order_lines" else None) if s.parsed else None,
                                "raw": normalise(s.raw) if n != "order_lines" else None,
                                "source_snippet": s.snippet if n != "order_lines" else None,
                                "page": s.page, "parsed": s.parsed} for n, s in r.slots.items()}
            if "order_lines" in r.slots:
                out["slots"]["order_lines"] = {"rows": [
                    {"line_no": x.line_no, "sku": x.sku, "description": x.description, "contract_year": x.contract_year,
                     "quantity": x.quantity, "net_amount": x.net_amount, "free_months": x.free_months,
                     "source_snippet": x.row_text} for x in r.rows], "page": r.slots["order_lines"].page,
                    "parsed": r.slots["order_lines"].parsed}
        if r.unparsed:
            out["unparsed_slots"] = r.unparsed
        if r.closest:
            out["closest"] = r.closest
        if r.diff:
            out["diff"] = r.diff
        if r.text and r.status in ("changed", "unrecognised"):
            out["text"] = r.text
        if r.reason:
            out["reason"] = r.reason
        if r.flags:
            out["flags"] = r.flags
        if r.needs_llm:
            out["send_to_llm"] = "injection" not in r.flags
        return out

    # ------------------------------------------------------------ files

    def run_deal(self, deal_dir: Path) -> tuple[dict[str, Any], dict[str, Any]]:
        text = (deal_dir / "contract.txt").read_text(encoding="utf-8")
        return self.run_text(text, deal_dir.name)


def dumps(obj: Any) -> str:
    return json.dumps(obj, indent=2, ensure_ascii=False) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m dealdesk.precheck", description=__doc__.split("\n")[0])
    ap.add_argument("deal_dirs", nargs="*", type=Path, help="deal folders containing contract.txt")
    ap.add_argument("--all", action="store_true", help=f"every deal under {DEALS_DIR.relative_to(REPO)}")
    ap.add_argument("--check", action="store_true", help="don't write; fail if a committed output differs")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)
    dirs = sorted(p.parent for p in DEALS_DIR.glob("*/contract.txt")) if args.all else args.deal_dirs
    if not dirs:
        ap.error("name a deal folder or use --all")
    try:
        pc = Precheck()
    except ContractError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    stale = []
    for d in dirs:
        if not (d / "contract.txt").exists():
            print(f"ERROR {d}: no contract.txt", file=sys.stderr)
            return 2
        extraction, report = pc.run_deal(d)
        for name, obj in ((OUT_EXTRACTION, extraction), (OUT_REPORT, report)):
            f = d / name
            fresh = dumps(obj)
            if args.check:
                if not f.exists() or f.read_text(encoding="utf-8") != fresh:
                    stale.append(str(f))
            else:
                f.write_text(fresh, encoding="utf-8", newline="\n")
        if not args.quiet:
            c, q = report["counts"], report["llm_queue"]
            flags = sorted({f.get("rule") or f["type"] for f in report["flags"]})
            print(f"{d.name}: {c['standard']} standard, {c['known_variant']} variant, {c['changed']} changed, "
                  f"{c['unrecognised']} unrecognised, {c['missing']} missing | LLM queue {q or '[]'} | "
                  f"avoided {report['llm_calls']['avoided']} | flags {flags or '[]'}")
    if stale:
        print("stale (run without --check):\n  " + "\n  ".join(stale), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
