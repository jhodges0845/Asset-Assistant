# SPDX-License-Identifier: GPL-3.0-or-later
"""Synthetic real NTFS ownership/relative opens; no Blender, engine or user files."""
import os
from contextlib import ExitStack, contextmanager
from pathlib import Path
import tempfile
import unittest

@contextmanager
def owned_test_temp():
    # Resolve only the freshly created synthetic fixture, not a product input.
    parent=Path(tempfile.gettempdir()).resolve(strict=True)
    prefix="avian-owned-"
    with tempfile.TemporaryDirectory(prefix=prefix,dir=parent) as temp:
        created=Path(temp)
        path=created.resolve(strict=True)
        if (path.parent!=parent or not path.name.startswith(prefix) or
                not created.samefile(path) or not created.parent.samefile(parent) or
                not path.is_dir() or any(path.iterdir())):
            raise RuntimeError("Unexpected test workspace")
        yield path

def owner_equality_diagnostic(owned,handle):
    """Only sanitized equality booleans for the actual retained child handle."""
    import ctypes
    from object_core.precision_owned_scratch_win32 import _HANDLE,_DWORD,_BOOL,_PTR
    from object_core.precision_win32_io import _Api
    advapi=ctypes.WinDLL("advapi32",use_last_error=True)
    kernel=ctypes.WinDLL("kernel32",use_last_error=True)
    def bind(dll,name,args,result):
        f=getattr(dll,name);f.argtypes=args;f.restype=result
        return f
    current=bind(kernel,"GetCurrentProcess",[],_HANDLE)
    close=bind(kernel,"CloseHandle",[_HANDLE],_BOOL)
    open_token=bind(advapi,"OpenProcessToken",[_HANDLE,_DWORD,ctypes.POINTER(_HANDLE)],_BOOL)
    token_info=bind(advapi,"GetTokenInformation",[_HANDLE,ctypes.c_int,_PTR,_DWORD,ctypes.POINTER(_DWORD)],_BOOL)
    token=_HANDLE()
    _Api.check(open_token(current(),0x8,ctypes.byref(token)),"Read diagnostic token")
    try:
        def info(kind):
            needed=_DWORD()
            ok=token_info(token,kind,None,0,ctypes.byref(needed))
            if ok or ctypes.get_last_error()!=122 or not 0<needed.value<=65536:
                raise RuntimeError("Cannot size diagnostic token field")
            buffer=ctypes.create_string_buffer(needed.value)
            _Api.check(token_info(token,kind,buffer,len(buffer),ctypes.byref(needed)),"Read diagnostic token field")
            return buffer
        user_buf,owner_buf=info(1),info(4)
        user=_PTR.from_buffer(user_buf);default_owner=_PTR.from_buffer(owner_buf)
        # TokenElevation has a fixed DWORD result; use its exact buffer.
        elevation,returned=_DWORD(),_DWORD()
        elev_ok=token_info(token,20,ctypes.byref(elevation),ctypes.sizeof(elevation),ctypes.byref(returned))
        elevated=(bool(elevation.value) if elev_ok and returned.value==ctypes.sizeof(elevation)
                  and elevation.value in (0,1) else "unavailable")
        sd=_PTR()
        if owned.acl.get_security(handle,1,1,None,None,None,None,ctypes.byref(sd))!=0 or not sd.value:
            raise RuntimeError("Cannot read diagnostic child owner")
        try:
            actual,expected,defaulted=_PTR(),_PTR(),_BOOL()
            for descriptor,value in ((sd,actual),(owned.acl.descriptor,expected)):
                _Api.check(owned.acl.get_owner(descriptor,ctypes.byref(value),ctypes.byref(defaulted)),"Read diagnostic owner")
            sids=(user,default_owner,actual,expected)
            if not all(s.value and owned.acl.valid_sid(s) for s in sids):
                raise RuntimeError("Invalid diagnostic owner SID")
            eq=lambda a,b:bool(owned.acl.equal_sid(a,b))
            print("AVIAN_OWNER_DIAGNOSTIC "
                f"token_owner_eq_user={eq(default_owner,user)} "
                f"token_elevated={elevated} "
                f"actual_eq_user={eq(actual,user)} "
                f"actual_eq_default_owner={eq(actual,default_owner)} "
                f"root_expected_eq_user={eq(expected,user)} "
                f"actual_eq_root_expected={eq(actual,expected)}",flush=True)
        finally:owned.acl.release(sd)
    finally:_Api.check(close(token),"Close diagnostic token")

