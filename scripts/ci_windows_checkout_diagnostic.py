# SPDX-License-Identifier: GPL-3.0-or-later
"""One-shot read-only checkout diagnostics for the scoped hosted CI trial."""
import hashlib
import json
import os
import shutil
from pathlib import Path
import stat
import subprocess
import sys


class Held(RuntimeError):
    pass


def need(value, message):
    if not value:
        raise Held(message)


def call(*args, allowed=(0,), input_bytes=None):
    result = subprocess.run([str(git_exe), "--no-pager", *args], cwd=checkout, env=git_env,
                            input=input_bytes, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            timeout=30, check=False)
    need(result.returncode in allowed and len(result.stdout) <= 16 * 1024 ** 2,
         "Read-only bounded Git inspection failed")
    return result.returncode, result.stdout


def safe_git_environment():
    # Same trusted installed Git and standard user configuration, but no inherited
    # GIT_CONFIG/INDEX/WORKTREE/TRACE etc. override or credential environment.
    need(not any(key.upper().startswith("GIT_") and key.upper() not in
                 ("GIT_OPTIONAL_LOCKS", "GIT_TERMINAL_PROMPT") for key in os.environ),
         "Unexpected Git environment override")
    exe_name = shutil.which("git")
    need(exe_name is not None, "Installed Git executable unavailable")
    exe = Path(exe_name)
    need(exe.is_absolute() and exe.resolve(strict=True) == exe and checkout not in exe.parents,
         "Installed Git executable identity unsupported")
    for parent in exe.parents:
        safe_stat(parent, True)
    safe_stat(exe)
    keys = ("SystemRoot", "WINDIR", "SYSTEMDRIVE", "ComSpec", "USERPROFILE",
            "HOME", "HOMEDRIVE", "HOMEPATH", "TEMP", "TMP", "LOCALAPPDATA", "APPDATA",
            "PATHEXT")
    env = {key: os.environ[key] for key in keys if key in os.environ}
    env["PATH"] = str(exe.parent) + ";" + str(Path(os.environ["SystemRoot"]) / "System32")
    env["GIT_OPTIONAL_LOCKS"] = "0"  # status may not refresh/write index
    env["GIT_TERMINAL_PROMPT"] = "0"
    return exe, env


def text(value):
    return value.decode("utf-8", errors="strict")


def git_hash(data):
    return hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()


def known_path(name):
    rel = Path(name)
    need(rel.parts and not rel.is_absolute() and not rel.drive
         and all(p.casefold() not in ("..", ".git") and p.rstrip(" .") == p
                 and ":" not in p for p in rel.parts), "Invalid tracked repository path")
    return checkout / rel


def safe_stat(path, directory=False):
    st = path.lstat()
    need(not st.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT,
         "Unexpected tracked reparse point")
    need(stat.S_ISDIR(st.st_mode) if directory else stat.S_ISREG(st.st_mode),
         "Unexpected tracked file type")
    return st


def signature(st):
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_nlink


def verify_all_worktree_paths(index):
    result = {}
    for name in index:
        path = known_path(name)
        # Walk each ancestor without following reparse points; if an intersecting
        # tracked directory is absent, classify its leaf as safely absent.
        current = checkout
        absents = False
        for part in path.relative_to(checkout).parts[:-1]:
            current = current / part
            try:
                safe_stat(current, True)
            except FileNotFoundError:
                absents = True
                break
            need(current.resolve(strict=True) == current, "Noncanonical tracked ancestor")
        if absents:
            result[name] = None
            continue
        try:
            st = safe_stat(path)
        except FileNotFoundError:
            result[name] = None
            continue
        need(path.resolve(strict=True) == path and st.st_nlink == 1
             and st.st_size <= 16 * 1024 ** 2, "Tracked file safety/size bound failed")
        result[name] = signature(st)
    return result


def read_worktree(path, expected):
    for parent in reversed(path.parents):
        safe_stat(parent, True)
    first = safe_stat(path)
    need(path.resolve(strict=True) == path and checkout in path.parents
         and first.st_nlink == 1 and first.st_size <= 16 * 1024 ** 2,
         "Tracked worktree read exceeded bounded identity")
    need(signature(first) == expected, "Tracked worktree changed since prevalidation")
    with path.open("rb") as source:
        need(signature(os.fstat(source.fileno())) == signature(first), "Tracked worktree open identity changed")
        data = source.read(16 * 1024 ** 2 + 1)
        need(len(data) == first.st_size and len(data) <= 16 * 1024 ** 2
             and signature(os.fstat(source.fileno())) == signature(first), "Tracked worktree read changed")
    need(signature(path.lstat()) == signature(first), "Tracked worktree identity changed")
    return data


