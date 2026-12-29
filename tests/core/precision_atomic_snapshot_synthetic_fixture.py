# SPDX-License-Identifier: GPL-3.0-or-later
"""Fixed synthetic trusted atomic writer (not Blender)."""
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
if mode!="missing":
    with temp.open("xb") as out:
        out.write(data)
        if mode=="oversize":out.truncate(64*1024*1024+1)
    if mode!="leftover":
        os.replace(temp,final)
if mode=="extra":(folder/"unknown.bin").write_bytes(b"preserve")
if mode=="hardlink":os.link(final,folder/"extra-link")
if mode=="hardlink-only":
    os.link(final,Path("inputs")/"other")
if mode=="cache":cache.write_bytes(b"opaque cache")
if mode=="cache-extra":cache.with_name("unexpected").write_bytes(b"preserve")
if mode=="cache-large":cache.write_bytes(b"x"*1025)
if mode=="nonzero":raise SystemExit(7)
if mode=="sleep":time.sleep(30)
doc={"schema":"asset-assistant/precision-atomic-snapshot-receipt-v1",
     "source_sha256":"1"*64,"ownership_sha256":"2"*64,"content_sha256":"3"*64,
     "snapshot_sha256":hashlib.sha256(data).hexdigest() if mode!="wrong" else "0"*64,
     "snapshot_size":len(data),"fixture_only":True}
print("AA_PRECISION_SNAPSHOT "+json.dumps(doc,sort_keys=True,separators=(",",":")),flush=True)
