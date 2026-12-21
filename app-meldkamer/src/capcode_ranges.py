"""What a capcode's number says by itself, for the ones that aren't in the Capcodes table.

- The FLEX group codes: temporary addresses the network gives a group call, for any discipline. They are
  part of the protocol (multimon-ng: FLEX_GROUP_ADDR_MIN and _MAX).
- The number ranges per discipline and region: the capcode_ranges table, sent in by ArnoS57 (issue #327).
  Of the 4,433 capcodes in the Bommel list inside them (December 2026) 96% have this discipline, and
  practically all this region. Most others have a more precise discipline there, so the table goes first.
"""

from . import lookups

GROUP_FIRST, GROUP_LAST = 2029568, 2029583


def group_number(capcode: str) -> int | None:
    """1 to 16 for a group code (7 digits), None for any other capcode."""
    if capcode.isascii() and capcode.isdigit() and GROUP_FIRST <= int(capcode) <= GROUP_LAST:
        return int(capcode) - GROUP_FIRST + 1
    return None


def details(capcode: str, row: dict | None) -> dict | None:
    """What is known of a capcode: its row in the table, or what its number says; None for nothing."""
    empty = {"capcode": capcode, "discipline": "", "region": "", "location": "", "description": "", "remark": ""}
    if number := group_number(capcode):
        # Any discipline can use it, so what a list says of that is wrong
        return {**empty, "description": (row or {}).get("description") or f"Groepscode {number}"}
    if row:
        return row
    ranges = lookups.get("capcode_ranges")
    for length in range(len(capcode), 0, -1):
        if found := ranges.get(capcode[:length]):
            return {**empty, "discipline": found[0], "region": found[1]}
    return None
