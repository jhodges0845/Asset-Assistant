# SPDX-License-Identifier: GPL-3.0-or-later
"""Disposable GitHub-hosted Windows standard-user precision CI trial.

This is a trial, not a replacement for the existing required Windows check.
Never invoke this script on a personal PC or a self-hosted runner.
"""
import ctypes as C
from ctypes import wintypes as W
import hashlib
import json
import os
import re
from pathlib import Path
import secrets
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import winreg

if sys.platform != "win32":
    raise SystemExit("Windows hosted trial only")

K = C.WinDLL("kernel32", use_last_error=True)
A = C.WinDLL("advapi32", use_last_error=True)
N = C.WinDLL("netapi32", use_last_error=True)
U = C.WinDLL("userenv", use_last_error=True)
P = C.c_void_p
DWORD = W.DWORD
SIZE = C.c_size_t
QWORD = C.c_uint64
LONGLONG = C.c_int64
BOOL = W.BOOL

MODULES = (
    "precision_win32_io", "precision_package_io", "precision_owned_job_win32",
    "precision_synthetic_supervisor", "precision_owned_scratch_win32",
    "precision_owned_scratch", "precision_scalar_synthetic_supervisor",
    "precision_owned_job_guard", "precision_system_root",
    "precision_atomic_snapshot_synthetic_supervisor",
    "precision_snapshot_receipt", "precision_avian_owned_work",
)
EXPECTED_TESTS = 174
TRIAL_WALL_SECONDS = 180
TRIAL_PREACCOUNT_SECONDS = 120
TRIAL_POSTCOPY_SECONDS = 45
TRIAL_PIP_CUTOFF_SECONDS = 210
TRIAL_LAUNCH_CUTOFF_SECONDS = 300
TRIAL_POSTCHECK_CUTOFF_SECONDS = 540
TRIAL_JOB_MEMORY_BYTES = 2 * 1024 ** 3


class TrialError(RuntimeError):
    """Only fixed non-sensitive error messages may be printed."""


def require(value, message):
    if not value:
        raise TrialError(message)


def api(lib, name, args, result):
    fn = getattr(lib, name)
    fn.argtypes, fn.restype = args, result
    return fn


close = api(K, "CloseHandle", [P], BOOL)
current_process = api(K, "GetCurrentProcess", [], P)
current_thread = api(K, "GetCurrentThread", [], P)
open_process_token = api(A, "OpenProcessToken", [P, DWORD, C.POINTER(P)], BOOL)
open_thread_token = api(A, "OpenThreadToken", [P, DWORD, BOOL, C.POINTER(P)], BOOL)
token_info = api(A, "GetTokenInformation", [P, DWORD, P, DWORD, C.POINTER(DWORD)], BOOL)
sid_len = api(A, "GetLengthSid", [P], DWORD)
is_well_known = api(A, "IsWellKnownSid", [P, DWORD], BOOL)
lookup_account = api(A, "LookupAccountNameW", [W.LPCWSTR, W.LPCWSTR, P, C.POINTER(DWORD),
                                                W.LPWSTR, C.POINTER(DWORD), C.POINTER(DWORD)], BOOL)
convert_sid = api(A, "ConvertSidToStringSidW", [P, C.POINTER(P)], BOOL)
local_free = api(K, "LocalFree", [P], P)
get_named_security = api(A, "GetNamedSecurityInfoW", [W.LPCWSTR, DWORD, DWORD,
                         C.POINTER(P), C.POINTER(P), C.POINTER(P), C.POINTER(P),
                         C.POINTER(P)], DWORD)
get_security_control = api(A, "GetSecurityDescriptorControl",
                           [P, C.POINTER(W.WORD), C.POINTER(DWORD)], BOOL)
get_acl_info = api(A, "GetAclInformation", [P, P, DWORD, C.c_int], BOOL)
get_ace = api(A, "GetAce", [P, DWORD, C.POINTER(P)], BOOL)
create_well_known_sid = api(A, "CreateWellKnownSid", [DWORD, P, P, C.POINTER(DWORD)], BOOL)
convert_sddl = api(A, "ConvertStringSecurityDescriptorToSecurityDescriptorW",
                   [W.LPCWSTR, DWORD, C.POINTER(P), C.POINTER(DWORD)], BOOL)
valid_descriptor = api(A, "IsValidSecurityDescriptor", [P], BOOL)
descriptor_length = api(A, "GetSecurityDescriptorLength", [P], DWORD)
descriptor_owner = api(A, "GetSecurityDescriptorOwner", [P, C.POINTER(P), C.POINTER(BOOL)], BOOL)
descriptor_dacl = api(A, "GetSecurityDescriptorDacl",
                      [P, C.POINTER(BOOL), C.POINTER(P), C.POINTER(BOOL)], BOOL)


class ScratchSecurityAttributes(C.Structure):
    _fields_ = [("length", DWORD), ("descriptor", P), ("inherit_handle", BOOL)]


create_directory = api(K, "CreateDirectoryW",
                       [W.LPCWSTR, C.POINTER(ScratchSecurityAttributes)], BOOL)


class SidAttr(C.Structure):
    _fields_ = [("sid", P), ("attributes", DWORD)]


class TokenGroups(C.Structure):
    _fields_ = [("count", DWORD), ("first", SidAttr)]


def no_thread_token():
    h = P()
    if open_thread_token(current_thread(), 8, True, C.byref(h)):
        close(h)
        raise TrialError("Thread impersonation is unsupported")
    require(C.get_last_error() == 1008, "Cannot establish absence of thread token")


def variable_token_info(h, kind):
    needed = DWORD()
    require(not token_info(h, kind, None, 0, C.byref(needed))
            and C.get_last_error() == 122 and 0 < needed.value < 1024 * 1024,
            "Cannot size token field")
    value = C.create_string_buffer(needed.value)
    require(token_info(h, kind, value, len(value), C.byref(needed)),
            "Cannot read token field")
    return value


def fixed_token_dword(h, kind):
    value, returned = DWORD(), DWORD()
    require(token_info(h, kind, C.byref(value), C.sizeof(value), C.byref(returned))
            and returned.value == C.sizeof(value), "Cannot read fixed token field")
    return value.value


def identity(process):
    h = P()
    require(open_process_token(process, 8, C.byref(h)), "Cannot query process token")
    try:
        user, owner = variable_token_info(h, 1), variable_token_info(h, 4)
        user_p, owner_p = P.from_buffer(user), P.from_buffer(owner)
        require(user_p.value and owner_p.value, "Token owner or user missing")
        user_bytes = C.string_at(user_p, sid_len(user_p))
        owner_bytes = C.string_at(owner_p, sid_len(owner_p))
        group_buf = variable_token_info(h, 2)
        count = DWORD.from_buffer(group_buf).value
        off = TokenGroups.first.offset
        require(count <= 8192 and off + count * C.sizeof(SidAttr) <= len(group_buf),
                "Token group inventory invalid")
        groups = (SidAttr * count).from_buffer(group_buf, off)
        admin_enabled = any(is_well_known(g.sid, 26) and g.attributes & 4 for g in groups)
        elevated = fixed_token_dword(h, 20)
        require(elevated in (0, 1), "Invalid elevation state")
        return user_bytes, {
            "owner_eq_user": owner_bytes == user_bytes,
            "elevated": bool(elevated),
            "admin_enabled": bool(admin_enabled),
            "primary": fixed_token_dword(h, 8) == 1,
        }
    finally:
        close(h)


def sid_bytes(pointer):
    require(pointer and 8 <= sid_len(pointer) <= 68, "Invalid security SID")
    return C.string_at(pointer, sid_len(pointer))


def well_known_sid(kind):
    size = DWORD(68)
    data = C.create_string_buffer(size.value)
    require(create_well_known_sid(kind, None, data, C.byref(size)),
            "Cannot resolve well-known SID")
    return sid_bytes(data)


def assert_access(path, parent_sid, child_sid, writable=False, protected=False):
    # Exact effective allow-list and inheritance on *only* our isolated scratch.
    system_sid = well_known_sid(22)  # WinLocalSystemSid
    allowed = {parent_sid: 0x001F01FF, system_sid: 0x001F01FF,
               child_sid: 0x001301BF if writable else 0x001200A9}
    owner, dacl, descriptor = P(), P(), P()
    status = get_named_security(str(path), 1, 0x1 | 0x4, C.byref(owner), None,
                                C.byref(dacl), None, C.byref(descriptor))
    try:
        require(status == 0 and owner.value and dacl.value and descriptor.value,
                "Cannot read isolated trial DACL")
        require(sid_bytes(owner) != child_sid, "Child owns protected input or result root")
        control, revision = W.WORD(), DWORD()
        require(get_security_control(descriptor, C.byref(control), C.byref(revision)),
                "Cannot read isolated DACL control")
        require(not protected or bool(control.value & 0x1000),
                "Isolated root DACL is not protected")
        info = (DWORD * 3)()
        require(get_acl_info(dacl, info, C.sizeof(info), 2) and 1 <= info[0] <= 12,
                "Cannot inspect exact isolated DACL ACE count")
        seen = {key: 0 for key in allowed}
        for index in range(info[0]):
            ace = P()
            require(get_ace(dacl, index, C.byref(ace)) and ace.value,
                    "Cannot inspect isolated DACL entry")
            typ, flags = C.c_ubyte.from_address(ace.value).value, C.c_ubyte.from_address(ace.value + 1).value
            size = W.WORD.from_address(ace.value + 2).value
            require(typ == 0 and size >= 16 and not flags & 8,
                    "Unexpected isolated DACL ACE type or inheritance-only entry")
            who = sid_bytes(P(ace.value + 8))
            require(len(who) + 8 <= size and who in allowed,
                    "Unexpected isolated DACL principal")
            mask = DWORD.from_address(ace.value + 4).value
            require(mask != 0 and not mask & ~allowed[who],
                    "Isolated DACL grants unexpected access")
            seen[who] |= mask
        require(seen == allowed, "Isolated DACL does not grant exact expected access")
    finally:
        if descriptor.value:
            local_free(descriptor)


def phase_check(deadline, message="Isolated trial phase exceeded reserved wall time"):
    require(time.monotonic() < deadline, message)


def verify_readonly_tree(root, parent_sid, child_sid, deadline):
    for parent, dirs, files in os.walk(root, followlinks=False):
        phase_check(deadline)
        parent = Path(parent)
        ensure_regular(parent, True)
        assert_access(parent, parent_sid, child_sid)
        for name in dirs:
            phase_check(deadline)
            ensure_regular(parent / name, True)
        for name in files:
            phase_check(deadline)
            leaf = parent / name
            ensure_regular(leaf)
            assert_access(leaf, parent_sid, child_sid)
    phase_check(deadline)


def account_sid(domain, name, absent_ok=False):
    full = domain + "\\" + name
    size, chars, kind = DWORD(), DWORD(), DWORD()
    ok = lookup_account(None, full, None, C.byref(size), None, C.byref(chars), C.byref(kind))
    if not ok and C.get_last_error() == 1332 and absent_ok:
        return None
    require(not ok and C.get_last_error() == 122 and 0 < size.value < 4096
            and 0 < chars.value < 4096, "Cannot size exact account lookup")
    buf, domain_buf = C.create_string_buffer(size.value), C.create_unicode_buffer(chars.value)
    require(lookup_account(None, full, buf, C.byref(size), domain_buf,
                           C.byref(chars), C.byref(kind)), "Cannot resolve exact account")
    require(kind.value == 1 and domain_buf.value.casefold() == domain.casefold(),
            "Account lookup did not resolve exact local user")
    return bytes(buf.raw[:size.value])


def sid_text(sid):
    buf = C.create_string_buffer(sid)
    value = P()
    require(convert_sid(buf, C.byref(value)), "Cannot format exact SID")
    try:
        return C.wstring_at(value)
    finally:
        local_free(value)


class UserInfo1(C.Structure):
    _fields_ = [
        ("name", W.LPWSTR), ("password", P), ("password_age", DWORD),
        ("priv", DWORD), ("home", W.LPWSTR), ("comment", W.LPWSTR),
        ("flags", DWORD), ("script", W.LPWSTR),
    ]


net_add = api(N, "NetUserAdd", [W.LPCWSTR, DWORD, P, C.POINTER(DWORD)], DWORD)
net_del = api(N, "NetUserDel", [W.LPCWSTR, W.LPCWSTR], DWORD)
delete_profile = api(U, "DeleteProfileW", [W.LPCWSTR, W.LPCWSTR, W.LPCWSTR], BOOL)


def password_buffer():
    # Build only a mutable native character buffer; no full Python string or CLI secret.
    result = C.create_unicode_buffer(41)
    for index, char in enumerate("Aa1!"):
        result[index] = char
    alphabet = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789!@#%+="
    for index in range(4, 40):
        result[index] = secrets.choice(alphabet)
    return result


def zero_password(value):
    C.memset(C.addressof(value), 0, C.sizeof(value))


class StartupInfo(C.Structure):
    _fields_ = [
        ("cb", DWORD), ("reserved", W.LPWSTR), ("desktop", W.LPWSTR),
        ("title", W.LPWSTR), ("x", DWORD), ("y", DWORD),
        ("x_size", DWORD), ("y_size", DWORD), ("x_count", DWORD),
        ("y_count", DWORD), ("fill", DWORD), ("flags", DWORD),
        ("show", W.WORD), ("reserved2_size", W.WORD), ("reserved2", P),
        ("stdin", P), ("stdout", P), ("stderr", P),
    ]


class ProcessInfo(C.Structure):
    _fields_ = [("process", P), ("thread", P), ("pid", DWORD), ("tid", DWORD)]


class BasicLimit(C.Structure):
    _fields_ = [
        ("per_process", LONGLONG), ("per_job", LONGLONG), ("flags", DWORD),
        ("min_ws", SIZE), ("max_ws", SIZE), ("active_limit", DWORD),
        ("affinity", SIZE), ("priority", DWORD), ("scheduling", DWORD),
    ]


class IoCounters(C.Structure):
    _fields_ = [(name, QWORD) for name in ("reads", "writes", "other",
                                          "read_bytes", "write_bytes", "other_bytes")]


class ExtendedLimit(C.Structure):
    _fields_ = [("basic", BasicLimit), ("io", IoCounters),
                ("process_mem", SIZE), ("job_mem", SIZE),
                ("peak_process", SIZE), ("peak_job", SIZE)]


class Accounting(C.Structure):
    _fields_ = [(name, LONGLONG) for name in ("user", "kernel", "period_user", "period_kernel")] + [
        ("faults", DWORD), ("total", DWORD), ("active", DWORD), ("terminated", DWORD)]


create_logon = api(A, "CreateProcessWithLogonW", [W.LPCWSTR, W.LPCWSTR, P, DWORD,
                    W.LPCWSTR, W.LPWSTR, DWORD, P, W.LPCWSTR, C.POINTER(StartupInfo),
                    C.POINTER(ProcessInfo)], BOOL)
create_job = api(K, "CreateJobObjectW", [P, W.LPCWSTR], P)
set_job = api(K, "SetInformationJobObject", [P, C.c_int, P, DWORD], BOOL)
query_job = api(K, "QueryInformationJobObject", [P, C.c_int, P, DWORD, C.POINTER(DWORD)], BOOL)
assign_job = api(K, "AssignProcessToJobObject", [P, P], BOOL)
resume_thread = api(K, "ResumeThread", [P], DWORD)
wait = api(K, "WaitForSingleObject", [P, DWORD], DWORD)
exit_code = api(K, "GetExitCodeProcess", [P, C.POINTER(DWORD)], BOOL)
terminate_job = api(K, "TerminateJobObject", [P, W.UINT], BOOL)
terminate_process = api(K, "TerminateProcess", [P, W.UINT], BOOL)
query_image = api(K, "QueryFullProcessImageNameW", [P, DWORD, W.LPWSTR, C.POINTER(DWORD)], BOOL)
create_file = api(K, "CreateFileW", [W.LPCWSTR, DWORD, DWORD, P, DWORD, DWORD, P], P)

class FindData(C.Structure):
    _fields_ = [("attributes", DWORD), ("created", W.FILETIME), ("accessed", W.FILETIME),
                ("written", W.FILETIME), ("size_high", DWORD), ("size_low", DWORD),
                ("reparse_tag", DWORD), ("reserved", DWORD),
                ("name", W.WCHAR * 260), ("alternate", W.WCHAR * 14)]


find_first_file = api(K, "FindFirstFileW", [W.LPCWSTR, C.POINTER(FindData)], P)
find_close = api(K, "FindClose", [P], BOOL)


def job_accounting(job):
    result = Accounting()
    require(query_job(job, 1, C.byref(result), C.sizeof(result), None),
            "Cannot query job accounting")
    return result


def ensure_regular(path, directory=False):
    st = path.lstat()
    require(not st.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT,
            "Unexpected reparse point in isolated trial")
    require(stat.S_ISDIR(st.st_mode) if directory else stat.S_ISREG(st.st_mode),
            "Unexpected trial file type")


