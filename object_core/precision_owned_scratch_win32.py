# SPDX-License-Identifier: GPL-3.0-or-later
"""Native NTFS owned scratch creation primitives.

A relative FILE_CREATE atomically obtains the new object handle. Security is
an exact protected current-user-only DACL, checked from that handle. Ordinary
other-user access is restricted; hostile same-SID code or OS privileges are
not a security sandbox. Only owned objects may be marked for deletion.
"""
from __future__ import annotations

from contextlib import ExitStack
import ctypes
from ctypes import wintypes
import os
from pathlib import Path

from .precision_fixture_registry import _path
from .precision_win32_io import FileSafetyError, _Api

_HANDLE = wintypes.HANDLE
_DWORD = wintypes.DWORD
_BOOL = wintypes.BOOL
_PTR = ctypes.c_void_p
_SIZE = ctypes.c_size_t
_SECURITY_INFORMATION = 0x1 | 0x4  # OWNER | DACL
_READ_CONTROL = 0x00020000
_DELETE = 0x00010000
_SYNCHRONIZE = 0x00100000
# Native FILE_LIST_DIRECTORY | FILE_ADD_FILE | FILE_ADD_SUBDIRECTORY |
# FILE_TRAVERSE | FILE_READ_ATTRIBUTES.
_DIRECTORY_RIGHTS = 0x1 | 0x2 | 0x4 | 0x20 | 0x80
_FILE_RIGHTS = 0x80000000 | 0x40000000  # GENERIC_READ | GENERIC_WRITE


class _UnicodeString(ctypes.Structure):
    _fields_ = [("length", wintypes.USHORT), ("maximum_length", wintypes.USHORT),
                ("buffer", wintypes.LPWSTR)]


class _ObjectAttributes(ctypes.Structure):
    _fields_ = [
        ("length", _DWORD), ("root", _HANDLE),
        ("name", ctypes.POINTER(_UnicodeString)), ("attributes", _DWORD),
        ("security_descriptor", _PTR), ("security_quality_of_service", _PTR),
    ]


class _IoStatusBlock(ctypes.Structure):
    _fields_ = [("status_or_pointer", _PTR), ("information", _SIZE)]


class _TokenUser(ctypes.Structure):
    _fields_ = [("sid", _PTR), ("attributes", _DWORD)]


