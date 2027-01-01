"""晴山 5.1.0. A single foreground session owned by the visible Mac app.

stdin: one JSON configuration line. The caller keeps its pipe open while
sharing. EOF, any more input, or termination signals revoke access.
stdout: a stream of public UI messages, one JSON object per line.
"""
from __future__ import annotations
import contextlib
import fcntl
import http.client
import importlib.util
import json
import os
from pathlib import Path
import re
import select
import secrets
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata

HERE = Path(__file__).resolve().parent
PYTHONS = ("/usr/bin/python3", "/opt/homebrew/bin/python3", "/usr/local/bin/python3")
CLIENTS = ("/opt/homebrew/bin/tunnel-client", "/usr/local/bin/tunnel-client")
BASIC = {"PATH": "/usr/bin:/bin"}
def reader_module():
    spec=importlib.util.spec_from_file_location("qs_catalog",HERE/"reader.py")
    mod=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod
READER = reader_module()
TOOLS = READER.TITLES
MAX_ROOTS = 128
MAX_BACKUP_ROOTS = 8
MAX_CONFIG = 900 * 1024
DAY = 86400
RENEW_AFTER = 3600
HEARTBEAT = 2.0
RETRIES = (2, 5, 10, 20, 40, 60)
HEALTH_INTERVAL = 1.5
HEALTH_TIMEOUT = 45.0
ROOT_ERROR = "授权位置或权限已变化。请确认磁盘在线，重新选择文件夹后连接。"
EXPIRED = "本次授权已到期。请在 Mac 上重新连接。"

class Notice(Exception):
    """Only strings authored by the supervisor are safe for the UI."""
class Stopped(Exception):
    pass
class Wake(Exception):
    """A missed heartbeat always invalidates the old reader."""

def emit(state, message):
    try:
        print(json.dumps({"state":state,"message":message}, ensure_ascii=False),flush=True)
    except (OSError,ValueError):
        raise Stopped() from None

def require(test, text="本机设置无效，请重新核对授权目录及连接选项。"):
    if not test:
        raise Notice(text)

def read_config():
    # Consume exactly one line, preserving any extra input as a stop request.
    line=bytearray()
    while True:
        piece=os.read(0,8192)
        if not piece:
            raise Stopped()
        head,delimiter,tail=piece.partition(b"\n")
        if tail:
            raise Stopped()
        require(len(line)+len(head)<=MAX_CONFIG,"授权设置超过 900 KiB，请缩短路径并重新选择。")
        line.extend(head)
        if delimiter:
            return json.loads(line.decode("utf-8"))

def snapshot(roots):
    result=[]
    ids={}
    try:
        for root in roots:
            path=Path(root["path"])
            require(path.is_absolute() and path.anchor=="/" and len(path.parts)>=2 and
                    ".." not in path.parts and str(path)==root["path"],ROOT_ERROR)
            on_volume=len(path.parts)>=3 and path.parts[1]=="Volumes"
            if unicodedata.normalize("NFKC",path.parts[1]).casefold()=="volumes":
                require(on_volume,"请选择具体的挂载磁盘，使用访达中的原始路径。")
            if root.get("volume"):
                require(on_volume and len(path.parts)==3,
                        "卷标记只能用于直接选中的挂载磁盘，请重新选择。")
            current=Path("/")
            chain=[]
            for name in path.parts[1:]:
                current=current/name
                info=current.lstat()
                require(stat.S_ISDIR(info.st_mode),ROOT_ERROR)  # no links on any component
                identity=(info.st_dev,info.st_ino)
                chain.append(identity)
            require(identity==(root["dev"],root["ino"]),ROOT_ERROR)
            if on_volume:
                # Verify the selected volume or enclosing mount every time,
                # even for 3.1-style grants without an explicit volume flag.
                require(chain[1][0] not in (chain[0][0],Path("/").lstat().st_dev) and
                        all(dev==chain[1][0] for dev,_ in chain[2:]),
                        "磁盘已卸载或位置发生变化，请重新选择。")
            require(identity not in ids,"同一个文件夹只能选择一次，请移除重复位置。")
            ids[identity]=root["writable"]
            access=os.R_OK|os.X_OK|(os.W_OK if root["writable"] else 0)
            require(os.access(path,access),"所选位置未授予需要的读写权限，请改为只读或调整文件夹权限。")
            result.append((identity,info.st_uid,info.st_gid,info.st_mode,root["writable"],tuple(chain)))
    except (OSError,ValueError,OverflowError):
        raise Notice(ROOT_ERROR) from None
    # All selected roots have now passed individual identity / mode checks.
    # Merge only redundant, explicitly writable aliases reached through a
    # writable ancestor on the same volume, independent of selection order.
    merged=set()
    for identity,_,_,_,write,chain in result:
        for i,parent in enumerate(chain[:-1]):
            if not ids.get(parent,False):
                continue
            require(write,"不能将只读子目录放在读写位置下。请将上级改为只读。")
            require(all(dev==identity[0] for dev,_ in chain[i:]),
                    "读写目录内还包含单独授权的挂载卷，请只选独立位置。")
            merged.add(identity)
    return tuple(result),frozenset(merged)

