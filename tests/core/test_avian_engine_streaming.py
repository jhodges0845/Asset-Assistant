# SPDX-License-Identifier: GPL-3.0-or-later
"""Synthetic streaming handle parity; real owner/stream guards are separate."""
import ctypes
from ctypes import wintypes
import hashlib
from types import SimpleNamespace
import unittest
from object_core.precision_avian_owned_work import (
    _digest_exact_handle,_compare_exact_handles,_copy_exact_handles
)
from object_core.precision_win32_io import FileSafetyError

class MemoryHandleAPI:
    # In-memory read/write test stand-in, not a security or filesystem test.
    def __init__(self,data=b"",*,max_read=8191,short_write=False,flush_ok=True,oversized=False):
        self.data=bytearray(data);self.pos=0;self.max_read=max_read
        self.short_write=short_write;self.flush_ok=flush_ok;self.oversized=oversized
    @staticmethod
    def check(ok,message):
        if not ok:raise FileSafetyError(message)
    def rewind(self,h):self.pos=0
    def inspect(self,h,directory):return SimpleNamespace(size=len(self.data))
    def read(self,h,buffer,count,got,overlap):
        if self.oversized:
            ctypes.cast(got,ctypes.POINTER(wintypes.DWORD)).contents.value=count+1
            return True
        part=bytes(self.data[self.pos:self.pos+min(count,self.max_read)])
        ctypes.memmove(buffer,part,len(part));self.pos+=len(part)
        ctypes.cast(got,ctypes.POINTER(wintypes.DWORD)).contents.value=len(part)
        return True
    def write(self,h,buffer,count,got,overlap):
        n=count-1 if self.short_write else count
        self.data.extend(ctypes.string_at(buffer,n));self.pos+=n
        ctypes.cast(got,ctypes.POINTER(wintypes.DWORD)).contents.value=n
        return True
    def flush(self,h):return self.flush_ok

class AvianEngineStreamTests(unittest.TestCase):
    def test_multichunk_digest_copy_compare_exact(self):
        value=bytes(range(251))*4200  # beyond one 1MiB chunk
        want=hashlib.sha256(value).hexdigest()
        original=MemoryHandleAPI(value);copied=MemoryHandleAPI()
        self.assertEqual(_digest_exact_handle(original,1,len(value)),want)
        self.assertEqual(_copy_exact_handles(original,1,copied,2,len(value)),want)
        self.assertEqual(bytes(copied.data),value)
        self.assertEqual(_compare_exact_handles(original,1,copied,2,len(value)),want)
    def test_truncation_growth_changed_content_and_oversize_fail(self):
        value=b"exact payload"
        for source,n in ((MemoryHandleAPI(value[:-1]),len(value)),
                         (MemoryHandleAPI(value+b"!"),len(value)),
                         (MemoryHandleAPI(value,oversized=True),len(value))):
            with self.assertRaises(FileSafetyError):_digest_exact_handle(source,1,n)
        with self.assertRaises(FileSafetyError):
            _compare_exact_handles(MemoryHandleAPI(value),1,MemoryHandleAPI(b"Exact payload"),2,len(value))
    def test_fresh_destination_and_write_or_flush_failure_refused(self):
        value=b"exact payload"
        for target in (MemoryHandleAPI(b"old"),MemoryHandleAPI(short_write=True),MemoryHandleAPI(flush_ok=False)):
            with self.assertRaises(FileSafetyError):
                _copy_exact_handles(MemoryHandleAPI(value),1,target,2,len(value))
