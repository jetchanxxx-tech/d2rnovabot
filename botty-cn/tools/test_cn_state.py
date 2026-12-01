"""Successful routes/kill evidence remain separate from ended-game maintenance."""
import ast
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from cn_state import CNState


class PersistentRuns(unittest.TestCase):
    def test_only_completed_route_and_verified_exit_advance(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "state.json"
            state = CNState(p)
            for completed, failed, exited in ((False, False, True), (True, True, True),
                                              (True, False, False), (None, False, True)):
                state.finish(route_completed=completed, failed=failed, exited=exited)
            self.assertEqual(state.completed_routes, 0)
            state.finish(route_completed=True, failed=False, exited=True)
            self.assertEqual(CNState(p).completed_routes, 1)

    def test_timed_route_never_increments_confirmed_kills(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "state.json"
            state = CNState(p)
            state.finish(route_completed=True, failed=False, exited=True)
            self.assertEqual(CNState(p).confirmed_kills, 0)

    def test_explicit_kill_evidence_requires_a_completed_saved_nonfailed_route(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "state.json"
            state = CNState(p)
            for completed, failed, exited in ((False, False, True), (True, True, True), (True, False, False)):
                state.finish(route_completed=completed, failed=failed, exited=exited, kill_confirmed=True)
            self.assertEqual(state.confirmed_kills, 0)
            state.finish(route_completed=True, failed=False, exited=True, kill_confirmed=True)
            self.assertEqual(CNState(p).confirmed_kills, 1)

    def test_twentieth_timed_route_persists_pending_maintenance_until_success(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "state.json"
            state = CNState(p)
            for _ in range(19):
                state.finish(route_completed=True, failed=False, exited=True)
            self.assertFalse(CNState(p).due)
            state.finish(route_completed=True, failed=False, exited=True)
            self.assertTrue(CNState(p).due)
            self.assertEqual(CNState(p).confirmed_kills, 0)
            self.assertTrue(CNState(p).due)  # Reloading is not a successful maintenance.
            state.maintained()
            self.assertFalse(CNState(p).due)
            self.assertEqual(CNState(p).last_maintenance, 20)

    def test_legacy_routes_keep_maintenance_cadence_without_backfilling_kills(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "state.json"
            p.write_text('{"completed_routes":160,"last_maintenance":140}')
            state = CNState(p)
            self.assertEqual(state.confirmed_kills, 0)
            self.assertTrue(state.due)
            state.finish(route_completed=True, failed=False, exited=True)
            self.assertEqual(CNState(p).completed_routes, 161)
            self.assertEqual(CNState(p).confirmed_kills, 0)
            self.assertEqual(json.loads(p.read_text())["schema_version"], 3)

    def test_existing_evidence_counts_are_retained_not_reset_or_increased_by_timing(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "state.json"
            p.write_text(json.dumps({"schema_version": 2, "completed_routes": 159,
                "last_maintenance": 140, "confirmed_kills": 11, "last_confirmed_maintenance": 0}))
            state = CNState(p)
            self.assertFalse(state.due)
            state.finish(route_completed=True, failed=False, exited=True, kill_confirmed=False)
            self.assertTrue(CNState(p).due)
            self.assertEqual(CNState(p).confirmed_kills, 11)
            state.maintained()
            self.assertEqual(CNState(p).last_maintenance, 160)
            self.assertEqual(CNState(p).last_confirmed_maintenance, 11)
            self.assertFalse(CNState(p).due)

    def test_production_timed_route_explicitly_disclaims_kill_evidence(self):
        tree = ast.parse((ROOT / "src/bot.py").read_text(encoding="utf-8"))
        finish_calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call)
                        and isinstance(node.func, ast.Attribute) and node.func.attr == "finish"]
        self.assertEqual(len(finish_calls), 1)
        evidence = [kw.value for kw in finish_calls[0].keywords if kw.arg == "kill_confirmed"]
        self.assertEqual(len(evidence), 1)
        self.assertIsInstance(evidence[0], ast.Constant)
        self.assertIs(evidence[0].value, False)

    def test_bad_state_is_not_reset_to_zero(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "state.json"
            p.write_text('{"completed_routes":true,"last_maintenance":0}')
            with self.assertRaises(ValueError):
                CNState(p)


if __name__ == "__main__":
    unittest.main()