def index_and_head():
    index = {}
    for raw in call("ls-files", "-z", "--stage")[1].split(b"\0"):
        if not raw:
            continue
        meta, name = raw.split(b"\t", 1)
        mode, oid, stage = text(meta).split()
        name = text(name)
        known_path(name)
        need(mode in ("100644", "100755") and stage == "0" and name not in index,
             "Unsupported tracked index entry")
        index[name] = (mode, oid)
    head = {}
    for raw in call("ls-tree", "-r", "--full-tree", "-z", "HEAD")[1].split(b"\0"):
        if not raw:
            continue
        meta, name = raw.split(b"\t", 1)
        mode, kind, oid = text(meta).split()
        name = text(name)
        known_path(name)
        need(kind == "blob" and mode in ("100644", "100755") and name not in head,
             "Unsupported tracked HEAD entry")
        head[name] = (mode, oid)
    need(index == head and len(index) <= 10000, "Tracked index/HEAD mismatch")
    return index


def eol_rows(index):
    result = {}
    for raw in call("ls-files", "--eol", "-z")[1].split(b"\0"):
        if not raw:
            continue
        meta, name = raw.split(b"\t", 1)
        name = text(name)
        need(name in index and name not in result, "Unexpected tracked EOL entry")
        tokens = text(meta).strip().split()
        safe = {"i/lf","i/crlf","i/mixed","i/-text","i/none","i/",
                "w/lf","w/crlf","w/mixed","w/-text","w/none","w/",
                "attr/","attr/text","attr/-text","attr/text=auto",
                "eol=lf","eol=crlf"}
        result[name] = [t if t in safe else "other" for t in tokens]
    need(set(result) == set(index), "Tracked EOL inventory mismatch")
    return result


def dirty_rows(index):
    status = call("status", "--porcelain=v1", "-z", "--untracked-files=no")[1]
    fields = status.split(b"\0")
    dirty = []
    i = 0
    while i < len(fields):
        raw = fields[i]
        i += 1
        if not raw:
            continue
        need(len(raw) >= 4 and raw[2:3] == b" ", "Invalid tracked status entry")
        code, name = text(raw[:2]), text(raw[3:])
        need(name in index and all(c in " MTADRCU" for c in code),
             "Unexpected tracked status path or type")
        previous = None
        if "R" in code or "C" in code:
            need(i < len(fields), "Missing tracked rename source")
            previous = text(fields[i]); i += 1
            need(previous in index, "Unexpected tracked rename source")
        dirty.append((code, name, previous))
    need(len(dirty) <= 1000, "Tracked status exceeds bounded diagnostic")
    return dirty


def all_attributes(index):
    keys = ("text", "eol", "filter", "working-tree-encoding")
    names = b"".join(name.encode("utf-8") + b"\0" for name in index)
    raw = call("check-attr", "-z", "--stdin", *keys, input_bytes=names)[1]
    vals = [text(v) for v in raw.split(b"\0")[:-1]]
    need(len(vals) == len(index) * len(keys) * 3, "Unexpected Git attributes inventory")
    result = {name: {} for name in index}
    for i in range(0, len(vals), 3):
        path, key, value = vals[i:i+3]
        need(path in index and key in keys and key not in result[path],
             "Unexpected Git attribute path or duplicate")
        result[path][key] = value if value in ("set","unset","unspecified","auto","lf","crlf") else "other"
    for attrs in result.values():
        need(set(attrs) == set(keys) and attrs["filter"] in ("unspecified","unset")
             and attrs["working-tree-encoding"] in ("unspecified","unset"),
             "External Git clean filter or alternate encoding unsupported")
    return result


def config_summary():
    result = {}
    for key in ("core.autocrlf", "core.eol", "core.safecrlf", "core.filemode", "core.ignorecase",
                "core.fsmonitor"):

        code, raw = call("config", "--get", key, allowed=(0, 1))
        value = text(raw).strip().lower()
        result[key] = ("absent" if code == 1 else value
                       if value in ("true","false","input","lf","crlf","native","warn") else "other")
    need(result["core.fsmonitor"] in ("absent", "false"), "External Git fsmonitor unsupported")
    return result


