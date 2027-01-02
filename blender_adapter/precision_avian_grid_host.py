# SPDX-License-Identifier: GPL-3.0-or-later
"""Disabled-by-default owned host for the explicit Avian prepared Godot scene.

Only the reviewed installed binding may choose the fixed local runtime,
registry and scratch parent. UI supplies the existing asset and destination
only. Never load user script, choose a fallback, download or replace files.
"""
from contextlib import ExitStack
from dataclasses import dataclass
from importlib import import_module
from pathlib import Path,PureWindowsPath
import hashlib,json,math,os,re,time

from . import core_gateway
from .precision_avian_source_observer import observe_avian_source
from .targets import get_adapter

def _core(name):
    return import_module(core_gateway._core_name+"."+name)

@dataclass(frozen=True)
class InstalledAvianHost:
    # Trusted installer-owned paths and common registry binding; not UI input.
    registry_binding:object
    godot_executable:Path
    scratch_parent:Path

@dataclass(frozen=True)
class ExportObservation:
    name:str
    sha256:str
    size_bytes:int
    graph_sha256:str
    source_glb_sha256:str
    child_jobs:tuple
    scratch_owned_records:int
    scratch_empty:bool
    witness_bytes:bytes
    ordinary_glb_bytes:bytes

_INSTALLED_HOST=None
_ACTIVE=False
RUNTIME=Path(__file__).parent/"avian_grid_runtime"
DATA_HOME=Path(__file__).parent/"avian_grid_data"
GODOT_BYTES=159709848
SCRIPTS={
    "canine_import.gd":"42c86310694f9c649d6c968f61fbfecad16da0f6d7d0da618c1a4fa51e385074",
    "prepare.gd":"e729da31c2f130a181784da2233f77ae6f8d33bc2154a5f67dc83a47047bc7d6",
    "project.godot":"87f35cd9fa8bd52d26097c239fdd54a8d48ff5bd4ff02c78a4809174fcd2bb72",
    "semantic.gd":"82750f1f1ae3c0cad7e467ea442a3b03ed61dbf1afbf69aa145fa8e52655b728",
}
BLENDER_SHA="8f7a131ad8bc148edc218b334f07d92a57f5a357fa66d913b290537fd8353c06"
REGISTRY_SHA="a7b47bdbb8a95c865436e90f5d1b7629d568671900b0e9e1d7ea867360ddbfc0"
BYTE_PROOF={
    "avian-v17-default-source-grid":"a78f49908980c0196df72e297225ea2f58b7a3548ab1614fc67dd148105022ed",
    "avian-v17-lean-torso-source-grid":"5ca5a88efea728d838e806fdc0fb4861822703988ac2559ccf97be6c426c470d",
    # Exact new Windows installed observation includes actual ordinary export identity.
    "avian-v2-default-source-grid":"fb27cf093ebcac4549c2702cbc0b8eff353d8877797960fc53b898efb5b9328d",
}
MAX_DATA=16*1024*1024
MAX_ENGINE=512*1024*1024
MAX_WITNESS=32*1024*1024
# All directories/leaf names the exact owned child is allowed to create.
# The mutable project files remain unlocked during normal Godot safe-save.
DIRS=("engine","engine/isolated-env","engine/isolated-env/profile","engine/isolated-env/roaming",
      "engine/isolated-env/local","engine/isolated-env/tmp","engine/isolated-env/roaming/Godot",
      "engine/isolated-env/roaming/Godot/app_userdata",
      "engine/isolated-env/roaming/Godot/app_userdata/Avian exact UI source-grid private qualification",
      "prepare","consumer")
FILES=("engine/Godot_v4.8-stable_win64.exe","engine/_sc_","prepare/project.godot",
       "prepare/canine.glb","prepare/grid-metadata.json","prepare/canine_import.gd","prepare/prepare.gd",
       "prepare/prepare-grid.godot.log","prepare/canine-source-grid.scn",
       "consumer/project.godot","consumer/canine-source-grid.scn","consumer/semantic.gd",
       "consumer/semantic-read.godot.log","consumer/semantic-witness.json")
# Conservative supported product envelope, not an asserted OS limit.
MAX_OWNED_PATH_UTF16=240
FILE_SAVE_SUFFIX_RESERVE_UTF16=8
SCRATCH_PATH_ERROR="Prepared Avian needs a shorter local Blender temporary folder; ordinary export remains available."

def need(ok,message):
    if not ok:raise RuntimeError(message)