@contextmanager
def diagnose_first_owned_child(owned):
    # Read only the already retained, exact child handle immediately before
    # the unmodified production ownership/ACL check; never accept a mismatch.
    original=owned._acl_inherited
    observed=False
    def checked(handle,directory):
        nonlocal observed
        if not observed:
            observed=True
            try:owner_equality_diagnostic(owned,handle)
            finally:original(handle,directory)
        else:original(handle,directory)
    owned._acl_inherited=checked
    try:yield
    finally:del owned._acl_inherited

@unittest.skipUnless(os.name=="nt","Avian owned work requires Windows NTFS")
class AvianOwnedWorkTests(unittest.TestCase):
    def test_exact_owned_lifecycle_and_mutable_output(self):
        from object_core.precision_owned_scratch import open_owned_scratch
        from object_core.precision_owned_scratch_win32 import _PrivateAcl
        from object_core.precision_avian_owned_work import AvianOwnedWork
        from object_core.precision_win32_io import FileSafetyError
        with owned_test_temp() as temp,ExitStack() as stack,open_owned_scratch(temp) as lease:
            work=lease._child("work",True,acl=_PrivateAcl(stack,layout="atomic_directory"))
            owned=AvianOwnedWork(lease,work,("inputs","outputs"),("inputs/one","outputs/result","outputs/empty"))
            with diagnose_first_owned_child(owned):owned.mkdir("inputs")
            owned.mkdir("outputs")
            with self.assertRaises(FileSafetyError):owned.mkdir("unexpected")
            with self.assertRaises(FileSafetyError):owned.write("inputs/one","not bytes")
            owned.write("inputs/one",b"exact input")
            with self.assertRaises(FileSafetyError):owned.write("inputs/one",b"overwrite")
            self.assertEqual(owned.read("inputs/one",100),b"exact input")
            with self.assertRaises(FileSafetyError):owned.read("inputs/one",1)
            with owned.locked_file("inputs/one",100) as data:
                self.assertEqual(data,b"exact input")
                with self.assertRaises(OSError):(work.path/"inputs/one").write_bytes(b"blocked")
            owned.inventory()
            with self.assertRaises(FileSafetyError):owned.expect_absent("wrong","inputs/one")
            with self.assertRaises(FileSafetyError):owned.capture("wrong","outputs/result",100)
            owned.expect_absent("producer","outputs/result","outputs/empty")
            with self.assertRaises(FileSafetyError):owned.cleanup()
            (work.path/"outputs/result").write_bytes(b"synthetic result")
            (work.path/"outputs/empty").write_bytes(b"")
            with self.assertRaises(FileSafetyError):owned.capture("wrong","outputs/result",100)
            with self.assertRaises(FileSafetyError):owned.capture("producer","outputs/result",1)
            self.assertEqual(owned.capture("producer","outputs/result",100),b"synthetic result")
            with self.assertRaises(FileSafetyError):owned.capture("producer","outputs/empty",100)
            self.assertEqual(owned.capture("producer","outputs/empty",100,allow_empty=True),b"")
            self.assertEqual(owned.read("outputs/empty",1,allow_empty=True),b"")
            owned.inventory()
            extra=work.path/"outputs"/"scratch-test-extra"
            extra.write_bytes(b"test only")
            with self.assertRaises(FileSafetyError):owned.cleanup()
            self.assertEqual(owned.read("inputs/one",100),b"exact input")
            extra.unlink()
            owned.cleanup()
            self.assertEqual(owned.records,{})
            self.assertEqual(list(work.path.iterdir()),[])

        self._exercise_verified_engine_lifecycle()

    def _exercise_verified_engine_lifecycle(self):
        """Real small synthetic held files; do not execute an engine or touch user files."""
        import hashlib
        from object_core.precision_owned_scratch import open_owned_scratch
        from object_core.precision_owned_scratch_win32 import _PrivateAcl
        from object_core.precision_avian_owned_work import AvianOwnedWork, verify_large_executable_pin
        from object_core.precision_win32_io import FileSafetyError
        # Cross a streaming chunk boundary with deterministic varied bytes.
        original_bytes = bytes(range(256)) * 4096 + b"owned engine stream test"
        size = len(original_bytes)
        digest = hashlib.sha256(original_bytes).hexdigest()
        wrong_digest = hashlib.sha256(b"wrong synthetic digest").hexdigest()
        engine_name = "Godot_v4.8-stable_win64.exe"
        rel = "engine/" + engine_name
        with owned_test_temp() as temp, ExitStack() as stack, open_owned_scratch(temp) as lease:
            source_dir = temp / "synthetic-original"
            source_dir.mkdir()
            source = source_dir / engine_name
            source.write_bytes(original_bytes)
            with ExitStack() as held:
                verify_large_executable_pin(source, digest, size, held)
                with self.assertRaises(OSError):
                    source.write_bytes(b"original must be held")
                self.assertEqual(source.read_bytes(), original_bytes)
            for wrong_size, wrong_hash in ((size-1, digest), (size, wrong_digest)):
                with ExitStack() as held, self.assertRaises(FileSafetyError):
                    verify_large_executable_pin(source, wrong_hash, wrong_size, held)
            self.assertEqual(source.read_bytes(), original_bytes)
            work = lease._child("engine-work", True, acl=_PrivateAcl(stack, layout="atomic_directory"))
            owned = AvianOwnedWork(lease, work, ("engine",), (rel,), engine_source=source)
            owned.mkdir("engine")
            copied = work.path / rel
            with self.assertRaises(FileSafetyError):
                owned.copy_engine(size-1, digest)
            self.assertFalse(copied.exists())
            owned.copy_engine(size, digest)
            self.assertEqual(owned.records[rel].size, size)
            self.assertEqual(owned.records[rel].sha256, digest)
            self.assertEqual(copied.read_bytes(), original_bytes)
            with self.assertRaises(FileSafetyError):
                owned.copy_engine(size, digest)
            self.assertEqual(copied.read_bytes(), original_bytes)
            with self.assertRaises(FileSafetyError):
                with owned.locked_engine(size, wrong_digest):
                    self.fail("wrong recorded executable digest accepted")
            with owned.locked_engine(size, digest):
                self.assertEqual(source.read_bytes(), copied.read_bytes())
                for path in (source, copied):
                    with self.assertRaises(OSError):
                        path.write_bytes(b"held bytes must not change")
            self.assertEqual(source.read_bytes(), original_bytes)
            self.assertEqual(copied.read_bytes(), original_bytes)
            # Actual same-size owned engine tamper: compare and cleanup must fail
            # before removing any registered entry. Restore only this exact test leaf.
            changed = b"!" + original_bytes[1:]
            copied.write_bytes(changed)
            with self.assertRaises(FileSafetyError):
                with owned.locked_engine(size, digest):
                    self.fail("modified owned executable accepted")
            with self.assertRaises(FileSafetyError):
                owned.cleanup()
            self.assertEqual(copied.read_bytes(), changed)
            self.assertEqual(source.read_bytes(), original_bytes)
            copied.write_bytes(original_bytes)
            # The original is independently held and compared as well.
            source.write_bytes(changed)
            with self.assertRaises(FileSafetyError):
                with owned.locked_engine(size, digest):
                    self.fail("modified original executable accepted")
            with self.assertRaises(FileSafetyError):
                owned.cleanup()
            self.assertEqual(copied.read_bytes(), original_bytes)
            self.assertEqual(source.read_bytes(), changed)
            source.write_bytes(original_bytes)
            owned.inventory()
            owned.cleanup()
            self.assertEqual(owned.records, {})
            self.assertEqual(list(work.path.iterdir()), [])
            self.assertTrue(source.is_file())
            self.assertEqual(source.read_bytes(), original_bytes)

    def test_exact_same_size_tamper_hardlink_and_intermediate_identity(self):
        from object_core.precision_owned_scratch import open_owned_scratch
        from object_core.precision_owned_scratch_win32 import _PrivateAcl
        from object_core.precision_avian_owned_work import AvianOwnedWork,identity
        from object_core.precision_owned_scratch_win32 import _READ_CONTROL
        from object_core.precision_win32_io import (FileSafetyError, _READ_ATTRIBUTES, _LIST_DIRECTORY,
            _SHARE_READ, _OPEN_EXISTING, _OPEN_REPARSE, _BACKUP_SEMANTICS)
        with owned_test_temp() as temp,ExitStack() as stack,open_owned_scratch(temp) as lease:
            work=lease._child("work",True,acl=_PrivateAcl(stack,layout="atomic_directory"))
            owned=AvianOwnedWork(lease,work,("input",),("input/value",))
            owned.mkdir("input");owned.write("input/value",b"good")
            leaf=work.path/"input/value"
            leaf.write_bytes(b"evil")
            with self.assertRaises(FileSafetyError):owned.read("input/value",4)
            with self.assertRaises(FileSafetyError):owned.cleanup()
            self.assertEqual(leaf.read_bytes(),b"evil")
            leaf.write_bytes(b"good")
            alias=work.path/"input/alias"
            os.link(leaf,alias)
            try:
                with self.assertRaises(FileSafetyError):owned.read("input/value",4)
            finally:alias.unlink()
            # Test only exact owned entries. Retained ancestor sharing may
            # already prevent this rename (WinError 32). Never bypass it.
            original=work.path/"input";renamed=work.path/"input-original"
            expected=owned.records["input"].identity
            def dir_identity(path):
                owned._work()
                with ExitStack() as checked:
                    handle=owned.api.open(path,_READ_CONTROL|_READ_ATTRIBUTES|_LIST_DIRECTORY,
                        _SHARE_READ,_OPEN_EXISTING,_OPEN_REPARSE|_BACKUP_SEMANTICS)
                    checked.callback(owned.api.close_handle,handle)
                    owned.api.require_exact_path(handle,path)
                    info=owned.api.inspect(handle,True)
                    owned.api.require_default_stream(handle,True)
                    owned._acl_inherited(handle,True)
                    self.assertEqual(info.volume,lease._volume)
                    return identity(info)
            self.assertFalse(os.path.lexists(renamed))
            self.assertEqual(dir_identity(original),expected)
            try:
                original.rename(renamed)
            except PermissionError as exc:
                if getattr(exc,"winerror",None)!=32:
                    raise
                # A genuine OS sharing refusal is already the desired
                # nonmutation. Exact identity, source bytes and absence prove it.
                self.assertFalse(os.path.lexists(renamed))
                self.assertEqual(dir_identity(original),expected)
                self.assertEqual(owned.read("input/value",4),b"good")
            else:
                # If this Windows host permits the rename, exercise the
                # actual recorded intermediate identity refusal separately.
                self.assertFalse(os.path.lexists(original))
                self.assertEqual(dir_identity(renamed),expected)
                replacement=None
                try:
                    original.mkdir()
                    replacement=dir_identity(original)
                    self.assertNotEqual(replacement,expected)
                    with self.assertRaises(FileSafetyError):owned.read("input/value",4)
                finally:
                    if replacement is not None:
                        self.assertEqual(dir_identity(original),replacement)
                        self.assertEqual(list(original.iterdir()),[])
                        original.rmdir()
                    # Never remove an unknown or unrecorded path. Restore
                    # only the original exact known object to an absent name.
                    if not os.path.lexists(original):
                        self.assertEqual(dir_identity(renamed),expected)
                        renamed.rename(original)
                self.assertFalse(os.path.lexists(renamed))
                self.assertEqual(dir_identity(original),expected)
            self.assertEqual(owned.read("input/value",4),b"good")
            owned.inventory()
            owned.cleanup()
            self.assertEqual(owned.records,{})
            self.assertEqual(list(work.path.iterdir()),[])