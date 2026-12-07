"""CLI for A2A Task Lifecycle FSM."""
import argparse
import json
from typing import List, Optional
from .core import A2aTaskFsm, IdempotencyConflictError, InvalidTransitionError

_DEMO_STEPS = [
    {"to": "working", "key": "step-1", "message": "Started document synthesis"},
    {"to": "input-required", "key": "step-2", "message": "Awaiting user confirmation"},
    {"to": "working", "key": "step-3", "message": "User confirmed parameters"},
    {"to": "completed", "key": "step-4", "message": "Finished successfully"},
]


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Simulate and validate A2A Task lifecycle transitions")
    parser.add_argument("--task-id", default="task-demo-01", help="Task identifier")
    parser.add_argument("--steps", help="Path to JSON array of transition step objects")
    args = parser.parse_args(argv)

    if args.steps:
        with open(args.steps, "r", encoding="utf-8") as fh:
            steps = json.load(fh)
    else:
        steps = _DEMO_STEPS

    fsm = A2aTaskFsm(task_id=args.task_id)
    try:
        for step in steps:
            fsm.transition(
                step["to"],
                idempotency_key=step.get("key"),
                message=step.get("message"),
                artifacts=step.get("artifacts"),
            )
    except (InvalidTransitionError, IdempotencyConflictError, KeyError, ValueError) as exc:
        print(json.dumps({"valid": False, "error": str(exc), "task": fsm.to_dict()}, indent=2))
        return 1

    print(json.dumps({"valid": True, "task": fsm.to_dict()}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
