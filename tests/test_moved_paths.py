"""A saved path to a program whose project has left Google Drive (2027-01-01). ecosystem-core is a stand-in here."""

import os
import sys
import types

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from src.utils.paths import reanchor_my_drive_path  # noqa: E402

SAVED = r"C:\Users\old\My Drive\Python Programs\Dance App\tools\launch_dev.py"
HERE = r"C:\Users\me\My Drive"


@pytest.fixture
def core(monkeypatch):
    package, module = types.ModuleType("shared_utils"), types.ModuleType("shared_utils.project_paths")
    package.project_paths = module
    monkeypatch.setitem(sys.modules, "shared_utils", package)
    monkeypatch.setenv("ECOSYSTEM_CORE_PATH", r"C:\made-up\ecosystem-core")
    return module


def path_now():
    return reanchor_my_drive_path(SAVED, HERE)["data"]["path"]


def test_it_is_led_to_the_projects_new_folder(core):
    core.moved_path = lambda path: path.replace(HERE + r"\Python Programs\Dance App", r"C:\Dev\DanceApp")
    assert path_now() == r"C:\Dev\DanceApp\tools\launch_dev.py"


def test_an_older_ecosystem_core_or_an_error_leaves_it_in_drive(core, monkeypatch):
    in_drive = HERE + r"\Python Programs\Dance App\tools\launch_dev.py"
    assert path_now() == in_drive

    def broken(path):
        raise OSError("made up")
    core.moved_path = broken
    assert path_now() == in_drive
    monkeypatch.delenv("ECOSYSTEM_CORE_PATH")
    assert path_now() == in_drive
