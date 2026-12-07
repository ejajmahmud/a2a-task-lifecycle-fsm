"""Core deterministic FSM for A2A Task lifecycle transitions."""
import copy
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, FrozenSet, List, Optional, Sequence, Union


class TaskState(str, Enum):
    SUBMITTED = "submitted"
    WORKING = "working"
    INPUT_REQUIRED = "input-required"
    AUTH_REQUIRED = "auth-required"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELED = "canceled"
    REJECTED = "rejected"


TERMINAL_STATES: FrozenSet[TaskState] = frozenset({
    TaskState.COMPLETED,
    TaskState.FAILED,
    TaskState.CANCELED,
    TaskState.REJECTED,
})

ALLOWED_TRANSITIONS: Dict[TaskState, FrozenSet[TaskState]] = {
    TaskState.SUBMITTED: frozenset({
        TaskState.WORKING,
        TaskState.INPUT_REQUIRED,
        TaskState.AUTH_REQUIRED,
        TaskState.COMPLETED,
        TaskState.FAILED,
        TaskState.CANCELED,
        TaskState.REJECTED,
    }),
    TaskState.WORKING: frozenset({
        TaskState.INPUT_REQUIRED,
        TaskState.AUTH_REQUIRED,
        TaskState.COMPLETED,
        TaskState.FAILED,
        TaskState.CANCELED,
    }),
    TaskState.INPUT_REQUIRED: frozenset({
        TaskState.WORKING,
        TaskState.COMPLETED,
        TaskState.FAILED,
        TaskState.CANCELED,
        TaskState.REJECTED,
    }),
    TaskState.AUTH_REQUIRED: frozenset({
        TaskState.WORKING,
        TaskState.FAILED,
        TaskState.CANCELED,
        TaskState.REJECTED,
    }),
    TaskState.COMPLETED: frozenset(),
    TaskState.FAILED: frozenset(),
    TaskState.CANCELED: frozenset(),
    TaskState.REJECTED: frozenset(),
}


class InvalidTransitionError(ValueError):
    """Raised when an A2A Task transition violates the deterministic FSM graph."""


class IdempotencyConflictError(ValueError):
    """Raised when an idempotency_key is reused with a different target state or message."""


@dataclass(frozen=True)
class TransitionRecord:
    sequence: int
    from_state: Optional[TaskState]
    to_state: TaskState
    timestamp: str
    message: Optional[str] = None
    idempotency_key: Optional[str] = None
    idempotent_replay: bool = False
    metadata: Dict[str, Any] = field(default_factory=dict)


def _coerce_state(state: Union[TaskState, str]) -> TaskState:
    if isinstance(state, TaskState):
        return state
    try:
        return TaskState(str(state))
    except ValueError as exc:
        raise InvalidTransitionError(f"Unknown A2A TaskState: {state!r}") from exc


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