def _owned_path_projection(work):
    """Count the exact fixed layout in Windows UTF-16 code units."""
    def units(path):return len(str(path).encode("utf-16-le"))//2
    return max([units(work.joinpath(*n.split("/"))) for n in DIRS]+
               [units(work.joinpath(*n.split("/")))+FILE_SAVE_SUFFIX_RESERVE_UTF16 for n in FILES])


def _scratch_path_budget(parent):
    """Pure early budget only. Physical path/ACL checks remain mandatory."""
    raw=str(parent)
    need(re.fullmatch(r"[A-Za-z]:\\.*",raw) is not None,SCRATCH_PATH_ERROR)
    parts=[] if raw[3:]=="" else raw[3:].split("\\")
    need(all(p and p not in (".","..") and not p.endswith(("."," ")) and not any(c in p for c in '<>:"/|?*\x00') for p in parts),SCRATCH_PATH_ERROR)
    work=PureWindowsPath(raw)/("precision-scratch-"+"0"*32)/"work"
    projected=_owned_path_projection(work)
    need(projected<=MAX_OWNED_PATH_UTF16,SCRATCH_PATH_ERROR)
    return projected
def sha(b):return hashlib.sha256(b).hexdigest()
def _read_handle(path,max_bytes,*,allow_empty=False):
    """Constrain exact fixed file and physical ancestry; no reparse/ADS."""
    w=_core("precision_win32_io")
    with ExitStack() as stack:
        api,parent=w.locked_directory(str(path.parent),stack)
        h=api.lock_existing(parent/path.name,False,stack);api.require_default_stream(h,False)
        size=api.inspect(h,False).size
        need((0 if allow_empty else 1)<=size<=max_bytes,"Owned file exceeds exact byte bound")
        b=api.read_exact(h,size);api.require_default_stream(h,False)
        return b

def _snapshot_folder(owned,project,mapping):
    # Exact known recorded project files, physical held-root-relative opens.
    prefix=project.name+"/"
    for name,data in mapping.items():
        need(owned.read(prefix+name,len(data))==data,"Owned project input changed")
def _godot(exe,work,project,label,source,limits,runtime_state,owned):
    """Exact headless Godot, one ordinary sole root under existing Win32 job."""
    contract=_core("precision_avian_grid_contract");win=_core("precision_owned_job_win32")
    guard=_core("precision_owned_job_guard");sup=_core("precision_synthetic_supervisor")
    worker=_core("precision_worker_contract")
    scripts={"prepare-grid":"prepare.gd","semantic-read":"semantic.gd"}
    need(label in scripts and project==work/("prepare" if label=="prepare-grid" else "consumer"),"Wrong fixed stage")
    wall,cpu=limits
    argv=(str(exe),"--path",str(project),"--log-file",str(project/(label+".godot.log")),"--headless","--script","res://"+scripts[label])
    api=win._Win32();mem=2*1024**3
    system=Path(api.system_root()).resolve(strict=True)
    env={"SystemRoot":str(system),"WINDIR":str(system),"PATH":str(exe.parent)+";"+str(system/"System32")}
    for k,n in (("HOME","profile"),("USERPROFILE","profile"),("APPDATA","roaming"),("LOCALAPPDATA","local"),("TEMP","tmp"),("TMP","tmp")):
        env[k]=str(exe.parent/"isolated-env"/n)
    # Same exact immutable installed source scripts held throughout owned job.
    with ExitStack() as stack:
        stack.enter_context(owned.locked_engine(GODOT_BYTES,contract.GODOT_SHA))
        need(stack.enter_context(owned.locked_file("engine/_sc_",1,allow_empty=True))==b"","Owned portable runtime marker differs")
        for name in ("project.godot",scripts[label])+ (("canine_import.gd",) if label=="prepare-grid" else ()):
            sup._verify_pin(PureWindowsPath(str(RUNTIME/name)),SCRIPTS[name],MAX_DATA,stack)
        # Hold EVERY copied immutable input leaf continuously across the whole
        # actual child. Relative parent READ handles share-read and never
        # reopen the retained DELETE root; normal output siblings stay mutable.
        for name,data in source.items():
            actual=stack.enter_context(owned.locked_file(project.name+"/"+name,len(data)))
            need(actual==data,"Exact copied immutable input differs")
        job=api.job(cpu,mem,stack);stdin=api.stdin_null(stack);rd,wr=api.pipe(stack);er,ew=api.pipe(stack)
        process=None;attached=False;finished=False
        try:
            runtime_state["uncertain"]=True
            process,thread=api.start_suspended(str(exe),argv,tuple(sorted(env.items(),key=lambda x:x[0].casefold())),str(project),stdin,wr,ew,stack)
            stdin.close();wr.close();ew.close();api.attach_before_resume(job,process,str(exe));attached=True
            root=guard.SoleOwnedRoot(api,job,process);started=time.monotonic();api.resume_owned(thread);thread.close()
            actual=sup._monitor_owned(api,job,process,(rd,er),worker.WorkerLimits(wall,cpu,mem,256*1024,256*1024,512*1024,64*1024),None,started,sole=root)
            row=root.receipt(actual);finished=True
        finally:
            if attached:
                if not finished:api.stop_job(job)
                if process is not None and process.value is not None:api.wait_exited(process,3000)
                need(api.wait_empty(job).active_processes==0,"Owned engine not verified empty")
                runtime_state["uncertain"]=False
            elif process is not None and process.value is not None:
                api.stop_suspended(process);api.wait_exited(process,3000)
                runtime_state["uncertain"]=False
        need(row["reason"]=="completed" and row["exit_code"]==0 and row["owned_tree_empty"] and not row["cpu_over_budget"] and not row["output_overflow"] and row["root_image"].casefold()==str(exe).casefold() and row["initial"]["ids"]==[row["root_pid"]] and row["max_sampled_active"]==1 and (row["final"]["total"],row["final"]["active"],row["final"]["terminated"])==(1,0,0) and row["peak_job_memory_bytes"]<=mem and row["wall_seconds"]<=wall and row["user_cpu_seconds"]+row["kernel_cpu_seconds"]<=cpu,"Actual owned Godot stage failed")
        # Godot emits a certificate-store warning in this limited host. Do not
        # suppress other errors or infer success from exit alone.
        errors=actual.stderr.decode("utf8","strict").splitlines()
        need(all(x in ("ERROR: Failed to read the root certificate store.","   at: get_system_ca_certificates (platform/windows/os_windows.cpp:2647)") or not x for x in errors),"Unexpected Godot stderr")
    _snapshot_folder(owned,project,source)
    return row

