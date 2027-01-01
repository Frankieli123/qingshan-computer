"""Preview explicit selections or recheck previously opted-in locations. No file contents."""
import importlib.util
import json
import os
from pathlib import Path
import stat
import sys
import unicodedata

ROOT_LIMIT=128
BOUND=900*1024
# macOS-managed folders, aliases, virtual mounts, and service directories do not
# represent personal data roots. Never enumerate another user profile.
BOOT_SKIP=set(("applications library system users volumes bin cores dev etc home network "
               "opt private sbin tmp usr var lost+found proc root net vm data firmware "
               "preboot recovery update xcode arm64e cryptexes").split())
spec=importlib.util.spec_from_file_location("qs_reader",Path(__file__).with_name("reader.py"))
reader=importlib.util.module_from_spec(spec)
spec.loader.exec_module(reader)

class SelectionError(Exception):
    pass

def label(s):
    return "".join(c if unicodedata.category(c) not in {"Cc","Cf","Cs","Zl","Zp"} else "?" for c in s)[:250]

def top_directories():
    # Only a single shallow list of /, never the contents of files or user subfolders.
    try:
        with os.scandir("/") as entries:
            names=sorted(e.name for e in entries if not e.name.startswith(".") and e.name.casefold() not in BOOT_SKIP)
    except OSError:
        return []
    result=[]
    for name in names:
        path="/"+name
        try:
            info=os.lstat(path)
            if stat.S_ISDIR(info.st_mode) and info.st_uid==os.getuid() and not os.path.ismount(path):
                result.append(path)
        except OSError:
            continue
    return result

def metadata(path):
    # Do not follow links between a selected mount and the file-service root.
    cur="/"
    mounted=path.startswith("/Volumes/")
    for index,part in enumerate(path[1:].split("/")):
        cur=os.path.join(cur,part)
        st=os.lstat(cur)
        if not stat.S_ISDIR(st.st_mode):
            raise OSError()
        if mounted:
            if index==0:
                base_device=st.st_dev
            elif index==1:
                if st.st_dev in (base_device,os.lstat("/").st_dev) or not reader.visible(st):
                    raise OSError()
                volume_device=st.st_dev
            elif st.st_dev!=volume_device:
                raise OSError()
    if not reader.visible(st) or not os.access(path,os.R_OK|os.X_OK):
        raise OSError()
    with_directory=os.open(path,os.O_DIRECTORY|os.O_NOFOLLOW|os.O_RDONLY|os.O_CLOEXEC)
    try:
        after=os.fstat(with_directory)
        if (st.st_dev,st.st_ino)!=(after.st_dev,after.st_ino):
            raise OSError()
        if hasattr(os,"fstatvfs"):
            flags=os.fstatvfs(with_directory).f_flag
        elif hasattr(os,"statvfs"):
            flags=os.statvfs(path).f_flag
        else:
            flags=0  # Foundation also supplies NSURLVolumeIsReadOnlyKey.
        ro=bool(flags & getattr(os,"ST_RDONLY",1))
    finally:
        os.close(with_directory)
    return (st.st_dev,st.st_ino), (not ro and os.access(path,os.W_OK|os.X_OK))