def box_identity(path):
    ensure_regular(path, True)
    data = path.lstat()
    require(data.st_ino != 0, "Cannot establish exact isolated directory identity")
    return data.st_dev, data.st_ino


def verify_result_ancestry(root, root_identity, output, output_identity):
    require(root.is_absolute() and output.parent == root and output.name == "result",
            "Unexpected result ancestry")
    for item in tuple(reversed(root.parents)) + (root, output):
        ensure_regular(item, True)
    require(root.resolve(strict=True) == root and output.resolve(strict=True) == output
            and box_identity(root) == root_identity and box_identity(output) == output_identity,
            "Trial result ancestry or identity changed")


def read_result(root, root_id, output, output_id, name, max_bytes, optional=False):
    # Child is already gone, exact isolated result root is still present. Never
    # follow a reparse point or read arbitrarily large/unexpected result bytes.
    verify_result_ancestry(root, root_id, output, output_id)
    require(Path(name).name == name and 0 < max_bytes <= 2 * 1024 ** 2,
            "Unexpected result read request")
    path = output / name
    try:
        initial = path.lstat()
    except FileNotFoundError:
        require(optional, "Expected bounded result missing")
        return None
    ensure_regular(path)
    require(path.resolve(strict=True) == path and initial.st_nlink == 1
            and 0 < initial.st_size <= max_bytes, "Invalid bounded result leaf")
    signature = lambda st: (st.st_dev, st.st_ino, st.st_size, st.st_nlink,
                            st.st_mtime_ns, st.st_file_attributes)
    with path.open("rb") as stream:
        opened = os.fstat(stream.fileno())
        require(signature(opened) == signature(initial), "Result identity changed at open")
        data = stream.read(max_bytes + 1)
        require(len(data) == initial.st_size and len(data) <= max_bytes
                and signature(os.fstat(stream.fileno())) == signature(initial),
                "Result size or identity changed at read")
    require(signature(path.lstat()) == signature(initial), "Result identity changed after read")
    verify_result_ancestry(root, root_id, output, output_id)
    return data


def verify_cleanup_tree(root, expected_identity, max_entries=100000):
    require(box_identity(root) == expected_identity and root.resolve(strict=True) == root,
            "Scratch identity changed before cleanup")
    count = 0
    for parent, dirs, files in os.walk(root, followlinks=False):
        here = Path(parent)
        ensure_regular(here, True)
        require(here.resolve(strict=True) == here and (here == root or root in here.parents),
                "Scratch cleanup ancestry changed")
        for name in dirs + files:
            leaf = here / name
            ensure_regular(leaf, name in dirs)
            require(leaf.resolve(strict=True) == leaf and root in leaf.parents,
                    "Scratch cleanup leaf ancestry changed")
            count += 1
            require(count <= max_entries, "Unexpected scratch cleanup inventory size")


def digest(path):
    ensure_regular(path)
    with path.open("rb") as fh:
        return hashlib.file_digest(fh, "sha256").hexdigest()


def inventory(root, deadline, byte_limit=512 * 1024 ** 2):
    ensure_regular(root, True)
    result = {"files": {}, "directories": ["."]}
    total, entries = 0, 0
    for parent, dirs, files in os.walk(root, followlinks=False):
        phase_check(deadline)
        parent = Path(parent)
        for name in dirs:
            phase_check(deadline)
            leaf = parent / name
            ensure_regular(leaf, True)
            result["directories"].append(leaf.relative_to(root).as_posix())
            entries += 1
            require(entries <= 20000, "Input inventory entry cap exceeded")
        for name in files:
            phase_check(deadline)
            leaf = parent / name
            ensure_regular(leaf)
            size = leaf.lstat().st_size
            total += size
            entries += 1
            require(0 <= size <= 64 * 1024 ** 2 and total <= byte_limit and entries <= 20000,
                    "Input inventory byte or entry cap exceeded")
            result["files"][leaf.relative_to(root).as_posix()] = digest(leaf)
    result["directories"].sort()
    phase_check(deadline)
    return result


def directory_identities(root, deadline):
    # In addition to the directory inventory, preserve each original physical
    # directory identity; empty-directory replacement is not invisible.
    result = {".": box_identity(root)}
    for parent, dirs, _ in os.walk(root, followlinks=False):
        phase_check(deadline)
        parent = Path(parent)
        for name in dirs:
            phase_check(deadline)
            leaf = parent / name
            result[leaf.relative_to(root).as_posix()] = box_identity(leaf)
    phase_check(deadline)
    return result


def checked_command(argv, **kwargs):
    result = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            check=False, **kwargs)
    require(result.returncode == 0, "Required isolated preparation command failed")
    return result.stdout


def host_guard():
    # These are required in addition to the explicit workflow job condition.
    require(os.environ.get("GITHUB_ACTIONS") == "true"
            and os.environ.get("GITHUB_EVENT_NAME") == "pull_request"
            and os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted"
            and os.environ.get("RUNNER_OS") == "Windows",
            "Trial requires disposable GitHub-hosted Windows pull_request runner")
    require(sys.version_info[:2] == (3, 12) and sys.prefix == sys.base_prefix,
            "Trial requires pinned setup-python 3.12 runtime")
    no_thread_token()


def acl(root, parent_sid, child_sid, result_dir, deadline):
    # Change only newly-created and uniquely-owned trial paths, never existing system paths.
    phase_check(deadline)
    system = Path(os.environ["SystemRoot"]) / "System32" / "icacls.exe"
    ensure_regular(system)
    parent, child = sid_text(parent_sid), sid_text(child_sid)

    def bounded_acl(args):
        phase_check(deadline)
        remaining = deadline - time.monotonic()
        require(remaining > 0, "No remaining isolated ACL wall budget")
        try:
            checked_command([str(system)] + args, timeout=min(20, remaining))
        except subprocess.TimeoutExpired:
            raise TrialError("Isolated ACL operation exceeded remaining wall budget") from None
        phase_check(deadline)

    bounded_acl([str(root), "/inheritance:r", "/grant:r",
                 "*S-1-5-18:(OI)(CI)F", "*" + parent + ":(OI)(CI)F",
                 "*" + child + ":(OI)(CI)RX"])
    phase_check(deadline)
    result_dir.mkdir()
    bounded_acl([str(result_dir), "/grant:r", "*" + child + ":(OI)(CI)M"])
    phase_check(deadline)


def co_deadline():
    phase_check(CHECKOUT_DEADLINE, "Checkout proof exceeded reserved aggregate wall time")


def co_call(*args, allowed=(0,), input_bytes=None):
    co_deadline()
    remaining = CHECKOUT_DEADLINE - time.monotonic()
    require(remaining > 0, "Checkout Git call has no remaining wall budget")
    try:
        result = subprocess.run([str(CHECKOUT_GIT_EXE), "--no-pager", *args],
                                cwd=CHECKOUT_ROOT, env=CHECKOUT_GIT_ENV,
                                input=input_bytes, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                timeout=min(30, remaining), check=False)
    except subprocess.TimeoutExpired:
        raise TrialError("Checkout Git inspection exceeded its remaining wall budget") from None
    co_deadline()
    require(result.returncode in allowed and len(result.stdout) <= 16 * 1024 ** 2,
         "Read-only bounded Git inspection failed")
    return result.returncode, result.stdout


def co_safe_git_environment():
    # Same trusted installed Git and standard user configuration, but no inherited
    # GIT_CONFIG/INDEX/WORKTREE/TRACE etc. override or credential environment.
    require(not any(key.upper().startswith("GIT_") and key.upper() not in
                 ("GIT_OPTIONAL_LOCKS", "GIT_TERMINAL_PROMPT") for key in os.environ),
         "Unexpected Git environment override")
    exe_name = shutil.which("git")
    require(exe_name is not None, "Installed Git executable unavailable")
    exe = Path(exe_name)
    require(exe.is_absolute() and exe.resolve(strict=True) == exe and CHECKOUT_ROOT not in exe.parents,
         "Installed Git executable identity unsupported")
    for parent in exe.parents:
        co_safe_stat(parent, True)
    co_safe_stat(exe)
    keys = ("SystemRoot", "WINDIR", "SYSTEMDRIVE", "ComSpec", "USERPROFILE",
            "HOME", "HOMEDRIVE", "HOMEPATH", "TEMP", "TMP", "LOCALAPPDATA", "APPDATA",
            "PATHEXT")
    env = {key: os.environ[key] for key in keys if key in os.environ}
    env["PATH"] = str(exe.parent) + ";" + str(Path(os.environ["SystemRoot"]) / "System32")
    env["GIT_OPTIONAL_LOCKS"] = "0"  # status may not refresh/write index
    env["GIT_TERMINAL_PROMPT"] = "0"
    return exe, env


def co_text(value):
    return value.decode("utf-8", errors="strict")


def co_git_hash(data):
    return hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()


def co_known_path(name):
    rel = Path(name)
    require(rel.parts and not rel.is_absolute() and not rel.drive
         and all(p.casefold() not in ("..", ".git") and p.rstrip(" .") == p
                 and ":" not in p for p in rel.parts), "Invalid tracked repository path")
    return CHECKOUT_ROOT / rel


def co_safe_stat(path, directory=False):
    st = path.lstat()
    require(not st.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT,
         "Unexpected tracked reparse point")
    require(stat.S_ISDIR(st.st_mode) if directory else stat.S_ISREG(st.st_mode),
         "Unexpected tracked file type")
    return st


def co_signature(st):
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_nlink


def co_verify_all_worktree_paths(index):
    result = {}
    for name in index:
        co_deadline()
        path = co_known_path(name)
        # Walk each ancestor without following reparse points; if an intersecting
        # tracked directory is absent, classify its leaf as safely absent.
        current = CHECKOUT_ROOT
        absents = False
        for part in path.relative_to(CHECKOUT_ROOT).parts[:-1]:
            current = current / part
            try:
                co_safe_stat(current, True)
            except FileNotFoundError:
                absents = True
                break
            require(current.resolve(strict=True) == current, "Noncanonical tracked ancestor")
        if absents:
            result[name] = None
            continue
        try:
            st = co_safe_stat(path)
        except FileNotFoundError:
            result[name] = None
            continue
        require(path.resolve(strict=True) == path and st.st_nlink == 1
             and st.st_size <= 16 * 1024 ** 2, "Tracked file safety/size bound failed")
        result[name] = co_signature(st)
    return result


def co_read_worktree(path, expected):
    co_deadline()
    for parent in reversed(path.parents):
        co_safe_stat(parent, True)
    first = co_safe_stat(path)
    require(path.resolve(strict=True) == path and CHECKOUT_ROOT in path.parents
         and first.st_nlink == 1 and first.st_size <= 16 * 1024 ** 2,
         "Tracked worktree read exceeded bounded identity")
    require(co_signature(first) == expected, "Tracked worktree changed since prevalidation")
    with path.open("rb") as source:
        require(co_signature(os.fstat(source.fileno())) == co_signature(first), "Tracked worktree open identity changed")
        data = source.read(16 * 1024 ** 2 + 1)
        require(len(data) == first.st_size and len(data) <= 16 * 1024 ** 2
             and co_signature(os.fstat(source.fileno())) == co_signature(first), "Tracked worktree read changed")
    require(co_signature(path.lstat()) == co_signature(first), "Tracked worktree identity changed")
    co_deadline()
    return data


def co_index_and_head():
    index = {}
    for raw in co_call("ls-files", "-z", "--stage")[1].split(b"\0"):
        if not raw:
            continue
        meta, name = raw.split(b"\t", 1)
        mode, oid, stage = co_text(meta).split()
        name = co_text(name)
        co_known_path(name)
        require(mode in ("100644", "100755") and stage == "0" and name not in index,
             "Unsupported tracked index entry")
        index[name] = (mode, oid)
    head = {}
    sizes = {}
    for raw in co_call("ls-tree", "-r", "--full-tree", "-l", "-z", "HEAD")[1].split(b"\0"):
        if not raw:
            continue
        meta, name = raw.split(b"\t", 1)
        mode, kind, oid, size_text = co_text(meta).split()
        name = co_text(name)
        co_known_path(name)
        require(kind == "blob" and mode in ("100644", "100755") and name not in head,
             "Unsupported tracked HEAD entry")
        head[name] = (mode, oid)
        size = int(size_text)
        require(0 <= size <= 16 * 1024 ** 2, "Tracked object size unsupported")
        sizes[name] = size
    require(index == head and len(index) == 633 and
            sum(sizes.values()) + 100 * len(index) <= 16 * 1024 ** 2,
            "Tracked index/HEAD or exact inventory bound mismatch")
    return index, sizes


def co_eol_rows(index):
    result = {}
    for raw in co_call("ls-files", "--eol", "-z")[1].split(b"\0"):
        if not raw:
            continue
        meta, name = raw.split(b"\t", 1)
        name = co_text(name)
        require(name in index and name not in result, "Unexpected tracked EOL entry")
        tokens = co_text(meta).strip().split()
        safe = {"i/lf","i/crlf","i/mixed","i/-text","i/none","i/",
                "w/lf","w/crlf","w/mixed","w/-text","w/none","w/",
                "attr/","attr/text","attr/-text","attr/text=auto",
                "eol=lf","eol=crlf"}
        result[name] = [t if t in safe else "other" for t in tokens]
    require(set(result) == set(index), "Tracked EOL inventory mismatch")
    return result


def co_dirty_rows(index):
    status = co_call("status", "--porcelain=v1", "-z", "--untracked-files=no")[1]
    fields = status.split(b"\0")
    dirty = []
    i = 0
    while i < len(fields):
        raw = fields[i]
        i += 1
        if not raw:
            continue
        require(len(raw) >= 4 and raw[2:3] == b" ", "Invalid tracked status entry")
        code, name = co_text(raw[:2]), co_text(raw[3:])
        require(name in index and all(c in " MTADRCU" for c in code),
             "Unexpected tracked status path or type")
        previous = None
        if "R" in code or "C" in code:
            require(i < len(fields), "Missing tracked rename source")
            previous = co_text(fields[i]); i += 1
            require(previous in index, "Unexpected tracked rename source")
        dirty.append((code, name, previous))
    require(len(dirty) <= 1000, "Tracked status exceeds bounded diagnostic")
    return dirty


def co_all_attributes(index):
    keys = ("text", "eol", "filter", "working-tree-encoding", "ident", "crlf")
    names = b"".join(name.encode("utf-8") + b"\0" for name in index)
    raw = co_call("check-attr", "-z", "--stdin", *keys, input_bytes=names)[1]
    vals = [co_text(v) for v in raw.split(b"\0")[:-1]]
    require(len(vals) == len(index) * len(keys) * 3, "Unexpected Git attributes inventory")
    result = {name: {} for name in index}
    for i in range(0, len(vals), 3):
        path, key, value = vals[i:i+3]
        require(path in index and key in keys and key not in result[path],
             "Unexpected Git attribute path or duplicate")
        result[path][key] = value if value in ("set","unset","unspecified","auto","lf","crlf") else "other"
    for attrs in result.values():
        require(set(attrs) == set(keys) and attrs["filter"] in ("unspecified","unset")
             and attrs["working-tree-encoding"] in ("unspecified","unset")
             and attrs["ident"] in ("unspecified","unset")
             and attrs["crlf"] in ("unspecified","unset")
             and attrs["text"] in ("set","unset","unspecified","auto")
             and attrs["eol"] in ("lf","crlf","unspecified","unset"),
             "External filter, alternate encoding, ident or legacy crlf unsupported")
    return result


def co_config_summary():
    result = {}
    for key in ("core.autocrlf", "core.eol", "core.safecrlf", "core.filemode", "core.ignorecase",
                "core.fsmonitor"):

        code, raw = co_call("config", "--get", key, allowed=(0, 1))
        value = co_text(raw).strip().lower()
        result[key] = ("absent" if code == 1 else value
                       if value in ("true","false","input","lf","crlf","native","warn") else "other")
    require(result["core.fsmonitor"] in ("absent", "false"), "External Git fsmonitor unsupported")
    return result



