"""DD-008 normalisers: names, VAT IDs, dates, money (DEC-22 decision 5).

Python's standard library only: `unicodedata` for accents, `difflib` for name
similarity. Money is always Decimal, never float.
"""
from __future__ import annotations

import datetime as dt
import difflib
import re
import unicodedata
from decimal import Decimal
from typing import Any, Iterable

_PUNCT = re.compile(r"[^\w\s]", re.UNICODE)
_SPACES = re.compile(r"\s+")
_VAT_STRIP = re.compile(r"[\s.\-]")


def _plain(text: str) -> str:
    """Lowercase, no accents, punctuation removed, single spaces."""
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = _PUNCT.sub(" ", text.casefold())
    return _SPACES.sub(" ", text).strip()


def suffix_tokens(suffixes: Iterable[str]) -> list[str]:
    """'S.L.U.' -> 'slu', 'S.A.R.L.' -> 'sarl'; longest first so 'slu' wins over 'sl'."""
    toks = {_plain(s).replace(" ", "") for s in suffixes}
    return sorted((t for t in toks if t), key=len, reverse=True)


def normalise_name(name: str, suffixes: Iterable[str]) -> str:
    """Case, accents, punctuation, spaces and a trailing legal-form suffix removed.

    Dotted suffixes are matched with their dots taken out ('S. L.' and 'S.L.' both become
    'sl'), so the suffix list in the rules JSON is the only list used.
    """
    plain = _plain(name)
    toks = suffix_tokens(suffixes)
    words = plain.split(" ")
    # a suffix may have been split by its dots: 's l u' -> try joining the last 1-4 words
    for n in range(min(4, len(words) - 1), 0, -1):
        tail = "".join(words[-n:])
        if tail in toks:
            words = words[:-n]
            break
    return " ".join(words).strip()


def name_similarity(a: str, b: str) -> Decimal:
    """difflib ratio on already-normalised names, rounded to 2 places for the finding."""
    return Decimal(str(round(difflib.SequenceMatcher(None, a, b).ratio(), 2)))


def normalise_vat(vat: str) -> str:
    """Remove spaces, dots and dashes; uppercase (the country prefix included)."""
    return _VAT_STRIP.sub("", vat).upper()


def to_date(value: Any) -> dt.date | None:
    if value is None or value == "":
        return None
    if isinstance(value, dt.date):
        return value
    return dt.date.fromisoformat(str(value))


def to_money(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    return Decimal(str(value)).quantize(Decimal("0.01"))


def to_decimal(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    return Decimal(str(value))


def money_str(value: Decimal | None) -> str:
    return "" if value is None else f"{value.quantize(Decimal('0.01'))}"


def quarter(d: dt.date) -> tuple[int, int]:
    """Calendar quarter (DEC-22 decision 6: MoP Cloud's fiscal year = calendar year)."""
    return d.year, (d.month - 1) // 3 + 1


_UNITS = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
          "sixteen seventeen eighteen nineteen").split()
_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}


def words_to_int(text: str) -> int | None:
    """English number words 0-999 ('forty-five', 'one hundred and twenty') -> int; anything else -> None."""
    words = [w for w in text.lower().replace("-", " ").split() if w != "and"]
    if not words:
        return None
    total, current = 0, 0
    for w in words:
        if w in _UNITS:
            current += _UNITS.index(w)
        elif w in _TENS:
            current += _TENS[w]
        elif w == "hundred" and 0 < current < 10:
            current *= 100
        else:
            return None
    total += current
    return total if total < 1000 else None