def plan(settings, home, extra, inspect=metadata):
    # Inputs come from the local native picker, not from the MCP request stream.
    if not isinstance(settings,dict) or not isinstance(settings.get("mounts"),list):
        raise SelectionError("无法核对挂载清单。原授权保持不变。")
    prior=settings.get("previous",[])
    if not isinstance(prior,list) or len(prior)>ROOT_LIMIT:
        raise SelectionError("原有授权清单无效。")
    full=settings.get("full") is True
    by_path={i["path"]:i for i in prior if isinstance(i,dict) and isinstance(i.get("path"),str)}
    old_names={reader.normalized(i["name"]) for i in by_path.values() if isinstance(i.get("name"),str)}
    used=set()
    identities=set()
    candidates=[]
    volumes={}
    seen=set()
    skipped=[]
    def omit(p,reason):
        skipped.append(label(p)+"   ·   "+reason)
    def add(path,kind,volume=None,old_only=False):
        if not isinstance(path,str) or path in seen: return
        seen.add(path)
        isvol=volume is not None
        if (not path.startswith("/") or path=="/" or os.path.normpath(path)!=path or
            not reader.allowed_location(path,writable=False,volume=isvol)):
            omit(path,"受保护或不支持的位置")
            return
        try:
            key,may_write=inspect(path)
        except (OSError,ValueError):
            omit(path,"无读取权限或磁盘不在线")
            return
        if key in identities: return
        previous=by_path.get(path)
        known=previous is not None and (previous.get("dev"),previous.get("ino"))==key
        if known and previous.get("diskUUID") and (
                 not isvol or previous["diskUUID"]!=volume.get("uuid")):
            known=False
        parent_locked=False
        if old_only and path.startswith("/Volumes/"):
            parent_path="/".join(path.split("/")[:3])
            parent=volumes.get(parent_path)
            old_volume=by_path.get(parent_path)
            if (not parent or parent["dev"]!=key[0] or
                (old_volume and ((old_volume.get("dev"),old_volume.get("ino"))!=(parent["dev"],parent["ino"]) or
                    (old_volume.get("diskUUID") and old_volume["diskUUID"]!=parent.get("diskUUID"))))):
                known=False
            else:
                parent_locked=parent["locked"]
        if old_only and not known:
            omit(path,"位置已变化，需重新选择")
            return
        locked=(parent_locked or not may_write or bool(isvol and volume.get("readonly")) or
                not reader.allowed_location(path,writable=True,volume=isvol))
        row=dict(path=path,dev=key[0],ino=key[1],kind=kind,locked=locked,volume=isvol,
                 writable=(not locked and (full or bool(known and previous.get("writable") is True))))
        mount=volume
        if not isvol and path.startswith("/Volumes/"):
            base="/".join(path.split("/")[:3])
            mount=next((v for v in settings["mounts"] if v.get("path")==base),None)
        if mount and isinstance(mount.get("uuid"),str) and 0<len(mount["uuid"])<128:
            row["diskUUID"]=mount["uuid"]
        if known and reader.safe(previous.get("name")): row["name"]=previous["name"]
        if isvol: volumes[path]=row
        candidates.append(row)
        identities.add(key)
    if "manual" in settings:
        paths=settings["manual"]
        if not isinstance(paths,list) or len(paths)>ROOT_LIMIT:raise SelectionError("请核对所选位置。")
        for path in paths:
            vol=next((v for v in settings["mounts"] if v.get("path")==path and path.startswith("/Volumes/") and not v.get("system")),None)
            add(path,"manual",vol)
        extra=[]
        settings=dict(settings,mounts=[])
        by_path={}
    else:
        add(home,"home")
        add("/Users/Shared","shared")
    for p in extra:
        add(p,"data")
    for vol in settings["mounts"]:
        if not isinstance(vol,dict): continue
        p=vol.get("path")
        if not isinstance(p,str) or p=="/": continue
        # For the startup disk use personal data locations only. Exclude the
        # OS support mounts and the startup disk's aliases under /Volumes.
        if (not p.startswith("/Volumes/") or len(p.split("/"))!=3 or
                not p.split("/")[-1] or p.split("/")[-1].startswith(".")):
            continue
        if vol.get("system") is True: continue
        add(p,"network" if vol.get("network") is True else "disk",vol)
    for p in by_path:
        if p in seen: continue
        if p.startswith("/Volumes/") and len(p.split("/"))==3:
            omit(p,"磁盘已卸载或不在可见列表")
            continue
        add(p,"manual",old_only=True)
    # An already chosen child still needs its own virtual name if its parent
    # is read-only but the user has granted the child write access.
    merged=0
    result=[]
    # Resolve protected children before merging siblings. A writable ancestor
    # must never make a read-only descendant writable through another alias.
    for row in candidates:
        if row["writable"] and any(not child["writable"] and
                row["dev"]==child["dev"] and child["path"].startswith(row["path"]+"/")
                for child in candidates):
            row["writable"]=False
    for row in sorted(candidates,key=lambda r:r["path"].count("/")):
        parent=next((r for r in reversed(result) if row["dev"]==r["dev"] and
                     row["path"].startswith(r["path"]+"/")),None)
        if parent and row["kind"]=="manual":
            if parent["writable"]==row["writable"] and not (
                    row["locked"] and not parent["locked"]):
                merged+=1
                continue
        result.append(row)
    order={"home":0,"shared":1,"data":2,"disk":3,"network":4,"manual":5}
    result.sort(key=lambda r:(order[r["kind"]],r["path"].casefold()))
    if not result:
        raise SelectionError("没有可访问的位置。检查文件夹或磁盘权限后再试。")
    if len(result)>ROOT_LIMIT:
        raise SelectionError("可用位置超过 128 个，未修改原授权。请先移除不使用的挂载卷。")
    for row in result:
        name=row.get("name")
        if not name or reader.normalized(name) in used:
            kind=row["kind"]
            prefix={"home":"我的文件","shared":"共享文件","data":"本机资料","disk":"磁盘","network":"网络盘","manual":"位置"}[kind]
            for i in range(ROOT_LIMIT*2+2):
                if not i and kind not in ("home","shared"): continue
                test=prefix+(str(i) if i else "")
                if reader.normalized(test) not in old_names|used:
                    name=test; break
        row["name"]=name
        used.add(reader.normalized(name))
    return dict(roots=result,skipped=skipped,merged=merged)

