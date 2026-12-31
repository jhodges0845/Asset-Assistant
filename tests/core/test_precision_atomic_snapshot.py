from pathlib import Path, PureWindowsPath
import ctypes
from ctypes import wintypes
import hashlib
import os
import stat
import subprocess
import sys
import unittest
import tempfile
from unittest.mock import patch
from contextlib import ExitStack
from object_core.precision_owned_scratch import OwnedScratch, open_owned_scratch
from object_core.precision_atomic_snapshot_synthetic_supervisor import run_synthetic_atomic_snapshot_capture
from object_core.precision_owned_job_win32 import _Win32, OwnedProcessError
from object_core.precision_win32_io import FileSafetyError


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


BASE=None
SCRIPT=Path(__file__).with_name("precision_atomic_snapshot_synthetic_fixture.py").resolve()
PIN=hashlib.sha256(Path(sys.executable).read_bytes()).hexdigest()
ORIGINAL=OwnedScratch.finalize_atomic_snapshot_capture

@unittest.skipUnless(os.name=="nt","Actual Windows owned atomic capture")
class AtomicTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        global BASE
        parent=Path(tempfile.gettempdir()).resolve()
        directory=tempfile.TemporaryDirectory(prefix="precision-atomic-tests-",dir=parent)
        BASE=Path(directory.name).resolve()
        if BASE.parent!=parent or not BASE.name.startswith("precision-atomic-tests-"):
            raise RuntimeError("Unexpected owned test root")
        cls.addClassCleanup(directory.cleanup)

    def run_mode(self,mode,inject=None):
        audit=[]
        root=None
        try:
            with open_owned_scratch(BASE) as lease:
                root=lease.root
                with (patch.object(OwnedScratch,"finalize_atomic_snapshot_capture",inject) if inject else ExitStack()):
                    result=run_synthetic_atomic_snapshot_capture(lease,PIN,str(SCRIPT),mode,audit=audit)
                return result,audit,root,None
        except (OwnedProcessError,FileSafetyError,ValueError,OSError) as exc:
            chain=[]
            while exc is not None:
                chain.append(str(exc));exc=exc.__context__
            return None,audit,root,chain
    def success(self,mode):
        result,audit,root,error=self.run_mode(mode)
        self.assertIsNone(error,error)
        self.assertEqual(result.data,b"synthetic exact atomic snapshot")
        self.assertEqual((audit[0]["final"]["total"],audit[0]["final"]["active"],audit[0]["final"]["terminated"]),(1,0,0))
        self.assertEqual(audit[0]["exit_code"],0)
        self.assertFalse(root.exists())
        self.assertEqual(audit[1]["opaque_extension_cache"] is not None,mode=="cache")
    def test_success(self):self.success("success")
    def test_cache(self):self.success("cache")

    def test_actual_default_owner_capture_policy(self):
        # Compare TokenOwner and TokenUser independently; actual file creation
        # deliberately uses the process default owner (no synthetic correction).
        adv=ctypes.WinDLL("advapi32",use_last_error=True)
        kernel=ctypes.WinDLL("kernel32",use_last_error=True)
        kernel.GetCurrentProcess.argtypes=[];kernel.GetCurrentProcess.restype=wintypes.HANDLE
        kernel.CloseHandle.argtypes=[wintypes.HANDLE];kernel.CloseHandle.restype=wintypes.BOOL
        adv.OpenProcessToken.argtypes=[wintypes.HANDLE,wintypes.DWORD,ctypes.POINTER(wintypes.HANDLE)]
        adv.OpenProcessToken.restype=wintypes.BOOL
        adv.GetTokenInformation.argtypes=[wintypes.HANDLE,ctypes.c_int,ctypes.c_void_p,wintypes.DWORD,ctypes.POINTER(wintypes.DWORD)]
        adv.GetTokenInformation.restype=wintypes.BOOL
        adv.EqualSid.argtypes=[ctypes.c_void_p,ctypes.c_void_p];adv.EqualSid.restype=wintypes.BOOL
        token=wintypes.HANDLE()
        self.assertTrue(adv.OpenProcessToken(kernel.GetCurrentProcess(),0x8,ctypes.byref(token)))
        try:
            data=[]
            for kind in (1,4): # TokenUser, TokenOwner
                needed=wintypes.DWORD()
                self.assertFalse(adv.GetTokenInformation(token,kind,None,0,ctypes.byref(needed)))
                self.assertEqual(ctypes.get_last_error(),122)
                self.assertGreater(needed.value,0)
                buf=ctypes.create_string_buffer(needed.value)
                self.assertTrue(adv.GetTokenInformation(token,kind,buf,len(buf),ctypes.byref(needed)))
                data.append(buf)
            user,owner=[ctypes.cast(buf,ctypes.POINTER(ctypes.c_void_p)).contents for buf in data]
            equal=bool(adv.EqualSid(user,owner))
        finally:
            self.assertTrue(kernel.CloseHandle(token))
        result,audit,root,error=self.run_mode("default-owner")
        self.assertTrue(audit and audit[0]["owned_tree_empty"])
        self.assertEqual(audit[0]["exit_code"],0)
        if equal:
            self.assertIsNone(error,error)
            self.assertEqual(result.data,b"synthetic exact atomic snapshot")
            self.assertFalse(root.exists())
        else:
            self.assertIsNone(result)
            self.assertTrue(any("owner_equal=False" in m and "sid_equal=True" in m for m in error),error)
            self.assertTrue(root.exists())
            self.assertEqual((root/"snapshot-output"/"snapshot.blend").read_bytes(),b"synthetic exact atomic snapshot")

    def test_actual_failure_modes(self):
        for mode,expected in {"missing":"inventory","leftover":"inventory","extra":"inventory","hardlink":"inventory",
                              "hardlink-only":"exit-failure","oversize":"bounded physical inventory","wrong":"receipt does not match",
                              "nonzero":"exit-failure","sleep":"timeout","cache-extra":"cache inventory","cache-large":"bounded physical inventory"}.items():
            with self.subTest(mode=mode):
                result,audit,root,error=self.run_mode(mode)
                self.assertIsNone(result)
                self.assertTrue(error and any(expected in m for m in error),error)
                self.assertTrue(audit and audit[0]["owned_tree_empty"])
                self.assertEqual(audit[0]["final"]["total"],1)
                if mode in ("extra","leftover","cache-extra","cache-large","oversize","wrong","hardlink"):
                    self.assertTrue(root.exists())
    def test_preexisting_final_and_temp(self):
        original=OwnedScratch.bind_output_process
        for name in ("snapshot.blend","snapshot.blend@"):
            with self.subTest(name=name):
                def inject(lease,proc):
                    path=lease.root/"snapshot-output"/name
                    path.write_bytes(b"unrelated")
                    return original(lease,proc)
                with patch.object(OwnedScratch,"bind_output_process",inject):
                    result,audit,root,error=self.run_mode("success")
                self.assertIsNone(result)
                self.assertTrue(any("inventory" in m for m in error),error)
                self.assertEqual((root/"snapshot-output"/name).read_bytes(),b"unrelated")
    def test_exact_directory_rename_remove_denied(self):
        def inject(lease,*args):
            folder=lease.root/"snapshot-output"
            with self.assertRaises(OSError):os.rename(folder,folder.with_name("moved"))
            with self.assertRaises(OSError):folder.rmdir()
            return ORIGINAL(lease,*args)
        result,audit,root,error=self.run_mode("success",inject)
        self.assertIsNone(error,error)
    def test_exact_final_hardlink_refused(self):
        def inject(lease,*args):
            target=lease.root/"snapshot-output"/"snapshot.blend"
            alias=target.with_name("test-extra-hardlink")
            os.link(target,alias)
            return lease._capture_atomic_child("snapshot-output/snapshot.blend",1024)
        result,audit,root,error=self.run_mode("success",inject)
        self.assertIsNone(result)
        self.assertTrue(any("Hard-linked" in m for m in error),error)
    def test_final_reparse_refused(self):
        def inject(lease,*args):
            target=lease.root/"snapshot-output"/"snapshot.blend"
            target.unlink()
            external=BASE/(lease.root.name+"-junction-target");external.mkdir()
            (external/"sentinel").write_bytes(b"unrelated")
            ps=Path(os.environ["SystemRoot"])/"System32/WindowsPowerShell/v1.0/powershell.exe"
            env=dict(os.environ,AA_ATOMIC_TEST_JUNCTION=str(target),AA_ATOMIC_TEST_TARGET=str(external))
            if target.parent != lease.root/"snapshot-output" or external.parent != BASE:
                raise RuntimeError("Not exact owned atomic test junction paths")
            command, identities = _test_junction_launch_args(target, external,
                [str(ps),"-NoProfile","-NonInteractive","-Command","$ErrorActionPreference='Stop'; New-Item -ItemType Junction -Path $env:AA_ATOMIC_TEST_JUNCTION -Target $env:AA_ATOMIC_TEST_TARGET | Out-Null"])
            try:
                subprocess.run(command,check=True,timeout=15,env=env,capture_output=True,creationflags=0x08000000)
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
                print("PRECISION_JUNCTION_FIXTURE_DIAGNOSTIC fixture=atomic "
                      f"category={category} returncode={rc} timeout_ms={timeout_ms} winerror={winerror} "
                      f"stderr_nonempty={stderr_nonempty} stderr_truncated={stderr_truncated} "
                      f"access_denied={access_denied} privilege={privilege} elevation={elevation} "
                      f"not_found={not_found} junction={junction}", flush=True)
                raise
            info = os.lstat(target)
            self.assertTrue(info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)
            self.assertEqual(info.st_reparse_tag, stat.IO_REPARSE_TAG_MOUNT_POINT)
            self.assertEqual(_test_junction_identities(target, external), identities)
            self.assertEqual(target.resolve(strict=True), external.resolve(strict=True))
            return ORIGINAL(lease,*args)
        result,audit,root,error=self.run_mode("success",inject)
        self.assertIsNone(result)
        self.assertTrue(any("Reparse point" in m or "Cannot open protected path" in m for m in error),error)
        self.assertEqual((BASE/(root.name+"-junction-target")/"sentinel").read_bytes(),b"unrelated")
    def wrong_acl(self,descriptor):
        def inject(lease,*args):
            path=lease.root/"snapshot-output"/"snapshot.blend"
            adv=ctypes.WinDLL("advapi32",use_last_error=True);kernel=ctypes.WinDLL("kernel32",use_last_error=True)
            convert=adv.ConvertStringSecurityDescriptorToSecurityDescriptorW
            convert.argtypes=[wintypes.LPCWSTR,wintypes.DWORD,ctypes.POINTER(ctypes.c_void_p),ctypes.c_void_p];convert.restype=wintypes.BOOL
            sd=ctypes.c_void_p()
            self.assertTrue(convert(descriptor,1,ctypes.byref(sd),None))
            setter=adv.SetFileSecurityW;setter.argtypes=[wintypes.LPCWSTR,wintypes.DWORD,ctypes.c_void_p];setter.restype=wintypes.BOOL
            try:self.assertTrue(setter(str(path),0x80000004,sd),ctypes.get_last_error())
            finally:
                kernel.LocalFree.argtypes=[ctypes.c_void_p];kernel.LocalFree(sd)
            return ORIGINAL(lease,*args)
        result,audit,root,error=self.run_mode("success",inject)
        self.assertIsNone(result)
        self.assertTrue(any("ACL" in m or "Cannot open protected path" in m for m in error),error)
        self.assertTrue(any("owner_equal=" in m and "ace_count=" in m and "control=0x" in m for m in error),error)
        self.assertFalse(any("S-1-" in m for m in error),error)
        return error
    def test_wrong_acl_refused(self):
        error=self.wrong_acl("D:P(A;;FA;;;OW)(A;;GR;;;WD)")
        self.assertTrue(any("ace_count=2" in m for m in error),error)

    def test_wrong_single_ace_reports_safe_fields(self):
        error=self.wrong_acl("D:P(A;;FA;;;OW)")
        self.assertTrue(any("ace_count=1" in m and "ace_type=0" in m and
                            "ace_flags=0x" in m and "ace_mask=0x" in m and
                            "sid_equal=False" in m for m in error),error)

    def test_unqueryable_job_capture_refusal(self):
        def inject(lease,*args):
            api=lease._output_job[0]
            with patch.object(api,"accounting",side_effect=FileSafetyError("intentional unqueryable job")):
                return ORIGINAL(lease,*args)
        result,audit,root,error=self.run_mode("success",inject)
        self.assertIsNone(result)
        self.assertTrue(any("unqueryable" in m for m in error),error)

    def test_atomic_preparation_requires_fresh_owned_job(self):
        with ExitStack() as stack, open_owned_scratch(BASE) as lease:
            with self.assertRaisesRegex(FileSafetyError,"Missing owned snapshot job"):
                lease.prepare_atomic_snapshot_capture(None,None,stack)
            with self.assertRaisesRegex(FileSafetyError,"not pending"):
                lease.finalize_atomic_snapshot_capture(b"",None,"1"*64,"2"*64,"3"*64,None)
            with self.assertRaisesRegex(FileSafetyError,"Unexpected atomic output name"):
                lease._capture_atomic_child("unknown",1)
            api=_Win32()
            job=api.job(10,128*1024*1024,stack)
            lease.prepare_atomic_snapshot_capture(api,job,stack)
            with self.assertRaisesRegex(FileSafetyError,"one-shot"):
                lease.prepare_atomic_snapshot_capture(api,job,stack)
            lease.close()
    def test_directory_lock_failure_refuses_and_preserves_original(self):
        with self.assertRaisesRegex(FileSafetyError,"injected strict directory open"):
            with ExitStack() as stack,open_owned_scratch(BASE) as lease:
                root=lease.root
                api=_Win32();job=api.job(10,128*1024*1024,stack)
                actual_open=lease._api.open
                def refuse(path,access,share,disposition,flags):
                    if path.name=="snapshot-output" and share==3:
                        raise FileSafetyError("injected strict directory open")
                    return actual_open(path,access,share,disposition,flags)
                with patch.object(lease._api,"open",side_effect=refuse):
                    lease.prepare_atomic_snapshot_capture(api,job,stack)
        self.assertFalse(root.exists())
    def test_unqueryable_job_cleanup_preserves_scratch(self):
        with ExitStack() as stack,open_owned_scratch(BASE) as lease:
            root=lease.root
            api=_Win32();job=api.job(10,128*1024*1024,stack)
            lease.prepare_atomic_snapshot_capture(api,job,stack)
            with patch.object(api,"accounting",side_effect=FileSafetyError("intentional accounting fault")):
                with self.assertRaisesRegex(FileSafetyError,"not verified empty"):
                    lease.close()
            self.assertTrue(root.exists())
            self.assertTrue((root/"snapshot-output").is_dir())

