"""Pure finite-state transition rules for the after-close paper loop."""

from __future__ import annotations

from enum import Enum


class PaperState(str, Enum):
    INITIAL = "INITIAL"
    BLOCKED_DATA = "BLOCKED_DATA"
    NO_TRADE = "NO_TRADE"
    PENDING_OPEN = "PENDING_OPEN"
    CANCELLED_GAP = "CANCELLED_GAP"
    CANCELLED_SIZE = "CANCELLED_SIZE"
    CANCELLED_EVENT = "CANCELLED_EVENT"
    POSITION_OPEN = "POSITION_OPEN"
    PENDING_EXIT = "PENDING_EXIT"
    POSITION_EVENT_BLOCKED = "POSITION_EVENT_BLOCKED"
    CLOSED = "CLOSED"


class TransitionEvent(str, Enum):
    DATA_BLOCKED = "DATA_BLOCKED"
    NO_CANDIDATE = "NO_CANDIDATE"
    ORDER_INTENT = "ORDER_INTENT"
    MODEL_FILLED = "MODEL_FILLED"
    CANCELLED_GAP = "CANCELLED_GAP"
    CANCELLED_SIZE = "CANCELLED_SIZE"
    CANCELLED_EVENT = "CANCELLED_EVENT"
    EXIT_INTENT = "EXIT_INTENT"
    POSITION_EVENT_BLOCKED = "POSITION_EVENT_BLOCKED"
    TRADING_HALT = "TRADING_HALT"
    MODEL_CLOSED = "MODEL_CLOSED"
    RESOLUTION = "RESOLUTION"


class StateTransitionError(ValueError):
    """Raised when an event is not defined for the current state."""


_TERMINAL_STATES = frozenset(
    {
        PaperState.BLOCKED_DATA,
        PaperState.NO_TRADE,
        PaperState.CANCELLED_GAP,
        PaperState.CANCELLED_SIZE,
        PaperState.CANCELLED_EVENT,
        PaperState.CLOSED,
    }
)

_TRANSITIONS = {
    (PaperState.INITIAL, TransitionEvent.DATA_BLOCKED): PaperState.BLOCKED_DATA,
    (PaperState.INITIAL, TransitionEvent.NO_CANDIDATE): PaperState.NO_TRADE,
    (PaperState.INITIAL, TransitionEvent.ORDER_INTENT): PaperState.PENDING_OPEN,
    (PaperState.PENDING_OPEN, TransitionEvent.MODEL_FILLED): PaperState.POSITION_OPEN,
    (PaperState.PENDING_OPEN, TransitionEvent.CANCELLED_GAP): PaperState.CANCELLED_GAP,
    (PaperState.PENDING_OPEN, TransitionEvent.CANCELLED_SIZE): PaperState.CANCELLED_SIZE,
    (PaperState.PENDING_OPEN, TransitionEvent.CANCELLED_EVENT): PaperState.CANCELLED_EVENT,
    (PaperState.POSITION_OPEN, TransitionEvent.EXIT_INTENT): PaperState.PENDING_EXIT,
    (
        PaperState.POSITION_OPEN,
        TransitionEvent.POSITION_EVENT_BLOCKED,
    ): PaperState.POSITION_EVENT_BLOCKED,
    (PaperState.PENDING_EXIT, TransitionEvent.MODEL_CLOSED): PaperState.CLOSED,
    (PaperState.CLOSED, TransitionEvent.ORDER_INTENT): PaperState.PENDING_OPEN,
    (PaperState.PENDING_EXIT, TransitionEvent.TRADING_HALT): PaperState.PENDING_EXIT,
    (
        PaperState.PENDING_EXIT,
        TransitionEvent.POSITION_EVENT_BLOCKED,
    ): PaperState.POSITION_EVENT_BLOCKED,
}


def transition(
    current_state: PaperState,
    event: TransitionEvent,
    resolution_target: PaperState | None = None,
) -> PaperState:
    """Apply exactly one registered transition without changing external state."""
    if not isinstance(current_state, PaperState):
        raise StateTransitionError("current_state must be a PaperState")
    if not isinstance(event, TransitionEvent):
        raise StateTransitionError("event must be a TransitionEvent")
    if resolution_target is not None and not isinstance(resolution_target, PaperState):
        raise StateTransitionError("resolution_target must be a PaperState or None")
    if current_state in _TERMINAL_STATES and not (
        current_state is PaperState.CLOSED and event is TransitionEvent.ORDER_INTENT
    ):
        raise StateTransitionError(f"terminal state cannot transition: {current_state.value}")

    if event is TransitionEvent.RESOLUTION:
        if current_state is not PaperState.POSITION_EVENT_BLOCKED:
            raise StateTransitionError("RESOLUTION requires POSITION_EVENT_BLOCKED")
        if resolution_target not in (PaperState.POSITION_OPEN, PaperState.PENDING_EXIT):
            raise StateTransitionError(
                "RESOLUTION target must be POSITION_OPEN or PENDING_EXIT"
            )
        return resolution_target

    if resolution_target is not None:
        raise StateTransitionError("resolution_target is only valid for RESOLUTION")

    try:
        return _TRANSITIONS[(current_state, event)]
    except KeyError as exc:
        raise StateTransitionError(
            f"undefined transition: {current_state.value} + {event.value}"
        ) from exc
