"""DD-013: turn the Salesforce Flow source files into a readable document (DEC-58).

Flow Builder canvases are too large to screenshot, and a screenshot goes stale. This script reads
the same .flow-meta.xml files that are deployed to the org and writes docs/sf_flows.md:

  * an inventory table: every DD_ Flow, what starts it, what it does, the rules it names and how
    many elements of each kind it has;
  * one Mermaid diagram per Flow, drawn from the Flow's own elements and connectors.

Nothing is drawn by hand, so the document can't drift from the build: a test fails when the
committed file is stale.

    python tools/sf/flow_to_mermaid.py            # writes docs/sf_flows.md
    python tools/sf/flow_to_mermaid.py --check    # exit 1 if docs/sf_flows.md is stale

To keep a long Flow readable, a straight run of record lookups on the same object (for example the
Custom Metadata lookups that load the rule thresholds) is drawn as one box that says how many
lookups it holds. Nothing else is left out.
"""
from __future__ import annotations

import argparse
import re
import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parents[2]
FLOW_DIR = ROOT / "salesforce" / "force-app" / "main" / "default" / "flows"
DEFAULT_OUT = ROOT / "docs" / "sf_flows.md"
NS = "{http://soap.sforce.com/2006/04/metadata}"

# Element kinds drawn as boxes, with the word used in the inventory table.
KINDS = {
    "recordLookups": "lookups",
    "decisions": "decisions",
    "assignments": "assignments",
    "loops": "loops",
    "recordCreates": "creates",
    "recordUpdates": "updates",
    "recordDeletes": "deletes",
    "screens": "screens",
    "subflows": "subflows",
    "actionCalls": "actions",
    "customErrors": "error messages",
}
# Flow numbers as used in docs/sf_flow_spec.md (the Flow descriptions don't all carry one).
FLOW_NUMBERS = {
    "DD_Route_Quote": "1",
    "DD_Quote_After_Save": "2",
    "DD_Quote_Line_After_Save": "3",
    "DD_Quote_Line_After_Delete": "3b",
    "DD_Quote_Approval_Decided": "4",
    "DD_Contract_Check_Latest": "5",
    "DD_Opportunity_Closed_Won": "6",
    "DD_Approval_Decide": "7",
    "DD_Opportunity_Booking_Stamp": "8",
    "DD_Booking_Status_Log": "9",
    "DD_Book_Deal": "10",
    "DD_Send_Back": "11",
}
RULE_ID = re.compile(r"\b([ACNPQ])[-_](\d{2})\b")
MIN_GROUP = 3  # a run of at least this many lookups on one object becomes one box


@dataclass
class Node:
    name: str
    kind: str
    label: str
    obj: str = ""
    edges: list = field(default_factory=list)  # (target, label, dashed)
    members: list = field(default_factory=list)  # labels of grouped lookups


@dataclass
class Flow:
    api_name: str
    label: str
    description: str
    process_type: str
    status: str
    start: dict
    start_target: Optional[str]
    nodes: dict
    counts: dict
    formulas: int
    rule_ids: list
    number: str
    formula_rules: dict = field(default_factory=dict)


def _text(el, tag: str, default: str = "") -> str:
    child = el.find(NS + tag)
    return (child.text or "").strip() if child is not None and child.text else default


def _target(el, tag: str) -> Optional[str]:
    conn = el.find(NS + tag)
    return _text(conn, "targetReference") or None if conn is not None else None


