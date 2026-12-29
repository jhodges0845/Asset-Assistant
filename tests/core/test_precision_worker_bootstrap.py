# SPDX-License-Identifier: GPL-3.0-or-later
"""Pure standalone worker tests. No Blender import or subprocess."""
import importlib.util
import json
import io
import hashlib
try:
    import numpy as np
except ImportError:
    np = None
from pathlib import Path
import unittest

SCRIPT = Path(__file__).resolve().parents[2]/"scripts"/"precision_worker_bootstrap.py"
spec = importlib.util.spec_from_file_location("scalar_worker", SCRIPT)
w = importlib.util.module_from_spec(spec)
spec.loader.exec_module(w)


class WorkerPure(unittest.TestCase):
    def setUp(self):
        self.inputs = {n: n.encode() for n in w.STATIC_REQUIRED}
        self.inputs["snapshot.blend"] = b"synthetic snapshot, not a Blend file"
        d = "a"*64
        self.policy = dict(worker_id="worker", backend=w.BACKEND, profile="proof-profile",
            identity=dict(provider="quadruped_v17_preview", recipe_sha256=d,
                          content_sha256=d, ownership_sha256=d, source_sha256=d,
                          engine_build="engine"), proof_sha256=d,
            manifest_sha256=d, registry_sha256=d,
            runtime=dict(blender_build="build", executable_sha256=d,
                         runtime_manifest_sha256=d),
            inputs={n: dict(sha256=w.sha(self.inputs[n]),size_bytes=len(self.inputs[n]))
                    for n in w.STATIC_REQUIRED},
            outputs={"raw.glb":dict(sha256=d,size_bytes=20)})
        self.worker = w.sha(SCRIPT.read_bytes())
        self.snapshot = dict(name="snapshot.blend",sha256=w.sha(self.inputs["snapshot.blend"]),
                             size_bytes=len(self.inputs["snapshot.blend"]))
        self.request,self.result = w.expected_documents(self.policy,self.worker,self.snapshot)

    def test_inert_default_and_anchor(self):
        self.assertIsNone(w.POLICY_SHA256)
        data = w.canonical(self.policy)
        with self.assertRaises(w.WorkerError): w.policy_document(data,None)
        with self.assertRaises(w.WorkerError): w.policy_document(data,"b"*64)
        self.assertEqual(w.policy_document(data,w.sha(data)),self.policy)

    def test_exact_request_result(self):
        self.assertEqual(w.prepare(self.policy,self.worker,self.request,self.inputs),self.result)
        self.assertEqual(json.loads(self.result)["request_sha256"],w.sha(self.request))
        self.assertEqual(json.loads(self.result)["schema"],w.RESULT)

    def test_refuse_request_mutations(self):
        for key,value in [("schema","asset-assistant/precision-worker-request/v1"),
                          ("profile","different"),("outputs",{"evil":{}}),
                          ("snapshot",dict(self.snapshot,name="../other.blend")),
                          ("runtime",{}),("inputs",{}),("arbitrary_path","evil")]:
            with self.subTest(key=key),self.assertRaises(w.WorkerError):
                w.prepare(self.policy,self.worker,w.canonical(dict(json.loads(self.request),**{key:value})),self.inputs)
        for wrong in (b" "+self.request,self.request+b"\n",None):
            with self.assertRaises(w.WorkerError):
                w.prepare(self.policy,self.worker,wrong,self.inputs)

    def test_refuse_tampered_inputs(self):
        for n in self.inputs:
            with self.subTest(n=n),self.assertRaises(w.WorkerError):
                w.prepare(self.policy,self.worker,self.request,dict(self.inputs,**{n:b"altered"}))
        with self.assertRaises(w.WorkerError):
            w.prepare(self.policy,self.worker,self.request,dict(self.inputs,extra=b"x"))

    def test_refuse_bad_policy_paths(self):
        for bad in ("../evil","CON","con.txt","foo.","foo/bar","X","snapshot.blend"):
            self.policy["inputs"][bad]=dict(sha256="a"*64,size_bytes=1)
            data=w.canonical(self.policy)
            with self.subTest(bad=bad),self.assertRaises(w.WorkerError):
                w.policy_document(data,w.sha(data))
            del self.policy["inputs"][bad]

    def test_refuse_noncanonical_or_duplicate_policy(self):
        data=w.canonical(self.policy)
        for bad in (data+b"\n",b'{"worker_id":"x",'+data[1:]):
            with self.assertRaises(w.WorkerError): w.policy_document(bad,w.sha(bad))

    def test_refuse_output_or_snapshot_budget(self):
        for row in (dict(self.snapshot,size_bytes=w.MAX_RESOURCE+1),
                    dict(self.snapshot,name="raw.glb"),dict(self.snapshot,size_bytes=True)):
            with self.assertRaises(w.WorkerError): w.expected_documents(self.policy,self.worker,row)
        self.policy["outputs"]["other.glb"]=self.policy["outputs"]["raw.glb"]
        data=w.canonical(self.policy)
        with self.assertRaises(w.WorkerError): w.policy_document(data,w.sha(data))


    @unittest.skipIf(np is None, "NumPy is supplied by pinned Blender runtime")
    def test_curve_exact_and_refusal(self):
        bones = [f"bone{i}" for i in range(52)]
        content = {n:None for n in ("recipe","object_type","preset","scale","rig_recipe",
            "generator","counts","vertices","polygons","edges","uv","bones",
            "weights","transforms","smooth","bone_collections","bone_records")}
        content["bone_records"]=[[n] for n in bones]
        content_sha=w.sha(w.canonical(content))
        rows=[]; arrays={}; rolling=hashlib.sha256()
        for i,bone in enumerate(bones[:44]):
            for part,count in (("location",3),("rotation_quaternion",4)):
                for index in range(count):
                    n=len(rows)
                    rows.append({"path":f'pose.bones["{bone}"].{part}',"index":index,"count":2})
                    for prop,data in (("co",[[1.,0.],[2.,0.]]),
                        ("left",[[.75,0.],[1.75,0.]]),("right",[[1.25,0.],[2.25,0.]])):
                        a=np.array(data,dtype="<f4");arrays[f"{prop}_{n:03d}"]=a
                        rolling.update(a.tobytes())
        out=io.BytesIO();np.savez(out,**arrays);blob=out.getvalue()
        idx=w.canonical(rows)
        ext=dict(kind=self.policy["profile"],content_sha=content_sha,
                 curve_storage_sha=rolling.hexdigest(),idx_sha=w.sha(idx),curves_npz_sha=w.sha(blob),
                 object_names=["root","body","rig"],curve_count=308,scalar_keys=616,
                 source_action="native",export_action="export",source_action_range=[1.,2.],
                 original_curve_order=[[x["path"],x["index"]] for x in rows])
        self.policy["identity"]["content_sha256"]=content_sha
        self.policy["identity"]["source_sha256"]=rolling.hexdigest()
        inputs={"extraction.json":w.canonical(ext),"content.json":w.canonical(content),
                "curve_index.json":idx,"curves.npz":blob}
        _,_,payload,_=w.curve_payload(self.policy,inputs,np)
        shift=w.zero_origin(payload,np)
        self.assertEqual(len(shift),308)
        key=next(iter(shift))
        self.assertEqual(float(shift[key][0][0,0]),0.)
        shifted=shift[key][0].copy();shifted[0,1]=-0.
        self.assertFalse(w.same({key:[shift[key][0]]},{key:[shifted]},np))
        # Even with consistent fixture metadata, arbitrary RNA paths are refused.
        rows[0]["path"]="location"
        idx2=w.canonical(rows)
        bad=dict(inputs,**{"curve_index.json":idx2,"extraction.json":w.canonical(dict(ext,idx_sha=w.sha(idx2)))})
        with self.assertRaises(w.WorkerError): w.curve_payload(self.policy,bad,np)
        with self.assertRaises(w.WorkerError): w.curve_payload(self.policy,dict(inputs,**{"curves.npz":b"tampered"}),np)

if __name__=="__main__":
    unittest.main()