# Exact hosted checkout observation run53019753228, job164169755857.
# These are intrinsic index/EOL inconsistencies; every affected working leaf
# was *already byte-identical* to the raw Git object. No worktree write or
# broad dirty tolerance is allowed.
EXACT_DIRTY_EOL = {
    "blender_adapter/__init__.py": {"mode": "100644", "index": "0f159fe028a7aa213d4c4264ece74e84c03dbe35", "bytes": 4929, "crlf": 1, "lf": 121, "clean": "7a2cfd9e22ac290e989cd322a89d335062d9f6d0", "eol": ["i/mixed", "w/mixed", "attr/text", "eol=lf"], "attrs": {"eol": "lf", "filter": "unspecified", "text": "set", "working-tree-encoding": "unspecified"}},
    "blender_adapter/precision_avian_grid_host.py": {"mode": "100644", "index": "b5cb1c4f57aca1ceaabd51875357261605ee0ef6", "bytes": 23562, "crlf": 28, "lf": 336, "clean": "9b4db9315b04a8b0c5dfd51b7a31683f6ea28ab9", "eol": ["i/mixed", "w/mixed", "attr/text", "eol=lf"], "attrs": {"eol": "lf", "filter": "unspecified", "text": "set", "working-tree-encoding": "unspecified"}},
    "blender_adapter/precision_avian_source_observer.py": {"mode": "100644", "index": "1aa9f9e011c5279dc194017afea3730b617f639c", "bytes": 24895, "crlf": 400, "lf": 0, "clean": "244bbecd54422b035754d8f00e51ce713dbb3f1c", "eol": ["i/crlf", "w/crlf", "attr/text", "eol=lf"], "attrs": {"eol": "lf", "filter": "unspecified", "text": "set", "working-tree-encoding": "unspecified"}},
    "blender_adapter/precision_neutral_observer.py": {"mode": "100644", "index": "f08e02074298b05f0636ed3dd8b796bb7c179b4c", "bytes": 14605, "crlf": 291, "lf": 24, "clean": "066a3b73db7c8fbb002d51fcbef3128a18ad4c57", "eol": ["i/mixed", "w/mixed", "attr/text", "eol=lf"], "attrs": {"eol": "lf", "filter": "unspecified", "text": "set", "working-tree-encoding": "unspecified"}},
    "object_core/precision_action_source.py": {"mode": "100644", "index": "fe01112a33c621a0f6f047b58c5c3eced2f5724d", "bytes": 13713, "crlf": 275, "lf": 0, "clean": "e3924a8dcfad57b6117c724b0522fb155e031705", "eol": ["i/crlf", "w/crlf", "attr/text", "eol=lf"], "attrs": {"eol": "lf", "filter": "unspecified", "text": "set", "working-tree-encoding": "unspecified"}},
    "object_core/precision_avian_edges.py": {"mode": "100644", "index": "1eaf13da819b36752dea32fcfa1e827f6f351cbd", "bytes": 6893, "crlf": 103, "lf": 0, "clean": "742f5a71b592a9a66964a2a84b400d40502d932d", "eol": ["i/crlf", "w/crlf", "attr/text", "eol=lf"], "attrs": {"eol": "lf", "filter": "unspecified", "text": "set", "working-tree-encoding": "unspecified"}},
    "object_core/precision_avian_owned_work.py": {"mode": "100644", "index": "fe97465cdbd07361966deb39812cd71befa58b2b", "bytes": 10845, "crlf": 4, "lf": 178, "clean": "275f4c74b07871fe57c1ecff8786e7c71d7be1b1", "eol": ["i/mixed", "w/mixed", "attr/text", "eol=lf"], "attrs": {"eol": "lf", "filter": "unspecified", "text": "set", "working-tree-encoding": "unspecified"}},
    "object_core/precision_avian_scene_trust.py": {"mode": "100644", "index": "340f326e6ee1974861f65808b263bf4de4110f9a", "bytes": 5665, "crlf": 1, "lf": 97, "clean": "3b959aecaa7e1b7ed970a40230a3a4a5a7f37202", "eol": ["i/mixed", "w/mixed", "attr/text", "eol=lf"], "attrs": {"eol": "lf", "filter": "unspecified", "text": "set", "working-tree-encoding": "unspecified"}},
    "object_core/precision_companion_dispatch.py": {"mode": "100644", "index": "7e4ba69ca73caa5f4fde5d97f23db0609e4c1009", "bytes": 4298, "crlf": 1, "lf": 99, "clean": "4698d448653be538f9285d2d2476ef44a749a30a", "eol": ["i/mixed", "w/mixed", "attr/text", "eol=lf"], "attrs": {"eol": "lf", "filter": "unspecified", "text": "set", "working-tree-encoding": "unspecified"}},
    "object_core/precision_neutral_edges.py": {"mode": "100644", "index": "22562d27364ade3d49def575c640daced7da6b0a", "bytes": 3759, "crlf": 78, "lf": 0, "clean": "c5b01043b520b23fb7c5f02f977671c1b77a0876", "eol": ["i/crlf", "w/crlf", "attr/text", "eol=lf"], "attrs": {"eol": "lf", "filter": "unspecified", "text": "set", "working-tree-encoding": "unspecified"}},
    "object_core/precision_scalar_package.py": {"mode": "100644", "index": "549e25f686653a34bb1c84a0a6a80b52a0891d62", "bytes": 9224, "crlf": 190, "lf": 0, "clean": "90c2b7d04ef6b1a838da2472a12dbb6324064a5b", "eol": ["i/crlf", "w/crlf", "attr/text", "eol=lf"], "attrs": {"eol": "lf", "filter": "unspecified", "text": "set", "working-tree-encoding": "unspecified"}},
    "scripts/test_precision_neutral_observer.py": {"mode": "100644", "index": "cc313881c6af5cd835faa71e86bd1618eb4f7cc1", "bytes": 18909, "crlf": 402, "lf": 0, "clean": "a2da8995f68ac5cb7f79e7fcdf77aa298104253b", "eol": ["i/crlf", "w/crlf", "attr/text", "eol=lf"], "attrs": {"eol": "lf", "filter": "unspecified", "text": "set", "working-tree-encoding": "unspecified"}},
    "tests/blender/test_installed_avian_source_observer.py": {"mode": "100644", "index": "0c010629a3f555ee4341e97c0f3f41964d5727d4", "bytes": 16860, "crlf": 239, "lf": 0, "clean": "2dbb9d14d1104e48d191c7a10fdca8dd0264620e", "eol": ["i/crlf", "w/crlf", "attr/text", "eol=lf"], "attrs": {"eol": "lf", "filter": "unspecified", "text": "set", "working-tree-encoding": "unspecified"}},
    "tests/core/test_avian_edge_observation_contract.py": {"mode": "100644", "index": "e7d71bd8ba288706a551273de4210e216de0fff1", "bytes": 5484, "crlf": 1, "lf": 80, "clean": "92ceb3c4aeeb21b6339532ac74515160babd0173", "eol": ["i/mixed", "w/mixed", "attr/text", "eol=lf"], "attrs": {"eol": "lf", "filter": "unspecified", "text": "set", "working-tree-encoding": "unspecified"}},
    "tests/core/test_avian_lean_host_rest_fingerprint.py": {"mode": "100644", "index": "e719e5002abd78403a8c20e21e7ed9ddbaffde00", "bytes": 15079, "crlf": 39, "lf": 0, "clean": "d3afcc3e9ffb57fbbe8f651242596b2727057a27", "eol": ["i/crlf", "w/crlf", "attr/text", "eol=lf"], "attrs": {"eol": "lf", "filter": "unspecified", "text": "set", "working-tree-encoding": "unspecified"}},
    "tests/core/test_avian_source_observation_contract.py": {"mode": "100644", "index": "e8f1c90a7f5778c4dce0f154f477b84f20574cd7", "bytes": 4629, "crlf": 79, "lf": 0, "clean": "66167cd49fbe13aa71e28491b687cb01752929ba", "eol": ["i/crlf", "w/crlf", "attr/text", "eol=lf"], "attrs": {"eol": "lf", "filter": "unspecified", "text": "set", "working-tree-encoding": "unspecified"}},
    "tests/core/test_precision_action_source.py": {"mode": "100644", "index": "2e1dae5e10ec44e2c0f46eda9650b1df6b1fa5fa", "bytes": 8904, "crlf": 167, "lf": 0, "clean": "fff748c0898683da065b6ad6115677f7cc354feb", "eol": ["i/crlf", "w/crlf", "attr/text", "eol=lf"], "attrs": {"eol": "lf", "filter": "unspecified", "text": "set", "working-tree-encoding": "unspecified"}},
    "tests/core/test_precision_companion_dispatch.py": {"mode": "100644", "index": "81669c623731607e78750ddd77da6f14eee8367f", "bytes": 7511, "crlf": 129, "lf": 0, "clean": "22e370125bdd88f2be371933618e4ccdf0f351e9", "eol": ["i/crlf", "w/crlf", "attr/text", "eol=lf"], "attrs": {"eol": "lf", "filter": "unspecified", "text": "set", "working-tree-encoding": "unspecified"}},
    "tests/core/test_precision_neutral_edge_rows_v2.py": {"mode": "100644", "index": "d2ed31eabffb71157cb0119f87eb2aaed1e0a2ba", "bytes": 3947, "crlf": 84, "lf": 0, "clean": "6b31a7f58a3b75f520a889ff4602722fbcdc6bbc", "eol": ["i/crlf", "w/crlf", "attr/text", "eol=lf"], "attrs": {"eol": "lf", "filter": "unspecified", "text": "set", "working-tree-encoding": "unspecified"}},
    "tests/core/test_precision_scalar_package.py": {"mode": "100644", "index": "598d4eb9859f38e92071c972702089d41ce9ec28", "bytes": 8495, "crlf": 159, "lf": 0, "clean": "6b7691424f6c9de4a92622f5480f3cb1e7ae5ab9", "eol": ["i/crlf", "w/crlf", "attr/text", "eol=lf"], "attrs": {"eol": "lf", "filter": "unspecified", "text": "set", "working-tree-encoding": "unspecified"}},
}
EXACT_GIT_CONFIG = {
    "core.autocrlf": "true", "core.eol": "absent", "core.filemode": "false",
    "core.fsmonitor": "absent", "core.ignorecase": "true", "core.safecrlf": "absent",
}


def co_read_raw_blobs(index, sizes):
    # One batch, bounded by the verified HEAD size inventory. No filters.
    names = list(index)
    request = b"".join(index[name][1].encode("ascii") + b"\n" for name in names)
    data = co_call("cat-file", "--batch", input_bytes=request)[1]
    limit = sum(sizes.values()) + 100 * len(index)
    require(len(data) <= limit, "Tracked raw blob batch exceeded inventory limit")
    result = {}
    pos = 0
    for name in names:
        co_deadline()
        mode, oid = index[name]
        end = data.find(b"\n", pos, pos + 100)
        require(end >= 0, "Tracked blob batch header unavailable")
        expected = (oid + " blob " + str(sizes[name])).encode("ascii")
        require(data[pos:end] == expected, "Tracked blob batch identity mismatch")
        start, finish = end + 1, end + 1 + sizes[name]
        blob = data[start:finish]
        require(len(blob) == sizes[name] and data[finish:finish+1] == b"\n"
                and co_git_hash(blob) == oid, "Exact tracked raw blob SHA mismatch")
        result[name] = (mode, oid, blob)
        pos = finish + 1
    require(pos == len(data), "Unexpected trailing tracked raw blob bytes")
    return result


def checkout_status_presence_law(dirty, expected_status):
    # No changed/extra/staged/rename/duplicate status row is accepted.
    actual = {name: (code, old) for code, name, old in dirty}
    unique = len(dirty) == len(actual)
    exact = unique and actual == expected_status
    missing_only = (unique and len(actual) < len(expected_status)
                    and all(expected_status.get(name) == row for name, row in actual.items()))
    return actual, exact, missing_only


def verify_trial_checkout(checkout_root, deadline, status_diagnostic=False,
                          content_authoritative=False):
    require(not (status_diagnostic and content_authoritative), "Unexpected checkout proof modes")
    global CHECKOUT_ROOT, CHECKOUT_GIT_EXE, CHECKOUT_GIT_ENV, CHECKOUT_DEADLINE
    CHECKOUT_DEADLINE = deadline
    co_deadline()
    require(os.environ.get("GITHUB_REF") == "refs/pull/452/merge"
            and os.environ.get("GITHUB_REPOSITORY", "").casefold() == "jhodges0845/asset-assistant",
            "Exact hosted PR452 scope required")
    CHECKOUT_ROOT = checkout_root
    CHECKOUT_GIT_EXE, CHECKOUT_GIT_ENV = co_safe_git_environment()
    version = co_text(co_call("--version")[1]).strip()
    require(version == "git version 2.56.1.windows.2", "Hosted Git version differs from observed trial")
    head = co_text(co_call("rev-parse", "HEAD")[1]).strip()
    require(head == os.environ["GITHUB_SHA"], "Checkout HEAD differs from exact event merge SHA")
    index, sizes = co_index_and_head()
    paths = co_verify_all_worktree_paths(index)
    require(all(value is not None for value in paths.values()), "Tracked leaf absent")
    attrs = co_all_attributes(index)
    settings = co_config_summary()
    require(settings == EXACT_GIT_CONFIG, "Git checkout configuration differs from observed exact law")
    require(co_verify_all_worktree_paths(index) == paths, "Tracked paths changed before status")
    eols = co_eol_rows(index)
    dirty = co_dirty_rows(index)
    expected_status = {name: (" M", None) for name in EXACT_DIRTY_EOL}
    actual_status, status_matches, strict_missing_only = checkout_status_presence_law(
        dirty, expected_status)
    if not status_matches:
        # co_dirty_rows already restricts names to the exact tracked index,
        # status codes to a fixed alphabet, and total rows to at most 1000.
        print("TRIAL_CHECKOUT_STATUS_MISMATCH",
              json.dumps({"expected": sorted((code, name, old) for name, (code, old)
                                              in expected_status.items()),
                          "actual": dirty, "expected_count": len(expected_status),
                          "actual_count": len(dirty)}, sort_keys=True), flush=True)
    # Status presence is only a candidate, never proof of clean content.
    # The prior diagnostic may inspect a missing-only subset and still holds.
    # The explicit content-authoritative preproof may return only after
    # all exact bytes/attrs/hashes and stable final metadata are proven.
    require(status_matches or ((status_diagnostic or content_authoritative) and strict_missing_only),
            "Tracked status differs from exact twenty intrinsic EOL rows")
    require(co_verify_all_worktree_paths(index) == paths, "Tracked paths changed after status")
    raw_blobs = co_read_raw_blobs(index, sizes)
    clean_count = 0
    pinned_status_rows = []
    for name, (_, oid, blob) in raw_blobs.items():
        co_deadline()
        work = co_read_worktree(co_known_path(name), paths[name])
        clean = co_text(co_call("hash-object", "--path="+name, "--stdin", input_bytes=work)[1]).strip()
        require(len(clean) == 40 and all(c in "0123456789abcdef" for c in clean),
                "Invalid exact filtered worktree Git hash")
        if name in EXACT_DIRTY_EOL:
            expected = EXACT_DIRTY_EOL[name]
            normalized = blob.replace(b"\r\n", b"\n")
            accepted = (index[name] == (expected["mode"], expected["index"])
                        and sizes[name] == expected["bytes"]
                        and blob.count(b"\r\n") == expected["crlf"] > 0
                        and blob.count(b"\n") - expected["crlf"] == expected["lf"]
                        and work == blob and {k: attrs[name][k] for k in expected["attrs"]} == expected["attrs"]
                        and eols[name] == expected["eol"]
                        and clean == co_git_hash(normalized) == expected["clean"]
                        and clean != oid)
            if not accepted:
                print("TRIAL_CHECKOUT_HELD_ROW", json.dumps({"path": name, "type": "pinned_eol",
                      "raw_sha": co_git_hash(work), "index_sha": oid, "clean_sha": clean,
                      "raw_bytes": len(work), "index_bytes": len(blob)}), flush=True)
                raise TrialError("Exact intrinsic EOL row mismatch")
            if status_diagnostic or content_authoritative:
                pinned_status_rows.append({"path": name, "status_present": name in actual_status,
                    "raw_equals_index": work == blob, "raw_sha": co_git_hash(work), "index_sha": oid,
                    "clean_sha": clean, "raw_bytes": len(work), "index_bytes": len(blob),
                    "crlf": blob.count(b"\r\n"), "lf_only": blob.count(b"\n") - blob.count(b"\r\n"),
                    "eol": eols[name], "attrs": {k: attrs[name][k] for k in expected["attrs"]}})
        else:
            # Only Git's native built-in checkout representation under the
            # pinned configuration/validated attributes may differ from raw
            # index bytes. Require exact physical bytes, and exact clean SHA.
            # The source snapshot still uses original raw Git blob bytes.
            represented = co_call("cat-file", "--filters", "--path="+name, oid)[1]
            accepted = work == represented and clean == oid
            if not accepted:
                print("TRIAL_CHECKOUT_HELD_ROW", json.dumps({"path": name, "type": "clean",
                      "raw_sha": co_git_hash(work), "index_sha": oid, "clean_sha": clean,
                      "checkout_sha": co_git_hash(represented), "raw_bytes": len(work),
                      "checkout_bytes": len(represented)}), flush=True)
                raise TrialError("Clean tracked exact checkout representation mismatch")
            clean_count += 1
    require(clean_count == 613 and co_index_and_head() == (index, sizes)
            and co_verify_all_worktree_paths(index) == paths
            and co_all_attributes(index) == attrs and co_config_summary() == settings
            and co_eol_rows(index) == eols and co_dirty_rows(index) == dirty
            and co_verify_all_worktree_paths(index) == paths,
            "Exact checkout metadata changed during source verification")
    co_deadline()
    if status_diagnostic or content_authoritative:
        require(len(pinned_status_rows) == len(EXACT_DIRTY_EOL), "Incomplete pinned status byte proof")
        print("TRIAL_CHECKOUT_STATUS_BYTE_PROOF", json.dumps({"head": head,
              "tracked": len(index), "raw_blob_sha_verified": len(raw_blobs),
              "clean_exact_native_checkout_rows": clean_count, "stable_recheck": True,
              "status_matches_exact": status_matches, "status_present": len(dirty),
              "content_authoritative": content_authoritative,
              "missing_expected": sorted(set(expected_status) - set(actual_status)),
              "pinned_rows": pinned_status_rows}, sort_keys=True), flush=True)
    # The old explicit diagnostic must still HOLD on missing status.
    # A content-authoritative result is independent of status presence:
    # all 20 pinned raw bytes/HEAD/index/attrs/clean hashes and 613 other
    # exact Git-native representations passed, with stable final rechecks.
    require(status_matches or (content_authoritative and strict_missing_only),
            "Tracked status differs from exact twenty intrinsic EOL rows")
    print("TRIAL_CHECKOUT_VERIFIED", json.dumps({"head": head, "tracked": len(index),
          "intrinsic_exact_eol_rows": len(EXACT_DIRTY_EOL), "observed_intrinsic_status_rows": len(dirty),
          "content_authoritative": content_authoritative, "clean_exact_native_checkout_rows": clean_count,
          "raw_blob_sha_verified": len(raw_blobs), "all_filters_disabled": True},
          sort_keys=True), flush=True)
    return head, raw_blobs, paths, attrs, settings, eols, dirty