class AtomicAclEquivalenceTests(unittest.TestCase):
    def test_only_matching_inherited_ace_control_bookkeeping(self):
        from object_core.precision_owned_scratch_win32 import _equivalent_atomic_file_acl
        expected="O:S-1-5-21-100D:(A;ID;FA;;;S-1-5-21-100)"
        equivalent=expected.replace("D:(","D:AI(")
        self.assertTrue(_equivalent_atomic_file_acl("atomic_file",expected,expected))
        self.assertTrue(_equivalent_atomic_file_acl("atomic_file",equivalent,expected))
        self.assertFalse(_equivalent_atomic_file_acl("fixed",equivalent,expected))
        self.assertFalse(_equivalent_atomic_file_acl("atomic_directory",equivalent,expected))
        for adverse in (equivalent.replace("O:S-1-5-21-100","O:BA"),
                        equivalent.replace(";;;S-1-5-21-100)",";;;WD)"),
                        equivalent.replace(";FA;",";FR;"),
                        equivalent.replace(";ID;",";OI;"),
                        equivalent.replace("D:AI","D:PAI"),
                        equivalent.replace("D:AI","D:ARAI"),
                        equivalent+"(A;;FR;;;WD)",
                        "O:S-1-5-21-100D:NO_ACCESS_CONTROL"):
            with self.subTest(adverse=adverse):
                self.assertFalse(_equivalent_atomic_file_acl("atomic_file",adverse,expected))