def _metadata(grid,prepared,contract):
    data=contract.json_exact(prepared.resources[0].data)
    profile=contract.FIXTURE_BASE_PROFILES[grid.fixture_profile]
    clips={}
    for c in data["clips"]:
        duration=float.fromhex(c["duration_hex"])
        clips[c["name"]]=dict(duration=duration,intervals=c["intervals"],import_bake_fps=c["intervals"]/duration,loop=True,
            nominal_rational_duration=c["nominal_duration"],authored_clip_sha256=c["clip_sha256"],actual_binary_end_hex=c["duration_hex"])
    return contract.canonical(dict(schema="asset-assistant/private-avian-ui-grid-witness/v1",profile=profile,glb_sha256=sha(grid.source_glb),
        source_digests={n:getattr(grid.identity,n+"_sha256") for n in ("recipe","content","ownership","source")},byte_witness_sha256=BYTE_PROOF[grid.fixture_profile],clips=clips,not_registry_authority=True))

def _export(binding,root,context,destination):
    """Concrete host; only installed binding + normal UI operator call.
    Source reobserved before delivery and after actual ordinary export.
    """
    import bpy
    need(type(binding)is InstalledAvianHost and _supported_host() and binding.scratch_parent==Path(bpy.app.tempdir),"Exact supported Blender session required")
    projected=_scratch_path_budget(binding.scratch_parent)
    contract=_core("precision_avian_grid_contract");dispatch=_core("precision_companion_dispatch")
    trust=_core("precision_avian_scene_trust");sup=_core("precision_synthetic_supervisor")
    scratch=_core("precision_owned_scratch");acl=_core("precision_owned_scratch_win32")
    pkg=_core("precision_package_io");owned_work=_core("precision_avian_owned_work")
    need(type(binding)is InstalledAvianHost and type(binding.registry_binding)is dispatch._InstalledBinding,"Trusted installed Avian host unavailable")
    rb=binding.registry_binding
    need(rb.anchor.registry_sha256==REGISTRY_SHA and sha(rb.registry)==REGISTRY_SHA and rb.resource_root==DATA_HOME/"profiles" and rb.enabled_backends==frozenset({dispatch.CompanionBackend.AVIAN_SOURCE_GRID}) and dispatch._INSTALLED_BINDING is None,"Exact independent installed Avian registry pin required")
    need(Path(destination).is_absolute() and Path(destination).suffix.lower()==".scn","Choose an absolute local .scn destination")
    destination=Path(destination)
    need(not destination.exists(),"Prepared scene destination already exists; no overwrite")
    start=time.monotonic();parent_cpu=time.process_time();child_cpu=0.;jobs=[];owned_count=0
    def remaining():
        return min(45,math.floor(120-(time.monotonic()-start))),min(30,math.floor(75-child_cpu-(time.process_time()-parent_cpu)))
    with ExitStack() as stack:
        owned_work.verify_large_executable_pin(PureWindowsPath(bpy.app.binary_path),BLENDER_SHA,MAX_ENGINE,stack)
        owned_work.verify_large_executable_pin(PureWindowsPath(str(binding.godot_executable)),contract.GODOT_SHA,GODOT_BYTES,stack)
        sup._verify_pin(PureWindowsPath(str(DATA_HOME/"registry.json")),REGISTRY_SHA,MAX_DATA,stack)
        before=observe_avian_source(root,context.scene)
        obs=contract.ObservationBytes(before.recipe,before.content,before.ownership,before.source,"9e2066aef7ef")
        profile,identity,_=contract.observe_identity(obs)
        prepared=dispatch._prepare(rb,profile,identity,dispatch.CompanionBackend.AVIAN_SOURCE_GRID)
        need(len(prepared.resources)==1 and prepared.resources[0].name=="grid-profile.json","Exact selected installed metadata differs")
        resource=prepared.resources[0]
        sup._verify_pin(PureWindowsPath(str(rb.resource_root/profile/resource.name)),resource.sha256,len(resource.data),stack)
        pin_bytes={name:_read_handle(RUNTIME/name,MAX_DATA) for name in SCRIPTS}
        need(all(sha(pin_bytes[n])==h for n,h in SCRIPTS.items()),"Installed Godot scripts changed")
        # Reuse owner-only held scratch primitive and dedicated inherited-owner
        # mutable child. Close only after both owned jobs are proven empty.
        work_acl=acl._PrivateAcl(stack,layout="atomic_directory")
        with scratch.open_owned_scratch(binding.scratch_parent) as lease:
            actual_root=lease.root
            need(actual_root.parent==binding.scratch_parent and re.fullmatch(r"precision-scratch-[0-9a-f]{32}",actual_root.name) is not None and _owned_path_projection(PureWindowsPath(str(actual_root))/"work")==projected,"Exact owned scratch projection differs")
            node=lease._child("work",True,acl=work_acl);work=node.path
            runtime_state={"uncertain":False};owned=owned_work.AvianOwnedWork(lease,node,DIRS,FILES,engine_source=binding.godot_executable)
            try:
                for n in DIRS:owned.mkdir(n)
                exe=work/"engine/Godot_v4.8-stable_win64.exe"
                owned.copy_engine(GODOT_BYTES,contract.GODOT_SHA)
                owned.write("engine/_sc_",b"")
                raw=work/"prepare/canine.glb";owned.expect_absent("ordinary-export","prepare/canine.glb")
                exported=get_adapter("GODOT",asset_use="ANIMATED").export(root,context,raw)
                need(exported.success and Path(exported.filepath)==raw,"Ordinary animation GLB export failed")
                need(observe_avian_source(root,context.scene)==before,"Ordinary adapter failed to restore actual source")
                glb=owned.capture("ordinary-export","prepare/canine.glb",MAX_DATA)
                grid=contract.validate_exact_grid(rb.registry,rb.anchor,obs,prepared,glb)
                prepare={"project.godot":pin_bytes["project.godot"],"canine.glb":glb,"grid-metadata.json":_metadata(grid,prepared,contract),"canine_import.gd":pin_bytes["canine_import.gd"],"prepare.gd":pin_bytes["prepare.gd"]}
                for name,data in prepare.items():
                    if name!="canine.glb":owned.write("prepare/"+name,data)
                limits=remaining();need(min(limits)>2,"Preparation budget exhausted")
                owned.expect_absent("prepare-grid","prepare/canine-source-grid.scn","prepare/prepare-grid.godot.log")
                owned.inventory()
                job=_godot(exe,work,work/"prepare","prepare-grid",prepare,limits,runtime_state,owned);child_cpu+=job["user_cpu_seconds"]+job["kernel_cpu_seconds"];jobs.append(job)
                scene=owned.capture("prepare-grid","prepare/canine-source-grid.scn",MAX_DATA)
                owned.capture("prepare-grid","prepare/prepare-grid.godot.log",512*1024,allow_empty=True)
                trust.check_scene_before_load(grid,scene)
                consumer={"project.godot":pin_bytes["project.godot"],"canine-source-grid.scn":scene,"semantic.gd":pin_bytes["semantic.gd"]}
                for name,data in consumer.items():owned.write("consumer/"+name,data)
                limits=remaining();need(min(limits)>2,"Semantic budget exhausted")
                owned.expect_absent("semantic-read","consumer/semantic-witness.json","consumer/semantic-read.godot.log")
                owned.inventory()
                job=_godot(exe,work,work/"consumer","semantic-read",consumer,limits,runtime_state,owned);child_cpu+=job["user_cpu_seconds"]+job["kernel_cpu_seconds"];jobs.append(job)
                witness=owned.capture("semantic-read","consumer/semantic-witness.json",MAX_WITNESS)
                owned.capture("semantic-read","consumer/semantic-read.godot.log",512*1024,allow_empty=True)
                checked=trust.check_owned_reader_output(grid,scene,witness)
                need(checked.scene_sha256==sha(scene) and owned.read("consumer/canine-source-grid.scn",MAX_DATA)==scene,"Actual clean standalone scene changed")
                need(observe_avian_source(root,context.scene)==before and min(remaining())>=0,"Actual source/cap differs before delivery")
            finally:
                # Unknown files or unexpected handles preserve scratch; no
                # publication if cleanup not verified. No recursive deletion.
                if runtime_state["uncertain"]:
                    # An unverified owned writer means no deletion at all.
                    lease._closed=True
                    for item in reversed(tuple(lease._nodes.values())):
                        for h in (item.handle,item.bridge):
                            if h is not None:lease._api.close_handle(h)
                    lease._nodes.clear()
                    raise RuntimeError("Owned engine cleanup unverified; scratch preserved")
                owned_count=len(owned.records)
                owned.cleanup()
        need(min(remaining())>=0 and observe_avian_source(root,context.scene)==before,"Final source/cap differs")
        # All private child work closed before one atomic no-replace delivery.
        published=pkg.publish_package(destination.parent,destination.name,scene)
        need(published.sha256==sha(scene),"Published scene result differs")
        return ExportObservation(published.name,published.sha256,published.size_bytes,checked.graph_sha256,sha(grid.source_glb),tuple(jobs),owned_count,True,witness,grid.source_glb)