def copy_tracked_source(checkout, source, verified, deadline):
    global CHECKOUT_DEADLINE
    CHECKOUT_DEADLINE = deadline
    co_deadline()
    head, raw_blobs, paths, attrs, settings, eols, dirty = verified
    # No new source authority or untracked leaves; copy verified immutable bytes.
    source.mkdir()
    for name, (mode, oid, content) in raw_blobs.items():
        co_deadline()
        require(co_git_hash(content) == oid, "Verified immutable raw source changed")
        rel = Path(name)
        co_known_path(name)
        dest = source / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        require(not dest.exists(), "Tracked source collision")
        with dest.open("xb") as stream:
            require(stream.write(content) == len(content), "Exact raw source write length mismatch")
        ensure_regular(dest)
        first = dest.lstat()
        require(dest.resolve(strict=True) == dest and source in dest.parents
                and first.st_nlink == 1 and first.st_size == len(content),
                "Copied raw source identity/length mismatch")
        with dest.open("rb") as stream:
            require(co_signature(os.fstat(stream.fileno())) == co_signature(first),
                    "Copied raw source open identity changed")
            readback = stream.read(len(content)+1)
            require(co_signature(os.fstat(stream.fileno())) == co_signature(first),
                    "Copied raw source read identity changed")
        require(co_signature(dest.lstat()) == co_signature(first)
                and readback == content and co_git_hash(readback) == oid
                and hashlib.sha256(readback).digest() == hashlib.sha256(content).digest(),
                "Copied raw source exact byte/SHA readback mismatch")
    # Revalidate unchanged checkout metadata after the source copy.
    index, sizes = co_index_and_head()
    require(index == {name: (mode, oid) for name, (mode, oid, _) in raw_blobs.items()}
            and sizes == {name: len(content) for name, (_, _, content) in raw_blobs.items()}
            and co_text(co_call("rev-parse", "HEAD")[1]).strip() == head
            and co_verify_all_worktree_paths(index) == paths and co_all_attributes(index) == attrs
            and co_config_summary() == settings and co_eol_rows(index) == eols
            and co_dirty_rows(index) == dirty and co_verify_all_worktree_paths(index) == paths,
            "Exact checked source state changed before isolated trial")
    co_deadline()
    return head


# Hosted metadata diagnostic run53022385615/job164178494495 observed
# exactly this CPython cache, one optional top-level file reparse name
# python3.exe (Archive|ReparsePoint), and 6150 regular files/620 directories.
# The precision suite invokes sys.executable/python.exe, never the alias.
# No reparse entry is ever opened, dereferenced, copied or traversed.
PYTHON_RUNTIME_ROOT = Path(r"C:\hostedtoolcache\windows\Python\3.12.10\x64")
PYTHON_ALIAS_REL = "python3.exe"
PYTHON_ALIAS_ATTRS = 1056
PYTHON_REGULAR_FILES = 6150
PYTHON_REGULAR_DIRS = 620


def runtime_file_signature(st):
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_nlink,
            st.st_file_attributes, st.st_mode)


def runtime_signature_diagnostic(path, stage, expected, observed):
    # Call only after a mismatch in the existing strict guard. Never log raw
    # identity/timestamp values or any bytes. Names stay inside the known cache.
    names = ("device", "inode", "size", "mtime_ns", "links", "attributes", "mode")
    require(PYTHON_RUNTIME_ROOT in path.parents and path.name != PYTHON_ALIAS_REL,
            "Runtime mismatch path outside regular inventory")
    relative = path.relative_to(PYTHON_RUNTIME_ROOT).as_posix()
    require(len(relative) <= 512 and all(32 <= ord(ch) != 127 for ch in relative),
            "Runtime mismatch path cannot be reported safely")
    require(stage in ("pre", "open", "read", "post"), "Unexpected runtime mismatch stage")
    print("TRIAL_RUNTIME_SIGNATURE_MISMATCH", json.dumps({
          "relative_path": relative, "stage": stage,
          "equal": {name: left == right for name, left, right in zip(names, expected, observed)},
          "expected_size": expected[2], "observed_size": observed[2],
          "expected_regular": stat.S_ISREG(expected[6]),
          "observed_regular": stat.S_ISREG(observed[6]),
          "expected_nonreparse": not bool(expected[5] & stat.FILE_ATTRIBUTE_REPARSE_POINT),
          "observed_nonreparse": not bool(observed[5] & stat.FILE_ATTRIBUTE_REPARSE_POINT),
          "expected_single_link": expected[4] == 1, "observed_single_link": observed[4] == 1,
          "expected_inode_nonzero": expected[1] != 0, "observed_inode_nonzero": observed[1] != 0,
          "expected_mode": oct(expected[6]), "observed_mode": oct(observed[6]),
          "expected_attributes": expected[5], "observed_attributes": observed[5]},
          sort_keys=True), flush=True)


def runtime_handle_mode_law(path, expected, observed):
    # CPython 3.12.10 Windows: posixmodule.c update_st_mode_from_path adds
    # execute bits for these four extensions; fileutils.c _Py_fstat_noraise
    # uses the handle metadata without that path-suffix synthesis.
    # Preserve exact six remaining fields and full raw path pre/post mode.
    if expected[:6] != observed[:6] or any(
            item[1] == 0 or item[4] != 1
            or item[5] & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or not stat.S_ISREG(item[6]) for item in (expected, observed)):
        return None
    if expected == observed:
        return "exact"
    if (path.suffix.casefold() in (".exe", ".bat", ".cmd", ".com")
            and not (observed[6] & 0o111)
            and expected[6] == (observed[6] | 0o111)):
        return "suffix_execute_bits"
    return None


def runtime_read_regular(path, expected_signature, deadline, mode_law_counts=None):
    phase_check(deadline)
    ensure_regular(path)
    before = path.lstat()
    before_signature = runtime_file_signature(before)
    if before_signature != expected_signature:
        runtime_signature_diagnostic(path, "pre", expected_signature, before_signature)
    require(before_signature == expected_signature
            and 0 <= before.st_size <= 64 * 1024 ** 2,
            "Runtime regular source identity/size changed")
    require(path.resolve(strict=True) == path, "Runtime regular source path changed")
    with path.open("rb") as stream:
        open_signature = runtime_file_signature(os.fstat(stream.fileno()))
        open_law = runtime_handle_mode_law(path, expected_signature, open_signature)
        if open_law is None:
            runtime_signature_diagnostic(path, "open", expected_signature, open_signature)
        require(open_law is not None, "Runtime regular source open identity changed")
        result = stream.read(before.st_size + 1)
        if len(result) == before.st_size:
            read_signature = runtime_file_signature(os.fstat(stream.fileno()))
            read_law = runtime_handle_mode_law(path, expected_signature, read_signature)
            if read_law is None or read_signature != open_signature:
                runtime_signature_diagnostic(path, "read", expected_signature, read_signature)
        else:
            read_signature = read_law = None
        require(len(result) == before.st_size and read_law == open_law
                and read_signature == open_signature,
                "Runtime regular source read identity changed")
    post_signature = runtime_file_signature(path.lstat())
    if post_signature != expected_signature:
        runtime_signature_diagnostic(path, "post", expected_signature, post_signature)
    require(post_signature == expected_signature,
            "Runtime regular source identity changed after read")
    phase_check(deadline)
    if mode_law_counts is not None:
        mode_law_counts[open_law] += 1
    return result


def alias_metadata(root):
    # FindFirstFileW on the exact known directory entry returns link metadata
    # and the native reparse tag, never a target handle/data. Do not lstat,
    # resolve, open, readlink or query target identity even if tag is accepted.
    require(C.sizeof(FindData) == 592, "Unsupported native FindFirstFile metadata layout")
    data = FindData()
    handle = find_first_file(str(root / PYTHON_ALIAS_REL), C.byref(data))
    require(handle and handle != P(-1).value, "Expected runtime alias metadata unavailable")
    try:
        require(data.name == PYTHON_ALIAS_REL and data.attributes == PYTHON_ALIAS_ATTRS
                and data.attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
                and not data.attributes & stat.FILE_ATTRIBUTE_DIRECTORY
                and data.reparse_tag == 0xA000000C,  # IO_REPARSE_TAG_SYMLINK
                "Exact unused file alias metadata or symlink tag differs")
        # Only cached entry metadata, not accessed time or target identity.
        return (data.name, data.attributes, data.reparse_tag, data.size_high, data.size_low,
                data.created.dwHighDateTime, data.created.dwLowDateTime,
                data.written.dwHighDateTime, data.written.dwLowDateTime)
    finally:
        require(find_close(handle), "Cannot close alias metadata enumeration")


def runtime_root_identity(root):
    require(root == PYTHON_RUNTIME_ROOT and root.is_absolute(),
            "Exact known CPython cache root required")
    # Check every ancestor before resolve or any descendant read.
    for part in tuple(reversed(root.parents)) + (root,):
        ensure_regular(part, True)
    require(root.resolve(strict=True) == root, "Runtime cache root not canonical")
    return box_identity(root)


def runtime_ancestors(root, path, directories, *, include_leaf=False):
    # Verify top-down, without resolving a child path before its parents.
    require(path == root or root in path.parents, "Projected runtime path escaped root")
    parts = path.relative_to(root).parts
    current = root
    items = [root]
    for part in parts if include_leaf else parts[:-1]:
        current = current / part
        items.append(current)
    for item in items:
        ensure_regular(item, True)
        key = item.relative_to(root).as_posix()
        require(item.resolve(strict=True) == item and key in directories
                and box_identity(item) == directories[key],
                "Runtime projected ancestor identity changed")


def runtime_projection_inventory(root, deadline):
    phase_check(deadline)
    root_id = runtime_root_identity(root)
    expected_alias = alias_metadata(root)
    dirs = {".": root_id}
    files = {}
    mode_law_counts = {"exact": 0, "suffix_execute_bits": 0}
    alias_seen = 0
    total = 0
    # Explicit one-level scandir with no-follow final metadata, never os.walk
    # classification (which can consult a symlink target).
    pending = [root]
    while pending:
        phase_check(deadline)
        parent = pending.pop()
        runtime_ancestors(root, parent, dirs, include_leaf=True)
        with os.scandir(parent) as entries:
            for entry in entries:
                phase_check(deadline)
                path = Path(entry.path)
                relative = path.relative_to(root).as_posix()
                require(root in path.parents and len(Path(relative).parts) <= 24,
                        "Runtime entry ancestry or depth changed")
                # Final item metadata only. Never call entry.is_dir() with
                # default link following or resolve before checking reparse.
                st = entry.stat(follow_symlinks=False)
                if st.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                    require(relative == PYTHON_ALIAS_REL and alias_seen == 0
                            and st.st_file_attributes == PYTHON_ALIAS_ATTRS
                            and alias_metadata(root) == expected_alias,
                            "Unexpected runtime reparse entry")
                    alias_seen += 1
                    continue
                # Windows DirEntry.stat carries classification but zeros
                # st_dev/st_ino/st_nlink. Obtain actual identity with lstat
                # only after confirming this is not a reparse entry.
                actual = path.lstat()
                require(not actual.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
                        and actual.st_file_attributes == st.st_file_attributes
                        and stat.S_IFMT(actual.st_mode) == stat.S_IFMT(st.st_mode)
                        and actual.st_ino != 0,
                        "Runtime regular item classification or identity changed")
                if stat.S_ISDIR(st.st_mode):
                    ensure_regular(path, True)
                    require(path.resolve(strict=True) == path and relative not in dirs,
                            "Runtime directory inventory collision or ancestry")
                    identity_id = box_identity(path)
                    require(identity_id == (actual.st_dev, actual.st_ino),
                            "Runtime directory identity changed after nofollow classification")
                    dirs[relative] = identity_id
                    require(len(dirs) - 1 <= PYTHON_REGULAR_DIRS,
                            "Unexpected runtime directory inventory")
                    pending.append(path)
                    continue
                ensure_regular(path)
                require(stat.S_ISREG(actual.st_mode) and actual.st_size == st.st_size
                        and actual.st_nlink == 1 and relative not in files
                        and relative != PYTHON_ALIAS_REL,
                        "Unexpected runtime regular identity/length")
                signature = runtime_file_signature(actual)
                require(0 <= actual.st_size <= 64 * 1024 ** 2, "Runtime file size cap exceeded")
                total += actual.st_size
                require(total <= 512 * 1024 ** 2, "Runtime projection byte cap exceeded")
                content = runtime_read_regular(path, signature, deadline, mode_law_counts)
                files[relative] = (signature, hashlib.sha256(content).hexdigest())
                require(len(files) <= PYTHON_REGULAR_FILES,
                        "Unexpected runtime regular file inventory")
    require(alias_seen == 1 and alias_metadata(root) == expected_alias
            and runtime_root_identity(root) == root_id and len(dirs) - 1 == PYTHON_REGULAR_DIRS
            and len(files) == PYTHON_REGULAR_FILES and "python.exe" in files
            and sum(mode_law_counts.values()) == len(files)
            and PYTHON_ALIAS_REL not in files,
            "Exact observed runtime projection inventory mismatch")
    phase_check(deadline)
    return {"root_identity": root_id, "alias_metadata": expected_alias,
            "directories": dirs, "files": files, "total_bytes": total,
            "handle_mode_law_counts": mode_law_counts}


def preflight_python_projection(deadline):
    require(sys.version_info[:3] == (3, 12, 10)
            and Path(sys.executable) == PYTHON_RUNTIME_ROOT / "python.exe"
            and Path(sys.prefix) == PYTHON_RUNTIME_ROOT
            and Path(sys.base_prefix) == PYTHON_RUNTIME_ROOT
            and Path(os.environ["RUNNER_TOOL_CACHE"]) == PYTHON_RUNTIME_ROOT.parents[2]
            and Path(os.environ["pythonLocation"]) == PYTHON_RUNTIME_ROOT,
            "Exact observed CPython3.12.10/x64 runtime identity required")
    before = runtime_projection_inventory(PYTHON_RUNTIME_ROOT, deadline)
    phase_check(deadline)
    print("TRIAL_RUNTIME_PREFLIGHT", json.dumps({
          "runtime": "Python/3.12.10/x64", "regular_files": len(before["files"]),
          "regular_directories": len(before["directories"])-1,
          "metadata_only_alias": PYTHON_ALIAS_REL, "alias_attributes": PYTHON_ALIAS_ATTRS,
          "alias_tag": format(before["alias_metadata"][2], "#010x"),
          "regular_files_single_link": True, "alias_dereferenced": False,
          "handle_mode_law_counts": before["handle_mode_law_counts"],
          "total_regular_bytes": before["total_bytes"]},
          sort_keys=True), flush=True)
    return before