class Session:
    def __init__(self, python, cfg):
        require(python in PYTHONS and os.path.isfile(python) and os.access(python,os.X_OK),
                "需要 Python 3.9 或更新版本。")
        require(isinstance(cfg,dict),"连接配置格式错误，请检查安装是否完整。")
        for field in ("check","renew","backup","all_mac","write_test","reconnect"):
            require(type(cfg.get(field,False)) is bool,
                    "连接选项格式异常（%s）。请确认窗口与文件服务版本一致。"%field)
        self.python=python
        self.check_only=cfg.get("check",False)
        self.backup=cfg.get("backup",False)
        self.write_test=cfg.get("write_test",False)
        if self.backup and not self.check_only:
            self.backup_host=cfg.get("backup_host","").lower()
            require(len(self.backup_host)<=253 and re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?[.])+[a-z]{2,24}",self.backup_host),"请填写自有只读备用服务的域名。")
        if self.write_test:
            require(self.check_only and cfg.get("backup") is False and not cfg.get("key"),
                    "验证写入只能在本机离线自检中执行。")
        # all_mac records the user's frozen GUI selection. It never triggers
        # discovery or adds new disks, not even on automatic reconnect.
        self.all_mac=cfg.get("all_mac",False)
        self.reconnect=not self.check_only and not self.backup and cfg.get("reconnect",True)
        self.renew=not self.check_only and not self.backup and cfg.get("renew",False)
        self.roots=[]
        raw=cfg.get("roots")
        rows=cfg.get("resources",[])
        require(isinstance(raw,list) and isinstance(rows,list) and bool(raw)!=bool(rows),
                "请选择本次授权的文件夹或云与 SSH 资源，两种模式不能同时开启。")
        self.resources=[]
        self.titles=TOOLS
        if rows:
            require(not (self.backup or self.write_test or self.all_mac or cfg.get("renew",False)),
                    "资源模式只支持官方通道，不支持文件授权、验证写入和自动续期。")
            try:
                cloud=READER.resource_module()
                valid=cloud.validate(rows)
                require(valid and len(valid)==len(rows))
                self.titles={t["name"]:READER.RESOURCE_TITLES.get(t["name"],t.get("title",t["name"])) for t in cloud.tools(valid)}
                require("center-list" in self.titles)
                # Keep the original local references only. The isolated reader
                # validates the same snapshot when each new lease starts.
                self.resources=[dict(row) for row in rows]
            except ValueError:
                raise Notice("资源配置无效。请核对资源类型、名称、配置别名、地域和实例 ID。") from None
            except (READER.Refused,OSError,ImportError,KeyError):
                raise Notice("资源组件不可用，请检查应用是否完整。") from None
        if self.backup:
            require(len(raw)<=MAX_BACKUP_ROOTS,
                    "自有备用最多允许 8 个位置。请减少所选位置，或切换到 OpenAI 官方隧道。")
        require(len(raw)<=MAX_ROOTS,"官方通道最多支持 128 个位置。请减少所选位置后重试。")
        names=set()
        for index,row in enumerate(raw,1):
            require(isinstance(row,dict),"第 %d 个授权位置配置无效，请重新选择。"%index)
            name,path=row.get("name"),row.get("path")
            require(isinstance(name,str) and 0<len(name.encode())<=255 and
                    isinstance(path,str) and 0<len(path.encode())<=4096 and
                    not any(unicodedata.category(c) in ("Cc","Cf","Cs","Zl","Zp") for c in path+name),
                    "第 %d 个授权位置的名称或路径无效，请重新选择。"%index)
            require(type(row.get("dev")) is int and type(row.get("ino")) is int and row["ino"]>0,
                    "第 %d 个授权位置的磁盘或目录标识异常，请重新选择。"%index)
            for flag in ("writable","locked","volume"):
                require(type(row.get(flag,False)) is bool,
                        "第 %d 个授权位置的权限格式异常（%s），请重新选择。"%(index,flag))
            label=unicodedata.normalize("NFKC",name).casefold()
            require(label not in names,"授权位置名称重复，请重新选择。")
            names.add(label)
            # A read-only volume limits its own scope only. Do not mutate
            # the caller's rows or change permissions on other locations.
            item=dict(name=name,path=path,dev=row["dev"],ino=row["ino"],
                      writable=not self.backup and not row.get("locked",False) and row.get("writable",False))
            for field in ("locked","volume"):
                if field in row:
                    item[field]=row[field]
            parts=Path(path).parts
            if len(parts)==3 and parts[:2]==("/","Volumes"):
                item["volume"]=True  # retain 3.1 selections on upgrade
            self.roots.append(item)
        self.selected=self.roots
        self.initial=snapshot(self.selected)
        merged=self.initial[1]
        self.roots=[r for r in self.selected if (r["dev"],r["ino"]) not in merged]
        require(self.roots or self.resources,ROOT_ERROR)
        self.note=("已将 %d 个同盘读写子目录合并至上级。" % len(merged)) if merged else ""
        if self.resources:
            self.note="已选 %d 项资源，未共享本机文件和桌面。"%len(self.resources)
        readonly=sum(1 for r in self.roots if r.get("locked"))
        if readonly and not self.backup:
            self.note+="其中 %d 个位置受磁盘权限限制，仅可读取。" % readonly
        self.secret=None
        self.client=None
        if not self.check_only and not self.backup:
            self.tunnel=cfg.get("tunnel_id","")
            require(isinstance(self.tunnel,str) and re.fullmatch(r"tunnel_[0-9a-f]{32}",self.tunnel),"请核对本机专用 Tunnel ID。")
            value=cfg.get("key")
            require(isinstance(value,str) and value.startswith("sk-") and
                    not value.lower().startswith("sk-admin") and 16<=len(value)<=2048 and
                    all(33<=ord(c)<=126 for c in value),"请在 Mac 上输入有效的受限运行密钥，不能使用管理员密钥。")
            self.secret=value
            self.client=next((p for p in CLIENTS if os.path.isfile(p) and os.access(p,os.X_OK)),None)
            require(self.client,"未在 Homebrew 默认位置找到官方 tunnel-client，请检查安装。")
        self.mark=time.time()
        self.until=self.mark+DAY
        self.mono=time.monotonic()+DAY
        self.stop_requested=False
        self.live_path=None

    def stop(self,*_):
        self.stop_requested=True
        self.revoke()

    def monitor(self):
        try:
            os.read(0,1)
        except OSError:
            pass
        self.stop()

    def revoke(self):
        live=self.live_path
        if live:
            with contextlib.suppress(OSError):
                live.unlink(missing_ok=True)

    def check(self):
        if self.stop_requested:
            raise Stopped()
        if time.time()>=self.until or time.monotonic()>=self.mono:
            raise Notice(EXPIRED)

    def inspect(self):
        self.check()
        require(self.initial==snapshot(self.selected),ROOT_ERROR)
        self.check()

    def wait(self, seconds):
        end=time.monotonic()+seconds
        while True:
            self.check()
            duration=end-time.monotonic()
            if duration<=0:
                return
            time.sleep(min(.2,duration))