class ReceiptTests(unittest.TestCase):
    def test_independent_receipt_and_invalid_output(self):
        from dataclasses import replace
        from object_core.precision_snapshot_receipt import RECEIPT_PREFIX, validate_snapshot_receipt
        from object_core.precision_worker_contract import ObservedLiveSnapshot, ExitEvidence, WorkerLimits, _canonical
        snapshot=ObservedLiveSnapshot(b"synthetic snapshot")
        pins=("1"*64,"2"*64,"3"*64)
        line=RECEIPT_PREFIX+_canonical({"schema":"asset-assistant/precision-atomic-snapshot-receipt-v1",
             "source_sha256":pins[0],"ownership_sha256":pins[1],"content_sha256":pins[2],
             "snapshot_sha256":snapshot.resource.sha256,"snapshot_size":snapshot.resource.size_bytes,
             "fixture_only":True})+b"\n"
        limits=WorkerLimits(3,3,128*1024*1024,4096,4096,8192,64*1024*1024)
        evidence=ExitEvidence(0,False,False,False,False,True,True,len(line),0)
        validate_snapshot_receipt(snapshot,line,evidence,*pins,limits)
        for output in (b"",line+line,line.replace(b"fixture_only",b"unknown")):
            with self.assertRaises(ValueError):validate_snapshot_receipt(snapshot,output,replace(evidence,stdout_bytes=len(output)),*pins,limits)
        for invalid in (None,replace(evidence,exit_code=1),replace(evidence,timed_out=True),replace(evidence,stdout_bytes=len(line)+1)):
            with self.assertRaises(ValueError):validate_snapshot_receipt(snapshot,line,invalid,*pins,limits)

if __name__=="__main__":unittest.main(verbosity=2)