def copy_python_projection(source, dest, before, deadline):
    phase_check(deadline)
    require(source == PYTHON_RUNTIME_ROOT and Path(sys.executable) == source / "python.exe"
            and runtime_root_identity(source) == before["root_identity"]
            and alias_metadata(source) == before["alias_metadata"],
            "Runtime projection source identity changed before copy")
    # Copy only the exact regular manifest names into new ACL-scoped scratch.
    # No directory copy/symlink following or generalized exclusion.
    dest.mkdir()
    dest_id = box_identity(dest)
    for relative in sorted(before["directories"], key=lambda name: (len(Path(name).parts), name)):
        if relative == ".":
            continue
        phase_check(deadline)
        original = source / relative
        target = dest / relative
        runtime_ancestors(source, original, before["directories"], include_leaf=True)
        require(dest in target.parents and not os.path.lexists(target),
                "Runtime projected directory identity changed")
        target.mkdir()
    for relative, (signature, expected_sha) in before["files"].items():
        phase_check(deadline)
        original, target = source / relative, dest / relative
        require(relative != PYTHON_ALIAS_REL and source in original.parents
                and dest in target.parents and not os.path.lexists(target),
                "Unexpected runtime projected file path")
        runtime_ancestors(source, original, before["directories"])
        content = runtime_read_regular(original, signature, deadline)
        require(hashlib.sha256(content).hexdigest() == expected_sha,
                "Exact runtime projected source SHA mismatch")
        with target.open("xb") as stream:
            require(stream.write(content) == len(content),
                    "Exact runtime projected write length mismatch")
        ensure_regular(target)
        st = target.lstat()
        require(target.resolve(strict=True) == target and st.st_nlink == 1
                and st.st_size == len(content), "Runtime projected destination identity/length mismatch")
        readback = runtime_read_regular(target, runtime_file_signature(st), deadline)
        require(readback == content and hashlib.sha256(readback).hexdigest() == expected_sha,
                "Runtime projected destination exact byte/SHA readback mismatch")
    require(runtime_projection_inventory(source, deadline) == before,
            "Runtime source projection or alias metadata changed after copy")
    expected = {"files": {name: sha for name, (_, sha) in before["files"].items()},
                "directories": sorted(before["directories"])}
    require(box_identity(dest) == dest_id and not os.path.lexists(dest / PYTHON_ALIAS_REL)
            and inventory(dest, deadline) == expected,
            "Runtime projection copy differs or contains alias")
    phase_check(deadline)
    print("TRIAL_RUNTIME_PROJECTION_VERIFIED", json.dumps({
          "regular_files": len(expected["files"]), "regular_directories": len(expected["directories"])-1,
          "alias_in_destination": False, "alias_dereferenced": False,
          "raw_bytes_readback_exact": True, "source_inventory_unchanged": True},
          sort_keys=True), flush=True)


def clean_environment(exe, output, profile):
    system = Path(os.environ["SystemRoot"])
    env = {
        "SystemRoot": str(system), "WINDIR": str(system),
        "ComSpec": str(system / "System32" / "cmd.exe"),
        "SYSTEMDRIVE": system.drive, "USERPROFILE": str(profile),
        "HOMEDRIVE": profile.drive, "HOMEPATH": str(profile)[len(profile.drive):],
        "APPDATA": str(profile / "AppData" / "Roaming"),
        "LOCALAPPDATA": str(profile / "AppData" / "Local"),
        "PATH": str(exe.parent) + ";" + str(system / "System32"),
        "TEMP": str(output / "temp"), "TMP": str(output / "temp"),
        "PYTHONNOUSERSITE": "1", "PYTHONUTF8": "1",
        "COVERAGE_FILE": str(output / ".coverage"),
    }
    return C.create_unicode_buffer("\0".join(k + "=" + env[k] for k in
                                            sorted(env, key=str.casefold)) + "\0\0")


def launch(domain, name, password, sid, exe, source, output, coverage, profile, state):
    job = create_job(None, None)
    require(job, "Cannot create fresh trial Job")
    pi = ProcessInfo()
    assigned = False
    empty_verified = False
    try:
        limits = ExtendedLimit()
        limits.basic.flags = 0x2000 | 0x0200  # KILL_ON_JOB_CLOSE | JOB_MEMORY
        limits.job_mem = TRIAL_JOB_MEMORY_BYTES
        require(set_job(job, 9, C.byref(limits), C.sizeof(limits)), "Cannot set Job limits")
        si = StartupInfo()
        si.cb = C.sizeof(si)
        cmd = C.create_unicode_buffer(subprocess.list2cmdline([
            str(exe), "-I", "-B", "-S", str(source / "scripts" / "ci_windows_standard_trial.py"),
            "--child", str(source), str(output), str(coverage),
        ]))
        env = clean_environment(exe, output, profile)
        # Natural separate profile logon; never NETCREDENTIALS_ONLY or modified token.
        require(create_logon(name, domain, C.addressof(password), 1, str(exe), cmd,
                             0x00000004 | 0x00000400 | 0x08000000,
                             C.addressof(env), str(source), C.byref(si), C.byref(pi)),
                "Natural standard account logon failed")
        state['job_empty'] = False
        zero_password(password)
        require(assign_job(job, pi.process), "Cannot contain suspended natural child")
        assigned = True
        observed_sid, obs = identity(pi.process)
        require(observed_sid == sid and obs == {"owner_eq_user": True, "elevated": False,
                                                "admin_enabled": False, "primary": True},
                "Natural child did not have supported ordinary identity")
        image_buf, n = C.create_unicode_buffer(32768), DWORD(32768)
        require(query_image(pi.process, 0, image_buf, C.byref(n))
                and Path(image_buf.value).resolve() == exe.resolve(), "Wrong suspended child image")
        print("TRIAL_PARENT_IDENTITY owner_eq_user=True elevated=False admin_enabled=False primary=True",
              flush=True)
        require(resume_thread(pi.thread) == 1, "Unexpected suspended child state")
        deadline = time.monotonic() + TRIAL_WALL_SECONDS
        while time.monotonic() < deadline:
            result = wait(pi.process, 250)
            require(result in (0, 258), "Cannot wait for trial process")
            if result == 0 and job_accounting(job).active == 0:
                empty_verified = True
                state["job_empty"] = True
                break
        require(empty_verified, "Trial exceeded bounded wall time")
        accounting, code = job_accounting(job), DWORD()
        require(exit_code(pi.process, C.byref(code)) and code.value == 0
                and accounting.active == 0 and accounting.total >= 14,
                "Standard-account precision suite did not exit successfully")
        return {"total": accounting.total, "active": accounting.active,
                "terminated": accounting.terminated}
    finally:
        try:
            if pi.process and not empty_verified:
                state["job_empty"] = False
                if assigned:
                    terminate_job(job, 1)
                else:
                    terminate_process(pi.process, 1)
                require(wait(pi.process, 10000) == 0, "Trial process cleanup not established")
                if assigned:
                    end = time.monotonic() + 10
                    while time.monotonic() < end and job_accounting(job).active:
                        time.sleep(0.1)
                    require(job_accounting(job).active == 0, "Trial Job cleanup not established")
                state["job_empty"] = True
            elif not pi.process:
                require(job_accounting(job).active == 0, "Empty trial Job not established")
                state["job_empty"] = True
        finally:
            if pi.thread:
                close(pi.thread)
            if pi.process:
                close(pi.process)
            close(job)


def remove_profile_and_account(domain, name, sid, expected_profile):
    # Only exact known newly-created user; any uncertainty holds.
    require(account_sid(domain, name) == sid, "Cleanup account identity changed")
    sid_string = sid_text(sid)
    end = time.monotonic() + 10
    while True:
        try:
            with winreg.OpenKey(winreg.HKEY_USERS, sid_string):
                pass
        except FileNotFoundError:
            break
        require(time.monotonic() < end, "Trial profile still loaded")
        time.sleep(.25)
    profile_key = (r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\ProfileList"
                   + "\\" + sid_string)
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, profile_key) as key:
            actual, _ = winreg.QueryValueEx(key, "ProfileImagePath")
    except FileNotFoundError:
        actual = None
    if actual is not None:
        profile = Path(os.path.expandvars(actual))
        require(profile == expected_profile and profile.is_absolute(),
                "Unexpected newly-created profile path")
        ensure_regular(profile, True)
        require(delete_profile(sid_string, str(profile), None), "Trial profile deletion failed")
        require(not profile.exists(), "Trial profile remains on disk")
    else:
        require(not expected_profile.exists(), "Unexpected unregistered trial profile")
    require(net_del(None, name) == 0 and account_sid(domain, name, absent_ok=True) is None,
            "Trial account deletion not established")


def refuse_writable_leaf(path):
    try:
        fd = os.open(path, os.O_WRONLY | os.O_BINARY)
    except PermissionError:
        return
    else:
        os.close(fd)
        raise TrialError("Child has write access to protected trial input")


def refuse_directory_create_rights(path):
    # Open existing directory for FILE_ADD_FILE | FILE_ADD_SUBDIRECTORY only;
    # no file is created or written, even if the unexpected open succeeds.
    ensure_regular(path, True)
    handle = create_file(str(path), 0x2 | 0x4, 7, None, 3,
                         0x02000000 | 0x00200000, None)
    if handle == P(-1).value:
        require(C.get_last_error() == 5, "Directory write-rights probe indeterminate")
    else:
        if handle:
            close(handle)
        raise TrialError("Child has unexpected directory create rights")


def child(source, output, coverage):
    no_thread_token()
    _, observed = identity(current_process())
    require(observed == {"owner_eq_user": True, "elevated": False,
                         "admin_enabled": False, "primary": True},
            "Child independently found unsupported identity")
    (output / "identity.json").write_text(json.dumps(observed), encoding="utf-8")
    refuse_writable_leaf(Path(__file__))
    refuse_writable_leaf(Path(sys.executable))
    refuse_writable_leaf(coverage / "coverage" / "__init__.py")
    for protected_dir in (source.parent, source, Path(sys.executable).parent, coverage):
        refuse_directory_create_rights(protected_dir)
    output.joinpath("probe.json").write_text(json.dumps({
        "protected_file_write_denied": 3, "protected_dir_create_denied": 4}),
        encoding="utf-8")
    output.joinpath("temp").mkdir(exist_ok=True)
    # Child injects only immutable copied source and exact pinned coverage tooling.
    runner = ("import runpy,sys; "
              "sys.path[:0]=[sys.argv.pop(1),sys.argv.pop(1)]; "
              "import coverage; assert coverage.__version__=='7.17.0'; "
              "runpy.run_module('coverage',run_name='__main__')")
    commands = [
        ["run", "--source=" + ",".join("object_core."+m for m in MODULES),
         "-m", "unittest", "discover", "-s", "tests/core", "-p", "test_precision*.py", "-v"]
    ] + [["report", "--show-missing", "--fail-under=90", "object_core/"+m+".py"] for m in MODULES]
    results = []
    for index, args in enumerate(commands):
        log = output / ("command-%02d.log" % index)
        with log.open("xb") as stream:
            result = subprocess.run([sys.executable, "-I", "-B", "-S", "-c", runner,
                                     str(source), str(coverage)] + args, cwd=source,
                                    stdout=stream, stderr=subprocess.STDOUT, check=False)
        results.append({"index": index, "exit": result.returncode})
        (output / "progress.json").write_text(json.dumps(results), encoding="utf-8")
        if result.returncode:
            raise TrialError("Precision test/coverage command failed")
    (output / "receipt.json").write_text(json.dumps({"identity": observed, "commands": results}),
                                         encoding="utf-8")


