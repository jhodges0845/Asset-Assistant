# SPDX-License-Identifier: GPL-3.0-or-later
"""Pure source-law data bundle tests; synthetic bytes only."""
from dataclasses import replace
from io import BytesIO
import hashlib
import json
import unittest
import zipfile

from object_core.precision_companion_dispatch import CompanionBackend, PreparedCompanion
from object_core.precision_fixture_registry import Fixture, FixtureIdentity, ManifestError, Resource
from object_core.precision_package_io import VerifiedResource
from object_core.precision_source_law_data_package import (
    DATA_NAMES, pack_source_law_data, read_source_law_data,
)
from object_core.precision_scalar_package import read_scalar_companion

def sha(b):
    return hashlib.sha256(b).hexdigest()

class SourceLawDataBundleTests(unittest.TestCase):
    def setUp(self):
        data={n:("synthetic "+n).encode()for n in DATA_NAMES}
        self.rows=tuple(VerifiedResource(n,sha(b),b)for n,b in sorted(data.items()))
        identity=FixtureIdentity('test-provider','1'*64,'2'*64,'3'*64,'4'*64,'test-engine')
        self.fixture=Fixture('test-run',CompanionBackend.SOURCE_LAW.value,identity,'5'*64,
                             sha(data['source-law-manifest.json']),
                             tuple(Resource(r.name,r.sha256,len(r.data))for r in self.rows))
        self.prepared=PreparedCompanion(self.fixture,CompanionBackend.SOURCE_LAW,self.rows)
        self.bundle=pack_source_law_data(self.prepared)
    def test_exact_reproducible_data_only(self):
        self.assertEqual(self.bundle,pack_source_law_data(self.prepared))
        self.assertEqual(read_source_law_data(self.bundle,self.fixture),self.rows)
        with zipfile.ZipFile(BytesIO(self.bundle))as z:
            self.assertEqual(set(z.namelist()),DATA_NAMES|{'package-index.json'})
            index=json.loads(z.read('package-index.json'))
            self.assertEqual(index['identity'],vars(self.fixture.identity))
            self.assertEqual(index['schema'],'asset-assistant/source-law-data-bundle/v1')
            self.assertEqual(index['qualification'],'experimental_unqualified')
            self.assertTrue(all(not n.endswith(('.gd','.tscn','.py','.glb'))for n in z.namelist()))
    def test_external_identity_and_backend(self):
        for field,value in vars(self.fixture.identity).items():
            changed='different' if field in ('provider','engine_build')else '0'*64
            with self.subTest(field=field),self.assertRaises(ManifestError):
                read_source_law_data(self.bundle,replace(self.fixture,identity=replace(self.fixture.identity,**{field:changed})))
        with self.assertRaises(ManifestError):read_source_law_data(self.bundle,replace(self.fixture,backend=CompanionBackend.STORED_ACTION.value))
        with self.assertRaises(ManifestError):read_scalar_companion(self.bundle,self.fixture)
        with self.assertRaises(ManifestError):pack_source_law_data(replace(self.prepared,backend=CompanionBackend.STORED_ACTION))
    def test_reject_inventory_manifest_and_runtime_bytes(self):
        row=self.fixture.resources[0]
        for bad in (replace(row,name='runtime.gd'),replace(row,name='../payload.json'),replace(row,name=[]),replace(row,size_bytes=0),replace(row,sha256='bad')):
            with self.subTest(bad=bad),self.assertRaises(ManifestError):
                pack_source_law_data(replace(self.prepared,fixture=replace(self.fixture,resources=(bad,)+self.fixture.resources[1:])))
        with self.assertRaises(ManifestError):pack_source_law_data(replace(self.prepared,fixture=replace(self.fixture,manifest_sha256='0'*64)))
        with self.assertRaises(ManifestError):pack_source_law_data(replace(self.prepared,fixture=replace(self.fixture,proof_sha256='bad')))
        too_large=tuple(replace(r,size_bytes=64*1024*1024) for r in self.fixture.resources)
        with self.assertRaises(ManifestError):pack_source_law_data(replace(self.prepared,fixture=replace(self.fixture,resources=too_large)))
        with self.assertRaises(ManifestError):pack_source_law_data(replace(self.prepared,resources=self.rows[:-1]))
        with self.assertRaises(ManifestError):pack_source_law_data(replace(self.prepared,resources=(replace(self.rows[0],data=b'junk'),)+self.rows[1:]))
        with self.assertRaises(ManifestError):pack_source_law_data(replace(self.prepared,resources=(self.rows[1],)+self.rows[1:]))
    def test_reject_malformed_archive_metadata_and_hidden_data(self):
        for bad in (self.bundle+b'extra',b'extra'+self.bundle,self.bundle[:-1],b'',bytearray(self.bundle)):
            with self.subTest(length=len(bad)),self.assertRaises(ManifestError):
                read_source_law_data(bad,self.fixture)
        with zipfile.ZipFile(BytesIO(self.bundle))as z:
            rows=[(i,z.read(i))for i in z.infolist()]
        for kind in ('extra','compressed','link','alter','wrong_order'):
            buf=BytesIO()
            if kind=='wrong_order':selected=list(reversed(rows))
            else:selected=rows
            with zipfile.ZipFile(buf,'w')as z:
                for i,data in selected:
                    info=zipfile.ZipInfo(i.filename,i.date_time)
                    info.create_system=3;info.external_attr=0o100644<<16
                    if kind=='compressed':info.compress_type=zipfile.ZIP_DEFLATED
                    if kind=='link'and i.filename=='geometry.f64':info.external_attr=0o120777<<16
                    if kind=='alter'and i.filename=='geometry.f64':data=b'x'+data[1:]
                    z.writestr(info,data)
                if kind=='extra':z.writestr('runtime.gd',b'not allowed')
            with self.subTest(kind=kind),self.assertRaises(ManifestError):
                read_source_law_data(buf.getvalue(),self.fixture)

if __name__=='__main__':
    unittest.main()

