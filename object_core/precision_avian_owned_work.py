# SPDX-License-Identifier: GPL-3.0-or-later
"""Scoped host-neutral owned mutable Avian scratch file inventory.

All path opens below the retained work node use NT relative one-component
opens. Never reopen an ancestor already held with DELETE. No broad helper
changes. Protected root + inherited owner-only DACL checked on every leaf and
directory; created input identities captured at creation, output identities
only after mutually exclusive known writer success and prior absence.
Unknown/mismatched entries are preserved, never adopted or recursively removed.
"""
from __future__ import annotations

from contextlib import ExitStack,contextmanager
from dataclasses import dataclass
import ctypes
from ctypes import wintypes
import hashlib,os
from pathlib import Path

from .precision_owned_scratch_win32 import _PrivateAcl,_UnicodeString,_ObjectAttributes,_IoStatusBlock,_HANDLE,_DWORD,_PTR,_BOOL,_READ_CONTROL,_SYNCHRONIZE,_DIRECTORY_RIGHTS
from .precision_win32_io import FileSafetyError,_READ,_WRITE,_DELETE

def need(ok,msg):
    if not ok:raise FileSafetyError(msg)
def sha(b):return hashlib.sha256(b).hexdigest()
def identity(info):return info.volume,info.index_high,info.index_low

_ENGINE_REL="engine/Godot_v4.8-stable_win64.exe"

def _read_exact_chunk(api,handle,count):
    out=bytearray()
    buffer=ctypes.create_string_buffer(count)
    while len(out)<count:
        got=wintypes.DWORD()
        requested=count-len(out)
        api.check(api.read(handle,buffer,requested,ctypes.byref(got),None),"Engine bounded read failed")
        need(0<got.value<=requested,"Engine bounded read truncated or oversized")
        out.extend(buffer.raw[:got.value])
    return out

def _exact_eof(api,handle,size):
    tail=ctypes.create_string_buffer(1);got=wintypes.DWORD()
    api.check(api.read(handle,tail,1,ctypes.byref(got),None),"Engine EOF check failed")
    need(got.value==0 and api.inspect(handle,False).size==size,"Held engine size changed")

def _digest_exact_handle(api,handle,size):
    """Exact digest of a retained file without materializing the full input."""
    need(type(size)is int and size>0,"Exact executable byte count")
    api.rewind(handle)
    digest=hashlib.sha256();remaining=size
    while remaining:
        count=min(1024*1024,remaining)
        chunk=_read_exact_chunk(api,handle,count)
        digest.update(chunk);remaining-=count
        del chunk
    _exact_eof(api,handle,size)
    return digest.hexdigest()

def verify_large_executable_pin(path,digest,maximum,stack):
    """Avian-only equivalent to the ordinary retained executable pin."""
    from .precision_win32_io import locked_directory
    import hmac
    api,parent=locked_directory(str(path.parent),stack)
    handle=api.lock_existing(parent/path.name,False,stack)
    info=api.inspect(handle,False);size=info.size
    need(1<=size<=maximum,"Executable outside byte budget")
    api.require_default_stream(handle,False)
    need(hmac.compare_digest(_digest_exact_handle(api,handle,size),digest),"Executable digest mismatch")
    final=api.inspect(handle,False)
    need(identity(final)==identity(info) and final.size==size,"Executable identity changed during held pin")
    api.require_default_stream(handle,False)

def _compare_exact_handles(left,lh,right,rh,size):
    """Compare every byte against a simultaneously held original, with bounded memory."""
    need(type(size)is int and size>0,"Exact engine byte count")
    digest=hashlib.sha256()
    left.rewind(lh);right.rewind(rh)
    remaining=size
    while remaining:
        count=min(1024*1024,remaining)
        a=_read_exact_chunk(left,lh,count);b=_read_exact_chunk(right,rh,count)
        need(a==b,"Held engine bytes differ")
        digest.update(a);remaining-=count
        del a,b
    _exact_eof(left,lh,size);_exact_eof(right,rh,size)
    return digest.hexdigest()

def _copy_exact_handles(left,lh,right,rh,size):
    """Copy one retained exact source to a fresh held destination, bounded memory."""
    need(type(size)is int and size>0,"Exact engine byte count")
    left.rewind(lh);right.rewind(rh)
    need(right.inspect(rh,False).size==0,"Fresh engine destination not empty")
    digest=hashlib.sha256();remaining=size
    while remaining:
        count=min(1024*1024,remaining)
        chunk=_read_exact_chunk(left,lh,count)
        buffer=(ctypes.c_char*count).from_buffer(chunk);written=wintypes.DWORD()
        right.check(right.write(rh,buffer,count,ctypes.byref(written),None),"Owned engine write failed")
        need(written.value==count,"Owned engine short write")
        digest.update(chunk);remaining-=count
        del buffer,chunk
    _exact_eof(left,lh,size)
    right.check(right.flush(rh),"Owned engine flush failed")
    need(right.inspect(rh,False).size==size,"Owned engine written size mismatch")
    return digest.hexdigest()