TEST_DIAGNOSTIC_IDS = frozenset((
    'test_precision_action_source.StoredActionSourceTests.test_backend_resource_and_external_hash_refusal',
    'test_precision_action_source.StoredActionSourceTests.test_channel_identity_is_bound_beyond_legacy_byte_digest',
    'test_precision_action_source.StoredActionSourceTests.test_duplicate_json_keys_refused_even_if_hashes_match',
    'test_precision_action_source.StoredActionSourceTests.test_exact_npy_format_and_member_inventory',
    'test_precision_action_source.StoredActionSourceTests.test_exact_source_observation',
    'test_precision_action_source.StoredActionSourceTests.test_legacy_digest_cannot_substitute_for_measured_arrays',
    'test_precision_action_source.StoredActionSourceTests.test_nonfinite_and_unsafe_times_even_with_recomputed_legacy_digest',
    'test_precision_action_source.StoredActionSourceTests.test_order_duplicate_channel_wrong_path_and_range',
    'test_precision_atomic_snapshot.AtomicAclEquivalenceTests.test_only_matching_inherited_ace_control_bookkeeping',
    'test_precision_atomic_snapshot.AtomicTests.test_actual_default_owner_capture_policy',
    'test_precision_atomic_snapshot.AtomicTests.test_actual_failure_modes',
    'test_precision_atomic_snapshot.AtomicTests.test_atomic_preparation_requires_fresh_owned_job',
    'test_precision_atomic_snapshot.AtomicTests.test_cache',
    'test_precision_atomic_snapshot.AtomicTests.test_directory_lock_failure_refuses_and_preserves_original',
    'test_precision_atomic_snapshot.AtomicTests.test_exact_directory_rename_remove_denied',
    'test_precision_atomic_snapshot.AtomicTests.test_exact_final_hardlink_refused',
    'test_precision_atomic_snapshot.AtomicTests.test_final_reparse_refused',
    'test_precision_atomic_snapshot.AtomicTests.test_preexisting_final_and_temp',
    'test_precision_atomic_snapshot.AtomicTests.test_success',
    'test_precision_atomic_snapshot.AtomicTests.test_unqueryable_job_capture_refusal',
    'test_precision_atomic_snapshot.AtomicTests.test_unqueryable_job_cleanup_preserves_scratch',
    'test_precision_atomic_snapshot.AtomicTests.test_wrong_acl_refused',
    'test_precision_atomic_snapshot.AtomicTests.test_wrong_single_ace_reports_safe_fields',
    'test_precision_atomic_snapshot.ReceiptTests.test_independent_receipt_and_invalid_output',
    'test_precision_avian_owned_work.AvianOwnedWorkTests.test_exact_owned_lifecycle_and_mutable_output',
    'test_precision_avian_owned_work.AvianOwnedWorkTests.test_exact_same_size_tamper_hardlink_and_intermediate_identity',
    'test_precision_companion_dispatch.PrecisionCompanionDispatchTests.test_anchor_and_unavailable_backend_refusal',
    'test_precision_companion_dispatch.PrecisionCompanionDispatchTests.test_bad_resource_inventory_or_bytes_refused',
    'test_precision_companion_dispatch.PrecisionCompanionDispatchTests.test_edited_asset_identity_refused',
    'test_precision_companion_dispatch.PrecisionCompanionDispatchTests.test_exact_routes_are_distinct',
    'test_precision_companion_dispatch.PrecisionCompanionDispatchTests.test_inactive_no_resource_or_runtime_access',
    'test_precision_companion_dispatch.PrecisionCompanionDispatchTests.test_real_installed_bytes_and_tampered_file',
    'test_precision_companion_dispatch.PrecisionCompanionDispatchTests.test_unknown_or_wrong_backend_never_consumes_resources',
    'test_precision_fixture_registry.FixtureRegistryTests.test_backend_allowlist',
    'test_precision_fixture_registry.FixtureRegistryTests.test_canonical_and_duplicate_json',
    'test_precision_fixture_registry.FixtureRegistryTests.test_exact_identity_and_immutable_selection',
    'test_precision_fixture_registry.FixtureRegistryTests.test_invalid_hash_types_and_identifiers',
    'test_precision_fixture_registry.FixtureRegistryTests.test_numeric_tokens_and_budget',
    'test_precision_fixture_registry.FixtureRegistryTests.test_portable_resource_names',
    'test_precision_fixture_registry.FixtureRegistryTests.test_profile_resource_count_and_collision',
    'test_precision_fixture_registry.FixtureRegistryTests.test_schema_and_fields',
    'test_precision_fixture_registry.FixtureRegistryTests.test_trust_must_be_external',
    'test_precision_fixture_registry.FixtureRegistryTests.test_unknown_or_mismatched_identity',
    'test_precision_neutral_edge_rows_v2.EdgeRowsV2Tests.test_deleted_added_duplicate_or_invalid_edge',
    'test_precision_neutral_edge_rows_v2.EdgeRowsV2Tests.test_index_link_refusals',
    'test_precision_neutral_edge_rows_v2.EdgeRowsV2Tests.test_orientation_and_flags_remain_content',
    'test_precision_neutral_edge_rows_v2.EdgeRowsV2Tests.test_permutation_with_exact_index_mapping',
    'test_precision_neutral_edge_rows_v2.EdgeRowsV2Tests.test_ui_selection_attribute_not_semantic_content',
    'test_precision_output_finalization.OutputFinalizationTests.test_altered',
    'test_precision_output_finalization.OutputFinalizationTests.test_bad_exit_evidence',
    'test_precision_output_finalization.OutputFinalizationTests.test_bad_result',
    'test_precision_output_finalization.OutputFinalizationTests.test_extra',
    'test_precision_output_finalization.OutputFinalizationTests.test_overrun',
    'test_precision_output_finalization.OutputFinalizationTests.test_partial',
    'test_precision_output_finalization.OutputFinalizationTests.test_replacement',
    'test_precision_output_finalization.OutputFinalizationTests.test_success',
    'test_precision_output_finalization.OutputFinalizationTests.test_timeout',
    'test_precision_owned_job_guard.GuardTests.test_final_ownership_and_termination_gates',
    'test_precision_owned_job_guard.GuardTests.test_wrong_process_and_totals_rejected',
    'test_precision_owned_scratch.ScratchBindingPolicyTests.test_non_windows_refuses_without_creation',
    'test_precision_owned_scratch.ScratchBindingPolicyTests.test_verified_bytes_rehashed',
    'test_precision_owned_scratch.WindowsScratchTests.test_atomic_created_object_verification_failure_cleans_owned',
    'test_precision_owned_scratch.WindowsScratchTests.test_close_is_idempotent',
    'test_precision_owned_scratch.WindowsScratchTests.test_exact_binding_layout_live_handles_and_cleanup',
    'test_precision_owned_scratch.WindowsScratchTests.test_exclusive_create_collision_preserves_existing',
    'test_precision_owned_scratch.WindowsScratchTests.test_invalid_binding_fails_before_staging_and_is_one_shot',
    'test_precision_owned_scratch.WindowsScratchTests.test_live_identity_or_security_query_fault_poisoned',
    'test_precision_owned_scratch.WindowsScratchTests.test_real_owner_dacl_mismatch_refused',
    'test_precision_owned_scratch.WindowsScratchTests.test_staged_readback_and_live_digest_fault',
    'test_precision_owned_scratch.WindowsScratchTests.test_synthetic_acl_verifier_mismatch_poisoned',
    'test_precision_owned_scratch.WindowsScratchTests.test_unbound_lease_and_failed_write_cleanup',
    'test_precision_owned_scratch.WindowsScratchTests.test_unknown_insert_preserved_and_lease_poisoned',
    'test_precision_package_io.PackagePolicyTests.test_reject_bad_inventory_before_any_file_access',
    'test_precision_package_io.PackagePolicyTests.test_reject_bad_package_before_any_file_access',
    'test_precision_package_io.PackagePolicyTests.test_unsupported_platform_refuses',
    'test_precision_package_io.PackagePolicyTests.test_unsupported_volume_refuses',
    'test_precision_package_io.WindowsPackageIOTests.test_actual_ntfs_junctions_refused',
    'test_precision_package_io.WindowsPackageIOTests.test_actual_publication_race_no_overwrite',
    'test_precision_package_io.WindowsPackageIOTests.test_alternate_data_streams_refused',
    'test_precision_package_io.WindowsPackageIOTests.test_bad_directory_syntax',
    'test_precision_package_io.WindowsPackageIOTests.test_exact_resource_snapshot',
    'test_precision_package_io.WindowsPackageIOTests.test_hard_link_resource_refused',
    'test_precision_package_io.WindowsPackageIOTests.test_injected_postrename_failure_cleans_our_file',
    'test_precision_package_io.WindowsPackageIOTests.test_injected_write_failure_cleans_only_owned_handle',
    'test_precision_package_io.WindowsPackageIOTests.test_inventory_race_detected_and_outside_content_preserved',
    'test_precision_package_io.WindowsPackageIOTests.test_locked_ancestors_and_resource_deny_rename_write',
    'test_precision_package_io.WindowsPackageIOTests.test_multiple_io_chunks_exact',
    'test_precision_package_io.WindowsPackageIOTests.test_native_handle_errors_fail_closed',
    'test_precision_package_io.WindowsPackageIOTests.test_native_postrename_path_check_fails_closed',
    'test_precision_package_io.WindowsPackageIOTests.test_native_short_io_fails_closed',
    'test_precision_package_io.WindowsPackageIOTests.test_publication_parent_and_temporary_file_cannot_be_swapped',
    'test_precision_package_io.WindowsPackageIOTests.test_readback_mismatch_refused',
    'test_precision_package_io.WindowsPackageIOTests.test_reparse_resource_and_parent_rejected',
    'test_precision_package_io.WindowsPackageIOTests.test_size_digest_missing_and_extra_inventory',
    'test_precision_package_io.WindowsPackageIOTests.test_success_and_existing_destinations_refused',
    'test_precision_scalar_owned_integration.ScalarOwnedIntegrationTests.test_attached_cancellation_stops_suspended_owned_root',
    'test_precision_scalar_owned_integration.ScalarOwnedIntegrationTests.test_bad_snapshot_rejected',
    'test_precision_scalar_owned_integration.ScalarOwnedIntegrationTests.test_nonzero_refused',
    'test_precision_scalar_owned_integration.ScalarOwnedIntegrationTests.test_pipe_overflow_refused',
    'test_precision_scalar_owned_integration.ScalarOwnedIntegrationTests.test_scalar_success_exact_snapshot_and_result',
    'test_precision_scalar_owned_integration.ScalarOwnedIntegrationTests.test_timeout_refused',
    'test_precision_scalar_owned_integration.ScalarOwnedIntegrationTests.test_v1_and_bad_harness_refused_before_spawn',
    'test_precision_scalar_owned_integration.ScalarOwnedIntegrationTests.test_wrong_raw_refused',
    'test_precision_scalar_package.ScalarPackageTests.test_actual_atomic_publication_and_independent_reopen',
    'test_precision_scalar_package.ScalarPackageTests.test_compression_index_and_payload_tamper',
    'test_precision_scalar_package.ScalarPackageTests.test_deterministic_roundtrip_and_immutable_resources',
    'test_precision_scalar_package.ScalarPackageTests.test_footer_corrupted_extra_and_noncanonical_metadata',
    'test_precision_scalar_package.ScalarPackageTests.test_resource_missing_extra_duplicate_wrong_size_or_hash',
    'test_precision_scalar_package.ScalarPackageTests.test_unknown_backend_and_identity_refusal',
    'test_precision_scalar_package.ScalarPackageTests.test_unknown_directory_traversal_duplicates_and_symlink_metadata',
    'test_precision_scalar_worker_contract.ScalarWorkerProtocolTests.test_altered_snapshot_request_and_result_refused',
    'test_precision_scalar_worker_contract.ScalarWorkerProtocolTests.test_combined_input_budget_and_snapshot_name_collision',
    'test_precision_scalar_worker_contract.ScalarWorkerProtocolTests.test_exact_dynamic_snapshot_and_static_resources',
    'test_precision_scalar_worker_contract.ScalarWorkerProtocolTests.test_only_scalar_and_exact_fixed_raw_output',
    'test_precision_scalar_worker_contract.ScalarWorkerProtocolTests.test_snapshot_exact_immutable_bytes_and_bounded',
    'test_precision_scalar_worker_contract.ScalarWorkerProtocolTests.test_v1_unchanged_and_cannot_pass_scalar_validation',
    'test_precision_scalar_worker_contract.ScalarWorkerProtocolTests.test_v2_clean_sorted_environment_no_ambient_paths',
    'test_precision_scalar_worker_contract.ScalarWorkerProtocolTests.test_wrong_observed_raw_and_job_status_fail',
    'test_precision_scratch_read_handoff.ScratchReadHandoffTests.test_forward_same_identity_changed_bytes_refused_and_preserved',
    'test_precision_scratch_read_handoff.ScratchReadHandoffTests.test_forward_same_name_equal_bytes_replacement_refused_and_preserved',
    'test_precision_scratch_read_handoff.ScratchReadHandoffTests.test_normal_read_after_seal_write_delete_denied_and_cleanup',
    'test_precision_scratch_read_handoff.ScratchReadHandoffTests.test_open_reader_at_cleanup_refuses_instead_of_path_delete',
    'test_precision_scratch_read_handoff.ScratchReadHandoffTests.test_reverse_same_name_equal_bytes_replacement_not_deleted',
    'test_precision_scratch_read_handoff.ScratchReadHandoffTests.test_strict_open_fault_keeps_original_bridge_for_cleanup',
    'test_precision_scratch_read_handoff.ScratchReadHandoffTests.test_synthetic_owned_job_reads_normally_then_empty_before_release',
    'test_precision_source_law_data_package.SourceLawDataBundleTests.test_exact_reproducible_data_only',
    'test_precision_source_law_data_package.SourceLawDataBundleTests.test_external_identity_and_backend',
    'test_precision_source_law_data_package.SourceLawDataBundleTests.test_reject_inventory_manifest_and_runtime_bytes',
    'test_precision_source_law_data_package.SourceLawDataBundleTests.test_reject_malformed_archive_metadata_and_hidden_data',
    'test_precision_synthetic_supervisor.SyntheticPolicyTests.test_invalid_policy_and_limits',
    'test_precision_synthetic_supervisor.SyntheticPolicyTests.test_unsupported_os_refuses_without_launch',
    'test_precision_synthetic_supervisor.WindowsSyntheticSupervisorTests.test_assignment_failure_terminates_only_owned_suspended_root',
    'test_precision_synthetic_supervisor.WindowsSyntheticSupervisorTests.test_capture_fault_terminates_owned_job',
    'test_precision_synthetic_supervisor.WindowsSyntheticSupervisorTests.test_child_spawn_and_breakaway_denied',
    'test_precision_synthetic_supervisor.WindowsSyntheticSupervisorTests.test_cpu_and_memory_limits',
    'test_precision_synthetic_supervisor.WindowsSyntheticSupervisorTests.test_final_accounting_overrun_rejects_even_zero_exit',
    'test_precision_synthetic_supervisor.WindowsSyntheticSupervisorTests.test_invalid_runtime_code_mode_and_scratch_before_spawn',
    'test_precision_synthetic_supervisor.WindowsSyntheticSupervisorTests.test_limits_output_streams_and_aggregate',
    'test_precision_synthetic_supervisor.WindowsSyntheticSupervisorTests.test_native_membership_image_and_wait_faults',
    'test_precision_synthetic_supervisor.WindowsSyntheticSupervisorTests.test_native_pipe_failure_statuses',
    'test_precision_synthetic_supervisor.WindowsSyntheticSupervisorTests.test_native_status_and_job_readback_fail_closed',
    'test_precision_synthetic_supervisor.WindowsSyntheticSupervisorTests.test_nonzero_exit_not_success',
    'test_precision_synthetic_supervisor.WindowsSyntheticSupervisorTests.test_prelaunch_and_preresume_cancellation',
    'test_precision_synthetic_supervisor.WindowsSyntheticSupervisorTests.test_success_exact_streams_and_no_ambient_environment',
    'test_precision_synthetic_supervisor.WindowsSyntheticSupervisorTests.test_timeout_and_cancel_do_not_kill_unrelated_process',
    'test_precision_synthetic_supervisor.WindowsSyntheticSupervisorTests.test_unlisted_inheritable_handle_is_not_inherited',
    'test_precision_system_root.RootCheck.test_actual_native_case_only',
    'test_precision_system_root.RootCheck.test_changed_path',
    'test_precision_system_root.RootCheck.test_changed_windir',
    'test_precision_system_root.RootCheck.test_dot_and_alias_rejected',
    'test_precision_system_root.RootCheck.test_native_different',
    'test_precision_system_root.RootCheck.test_other_directory',
    'test_precision_system_root.RootCheck.test_real_noncanonical_case',
    'test_precision_system_root.RootCheck.test_samefile_failure',
    'test_precision_system_root.RootCheck.test_unsafe_lock_refusal',
    'test_precision_worker_bootstrap.WorkerPure.test_curve_exact_and_refusal',
    'test_precision_worker_bootstrap.WorkerPure.test_exact_request_result',
    'test_precision_worker_bootstrap.WorkerPure.test_inert_default_and_anchor',
    'test_precision_worker_bootstrap.WorkerPure.test_refuse_bad_policy_paths',
    'test_precision_worker_bootstrap.WorkerPure.test_refuse_noncanonical_or_duplicate_policy',
    'test_precision_worker_bootstrap.WorkerPure.test_refuse_output_or_snapshot_budget',
    'test_precision_worker_bootstrap.WorkerPure.test_refuse_request_mutations',
    'test_precision_worker_bootstrap.WorkerPure.test_refuse_tampered_inputs',
    'test_precision_worker_contract.WorkerContractTests.test_bounded_resource_inventory',
    'test_precision_worker_contract.WorkerContractTests.test_exact_result_with_independent_output_bytes',
    'test_precision_worker_contract.WorkerContractTests.test_exit_evidence_fail_closed',
    'test_precision_worker_contract.WorkerContractTests.test_fixed_argv_environment_and_protocol',
    'test_precision_worker_contract.WorkerContractTests.test_no_policy_or_fixture_mismatch',
    'test_precision_worker_contract.WorkerContractTests.test_output_hash_inventory_and_type_fail_closed',
    'test_precision_worker_contract.WorkerContractTests.test_path_injection_and_scope',
    'test_precision_worker_contract.WorkerContractTests.test_policy_and_limits_validation',
    'test_precision_worker_contract.WorkerContractTests.test_request_rejects_candidate_documents',
    'test_precision_worker_contract.WorkerContractTests.test_result_cannot_override_protocol',
    'test_precision_worker_contract.WorkerContractTests.test_runtime_mismatch_and_trust',
))

TEST_DIAGNOSTIC_PATHS = (
    'object_core/precision_action_source.py',
    'object_core/precision_atomic_snapshot_synthetic_supervisor.py',
    'object_core/precision_avian_edges.py',
    'object_core/precision_avian_grid_contract.py',
    'object_core/precision_avian_owned_work.py',
    'object_core/precision_avian_scene_trust.py',
    'object_core/precision_companion_dispatch.py',
    'object_core/precision_fixture_registry.py',
    'object_core/precision_neutral_edges.py',
    'object_core/precision_owned_job_guard.py',
    'object_core/precision_owned_job_win32.py',
    'object_core/precision_owned_scratch.py',
    'object_core/precision_owned_scratch_win32.py',
    'object_core/precision_package_io.py',
    'object_core/precision_scalar_package.py',
    'object_core/precision_scalar_synthetic_supervisor.py',
    'object_core/precision_snapshot_receipt.py',
    'object_core/precision_source_law_data_package.py',
    'object_core/precision_synthetic_supervisor.py',
    'object_core/precision_system_root.py',
    'object_core/precision_win32_io.py',
    'object_core/precision_worker_contract.py',
    'scripts/ci_windows_standard_trial.py',
    'tests/core/test_precision_action_source.py',
    'tests/core/test_precision_atomic_snapshot.py',
    'tests/core/test_precision_avian_owned_work.py',
    'tests/core/test_precision_companion_dispatch.py',
    'tests/core/test_precision_fixture_registry.py',
    'tests/core/test_precision_neutral_edge_rows_v2.py',
    'tests/core/test_precision_output_finalization.py',
    'tests/core/test_precision_owned_job_guard.py',
    'tests/core/test_precision_owned_scratch.py',
    'tests/core/test_precision_package_io.py',
    'tests/core/test_precision_scalar_owned_integration.py',
    'tests/core/test_precision_scalar_package.py',
    'tests/core/test_precision_scalar_worker_contract.py',
    'tests/core/test_precision_scratch_read_handoff.py',
    'tests/core/test_precision_source_law_data_package.py',
    'tests/core/test_precision_synthetic_supervisor.py',
    'tests/core/test_precision_system_root.py',
    'tests/core/test_precision_worker_bootstrap.py',
    'tests/core/test_precision_worker_contract.py',
)


def exact_avian_lifecycle_positive(lines):
    prefix = ("test_exact_owned_lifecycle_and_mutable_output (test_precision_avian_owned_work."
              "AvianOwnedWorkTests.test_exact_owned_lifecycle_and_mutable_output) ... ")
    owner = ("AVIAN_OWNER_DIAGNOSTIC token_owner_eq_user=True token_elevated=False "
             "actual_eq_user=True actual_eq_default_owner=True "
             "root_expected_eq_user=True actual_eq_root_expected=True")
    positions = [i for i, line in enumerate(lines) if line.startswith(prefix)]
    owner_count = sum(line.count("AVIAN_OWNER_DIAGNOSTIC") for line in lines)
    if len(positions) != 1 or owner_count != 1:
        return False
    i = positions[0]
    if lines[i] == prefix + "ok":
        return lines.count(owner) == 1
    return lines[i] == prefix + owner and i+1 < len(lines) and lines[i+1] == "ok"


def sanitized_junction_fixture_rows(lines):
    pattern = re.compile(r"PRECISION_JUNCTION_FIXTURE_DIAGNOSTIC "
        r"fixture=(atomic|package) category=(timeout|exit|oserror) "
        r"returncode=(None|-?\d{1,10}) timeout_ms=(None|\d{1,5}) winerror=(None|\d{1,5}) "
        r"stderr_nonempty=(True|False) stderr_truncated=(True|False) "
        r"access_denied=(True|False) privilege=(True|False) elevation=(True|False) "
        r"not_found=(True|False) junction=(True|False)")
    rows = []
    unknown = 0
    marker = "PRECISION_JUNCTION_FIXTURE_DIAGNOSTIC "
    for line in lines:
        if marker not in line:
            continue
        match = pattern.fullmatch(line[line.index(marker):])
        if not match:
            unknown += 1
            continue
        fixture, category, rc, timeout, winerror, *flags = match.groups()
        convert = lambda value: None if value == "None" else int(value)
        rc, timeout, winerror = map(convert, (rc, timeout, winerror))
        if (rc is not None and not -2**31 <= rc <= 2**32-1
                or timeout is not None and not 0 <= timeout <= 60000
                or winerror is not None and not 0 <= winerror <= 65535):
            unknown += 1
            continue
        if len(rows) < 8:
            rows.append({"fixture": fixture, "category": category, "returncode": rc,
                         "timeout_ms": timeout, "winerror": winerror,
                         **dict(zip(("stderr_nonempty", "stderr_truncated", "access_denied",
                                     "privilege", "elevation", "not_found", "junction"),
                                    (v == "True" for v in flags)))})
    return {"rows_capped": rows, "unknown_count": min(unknown, 10000)}


