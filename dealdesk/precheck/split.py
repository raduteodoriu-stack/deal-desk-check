"""DD-014 step 1: split contract.txt into pages and clauses.

The splitter only reads structure. It knows three kinds of line, all defined by
DD-006 (contracts/template/standard_v1.json and the clause heading format):

- a page marker ("--- Page x of y ---"),
- a clause heading ("8.1 Auto-renewal and notice [CL-REN-01]"),
- everything else, which belongs to the clause above it (or, before the first
  heading, to the front matter: title and preamble).

Page markers are dropped from clause bodies, so a clause keeps its text even if a
later layout lets it run over a page break. The page of a clause is the page its
heading is on.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from dealdesk.contracts.library import HEADING


def page_marker_regex(manifest: dict[str, Any]) -> re.Pattern[str]:
    """'--- Page {page} of {pages} ---' from the template manifest, as a regex."""
    fmt = manifest["layout"]["page_marker"]
    pattern = re.escape(fmt).replace(re.escape("{page}"), r"(?P<page>\d+)").replace(re.escape("{pages}"), r"(?P<pages>\d+)")
    return re.compile(rf"^{pattern}$")


@dataclass
class Block:
    """One clause (or the front matter) as found in the contract."""

    clause_id: str           # 'CL-PAY-01', or 'FRONT' for title + preamble
    number: str | None
    heading: str | None
    heading_line: str | None
    page: int | None         # page of the heading (first page for FRONT)
    line_no: int             # 1-based line of the heading in contract.txt
    lines: list[tuple[int, int | None, str]] = field(default_factory=list)  # (line_no, page, text)

    def _trimmed(self) -> list[tuple[int, int | None, str]]:
        rows = list(self.lines)
        while rows and not rows[0][2].strip():
            rows.pop(0)
        while rows and not rows[-1][2].strip():
            rows.pop()
        return rows

    @property
    def body(self) -> str:
        """Body text as written (line breaks kept), leading and trailing blank lines removed."""
        return "\n".join(t for _, _, t in self._trimmed())

    @property
    def body_pages(self) -> list[int | None]:
        """Page of each line of `body`, in order."""
        return [p for _, p, _ in self._trimmed()]

    @property
    def pages(self) -> list[int]:
        found = {p for _, p, t in self.lines if p is not None and t.strip()}
        if self.page is not None:
            found.add(self.page)
        return sorted(found)


@dataclass
class SplitContract:
    text: str
    head_lines: list[str]                    # non-blank lines before the first page marker
    markers: list[tuple[int, int, int]]      # (line_no, page, pages) in file order
    front: Block                             # title + preamble (page 1, before the first heading)
    clauses: list[Block]                     # in file order

    @property
    def pages_found(self) -> list[int]:
        return [p for _, p, _ in self.markers]

    @property
    def declared_counts(self) -> list[int]:
        return sorted({n for _, _, n in self.markers})


def split(text: str, manifest: dict[str, Any]) -> SplitContract:
    marker = page_marker_regex(manifest)
    head_lines: list[str] = []
    markers: list[tuple[int, int, int]] = []
    front = Block("FRONT", None, None, None, None, 0)
    clauses: list[Block] = []
    current: Block = front
    page: int | None = None
    for n, line in enumerate(text.split("\n"), start=1):
        m = marker.match(line)
        if m:
            page = int(m["page"])
            markers.append((n, page, int(m["pages"])))
            if front.page is None:
                front.page = page
            continue
        h = HEADING.match(line)
        if page is None and not h and not clauses:
            # before any page marker: the synthetic-sample line (a contract with no
            # markers at all still has its clauses read; the page check flags it)
            if line.strip():
                head_lines.append(line)
            continue
        if h:
            current = Block(h["clause_id"], h["number"], h["heading"], line, page, n)
            clauses.append(current)
            continue
        current.lines.append((n, page, line))
    return SplitContract(text, head_lines, markers, front, clauses)
