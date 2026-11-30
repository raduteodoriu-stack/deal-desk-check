"""DD-006: render contracts/playbook_v1.md from contracts/playbook_v1.json.

    python -m dealdesk.contracts.render_playbook          # rewrite the Markdown
    python -m dealdesk.contracts.render_playbook --check  # fail if it is stale

The JSON is the source of truth; never edit the Markdown by hand.
"""
from __future__ import annotations

import argparse
import sys
from typing import Any

from .library import PLAYBOOK_MD, load_manifest, load_playbook, masked_sha256


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " / ")


def _quote(wording: str) -> list[str]:
    out = []
    for para in wording.split("\n\n"):
        out.append("> " + "  \n> ".join(para.split("\n")))
        out.append(">")
    return out[:-1]


def render(playbook: dict[str, Any] | None = None, manifest: dict[str, Any] | None = None) -> str:
    playbook = playbook or load_playbook()
    manifest = manifest or load_manifest()
    layout = {c["clause_id"]: c for c in manifest["clauses"]}
    lines = [
        f"# Clause playbook {playbook['playbook_version']} (template {playbook['template_version']}, rules v{playbook['rules_version']})",
        "",
        "<!-- Generated from contracts/playbook_v1.json by `python -m dealdesk.contracts.render_playbook`. Do not edit by hand. -->",
        "",
        "FICTIONAL SAMPLE: synthetic MoP Cloud wording for a portfolio project, not legal advice and not a real contract.",
        "",
        playbook["how_to_read"],
        "",
        "## Summary",
        "",
        "| # | Clause ID | Heading | Page | Default | Allowed variants (rule, approvers) | Checked by |",
        "|---|---|---|---|---|---|---|",
    ]
    for e in playbook["clauses"]:
        lay = layout[e["clause_id"]]
        variants = "; ".join(f"`{v['id']}` ({v['rule']}, {' + '.join(v['approvers'])})" for v in e["allowed_variants"]) or "none"
        default = "absent" if e["standard"] is None else (e["standard_id"] if e["standard_id"] != "standard" else "standard")
        lines.append(f"| {lay['number']} | {e['clause_id']} | {_cell(e['heading'])} | {lay['page']} | {default} | {variants} | {', '.join(e['checked_by'])} |")
    for e in playbook["clauses"]:
        lay = layout[e["clause_id"]]
        lines += ["", f"## {lay['number']} {e['heading']} [{e['clause_id']}]", ""]
        lines.append(f"**Reviewer note:** {e['reviewer_note']}")
        lines.append("")
        lines.append(f"Checked by {', '.join(e['checked_by'])}. Page {lay['page']}. "
                     + ("Required." if lay["required"] else "Optional, absent by default.")
                     + (f" Values approved under {', '.join(e['value_rules'])}." if e["value_rules"] else ""))
        lines.append("")
        if e["standard"] is not None:
            label = "Standard" if e["standard_id"] == "standard" else f"Standard (`{e['standard_id']}`)"
            lines += [f"**{label}** (`{lay['masked_sha256']}`)", "", *_quote(e["standard"]), ""]
        else:
            lines += ["**Standard:** clause absent.", ""]
        for v in e["allowed_variants"]:
            lines += [f"**Allowed variant `{v['id']}`:** {v['rule']}, approved by {' + '.join(v['approvers'])}. {v['when'][0].upper() + v['when'][1:]}. (`{masked_sha256(v['wording'])}`)", "",
                      *_quote(v["wording"]), ""]
        lines += ["**Forbidden (examples):**", "", "| Example | Breaks |", "|---|---|"]
        lines += [f"| {_cell(f['example'])} | {f['breaks']} |" for f in e["forbidden"]]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m dealdesk.contracts.render_playbook")
    ap.add_argument("--check", action="store_true", help="fail if playbook_v1.md differs from the JSON")
    args = ap.parse_args(argv)
    text = render()
    if args.check:
        current = PLAYBOOK_MD.read_text(encoding="utf-8") if PLAYBOOK_MD.exists() else ""
        if current != text:
            print("playbook_v1.md is stale: run python -m dealdesk.contracts.render_playbook", file=sys.stderr)
            return 1
        return 0
    PLAYBOOK_MD.write_text(text, encoding="utf-8", newline="\n")
    print(f"wrote {PLAYBOOK_MD}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
