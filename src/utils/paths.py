"""Path utilities — ecosystem-shaped, promotion candidate for sync_core."""

import logging
import os
import re
import sys
import time


log = logging.getLogger(__name__)

_MY_DRIVE_RE = re.compile(r'[\\/]My Drive(?=$|[\\/])')


def _where_it_runs_now(path):
    """ecosystem-core's project_paths.moved_path: a file of a project whose code has left Google Drive is led to its new folder.

    Returns the path as it is when ecosystem-core is not there, is older than 2027-01-01, or cannot say.
    """
    core = os.environ.get('ECOSYSTEM_CORE_PATH')
    if not core:
        return path
    try:
        if core not in sys.path:
            sys.path.append(core)
        from shared_utils import project_paths
        return project_paths.moved_path(path) if hasattr(project_paths, 'moved_path') else path
    except Exception as exc:  # a saved path is still worth trying in Drive
        log.warning("could not ask where %s runs now: %s", path, exc, exc_info=True)
        return path


def _now_ms(started):
    return int((time.monotonic() - started) * 1000)


def reanchor_my_drive_path(path, current_my_drive_root=None):
    """Re-anchor a stored path to the current machine's My Drive root.

    Args:
        path: absolute path string that may contain a "My Drive" segment.
        current_my_drive_root: optional override for the current machine's
            My Drive root. Defaults to "<user home>/My Drive".

    A file of a project whose code has left Google Drive (2027-01-01) is led to the project's new folder when it is there.

    Returns a structured response per ecosystem Rule 7:
        status: 'success' | 'skipped' | 'error'
        data:
            success → {'path': re-anchored path, 'original': original path}
            skipped → {'path': original path, 'reason': str}
            error   → None
        error_type / error_message: populated only on error
        duration_ms: int
    """
    started = time.monotonic()
    try:
        if not isinstance(path, str) or not path:
            return {
                'status': 'error',
                'data': None,
                'error_type': 'TypeError',
                'error_message': 'path must be a non-empty string',
                'duration_ms': _now_ms(started),
            }

        parts = _MY_DRIVE_RE.split(path, maxsplit=1)
        if len(parts) != 2:
            return {
                'status': 'skipped',
                'data': {'path': path, 'reason': 'no_my_drive_anchor'},
                'error_type': None,
                'error_message': None,
                'duration_ms': _now_ms(started),
            }

        if current_my_drive_root is None:
            current_my_drive_root = os.path.join(os.path.expanduser('~'), 'My Drive')

        tail = parts[1].lstrip('\\/')
        new_path = (
            os.path.normpath(os.path.join(current_my_drive_root, tail))
            if tail
            else os.path.normpath(current_my_drive_root)
        )
        new_path = _where_it_runs_now(new_path)

        return {
            'status': 'success',
            'data': {'path': new_path, 'original': path},
            'error_type': None,
            'error_message': None,
            'duration_ms': _now_ms(started),
        }
    except Exception as exc:
        return {
            'status': 'error',
            'data': None,
            'error_type': type(exc).__name__,
            'error_message': str(exc),
            'duration_ms': _now_ms(started),
        }
