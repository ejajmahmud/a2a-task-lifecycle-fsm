"""A2A Task Lifecycle FSM: deterministic state machine, idempotency, and task registry."""
from .core import (
    A2aTaskFsm,
    IdempotencyConflictError,
    InvalidTransitionError,
    TaskRegistry,
    TaskState,
    TransitionRecord,
)

__version__ = "0.1.0"
__all__ = [
    "A2aTaskFsm",
    "IdempotencyConflictError",
    "InvalidTransitionError",
    "TaskRegistry",
    "TaskState",
    "TransitionRecord",
]
