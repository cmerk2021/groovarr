"""The single source of truth for queue item states and their legal transitions.

Every state change in the application goes through :func:`assert_transition`
(via ``app.services.queue.transition``) so illegal moves are impossible and
each move is written to the item history timeline.
"""

from __future__ import annotations

from enum import StrEnum


class ItemState(StrEnum):
    PENDING = "pending"
    SEARCHING = "searching"
    MATCHING = "matching"
    AWAITING_APPROVAL = "awaiting_approval"
    DOWNLOADING = "downloading"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"
    UNAVAILABLE = "unavailable"
    WATCHING = "watching"
    CANCELLED = "cancelled"


class LibraryStatus(StrEnum):
    PRESENT = "present"
    MISSING = "missing"


S = ItemState

TRANSITIONS: dict[ItemState, frozenset[ItemState]] = {
    # PENDING -> COMPLETED: already in library. PENDING -> PENDING is not allowed.
    S.PENDING: frozenset({S.SEARCHING, S.COMPLETED, S.CANCELLED, S.FAILED}),
    # SEARCHING -> PENDING: service went away; the item is parked, not failed.
    S.SEARCHING: frozenset({S.MATCHING, S.PENDING, S.WATCHING, S.FAILED, S.CANCELLED}),
    # MATCHING holds a selected candidate until a download slot is free.
    S.MATCHING: frozenset(
        {S.DOWNLOADING, S.AWAITING_APPROVAL, S.UNAVAILABLE, S.WATCHING, S.PENDING, S.FAILED, S.CANCELLED}
    ),
    # AWAITING_APPROVAL -> MATCHING: user picked a candidate; it waits for a download slot.
    S.AWAITING_APPROVAL: frozenset({S.MATCHING, S.UNAVAILABLE, S.PENDING, S.CANCELLED, S.WATCHING}),
    # DOWNLOADING -> MATCHING: transfer failed, try the next candidate.
    S.DOWNLOADING: frozenset({S.PROCESSING, S.MATCHING, S.PENDING, S.FAILED, S.CANCELLED}),
    # PROCESSING -> MATCHING: post-download validation failed, next candidate.
    S.PROCESSING: frozenset({S.COMPLETED, S.FAILED, S.MATCHING, S.PENDING, S.CANCELLED}),
    # COMPLETED -> PENDING: user-initiated re-download / upgrade.
    S.COMPLETED: frozenset({S.PENDING}),
    S.FAILED: frozenset({S.PENDING, S.CANCELLED, S.WATCHING}),
    S.UNAVAILABLE: frozenset({S.WATCHING, S.PENDING, S.CANCELLED}),
    S.WATCHING: frozenset({S.SEARCHING, S.PENDING, S.UNAVAILABLE, S.CANCELLED, S.COMPLETED}),
    S.CANCELLED: frozenset({S.PENDING}),
}

TERMINAL_STATES: frozenset[ItemState] = frozenset({S.COMPLETED, S.FAILED, S.UNAVAILABLE, S.CANCELLED})
ACTIVE_STATES: frozenset[ItemState] = frozenset(
    {S.PENDING, S.SEARCHING, S.MATCHING, S.DOWNLOADING, S.PROCESSING}
)
# States the user can cancel from.
CANCELLABLE: frozenset[ItemState] = frozenset(
    {s for s, targets in TRANSITIONS.items() if S.CANCELLED in targets}
)
# States in which the "Retry" action is offered.
RETRYABLE: frozenset[ItemState] = frozenset({S.FAILED, S.UNAVAILABLE, S.CANCELLED, S.WATCHING})


class InvalidTransition(ValueError):
    def __init__(self, current: ItemState | str, target: ItemState | str) -> None:
        super().__init__(f"illegal state transition {current} -> {target}")
        self.current = current
        self.target = target


def can_transition(current: ItemState | str, target: ItemState | str) -> bool:
    try:
        cur = ItemState(current)
        tgt = ItemState(target)
    except ValueError:
        return False
    return tgt in TRANSITIONS[cur]


def assert_transition(current: ItemState | str, target: ItemState | str) -> ItemState:
    if not can_transition(current, target):
        raise InvalidTransition(current, target)
    return ItemState(target)