def parse_flow(path: Path) -> Flow:
    root = ET.parse(path).getroot()
    nodes: dict = {}
    counts: dict = {}
    for tag, word in KINDS.items():
        found = root.findall(NS + tag)
        if found:
            counts[word] = len(found)
        for el in found:
            node = Node(_text(el, "name"), tag, _text(el, "label"), _text(el, "object"))
            if tag == "subflows":
                node.obj = _text(el, "flowName")
            if tag == "decisions":
                for rule in el.findall(NS + "rules"):
                    target = _target(rule, "connector")
                    if target:
                        node.edges.append((target, _text(rule, "label"), False))
                target = _target(el, "defaultConnector")
                if target:
                    label = _text(el, "defaultConnectorLabel", "Default")
                    node.edges.append((target, "Otherwise" if label == "Default Outcome" else label, False))
            elif tag == "loops":
                target = _target(el, "nextValueConnector")
                if target:
                    node.edges.append((target, "For each", False))
                target = _target(el, "noMoreValuesConnector")
                if target:
                    node.edges.append((target, "After last", False))
            else:
                target = _target(el, "connector")
                if target:
                    node.edges.append((target, "", False))
            target = _target(el, "faultConnector")
            if target:
                node.edges.append((target, "Fault", True))
            nodes[node.name] = node

    start_el = root.find(NS + "start")
    start = {}
    start_target = None
    if start_el is not None:
        start = {k: _text(start_el, k) for k in ("object", "triggerType", "recordTriggerType")}
        start_target = _target(start_el, "connector")
    description = _text(root, "description")
    raw = path.read_text(encoding="utf-8")
    ids = sorted({f"{m.group(1)}-{m.group(2)}" for m in RULE_ID.finditer(raw)},
                 key=lambda r: ("PQDANC".index(r[0]), r))
    formula_rules: dict = {}
    for formula in root.findall(NS + "formulas"):
        match = re.match(r"fx([ANPQ])(\d{2})", _text(formula, "name"))
        key = f"{match.group(1)}-{match.group(2)}" if match else "other"
        formula_rules[key] = formula_rules.get(key, 0) + 1
    return Flow(
        api_name=path.name.replace(".flow-meta.xml", ""),
        label=_text(root, "label"),
        description=description,
        process_type=_text(root, "processType"),
        status=_text(root, "status"),
        start=start,
        start_target=start_target,
        nodes=nodes,
        counts=counts,
        formulas=len(root.findall(NS + "formulas")),
        rule_ids=ids,
        number=FLOW_NUMBERS.get(path.name.replace(".flow-meta.xml", ""), "?"),
        formula_rules=formula_rules,
    )


def group_lookups(flow: Flow) -> tuple:
    """Collapse straight runs of lookups on one object. Returns (nodes, start_target)."""
    nodes = {n.name: Node(n.name, n.kind, n.label, n.obj, list(n.edges)) for n in flow.nodes.values()}
    incoming: dict = {name: 0 for name in nodes}
    for node in nodes.values():
        for target, _, _ in node.edges:
            if target in incoming:
                incoming[target] += 1
    if flow.start_target in incoming:
        incoming[flow.start_target] += 1

    def plain_lookup(node: Node) -> bool:
        return node.kind == "recordLookups" and len(node.edges) <= 1 and not any(e[2] for e in node.edges)

    redirect: dict = {}
    consumed: set = set()
    for name in list(nodes):
        node = nodes[name]
        if name in consumed or not plain_lookup(node):
            continue
        run = [node]
        while run[-1].edges:
            nxt = nodes.get(run[-1].edges[0][0])
            if nxt is None or nxt.name in consumed or not plain_lookup(nxt) or nxt.obj != node.obj \
                    or incoming[nxt.name] != 1 or nxt in run:
                break
            run.append(nxt)
        if len(run) < MIN_GROUP:
            continue
        # a run must start where the chain starts: skip if the previous lookup would also join it
        head = run[0]
        head.members = [m.label for m in run]
        head.label = f"{len(run)} lookups: {head.obj}"
        head.edges = list(run[-1].edges)
        for member in run[1:]:
            consumed.add(member.name)
            redirect[member.name] = head.name
    for name in consumed:
        del nodes[name]
    for node in nodes.values():
        node.edges = [(redirect.get(t, t), label, dashed) for t, label, dashed in node.edges]
    return nodes, redirect.get(flow.start_target, flow.start_target)


def _safe(text: str) -> str:
    text = text.replace('"', "'").replace("{", "(").replace("}", ")").replace("<", "&lt;").replace(">", "&gt;")
    return text.replace("|", "/")


