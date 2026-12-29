# SPDX-License-Identifier: GPL-3.0-or-later
"""Small Win32 handle primitives for the precision-companion trust boundary.

Only local fixed NTFS volumes are supported. No calls are made on import.
Every opened existing path component denies write/delete sharing and explicitly
opens the reparse point itself. No file is executed.
"""
from __future__ import annotations

from contextlib import ExitStack
import ctypes
from ctypes import wintypes
import ntpath
import os
from pathlib import Path, PureWindowsPath
import re
import struct

_READ = 0x80000000
_WRITE = 0x40000000
_DELETE = 0x00010000
_READ_ATTRIBUTES = 0x80
_LIST_DIRECTORY = 1
_SHARE_READ = 1
_OPEN_EXISTING = 3
_CREATE_NEW = 1
_DIRECTORY = 0x10
_REPARSE = 0x400
_NORMAL = 0x80
_OPEN_REPARSE = 0x00200000
_BACKUP_SEMANTICS = 0x02000000
_INVALID_HANDLE = ctypes.c_void_p(-1).value
_CHUNK = 1024 * 1024


class FileSafetyError(OSError):
    """Cannot establish the required local filesystem guarantees."""


class _FileInfo(ctypes.Structure):
    _fields_ = [
        ("attributes", wintypes.DWORD),
        ("creation", wintypes.FILETIME),
        ("access", wintypes.FILETIME),
        ("write", wintypes.FILETIME),
        ("volume", wintypes.DWORD),
        ("size_high", wintypes.DWORD),
        ("size_low", wintypes.DWORD),
        ("links", wintypes.DWORD),
        ("index_high", wintypes.DWORD),
        ("index_low", wintypes.DWORD),
    ]

    @property
    def size(self) -> int:
        return (self.size_high << 32) | self.size_low


class _RenameInfo(ctypes.Structure):
    # The first union (BOOLEAN ReplaceIfExists / DWORD Flags) is zeroed.
    _fields_ = [
        ("flags", wintypes.DWORD),
        ("root", wintypes.HANDLE),
        ("length", wintypes.DWORD),
        ("name", wintypes.WCHAR * 1),
    ]


class _IoStatusBlock(ctypes.Structure):
    _fields_ = [("status_or_pointer", ctypes.c_void_p),
                ("information", ctypes.c_size_t)]


class _DispositionInfo(ctypes.Structure):
    _fields_ = [("delete", ctypes.c_ubyte)]


