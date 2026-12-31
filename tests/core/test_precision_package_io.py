# SPDX-License-Identifier: GPL-3.0-or-later
"""Synthetic-only tests; real Windows filesystem adversarial operations."""
from dataclasses import FrozenInstanceError, replace
import ctypes
import hashlib
import json
import os
import stat
import subprocess
from pathlib import Path, PureWindowsPath
import tempfile
import unittest
from unittest.mock import patch

from object_core.precision_fixture_registry import (
    SCHEMA, MAX_RESOURCE_BYTES, MAX_TOTAL_RESOURCE_BYTES,
    ManifestError, Resource, TrustAnchor, load_registry,
)
from object_core.precision_package_io import (
    FileSafetyError, publish_package, verify_installed_resources,
)
from object_core.precision_win32_io import _Api, _INVALID_HANDLE


def _junction_path_unambiguous(path):
    # A genuine local absolute Windows path, not a device/UNC/ADS path.
    drive = path.drive
    return (path.is_absolute() and len(drive) == 2 and drive[0] in
            "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz" and drive[1] == ":"
            and path.anchor == drive+"\\" and len(str(path)) <= 1024
            and len(path.parts) >= 2
            and not any(not ch.isprintable() or ch in "\"'<>|*?" for ch in str(path))
            and all(part not in ("", ".", "..") and part.rstrip(" .") == part
                    and ":" not in part and not PureWindowsPath(part).is_reserved()
                    for part in path.parts[1:]))


def _junction_cmd_safe(path):
    # cmd.exe receives only literal arguments. Metacharacters use the prior
    # environment-safe PowerShell route, never shell interpolation.
    return _junction_path_unambiguous(path) and not any(
        ch in "%!^&|<>()" for ch in str(path))


def _ordinary_junction_dir_identity(path):
    if not _junction_path_unambiguous(path):
        raise RuntimeError("Ambiguous test junction directory")
    for item in tuple(reversed(path.parents)) + (path,):
        info = item.lstat()
        if (not stat.S_ISDIR(info.st_mode) or
                info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
                or not info.st_ino or item.resolve(strict=True) != item):
            raise RuntimeError("Unexpected test junction directory identity")
    return info.st_dev, info.st_ino


def _test_junction_identities(path, target):
    if not _junction_path_unambiguous(path) or not _junction_path_unambiguous(target):
        raise RuntimeError("Ambiguous owned test junction path")
    return (_ordinary_junction_dir_identity(path.parent),
            _ordinary_junction_dir_identity(target.parent),
            _ordinary_junction_dir_identity(target))


def _test_junction_launch_args(path, target, powershell_args):
    identities = _test_junction_identities(path, target)
    if os.path.lexists(path):
        raise RuntimeError("Test junction path is already present")
    if not (_junction_cmd_safe(path) and _junction_cmd_safe(target)):
        return powershell_args, identities
    system32 = Path(os.environ["SystemRoot"]) / "System32"
    _ordinary_junction_dir_identity(system32)
    # Independently bind the executable parent to the OS's native system directory.
    get_system_directory = ctypes.WinDLL("kernel32", use_last_error=True).GetSystemDirectoryW
    get_system_directory.argtypes = [ctypes.c_wchar_p, ctypes.c_uint]
    get_system_directory.restype = ctypes.c_uint
    native = ctypes.create_unicode_buffer(32768)
    length = get_system_directory(native, len(native))
    if not 0 < length < len(native) or Path(native.value) != system32:
        raise RuntimeError("Unexpected native system command interpreter directory")
    cmd = system32 / "cmd.exe"
    info = cmd.lstat()
    if (not stat.S_ISREG(info.st_mode) or
            info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or not info.st_ino or cmd.resolve(strict=True) != cmd):
        raise RuntimeError("Unexpected system command interpreter identity")
    # /d disables AutoRun and /v:off disables delayed expansion; no shell=True,
    # no arbitrary command string, no rights/privilege changes.
    return [str(cmd), "/d", "/v:off", "/c", "mklink", "/J", str(path), str(target)], identities