def inspect_dirty(index, eols, dirty, attr_map, safe_paths):
    for code, name, previous in dirty:
        mode, oid = index[name]
        attrs = attr_map[name]
        size = int(text(call("cat-file", "-s", oid)[1]).strip())
        need(0 <= size <= 16 * 1024 ** 2, "Tracked index blob exceeded bound")
        blob = call("cat-file", "blob", oid)[1]
        need(len(blob) == size and git_hash(blob) == oid, "Tracked raw blob identity mismatch")
        row = {
            "path": name, "status": code, "previous": previous, "mode": mode,
            "index_sha": oid, "index_bytes": size, "index_crlf": blob.count(b"\r\n"),
            "index_lf_only": blob.count(b"\n") - blob.count(b"\r\n"),
            "index_normalized_lf_sha": git_hash(blob.replace(b"\r\n", b"\n")),
            "eol": eols[name], "attrs": attrs,
        }
        path = known_path(name)
        try:
            path.lstat()
        except FileNotFoundError:
            need(safe_paths[name] is None, "Tracked worktree unexpectedly absent")
            row["worktree_type"] = "absent"
        else:
            work = read_worktree(path, safe_paths[name])
            # Feed already-read exact bounded bytes, never reopen a path for filtering.
            clean = text(call("hash-object", "--path="+name, "--stdin", input_bytes=work)[1]).strip()
            need(len(clean) == 40 and all(c in "0123456789abcdef" for c in clean),
                 "Invalid filtered worktree Git hash")
            row.update({
                "worktree_type": "regular", "worktree_bytes": len(work),
                "worktree_raw_sha": git_hash(work), "worktree_clean_sha": clean,
                "worktree_crlf": work.count(b"\r\n"),
                "worktree_lf_only": work.count(b"\n") - work.count(b"\r\n"),
                "raw_equals_index": work == blob,
                "lf_equals_index_lf": work.replace(b"\r\n", b"\n") == blob.replace(b"\r\n", b"\n"),
                "clean_equals_index": clean == oid,
                "clean_equals_index_lf": clean == row["index_normalized_lf_sha"],
            })
        print("CHECKOUT_DIRTY", json.dumps(row, sort_keys=True), flush=True)


def main():
    global checkout, git_exe, git_env
    need(sys.platform == "win32" and os.environ.get("GITHUB_ACTIONS") == "true"
         and os.environ.get("GITHUB_EVENT_NAME") == "pull_request"
         and os.environ.get("GITHUB_REF") == "refs/pull/452/merge"
         and os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted"
         and os.environ.get("RUNNER_OS") == "Windows",
         "Scoped hosted Windows read-only diagnostic required")
    checkout = Path(os.environ["GITHUB_WORKSPACE"])
    need(checkout.is_absolute() and checkout.resolve(strict=True) == checkout,
         "Checkout root not canonical")
    for item in (checkout,) + tuple(checkout.parents):
        safe_stat(item, True)
    git_exe, git_env = safe_git_environment()
    version = text(call("--version")[1]).strip()
    need(version == "git version 2.56.1.windows.2", "Hosted Git version differs from observed trial")
    head = text(call("rev-parse", "HEAD")[1]).strip()
    need(head == os.environ["GITHUB_SHA"], "Checkout HEAD differs from exact event merge SHA")
    index = index_and_head()
    safe_paths = verify_all_worktree_paths(index)
    attrs = all_attributes(index)
    settings = config_summary()
    need(verify_all_worktree_paths(index) == safe_paths, "Tracked path changed before status/EOL scan")
    eols = eol_rows(index)
    dirty = dirty_rows(index)
    need(verify_all_worktree_paths(index) == safe_paths, "Tracked path changed after status/EOL scan")
    print("CHECKOUT_SUMMARY", json.dumps({"head": head, "tracked": len(index), "git_version": version,
                                          "index_matches_head": True, "dirty": len(dirty),
                                          "config": settings, "all_filters_disabled": True},
                                         sort_keys=True), flush=True)
    inspect_dirty(index, eols, dirty, attrs, safe_paths)
    need(index_and_head() == index and verify_all_worktree_paths(index) == safe_paths
         and all_attributes(index) == attrs and dirty_rows(index) == dirty
         and verify_all_worktree_paths(index) == safe_paths,
         "Read-only checkout status or identity changed during inspection")
    print("CHECKOUT_DIAGNOSTIC_COMPLETE read_only=True account_creation=False", flush=True)


if __name__ == "__main__":
    try:
        main()
    except Held as error:
        print("CHECKOUT_DIAGNOSTIC_HELD:", str(error), file=sys.stderr, flush=True)
        raise SystemExit(1)
    except BaseException:
        print("CHECKOUT_DIAGNOSTIC_HELD: unexpected inspection failure", file=sys.stderr, flush=True)
        raise SystemExit(1)
