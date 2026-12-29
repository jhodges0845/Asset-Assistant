# SPDX-License-Identifier: GPL-3.0-or-later
"""Pure exact dynamic snapshot receipt validation; no launch authority."""
from __future__ import annotations

import hmac

from .precision_fixture_registry import _digest
from .precision_worker_contract import (
    ExitEvidence, ObservedLiveSnapshot, WorkerLimits, _canonical, _snapshot_resource,
)


RECEIPT_PREFIX = b"AA_PRECISION_SNAPSHOT "


def validate_snapshot_receipt(snapshot: ObservedLiveSnapshot, stdout: bytes,
                              evidence: ExitEvidence, source_sha256: str,
                              ownership_sha256: str, content_sha256: str,
                              limits: WorkerLimits) -> None:
    """Compare one exact bounded stdout receipt to independently captured bytes."""
    resource = _snapshot_resource(snapshot)
    for digest in (source_sha256, ownership_sha256, content_sha256):
        _digest(digest)
    if type(evidence) is not ExitEvidence or type(limits) is not WorkerLimits:
        raise ValueError("Missing independently observed snapshot process evidence")
    flags = (evidence.timed_out, evidence.cancelled, evidence.output_limit_exceeded,
             evidence.output_truncated, evidence.owned_tree_empty, evidence.runtime_verified)
    if (type(evidence.exit_code) is not int or evidence.exit_code != 0 or
            any(type(value) is not bool for value in flags) or
            any(flags[:4]) or not all(flags[4:])):
        raise ValueError("Snapshot generator did not complete safely")
    if (type(stdout) is not bytes or type(evidence.stdout_bytes) is not int or
            type(evidence.stderr_bytes) is not int or
            evidence.stdout_bytes != len(stdout) or
            not 0 <= len(stdout) <= limits.stdout_bytes or
            not 0 <= evidence.stderr_bytes <= limits.stderr_bytes or
            len(stdout) + evidence.stderr_bytes > limits.total_pipe_bytes):
        raise ValueError("Snapshot output stream outside exact budget")
    expected = _canonical({
        "schema": "asset-assistant/precision-atomic-snapshot-receipt-v1",
        "source_sha256": source_sha256, "ownership_sha256": ownership_sha256,
        "content_sha256": content_sha256, "snapshot_sha256": resource.sha256,
        "snapshot_size": resource.size_bytes, "fixture_only": True,
    })
    # Blender may emit unrelated bounded status lines. Never parse receipt
    # JSON supplied by child; exactly one whole marked line must equal bytes.
    found = [line[len(RECEIPT_PREFIX):] for line in stdout.splitlines()
             if line.startswith(RECEIPT_PREFIX)]
    if (stdout.count(RECEIPT_PREFIX) != 1 or len(found) != 1 or
            not hmac.compare_digest(found[0], expected)):
        raise ValueError("Snapshot receipt does not match independent captured bytes")