def trigger_text(flow: Flow) -> str:
    if flow.process_type == "Flow":
        return "Screen Flow, launched by a user"
    obj = flow.start.get("object")
    if not obj:
        return "Subflow, called by other Flows"
    when = {"RecordAfterSave": "after save", "RecordBeforeSave": "before save",
            "RecordBeforeDelete": "before delete"}.get(flow.start.get("triggerType", ""), flow.start.get("triggerType", ""))
    which = {"Create": "create", "Update": "update", "CreateAndUpdate": "create and update",
             "Delete": ""}.get(flow.start.get("recordTriggerType", ""), "")
    return f"{obj}, {when}" + (f" ({which})" if which else "")


def _shape(node: Node) -> str:
    label = _safe(node.label)
    if node.kind == "decisions":
        return f'{{"{label}"}}'
    if node.kind == "screens":
        return f'[/"Screen: {label}"/]'
    if node.kind == "recordLookups":
        if node.members:
            first, last = _safe(node.members[0]), _safe(node.members[-1])
            return f'[("{label}<br/>{first} … {last}")]'
        return f'[("{label}")]'
    if node.kind == "loops":
        return f'(["Loop: {label}"])'
    if node.kind == "subflows":
        return f'[["Subflow: {label}<br/>{_safe(node.obj)}"]]'
    if node.kind == "recordCreates":
        return f'["Create: {label}"]'
    if node.kind == "recordUpdates":
        return f'["Update: {label}"]'
    if node.kind == "recordDeletes":
        return f'["Delete: {label}"]'
    if node.kind == "customErrors":
        return f'[["Stop the save: {label}"]]'
    return f'["{label}"]'


def mermaid(flow: Flow) -> str:
    nodes, start_target = group_lookups(flow)
    lines = ["flowchart TD", f'  START(["Start: {_safe(trigger_text(flow))}"])']
    # declare the boxes in the order the Flow reaches them, so the drawing reads top to bottom
    order, queue = [], [start_target] if start_target else []
    while queue:
        name = queue.pop(0)
        if name in order or name not in nodes:
            continue
        order.append(name)
        queue.extend(target for target, _, _ in nodes[name].edges)
    order += [name for name in nodes if name not in order]
    nodes = {name: nodes[name] for name in order}
    for node in nodes.values():
        lines.append(f"  n_{node.name}{_shape(node)}")
    if start_target:
        lines.append(f"  START --> n_{start_target}")
    for node in nodes.values():
        for target, label, dashed in node.edges:
            if target not in nodes:
                raise ValueError(f"{flow.api_name}: {node.name} points to unknown element {target}")
            arrow = "-.->" if dashed else "-->"
            text = f'|"{_safe(label)}"|' if label else ""
            lines.append(f"  n_{node.name} {arrow}{text} n_{target}")
    return "\n".join(lines)


def _first_sentences(description: str) -> str:
    text = re.sub(r"^DD-005 Flow \d+(?: \([^)]*\))?(?: delete)?[:.]\s*", "", description).strip()
    return text[:1].upper() + text[1:] if text else ""


def _counts_text(flow: Flow) -> str:
    parts = [f"{n} {word if n != 1 else word[:-1]}" for word, n in flow.counts.items()]
    if flow.formulas:
        parts.append(f"{flow.formulas} formula" + ("s" if flow.formulas != 1 else ""))
    return ", ".join(parts)


def load_flows(flow_dir: Path = FLOW_DIR) -> list:
    flows = [parse_flow(p) for p in sorted(flow_dir.glob("DD_*.flow-meta.xml"))]
    return sorted(flows, key=lambda f: (int("".join(c for c in f.number if c.isdigit()) or 0), f.number, f.api_name))


