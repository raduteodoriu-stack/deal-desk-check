"""DD-007 redaction (DEC-21 decision 4): known names out before sending, back in after.

Known values come from files the pipeline already holds, never from the model:
- account.json: customer legal name, VAT ID, billing contact name and email
- precheck_report.json, CL-SIG-01 slots: both signatory names
Any other email address in the text is replaced too ([EMAIL_n]). Names the files
don't know (a third party named inside a clause) still go through; that limit is
written in the card.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # pragma: no cover
    from .clauses import ClauseTask

NUMBERED = {"PERSON", "EMAIL"}
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


@dataclass
class Redactor:
    pairs: list[tuple[str, str]] = field(default_factory=list)   # (real, placeholder)

    @classmethod
    def for_task(cls, task: "ClauseTask") -> "Redactor":
        r = cls()
        for real, label in task.known_names:
            r.add(real, label)
        return r

    def add(self, real: str | None, label: str) -> None:
        if not real or any(real == p[0] for p in self.pairs):
            return
        if label in NUMBERED:
            n = 1 + sum(1 for p in self.pairs if p[1].startswith(f"[{label}_"))
            placeholder = f"[{label}_{n}]"
        else:
            placeholder = f"[{label}]"
        self.pairs.append((real, placeholder))

    def redact(self, text: str) -> str:
        for real, placeholder in sorted(self.pairs, key=lambda p: -len(p[0])):
            text = text.replace(real, placeholder)
        for email in EMAIL.findall(text):
            self.add(email, "EMAIL")
            text = text.replace(email, dict(self.pairs)[email])
        return text

    def restore(self, text: str) -> str:
        for real, placeholder in sorted(self.pairs, key=lambda p: -len(p[1])):
            text = text.replace(placeholder, real)
        return text

    def restore_value(self, value: Any) -> Any:
        if isinstance(value, str):
            return self.restore(value)
        if isinstance(value, list):
            return [self.restore_value(v) for v in value]
        return value

    def redact_task(self, task: "ClauseTask") -> "ClauseTask":
        return replace(task,
                       text=self.redact(task.text),
                       diff=[[op, self.redact(words)] for op, words in task.diff],
                       known_names=[])