def digest(data):
    return hashlib.sha256(data).hexdigest()


def fixture():
    # The test build independently trusts this exact synthetic manifest.
    identity = {
        "provider": "synthetic",
        "recipe_sha256": "a" * 64, "content_sha256": "b" * 64,
        "ownership_sha256": "c" * 64, "source_sha256": "d" * 64,
        "engine_build": "test-engine",
    }
    document = {"schema": SCHEMA, "profiles": {"synthetic": {
        "backend": "direct_native_skin", "identity": identity,
        "proof_sha256": "e" * 64, "manifest_sha256": "f" * 64,
        "resources": {
            "runtime/fixture.bin": {"sha256": digest(b"hello"), "size_bytes": 5},
            "scene.bin": {"sha256": digest(b"world"), "size_bytes": 5},
        },
    }}}
    data = json.dumps(document, sort_keys=True, separators=(",", ":")).encode("ascii")
    registry = load_registry(data, TrustAnchor(digest(data)))
    selected = registry.fixtures[0]
    return registry.select("synthetic", selected.identity)


class PackagePolicyTests(unittest.TestCase):
    def test_reject_bad_inventory_before_any_file_access(self):
        selected = fixture()
        row = selected.resources[0]
        variants = (
            (), [row], (row, row),
            (replace(row, name="../outside"),),
            (replace(row, name="runtime/CON"),),
            (replace(row, sha256="not-a-digest"),),
            (replace(row, size_bytes=0),),
            (replace(row, size_bytes=MAX_RESOURCE_BYTES + 1),),
            (row, replace(row, name="runtime")),
            (replace(row, name="/".join(["x"] * 17)),),
            tuple(replace(row, name="/".join([str(i)] + ["x"] * 15))
                  for i in range(64)),
            tuple(Resource(str(i), "a" * 64, MAX_RESOURCE_BYTES)
                  for i in range(MAX_TOTAL_RESOURCE_BYTES // MAX_RESOURCE_BYTES + 1)),
        )
        for resources in variants:
            with self.subTest(resources=resources), self.assertRaises(ManifestError):
                verify_installed_resources("unused", replace(selected, resources=resources))
        with self.assertRaises(ManifestError):
            verify_installed_resources("unused", None)

    def test_reject_bad_package_before_any_file_access(self):
        for name in ("../escape", "a/b", "nul.zip", "x:stream", "UPPER.ZIP",
                     "x.", "", "a\\b"):
            with self.subTest(name=name), self.assertRaises(ManifestError):
                publish_package("unused", name, b"abc")
        for content in (b"", bytearray(b"x"), "text"):
            with self.subTest(content=content), self.assertRaises(ManifestError):
                publish_package("unused", "valid.zip", content)

    def test_unsupported_platform_refuses(self):
        # No Windows APIs or paths are consulted when platform is unsupported.
        with patch("object_core.precision_win32_io.os.name", "posix"):
            with self.assertRaises(FileSafetyError):
                verify_installed_resources("unused", fixture())
            with self.assertRaises(FileSafetyError):
                publish_package("unused", "example.zip", b"abc")

    def test_unsupported_volume_refuses(self):
        # Synthetic Windows volume queries: reject network and FAT without
        # depending on access to a non-NTFS disk in CI.
        api = _Api.__new__(_Api)
        api.drive_type = lambda drive: 4  # DRIVE_REMOTE
        with self.assertRaises(FileSafetyError):
            api.require_ntfs("X:\\")
        api.drive_type = lambda drive: 3  # DRIVE_FIXED

        def fat(*args):
            args[-2].value = "FAT32"
            return 1

        api.volume_info = fat
        with self.assertRaises(FileSafetyError):
            api.require_ntfs("X:\\")

@unittest.skipUnless(os.name == "nt", "Windows NTFS tests (other OS fail closed)")
class WindowsPackageIOTests(unittest.TestCase):
    def setUp(self):
        # Only a uniquely created owned directory is removed by cleanup.
        parent = Path(tempfile.gettempdir()).resolve()
        self.temporary = tempfile.TemporaryDirectory(prefix="precision-b1-test-", dir=parent)
        self.base = Path(self.temporary.name).resolve()
        if self.base.parent != parent or not self.base.name.startswith("precision-b1-test-"):
            raise RuntimeError("Unexpected test workspace")
        self.addCleanup(self.temporary.cleanup)
        self.root = self.base / "installed"
        self.root.mkdir()
        (self.root / "runtime").mkdir()
        self.binary = self.root / "runtime" / "fixture.bin"
        self.binary.write_bytes(b"hello")
        (self.root / "scene.bin").write_bytes(b"world")
        self.output = self.base / "output"
        self.output.mkdir()

    def test_native_handle_errors_fail_closed(self):
        # Synthetic native API failures complement the actual filesystem tests.
        api = _Api.__new__(_Api)
        with self.assertRaises(FileSafetyError):
            api.check(0, "injected native failure")
        api.create = lambda *args: _INVALID_HANDLE
        with self.assertRaises(FileSafetyError):
            api.open(self.binary, 0, 0, 0, 0)
        api.final_path = lambda *args: 0
        with self.assertRaises(FileSafetyError):
            api.require_exact_path(1, self.binary)

        def wrong_path(handle, buffer, length, flags):
            buffer.value = "\\\\?\\C:\\unexpected.bin"
            return len(buffer.value)

        api.final_path = wrong_path
        with self.assertRaisesRegex(FileSafetyError, "does not match"):
            api.require_exact_path(1, self.binary)
        api.stream_info = lambda *args: 0
        with self.assertRaisesRegex(FileSafetyError, "complete stream inventory"):
            api.require_default_stream(1, False)

    def test_native_short_io_fails_closed(self):
        api = _Api.__new__(_Api)

        def short(handle, buffer, requested, count, overlap):
            count._obj.value = 0
            return 1

        api.read = short
        with self.assertRaisesRegex(FileSafetyError, "Unexpected end"):
            api.read_exact(1, 5)
        api.write = short
        with self.assertRaisesRegex(FileSafetyError, "Short package write"):
            api.write_exact(1, b"hello")

    def test_native_postrename_path_check_fails_closed(self):
        api = _Api.__new__(_Api)
        api.rename = lambda *args: 0
        api.final_path = lambda *args: 0
        with self.assertRaisesRegex(FileSafetyError, "Cannot verify published"):
            api.rename_no_replace(1, self.output / "expected.zip")

        def wrong_path(handle, buffer, length, flags):
            buffer.value = "\\\\?\\C:\\unexpected.zip"
            return len(buffer.value)

        api.final_path = wrong_path
        with self.assertRaisesRegex(FileSafetyError, "does not match exactly"):
            api.rename_no_replace(1, self.output / "expected.zip")

    def test_exact_resource_snapshot(self):
        verified = verify_installed_resources(self.root, fixture())
        self.assertEqual([item.name for item in verified], ["runtime/fixture.bin", "scene.bin"])
        self.assertEqual(verified[0].data, b"hello")
        self.assertEqual(verified[0].sha256, digest(b"hello"))
        self.assertEqual(verified[1].data, b"world")
        with self.assertRaises(FrozenInstanceError):
            verified[0].name = "wrong"
        self.binary.write_bytes(b"other")
        self.assertEqual(verified[0].data, b"hello")  # no reopen trust

    def test_multiple_io_chunks_exact(self):
        data = bytes(range(256)) * 4097
        self.binary.write_bytes(data)
        selected = fixture()
        modified = replace(selected, resources=tuple(
            replace(row, sha256=digest(data), size_bytes=len(data))
            if row.name == "runtime/fixture.bin" else row
            for row in selected.resources))
        self.assertEqual(verify_installed_resources(self.root, modified)[0].data, data)
        result = publish_package(self.output, "large.zip", data)
        self.assertEqual(result.sha256, digest(data))
        self.assertEqual((self.output / "large.zip").read_bytes(), data)

    def test_size_digest_missing_and_extra_inventory(self):
        self.binary.write_bytes(b"wrong")
        with self.assertRaises(FileSafetyError):
            verify_installed_resources(self.root, fixture())
        self.binary.write_bytes(b"longer")
        with self.assertRaises(FileSafetyError):
            verify_installed_resources(self.root, fixture())
        self.binary.write_bytes(b"hello")
        (self.root / "extra.bin").write_bytes(b"extra")
        with self.assertRaises(FileSafetyError):
            verify_installed_resources(self.root, fixture())
        (self.root / "extra.bin").unlink()
        (self.root / "extra").mkdir()
        with self.assertRaises(FileSafetyError):
            verify_installed_resources(self.root, fixture())
        (self.root / "extra").rmdir()
        self.binary.unlink()
        with self.assertRaises(FileSafetyError):
            verify_installed_resources(self.root, fixture())
        (self.root / "runtime" / "FIXTURE.BIN").write_bytes(b"hello")
        with self.assertRaises(FileSafetyError):
            verify_installed_resources(self.root, fixture())

    def test_alternate_data_streams_refused(self):
        file_stream = Path(str(self.binary) + ":extra")
        file_stream.write_bytes(b"hidden file stream")
        with self.assertRaises(FileSafetyError):
            verify_installed_resources(self.root, fixture())
        self.assertEqual(file_stream.read_bytes(), b"hidden file stream")
        file_stream.unlink()
        dir_stream = Path(str(self.root / "runtime") + ":extra")
        dir_stream.write_bytes(b"hidden directory stream")
        with self.assertRaises(FileSafetyError):
            verify_installed_resources(self.root, fixture())
        self.assertEqual(dir_stream.read_bytes(), b"hidden directory stream")
        dir_stream.unlink()
        self.assertEqual(len(verify_installed_resources(self.root, fixture())), 2)

    def test_hard_link_resource_refused(self):
        self.binary.unlink()
        outside = self.base / "outside.bin"
        outside.write_bytes(b"hello")
        os.link(outside, self.binary)
        with self.assertRaises(FileSafetyError):
            verify_installed_resources(self.root, fixture())
        self.assertEqual(outside.read_bytes(), b"hello")

    def test_bad_directory_syntax(self):
        for path in ("relative", "C:relative", "\\\\server\\share",
                     "\\\\?\\C:\\x", str(self.root) + "\\..",
                     str(self.root) + "\\.", str(self.root) + " ",
                     str(self.root) + "\\file:stream"):
            with self.subTest(path=path), self.assertRaises(FileSafetyError):
                verify_installed_resources(path, fixture())

    def _create_junction(self, path, target):
        # Both paths are fixed owned test children. Environment arguments avoid
        # interpolating a path into PowerShell source. Junctions need no
        # SeCreateSymbolicLinkPrivilege (unlike ordinary symlinks).
        if (path.parent.resolve() not in (self.base, self.root) or
                target.parent.resolve() != self.base or os.path.lexists(path)):
            raise RuntimeError("Not an owned test junction path")
        target_info = os.lstat(target)
        if (not stat.S_ISDIR(target_info.st_mode) or
                target_info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise RuntimeError("Not an owned ordinary directory")
        powershell = (Path(os.environ["SystemRoot"]) / "System32" /
                      "WindowsPowerShell" / "v1.0" / "powershell.exe")
        env = os.environ.copy()
        env["PRECISION_TEST_JUNCTION"] = str(path)
        env["PRECISION_TEST_TARGET"] = str(target)
        def remove_owned_junction():
            if not os.path.lexists(path):
                return
            info = os.lstat(path)
            if (not info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT or
                    info.st_reparse_tag != stat.IO_REPARSE_TAG_MOUNT_POINT or
                    path.resolve() != target.resolve()):
                raise RuntimeError("Refusing cleanup of an unexpected junction")
            # Windows rmdir unlinks this junction itself; it never removes its
            # target. No recursive delete or path-following cleanup is used.
            os.rmdir(path)

        # Register even before creation: a process timeout after creating the
        # junction still invokes the exact owned-junction cleanup.
        self.addCleanup(remove_owned_junction)
        command, identities = _test_junction_launch_args(path, target,
            [str(powershell), "-NoLogo", "-NoProfile", "-NonInteractive", "-Command",
             "$ErrorActionPreference='Stop'; New-Item -ItemType Junction "
             "-Path $env:PRECISION_TEST_JUNCTION "
             "-Target $env:PRECISION_TEST_TARGET | Out-Null"])
        try:
            subprocess.run(command, env=env, check=True, timeout=15, capture_output=True)
        except (subprocess.TimeoutExpired, subprocess.CalledProcessError, OSError) as exc:
            category = ("timeout" if isinstance(exc, subprocess.TimeoutExpired) else
                        "exit" if isinstance(exc, subprocess.CalledProcessError) else "oserror")
            rc = getattr(exc, "returncode", None)
            rc = rc if type(rc) is int and -2**31 <= rc <= 2**32-1 else None
            timeout = getattr(exc, "timeout", None)
            timeout_ms = int(timeout*1000) if type(timeout) in (int, float) and 0 <= timeout <= 60 else None
            winerror = getattr(exc, "winerror", None)
            winerror = winerror if type(winerror) is int and 0 <= winerror <= 65535 else None
            stderr = getattr(exc, "stderr", None)
            stderr_nonempty = isinstance(stderr, (bytes, str)) and bool(stderr)
            stderr_truncated = isinstance(stderr, (bytes, str)) and len(stderr) > 4096
            bounded = (stderr[:4096] if isinstance(stderr, bytes) else
                       stderr[:4096].encode("utf-8", errors="replace")[:4096] if isinstance(stderr, str) else b"")
            bounded = bounded.replace(b"\x00", b"").lower()
            access_denied = any(marker in bounded for marker in
                                (b"access is denied", b"access denied", b"unauthorizedaccess"))
            privilege = b"privilege" in bounded
            elevation = b"elevat" in bounded or b"administrator" in bounded
            not_found = any(marker in bounded for marker in (b"not recognized", b"not found", b"cannot find"))
            junction = b"junction" in bounded
            print("PRECISION_JUNCTION_FIXTURE_DIAGNOSTIC fixture=package "
                  f"category={category} returncode={rc} timeout_ms={timeout_ms} winerror={winerror} "
                  f"stderr_nonempty={stderr_nonempty} stderr_truncated={stderr_truncated} "
                  f"access_denied={access_denied} privilege={privilege} elevation={elevation} "
                  f"not_found={not_found} junction={junction}", flush=True)
            raise
        info = os.lstat(path)
        self.assertTrue(info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)
        self.assertEqual(info.st_reparse_tag, stat.IO_REPARSE_TAG_MOUNT_POINT)
        self.assertEqual(_test_junction_identities(path, target), identities)
        self.assertEqual(path.resolve(), target.resolve())
        return remove_owned_junction

    def test_actual_ntfs_junctions_refused(self):
        target = self.base / "junction-target"
        target.mkdir()
        sentinel = target / "fixture.bin"
        sentinel.write_bytes(b"hello")
        alias = self.base / "alias"
        remove_alias = self._create_junction(alias, target)
        with self.assertRaises(FileSafetyError):
            verify_installed_resources(alias, fixture())
        with self.assertRaises(FileSafetyError):
            publish_package(alias, "unsafe.zip", b"no")
        with self.assertRaises(FileSafetyError):
            publish_package(self.base, "alias", b"no")
        self.binary.unlink()
        nested = self.root / "runtime"
        nested.rmdir()
        remove_nested = self._create_junction(nested, target)
        with self.assertRaises(FileSafetyError):
            verify_installed_resources(self.root, fixture())
        self.assertEqual(sentinel.read_bytes(), b"hello")
        self.assertEqual({entry.name for entry in target.iterdir()}, {"fixture.bin"})
        # Exercise the explicit cleanup now, with a check that the target
        # survives; addCleanup subsequently sees no junction name.
        remove_nested()
        remove_alias()
        self.assertEqual(sentinel.read_bytes(), b"hello")
        self.assertFalse(os.path.lexists(nested))
        self.assertFalse(os.path.lexists(alias))

    def test_reparse_resource_and_parent_rejected(self):
        # A developer-mode symlink may be available. If not, the separately
        # executed real junction test provides evidence on this local build.
        other = self.base / "other"
        other.mkdir()
        (other / "fixture.bin").write_bytes(b"hello")
        alias = self.base / "alias"
        try:
            os.symlink(other, alias, target_is_directory=True)
        except OSError as exc:
            self.skipTest(f"Windows symlink creation unavailable: {exc.winerror}")
        with self.assertRaises(FileSafetyError):
            verify_installed_resources(alias, fixture())
        with self.assertRaises(FileSafetyError):
            publish_package(alias, "example.zip", b"content")
        self.binary.unlink()
        (self.root / "runtime").rmdir()
        os.symlink(other, self.root / "runtime", target_is_directory=True)
        with self.assertRaises(FileSafetyError):
            verify_installed_resources(self.root, fixture())
        self.assertEqual((other / "fixture.bin").read_bytes(), b"hello")

    def test_locked_ancestors_and_resource_deny_rename_write(self):
        original_read = _Api.read_exact
        attempts = []

        def attack(api, handle, size):
            if not attempts:
                with self.assertRaises(OSError):
                    os.rename(self.base, self.base.with_name(self.base.name + "-swap"))
                with self.assertRaises(OSError):
                    os.rename(self.root / "runtime", self.root / "runtime-swap")
                with self.assertRaises(OSError):
                    os.rename(self.binary, self.binary.with_name("swapped.bin"))
                with self.assertRaises(OSError):
                    self.binary.write_bytes(b"evil!")
                attempts.append(True)
            return original_read(api, handle, size)

        with patch.object(_Api, "read_exact", attack):
            self.assertEqual(verify_installed_resources(self.root, fixture())[0].data, b"hello")
        self.assertEqual(attempts, [True])
        self.assertEqual(self.binary.read_bytes(), b"hello")

    def test_inventory_race_detected_and_outside_content_preserved(self):
        original_read = _Api.read_exact
        unexpected = self.root / "unexpected.bin"

        def attack(api, handle, size):
            data = original_read(api, handle, size)
            if not unexpected.exists():
                unexpected.write_bytes(b"racing unrelated file")
            return data

        with patch.object(_Api, "read_exact", attack):
            with self.assertRaises(FileSafetyError):
                verify_installed_resources(self.root, fixture())
        self.assertEqual(unexpected.read_bytes(), b"racing unrelated file")

    def test_success_and_existing_destinations_refused(self):
        result = publish_package(self.output, "example.zip", b"payload")
        self.assertEqual(result.sha256, digest(b"payload"))
        self.assertEqual(result.size_bytes, 7)
        self.assertEqual((self.output / "example.zip").read_bytes(), b"payload")
        self.assertEqual({p.name for p in self.output.iterdir()}, {"example.zip"})
        with self.assertRaises(FileSafetyError):
            publish_package(self.output, "example.zip", b"replace")
        self.assertEqual((self.output / "example.zip").read_bytes(), b"payload")
        (self.output / "existing").mkdir()
        with self.assertRaises(FileSafetyError):
            publish_package(self.output, "existing", b"replace")
        (self.output / "UPPER.ZIP").write_bytes(b"case collision")
        with self.assertRaises(FileSafetyError):
            publish_package(self.output, "upper.zip", b"replace")
        self.assertEqual((self.output / "UPPER.ZIP").read_bytes(), b"case collision")
        self.assertEqual({p.name for p in self.output.iterdir()},
                         {"example.zip", "existing", "UPPER.ZIP"})

    def test_actual_publication_race_no_overwrite(self):
        original_rename = _Api.rename_no_replace

        def race(api, handle, destination):
            destination.write_bytes(b"race winner")
            return original_rename(api, handle, destination)

        with patch.object(_Api, "rename_no_replace", race):
            with self.assertRaises(FileSafetyError):
                publish_package(self.output, "raced.zip", b"loser")
        self.assertEqual((self.output / "raced.zip").read_bytes(), b"race winner")
        self.assertEqual({p.name for p in self.output.iterdir()}, {"raced.zip"})

    def test_injected_write_failure_cleans_only_owned_handle(self):
        unrelated = self.output / ".precision-package-unrelated.tmp"
        unrelated.write_bytes(b"do not delete")
        original_write = _Api.write_exact

        def broken(api, handle, data):
            original_write(api, handle, data[:2])
            raise FileSafetyError("Injected partial write failure")

        with patch.object(_Api, "write_exact", broken):
            with self.assertRaisesRegex(FileSafetyError, "Injected"):
                publish_package(self.output, "failed.zip", b"payload")
        self.assertEqual(unrelated.read_bytes(), b"do not delete")
        self.assertEqual({p.name for p in self.output.iterdir()}, {unrelated.name})

    def test_readback_mismatch_refused(self):
        with patch.object(_Api, "read_exact", return_value=b"mismatch"):
            with self.assertRaisesRegex(FileSafetyError, "exact bytes"):
                publish_package(self.output, "failed.zip", b"payload")
        self.assertEqual(list(self.output.iterdir()), [])

    def test_injected_postrename_failure_cleans_our_file(self):
        original_rename = _Api.rename_no_replace

        def broken(api, handle, destination):
            original_rename(api, handle, destination)
            raise FileSafetyError("Injected verification failure")

        with patch.object(_Api, "rename_no_replace", broken):
            with self.assertRaisesRegex(FileSafetyError, "Injected"):
                publish_package(self.output, "failed.zip", b"payload")
        self.assertEqual(list(self.output.iterdir()), [])

    def test_publication_parent_and_temporary_file_cannot_be_swapped(self):
        original_write = _Api.write_exact

        def attack(api, handle, data):
            current = list(self.output.glob(".precision-package-*.tmp"))
            self.assertEqual(len(current), 1)
            with self.assertRaises(OSError):
                os.rename(self.output, self.base / "swapped-output")
            with self.assertRaises(OSError):
                os.rename(current[0], self.output / "swapped-package")
            with self.assertRaises(OSError):
                current[0].write_bytes(b"tamper")
            with self.assertRaises(OSError):
                Path(str(current[0]) + ":raced").write_bytes(b"hidden")
            with self.assertRaises(OSError):
                os.link(current[0], self.output / "raced-hardlink")
            return original_write(api, handle, data)

        with patch.object(_Api, "write_exact", attack):
            publish_package(self.output, "safe.zip", b"safe")
        self.assertEqual((self.output / "safe.zip").read_bytes(), b"safe")
        self.assertEqual({p.name for p in self.output.iterdir()}, {"safe.zip"})


if __name__ == "__main__":
    unittest.main()