# Written by hand: it joins the Flows into one story, which no single Flow file holds.
# tests/test_sf_tools.py checks that it names every DD_ Flow and no Flow that doesn't exist.
LIFE_OF_A_DEAL = """flowchart TD
  subgraph QR["Quote review"]
    q1(["AE creates or changes a quote or a quote line"])
    f3["DD_Quote_After_Save, DD_Quote_Line_After_Save,<br/>DD_Quote_Line_After_Delete<br/>rerun the routing on every change"]
    f1[["DD_Route_Quote<br/>sets Required Approvers, the reasons and any blocking rule<br/>from the thresholds in Custom Metadata"]]
    q2(["AE submits: Status = Needs Review"])
    f2{"DD_Quote_After_Save<br/>What happened?"}
    eExp[["Stop the save: quote expired (A-07)"]]
    qa["One Quote Approval per role, owned by the role's queue<br/>Quote = In Review"]
    f7[/"DD_Approval_Decide (screen)<br/>a queue member approves or rejects;<br/>business days are counted against the target (A-08)"/]
    f4{"DD_Quote_Approval_Decided<br/>All roles decided?"}
    qRej(["Quote = Rejected"])
    qApp(["Quote = Approved"])
    q1 --> f3 --> f1 --> q2 --> f2
    f2 -->|"Expired"| eExp
    f2 -->|"Submitted, no approver needed"| qApp
    f2 -->|"Submitted, approvers needed"| qa
    qa --> f7 --> f4
    f4 -->|"A role is still Pending"| f7
    f4 -->|"Any role rejected"| qRej
    f4 -->|"None Pending, none rejected"| qApp
    qApp -.->|"Approved quote changed (A-05):<br/>approvals Superseded, back to Draft"| q1
  end
  subgraph CB["Contract-to-booking check"]
    won(["Opportunity is set to Closed Won"])
    f6["DD_Opportunity_Closed_Won<br/>Booking Status = Checking, queue clock starts"]
    chk["Contract checker (Python, outside Salesforce)<br/>compares the signed contract with the quote;<br/>the result and a one-line reason are imported as a Contract Check"]
    f5{"DD_Contract_Check_Latest<br/>Outcome of the newest check?"}
    bRev["Booking Status = Review or Blocked<br/>(Booking queue list view: next owner Deal Desk)"]
    clr["A named person with the clearance permission,<br/>not the deal owner, clears it with a reason"]
    sb[/"DD_Send_Back (screen, Deal Desk or Finance)<br/>reason code + note; Booking Status = Sent Back;<br/>Task for the AE"/]
    fix(["AE fixes the contract or the opportunity;<br/>the check runs again"])
    bReady["Booking Status = Ready to Book<br/>(next owner Finance)"]
    gate{"DD_Book_Deal (screen, Finance): confirm the figures<br/>Validation rule DD_Booked_Needs_Passed_Check"}
    booked(["Booked<br/>DD_Opportunity_Booking_Stamp sets booking date and booked by"])
    refused[["Save refused"]]
    log[("DD_Booking_Status_Log<br/>one Booking Event per status change:<br/>who, when, reason code, ARR")]
    exp["booking_export.py at month end:<br/>Finance CSV + reconciliation"]
    won --> f6 --> chk --> f5
    f5 -->|"PASS"| bReady
    f5 -->|"REVIEW or BLOCK"| bRev
    bRev --> clr -->|"DD_Contract_Check_Latest runs again"| bReady
    bRev --> sb
    bReady --> sb
    sb --> fix --> chk
    bReady --> gate
    gate -->|"Ready to Book, check PASS or cleared, user has Book Deal"| booked
    gate -->|"Otherwise"| refused
    booked --> exp
    f5 -.-> log
    sb -.-> log
    booked -.-> log
  end
  qApp --> won"""


