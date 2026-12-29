# SPDX-License-Identifier: GPL-3.0-or-later
"""Synthetic owned writer finalization, not Blender runtime qualification."""
from contextlib import ExitStack
import hashlib
import os
from pathlib import Path, PureWindowsPath
import sys
import time
import unittest

from object_core.precision_owned_scratch import open_owned_scratch
from object_core.precision_package_io import publish_package
from object_core.precision_owned_job_win32 import _Win32
from object_core.precision_synthetic_supervisor import _verify_pin
from object_core.precision_worker_contract import ExitEvidence, WorkerContractError
from object_core.precision_win32_io import FileSafetyError, _READ, _DELETE, _OPEN_EXISTING, _OPEN_REPARSE
import test_precision_scratch_read_handoff as handoff

_WRITER = b"""import pathlib,sys,time
mode, result = sys.argv[1:3]
out = pathlib.Path('outputs/asset.bin')
payload = {'altered': b'wrong', 'partial': b'as', 'overrun': b'asset!'} .get(mode, b'asset')
with out.open('r+b') as target:
    target.write(payload)
    target.truncate()
with open('result.json', 'r+b') as target:
    target.write(bytes.fromhex(result))
    target.truncate()
if mode == 'extra':
    pathlib.Path('outputs/extra.bin').write_bytes(b'unknown')
if mode in ('timeout','live'):
    time.sleep(30)
"""