@dataclass(frozen=True)
class Record:
    directory:bool
    identity:tuple
    size:int
    sha256:str|None

class AvianOwnedWork:
    def __init__(self,lease,node,dirs,files,*,engine_source=None):
        self.lease=lease;self.node=node;self.api=lease._api;self.acl=node.acl;self.root=node.path
        self.dirs=frozenset(dirs);self.files=frozenset(files);self.records={};self.pending={}
        self._engine_source=None if engine_source is None else Path(engine_source)
        self._work()
    def _work(self):
        self.lease._check_identity(self.node);self.acl.verify(self.node.handle)
    def _acl_inherited(self,h,directory):
        # Exact current user owner, sole allow-full-access inherited ACE.
        # Match flags including propagation, no extra ACE or broad group.
        sd=_PTR()
        status=self.acl.get_security(h,1,5,None,None,None,None,ctypes.byref(sd))
        need(status==0 and sd.value,"Cannot query inherited owner DACL")
        try:
            expected_owner,owner=_PTR(),_PTR();defaulted=_BOOL()
            for d,p in ((self.acl.descriptor,expected_owner),(sd,owner)):
                self.api.check(self.acl.get_owner(d,ctypes.byref(p),ctypes.byref(defaulted)),"Read exact owner")
            need(expected_owner.value and owner.value and self.acl.equal_sid(expected_owner,owner),"Wrong scratch descendant owner")
            present,defaulted,ace_list=_BOOL(),_BOOL(),_PTR()
            self.api.check(self.acl.get_dacl(sd,ctypes.byref(present),ctypes.byref(ace_list),ctypes.byref(defaulted)),"Read exact descendant DACL")
            need(present.value and ace_list.value,"Missing descendant DACL")
            info=(_DWORD*3)()
            self.api.check(self.acl.get_acl_info(ace_list,ctypes.byref(info),ctypes.sizeof(info),2),"Count descendant ACL entries")
            need(info[0]==1,"Unexpected descendant ACE count")
            ace=_PTR();self.api.check(self.acl.get_ace(ace_list,0,ctypes.byref(ace)),"Get sole descendant ACE")
            header=ctypes.string_at(ace,8);typ,flags=header[0],header[1];size=int.from_bytes(header[2:4],"little")
            mask=int.from_bytes(header[4:8],"little");sid=_PTR(ace.value+8)
            need(typ==0 and flags==(0x13 if directory else 0x10) and size>=16 and mask==0x1f01ff and self.acl.valid_sid(sid) and self.acl.sid_length(sid)<=size-8 and self.acl.equal_sid(sid,expected_owner),"Descendant inherited ACL is not exact sole-owner full access")
            control=wintypes.USHORT();revision=_DWORD()
            self.api.check(self.acl.get_control(sd,ctypes.byref(control),ctypes.byref(revision)),"Read descendant DACL controls")
            need(control.value&0x4 and not control.value&0x1000,"Inherited descendant DACL must not be protected/reset")
        finally:self.acl.release(sd)

    def _relative(self,parent,name,rel,directory,create=False,delete=False,write=False,parent_write=False):
        # Name is one exact component of fixed path, never arbitrary input.
        need(name and name not in (".","..") and "/" not in name and "\\" not in name and rel in (self.dirs if directory else self.files),"Unexpected exact scratch path")
        b=name.encode("utf-16-le");buf=ctypes.create_unicode_buffer(name)
        u=_UnicodeString(len(b),len(b)+2,ctypes.cast(buf,wintypes.LPWSTR))
        obj=_ObjectAttributes(ctypes.sizeof(_ObjectAttributes),parent,ctypes.pointer(u),0x40,None,None)
        status=_IoStatusBlock();h=_HANDLE()
        access=((_DIRECTORY_RIGHTS if create or parent_write else 0x1|0x20|0x80) if directory else _READ)|_READ_CONTROL|_SYNCHRONIZE
        if write:access|=_WRITE
        if delete or create:access|=_DELETE
        options=(1 if directory else 0x40)|0x20|0x00200000
        rc=self.acl.create(ctypes.byref(h),access,ctypes.byref(obj),ctypes.byref(status),None,0x80,1,2 if create else 1,options,None,0)
        if not (rc==0 and h.value and status.status_or_pointer in (None,0) and status.information==(2 if create else 1)):
            if h.value:self.api.close_handle(h.value)
            raise FileSafetyError("Relative exact file create/open refused")
        try:
            info=self.api.inspect(h.value,directory);need(info.volume==self.lease._volume,"Cross-volume descendant")
            self.api.require_exact_path(h.value,self.root/rel);self.api.require_default_stream(h.value,directory);self._acl_inherited(h.value,directory)
            return h.value,info
        except BaseException:
            self.api.close_handle(h.value);raise

    @contextmanager
    def _open(self,rel,*,directory=False,create=False,delete=False,write=False,unrecorded=False):
        self._work()
        parts=rel.split("/");prefix="";parent=self.node.handle
        with ExitStack() as stack:
            for name in parts[:-1]:
                prefix=(prefix+"/" if prefix else "")+name
                h,info=self._relative(parent,name,prefix,True,parent_write=create);stack.callback(self.api.close_handle,h)
                known=self.records.get(prefix);need(known and known.directory and known.identity==identity(info),"Intermediate owned directory identity differs")
                parent=h
            h,info=self._relative(parent,parts[-1],rel,directory,create,delete,write);stack.callback(self.api.close_handle,h)
            rec=self.records.get(rel)
            if create or unrecorded:need(rec is None,"Previously recorded descendant cannot be re-adopted")
            else:need(rec and rec.directory==directory and rec.identity==identity(info),"Exact descendant identity changed")
            yield h,info
            self._work()

    def mkdir(self,rel):
        with self._open(rel,directory=True,create=True) as (h,info):
            self.records[rel]=Record(True,identity(info),0,None)

    def write(self,rel,data):
        need(type(data)is bytes,"Data must be bytes")
        with self._open(rel,create=True,write=True) as (h,info):
            self.api.write_exact(h,data);self.api.rewind(h)
            need(self.api.read_exact(h,len(data))==data,"Written exact bytes differ")
            final=self.api.inspect(h,False);need(identity(final)==identity(info) and final.size==len(data),"Created file identity differs")
            self.api.require_default_stream(h,False);self._acl_inherited(h,False)
            self.records[rel]=Record(False,identity(info),len(data),sha(data))

    def copy_engine(self,size,expected_sha):
        """Create the exact known runtime copy under independently held source and destination."""
        from .precision_win32_io import locked_directory
        source=self._engine_source
        need(source is not None and source.is_absolute() and source.name==Path(_ENGINE_REL).name,"Exact trusted original engine path")
        with ExitStack() as stack:
            original,parent=locked_directory(str(source.parent),stack)
            oh=original.lock_existing(parent/source.name,False,stack)
            original_info=original.inspect(oh,False)
            need(original_info.size==size,"Exact original engine byte count")
            original.require_default_stream(oh,False)
            with self._open(_ENGINE_REL,create=True,write=True) as (h,info):
                need(info.size==0,"Fresh owned engine must be empty")
                need(_copy_exact_handles(original,oh,self.api,h,size)==expected_sha,"Verified original engine bytes differ")
                # Independently reread both retained files for exact equality, not digest-only copy proof.
                need(_compare_exact_handles(original,oh,self.api,h,size)==expected_sha,"Written exact engine bytes differ")
                current=original.inspect(oh,False);final=self.api.inspect(h,False)
                need(identity(current)==identity(original_info) and current.size==size and identity(final)==identity(info) and final.size==size,"Copied engine identity changed")
                original.require_default_stream(oh,False);self.api.require_default_stream(h,False);self._acl_inherited(h,False)
                self.records[_ENGINE_REL]=Record(False,identity(info),size,expected_sha)

    def _names(self,rel):
        self._work()
        if not rel:
            return {x.name for x in os.scandir(self.root)}
        with self._open(rel,directory=True):
            return {x.name for x in os.scandir(self.root/rel)}

    def expect_absent(self,stage,*rels):
        for rel in rels:
            parent,_,name=rel.rpartition("/")
            need(rel not in self.records and rel not in self.pending and name not in self._names(parent),"Owned writer destination is not fresh")
            self.pending[rel]=stage

    def capture(self,stage,rel,maximum,*,allow_empty=False):
        # Only the exact stage that established prior absence may adopt its
        # expected output, after independently verified writer completion.
        need(self.pending.get(rel)==stage and rel in self.files,"Unapproved mutable output")
        with self._open(rel,unrecorded=True) as (h,info):
            need((0 if allow_empty else 1)<=info.size<=maximum,"Owned writer output size differs")
            data=self.api.read_exact(h,info.size)
            self.records[rel]=Record(False,identity(info),info.size,sha(data))
            del self.pending[rel]
            return data
    @contextmanager
    def locked_file(self,rel,maximum,allow_empty=False):
        with self._open(rel) as (h,info):
            rec=self.records[rel]
            need((0 if allow_empty else 1)<=info.size<=maximum and info.size==rec.size,"Recorded bytes size changed")
            b=self.api.read_exact(h,info.size);need(sha(b)==rec.sha256,"Recorded bytes changed")
            yield b
            self.api.rewind(h);need(self.api.read_exact(h,info.size)==b and identity(self.api.inspect(h,False))==rec.identity,"Recorded bytes changed during held read")
            self.api.require_default_stream(h,False);self._acl_inherited(h,False)

    @contextmanager
    def locked_engine(self,size,expected_sha):
        """Hold the copied executable and exact original across the real child.

        The original is independently share-read locked for the whole host
        export; retain our own original handle and owned-copy handle as well.
        Compare both files byte-for-byte before and after the child rather
        than retain the entire immutable executable in the generator.
        """
        from .precision_win32_io import locked_directory
        rel=_ENGINE_REL
        source=self._engine_source
        need(source is not None and source.is_absolute() and source.name==Path(rel).name,"Exact trusted original engine path")
        with ExitStack() as stack:
            original,parent=locked_directory(str(source.parent),stack)
            oh=original.lock_existing(parent/source.name,False,stack)
            original_info=original.inspect(oh,False)
            need(original_info.size==size,"Exact original engine byte count")
            with self._open(rel) as (h,info):
                rec=self.records[rel]
                need(not rec.directory and rec.size==info.size==size and rec.sha256==expected_sha,"Exact recorded engine bytes")
                def verify():
                    current=original.inspect(oh,False)
                    need(identity(current)==identity(original_info) and current.size==size,"Original engine identity changed")
                    original.require_default_stream(oh,False)
                    self.api.require_default_stream(h,False);self._acl_inherited(h,False)
                    need(_compare_exact_handles(original,oh,self.api,h,size)==expected_sha,"Owned Godot runtime differs")
                    current=original.inspect(oh,False);copied=self.api.inspect(h,False)
                    need(identity(current)==identity(original_info) and current.size==size and identity(copied)==rec.identity and copied.size==size,"Engine identity changed during held read")
                    original.require_default_stream(oh,False)
                    self.api.require_default_stream(h,False);self._acl_inherited(h,False)
                verify()
                yield
                verify()

    def read(self,rel,maximum,allow_empty=False):
        with self.locked_file(rel,maximum,allow_empty) as b:return b

    def inventory(self):
        """Full exact registered tree only, no unknown entry traversal."""
        expected={"":set()}
        for rel,rec in self.records.items():
            parent,_,leaf=rel.rpartition("/");expected.setdefault(parent,set()).add(leaf)
            if rec.directory:expected.setdefault(rel,set())
        for prefix,names in expected.items():
            need(self._names(prefix)==names,"Unlisted or missing scratch entry; preserved")

    def cleanup(self):
        # Check all identities/DACL/content and complete inventory before
        # deleting any known item. Unknown/partial/unverified outputs preserve.
        need(not self.pending,"Unqualified writer outputs; scratch preserved")
        self.inventory()
        for rel,rec in self.records.items():
            if rec.directory:
                with self._open(rel,directory=True):pass
            elif rel==_ENGINE_REL:
                with self.locked_engine(rec.size,rec.sha256):pass
            else:self.read(rel,max(rec.size,1),allow_empty=True)
        for rel in sorted(self.records,key=lambda n:n.count("/"),reverse=True):
            rec=self.records[rel]
            with self._open(rel,directory=rec.directory,delete=True) as (h,info):
                if not rec.directory:
                    if rel==_ENGINE_REL:
                        need(info.size==rec.size and _digest_exact_handle(self.api,h,info.size)==rec.sha256,"Cleanup engine bytes changed")
                        self.api.require_default_stream(h,False);self._acl_inherited(h,False)
                        final=self.api.inspect(h,False)
                        need(identity(final)==rec.identity and final.size==rec.size,"Cleanup engine identity changed")
                    else:
                        need(info.size==rec.size and sha(self.api.read_exact(h,info.size))==rec.sha256,"Cleanup bytes changed")
                self.api.delete_owned(h)
            del self.records[rel]
        need(not self.pending,"Unqualified writer outputs; scratch preserved")
        self.inventory()