def restore(settings, inspect=metadata):
    # Saved choices are a preview, never a lease. Do not enumerate new locations.
    prior=settings.get("restore")
    message="上次的位置或权限已变化，请重新选择。未启动共享。"
    if not isinstance(prior,list) or not 0<len(prior)<=ROOT_LIMIT:
        raise SelectionError(message)
    by_path={}
    for item in prior:
        if (not isinstance(item,dict) or not reader.safe(item.get("name")) or
            not isinstance(item.get("path"),str) or item["path"] in by_path or
            type(item.get("dev")) is not int or type(item.get("ino")) is not int or
            type(item.get("locked")) is not bool or type(item.get("volume")) is not bool):
            raise SelectionError(message)
        by_path[item["path"]]=item
    result=plan(dict(mounts=settings.get("mounts"),manual=list(by_path),full=False),"",[],inspect)
    if result["skipped"] or len(result["roots"])!=len(prior):
        raise SelectionError(message)
    for row in result["roots"]:
        old=by_path[row["path"]]
        if (any(row.get(k)!=old.get(k) for k in ("dev","ino","volume","locked","diskUUID")) or
            (row["path"].startswith("/Volumes/") and not row.get("diskUUID"))):
            raise SelectionError(message)
        row["name"]=old["name"]
    if len({reader.normalized(r["name"]) for r in result["roots"]})!=len(prior):
        raise SelectionError(message)
    return result

def main():
    if sys.platform!="darwin" or os.geteuid()==0 or not sys.flags.isolated:
        return 2
    try:
        data=sys.stdin.buffer.read(BOUND+1)
        if not data or len(data)>BOUND: raise SelectionError("授权列表过长，未改动现有设置。")
        config=json.loads(data.decode("utf-8"))
        if "restore" in config:
            value=restore(config)
        else:
            value=plan(config,str(Path.home()),[] if "manual" in config else top_directories())
    except SelectionError as err:
        value={"error":str(err)}
    except Exception:
        value={"error":"无法完成本机授权预览，原有设置保持不变。"}
    sys.stdout.buffer.write(json.dumps(value,ensure_ascii=False).encode("utf-8"))
    return 0

if __name__=="__main__": sys.exit(main())