def sanitized_suite_outcomes(test_text, skip_exact, overall_ok):
    # Only fixed known IDs/paths/outcome labels, bounded counts and categories.
    # Never emit log lines, exception messages, unknown IDs or absolute paths.
    outcomes = {}
    owner_rows = []
    lines = test_text.splitlines()
    row_pattern = re.compile(r"^(test_[A-Za-z0-9_]+) \(([A-Za-z0-9_.]+)\) \.\.\. (.*)$")
    owner_pattern = re.compile(r"AVIAN_OWNER_DIAGNOSTIC "
        r"token_owner_eq_user=(True|False) token_elevated=(True|False) "
        r"actual_eq_user=(True|False) actual_eq_default_owner=(True|False) "
        r"root_expected_eq_user=(True|False) actual_eq_root_expected=(True|False)")
    owner_keys = ("token_owner_eq_user", "token_elevated", "actual_eq_user",
                  "actual_eq_default_owner", "root_expected_eq_user", "actual_eq_root_expected")
    lifecycle = "test_precision_avian_owned_work.AvianOwnedWorkTests.test_exact_owned_lifecycle_and_mutable_output"
    tamper = "test_precision_avian_owned_work.AvianOwnedWorkTests.test_exact_same_size_tamper_hardlink_and_intermediate_identity"
    skip = "test_precision_worker_bootstrap.WorkerPure.test_curve_exact_and_refusal"
    fixed_status = {"ok", "FAIL", "ERROR"}
    unknown_rows = 0
    for i, line in enumerate(lines):
        match = row_pattern.fullmatch(line)
        if match:
            test, ident, tail = match.groups()
            if ident not in TEST_DIAGNOSTIC_IDS or ident.rsplit(".", 1)[-1] != test:
                unknown_rows += 1
                continue
            if tail in fixed_status:
                result = tail
            elif tail.startswith("skipped "):
                result = "skipped"
            elif ident == lifecycle and owner_pattern.fullmatch(tail):
                observation = owner_pattern.fullmatch(tail)
                if len(owner_rows) < 4:
                    owner_rows.append(dict(zip(owner_keys, (v == "True" for v in observation.groups()))))
                result = lines[i+1] if i+1 < len(lines) and lines[i+1] in fixed_status else "interleaved_unknown"
            else:
                result = "interleaved_unknown"
            entries = outcomes.setdefault(ident, [])
            if len(entries) < 4:
                entries.append(result)
        else:
            observation = owner_pattern.fullmatch(line)
            if observation and len(owner_rows) < 4:
                owner_rows.append(dict(zip(owner_keys, (v == "True" for v in observation.groups()))))
    def target(ident):
        values = outcomes.get(ident, [])
        return {"count_capped": len(values), "outcome": values[0] if len(values) == 1 else "missing_or_ambiguous"}
    summary = {}
    failed_summary_seen = False
    summary_parse_ok = True
    valid_summary = {"failures", "errors", "skipped", "expected failures", "unexpected successes"}
    for line in lines:
        match = re.fullmatch(r"FAILED \(([^\n)]{1,120})\)", line)
        if match:
            if failed_summary_seen:
                summary_parse_ok = False
                continue
            failed_summary_seen = True
            for part in match.group(1).split(", "):
                pair = re.fullmatch(r"([a-z ]{1,24})=(\d{1,3})", part)
                if (not pair or pair.group(1) not in valid_summary or pair.group(1) in summary
                        or int(pair.group(2)) > EXPECTED_TESTS):
                    summary_parse_ok = False
                    break
                summary[pair.group(1)] = int(pair.group(2))
    failure_pattern = re.compile(r"^(FAIL|ERROR): (test_[A-Za-z0-9_]+) \(([A-Za-z0-9_.]+)\)(?: \([^\n]{0,512}\))?$")
    location_pattern = re.compile(r'^  File "([^"\n]{1,512})", line (\d{1,6}), in [^\n]{1,128}$')
    exception_kinds = {"AssertionError", "FileSafetyError", "object_core.precision_win32_io.FileSafetyError",
        "PermissionError", "OSError", "RuntimeError", "ValueError", "TypeError", "FileNotFoundError",
        "ImportError", "ModuleNotFoundError", "TimeoutError", "subprocess.CalledProcessError",
        "subprocess.TimeoutExpired", "UnicodeDecodeError", "AttributeError", "KeyError", "IndexError", "ctypes.ArgumentError",
        "NotImplementedError", "SystemError", "MemoryError"}
    headers = []
    unknown_failure_count = 0
    for i, line in enumerate(lines):
        if not line.startswith(("FAIL: ", "ERROR: ")):
            continue
        match = failure_pattern.fullmatch(line)
        if not match:
            unknown_failure_count += 1
            continue
        result, test, ident = match.groups()
        if ident not in TEST_DIAGNOSTIC_IDS or ident.rsplit(".", 1)[-1] != test:
            unknown_failure_count += 1
            continue
        headers.append((i, result, ident))
    failures = []
    for i, result, ident in headers[:32]:
        locations = []
        categories = []
        winerrors = []
        for line in lines[i+1:min(len(lines), i+1001)]:
            if line.startswith(("=====", "FAIL: ", "ERROR: ", "Ran ")):
                break
            match = location_pattern.fullmatch(line)
            if match:
                location = match.group(1).replace("\\", "/")
                allowed = [p for p in TEST_DIAGNOSTIC_PATHS if location == p or location.endswith("/"+p)]
                number = int(match.group(2))
                if len(allowed) == 1 and 1 <= number <= 100000 and len(locations) < 16:
                    locations.append({"path": allowed[0], "line": number})
            category = line.partition(":")[0]
            if category in exception_kinds:
                if category not in categories and len(categories) < 8:
                    categories.append(category)
                for code in re.findall(r"\[WinError (\d{1,5})\]", line):
                    value = int(code)
                    if 1 <= value <= 65535 and value not in winerrors and len(winerrors) < 8:
                        winerrors.append(value)
        failures.append({"test_id": ident, "outcome": result, "locations": locations,
                         "exception_categories": categories, "winerrors": winerrors})
    return {"historical_skip_row_exact": bool(skip_exact), "overall_ok_skipped_1": bool(overall_ok),
            "failed_summary_seen": failed_summary_seen, "failed_summary_parse_ok": summary_parse_ok,
            "failed_summary": summary if summary_parse_ok else {},
            "fixed_test_outcomes": {ident: target(ident) for ident in (lifecycle, tamper, skip)},
            "avian_owner_equality_rows_capped": owner_rows,
            "junction_fixture_diagnostics": sanitized_junction_fixture_rows(lines),
            "recognized_test_ids": len(outcomes), "unknown_verbose_rows": min(unknown_rows, 10000),
            "failure_blocks": failures, "known_failure_block_count": min(len(headers), 10000),
            "unknown_failure_block_count": min(unknown_failure_count, 10000),
            "failure_blocks_truncated": len(headers) > 32}


def sanitized_evidence(root, root_id, output, output_id, require_complete):
    # Only exact known result rows, validated counts, module names and hashes.
    # Raw logs may contain transient runner paths; never emit or upload them.
    data = read_result(root, root_id, output, output_id, "identity.json", 4096,
                       optional=not require_complete)
    if data is not None:
        identity_record = json.loads(data.decode("utf-8"))
        require(identity_record == {"owner_eq_user": True, "elevated": False,
                                    "admin_enabled": False, "primary": True},
                "Unsupported independent child identity")
        print("TRIAL_CHILD_IDENTITY owner_eq_user=True elevated=False admin_enabled=False primary=True")
    else:
        require(not require_complete, "Missing independent child identity")
    data = read_result(root, root_id, output, output_id, "probe.json", 4096,
                       optional=not require_complete)
    if data is not None:
        probes = json.loads(data.decode("utf-8"))
        require(probes == {"protected_file_write_denied": 3,
                           "protected_dir_create_denied": 4}, "Wrong bounded access probe receipt")
        print("TRIAL_CHILD_ACCESS protected_file_write_denied=3 protected_dir_create_denied=4")
    data = read_result(root, root_id, output, output_id, "command-00.log", 2 * 1024 ** 2,
                       optional=not require_complete)
    if data is None:
        return
    test_text = data.decode("utf-8", errors="replace").replace("\r\n", "\n")
    counts = re.findall(r"^Ran (\d{1,4}) tests in [\d.]{1,16}s$", test_text, re.MULTILINE)
    require(len(counts) <= 1, "Ambiguous test count")
    ok = bool(re.search(r"^OK \(skipped=1\)$", test_text, re.MULTILINE))
    skipped = [row for row in test_text.splitlines() if "... skipped " in row]
    expected_skip = ("test_curve_exact_and_refusal (test_precision_worker_bootstrap."
                     "WorkerPure.test_curve_exact_and_refusal) ... skipped "
                     "'NumPy is supplied by pinned Blender runtime'")
    skip_exact = skipped == [expected_skip]
    names = ("test_exact_owned_lifecycle_and_mutable_output",
             "test_exact_same_size_tamper_hardlink_and_intermediate_identity")
    lines = test_text.splitlines()
    positives = {test: lines.count(test + " (test_precision_avian_owned_work."
                                   "AvianOwnedWorkTests." + test + ") ... ok") == 1 for test in names}
    positives["test_exact_owned_lifecycle_and_mutable_output"] = exact_avian_lifecycle_positive(lines)
    print("TRIAL_TEST_EVIDENCE", json.dumps({"counts": counts, "expected_skip_ok": ok and skip_exact,
                                             "positives": positives, "sha256": hashlib.sha256(data).hexdigest()}))
    diagnostic = sanitized_suite_outcomes(test_text, skip_exact, ok)
    print("TRIAL_SUITE_FAILURE_DIAGNOSTIC", json.dumps({"log_sha256": hashlib.sha256(data).hexdigest(),
          **diagnostic}, sort_keys=True), flush=True)
    if require_complete:
        require(counts == [str(EXPECTED_TESTS)] and ok and skip_exact and all(positives.values()),
                "Exact expected precision suite success not established")
    for i, module in enumerate(MODULES, 1):
        data = read_result(root, root_id, output, output_id, "command-%02d.log" % i,
                           65536, optional=not require_complete)
        if data is None:
            continue
        report = data.decode("utf-8", errors="replace").replace("\r\n", "\n").replace("\\", "/")
        pattern = r"^object_core/" + re.escape(module) + r"\.py\s+\d{1,7}\s+\d{1,7}\s+(\d{1,3})%"
        values = re.findall(pattern, report, re.MULTILINE)
        require(len(values) <= 1, "Ambiguous coverage report")
        print("TRIAL_COVERAGE_EVIDENCE", json.dumps({"module": module, "percent": values,
                                                     "sha256": hashlib.sha256(data).hexdigest()}))
        if require_complete:
            require(len(values) == 1 and 90 <= int(values[0]) <= 100,
                    "Exact per-module coverage gate not observed")


def bounded_scratch_dacl_metadata(owner, dacl, descriptor, parent_sid, deadline):
    # Both a native SDDL descriptor and queried descriptor must be validated
    # and bounded before any SID or ACE read; no raw values are emitted.
    phase_check(deadline)
    require(owner.value and dacl.value and descriptor.value and valid_descriptor(descriptor),
            "Invalid diagnostic scratch security descriptor")
    size = descriptor_length(descriptor)
    require(20 <= size <= 4096 and descriptor.value <= owner.value <= descriptor.value + size - 8
            and descriptor.value <= dacl.value <= descriptor.value + size - 8,
            "Diagnostic scratch descriptor boundary invalid")
    owner_count = C.c_ubyte.from_address(owner.value + 1).value
    owner_length = 8 + 4 * owner_count
    require(8 <= owner_length <= 68 and owner.value + owner_length <= descriptor.value + size,
            "Diagnostic scratch owner SID boundary invalid")
    owner_sid = sid_bytes(owner)
    require(len(owner_sid) == owner_length, "Diagnostic scratch owner SID length invalid")
    expected = {"system": well_known_sid(22), "parent": parent_sid,
                "builtin_administrators": well_known_sid(26),
                "owner_rights": well_known_sid(71)}
    def relationship(sid):
        flags = {label: sid == value for label, value in expected.items()}
        flags["unknown"] = not any(flags.values())
        return flags
    control, revision = W.WORD(), DWORD()
    require(get_security_control(descriptor, C.byref(control), C.byref(revision)),
            "Cannot read diagnostic scratch DACL control")
    info = (DWORD * 3)()
    require(get_acl_info(dacl, info, C.sizeof(info), 2)
            and 1 <= info[0] <= 12 and 8 <= info[1] <= 4096
            and dacl.value + info[1] <= descriptor.value + size,
            "Cannot inspect bounded diagnostic scratch DACL")
    rows = []
    for index in range(info[0]):
        phase_check(deadline)
        ace = P()
        require(get_ace(dacl, index, C.byref(ace)) and ace.value
                and dacl.value + 8 <= ace.value <= dacl.value + info[1] - 4,
                "Invalid diagnostic scratch ACE boundary")
        typ = C.c_ubyte.from_address(ace.value).value
        flags = C.c_ubyte.from_address(ace.value + 1).value
        ace_size = W.WORD.from_address(ace.value + 2).value
        require(4 <= ace_size <= 4096 and ace.value + ace_size <= dacl.value + info[1],
                "Invalid diagnostic scratch ACE size")
        row = {"type": typ, "flags": flags, "inherited": bool(flags & 16)}
        if typ in (0, 1):
            require(ace_size >= 16, "Invalid diagnostic standard ACE size")
            sid_ptr = ace.value + 8
            sub_count = C.c_ubyte.from_address(sid_ptr + 1).value
            length = 8 + 4 * sub_count
            require(8 <= length <= 68 and length + 8 <= ace_size,
                    "Invalid diagnostic standard ACE SID boundary")
            principal = sid_bytes(P(sid_ptr))
            require(len(principal) == length, "Invalid diagnostic standard ACE SID length")
            row.update({"mask": DWORD.from_address(ace.value + 4).value,
                        "principal": relationship(principal)})
        else:
            row.update({"mask": None, "principal": {"unknown": True}})
        rows.append(row)
    phase_check(deadline)
    return {"owner": relationship(owner_sid), "protected": bool(control.value & 0x1000),
            "ace_count": len(rows), "aces": rows}


def exact_base_scratch_dacl(metadata):
    categories = ("system", "parent", "builtin_administrators", "owner_rights", "unknown")
    def only(role):
        return {key: key == role for key in categories}
    if not (metadata["protected"] and metadata["owner"] == only("parent")
            and metadata["ace_count"] == len(metadata["aces"]) == 2):
        return False
    roles = set()
    for ace in metadata["aces"]:
        if not (ace["type"] == 0 and ace["flags"] == 3 and not ace["inherited"]
                and ace["mask"] == 0x001F01FF):
            return False
        match = [role for role in ("system", "parent") if ace["principal"] == only(role)]
        if len(match) != 1:
            return False
        roles.add(match[0])
    return roles == {"system", "parent"}


def scratch_dacl_read_only(root, parent_sid, deadline, explicit=False):
    # Query only the newly created, exactly scoped empty scratch.
    phase_check(deadline)
    owner, dacl, descriptor = P(), P(), P()
    status = get_named_security(str(root), 1, 0x1 | 0x4, C.byref(owner), None,
                                C.byref(dacl), None, C.byref(descriptor))
    try:
        require(status == 0 and owner.value and dacl.value and descriptor.value,
                "Cannot read diagnostic scratch DACL")
        metadata = bounded_scratch_dacl_metadata(owner, dacl, descriptor, parent_sid, deadline)
        print("TRIAL_SCRATCH_DACL_METADATA", json.dumps({
              **metadata, "path_category": ("new_empty_explicit_protected_root" if explicit
                                           else "new_empty_mkdtemp_root"),
              "acl_mutated": False, "account_creation": False}, sort_keys=True), flush=True)
        return metadata
    finally:
        if descriptor.value:
            require(not local_free(descriptor), "Cannot free queried scratch descriptor")


