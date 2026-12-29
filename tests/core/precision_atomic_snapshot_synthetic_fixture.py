# SPDX-License-Identifier: GPL-3.0-or-later
"""Fixed synthetic trusted atomic writer (not Blender)."""
import ctypes
from ctypes import wintypes
import hashlib
import json
import os
from pathlib import Path
import sys
import time

mode=sys.argv[1]
folder=Path("snapshot-output")
temp=folder/"snapshot.blend@"
final=folder/"snapshot.blend"
cache=Path("extensions/.cache/compat.dat")
data=b"synthetic exact atomic snapshot"

def set_exact_current_user_owner(path):
    """Test-only owner correction on a file just created by this fixed writer.
    No token privileges or DACL changes; no supplied SID/path or group owner.
    """
    if path not in (temp, cache):
        raise RuntimeError("Synthetic writer refuses unrelated owner target")
    adv = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    def bind(lib, name, args, result):
        f = getattr(lib, name); f.argtypes = args; f.restype = result; return f
    ptr = ctypes.c_void_p
    get_proc = bind(kernel, "GetCurrentProcess", [], wintypes.HANDLE)
    close = bind(kernel, "CloseHandle", [wintypes.HANDLE], wintypes.BOOL)
    open_token = bind(adv, "OpenProcessToken", [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)], wintypes.BOOL)
    token_info = bind(adv, "GetTokenInformation", [wintypes.HANDLE, ctypes.c_int, ptr, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)], wintypes.BOOL)
    initialize = bind(adv, "InitializeSecurityDescriptor", [ptr, wintypes.DWORD], wintypes.BOOL)
    set_owner = bind(adv, "SetSecurityDescriptorOwner", [ptr, ptr, wintypes.BOOL], wintypes.BOOL)
    set_file_security = bind(adv, "SetFileSecurityW", [wintypes.LPCWSTR, wintypes.DWORD, ptr], wintypes.BOOL)
    token = wintypes.HANDLE()
    if not open_token(get_proc(), 0x0008, ctypes.byref(token)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        needed = wintypes.DWORD()
        if token_info(token, 1, None, 0, ctypes.byref(needed)) or ctypes.get_last_error() != 122 or not 0 < needed.value <= 65536:
            raise RuntimeError("Cannot size synthetic token user")
        user = ctypes.create_string_buffer(needed.value)
        if not token_info(token, 1, user, len(user), ctypes.byref(needed)):
            raise ctypes.WinError(ctypes.get_last_error())
        sid = ctypes.cast(user, ctypes.POINTER(ptr)).contents
        # Absolute SECURITY_DESCRIPTOR, pointer-aligned and larger than the
        # documented minimum on supported 32/64-bit Windows.
        descriptor = (ptr * 8)()
        if not initialize(descriptor, 1) or not set_owner(descriptor, sid, False):
            raise ctypes.WinError(ctypes.get_last_error())
        if not set_file_security(str(path), 0x00000001, descriptor):
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        if not close(token):
            raise ctypes.WinError(ctypes.get_last_error())

if mode!="missing":
    with temp.open("xb") as out:
        out.write(data)
        if mode=="oversize":out.truncate(64*1024*1024+1)
    if mode!="default-owner":set_exact_current_user_owner(temp)
    if mode!="leftover":
        os.replace(temp,final)
if mode=="extra":(folder/"unknown.bin").write_bytes(b"preserve")
if mode=="hardlink":os.link(final,folder/"extra-link")
if mode=="hardlink-only":
    os.link(final,Path("inputs")/"other")
if mode=="cache":cache.write_bytes(b"opaque cache");set_exact_current_user_owner(cache)
if mode=="cache-extra":cache.with_name("unexpected").write_bytes(b"preserve")
if mode=="cache-large":cache.write_bytes(b"x"*1025);set_exact_current_user_owner(cache)
if mode=="nonzero":raise SystemExit(7)
if mode=="sleep":time.sleep(30)
doc={"schema":"asset-assistant/precision-atomic-snapshot-receipt-v1",
     "source_sha256":"1"*64,"ownership_sha256":"2"*64,"content_sha256":"3"*64,
     "snapshot_sha256":hashlib.sha256(data).hexdigest() if mode!="wrong" else "0"*64,
     "snapshot_size":len(data),"fixture_only":True}
print("AA_PRECISION_SNAPSHOT "+json.dumps(doc,sort_keys=True,separators=(",",":")),flush=True)
