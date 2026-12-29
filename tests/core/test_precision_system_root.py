import unittest
import os
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch
from object_core.precision_owned_job_win32 import _Win32, OwnedProcessError
from object_core.precision_system_root import verify_system_root
from object_core.precision_win32_io import FileSafetyError

@unittest.skipUnless(os.name=="nt","Actual Windows canonical path")
class RootCheck(unittest.TestCase):
    def setUp(self):
        self.api = _Win32()
        self.native = self.api.system_root()
        self.canonical = str(Path(self.native).resolve(strict=True))
        self.runtime = str(Path(self.canonical).parent / "synthetic-runtime")
    def env(self, root=None):
        root = self.canonical if root is None else root
        return {"SystemRoot":root,"WINDIR":root,
                "PATH":self.runtime+";"+root+r"\System32"}
    def check(self, env):
        with ExitStack() as stack:
            verify_system_root(self.api, env.items(), self.runtime, stack)
    def test_actual_native_case_only(self):
        self.assertEqual(self.native.casefold(),self.canonical.casefold())
        self.check(self.env())
    def test_real_noncanonical_case(self):
        if self.native != self.canonical:
            self.check(self.env(self.native))
    def test_other_directory(self):
        with self.assertRaises(OwnedProcessError): self.check(self.env(str(Path(self.canonical).parent / "not-windows")))
    def test_dot_and_alias_rejected(self):
        for item in (self.canonical+r"\.", self.canonical+r"\..\Windows",
                     self.canonical+" ", r"C:\WINDOW~1", r"\\?\C:\Windows"):
            with self.subTest(item=item), self.assertRaises(OwnedProcessError):
                self.check(self.env(item))
    def test_changed_windir(self):
        env=self.env();env["WINDIR"]=str(Path(self.canonical).parent / "not-windows")
        with self.assertRaises(OwnedProcessError): self.check(env)
    def test_changed_path(self):
        for path in (self.env()["PATH"]+r";C:\Users",
                     str(Path(self.canonical)/"System32")+";"+self.runtime):
            env=self.env();env["PATH"]=path
            with self.subTest(path=path), self.assertRaises(OwnedProcessError): self.check(env)
    def test_native_different(self):
        with patch.object(self.api,"system_root",return_value=str(Path(self.canonical).parent / "not-windows")):
            with self.assertRaises(OwnedProcessError): self.check(self.env())
    def test_samefile_failure(self):
        with patch("object_core.precision_system_root.os.path.samefile",return_value=False):
            with self.assertRaises(OwnedProcessError): self.check(self.env())
    def test_unsafe_lock_refusal(self):
        with patch("object_core.precision_system_root.locked_directory",side_effect=FileSafetyError("reparse")):
            with self.assertRaises(OwnedProcessError): self.check(self.env())

if __name__=="__main__":unittest.main(verbosity=2)
