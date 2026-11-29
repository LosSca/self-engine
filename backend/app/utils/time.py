"""UTC clock helpers.

`datetime.utcnow()` is deprecated since Python 3.12 and warns on every call;
the persisted format must stay naive UTC ISO strings, so this returns the same
value without the deprecation path.
"""

from datetime import datetime, timezone


def utcnow() -> datetime:
    """Current UTC time as a naive datetime (the on-disk format since 0.1)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)
