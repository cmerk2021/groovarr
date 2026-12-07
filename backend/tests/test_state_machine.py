import pytest

from app.core.state_machine import (
    CANCELLABLE,
    TRANSITIONS,
    InvalidTransition,
    ItemState,
    assert_transition,
    can_transition,
)

S = ItemState


def test_every_state_has_transition_rules():
    assert set(TRANSITIONS) == set(ItemState)


def test_happy_path():
    path = [S.PENDING, S.SEARCHING, S.MATCHING, S.DOWNLOADING, S.PROCESSING, S.COMPLETED]
    for a, b in zip(path[:-1], path[1:], strict=True):
        assert can_transition(a, b), f"{a}->{b}"


def test_already_in_library_shortcut():
    assert can_transition(S.PENDING, S.COMPLETED)


def test_approval_flow():
    assert can_transition(S.MATCHING, S.AWAITING_APPROVAL)
    assert can_transition(S.AWAITING_APPROVAL, S.MATCHING)  # user picked a candidate
    assert not can_transition(S.AWAITING_APPROVAL, S.COMPLETED)


def test_unavailable_watch_cycle():
    assert can_transition(S.MATCHING, S.UNAVAILABLE)
    assert can_transition(S.UNAVAILABLE, S.WATCHING)
    assert can_transition(S.WATCHING, S.SEARCHING)
    assert can_transition(S.MATCHING, S.WATCHING)


def test_failure_and_retry_paths():
    assert can_transition(S.DOWNLOADING, S.MATCHING)  # next candidate
    assert can_transition(S.PROCESSING, S.MATCHING)  # validation failed
    assert can_transition(S.FAILED, S.PENDING)  # retry button
    assert can_transition(S.COMPLETED, S.PENDING)  # re-download / upgrade


def test_service_outage_parks_instead_of_failing():
    assert can_transition(S.SEARCHING, S.PENDING)


@pytest.mark.parametrize(
    "a,b",
    [
        (S.COMPLETED, S.FAILED),
        (S.COMPLETED, S.CANCELLED),
        (S.PENDING, S.DOWNLOADING),
        (S.PENDING, S.PENDING),
        (S.CANCELLED, S.COMPLETED),
        (S.UNAVAILABLE, S.DOWNLOADING),
    ],
)
def test_illegal_transitions_rejected(a, b):
    assert not can_transition(a, b)
    with pytest.raises(InvalidTransition):
        assert_transition(a, b)


def test_unknown_state_strings():
    assert not can_transition("bogus", "pending")
    assert not can_transition("pending", "bogus")


def test_cancellable_excludes_terminal():
    assert S.COMPLETED not in CANCELLABLE
    assert S.DOWNLOADING in CANCELLABLE
    assert S.CANCELLED not in CANCELLABLE
