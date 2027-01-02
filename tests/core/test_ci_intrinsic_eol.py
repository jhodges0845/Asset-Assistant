"""Portable checkout-proof tests: no account, Win32 API, or elevated trial."""
import ast
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch


HELPER = Path(__file__).resolve().parents[2] / "scripts" / "ci_windows_precision.py"


class IntrinsicCheckoutTests(unittest.TestCase):
    def prove(self, status, *, work_changed=None, changing_status=False, attr_changed=False,
              wrong_pin=False):
        # Only the read-only production verifier is compiled. Never initialize the
        # privileged parent, spawn a native worker or run a hosted CI trial here.
        names = {"TrialError", "require", "co_text", "co_git_hash", "verify_trial_checkout"}
        tree = ast.parse(HELPER.read_bytes(), filename=str(HELPER))
        selected = [n for n in tree.body if getattr(n, "name", None) in names]
        self.assertEqual({n.name for n in selected}, names)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            env = dict(os.environ, GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
                       GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0")
            def git(*args, input_bytes=None):
                return subprocess.run(["git", "-C", str(root), *args], input=input_bytes,
                                      env=env, capture_output=True, check=True, timeout=10).stdout
            git("init", "--quiet")
            git("config", "core.autocrlf", "false")
            helper = root / "helper.py"
            raw = {"helper.py":b"# small test file\n", ".gitattributes":b"*.py text eol=lf\n",
                   "clean.py":b"clean\n", "pinned.py":b"one\r\ntwo\n", "other.py":b"three\r\n"}
            entries = {}
            for name, data in raw.items():
                (root / name).write_bytes(data)
                oid = git("hash-object", "-w", "--no-filters", "--stdin", input_bytes=data).decode().strip()
                entries[name] = ("100644", oid, data)
            for name, (mode, oid, _) in entries.items():
                git("update-index", "--add", "--cacheinfo", mode, oid, name)
            index = {k:(v[0], v[1]) for k,v in entries.items()}
            sizes = {k:len(v) for k,v in raw.items()}
            eols = {}
            for row in git("ls-files", "--eol", "-z").split(b"\0"):
                if row:
                    vals, name = row.split(b"\t")
                    eols[name.decode()] = vals.decode().split()
            attrs = {k:{"eol":"lf", "text":"set"} for k in raw}
            pins = {k:{"mode":"100644","index":index[k][1],"bytes":len(raw[k]),
                       "crlf":raw[k].count(b"\r\n"),"lf":raw[k].count(b"\n")-raw[k].count(b"\r\n"),
                       "clean":git("hash-object","--path="+k,"--stdin",input_bytes=raw[k]).decode().strip(),
                       "attrs":dict(attrs[k]),"eol":eols[k]} for k in ("pinned.py", "other.py")}
            if wrong_pin:
                pins["pinned.py"]["clean"] = "0" * 40
            if attr_changed:
                attrs["pinned.py"]["eol"] = "changed"
            if work_changed:
                f = root / work_changed
                f.write_bytes(f.read_bytes() + b"!\n")
            statuses = iter([status, [] if changing_status else status])
            def query(*args, input_bytes=None):
                if args == ("--version",):
                    return (0, b"git version 2.56.1.windows.2")
                if args == ("rev-parse","HEAD"):
                    return (0,b"synthetic-event")
                return (0, git(*args, input_bytes=input_bytes))
            paths = {k:root/k for k in raw}
            ns = dict(Path=Path, os=os, hashlib=hashlib, json=json, __file__=str(helper),
                      CI_CONTEXT_MODE="test", CI_EVENT_HEAD="synthetic-event", CI_EVENT_PARENTS=(),
                      CI_HELPER_REL="helper.py", EXACT_DIRTY_EOL=pins, EXACT_GIT_CONFIG={},
                      co_deadline=lambda:None, co_safe_git_environment=lambda:(None,None),
                      co_call=query,co_index_and_head=lambda:(index,sizes),
                      co_verify_all_worktree_paths=lambda _:paths,
                      co_all_attributes=lambda _:attrs, co_config_summary=lambda:{},
                      co_known_path=lambda name:root/name,co_read_worktree=lambda path,_:path.read_bytes(),
                      co_eol_rows=lambda _:eols,co_dirty_rows=lambda _:next(statuses),
                      co_read_raw_blobs=lambda a,b:entries)
            exec(compile(ast.Module(body=selected,type_ignores=[]), str(HELPER), "exec"), ns)
            with patch.dict(os.environ, {"GITHUB_SHA":"synthetic-event",
                                         "AA_CI_HELPER_GIT_SHA":index["helper.py"][1]}), \
                    contextlib.redirect_stdout(io.StringIO()):
                return ns["verify_trial_checkout"](root, 0)

    def test_all_some_or_no_historical_flags_with_exact_bytes(self):
        rows=[(" M","pinned.py",None),(" M","other.py",None)]
        for status in (rows, rows[:1], []):
            with self.subTest(status=status):
                self.assertEqual(self.prove(status)[-1],status)

    def test_unexpected_status_or_changed_inputs_still_fail(self):
        row=(" M","pinned.py",None)
        cases=(
            ([(" M","clean.py",None)],{}), ([("M ","pinned.py",None)],{}),
            ([(" R","pinned.py","other.py")],{}),([row,row],{}),
            ([row],{"changing_status":True}),([],{"work_changed":"pinned.py"}),
            ([],{"work_changed":"clean.py"}),([],{"wrong_pin":True}),([],{"attr_changed":True}),
        )
        for status, options in cases:
            with self.subTest(status=status, options=options),self.assertRaises(RuntimeError):
                self.prove(status,**options)