class A2aTaskFsm:
    """Deterministic finite-state machine for a single A2A Task."""

    def __init__(
        self,
        task_id: str,
        context_id: str = "default",
        initial_state: Union[TaskState, str] = TaskState.SUBMITTED,
    ) -> None:
        if not task_id or not isinstance(task_id, str):
            raise ValueError("task_id must be a non-empty string")
        self.task_id = task_id
        self.context_id = context_id
        self._state = _coerce_state(initial_state)
        self._sequence = 0
        self._history: List[TransitionRecord] = [
            TransitionRecord(
                sequence=0,
                from_state=None,
                to_state=self._state,
                timestamp=_utc_now_iso(),
                message="Task initialized",
            )
        ]
        self._idempotency_index: Dict[str, TransitionRecord] = {}
        self._artifacts: List[Dict[str, Any]] = []

    @property
    def state(self) -> TaskState:
        return self._state

    @property
    def sequence(self) -> int:
        return self._sequence

    @property
    def is_terminal(self) -> bool:
        return self._state in TERMINAL_STATES

    @property
    def history(self) -> List[TransitionRecord]:
        return list(self._history)

    @property
    def artifacts(self) -> List[Dict[str, Any]]:
        return copy.deepcopy(self._artifacts)

    def allowed_next_states(self) -> FrozenSet[TaskState]:
        return ALLOWED_TRANSITIONS[self._state]

    def can_transition(self, target: Union[TaskState, str]) -> bool:
        tgt = _coerce_state(target)
        return tgt in ALLOWED_TRANSITIONS[self._state]

    def transition(
        self,
        target_state: Union[TaskState, str],
        *,
        idempotency_key: Optional[str] = None,
        expected_sequence: Optional[int] = None,
        message: Optional[str] = None,
        artifacts: Optional[Sequence[Dict[str, Any]]] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> TransitionRecord:
        """Execute a validated state transition with optional idempotency & sequence guard."""
        tgt = _coerce_state(target_state)

        if idempotency_key is not None and idempotency_key in self._idempotency_index:
            prior = self._idempotency_index[idempotency_key]
            if prior.to_state != tgt or (message is not None and prior.message != message):
                raise IdempotencyConflictError(
                    f"Idempotency key '{idempotency_key}' already bound to {prior.to_state.value}, cannot transition to {tgt.value}"
                )
            return TransitionRecord(
                sequence=prior.sequence,
                from_state=prior.from_state,
                to_state=prior.to_state,
                timestamp=prior.timestamp,
                message=prior.message,
                idempotency_key=prior.idempotency_key,
                idempotent_replay=True,
                metadata=dict(prior.metadata),
            )

        if expected_sequence is not None and expected_sequence != self._sequence:
            raise InvalidTransitionError(
                f"Sequence mismatch for task '{self.task_id}': expected {expected_sequence}, current is {self._sequence}"
            )

        if tgt not in ALLOWED_TRANSITIONS[self._state]:
            raise InvalidTransitionError(
                f"Illegal A2A Task transition '{self._state.value}' -> '{tgt.value}' for task '{self.task_id}'"
            )

        prev = self._state
        self._state = tgt
        self._sequence += 1
        if artifacts:
            for art in artifacts:
                self._artifacts.append(copy.deepcopy(art))

        rec = TransitionRecord(
            sequence=self._sequence,
            from_state=prev,
            to_state=tgt,
            timestamp=_utc_now_iso(),
            message=message,
            idempotency_key=idempotency_key,
            idempotent_replay=False,
            metadata=copy.deepcopy(metadata) if metadata else {},
        )
        self._history.append(rec)
        if idempotency_key is not None:
            self._idempotency_index[idempotency_key] = rec
        return rec

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.task_id,
            "contextId": self.context_id,
            "status": {
                "state": self._state.value,
                "sequence": self._sequence,
                "terminal": self.is_terminal,
                "timestamp": self._history[-1].timestamp,
                "message": self._history[-1].message,
            },
            "artifacts": self.artifacts,
            "history": [
                {
                    "sequence": h.sequence,
                    "from": h.from_state.value if h.from_state else None,
                    "to": h.to_state.value,
                    "timestamp": h.timestamp,
                    "message": h.message,
                    "idempotencyKey": h.idempotency_key,
                    "metadata": h.metadata,
                }
                for h in self._history
            ],
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "A2aTaskFsm":
        hist = data.get("history", [])
        init_state = hist[0]["to"] if hist else data["status"]["state"]
        fsm = cls(task_id=data["id"], context_id=data.get("contextId", "default"), initial_state=init_state)
        if hist:
            fsm._history = [
                TransitionRecord(
                    sequence=int(h["sequence"]),
                    from_state=_coerce_state(h["from"]) if h.get("from") else None,
                    to_state=_coerce_state(h["to"]),
                    timestamp=str(h["timestamp"]),
                    message=h.get("message"),
                    idempotency_key=h.get("idempotencyKey"),
                    metadata=dict(h.get("metadata") or {}),
                )
                for h in hist
            ]
            fsm._state = fsm._history[-1].to_state
            fsm._sequence = fsm._history[-1].sequence
            for rec in fsm._history:
                if rec.idempotency_key is not None:
                    fsm._idempotency_index[rec.idempotency_key] = rec
        fsm._artifacts = copy.deepcopy(data.get("artifacts", []))
        return fsm


class TaskRegistry:
    """In-memory registry of concurrent A2A Task FSM instances."""

    def __init__(self) -> None:
        self._tasks: Dict[str, A2aTaskFsm] = {}

    def create_task(self, task_id: str, context_id: str = "default") -> A2aTaskFsm:
        if task_id in self._tasks:
            raise ValueError(f"Task '{task_id}' already exists")
        fsm = A2aTaskFsm(task_id=task_id, context_id=context_id)
        self._tasks[task_id] = fsm
        return fsm

    def get(self, task_id: str) -> A2aTaskFsm:
        if task_id not in self._tasks:
            raise KeyError(f"Unknown task '{task_id}'")
        return self._tasks[task_id]

    def transition(self, task_id: str, target_state: Union[TaskState, str], **kwargs: Any) -> TransitionRecord:
        return self.get(task_id).transition(target_state, **kwargs)

    def summary(self) -> Dict[str, int]:
        counts: Dict[str, int] = {}
        for fsm in self._tasks.values():
            key = fsm.state.value
            counts[key] = counts.get(key, 0) + 1
        return counts
