"""
Entry point for Routine Orchestrator.

Each computer has its own venv, in %LOCALAPPDATA%\\routine-orchestrator\\venv (since
2026-12-25; ecosystem-core Standards Rule 23, "Where files live"). Checks whether it is
there and works; if not, builds it, and then relaunches. Passes all CLI arguments through
so Alexa voice triggers (python bootstrap.py RoutineName) work unchanged.

Until 2026-12-25 the venv was in this folder, inside Google Drive. A venv only runs on the
computer that built it, so starting the app on the other one deleted and rebuilt it, and
broke it for the first. The old venv/ folder is never touched here: voice commands saved
with "Copy CLI Command" may still name it.
"""

try:
    import truststore
    truststore.inject_into_ssl()
except ImportError:
    pass

import os
import sys
from pathlib import Path


def main():
    project_root = Path(__file__).parent
    requirements_path = project_root / "requirements.txt"
    python_version_file = project_root / ".python-version"
    main_script = project_root / "Orchestrator_main_gui.py"

    ecosystem_core = os.environ.get("ECOSYSTEM_CORE_PATH", "")
    if ecosystem_core and ecosystem_core not in sys.path:
        sys.path.insert(0, ecosystem_core)

    try:
        from shared_utils.project_paths import project_dir
        from shared_utils.venv_bootstrap import (
            check_venv_valid,
            rebuild_with_status_window,
            relaunch_with_venv,
        )
    except ImportError as exc:
        print(f"ERROR: Could not import venv_bootstrap and project_paths from ecosystem-core: {exc}")
        print("Make sure ECOSYSTEM_CORE_PATH environment variable is set correctly and ecosystem-core is up to date.")
        sys.exit(1)

    place = project_dir("routine-orchestrator", "venv")
    if place["status"] != "success":
        print(f"ERROR: No place for the venv on this computer: {place['error_message']}")
        sys.exit(1)
    venv_path = Path(place["data"]["path"])

    check_result = check_venv_valid(venv_path, python_version_file)

    if check_result["status"] == "error":
        print(f"ERROR checking venv: {check_result['error_message']}")
        sys.exit(1)

    if not check_result["data"]["valid"]:
        reason = check_result["data"]["reason"]
        print(f"Venv needs rebuild: {reason}")

        rebuild_result = rebuild_with_status_window(
            venv_path,
            requirements_path,
            "Setting up Routine Orchestrator on this computer. This happens once "
            "and takes a few minutes ...please wait",
        )

        if rebuild_result["status"] != "success":
            print(f"ERROR: Venv rebuild failed: {rebuild_result['error_message']}")
            sys.exit(1)

    relaunch_result = relaunch_with_venv(main_script, venv_path, sys.argv[1:])

    # Only reached on failure (relaunch_with_venv exits on success)
    if relaunch_result:
        print(f"ERROR: Failed to relaunch: {relaunch_result['error_message']}")
        sys.exit(1)


if __name__ == "__main__":
    main()
