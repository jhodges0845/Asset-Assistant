# SPDX-License-Identifier: GPL-3.0-or-later
"""Exact synthetic scalar protocol fixture, never a Blender worker."""
import hashlib
import json
from pathlib import Path
import sys
import time


def main():
    mode = sys.argv[1]
    data = Path("request.json").read_bytes()
    doc = json.loads(data)
    if doc["schema"] != "asset-assistant/precision-worker-request/v2":
        raise ValueError("Wrong synthetic protocol")
    for name, expected in (("curves.npz", doc["inputs"]["curves.npz"]),
                           ("snapshot.blend", doc["snapshot"])):
        content = (Path("inputs") / name).read_bytes()
        if (hashlib.sha256(content).hexdigest() != expected["sha256"] or
                len(content) != expected["size_bytes"]):
            raise ValueError("Wrong synthetic input")
    raw = b"wrong-raw" if mode == "wrong" else b"exact-raw"
    with open("outputs/raw.glb", "r+b") as target:
        target.write(raw)
        target.truncate()
    answer = {key: doc[key] for key in ("worker_id", "backend", "profile", "runtime", "outputs")}
    answer.update(schema="asset-assistant/precision-worker-result/v2",
                  request_sha256=hashlib.sha256(data).hexdigest(), status="ok")
    result = json.dumps(answer, sort_keys=True, separators=(",", ":"),
                        ensure_ascii=True).encode("ascii")
    with open("result.json", "r+b") as target:
        target.write(result)
        target.truncate()
    if mode == "overflow":
        sys.stdout.buffer.write(b"x" * 4096)
    if mode == "sleep":
        time.sleep(30)
    if mode == "nonzero":
        return 9
    return 0


if __name__ == "__main__":
    sys.exit(main())