def render(flows: list) -> str:
    out = [
        "# Salesforce Flows (generated from source)",
        "",
        "Generated by `python tools/sf/flow_to_mermaid.py` from the Flow files in "
        "`salesforce/force-app/main/default/flows/`. Do not edit by hand.",
        "",
        "These are the same files that are deployed to the org, so each diagram shows the Flow as built. "
        "A test fails if this file is out of date. The written spec is in [sf_flow_spec.md](sf_flow_spec.md), "
        "and shot 09 below shows all of them active in the org.",
        "",
        "## Inventory",
        "",
        "| # | Flow | Starts on | Rules named | Elements |",
        "|---|---|---|---|---|",
    ]
    for flow in flows:
        rules = ", ".join(flow.rule_ids) if flow.rule_ids else "none"
        out.append(f"| {flow.number} | [`{flow.api_name}`](#{flow.api_name.lower()}) | {trigger_text(flow)} "
                   f"| {rules} | {_counts_text(flow)} |")
    total = sum(sum(f.counts.values()) for f in flows)
    out += ["", f"{len(flows)} Flows, {total} elements and {sum(f.formulas for f in flows)} formulas in total. "
                + ("All are stored with status Active." if all(f.status == "Active" for f in flows)
                   else "Not active in source: " + ", ".join(f.api_name for f in flows if f.status != "Active") + "."), ""]
    out += [
        "## Life of a deal",
        "",
        "How the twelve Flows fit together, from a new quote to a booked and exported deal. This one diagram is written by hand, "
        "because no single Flow file holds the whole story; a test checks that it names every Flow below. "
        "Nothing books automatically: a person approves, a person clears, and Finance books.",
        "",
        "```mermaid", LIFE_OF_A_DEAL, "```",
        "",
        "## Flows active in the org",
        "",
        "![Setup, Flows list: the eight DD Flows, all with the Active box ticked](sf_screenshots/09_flows_active.png)",
        "",
        "*Shot 09, taken when the MVP closed (DD-013), before DD-010 added four booking Flows (8 to 11). Setup → Flows in the Developer Edition org: the eight unmanaged `DD` Flows, all Active "
        "(seven autolaunched, one screen Flow). The two Managed-Installed rows below them ship with the org "
        "and are not part of this project.*",
        "",
    ]
    out += [
        "## How to read the diagrams",
        "",
        "- A rounded box is the start. A diamond is a decision, and each arrow out of it carries the outcome's name.",
        "- A cylinder is a record lookup. A slanted box is a screen shown to the user.",
        "- A box that starts with 'Stop the save' is a custom error: it cancels the save and shows a message.",
        "- A dotted arrow labelled Fault is the path taken when a save fails.",
        f"- A straight run of {MIN_GROUP} or more lookups on the same object is drawn as one cylinder that says "
        "how many lookups it holds and names the first and last. Nothing else is left out.",
        "- Formulas are not drawn: they are resources that the elements read, not steps.",
        "",
    ]
    for flow in flows:
        out += [f"## {flow.api_name}", "",
                f"**Flow {flow.number}: {flow.label}.** Starts on: {trigger_text(flow)}. {_counts_text(flow)}.", ""]
        summary = _first_sentences(flow.description)
        if summary:
            out += [summary, ""]
        named = {k: v for k, v in flow.formula_rules.items() if k != "other"}
        if named:
            by_rule = ", ".join(f"{rule} ({n})" for rule, n in sorted(
                named.items(), key=lambda kv: ("PQDANC".index(kv[0][0]), kv[0])))
            out += [f"Formulas named after a rule, with how many each rule has: {by_rule}. "
                    f"Other formulas: {flow.formula_rules.get('other', 0)}. Each rule's test is a formula that reads "
                    "its threshold from Custom Metadata, which is why the diagram has few decision diamonds.", ""]
        out += ["```mermaid", mermaid(flow), "```", ""]
    return "\n".join(out).rstrip() + "\n"


def main(argv: Optional[list] = None) -> int:
    parser = argparse.ArgumentParser(description="Write docs/sf_flows.md from the Flow source files")
    parser.add_argument("--flows", type=Path, default=FLOW_DIR)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--check", action="store_true", help="exit 1 if the file on disk is stale")
    args = parser.parse_args(argv)
    text = render(load_flows(args.flows))
    if args.check:
        if not args.out.exists() or args.out.read_text(encoding="utf-8") != text:
            print(f"STALE: {args.out} (run python tools/sf/flow_to_mermaid.py)")
            return 1
        print(f"OK: {args.out} is current")
        return 0
    args.out.write_text(text, encoding="utf-8")
    print(f"Wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