def _selected_local_executable(value):
    """A file dialog path is a candidate only; never normalize aliases/UNC/ADS."""
    need(type(value) is str and 0<len(value)<=240,"Choose a local official Godot executable")
    raw=value.replace("/","\\")
    need(re.fullmatch(r"[A-Za-z]:\\.+",raw) is not None,"Choose an absolute local Godot executable")
    parts=raw[3:].split("\\")
    need(all(p and p not in (".","..") and not p.endswith(("."," ")) and not any(c in p for c in '<>:"|?*\x00') for p in parts),"Ambiguous Godot executable path")
    path=PureWindowsPath(raw)
    need(path.suffix.lower()==".exe","Choose the exact official Godot .exe")
    return path


def _supported_host():
    if os.name!="nt":
        return False
    try:
        import bpy
    except ImportError:
        return False
    return bpy.app.version_string=="5.2.1 LTS" and bpy.app.build_hash==b"9e2066aef7ef"


def _build_session_binding(value):
    # Called solely from explicit session enable. No runtime launch, no
    # directory creation, download, preference or persistent permission.
    import bpy
    need(type(bpy.app.tempdir) is str and bool(bpy.app.tempdir),"Local Blender session scratch is unavailable")
    scratch_parent=Path(bpy.app.tempdir)
    _scratch_path_budget(scratch_parent)
    contract=_core("precision_avian_grid_contract")
    dispatch=_core("precision_companion_dispatch")
    registry=_core("precision_fixture_registry")
    sup=_core("precision_synthetic_supervisor")
    owned_work=_core("precision_avian_owned_work")
    w=_core("precision_win32_io");pkg=_core("precision_package_io")
    exe=Path(str(_selected_local_executable(value)))
    need(dispatch._INSTALLED_BINDING is None,"Other precision binding is unavailable")
    with ExitStack() as stack:
        owned_work.verify_large_executable_pin(PureWindowsPath(bpy.app.binary_path),BLENDER_SHA,MAX_ENGINE,stack)
        sup._verify_pin(PureWindowsPath(str(exe)),contract.GODOT_SHA,GODOT_BYTES,stack)
        api,exe_parent=w.locked_directory(str(exe.parent),stack)
        exe_handle=api.lock_existing(exe_parent/exe.name,False,stack)
        need(api.inspect(exe_handle,False).size==GODOT_BYTES,"Exact Godot executable size differs")
        w.locked_directory(str(scratch_parent),stack)
        w.locked_directory(str(DATA_HOME),stack)
        pkg._check_entries(DATA_HOME,{"registry.json","profiles"})
        profiles=DATA_HOME/"profiles"
        w.locked_directory(str(profiles),stack)
        pkg._check_entries(profiles,set(contract.FIXTURE_BASE_PROFILES))
        data=_read_handle(DATA_HOME/"registry.json",MAX_DATA)
        anchor=registry.TrustAnchor(REGISTRY_SHA)
        fixtures=registry.load_registry(data,anchor).fixtures
        need({f.profile for f in fixtures}==set(contract.FIXTURE_BASE_PROFILES) and all(f.backend==dispatch.CompanionBackend.AVIAN_SOURCE_GRID.value for f in fixtures),"Build-owned Avian profiles differ")
        rb=dispatch._InstalledBinding(data,anchor,profiles,frozenset({dispatch.CompanionBackend.AVIAN_SOURCE_GRID}))
        for fixture in fixtures:
            prepared=dispatch._prepare(rb,fixture.profile,fixture.identity,dispatch.CompanionBackend.AVIAN_SOURCE_GRID)
            need(len(prepared.resources)==1 and prepared.resources[0].name=="grid-profile.json","Build-owned profile resource differs")
        for name,digest in SCRIPTS.items():
            sup._verify_pin(PureWindowsPath(str(RUNTIME/name)),digest,MAX_DATA,stack)
        pkg._check_entries(DATA_HOME,{"registry.json","profiles"})
        pkg._check_entries(profiles,set(contract.FIXTURE_BASE_PROFILES))
    return InstalledAvianHost(rb,exe,scratch_parent)