class _Api:
    def __init__(self) -> None:
        if os.name != "nt":
            raise FileSafetyError("Precision package I/O requires local Windows NTFS")
        dll = ctypes.WinDLL("kernel32", use_last_error=True)
        self.create = dll.CreateFileW
        self.create.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD,
                                wintypes.HANDLE]
        self.create.restype = wintypes.HANDLE
        self.close = dll.CloseHandle
        self.close.argtypes = [wintypes.HANDLE]
        self.close.restype = wintypes.BOOL
        self.info = dll.GetFileInformationByHandle
        self.info.argtypes = [wintypes.HANDLE, ctypes.POINTER(_FileInfo)]
        self.info.restype = wintypes.BOOL
        self.stream_info = dll.GetFileInformationByHandleEx
        self.stream_info.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p,
                                     wintypes.DWORD]
        self.stream_info.restype = wintypes.BOOL
        self.type = dll.GetFileType
        self.type.argtypes = [wintypes.HANDLE]
        self.type.restype = wintypes.DWORD
        self.read = dll.ReadFile
        self.write = dll.WriteFile
        for function in (self.read, self.write):
            function.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD,
                                 ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
            function.restype = wintypes.BOOL
        self.flush = dll.FlushFileBuffers
        self.flush.argtypes = [wintypes.HANDLE]
        self.flush.restype = wintypes.BOOL
        self.set_info = dll.SetFileInformationByHandle
        self.set_info.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p,
                                  wintypes.DWORD]
        self.set_info.restype = wintypes.BOOL
        # Native same-directory rename is documented separately from the
        # Win32 path-based FileRenameInfo wrapper, which reopens the parent.
        # https://learn.microsoft.com/windows-hardware/drivers/ddi/ntifs/ns-ntifs-_file_rename_information
        native = ctypes.WinDLL("ntdll")
        self.rename = native.NtSetInformationFile
        self.rename.argtypes = [wintypes.HANDLE, ctypes.POINTER(_IoStatusBlock),
                                ctypes.c_void_p, wintypes.ULONG, ctypes.c_int]
        self.rename.restype = ctypes.c_long
        self.final_path = dll.GetFinalPathNameByHandleW
        self.final_path.argtypes = [wintypes.HANDLE, wintypes.LPWSTR,
                                    wintypes.DWORD, wintypes.DWORD]
        self.final_path.restype = wintypes.DWORD
        self.seek = dll.SetFilePointerEx
        self.seek.argtypes = [wintypes.HANDLE, ctypes.c_longlong,
                              ctypes.POINTER(ctypes.c_longlong), wintypes.DWORD]
        self.seek.restype = wintypes.BOOL
        self.drive_type = dll.GetDriveTypeW
        self.drive_type.argtypes = [wintypes.LPCWSTR]
        self.drive_type.restype = wintypes.UINT
        self.volume_info = dll.GetVolumeInformationW
        self.volume_info.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR,
                                     wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
                                     ctypes.POINTER(wintypes.DWORD),
                                     ctypes.POINTER(wintypes.DWORD),
                                     wintypes.LPWSTR, wintypes.DWORD]
        self.volume_info.restype = wintypes.BOOL

    @staticmethod
    def check(result: int, operation: str) -> None:
        if not result:
            raise FileSafetyError(f"{operation} (Win32 {ctypes.get_last_error()})")

    def require_ntfs(self, drive: str) -> None:
        if self.drive_type(drive) != 3:  # DRIVE_FIXED
            raise FileSafetyError("Only fixed local NTFS volumes are supported")
        name = ctypes.create_unicode_buffer(32)
        self.check(self.volume_info(drive, None, 0, None, None, None, name, len(name)),
                   "Cannot inspect local volume")
        if name.value != "NTFS":
            raise FileSafetyError("Only fixed local NTFS volumes are supported")

    def open(self, path: Path, access: int, share: int, disposition: int,
             flags: int) -> int:
        handle = self.create(str(path), access, share, None, disposition, flags, None)
        if handle == _INVALID_HANDLE:
            raise FileSafetyError(f"Cannot open protected path (Win32 {ctypes.get_last_error()})")
        return handle

    def close_handle(self, handle: int) -> None:
        self.check(self.close(handle), "Protected handle close failed")

    def require_exact_path(self, handle: int, path: Path) -> None:
        actual = ctypes.create_unicode_buffer(32768)
        count = self.final_path(handle, actual, len(actual), 0)
        if not 0 < count < len(actual) or not actual.value.startswith("\\\\?\\"):
            raise FileSafetyError("Cannot verify protected handle path")
        # Reject alternate drive mappings, short-name aliases and identities
        # reached through an unexpected path. Case differences in ancestors
        # are normal on Windows; final resource spelling is checked separately.
        if ntpath.normcase(actual.value[4:]) != ntpath.normcase(str(path)):
            raise FileSafetyError("Protected handle path does not match")

    def inspect(self, handle: int, directory: bool) -> _FileInfo:
        info = _FileInfo()
        self.check(self.info(handle, ctypes.byref(info)), "Cannot inspect protected file")
        if (self.type(handle) != 1 or info.attributes & _REPARSE or
                bool(info.attributes & _DIRECTORY) != directory):
            raise FileSafetyError("Reparse point or unexpected file type")
        if not directory and info.links != 1:
            raise FileSafetyError("Hard-linked resource or package is not supported")
        return info

    def lock_existing(self, path: Path, directory: bool, stack: ExitStack) -> int:
        handle = self.open(path, (_READ_ATTRIBUTES | _LIST_DIRECTORY) if directory else _READ,
                           _SHARE_READ, _OPEN_EXISTING,
                           _OPEN_REPARSE | (_BACKUP_SEMANTICS if directory else 0))
        stack.callback(self.close_handle, handle)
        self.inspect(handle, directory)
        self.require_exact_path(handle, path)
        return handle

    def require_default_stream(self, handle: int, directory: bool) -> None:
        # FILE_STREAM_INFO (class FileStreamInfo=7), queried on the locked
        # object, not a reopened filename. A directory without data streams
        # reports ERROR_HANDLE_EOF. Any hidden stream or insufficient buffer
        # is refused rather than omitted from the inventory.
        buffer = ctypes.create_string_buffer(65536)
        if not self.stream_info(handle, 7, buffer, len(buffer)):
            if directory and ctypes.get_last_error() == 38:
                return
            raise FileSafetyError("Cannot establish complete stream inventory")
        next_offset, name_length, size, _ = struct.unpack_from("<IIqq", buffer)
        expected = "::$DATA".encode("utf-16-le")
        if (directory or next_offset != 0 or name_length != len(expected) or
                buffer.raw[24:24 + name_length] != expected or
                size != self.inspect(handle, False).size):
            raise FileSafetyError("Alternate or unexpected data stream")

    def read_exact(self, handle: int, size: int) -> bytes:
        data = bytearray()
        buffer = ctypes.create_string_buffer(min(_CHUNK, size + 1))
        while len(data) < size:
            count = wintypes.DWORD()
            requested = min(len(buffer), size - len(data))
            self.check(self.read(handle, buffer, requested, ctypes.byref(count), None),
                       "Resource read failed")
            if not count.value:
                raise FileSafetyError("Unexpected end of resource")
            data.extend(buffer.raw[:count.value])
        count = wintypes.DWORD()
        self.check(self.read(handle, buffer, 1, ctypes.byref(count), None),
                   "Resource EOF check failed")
        if count.value or self.inspect(handle, False).size != size:
            raise FileSafetyError("Resource size changed")
        return bytes(data)

    def write_exact(self, handle: int, data: bytes) -> None:
        for offset in range(0, len(data), _CHUNK):
            chunk = data[offset:offset + _CHUNK]
            buffer = ctypes.create_string_buffer(chunk)
            count = wintypes.DWORD()
            self.check(self.write(handle, buffer, len(chunk), ctypes.byref(count), None),
                       "Package write failed")
            if count.value != len(chunk):
                raise FileSafetyError("Short package write")
        self.check(self.flush(handle), "Package flush failed")
        if self.inspect(handle, False).size != len(data):
            raise FileSafetyError("Package size mismatch")

    def rewind(self, handle: int) -> None:
        self.check(self.seek(handle, 0, None, 0), "Package rewind failed")

    def rename_no_replace(self, handle: int, destination: Path) -> None:
        # Native FileRenameInformation, simple name, RootDirectory NULL:
        # same-directory rename of the owned handle. ReplaceIfExists is false.
        name = destination.name.encode("utf-16-le")
        size = ctypes.sizeof(_RenameInfo) + len(name) + 2
        buffer = ctypes.create_string_buffer(size)
        info = _RenameInfo.from_buffer(buffer)
        info.flags = 0
        info.root = None
        info.length = len(name)
        ctypes.memmove(ctypes.addressof(buffer) + _RenameInfo.name.offset,
                       name, len(name))
        result = _IoStatusBlock()
        status = self.rename(handle, ctypes.byref(result), buffer, size, 10)
        if status != 0 or result.status_or_pointer not in (None, 0):
            # The source was opened synchronously, without overlapped I/O.
            raise FileSafetyError(
                f"Atomic publication refused (NTSTATUS 0x{status & 0xffffffff:08x})")
        actual = ctypes.create_unicode_buffer(32768)
        count = self.final_path(handle, actual, len(actual), 0)
        if not 0 < count < len(actual) or not actual.value.startswith("\\\\?\\"):
            raise FileSafetyError("Cannot verify published handle path")
        published = actual.value[4:]
        if (ntpath.normcase(published) != ntpath.normcase(str(destination)) or
                ntpath.basename(published) != destination.name):
            raise FileSafetyError("Publication handle path does not match exactly")

    def delete_owned(self, handle: int) -> None:
        info = _DispositionInfo(True)
        self.check(self.set_info(handle, 4, ctypes.byref(info), ctypes.sizeof(info)),
                   "Owned temporary package cleanup failed")


def locked_directory(raw: os.PathLike[str] | str, stack: ExitStack) -> tuple[_Api, Path]:
    """Lock root and every ancestor in order, without resolving links."""
    api = _Api()
    value = os.fspath(raw)
    if not isinstance(value, str) or len(value) > 240 or not re.fullmatch(r"[A-Za-z]:\\.*", value):
        raise FileSafetyError("An absolute local drive path is required")
    # Reject ambiguous names before Windows has an opportunity to normalize.
    parts = value[3:].split("\\")
    if parts == [""]:
        parts = []
    if any(not part or part in (".", "..") or part.endswith((".", " ")) or
           any(c in part for c in '<>:"/|?*\x00') for part in parts):
        raise FileSafetyError("Ambiguous or unsafe directory path")
    path = Path(PureWindowsPath(value[:3]))
    api.require_ntfs(str(path))
    root_handle = api.lock_existing(path, True, stack)
    root_volume = api.inspect(root_handle, True).volume
    for part in parts:
        path = path / part
        handle = api.lock_existing(path, True, stack)
        if api.inspect(handle, True).volume != root_volume:
            raise FileSafetyError("Directory crosses local volume boundary")
    return api, path






