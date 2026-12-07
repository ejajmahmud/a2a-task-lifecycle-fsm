import contextlib
import io
import json
import os
import tempfile
import unittest
from a2a_task_lifecycle_fsm import (
    A2aTaskFsm,
    IdempotencyConflictError,
    InvalidTransitionError,
    TaskRegistry,
    TaskState,
)
from a2a_task_lifecycle_fsm.cli import main


class TestA2aTaskLifecycleFsm(unittest.TestCase):
    def test_valid_hitl_and_completion_flow(self):
        fsm = A2aTaskFsm("t-1", context_id="ctx-1")
        self.assertEqual(fsm.state, TaskState.SUBMITTED)
        fsm.transition(TaskState.WORKING, message="Running")
        fsm.transition(TaskState.INPUT_REQUIRED, message="Clarify date")
        fsm.transition(TaskState.WORKING, message="Resumed")
        rec = fsm.transition(TaskState.COMPLETED, artifacts=[{"name": "out.json"}])
        self.assertEqual(fsm.state, TaskState.COMPLETED)
        self.assertTrue(fsm.is_terminal)
        self.assertEqual(rec.sequence, 4)
        self.assertEqual(len(fsm.artifacts), 1)

    def test_auth_required_and_rejection_flow(self):
        fsm = A2aTaskFsm("t-auth")
        fsm.transition("auth-required", message="OAuth consent needed")
        fsm.transition("rejected", message="User denied consent")
        self.assertEqual(fsm.state, TaskState.REJECTED)
        self.assertTrue(fsm.is_terminal)

    def test_blocks_illegal_and_terminal_transitions(self):
        fsm = A2aTaskFsm("t-2")
        fsm.transition(TaskState.COMPLETED)
        with self.assertRaises(InvalidTransitionError):
            fsm.transition(TaskState.WORKING)
        fsm2 = A2aTaskFsm("t-3")
        fsm2.transition(TaskState.WORKING)
        with self.assertRaises(InvalidTransitionError):
            fsm2.transition(TaskState.REJECTED)

    def test_idempotency_replay_and_conflict(self):
        fsm = A2aTaskFsm("t-idem")
        r1 = fsm.transition(TaskState.WORKING, idempotency_key="op-1", message="start")
        r2 = fsm.transition(TaskState.WORKING, idempotency_key="op-1", message="start")
        self.assertFalse(r1.idempotent_replay)
        self.assertTrue(r2.idempotent_replay)
        self.assertEqual(fsm.sequence, 1)
        with self.assertRaises(IdempotencyConflictError):
            fsm.transition(TaskState.CANCELED, idempotency_key="op-1")

    def test_registry_and_snapshot_roundtrip(self):
        reg = TaskRegistry()
        t = reg.create_task("t-snap", context_id="c-9")
        reg.transition("t-snap", TaskState.WORKING, idempotency_key="k1")
        snap = t.to_dict()
        restored = A2aTaskFsm.from_dict(snap)
        self.assertEqual(restored.state, TaskState.WORKING)
        self.assertEqual(restored.sequence, 1)
        replay = restored.transition(TaskState.WORKING, idempotency_key="k1")
        self.assertTrue(replay.idempotent_replay)
        self.assertEqual(reg.summary(), {"working": 1})

    def test_cli_demo_and_invalid_steps_file(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = main([])
        self.assertEqual(rc, 0)
        data = json.loads(buf.getvalue())
        self.assertTrue(data["valid"])
        self.assertEqual(data["task"]["status"]["state"], "completed")

        with tempfile.TemporaryDirectory() as tmp:
            sp = os.path.join(tmp, "bad_steps.json")
            with open(sp, "w", encoding="utf-8") as fh:
                json.dump([{"to": "completed"}, {"to": "working"}], fh)
            buf2 = io.StringIO()
            with contextlib.redirect_stdout(buf2):
                rc2 = main(["--steps", sp])
            self.assertEqual(rc2, 1)
