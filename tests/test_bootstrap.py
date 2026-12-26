"""Tests for bootstrap.main: which venv it uses. ecosystem-core's helpers are stand-ins; nothing is built or started."""

import contextlib
import io
import os
import re
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import bootstrap


class BootstrapTests(unittest.TestCase):

    def run_main(self, valid=True, place=None, build="success", arguments=("PlaySilvaMeditation",)):
        """bootstrap.main() with stand-ins. Returns (exit code or None, what was called, printed text)."""
        self.new_venv = str(Path("LOCAL") / "routine-orchestrator" / "venv")
        calls = []
        paths, venvs = types.ModuleType("shared_utils.project_paths"), types.ModuleType("shared_utils.venv_bootstrap")
        paths.project_dir = lambda project, kind: calls.append(("project_dir", project, kind)) or place or {
            "status": "success", "data": {"path": self.new_venv}}
        venvs.check_venv_valid = lambda venv, version: calls.append(("check", str(venv))) or {
            "status": "success", "data": {"valid": valid, "reason": "not there"}}
        venvs.rebuild_with_status_window = lambda venv, *rest: calls.append(("build", str(venv))) or {
            "status": build, "error_message": "pip install failed"}
        venvs.relaunch_with_venv = lambda script, venv, args: calls.append(("start", str(venv), args))
        modules = {"shared_utils": types.ModuleType("shared_utils"), "shared_utils.project_paths": paths,
                   "shared_utils.venv_bootstrap": venvs}
        printed, code = io.StringIO(), None
        with mock.patch.dict(sys.modules, modules), mock.patch.object(sys, "argv", ["bootstrap.py", *arguments]), \
                contextlib.redirect_stdout(printed):
            try:
                bootstrap.main()
            except SystemExit as stopped:
                code = stopped.code
        return code, calls, printed.getvalue()

    def test_a_working_venv_starts_the_routine(self):
        code, calls, _ = self.run_main()
        self.assertIsNone(code)
        self.assertEqual(calls, [("project_dir", "routine-orchestrator", "venv"), ("check", self.new_venv),
                                 ("start", self.new_venv, ["PlaySilvaMeditation"])])

    def test_PLANTED_only_this_computers_venv_is_ever_built(self):
        _, calls, _ = self.run_main(valid=False)
        self.assertIn(("build", self.new_venv), calls)
        for call in calls:
            self.assertFalse(str(call[1]).startswith(str(ROOT)), f"{call} touches the project folder")

    def test_PLANTED_no_place_for_a_venv_builds_and_starts_nothing(self):
        code, calls, said = self.run_main(place={"status": "error", "data": None, "error_message": "LOCALAPPDATA is not set"})
        self.assertEqual((code, [c[0] for c in calls]), (1, ["project_dir"]))
        self.assertIn("LOCALAPPDATA is not set", said)

    def test_PLANTED_a_failed_build_starts_nothing(self):
        code, calls, said = self.run_main(valid=False, build="error")
        self.assertEqual((code, [c[0] for c in calls]), (1, ["project_dir", "check", "build"]))
        self.assertIn("pip install failed", said)

    def test_PLANTED_the_triggers_find_python_in_one_place(self):
        for name in ("play.cmd", "stop.cmd"):
            text = (ROOT / "triggers" / name).read_text(encoding="ascii")
            self.assertIn('call "%~dp0find_python.cmd"', text)
            self.assertIsNone(re.search(r"venv.Scripts", text), f"{name} names a venv itself")
        order = re.findall(r'"([^"]*python\.exe)"', (ROOT / "triggers" / "find_python.cmd").read_text(encoding="ascii"))
        self.assertTrue(order[0].startswith("%LOCALAPPDATA%"), "this computer's own venv comes first")


if __name__ == "__main__":
    unittest.main()