def can_enable():
    """Cheap UI check. No filesystem access or process launch during drawing."""
    return _INSTALLED_HOST is None and not _ACTIVE and _supported_host()


def enable_session(value):
    """Explicit session-only opt-in; verify exact build-owned data and runtime."""
    global _INSTALLED_HOST
    need(can_enable(),"Prepared Avian requires supported Windows Blender or is already enabled")
    candidate=_build_session_binding(value)
    need(type(candidate) is InstalledAvianHost and _INSTALLED_HOST is None and not _ACTIVE,"Prepared Avian session binding changed")
    _INSTALLED_HOST=candidate


def disable_session():
    global _INSTALLED_HOST
    need(not _ACTIVE,"Prepared Avian export is still active")
    _INSTALLED_HOST=None


def available():
    return _INSTALLED_HOST is not None and not _ACTIVE and _supported_host()


def revised_default_available():
    """Advertise V2 only under the exact verified session binding containing it."""
    if not available():
        return False
    contract=_core("precision_avian_grid_contract")
    dispatch=_core("precision_companion_dispatch")
    registry=_core("precision_fixture_registry")
    rb=_INSTALLED_HOST.registry_binding
    if (type(rb)is not dispatch._InstalledBinding or rb.anchor.registry_sha256!=REGISTRY_SHA
            or sha(rb.registry)!=REGISTRY_SHA or rb.enabled_backends!=frozenset({dispatch.CompanionBackend.AVIAN_SOURCE_GRID})):
        return False
    try:
        fixtures=registry.load_registry(rb.registry,rb.anchor).fixtures
    except (ValueError,TypeError,RuntimeError):
        return False
    return (contract.FIXTURE_BASE_PROFILES.get(contract.WALK_V2_DEFAULT_PROFILE)=="default"
            and any(f.profile==contract.WALK_V2_DEFAULT_PROFILE and
                    f.backend==dispatch.CompanionBackend.AVIAN_SOURCE_GRID.value for f in fixtures))


def export_prepared_avian(root,context,destination):
    global _ACTIVE
    need(available(),"Prepared Avian precision companion is not enabled")
    _ACTIVE=True
    try:return _export(_INSTALLED_HOST,root,context,destination)
    finally:_ACTIVE=False