@unittest.skipUnless(os.name == "nt", "Windows NTFS actual writer only")
class OutputFinalizationTests(unittest.TestCase):
    setUp = handoff.ScratchReadHandoffTests.setUp
    bind = handoff.ScratchReadHandoffTests.bind

    def run_case(self, mode, expected_error=None):
        script = self.base / 'writer.py'
        script.write_bytes(_WRITER)
        exe = Path(sys.executable).resolve()
        with ExitStack() as stack:
            _verify_pin(PureWindowsPath(str(exe)), hashlib.sha256(exe.read_bytes()).hexdigest(), 64*1024*1024, stack)
            _verify_pin(PureWindowsPath(str(script)), hashlib.sha256(_WRITER).hexdigest(), 64*1024, stack)
            api = _Win32()
            job = api.job(10, 128*1024*1024, stack)
            stdin = api.stdin_null(stack)
            out_read, out_write = api.pipe(stack)
            err_read, err_write = api.pipe(stack)
            root = None
            finalized_test = False
            try:
                with open_owned_scratch(self.scratch_parent) as lease:
                    root = lease.root
                    plan = self.bind(lease)
                    lease.seal_read_inputs()
                    with self.assertRaises(FileSafetyError):
                        lease.bind_output_process(None)
                    with self.assertRaises(FileSafetyError):
                        lease.prepare_outputs(api, None)
                    self.assertEqual(lease.prepare_outputs(api, job), plan)
                    with self.assertRaises(FileSafetyError):
                        lease.prepare_outputs(api, job)
                    with self.assertRaises(FileSafetyError):
                        lease.bind_output_process(None)
                    with self.assertRaises(FileSafetyError):
                        lease.finalize_outputs(ExitEvidence(0,False,False,False,False,True,True,0,0))
                    system = api.system_root()
                    env = tuple(sorted((('SystemRoot',system),('WINDIR',system),
                        ('PATH',str(exe.parent)+';'+str(Path(system)/'System32')),
                        ('TEMP',str(root/'temp')),('TMP',str(root/'temp'))),
                        key=lambda item:item[0].casefold()))
                    process, thread = api.start_suspended(str(exe),
                        (str(exe),'-I','-S','-B',str(script),mode, (b'{}' if mode=='badresult' else plan.expected_result_bytes).hex()),
                        env,str(root),stdin,out_write,err_write,stack)
                    attached = False
                    ended = False
                    try:
                        stdin.close(); out_write.close(); err_write.close()
                        api.attach_before_resume(job,process,str(exe)); attached=True
                        lease.bind_output_process(process)
                        with self.assertRaises(FileSafetyError):
                            lease.bind_output_process(process)
                        api.resume_owned(thread); thread.close()
                        if mode == 'timeout':
                            with self.assertRaisesRegex(FileSafetyError, "not completed"):
                                lease.finalize_outputs(ExitEvidence(0,False,False,False,False,True,True,0,0))

                        deadline = time.monotonic() + (0.4 if mode=='timeout' else 5)
                        timed_out = False
                        while not api.is_exited(process):
                            if time.monotonic() >= deadline:
                                timed_out = True
                                api.stop_job(job)
                                break
                            time.sleep(.005)
                        api.wait_exited(process,3000)
                        exit_code=api.code(process)
                        self.assertEqual(api.wait_empty(job).active_processes,0)
                        ended=True
                        # TotalProcesses is diagnostic, not proof of identity.
                        print("ACCOUNT", mode, api.accounting(job).total_processes,
                              api.accounting(job).active_processes,
                              api.accounting(job).terminated_processes)
                        out,err=bytearray(),bytearray()
                        for buffer,handle in ((out,out_read),(err,err_read)):
                            while True:
                                chunk,eof=api.pipe_chunk(handle); buffer.extend(chunk)
                                self.assertLessEqual(len(buffer),4096)
                                if eof: break
                        if mode!='timeout':
                            self.assertEqual(exit_code,0,bytes(err))
                            self.assertEqual(bytes(err),b'')
                        else:
                            self.assertTrue(timed_out)
                    finally:
                        if attached and not ended:
                            api.stop_job(job)
                            if process.value is not None:
                                api.wait_exited(process,3000); process.close()
                            api.wait_empty(job)
                        elif not attached and process.value is not None:
                            api.stop_suspended(process); process.close()
                    if mode=='replace':
                        target=root/'outputs/asset.bin'
                        original=lease._api.open(target,_READ|_DELETE,1,_OPEN_EXISTING,_OPEN_REPARSE)
                        try: lease._api.rename_no_replace(original,target.with_name('moved.bin'))
                        finally: lease._api.close_handle(original)
                        target.write_bytes(b'asset')
                    evidence=ExitEvidence(123 if mode=='badexit' else exit_code,
                                          timed_out,False,False,False,True,True,len(out),len(err))
                    finalized_test = True
                    if expected_error is None:
                        result=lease.finalize_outputs(evidence)
                        self.assertEqual([(x.name,x.data) for x in result],[('asset.bin',b'asset')])
                        with self.assertRaises(OSError):
                            (root/'outputs/asset.bin').write_bytes(b'wrong')
                        with self.assertRaises(FileSafetyError): lease.finalize_outputs(evidence)
                    else:
                        with self.assertRaises(expected_error): lease.finalize_outputs(evidence)
            except FileSafetyError as exc:
                self.assertTrue(finalized_test)
                self.assertIsNotNone(expected_error)
                self.assertIn('cleanup incomplete',str(exc))
            if mode=='ok':
                self.assertFalse(root.exists())
                publish_package(self.base, 'verified.bin', result[0].data)
                self.assertEqual((self.base/'verified.bin').read_bytes(), b'asset')
                with self.assertRaises(FileSafetyError):
                    publish_package(self.base, 'verified.bin', b'other')
                self.assertEqual((self.base/'verified.bin').read_bytes(), b'asset')
            elif mode in ('altered','partial','overrun'):
                self.assertEqual((root/'outputs/asset.bin').read_bytes(),
                                 {'altered':b'wrong','partial':b'as','overrun':b'asset!'}[mode])
            elif mode=='extra':
                self.assertEqual((root/'outputs/extra.bin').read_bytes(),b'unknown')
            elif mode=='replace':
                self.assertEqual((root/'outputs/asset.bin').read_bytes(),b'asset')
                self.assertEqual((root/'outputs/moved.bin').read_bytes(),b'asset')

    def test_success(self): self.run_case('ok')
    def test_altered(self): self.run_case('altered',FileSafetyError)
    def test_partial(self): self.run_case('partial',FileSafetyError)
    def test_overrun(self): self.run_case('overrun',FileSafetyError)
    def test_extra(self): self.run_case('extra',FileSafetyError)
    def test_timeout(self): self.run_case('timeout',WorkerContractError)
    def test_replacement(self): self.run_case('replace',FileSafetyError)
    def test_bad_result(self): self.run_case('badresult',FileSafetyError)
    def test_bad_exit_evidence(self): self.run_case('badexit',FileSafetyError)

if __name__ == '__main__':
    unittest.main()
