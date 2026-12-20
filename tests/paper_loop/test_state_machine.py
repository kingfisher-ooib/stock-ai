import itertools

import pytest

from stock_ai.paper_loop.state_machine import (
    PaperState,
    StateTransitionError,
    TransitionEvent,
    transition,
)


ALLOWED_EDGES = [
    (PaperState.INITIAL, TransitionEvent.DATA_BLOCKED, PaperState.BLOCKED_DATA),
    (PaperState.INITIAL, TransitionEvent.NO_CANDIDATE, PaperState.NO_TRADE),
    (PaperState.INITIAL, TransitionEvent.ORDER_INTENT, PaperState.PENDING_OPEN),
    (
        PaperState.PENDING_OPEN,
        TransitionEvent.MODEL_FILLED,
        PaperState.POSITION_OPEN,
    ),
    (
        PaperState.PENDING_OPEN,
        TransitionEvent.CANCELLED_GAP,
        PaperState.CANCELLED_GAP,
    ),
    (
        PaperState.PENDING_OPEN,
        TransitionEvent.CANCELLED_SIZE,
        PaperState.CANCELLED_SIZE,
    ),
    (
        PaperState.PENDING_OPEN,
        TransitionEvent.CANCELLED_EVENT,
        PaperState.CANCELLED_EVENT,
    ),
    (
        PaperState.POSITION_OPEN,
        TransitionEvent.EXIT_INTENT,
        PaperState.PENDING_EXIT,
    ),
    (
        PaperState.POSITION_OPEN,
        TransitionEvent.POSITION_EVENT_BLOCKED,
        PaperState.POSITION_EVENT_BLOCKED,
    ),
    (
        PaperState.PENDING_EXIT,
        TransitionEvent.MODEL_CLOSED,
        PaperState.CLOSED,
    ),
    (
        PaperState.PENDING_EXIT,
        TransitionEvent.TRADING_HALT,
        PaperState.PENDING_EXIT,
    ),
    (
        PaperState.PENDING_EXIT,
        TransitionEvent.POSITION_EVENT_BLOCKED,
        PaperState.POSITION_EVENT_BLOCKED,
    ),
]

TERMINAL_STATES = [
    PaperState.BLOCKED_DATA,
    PaperState.NO_TRADE,
    PaperState.CANCELLED_GAP,
    PaperState.CANCELLED_SIZE,
    PaperState.CANCELLED_EVENT,
    PaperState.CLOSED,
]


@pytest.mark.parametrize(("current", "event", "expected"), ALLOWED_EDGES)
def test_every_registered_non_resolution_edge(
    current: PaperState, event: TransitionEvent, expected: PaperState
) -> None:
    assert transition(current, event) is expected


@pytest.mark.parametrize(
    ("target", "expected"),
    [
        (PaperState.POSITION_OPEN, PaperState.POSITION_OPEN),
        (PaperState.PENDING_EXIT, PaperState.PENDING_EXIT),
    ],
)
def test_both_resolution_targets(target: PaperState, expected: PaperState) -> None:
    assert (
        transition(
            PaperState.POSITION_EVENT_BLOCKED,
            TransitionEvent.RESOLUTION,
            target,
        )
        is expected
    )


@pytest.mark.parametrize(
    ("state", "event"),
    list(itertools.product(TERMINAL_STATES, list(TransitionEvent))),
)
def test_every_terminal_state_rejects_every_event(
    state: PaperState, event: TransitionEvent
) -> None:
    if state is PaperState.CLOSED and event is TransitionEvent.ORDER_INTENT:
        assert transition(state, event) is PaperState.PENDING_OPEN
    else:
        with pytest.raises(StateTransitionError, match="terminal state"):
            transition(state, event)


@pytest.mark.parametrize(
    ("state", "event"),
    [
        (PaperState.INITIAL, TransitionEvent.MODEL_FILLED),
        (PaperState.PENDING_OPEN, TransitionEvent.EXIT_INTENT),
        (PaperState.POSITION_OPEN, TransitionEvent.MODEL_CLOSED),
        (PaperState.PENDING_EXIT, TransitionEvent.ORDER_INTENT),
        (PaperState.POSITION_EVENT_BLOCKED, TransitionEvent.MODEL_CLOSED),
    ],
)
def test_representative_undefined_edges_are_rejected(
    state: PaperState, event: TransitionEvent
) -> None:
    with pytest.raises(StateTransitionError, match="undefined transition"):
        transition(state, event)


@pytest.mark.parametrize("state", ["INITIAL", True, None, 0])
def test_does_not_coerce_invalid_state_types(state: object) -> None:
    with pytest.raises(StateTransitionError, match="current_state must be"):
        transition(state, TransitionEvent.ORDER_INTENT)  # type: ignore[arg-type]


@pytest.mark.parametrize("event", ["ORDER_INTENT", True, None, 0])
def test_does_not_coerce_invalid_event_types(event: object) -> None:
    with pytest.raises(StateTransitionError, match="event must be"):
        transition(PaperState.INITIAL, event)  # type: ignore[arg-type]


@pytest.mark.parametrize("target", ["POSITION_OPEN", True, 0])
def test_does_not_coerce_invalid_resolution_target_types(target: object) -> None:
    with pytest.raises(StateTransitionError, match="resolution_target must be"):
        transition(
            PaperState.POSITION_EVENT_BLOCKED,
            TransitionEvent.RESOLUTION,
            target,  # type: ignore[arg-type]
        )


@pytest.mark.parametrize(
    "target",
    [None, PaperState.INITIAL, PaperState.CLOSED, PaperState.POSITION_EVENT_BLOCKED],
)
def test_resolution_rejects_missing_or_forbidden_state_target(
    target: PaperState | None,
) -> None:
    with pytest.raises(StateTransitionError, match="RESOLUTION target"):
        transition(
            PaperState.POSITION_EVENT_BLOCKED,
            TransitionEvent.RESOLUTION,
            target,
        )


def test_resolution_is_only_valid_from_blocked_position() -> None:
    with pytest.raises(StateTransitionError, match="requires POSITION_EVENT_BLOCKED"):
        transition(
            PaperState.POSITION_OPEN,
            TransitionEvent.RESOLUTION,
            PaperState.POSITION_OPEN,
        )


def test_resolution_target_is_rejected_for_other_events() -> None:
    with pytest.raises(StateTransitionError, match="only valid for RESOLUTION"):
        transition(
            PaperState.INITIAL,
            TransitionEvent.ORDER_INTENT,
            PaperState.PENDING_OPEN,
        )
