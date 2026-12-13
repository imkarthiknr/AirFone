"""Turn the catalogue's benefit strings ("2GB/day", "100 min", "300 total") into numbers.

Plans and bills keep benefits as display text (bills snapshot it), so the usage meter, plan
comparison and recommendations all read allowances through this one parser.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.models import UsageKind

MB_PER_GB = 1024


@dataclass(frozen=True)
class Allowance:
    """limit None means unlimited; 0 means not included in the pack."""

    limit: int | None
    per_day: bool = False

    @property
    def unlimited(self) -> bool:
        return self.limit is None

    @property
    def included(self) -> bool:
        return self.limit != 0

    def per_day_equivalent(self, validity_days: int) -> float | None:
        """Average allowance per day of the pack (None when unlimited)."""
        if self.limit is None:
            return None
        if self.per_day:
            return float(self.limit)
        return self.limit / max(validity_days, 1)

    def pack_total(self, validity_days: int) -> int | None:
        if self.limit is None:
            return None
        return self.limit * validity_days if self.per_day else self.limit


NOT_INCLUDED = Allowance(0)
UNLIMITED = Allowance(None)

_DATA = re.compile(r"^\s*([\d.]+)\s*(GB|MB)\s*(/day|/month|total)?\s*$", re.IGNORECASE)
_COUNT = re.compile(r"^\s*(\d+)\s*(min|/day|total)?\s*$", re.IGNORECASE)


def parse_data(text: str | None) -> Allowance:
    if not text:
        return NOT_INCLUDED
    if text.strip().lower() == "unlimited":
        return UNLIMITED
    m = _DATA.match(text)
    if not m:
        raise ValueError(f"Unrecognised data allowance: {text!r}")
    amount, unit, period = float(m.group(1)), m.group(2).upper(), (m.group(3) or "").lower()
    mb = round(amount * MB_PER_GB) if unit == "GB" else round(amount)
    return Allowance(mb, per_day=period == "/day")


def parse_count(text: str | None) -> Allowance:
    """Calls (minutes) or SMS: "Unlimited", "100 min", "100/day", "300 total"."""
    if not text:
        return NOT_INCLUDED
    if text.strip().lower() == "unlimited":
        return UNLIMITED
    m = _COUNT.match(text)
    if not m:
        raise ValueError(f"Unrecognised allowance: {text!r}")
    return Allowance(int(m.group(1)), per_day=(m.group(2) or "").lower() == "/day")


def allowances(data: str | None, calls: str | None, sms: str | None) -> dict[UsageKind, Allowance]:
    return {
        UsageKind.DATA: parse_data(data),
        UsageKind.CALLS: parse_count(calls),
        UsageKind.SMS: parse_count(sms),
    }


_BENEFIT_PARTS = {
    UsageKind.DATA: re.compile(r"(?:^|, )([^,]+?) data"),
    UsageKind.CALLS: re.compile(r"(?:^|, )([^,]+?) calls"),
    UsageKind.SMS: re.compile(r"(?:^|, )([^,]+?) SMS"),
}


def from_benefits(benefits: str) -> dict[UsageKind, Allowance]:
    """Read allowances back from a bill's snapshot, e.g. "2GB/day data, Unlimited calls"."""
    found = {}
    for kind, pattern in _BENEFIT_PARTS.items():
        m = pattern.search(benefits)
        found[kind] = m.group(1).strip() if m else None
    return allowances(found[UsageKind.DATA], found[UsageKind.CALLS], found[UsageKind.SMS])
