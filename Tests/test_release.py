"""Verify first-run privacy, machine boundaries and metadata changes using only fixtures."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Backend"))
import adapters
import decisions
import metrics
import sessions
from brain import Brain, Tools, tools_for
from engine import Engine
from fleet import Fleet
from journal import Journal
from test_watch import example
from transport import Transport, payload, route_command

CONFIG = {
    "local": {"name": "Laptop"},
    "remotes": [
        {"id": "work", "name": "Workstation", "ssh": ["gateway", "work-node"], "fallback": ["backup"]},
    ],
}


class Onboarding(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.config = self.home / "machines.json"
        self.config.write_text(json.dumps(CONFIG))
        self.config.chmod(0o600)
        self.events = []
        self.brain = Mock(model="fixture")
        self.transport = Mock(spec=Transport)
        self.transport.snapshot.return_value = ([{"host": "local", "online": True}], [example()], [])

    def start(self, **kwargs):
        engine = Engine(self.home, self.events.append, self.transport, self.brain, **kwargs)
        self.addCleanup(engine.close)
        return engine

    def test_clean_install_has_no_activity_even_with_config(self):
        engine = self.start()
        engine.publish()
        self.assertFalse(self.events[-1]["activated"])
        self.assertFalse(engine.prefs["enabled"])
        self.assertEqual(engine.prefs["hosts"], ["local"])
        self.assertIsNone(engine.check(force=True))
        self.assertRaises(ValueError, engine.chat, "What needs help?")
        self.transport.snapshot.assert_not_called()
        self.brain.review.assert_not_called()
        self.transport.call.assert_not_called()

    def test_preflight_exclusion_precedes_first_model_call(self):
        e = self.start()
        e.command({"op": "discover"})
        self.assertEqual(self.events[-1]["type"], "scope")
        item = self.events[-1]["candidates"][0]
        self.assertNotIn("progress", item)
        self.assertNotIn("user", item)
        self.assertFalse(e.journal.history())
        e.command({"op": "exclude", "id": item["id"], "excluded": True})
        e.set_preferences({"enabled": True})
        sample = e.check()
        self.assertTrue(sample["sessions"][0]["private"])
        self.assertEqual(e.raw, {})
        self.brain.review.assert_not_called()
        self.brain.decide.assert_not_called()
        self.transport.call.assert_not_called()
        self.assertRaises(ValueError, e.command, {"op": "exclude", "id": item["id"], "excluded": False})

    def test_invalid_config_cannot_enable_or_erase_saved_choices(self):
        seed = Journal(self.home)
        seed.put("prefs", {"enabled": True, "hosts": ["local", "work"]})
        seed.close()
        self.config.write_text("not valid json")
        e = self.start()
        self.assertFalse(e.prefs["enabled"])
        with self.assertRaisesRegex(ValueError, "machines.json"):
            e.set_preferences({"enabled": True})
        e.check()
        self.transport.snapshot.assert_not_called()
        self.assertEqual(e.journal.get("prefs")["hosts"], ["local", "work"])

    def test_local_diagnostics_never_contact_remotes(self):
        e = self.start(local_only=True)
        e.set_preferences({"enabled": True, "hosts": ["work"]})
        e.check()
        self.assertEqual(self.transport.snapshot.call_args.args[0], ["local"])
        self.brain.review.assert_not_called()
        self.transport.call.assert_not_called()

    def test_turning_off_survives_restart_with_separate_machine_choices(self):
        e = self.start()
        e.set_preferences({"hosts": ["work", "missing"], "enabled": True})
        self.assertEqual(e.prefs["hosts"], ["local", "work"])
        e.set_preferences({"enabled": False})
        restarted = self.start()
        self.assertTrue(restarted.activated)
        self.assertFalse(restarted.prefs["enabled"])
        self.assertEqual(restarted.prefs["hosts"], ["local", "work"])

    def test_hiding_pane_survives_missing_conversation_metadata(self):
        e = self.start()
        one = example(kind="tmux", id="local:tmux:linked", paneKey="local:pane:1")
        two = dict(one, id="local:tmux:visible", linkedIntent=False)
        e.privacy(one, True)
        self.assertTrue(e.excluded(two, e.journal.choices()))
        self.assertFalse(e.excluded(dict(two, paneKey="local:pane:2"), e.journal.choices()))


class SourceBoundaries(unittest.TestCase):
    def test_unmatched_codex_panes_are_metadata_only(self):
        tm = {
            "pane_id": "%4",
            "pane_current_command": "codex",
            "session_name": "demo",
            "window_index": "0",
            "pane_index": "1",
            "pane_title": "Map",
            "pane_pid": "41",
            "pane_in_mode": "0",
            "window_activity": "10",
        }
        with patch.object(sessions, "capture") as capture:
            for matches in ([], [example(title="Map"), example(title="Map")], [example(title="Renamed")]):
                row = sessions.pane_entry(ROOT, tm, "local", matches)
                self.assertEqual(row["state"], "terminal")
                self.assertTrue(row["unlinked"] and Engine.excluded(row, {}))
                self.assertFalse(row["progress"] or row["writable"])
            self.assertIsNone(sessions.pane_entry(ROOT, tm, "local", [example(title="Map")]))
            capture.assert_not_called()

    def test_opencode_title_does_not_import_owner_messages(self):
        with patch.object(adapters.sqlite3, "connect") as connect:
            self.assertEqual(adapters.intent_for_pane("opencode", "43", "%1", "OC | Map"), {})
            connect.assert_not_called()

    def test_even_a_question_needs_context_at_the_point_of_delivery(self):
        row = example(kind="tmux", tool="aider", paneID="%2", linkedIntent=False)
        with (
            patch.object(sessions, "resolve_pane", return_value=(ROOT, row)),
            patch.object(sessions.subprocess, "run") as run,
        ):
            with self.assertRaisesRegex(ValueError, "linked conversation"):
                sessions.send_tmux("local", row, "Blue", automatic=True)
            run.assert_not_called()

    def test_dynamic_machine_file_is_private_and_strict(self):
        self.assertEqual(list(Fleet().names), ["local"])
        self.assertEqual(Fleet(json.loads((ROOT / "machines.example.json").read_text())).local, "local")
        with tempfile.TemporaryDirectory() as home:
            source = Path(home) / "draft"
            source.write_text("{}")
            target = Path(home) / "machines.json"
            target.symlink_to(source)
            with self.assertRaises(ValueError):
                Fleet.load(home)
            target.unlink()
            target.write_text("{}")
            target.chmod(0o666)
            with self.assertRaises(ValueError):
                Fleet.load(home)
        for value in (
            {"extra": True},
            {"remotes": [{"id": "local", "ssh": ["local"]}]},
            {"local": {"ssh": ["unknown"]}},
            {"local": {"sensors": {"privilegedPower": "yes"}}},
            {"local": {"sensors": {"locks": ["not-absolute"]}}},
            {"remotes": [{"id": "server"}]},
        ):
            with self.subTest(value=value), self.assertRaises(ValueError):
                Fleet(value)

    def test_only_ssh_aliases_are_valid_routes(self):
        for route in ([], "work", ["work", "-bad"], ["a b"], ["a/b"], ["host\n"], ["a", None]):
            with self.subTest(route=route), self.assertRaises(ValueError):
                route_command(route)
        command = route_command(["gateway", "studio"])
        for option in (
            "BatchMode=yes",
            "ForwardAgent=no",
            "StrictHostKeyChecking=yes",
            "ClearAllForwardings=yes",
        ):
            self.assertIn(option, command)
            self.assertIn(option, command[-1])

    def test_only_an_unreachable_read_may_try_another_route(self):
        transport = Transport(Fleet(CONFIG))
        with patch.object(transport, "_remote", side_effect=[ConnectionError("offline"), {"ok": True}]) as rpc:
            self.assertTrue(transport.call("work", {"op": "sessions"})["ok"])
            self.assertEqual(rpc.call_count, 2)
        for op, error in (("check", "host key mismatch"), ("send", "offline")):
            with patch.object(transport, "_remote", side_effect=ConnectionError(error)) as rpc:
                with self.assertRaises((ValueError, ConnectionError)):
                    transport.call("work", {"op": op})
                rpc.assert_called_once()

    def test_remote_rows_cannot_impersonate_a_different_host(self):
        for host, row in (("local", example()), ("work", example()), ("work", example(host="work"))):
            bad = {"machine": {"host": host}, "sessions": [row]}
            with self.assertRaises(ValueError):
                Transport.validate_sample("work", bad)

    def test_remote_bundle_runs_standalone_without_real_sessions(self):
        with tempfile.TemporaryDirectory() as folder:
            run = subprocess.run(
                [sys.executable, "-I", "-B", "-"],
                input=payload("work", {"op": "sessions"}),
                capture_output=True,
                env={"PATH": folder, "HOME": folder},
                check=True,
                timeout=8,
            )
            self.assertTrue(run.stdout.startswith(b"LEO1 "))
            result = json.loads(run.stdout[5:])
            self.assertEqual(result["sessions"], [])
            self.assertEqual(result["machine"]["host"], "work")

    def test_power_is_unprivileged_by_default(self):
        def fake(cmd, *_):
            if cmd == ["fixture"]:
                return '{"cpu":9.3}'
            self.assertNotIn("/usr/bin/sudo", cmd)
            return ""

        with patch.object(metrics, "output", side_effect=fake):
            result = metrics.mac_stats("fixture")
        self.assertIsNone(result["cpuWatts"])
        self.assertIsNone(result["gpus"][0]["watts"])
        self.assertFalse(result["gpus"][0]["leaseKnown"])

    def test_review_cannot_invoke_a_chat_only_tool(self):
        with tempfile.TemporaryDirectory() as root:
            brain = Brain(root)
            brain.thread = "review-fixture"
            brain.role = "review"
            brain.tools = Tools([example()], [{"host": "hidden"}])
            request = {
                "id": 1,
                "method": "item/tool/call",
                "params": {"threadId": brain.thread, "tool": "read_machines", "arguments": {}},
            }
            with patch.object(brain, "_send") as output:
                self.assertTrue(brain._handle(request))
                self.assertIn("error", output.call_args.args[0])
                self.assertFalse(brain.tools.calls)
        self.assertEqual(len(tools_for("chat")), 9)
        self.assertEqual({t["name"] for t in tools_for("review")}, {"write_session", "write_tmux"})
        for role in ("decide", "route", "form"):
            self.assertEqual(tools_for(role), [])

    def test_generic_consent_is_not_an_agent_instruction(self):
        for text in ["Sounds good.", "Go ahead!", "Please proceed.", "Allow once", "Yes, go ahead."]:
            self.assertFalse(decisions.safe_message(text))

    def test_integrated_gpu_uses_tegra_sensors_without_inventing_per_device_power(self):
        sample = "GR3D_FREQ 21% cpu@43.0C gpu@41.5C VDD_IN 3400mW/3400mW VDD_CPU_GPU_CV 900mW"
        with (
            patch.object(metrics, "tegra_sample", return_value=sample),
            patch.object(metrics, "nvidia_stats") as smi,
            patch.object(metrics, "read_text", return_value=""),
            patch.object(metrics, "linux_ticks", side_effect=[(100, 10), (200, 80)]),
            patch.object(metrics.time, "sleep"),
        ):
            data = metrics.linux_stats({"jetson": True})
        smi.assert_not_called()
        self.assertEqual(data["gpus"][0]["util"], 21)
        self.assertEqual(data["gpus"][0]["temperature"], 41.5)
        self.assertIsNone(data["gpus"][0]["watts"])
        self.assertIsNone(data["cpuWatts"])
        self.assertAlmostEqual(data["computeWatts"], 0.9)
        self.assertAlmostEqual(data["systemWatts"], 3.4)

    def test_configured_reservations_are_independent_of_activity(self):
        with tempfile.TemporaryDirectory() as tmp:
            lock = Path(tmp) / "card-2.lock"
            lock.touch()
            st = lock.stat()
            key = (os.major(st.st_dev), os.minor(st.st_dev), st.st_ino)
            config = {"locks": [str(Path(tmp) / "card-{index}.lock")]}
            result = metrics.reservations(config, 2, "", {key: [("123", False), ("321", True)]})
            self.assertEqual(result["lease"]["pid"], "123")
            self.assertEqual(len(result["waiters"]), 1)
            self.assertFalse(metrics.reservations({}, 0, "", {})["leaseKnown"])


if __name__ == "__main__":
    unittest.main()
