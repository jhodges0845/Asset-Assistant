# SPDX-License-Identifier: GPL-3.0-or-later
"""Trusted synthetic-only adversarial worker used by unit tests."""
import os
import subprocess
import sys
import time


def emit(data, stream=sys.stdout):
    stream.buffer.write(data)
    stream.flush()


mode = sys.argv[1]
if mode == "success":
    if (not sys.flags.isolated or not sys.flags.no_site or
            not sys.dont_write_bytecode or sys.stdin.buffer.read(1) or
            any(key in os.environ for key in ("PRECISION_PARENT_SECRET", "PYTHONPATH"))):
        raise SystemExit(9)
    emit(b"ok\n")
    emit(b"note\n", sys.stderr)
elif mode == "nonzero":
    raise SystemExit(7)
elif mode == "sleep":
    time.sleep(10)
elif mode in ("stdout-overflow", "stderr-overflow"):
    stream = sys.stdout if mode == "stdout-overflow" else sys.stderr
    while True:
        emit(b"x" * 4096, stream)
elif mode == "aggregate-overflow":
    emit(b"x" * 100)
    emit(b"y" * 100, sys.stderr)
elif mode in ("child", "breakaway"):
    flags = 0x01000000 if mode == "breakaway" else 0
    try:
        child = subprocess.run(
            [sys.executable, "-I", "-S", "-B", "-c",
             "import sys;sys.stdout.write('child-ran')"],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, shell=False, creationflags=flags, timeout=2,
        )
    except OSError:
        emit(b"child-denied\n")
    else:
        if child.returncode == 0 or b"child-ran" in child.stdout:
            emit(b"child-escaped\n")
            raise SystemExit(8)
        emit(b"child-denied\n")
elif mode == "cpu":
    while True:
        pass
elif mode == "memory":
    try:
        memory = bytearray(256 * 1024 * 1024)
    except MemoryError:
        emit(b"memory-denied\n")
        raise SystemExit(7)
    else:
        emit(b"memory-limit-failed\n")
        raise SystemExit(8)
else:
    raise SystemExit(6)
