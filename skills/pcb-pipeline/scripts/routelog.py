"""Read Freerouting's log: the unrouted count after each pass, and whether it has stopped
improving. Plain Python; route.py and check_route.py use it.

  2.1.0  ... Auto-router pass #12 on board '...' was completed in ... (7 unrouted), ...
  2.6    ... Auto-routing pass #12 on board '...' was completed in ... (7 unrouted and 0 violations).
"""

import re

PASS = re.compile(r"Auto-rout\w* pass #(\d+)\b.*?\((\d+) unrouted")


def parse_passes(text: str) -> list:
    """Unrouted count after each pass, in log order (2.6 restarts the numbering per strategy)."""
    return [int(m.group(2)) for m in PASS.finditer(text)]


def stalled(counts: list, patience: int) -> bool:
    """True when the best count has not improved over the last `patience` passes."""
    if patience <= 0 or len(counts) <= patience:
        return False
    return min(counts[-patience:]) >= min(counts[:-patience])


def best_unrouted(text: str, last: bool = False):
    """Fewest (or, with last=True, the final) unrouted count the log reports; None if no pass ran."""
    counts = parse_passes(text)
    if not counts:
        return None
    return counts[-1] if last else min(counts)