class Lease:
    def __init__(self, session, folder):
        self.session=session
        self.folder=folder
        self.live=folder/"live"
        self.reader=[session.python,"-I","-B","-X","utf8",str(folder/"reader.py"),str(folder)]
        require(all(re.fullmatch(r"[-a-zA-Z0-9_./]+",word) for word in self.reader))
        require(stat.S_IMODE(folder.stat().st_mode)==0o700)
        for part in ("reader.py","cloud_tools.py" if session.resources else "office.py"):
            shutil.copyfile(HERE/part,folder/part)
            (folder/part).chmod(0o600)
        if any(r.get('type') in ('ali_core','tc_account','ssh_workspace') for r in session.resources):
            base=HERE if (HERE/'qs_engine.py').exists() else HERE.parent/'core'
            for part in ('qs_engine.py','qs_ali.py','qs_tencent.py','qs_ssh.py'):
                shutil.copyfile(base/part,folder/part)
                (folder/part).chmod(0o600)
        session.inspect()
        data=dict(owner=os.getpid(),until=session.until,renew=session.renew,
                  session_id=os.urandom(16).hex(),route="backup" if session.backup else "selfcheck" if session.check_only else "official",
                  all_mac=session.all_mac,roots=session.roots)
        if session.resources:
            data["resources"]=session.resources
        payload=json.dumps(data,ensure_ascii=False,separators=(",",":")).encode("utf-8")
        require(len(payload)<=MAX_CONFIG,"授权设置超过 900 KiB，请缩短路径并重新选择。")
        (folder/"folders.json").write_bytes(payload)
        if session.renew:
            self.expiry(session.until)
        self.live.touch(exist_ok=False)
        self.identity=self.live.stat().st_ino
        # Check renewals immediately after reconnect, even if the network
        # keeps dropping before the regular heartbeat is due.
        self.next_tick=0.0
        session.live_path=self.live

    def expiry(self, until):
        tmp=self.folder/"next-expiry"
        with tmp.open("x",encoding="ascii") as out:
            out.write("%.6f" % until)
        os.replace(tmp,self.folder/"expires")

    def active(self):
        try:
            self.session.check()
            st=self.live.lstat()
            return stat.S_ISREG(st.st_mode) and st.st_ino==self.identity and -2<=time.time()-st.st_mtime<24
        except (Stopped,Notice,OSError):
            return False

    def tick(self):
        # Only the foreground supervisor advances time. An extended pause
        # requires a fresh reader, including a full root identity check.
        s=self.session
        s.check()
        if not self.active():
            s.check()
            raise Wake()
        if time.monotonic()<self.next_tick:
            return
        s.inspect()
        if not self.active():
            s.check()
            raise Wake()
        if s.renew and (time.time()-s.mark>=RENEW_AFTER or s.mono-time.monotonic()<=DAY-RENEW_AFTER):
            s.check()
            now=time.time()
            new_end=now+DAY
            self.expiry(new_end)
            s.mark,s.until,s.mono=now,new_end,time.monotonic()+DAY
        os.utime(self.live,None)
        self.next_tick=time.monotonic()+HEARTBEAT