class _PrivateAcl:
    """Trusted per-current-user owner and DACL, not a caller-provided SID."""

    def __init__(self, stack: ExitStack, *, layout: str = "fixed") -> None:
        self.layout = layout
        if os.name != "nt":
            raise FileSafetyError("Owned scratch requires Windows local NTFS")
        advapi = ctypes.WinDLL("advapi32", use_last_error=True)
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        ntdll = ctypes.WinDLL("ntdll")

        def bind(dll, name, args, result):
            function = getattr(dll, name)
            function.argtypes = args
            function.restype = result
            return function

        current = bind(kernel, "GetCurrentProcess", [], _HANDLE)
        close = bind(kernel, "CloseHandle", [_HANDLE], _BOOL)
        self.free = bind(kernel, "LocalFree", [_PTR], _PTR)
        open_token = bind(advapi, "OpenProcessToken", [_HANDLE, _DWORD,
                                                      ctypes.POINTER(_HANDLE)], _BOOL)
        token_info = bind(advapi, "GetTokenInformation", [_HANDLE, ctypes.c_int,
                       _PTR, _DWORD, ctypes.POINTER(_DWORD)], _BOOL)
        sid_string = bind(advapi, "ConvertSidToStringSidW", [_PTR, ctypes.POINTER(_PTR)], _BOOL)
        descriptor = bind(advapi, "ConvertStringSecurityDescriptorToSecurityDescriptorW",
                          [wintypes.LPCWSTR, _DWORD, ctypes.POINTER(_PTR),
                           ctypes.POINTER(_DWORD)], _BOOL)
        self.to_sddl = bind(advapi, "ConvertSecurityDescriptorToStringSecurityDescriptorW",
                            [_PTR, _DWORD, _DWORD, ctypes.POINTER(_PTR),
                             ctypes.POINTER(_DWORD)], _BOOL)
        self.get_security = bind(advapi, "GetSecurityInfo",
                                 [_HANDLE, ctypes.c_int, _DWORD, _PTR, _PTR, _PTR,
                                  _PTR, ctypes.POINTER(_PTR)], _DWORD)
        self.create = bind(ntdll, "NtCreateFile", [
            ctypes.POINTER(_HANDLE), _DWORD, ctypes.POINTER(_ObjectAttributes),
            ctypes.POINTER(_IoStatusBlock), _PTR, _DWORD, _DWORD, _DWORD, _DWORD,
            _PTR, _DWORD], ctypes.c_long)
        token = _HANDLE()
        _Api.check(open_token(current(), 0x8, ctypes.byref(token)), "Open current user token")
        try:
            needed = _DWORD()
            status = token_info(token, 1, None, 0, ctypes.byref(needed))
            if status or ctypes.get_last_error() != 122 or not 0 < needed.value <= 65536:
                raise FileSafetyError("Cannot size current user token")
            buffer = ctypes.create_string_buffer(needed.value)
            _Api.check(token_info(token, 1, buffer, len(buffer), ctypes.byref(needed)),
                       "Read current user token")
            sid = _TokenUser.from_buffer(buffer).sid
            string = _PTR()
            _Api.check(sid_string(sid, ctypes.byref(string)), "Obtain current user SID")
            try:
                user = ctypes.wstring_at(string)
                # Explicit owner and protected, single full-access allow ACE.
                # No inherited or broad group ACE; each child gets this ACL
                # at atomic creation. This is not isolation from the same SID.
                if layout == "fixed":
                    source = f"O:{user}D:P(A;;FA;;;{user})"
                elif layout == "atomic_directory":
                    source = f"O:{user}D:P(A;OICI;FA;;;{user})"
                elif layout == "atomic_file":
                    source = f"O:{user}D:(A;ID;FA;;;{user})"
                else:
                    raise FileSafetyError("Unknown private ACL layout")
                self.descriptor = _PTR()
                _Api.check(descriptor(source, 1, ctypes.byref(self.descriptor), None),
                           "Create owner-only protected ACL")
                stack.callback(self.release, self.descriptor)
                self.expected = self.canonical(self.descriptor)
            finally:
                self.release(string)
        finally:
            _Api.check(close(token), "Close current user token")

    def release(self, pointer: _PTR) -> None:
        if self.free(pointer):
            raise FileSafetyError("Cannot release private security descriptor")

    def canonical(self, descriptor: _PTR) -> str:
        string = _PTR()
        _Api.check(self.to_sddl(descriptor, 1, _SECURITY_INFORMATION,
                                ctypes.byref(string), None), "Inspect owner and protected DACL")
        try:
            return ctypes.wstring_at(string)
        finally:
            self.release(string)

    def verify(self, handle: int) -> None:
        descriptor = _PTR()
        status = self.get_security(handle, 1, _SECURITY_INFORMATION,
                                   None, None, None, None, ctypes.byref(descriptor))
        if status != 0:
            raise FileSafetyError(f"Cannot verify scratch owner/DACL (Win32 {status})")
        try:
            # Both strings use Windows' canonical SDDL on the exact owner
            # and DACL; equality includes protected flag, SID and every ACE.
            if self.canonical(descriptor) != self.expected:
                raise FileSafetyError("Owned scratch ACL does not match exactly")
        finally:
            self.release(descriptor)

    def create_relative(self, api: _Api, parent: int, path: Path,
                        directory: bool, volume: int) -> int:
        name = ".cache" if self.layout == "atomic_directory" and directory and path.name == ".cache" else _path(path.name)
        if "/" in name:
            raise FileSafetyError("Owned name must be one relative component")
        encoded = name.encode("utf-16-le")
        buffer = ctypes.create_unicode_buffer(name)
        value = _UnicodeString(len(encoded), len(encoded) + 2,
                               ctypes.cast(buffer, wintypes.LPWSTR))
        attributes = _ObjectAttributes(ctypes.sizeof(_ObjectAttributes), parent,
                                       ctypes.pointer(value), 0x40,
                                       self.descriptor, None)
        status_block = _IoStatusBlock()
        handle = _HANDLE()
        access = (_DIRECTORY_RIGHTS if directory else _FILE_RIGHTS) | (
            _DELETE | _READ_CONTROL | _SYNCHRONIZE)
        options = (1 if directory else 0x40) | 0x20 | 0x00200000
        # FILE_CREATE=2, synchronous, no reparse traversal, single name under
        # the held parent. Share-read only denies other writes/delete opens.
        status = self.create(ctypes.byref(handle), access, ctypes.byref(attributes),
                             ctypes.byref(status_block), None, 0x80, 1, 2,
                             options, None, 0)
        if status != 0 or not handle.value:
            raise FileSafetyError(f"Exclusive scratch create refused (NTSTATUS 0x{status & 0xffffffff:08x})")
        if status_block.status_or_pointer not in (None, 0) or status_block.information != 2:
            # Do not delete an object unless the kernel explicitly reported
            # FILE_CREATED, rather than opening an existing pathname.
            api.close_handle(handle.value)
            raise FileSafetyError("Cannot establish exclusive scratch creation")
        try:
            info = api.inspect(handle.value, directory)
            if info.volume != volume:
                raise FileSafetyError("Owned scratch object crosses volume boundary")
            api.require_exact_path(handle.value, path)
            api.require_default_stream(handle.value, directory)
            self.verify(handle.value)
            return handle.value
        except BaseException:
            try:
                api.delete_owned(handle.value)
            finally:
                api.close_handle(handle.value)
            raise