def create_exact_protected_scratch(runner_temp, parent_sid, deadline):
    # Never change an existing path or ambient ACL. CreateDirectoryW receives
    # an exact protected two-principal descriptor for a unique new empty root.
    phase_check(deadline)
    require(parent_sid not in (well_known_sid(22), well_known_sid(26), well_known_sid(71))
            and C.sizeof(ScratchSecurityAttributes) == 24,
            "Unsupported explicit scratch parent or native layout")
    root = runner_temp / ("aa_trial_" + secrets.token_hex(8))
    require(root.parent == runner_temp and len(str(root)) < 100 and not os.path.lexists(root),
            "Unsupported or colliding explicit scratch path")
    parent_text = sid_text(parent_sid)
    require(len(parent_text) <= 184 and re.fullmatch(r"S-1-\d+(?:-\d+)+", parent_text),
            "Unsupported explicit scratch parent identity")
    # O: sets exact TokenUser owner at creation; D:P disallows ambient ACEs.
    sddl = "O:" + parent_text + "D:P(A;OICI;FA;;;SY)(A;OICI;FA;;;" + parent_text + ")"
    descriptor, length = P(), DWORD()
    descriptor_freed = False
    try:
        require(convert_sddl(sddl, 1, C.byref(descriptor), C.byref(length))
                and descriptor.value and valid_descriptor(descriptor)
                and 20 <= length.value <= 4096 and descriptor_length(descriptor) == length.value,
                "Cannot construct exact explicit scratch descriptor")
        owner, dacl = P(), P()
        owner_defaulted, dacl_present, dacl_defaulted = BOOL(), BOOL(), BOOL()
        require(descriptor_owner(descriptor, C.byref(owner), C.byref(owner_defaulted))
                and descriptor_dacl(descriptor, C.byref(dacl_present), C.byref(dacl),
                                    C.byref(dacl_defaulted))
                and not owner_defaulted.value and dacl_present.value and not dacl_defaulted.value,
                "Explicit scratch descriptor is incomplete or defaulted")
        metadata = bounded_scratch_dacl_metadata(owner, dacl, descriptor, parent_sid, deadline)
        require(exact_base_scratch_dacl(metadata), "Explicit scratch descriptor is not exact")
        attributes = ScratchSecurityAttributes(C.sizeof(ScratchSecurityAttributes), descriptor, False)
        phase_check(deadline)
        require(create_directory(str(root), C.byref(attributes)),
                "Cannot create unique explicit protected scratch")
    finally:
        if descriptor.value:
            descriptor_freed = not bool(local_free(descriptor))
    # The caller establishes exact root identity and cleanup before checking
    # this free receipt, so a rare LocalFree failure cannot orphan a directory.
    return root, descriptor_freed


def scratch_dacl_ancestors(runner_temp):
    require(runner_temp.is_absolute(), "Diagnostic runner temp is not absolute")
    identities = []
    for item in tuple(reversed(runner_temp.parents)) + (runner_temp,):
        item_id = box_identity(item)  # rejects reparse before resolving child
        require(item.resolve(strict=True) == item, "Noncanonical diagnostic scratch ancestor")
        identities.append(item_id)
    return tuple(identities)


def scratch_dacl_only_trial(runner_temp, deadline, explicit=False):
    require(os.environ.get("GITHUB_REF") == "refs/pull/452/merge"
            and os.environ.get("GITHUB_REPOSITORY", "").casefold() == "jhodges0845/asset-assistant"
            and os.environ.get("GITHUB_HEAD_REF") == "avian-prepared-grid-path-budget-dec31"
            and os.environ.get("GITHUB_BASE_REF") == "main"
            and sys.version_info[:3] == (3, 12, 10),
            "Exact hosted PR452 and CPython diagnostic scope required")
    phase_check(deadline)
    parent_sid, _ = identity(current_process())
    require(parent_sid != well_known_sid(22), "LocalSystem diagnostic parent unsupported")
    ancestor_ids = scratch_dacl_ancestors(runner_temp)
    phase_check(deadline)
    if explicit:
        root, descriptor_freed = create_exact_protected_scratch(runner_temp, parent_sid, deadline)
    else:
        root = Path(tempfile.mkdtemp(prefix="aa_trial_", dir=runner_temp))
        descriptor_freed = True
    root_id = None
    try:
        root_id = box_identity(root)
        require(descriptor_freed, "Cannot free explicit scratch descriptor")
        require(root.parent == runner_temp and len(str(root)) < 100
                and scratch_dacl_ancestors(runner_temp) == ancestor_ids
                and root.resolve(strict=True) == root and box_identity(root) == root_id,
                "Unsupported diagnostic scratch")
        require(not any(root.iterdir()), "Diagnostic scratch is not empty")
        metadata = scratch_dacl_read_only(root, parent_sid, deadline, explicit=explicit)
        if explicit:
            require(exact_base_scratch_dacl(metadata), "Created scratch DACL or owner is not exact")
            print("TRIAL_EXPLICIT_SCRATCH_VERIFIED exact_owner_parent=True "
                  "exact_protected_system_parent_full=True ambient_principals=False", flush=True)
    finally:
        require(root_id is not None and root.parent == runner_temp
                and scratch_dacl_ancestors(runner_temp) == ancestor_ids
                and box_identity(root) == root_id and root.resolve(strict=True) == root
                and not any(root.iterdir()),
                "Diagnostic scratch cleanup held: identity or emptiness not established")
        root.rmdir()
        require(not os.path.lexists(root), "Diagnostic scratch cleanup failed")
        print("TRIAL_SCRATCH_DACL_CLEANUP exact_scratch_removed=True account_creation_not_attempted=True",
              flush=True)
    phase_check(deadline)
    print("TRIAL_SCRATCH_DACL_ONLY_COMPLETE read_only_acl=True account_creation=False "
          "runtime_copy=False child_execution=False", flush=True)


def parent(checkout_only=False, preaccount_only=False, scratch_acl_only=False,
           protected_scratch_only=False, checkout_status_only=False,
           content_preaccount_only=False):
    parent_start = time.monotonic()
    host_guard()
    # Runner first step records system-wide QPC clock before checkout/setup.
    # If unavailable or incompatible with Python's monotonic clock, hold.
    job_start = float(os.environ["AA_CI_JOB_MONOTONIC"])
    require(job_start > 0 and 0 <= parent_start - job_start < 150,
            "Hosted job wall reserve unavailable or exhausted")
    preaccount_deadline = min(parent_start + TRIAL_PREACCOUNT_SECONDS, job_start + 150)
    pip_cutoff = min(parent_start + TRIAL_PIP_CUTOFF_SECONDS, job_start + 210)
    launch_cutoff = min(parent_start + TRIAL_LAUNCH_CUTOFF_SECONDS, job_start + 300)
    postcheck_cutoff = min(parent_start + TRIAL_POSTCHECK_CUTOFF_SECONDS, job_start + 520)
    runner_temp = Path(os.environ["RUNNER_TEMP"])
    checkout = Path(os.environ["GITHUB_WORKSPACE"])
    require(sum((checkout_only, preaccount_only, scratch_acl_only, protected_scratch_only,
                 checkout_status_only, content_preaccount_only)) <= 1, "Unexpected diagnostic modes")
    if scratch_acl_only or protected_scratch_only:
        require(checkout.is_absolute() and runner_temp.is_absolute()
                and runner_temp != checkout and runner_temp not in checkout.parents
                and checkout not in runner_temp.parents,
                "Diagnostic scratch overlaps checkout")
        scratch_dacl_only_trial(runner_temp, preaccount_deadline, explicit=protected_scratch_only)
        return
    for root_path in (runner_temp, checkout):
        require(root_path.is_absolute() and root_path == root_path.resolve(strict=True),
                "Runner path is not canonical")
        for item in (root_path,) + tuple(root_path.parents):
            ensure_regular(item, True)
    require(runner_temp != checkout and runner_temp not in checkout.parents,
            "Runner workspace and trial scratch overlap")
    if checkout_only or preaccount_only or checkout_status_only or content_preaccount_only:
        verify_trial_checkout(checkout, preaccount_deadline, status_diagnostic=checkout_status_only,
                              content_authoritative=content_preaccount_only)
        if content_preaccount_only:
            preflight_python_projection(preaccount_deadline)
            print("TRIAL_CONTENT_PREACCOUNT_ONLY_COMPLETE read_only=True account_creation=False "
                  "runtime_copy=False projected_runtime_execution=False scratch=False", flush=True)
        elif checkout_status_only:
            print("TRIAL_CHECKOUT_STATUS_ONLY_COMPLETE read_only=True account_creation=False "
                  "runtime=False scratch=False", flush=True)
        elif preaccount_only:
            preflight_python_projection(preaccount_deadline)
            print("TRIAL_PREACCOUNT_ONLY_COMPLETE read_only=True account_creation=False "
                  "runtime_copy=False projected_runtime_execution=False scratch=False", flush=True)
        else:
            print("TRIAL_CHECKOUT_ONLY_COMPLETE read_only=True account_creation=False runtime=False scratch=False",
                  flush=True)
        return
    # Both immutable pre-account proofs precede any scratch or account creation.
    # The strict status diagnostic can record same-run exact tracked-byte proof
    # on a missing-only status subset, but still raises before returning.
    # Never pass content_authoritative=True on the normal account path.
    verified_checkout = verify_trial_checkout(checkout, preaccount_deadline, status_diagnostic=True)
    verified_runtime = preflight_python_projection(preaccount_deadline)
    parent_sid, _ = identity(current_process())
    require(parent_sid != well_known_sid(22), "LocalSystem logon parent unsupported")
    root_ancestors = scratch_dacl_ancestors(runner_temp)
    phase_check(preaccount_deadline)
    root, descriptor_freed = create_exact_protected_scratch(runner_temp, parent_sid, preaccount_deadline)
    root_identity = sid = expected_profile = pw = None
    created = False
    account_attempted = False
    failed_creation_absent = False
    state = {"job_empty": True}
    try:
        root_identity = box_identity(root)
        require(descriptor_freed, "Cannot free explicit scratch descriptor")
        source, tools, coverage, output = (root / n for n in ("src", "python", "coverage", "result"))
        require(root.parent == runner_temp and len(str(root)) < 100
                and scratch_dacl_ancestors(runner_temp) == root_ancestors
                and root.resolve(strict=True) == root and box_identity(root) == root_identity
                and not any(root.iterdir()), "Unsupported trial scratch")
        metadata = scratch_dacl_read_only(root, parent_sid, preaccount_deadline, explicit=True)
        require(exact_base_scratch_dacl(metadata), "Created scratch DACL or owner is not exact")
        print("TRIAL_EXPLICIT_SCRATCH_VERIFIED exact_owner_parent=True "
              "exact_protected_system_parent_full=True ambient_principals=False", flush=True)
        domain = os.environ["COMPUTERNAME"]
        name = "aa_ci_" + secrets.token_hex(5)
        profile_key = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\ProfileList"
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, profile_key) as key:
            profiles_dir, _ = winreg.QueryValueEx(key, "ProfilesDirectory")
        profiles_path = Path(os.path.expandvars(profiles_dir))
        require(profiles_path.is_absolute() and profiles_path == profiles_path.resolve(strict=True),
                "Profiles directory not canonical")
        ensure_regular(profiles_path, True)
        expected_profile = profiles_path / name
        require(not os.path.lexists(expected_profile), "Trial profile collision")
        pw = password_buffer()
        require(identity(current_process())[0] == parent_sid,
                "Explicit scratch parent identity changed before account creation")
        require(account_sid(domain, name, absent_ok=True) is None, "Trial account collision")
        info = UserInfo1(name, C.addressof(pw), 0, 1, None, "Disposable precision test account",
                         0x0001 | 0x0200, None)  # UF_SCRIPT | UF_NORMAL_ACCOUNT
        param = DWORD()
        phase_check(preaccount_deadline, "Pre-account wall budget exceeded; no account attempted")
        account_attempted = True
        status = net_add(None, 1, C.byref(info), C.byref(param))
        if status != 0:
            # Even native failure is not proof of no side effect. Only accept
            # exact fresh absence; never adopt/delete an unproven account.
            failed_creation_absent = account_sid(domain, name, absent_ok=True) is None
            require(failed_creation_absent, "Trial account creation outcome uncertain")
            raise TrialError("Trial account creation failed; exact account absent")
        created = True
        sid = account_sid(domain, name)
        acl(root, parent_sid, sid, output, pip_cutoff)
        head = copy_tracked_source(checkout, source, verified_checkout,
                                   min(time.monotonic() + TRIAL_POSTCOPY_SECONDS, pip_cutoff))
        # Construct the exact observed regular runtime projection, never the unused alias.
        copy_python_projection(Path(sys.executable).parent, tools, verified_runtime, pip_cutoff)
        phase_check(pip_cutoff, "Tool preparation exceeded pre-pip wall reserve")
        coverage.mkdir()
        checked_command([sys.executable, "-I", "-B", "-m", "pip", "--disable-pip-version-check",
                         "install", "--no-deps", "--target", str(coverage), "coverage==7.17.0"],
                        timeout=90)
        phase_check(launch_cutoff, "Preparation exceeded child launch reserve")
        initial = {key: inventory(path, launch_cutoff) for key, path in
                   (("source", source), ("python", tools), ("coverage", coverage))}
        output.joinpath("temp").mkdir()
        assert_access(root, parent_sid, sid, protected=True)
        for read_only in (source, tools, coverage):
            verify_readonly_tree(read_only, parent_sid, sid, launch_cutoff)
        assert_access(output, parent_sid, sid, writable=True)
        assert_access(output / "temp", parent_sid, sid, writable=True)
        print("TRIAL_ACL_READBACK exact_inputs_read_execute=True exact_results_modify=True",
              flush=True)
        input_ids = {path: directory_identities(path, launch_cutoff) for path in (source, tools, coverage)}
        output_id = box_identity(output)
        # The child results are isolated; preserve evidence from any failure, but not false green.
        phase_check(launch_cutoff, "Insufficient hosted wall reserve for child and cleanup")
        try:
            accounting = launch(domain, name, pw, sid, tools / "python.exe", source, output,
                                coverage, expected_profile, state)
        except BaseException:
            if state["job_empty"]:
                sanitized_evidence(root, root_identity, output, output_id, False)
            raise
        receipt_bytes = read_result(root, root_identity, output, output_id, "receipt.json", 4096)
        receipt = json.loads(receipt_bytes.decode("utf-8"))
        require(type(receipt) is dict and set(receipt) == {"identity", "commands"}
                and receipt.get("identity") == {"owner_eq_user": True, "elevated": False,
                                           "admin_enabled": False, "primary": True}
                and receipt.get("commands") == [{"index": i, "exit": 0} for i in range(13)],
                "Incomplete trial receipt")
        sanitized_evidence(root, root_identity, output, output_id, True)
        for key, path in (("source", source), ("python", tools), ("coverage", coverage)):
            require(directory_identities(path, postcheck_cutoff) == input_ids[path]
                    and inventory(path, postcheck_cutoff) == initial[key],
                    "Protected input directory or inventory changed")
            verify_readonly_tree(path, parent_sid, sid, postcheck_cutoff)
        assert_access(root, parent_sid, sid, protected=True)
        assert_access(output, parent_sid, sid, writable=True)
        phase_check(postcheck_cutoff, "Post-trial verification exceeded cleanup reserve")
        print("TRIAL_RESULT", json.dumps({"head": head, "accounting": accounting,
                                           "commands": receipt["commands"]}, sort_keys=True))
    finally:
        if pw is not None:
            zero_password(pw)
        if created:
            require(sid is not None and state["job_empty"],
                    "Cleanup held: unknown account or unproven Job empty")
            remove_profile_and_account(domain, name, sid, expected_profile)
        elif account_attempted:
            require(failed_creation_absent, "Cleanup held: failed account creation absence uncertain")
        # If trial cleanup or identity fails, hold rather than recursively deleting unknown paths.
        require(root_identity is not None and root.parent == runner_temp
                and scratch_dacl_ancestors(runner_temp) == root_ancestors,
                "Trial scratch cleanup held: identity not established")
        verify_cleanup_tree(root, root_identity)
        shutil.rmtree(root)
        require(not os.path.lexists(root), "Trial scratch cleanup failed")
        print("TRIAL_CLEANUP exact_scratch_removed=True " +
              ("exact_account_removed=True" if created else
               "failed_creation_exact_account_absent=True" if account_attempted else
               "account_creation_not_attempted=True"), flush=True)


if __name__ == "__main__":
    # Avoid printing path, SID, secrets, or raw exception details.
    try:
        if len(sys.argv) == 5 and sys.argv[1] == "--child":
            child(*(Path(p) for p in sys.argv[2:]))
        elif sys.argv[1:] == ["--checkout-only"]:
            parent(checkout_only=True)
        elif sys.argv[1:] == ["--preaccount-only"]:
            parent(preaccount_only=True)
        elif sys.argv[1:] == ["--scratch-acl-only"]:
            parent(scratch_acl_only=True)
        elif sys.argv[1:] == ["--protected-scratch-only"]:
            parent(protected_scratch_only=True)
        elif sys.argv[1:] == ["--checkout-status-only"]:
            parent(checkout_status_only=True)
        elif sys.argv[1:] == ["--content-preaccount-only"]:
            parent(content_preaccount_only=True)
        elif len(sys.argv) == 1:
            parent()
        else:
            raise TrialError("Unexpected trial command")
    except TrialError as error:
        print("TRIAL_HELD:", str(error), file=sys.stderr, flush=True)
        raise SystemExit(1)
    except BaseException:
        print("TRIAL_HELD: unexpected isolated trial failure", file=sys.stderr, flush=True)
        raise SystemExit(1)
