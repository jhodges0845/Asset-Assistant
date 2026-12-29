# SPDX-License-Identifier: GPL-3.0-or-later
"""Sole-root validation tests, independent of actual process creation."""
from types import SimpleNamespace
import unittest

from object_core.precision_owned_job_guard import SoleOwnedRoot
from object_core.precision_owned_job_win32 import OwnedProcessError


def accounting(total=1,active=1,terminated=0,user=1,kernel=1):
    return SimpleNamespace(total_processes=total,active_processes=active,
                           terminated_processes=terminated,total_user_time=user,
                           total_kernel_time=kernel)


class GuardTests(unittest.TestCase):
    def guard(self,ids=(10,),assigned=None,listed=None,status=True):
        def query(job,kind,ptr,size,length):
            p=ptr._obj
            p.assigned=len(ids) if assigned is None else assigned
            p.listed=len(ids) if listed is None else listed
            for i,pid in enumerate(ids):p.ids[i]=pid
            return status
        def check(ok,msg):
            if not ok:raise OwnedProcessError(msg)
        g=SoleOwnedRoot.__new__(SoleOwnedRoot)
        g.api=SimpleNamespace(accounting=lambda job:accounting(),query_job=query,check=check)
        g.job=SimpleNamespace(value=1);g.root_pid=10;g.samples=0;g.max_active=0;g.final_row=None
        return g
    def test_wrong_process_and_totals_rejected(self):
        for g,a in ((self.guard((11,)),accounting()),
                    (self.guard(),accounting(total=2)),
                    (self.guard(),accounting(active=2)),
                    (self.guard(),accounting(terminated=2)),
                    (self.guard(),accounting(user=-1)),
                    (self.guard(),accounting(kernel=-1)),
                    (self.guard((10,),assigned=2),accounting()),
                    (self.guard((10,),listed=129,assigned=129),accounting()),
                    (self.guard((10,),listed=1,assigned=0),accounting()),
                    (self.guard(status=False),accounting())):
            with self.subTest(accounting=a),self.assertRaises(OwnedProcessError):
                g.observe(a)
    def test_final_ownership_and_termination_gates(self):
        with self.assertRaises(OwnedProcessError):self.guard().finish(accounting(active=1),completed=True)
        with self.assertRaises(OwnedProcessError):self.guard(()).finish(accounting(active=0,terminated=1),completed=True)
        g=self.guard(())
        g.finish(accounting(active=0,terminated=1),completed=False)
        self.assertEqual(g.final_row["active"],0)
        with self.assertRaises(OwnedProcessError):self.guard().receipt(None)