@contextlib.contextmanager
def lease(session):
    base="/private/tmp" if sys.platform=="darwin" else "/tmp"
    with tempfile.TemporaryDirectory(dir=base,prefix="qs-mcp-") as tmp:
        try:
            current=Lease(session,Path(tmp))
            session.check()
            yield current
        finally:
            session.revoke()
            session.live_path=None

def terminate(proc):
    if proc is None:
        return
    if proc.poll() is None:
        with contextlib.suppress(ProcessLookupError):
            proc.terminate()
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=2)
    for stream in (proc.stdin,proc.stdout,proc.stderr):
        if stream:
            stream.close()

class LocalReader:
    """Local smoke check and optional read-only Hangzhou bridge."""
    def __init__(self, scope):
        self.scope=scope
        self.index=0
        self.proc=None
    def __enter__(self):
        self.proc=subprocess.Popen(self.scope.reader,cwd=self.scope.folder,env=BASIC,
                        stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
        try:
            hello=self.request("initialize",dict(protocolVersion="2025-06-18",capabilities={},
                               clientInfo={"name":"qingshan-local","version":"5.1.0"}))
            require(hello["protocolVersion"]=="2025-06-18")
            self.send({"jsonrpc":"2.0","method":"notifications/initialized"})
            tools=self.request("tools/list",{})
            session=self.scope.session
            require(set(t["name"] for t in tools["tools"])==set(session.titles))
            if session.resources:
                expected_tools=READER.resource_module().tools(session.resources)
                require({t["name"]:t for t in tools["tools"]}=={t["name"]:t for t in expected_tools})
                # An offline check validates the local allowlist and protocol.
                # It never runs a provider CLI, even before an official launch.
                response=self.request("tools/call",dict(name="center-list",arguments={}))
                require(response["isError"] is False)
                result=json.loads(response["content"][0]["text"])
                expected=sorted((r["type"],r["label"]) for r in session.resources)
                require(result["ok"] is True
                        and sorted((r["type"],r["label"]) for r in result["resources"])==expected
                        and all(set(r)=={"type","label","id"} for r in result["resources"]))
                return self
            st=self.call("mac_status",{})
            expected=[{"name":r["name"],"writable":r["writable"]} for r in self.scope.session.roots]
            locations=[dict(name=r["name"],writable=r["writable"],locked=r.get("locked",False),
                            volume=r.get("volume",False)) for r in self.scope.session.roots]
            require(st.get("ok") is True and st.get("writable") is any(r["writable"] for r in expected)
                    and st.get("roots")==[r["name"] for r in expected] and st.get("permissions")==expected
                    and st.get("locations")==locations and st.get("all_mac") is self.scope.session.all_mac
                    and st.get("renew") is self.scope.session.renew
                    and type(st.get("expires_at")) in (int,float)
                    and abs(st["expires_at"]-self.scope.session.until)<1.1)
            return self
        except Exception:
            terminate(self.proc)
            self.scope.session.check()
            if self.scope.session.resources:
                raise Notice("资源自检未通过，请核对资源清单和客户端完整性。") from None
            raise Notice("文件服务自检未通过。请检查 Mac 文件夹权限，并改选普通目录。") from None
    def send(self,msg):
        self.proc.stdin.write(json.dumps(msg).encode()+b"\n")
        self.proc.stdin.flush()
    def request(self,method,params):
        self.index+=1
        self.send(dict(jsonrpc="2.0",id=self.index,method=method,params=params))
        deadline=time.monotonic()+18
        while not select.select([self.proc.stdout],[],[],.2)[0]:
            self.scope.session.check()
            require(time.monotonic()<deadline,"文件服务等待超时。")
        item=json.loads(self.proc.stdout.readline(1500000))
        require(item.get("id")==self.index and self.scope.active())
        return item["result"]
    def call(self,tool,args):
        require(tool in ("mac_status","mac_list","mac_read") and self.scope.active())
        reply=self.request("tools/call",dict(name=tool,arguments=args))
        return json.loads(reply["content"][0]["text"])
    def test_create(self,tool,args):
        # Separate from call(), which is also handed to the read-only backup.
        session=self.scope.session
        require(session.check_only and session.write_test and not session.backup and
                not session.secret and not session.client and self.scope.active())
        require(tool=="mac_mkdir" or
                (tool=="mac_write" and args.get("expected_version")=="new"))
        reply=self.request("tools/call",dict(name=tool,arguments=args))
        return json.loads(reply["content"][0]["text"])
    def __exit__(self,*_):
        terminate(self.proc)

def preflight(session):
    with lease(session) as l, LocalReader(l):
        session.inspect()


# Local-only write verification. Both creates go through the same reader and
# policies as real requests. Never invoke a caller-provided path or content.
PROBE_DIR=os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC

def probe_version(st):
    # Fail closed if the reader's version format ever changes.
    return "v1:%x:%x:%x:%x:%x"%(st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns)

def probe_root(row):
    fd=os.open("/",PROBE_DIR)
    try:
        for component in Path(row["path"]).parts[1:]:
            nxt=os.open(component,PROBE_DIR,dir_fd=fd)
            os.close(fd)
            fd=nxt
        st=os.fstat(fd)
        require((st.st_dev,st.st_ino)==(row["dev"],row["ino"]),ROOT_ERROR)
        return fd
    except BaseException:
        os.close(fd)
        raise

def probe_cleanup(parent,child,folder,leaf,marker,payload):
    # Work solely in the newly created private directory. Do not recurse,
    # follow links, move somebody else's file, or clear a pre-existing path.
    def verify_dir():
        info=os.fstat(child)
        bound=os.stat(folder,dir_fd=parent,follow_symlinks=False)
        require(stat.S_ISDIR(bound.st_mode) and info.st_uid==os.getuid() and
                (info.st_dev,info.st_ino)==(bound.st_dev,bound.st_ino))
    verify_dir()
    if marker:
        def exact(st):
            require(stat.S_ISREG(st.st_mode) and st.st_uid==os.getuid() and st.st_nlink==1 and
                    st.st_size==len(payload) and probe_version(st)==marker)
        exact(os.stat(leaf,dir_fd=child,follow_symlinks=False))
        fd=os.open(leaf,os.O_RDONLY|os.O_CLOEXEC|os.O_NONBLOCK|os.O_NOFOLLOW,dir_fd=child)
        try:
            exact(os.fstat(fd))
            require(os.pread(fd,len(payload)+1,0)==payload)
            verify_dir()
            exact(os.fstat(fd))
            exact(os.stat(leaf,dir_fd=child,follow_symlinks=False))
            os.unlink(leaf,dir_fd=child)
        finally:
            os.close(fd)
    verify_dir()
    # Only the exact, now empty directory may be removed. Any other entry,
    # including one inserted during the test, leaves it untouched.
    os.rmdir(folder,dir_fd=parent)

def probe_one(reader,row):
    session=reader.scope.session
    require(session.check_only and session.write_test and not session.backup and
            row["writable"] and not row.get("locked") and row in session.roots)
    reader.scope.tick()
    folder="QSTest-"+secrets.token_hex(12)
    leaf="Verify-"+secrets.token_hex(8)+".txt"
    base=row["name"]+"/"+folder
    path=base+"/"+leaf
    payload="Qingshan local write check "+secrets.token_hex(24)+"\n"
    parent=probe_root(row)
    child=None
    marker=None
    created=False
    try:
        try:
            result=reader.test_create("mac_mkdir",{"path":base})
        except Exception:
            # The receipt may have been lost after the directory was created.
            # Do not remove a name without its creation identity.
            try:
                os.stat(folder,dir_fd=parent,follow_symlinks=False)
            except FileNotFoundError:
                return False
            except OSError:
                pass
            raise Notice("本机自检中断。请在 Mac 检查测试位置 "+base+"，如有其他文件请保留。") from None
        if result.get("ok") is not True:
            return False
        created=True
        fd=os.open(folder,PROBE_DIR,dir_fd=parent)
        st=os.fstat(fd)
        if (st.st_dev!=row["dev"] or st.st_uid!=os.getuid() or
                result.get("path")!=base or result.get("version")!=probe_version(st)):
            os.close(fd)
            return False
        child=fd
        # If this volume does not honor a private directory, fail closed.
        if st.st_mode & 0o022:
            return False
        reader.scope.tick()
        result=reader.test_create("mac_write",dict(path=path,expected_version="new",content=payload))
        if not (result.get("ok") is True and result.get("published") is True and
                result.get("version") and result.get("path")==path and result.get("backup_id") is None):
            return False
        marker=result["version"]
        reader.scope.tick()
        data=reader.call("mac_read",dict(path=path,version=marker,format="utf-8"))
        return (data.get("ok") is True and data.get("content")==payload and
                data.get("path")==path and data.get("encoding")=="utf-8" and
                data.get("version")==marker and data.get("next_offset") is None)
    finally:
        try:
            if created:
                try:
                    require(child is not None)
                    probe_cleanup(parent,child,folder,leaf,marker,payload.encode("utf-8"))
                except Exception:
                    raise Notice("无法确认测试文件已清理。请在 Mac 检查 "+path+"，如有其他文件请保留。") from None
        finally:
            if child is not None:
                os.close(child)
            os.close(parent)

def write_check(session):
    require(session.check_only and session.write_test and not session.backup)
    selected=[r for r in session.roots if r["writable"] and not r.get("locked")]
    skipped=len(session.roots)-len(selected)
    require(selected,"已跳过全部 %d 个只读位置。请先选择可写位置再验证。"%skipped)
    failed=[]
    with lease(session) as scope, LocalReader(scope) as reader:
        for row in selected:
            try:
                if not probe_one(reader,row):
                    failed.append(row["name"])
            except OSError:
                failed.append(row["name"])
        session.inspect()
    if failed:
        raise Notice("有 %d 个位置未通过写入和回读验证，请先检查「%s」的权限与磁盘格式。已跳过 %d 个只读位置。"%
                     (len(failed),failed[0],skipped))
    return "%d 个可写位置已完成本机写入、回读和清理。跳过 %d 个只读位置。"%(len(selected),skipped)+session.note

def local_ready(folder):
    try:
        with (folder/"health.url").open("rb") as f:
            raw=f.read(256).strip()
        match=re.fullmatch(rb"http://127\.0\.0\.1:([0-9]{1,5})(?:/[^\s]*)?",raw)
        if not match or not 1<=int(match.group(1))<=65535:
            return False
        conn=http.client.HTTPConnection("127.0.0.1",int(match.group(1)),timeout=1)
        try:
            conn.request("GET","/readyz",headers={"Connection":"close"})
            return conn.getresponse().status==200
        finally:
            conn.close()
    except (OSError,ValueError,http.client.HTTPException):
        return False

class Feedback:
    """Discard client output. Only fixed status messages can enter the UI."""
    messages = {
        "login":"官方客户端报告身份或权限错误。请检查有效期、所属组织和 Tunnels Read、Use。",
        "limit":"官方服务暂时限制请求。请稍后再试，不要连续提交。",
        "args":"客户端不支持当前参数，请检查 tunnel-client 版本。",
        "net":"官方客户端报告网络连接异常，请检查能否通过 HTTPS 访问 api.openai.com。",
        "missing":"官方客户端未找到可用的隧道，请核对当前组织与隧道关联。",
        "reader":"本地文件服务退出。请重新启动并确认磁盘和文件夹可用。",
    }
    def __init__(self):
        self.kind=None
        self.network_tick=0.0
    def listen(self,stream):
        try:
            while True:
                line=stream.readline(16384)
                if not line:
                    break
                line=line.lower()
                if self.kind in ("login","args","missing"):
                    continue
                if re.search(rb'\b(401|403|unauthorized|forbidden|invalid_api_key|invalid_authentication|permission_denied|tunnel_use_forbidden|tunnel_runtime_key_scope_required)\b',line):
                    self.kind="login"
                elif b"unknown flag" in line or b"flag provided but not defined" in line:
                    self.kind="args"
                elif b"tunnel_not_found" in line:
                    self.kind="missing"
                elif re.search(rb'\b429\b|rate_limit_exceeded',line):
                    self.kind="limit"
                elif re.search(rb'no such host|tls handshake timeout|dial tcp|connection refused|network is unreachable|x509:',line):
                    self.network_tick=time.monotonic()
                elif self.kind is None and b"stdio" in line and b"exited" in line:
                    self.kind="reader"
        except (OSError,ValueError):
            pass

def start_client(client,s,secret):
    # Never pass a chosen path, token or ID to an interpolated shell command.
    # The reader gets a fresh empty environment except for a system path.
    cmd=" ".join(["/usr/bin/env","-i","PATH=/usr/bin:/bin"]+s.reader)
    args=[str(client),"run","--mcp.command",cmd,"--mcp.stdio-failure-policy=exit",
          "--health.listen-addr=127.0.0.1:0","--health.url-file",str(s.folder/"health.url")]
    env=dict(BASIC,HOME=str(s.folder),TMPDIR=str(s.folder),
             CONTROL_PLANE_TUNNEL_ID=s.session.tunnel,CONTROL_PLANE_API_KEY=secret)
    return subprocess.Popen(args,cwd=s.folder,env=env,stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)

def management_module():
    spec=importlib.util.spec_from_file_location("qs_management",HERE/"management.py")
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

def official_attempt(session):
    outcome=Feedback()
    start=time.monotonic()
    ready=False
    since=None
    not_ready=start
    recent=None
    network_reported=False
    with lease(session) as scope:
        proc=None
        tail=None
        manager=None
        try:
            session.inspect()
            extra=""
            if not session.check_only and not session.backup and any(r["writable"] for r in session.roots):
                try:
                    manager=management_module().Manager(scope,emit)
                    if manager.open():
                        extra="桌面操作和跨盘复制须在本机确认。随时可停止共享。"
                except Exception:
                    if manager: manager.close()
                    manager=None
                    extra="本机管理组件未能启动，普通文件服务仍可用。"
            emit("starting","正在连接 OpenAI 官方隧道。"+session.note)
            session.check()
            proc=start_client(session.client,scope,session.secret)
            tail=threading.Thread(target=outcome.listen,args=(proc.stderr,),daemon=True)
            tail.start()
            while True:
                scope.tick()
                if proc.poll() is not None or outcome.kind in ("login","args","missing","reader","limit"):
                    break
                healthy=local_ready(scope.folder)
                scope.tick()
                if outcome.kind or proc.poll() is not None:
                    break
                now=time.monotonic()
                # Readiness alone does not establish a successful network poll.
                if outcome.network_tick and now-outcome.network_tick<10:
                    healthy=False
                if manager: manager.connect(healthy)
                if healthy:
                    not_ready=now
                    if not ready:
                        emit("ready","官方客户端已就绪。"+extra+session.note)
                        since=now
                elif ready or (outcome.network_tick and not network_reported):
                    if not session.reconnect:
                        raise Notice("网络连接已中断。自动重连已关闭，请手动连接。")
                    emit("retry","官方网络连接暂时不可用，正在等待恢复。")
                    network_reported=True
                ready=healthy
                try:
                    action=scope.folder/"last-action"
                    stamp=action.stat().st_mtime_ns
                    if stamp!=recent:
                        with action.open("rb") as f:
                            name=f.read(32).decode("ascii")
                        if name in session.titles:
                            emit("activity","已收到请求 · "+session.titles[name])
                            recent=stamp
                except (OSError,ValueError):
                    pass
                if now-not_ready>=HEALTH_TIMEOUT:
                    break
                session.wait(HEALTH_INTERVAL)
        except Wake:
            pass  # The original lease stays expired. A retry uses a new one.
        finally:
            session.revoke()
            if manager: manager.close()
            if proc and proc.poll() is not None and tail:
                tail.join(timeout=.5)
            terminate(proc)
    session.inspect()
    if outcome.kind in ("login","args","missing","limit"):
        raise Notice(Feedback.messages[outcome.kind])
    return bool(since and time.monotonic()-since>=60)

def official(session):
    attempts=0
    while True:
        session.inspect()
        if official_attempt(session):
            attempts=0
        session.inspect()
        if not session.reconnect:
            raise Notice("连接已结束。自动重连已关闭，请手动连接。")
        delay=RETRIES[min(attempts,len(RETRIES)-1)]
        emit("retry","官方客户端暂时离线，将在 %d 秒后重连。"%delay)
        session.wait(delay)
        attempts+=1
        # Never reopen a changed location or restore an old file request.
        session.inspect()
        preflight(session)

def backup_module():
    spec=importlib.util.spec_from_file_location("qingshan_backup",HERE/"backup.py")
    mod=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

def hangzhou(session):
    require(session.backup and not session.resources and not session.renew and not any(r["writable"] for r in session.roots))
    mod=backup_module()
    mod._HOST=session.backup_host
    emit("starting","正在申请自有只读备用，最长 24 小时。")
    with lease(session) as scope, LocalReader(scope) as reader:
        failure=[]
        def show(msg):
            if not scope.active():
                return
            if re.fullmatch(r"请确认接入我的 Mac 本地版，申请编号 [0-9A-F]{10}，[1-8] 个文件夹，只读。",msg):
                emit("pending",msg)
            elif msg.startswith("自有备用已连接"):
                emit("connected","自有备用已连接 · 只读")
            elif msg.startswith("自有备用 ·"):
                emit("activity",msg)
            elif not msg.startswith("未授权"):
                failure.append(msg)
        def run():
            try:
                mod.run(len(session.roots),reader.call,scope.active,show)
            except Exception:
                failure.append("备用连接中断，请检查授权位置和网络。")
        thread=threading.Thread(target=run,daemon=True)
        thread.start()
        try:
            while thread.is_alive():
                scope.tick()
                thread.join(timeout=.25)
            session.check()
            if failure:
                raise Notice(failure[-1])
        finally:
            session.revoke()
            # Cancel outstanding requests and allow server-side deactivation
            # even when a poll has a long timeout.
            mod.interrupt()
            thread.join(timeout=2)

def run(python,cfg):
    session=Session(python,cfg)
    cfg.clear()
    for sig in (signal.SIGTERM,signal.SIGHUP,signal.SIGINT):
        signal.signal(sig,session.stop)
    if not session.check_only:
        threading.Thread(target=session.monitor,daemon=True).start()
    with open(__file__,"rb") as lock:
        try:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            raise Notice("已存在活动连接，请先在晴山窗口停止原连接。") from None
        if session.write_test:
            emit("checked",write_check(session))
            return
        if session.backup and not session.check_only:
            hangzhou(session)
        else:
            preflight(session)
            if session.check_only:
                if session.resources:
                    emit("checked","资源清单和本机接口自检通过。未连接云账号或 SSH 主机。"+session.note)
                    return
                if sys.platform=="darwin":
                    try:
                        checked=management_module().check_dialog()
                    except Exception:
                        checked=False
                    if not checked:
                        raise Notice("文件服务正常，本机确认框自检未通过。请检查应用是否完整。")
                emit("checked","本机自检通过，文件权限和管理组件已核对。"+session.note)
                return
            official(session)
    raise Stopped()

def main():
    os.umask(0o077)
    try:
        require(sys.platform=="darwin" and os.geteuid()!=0 and len(sys.argv)==2 and
                sys.version_info>=(3,9) and not sys.stdin.isatty(),
                "请在 Mac 个人账户中从晴山应用启动。")
        run(sys.argv[1],read_config())
        return 0
    except (Stopped,KeyboardInterrupt):
        emit("stopped","已停止共享，授权已撤销。")
        return 0
    except Notice as e:
        emit("error",str(e))
    except Exception:
        emit("error","连接未能继续。请检查 Mac 应用是否完整、授权目录是否仍可使用。")
    return 1

if __name__=="__main__":
    try:
        sys.exit(main())
    except Stopped:
        sys.exit(0)
