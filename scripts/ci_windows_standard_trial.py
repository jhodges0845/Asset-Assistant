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


def verify_readonly_tree(root, parent_sid, child_sid):
    for parent, dirs, files in os.walk(root, followlinks=False):
        parent = Path(parent)
        ensure_regular(parent, True)
        assert_access(parent, parent_sid, child_sid)
        for name in dirs:
            ensure_regular(parent / name, True)
        for name in files:
            leaf = parent / name
            ensure_regular(leaf)
            assert_access(leaf, parent_sid, child_sid)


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


def inventory(root):
    ensure_regular(root, True)
    result = {"files": {}, "directories": ["."]}
    for parent, dirs, files in os.walk(root, followlinks=False):
        parent = Path(parent)
        for name in dirs:
            leaf = parent / name
            ensure_regular(leaf, True)
            result["directories"].append(leaf.relative_to(root).as_posix())
        for name in files:
            leaf = parent / name
            result["files"][leaf.relative_to(root).as_posix()] = digest(leaf)
    result["directories"].sort()
    return result


def directory_identities(root):
    # In addition to the directory inventory, preserve each original physical
    # directory identity; empty-directory replacement is not invisible.
    result = {".": box_identity(root)}
    for parent, dirs, _ in os.walk(root, followlinks=False):
        parent = Path(parent)
        for name in dirs:
            leaf = parent / name
            result[leaf.relative_to(root).as_posix()] = box_identity(leaf)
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


def acl(root, parent_sid, child_sid, result_dir):
    # Change only newly-created and uniquely-owned trial paths, never existing system paths.
    system = Path(os.environ["SystemRoot"]) / "System32" / "icacls.exe"
    ensure_regular(system)
    parent, child = sid_text(parent_sid), sid_text(child_sid)
    checked_command([str(system), str(root), "/inheritance:r", "/grant:r",
                     "*S-1-5-18:(OI)(CI)F", "*" + parent + ":(OI)(CI)F",
                     "*" + child + ":(OI)(CI)RX"])
    result_dir.mkdir()
    checked_command([str(system), str(result_dir), "/grant:r", "*" + child + ":(OI)(CI)M"])


def copy_tracked_source(checkout, source):
    # Only regular files tracked at the actual reviewed checkout HEAD; no .git or credentials.
    head = checked_command(["git", "-C", str(checkout), "rev-parse", "HEAD"]).decode().strip()
    require(head == os.environ["GITHUB_SHA"], "Checkout identity differs from reviewed event SHA")
    require(not checked_command(["git", "-C", str(checkout), "status", "--porcelain",
                                 "--untracked-files=no"]), "Tracked checkout changes present")
    raw = checked_command(["git", "-C", str(checkout), "ls-files", "-z", "--stage"])
    source.mkdir()
    for entry in raw.split(b"\0"):
        if not entry:
            continue
        meta, raw_name = entry.split(b"\t", 1)
        mode, oid, stage = meta.decode().split()
        name = raw_name.decode("utf-8")
        rel = Path(name)
        require(mode in ("100644", "100755") and stage == "0" and rel.parts
                and not rel.is_absolute() and not rel.drive
                and all(p.casefold() not in ("..", ".git") and p.rstrip(" .") == p
                        and ":" not in p for p in rel.parts),
                "Unsupported tracked source entry")
        content = checked_command(["git", "-C", str(checkout), "cat-file", "blob", oid])
        require(hashlib.sha1(b"blob " + str(len(content)).encode() + b"\0"
                             + content).hexdigest() == oid, "Tracked source blob changed")
        dest = source / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        require(not dest.exists(), "Tracked source collision")
        dest.write_bytes(content)
    return head


def immutable_copy(source, dest):
    # Copy only verified regular leaves; no reparse traversal.
    before = inventory(source)
    shutil.copytree(source, dest)
    require(inventory(dest) == before and inventory(source) == before,
            "Tool copy not byte-identical")
    return before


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
    print("TRIAL_TEST_EVIDENCE", json.dumps({"counts": counts, "expected_skip_ok": ok and skip_exact,
                                             "positives": positives, "sha256": hashlib.sha256(data).hexdigest()}))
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


def parent():
    host_guard()
    runner_temp = Path(os.environ["RUNNER_TEMP"])
    checkout = Path(os.environ["GITHUB_WORKSPACE"])
    for root_path in (runner_temp, checkout):
        require(root_path.is_absolute() and root_path == root_path.resolve(strict=True),
                "Runner path is not canonical")
        for item in (root_path,) + tuple(root_path.parents):
            ensure_regular(item, True)
    require(runner_temp != checkout and runner_temp not in checkout.parents,
            "Runner workspace and trial scratch overlap")
    root = Path(tempfile.mkdtemp(prefix="aa_trial_", dir=runner_temp))
    root_identity = sid = expected_profile = pw = None
    created = False
    account_attempted = False
    failed_creation_absent = False
    state = {"job_empty": True}
    try:
        root_identity = box_identity(root)
        source, tools, coverage, output = (root / n for n in ("src", "python", "coverage", "result"))
        require(root.parent == runner_temp and len(str(root)) < 100, "Unsupported trial scratch")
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
        parent_sid, _ = identity(current_process())
        require(parent_sid != well_known_sid(22), "LocalSystem logon parent unsupported")
        require(account_sid(domain, name, absent_ok=True) is None, "Trial account collision")
        info = UserInfo1(name, C.addressof(pw), 0, 1, None, "Disposable precision test account",
                         0x0001 | 0x0200, None)  # UF_SCRIPT | UF_NORMAL_ACCOUNT
        param = DWORD()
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
        acl(root, parent_sid, sid, output)
        head = copy_tracked_source(checkout, source)
        # Copy exact setup-python runtime rather than changing its ACL.
        immutable_copy(Path(sys.executable).parent, tools)
        coverage.mkdir()
        checked_command([sys.executable, "-I", "-B", "-m", "pip", "--disable-pip-version-check",
                         "install", "--no-deps", "--target", str(coverage), "coverage==7.17.0"],
                        timeout=90)
        initial = {key: inventory(path) for key, path in
                   (("source", source), ("python", tools), ("coverage", coverage))}
        output.joinpath("temp").mkdir()
        assert_access(root, parent_sid, sid, protected=True)
        for read_only in (source, tools, coverage):
            verify_readonly_tree(read_only, parent_sid, sid)
        assert_access(output, parent_sid, sid, writable=True)
        assert_access(output / "temp", parent_sid, sid, writable=True)
        print("TRIAL_ACL_READBACK exact_inputs_read_execute=True exact_results_modify=True",
              flush=True)
        input_ids = {path: directory_identities(path) for path in (source, tools, coverage)}
        output_id = box_identity(output)
        # The child results are isolated; preserve evidence from any failure, but not false green.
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
            require(directory_identities(path) == input_ids[path] and inventory(path) == initial[key],
                    "Protected input directory or inventory changed")
            verify_readonly_tree(path, parent_sid, sid)
        assert_access(root, parent_sid, sid, protected=True)
        assert_access(output, parent_sid, sid, writable=True)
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
        require(root_identity is not None and root.parent == runner_temp,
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
