# SPDX-License-Identifier: GPL-3.0-or-later
"""Hold exact native Windows system paths; accept native case spelling only."""
from contextlib import ExitStack
import os
from pathlib import Path

from .precision_owned_job_win32 import OwnedProcessError
from .precision_win32_io import FileSafetyError, locked_directory


def verify_system_root(api, environment, runtime_root: str, stack: ExitStack) -> None:
    """Verify exact canonical environment, reject aliases and retain directory locks."""
    env = dict(environment)
    configured = env.get("SystemRoot")
    native = api.system_root()
    if (not isinstance(configured, str) or not isinstance(native, str) or
            not configured.isascii() or not native.isascii() or
            configured.casefold() != native.casefold() or
            env.get("WINDIR") != configured or
            env.get("PATH") != runtime_root + ";" + configured + "\\System32"):
        raise OwnedProcessError("SystemRoot or fixed environment differs from Windows")
    try:
        # Validate exact spelling before resolving, so aliases/reparse names are
        # never normalized into accepted physical paths.
        _, root = locked_directory(configured, stack)
        _, system32 = locked_directory(configured + "\\System32", stack)
        native_root = Path(native)
        canonical = native_root.resolve(strict=True)
        if (str(canonical).casefold() != configured.casefold() or str(system32) != configured + "\\System32" or
                not os.path.samefile(native_root, root) or
                not os.path.samefile(native_root / "System32", system32)):
            raise OwnedProcessError("SystemRoot canonical identity differs from Windows")
    except (OSError, FileSafetyError) as exc:
        raise OwnedProcessError("Cannot verify exact physical Windows system paths") from exc
