"""Foreground-only Mac review of one uninstall or permanent deletion at a time.
Never opened in backup/test mode. A new tunnel lease never replays a request.
"""
import contextlib
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import pwd
import re
import secrets
import stat
import subprocess
import sys
import threading
import time
import unicodedata

HERE = Path(__file__).resolve().parent
def module(key, filename):
    spec=importlib.util.spec_from_file_location(key, HERE/filename)
    mod=importlib.util.module_from_spec(spec)
    sys.modules[key]=mod
    spec.loader.exec_module(mod)
    return mod

R=module("qs_reader","reader.py")
A=module("qs_app_ops","app_ops.py")
P=module("qs_purge_ops","purge_ops.py")
L=module("qs_local","local_ops.py")
F=module("qs_transfer","transfer.py")
D=module("qs_desktop","desktop_ops.py")
MAX_REPLY=512*1024
DESKTOP={'desktop_open','web_open','window_inspect','window_act'}
class UserStop(Exception):pass
def error(code,message):
    return dict(ok=False, code=code, error=message)
class Cancelled(Exception): pass
class Invalid(Exception): pass

# The program is static. No filename or user text becomes executable source.
# cancel is the default, including Return, Escape, focus loss followed by timeout,
# and failure to display the dialog. Only a local user can select the other button.
DIALOG='''
on run argv
    if (count of argv) is 0 then return "QS_DIALOG_READY"
    set actionTitle to item 1 of argv
    set bodyText to item 2 of argv
    set dismissTitle to "取消"
    try
        activate
        set qsReply to display dialog bodyText with title "晴山电脑助手 4.3 · 请核对本机操作" buttons {dismissTitle, actionTitle} default button dismissTitle cancel button dismissTitle with icon caution giving up after 120
        if (gave up of qsReply) then return "TIMEOUT"
        if (button returned of qsReply) is actionTitle then return "CONFIRMED"
        return "CANCELLED"
    on error errMsg number errNum
        if errNum is -128 then return "CANCELLED"
        return "UNAVAILABLE"
    end try
end run
'''

def check_dialog():
    # Compile the actual Mac dialog in no-argument mode. No confirmation,
    # deletion or application launch is requested by an offline health check.
    if sys.platform!="darwin": return False
    proc=subprocess.run(['/usr/bin/osascript','-e',DIALOG],stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=8,cwd='/',
        env={'PATH':'/usr/bin:/bin','HOME':pwd.getpwuid(os.getuid()).pw_dir})
    return proc.returncode==0 and proc.stdout.strip()==b"QS_DIALOG_READY"

def identity_text(s,n):
    return (isinstance(s,str) and 0<len(s.encode("utf-8"))<=n and
            not any(unicodedata.category(c) in {'Cc','Cf','Cs','Zl','Zp'} for c in s))

def prompt(kind,display,include_data,check):
    check()
    if sys.platform!="darwin" or os.geteuid()==0:
        return 'UNAVAILABLE'
    label = ("永久删除本机数据" if display.get('data_only') else "永久卸载") if kind=="mac_uninstall" else "永久删除"
    paths=display.get("paths")
    if (not isinstance(paths,list) or not (0 if kind=="mac_install_assist" or kind in R.EXTRA else 1)<=len(paths)<=20 or
        not all(identity_text(p,800) and p.startswith("/") for p in paths)):
        return 'UNAVAILABLE'
    if kind in R.EXTRA:
        label=display['button']
        body="晴山 · 本次操作将在 Mac 上执行。取消或超时不会执行。\n\n"+display['body']
    elif kind=="mac_install_assist":
        label="打开安装入口"
        place="Mac App Store" if display["source"]=="app_store" else "访达的下载文件夹"
        body=("ChatGPT 请求协助安装软件。\n\n请求的软件名称："+display["label"]+
              "\n将打开："+place+"\n\n请你自行选择官方软件或已下载的可信安装包，并在 macOS 界面完成安装。"
              "\n晴山不会下载、运行安装包、输入密码或跳过系统安全检查。")
    elif kind=="mac_force_quit":
        label="强制退出"
        body=("ChatGPT 请求强制退出以下应用：\n\n"+"\n".join("• "+p for p in paths)+
              "\n\n可能丢失未保存内容、打断同步或导致工作区损坏。仅针对列出的当前应用实例。"
              "\n此操作不会自动卸载应用，也不会结束其他进程。取消或超时将不执行。")
    elif kind=="mac_quit":
        label="正常退出"
        body=("ChatGPT 请求正常退出以下应用：\n\n"+"\n".join("• "+p for p in paths)+
              "\n\n应用可能提示保存未保存的内容，请在 Mac 上处理。不会强制关闭，不会删除文件。"
              "\n取消或超时将不执行。")
    elif include_data:
        warn=("仅删除已识别的思源数据，不移除应用包。" if display.get("data_only") else "将卸载应用并移除列出的本地思源数据。")+"涉及笔记、附件和快照。"
    elif kind=="mac_uninstall":
        warn="仅移除列出的应用包，不清理个人数据。"
    else:
        warn="文件夹中的全部内容也将删除。" if display.get("kind")=="directory" else "仅删除清单中的这个文件。"
    if kind not in R.EXTRA and kind not in ("mac_quit","mac_force_quit","mac_install_assist"):
        body=("ChatGPT 发来一项请求。请逐项核对，取消或超时将不执行。\n\n"+
          "\n".join("• "+p for p in paths)+"\n\n"+
          "%d 个文件，约 %.2f MB。\n"%(display["files"],display["bytes"]/1e6)+
          warn+"\n不进入恢复区，不可撤销。")
    if len(body)>4000: return 'UNAVAILABLE'
    proc=subprocess.Popen(['/usr/bin/osascript','-e',DIALOG,label,body],
                stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                env={'PATH':'/usr/bin:/bin','HOME':pwd.getpwuid(os.getuid()).pw_dir},cwd='/')
    try:
        until=time.monotonic()+125
        while True:
            check()
            if time.monotonic()>until: return "TIMEOUT"
            try:
                output,_=proc.communicate(timeout=.2)
                break
            except subprocess.TimeoutExpired:
                continue
        check()
        if proc.returncode!=0: return 'UNAVAILABLE'
        answer=output.strip().decode('ascii','replace')
        return answer if answer in ('CONFIRMED','CANCELLED','TIMEOUT') else 'UNAVAILABLE'
    finally:
        if proc.poll() is None:
            proc.terminate()
            try: proc.wait(timeout=1.5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        proc.stdout.close()

def request_valid(name,a):
    if not isinstance(a,dict): return False
    if name=="desktop_permissions":return not a
    if name in R.EXTRA:
        fields=R.PUB[name]["inputSchema"]
        if not set(fields['required'])<=a.keys()<=fields['properties'].keys():return False
        if name=="task_control":
            return a["action"] in ("pause","resume","cancel") and type(a["job_id"]) is str and bool(re.fullmatch("[0-9a-f]{32}",a["job_id"]))
        if name=="file_copy" and "items" not in a:
            return (all(identity_text(a.get(k),4096) for k in ("path","destination","expected_version")) and type(a.get("resume",False)) is bool)
        if name in ("file_copy","file_organize"):
            return (set(a)=={"items"} and type(a['items']) is list and 1<=len(a['items'])<=20 and
                    all(type(item) is dict and set(item)=={"path","destination","expected_version"} and
                        all(identity_text(v,4096) for v in item.values()) for item in a['items']))
        if name=="project_build":
            return (identity_text(a["path"],4096) and ("expected_manifest" not in a or (isinstance(a["expected_manifest"],str) and re.fullmatch("[a-f0-9]{64}",a["expected_manifest"]))) and ((a["mode"] in ("check","test") and "destination" not in a) or
                    (a["mode"]=="build" and identity_text(a.get("destination"),4096))))
        if name=="desktop_open":
            if a["action"]=="launch":return set(a)=={"action","app"} and a['app'] in D.BUNDLES
            return (a["action"] in ("open","reveal") and set(a)=={"action","path","expected_version"}
                    and identity_text(a['path'],4096) and identity_text(a['expected_version'],96))
        if name=="web_open":return D.public_web(a["url"]) and (len(a)==1 or (identity_text(a.get("path"),4096) and identity_text(a.get("expected_version"),96)))
        if name=="window_inspect":
            pair="path" in a or "expected_version" in a
            return (a["app"] in D.BUNDLES and type(a.get("image",False)) is bool and
                (not pair or (identity_text(a.get("path"),4096) and identity_text(a.get("expected_version"),96))))
        if name=="window_act":
            return (identity_text(a["snapshot"],32) and bool(re.fullmatch("[0-9a-f]{32}",a["snapshot"]))
                    and type(a['element']) is int and 0<=a['element']<=150 and a["action"] in fields["properties"]["action"]["enum"]
                    and (identity_text(a.get("text"),2000) and len(a['text'])<=500 if a["action"]=="insert" else "text" not in a))
        return False
    if name=="mac_action_status":
        return not a or (set(a) in ({"job_id"},{"flow_id"}) and identity_text(next(iter(a.values())),32) and bool(re.fullmatch('[0-9a-f]{32}',next(iter(a.values())))))
    if name=="mac_app_inventory":
        return not a
    if name=="mac_apps":
        return set(a)=={'query'} and identity_text(a['query'],400) and len(a['query'])<=100 and bool(a['query'].strip())
    if name=="mac_install_assist":
        label=a.get('app_name')
        return (set(a)=={'source','app_name'} and a['source'] in ('app_store','downloads')
                and identity_text(label,240) and len(label)<=100 and bool(label.strip())
                and all(ch.isalnum() or ch in " .+-_&()" for ch in label))
    if not identity_text(a.get('expected_version'),256): return False
    if name=="mac_delete_permanently":
        return (set(a)=={'path','expected_version'} and identity_text(a['path'],4096) and
                '/' in a['path'] and not a['path'].startswith('/') and a['expected_version']!='new')
    if name in ("mac_quit","mac_force_quit"):
        return (set(a)=={'scope','bundle_id','expected_version'} and a['scope'] in ('user','system')
                and identity_text(a['bundle_id'],180) and a['bundle_id'] in (A.FORCE_SUPPORTED if name=='mac_force_quit' else A.SUPPORTED)
                and bool(re.fullmatch('[0-9a-f]{64}',a['expected_version'])))
    if name=="mac_uninstall":
        return (set(a)=={'scope','bundle_id','expected_version','include_data'} and
                a['scope'] in ('user','system') and identity_text(a['bundle_id'],180) and
                type(a['include_data']) is bool and (not a['include_data'] or a['bundle_id']=='org.b3log.siyuan'))
    return False

def manage_home(reader,home):
    return reader.all_mac and any(reader.locations[k]==str(home) for k in reader.writable)

class InstallAssist:
    """A locally approved handoff to the standard App Store or Finder.
    No package is chosen, downloaded, executed or installed by the service.
    """
    def __init__(self,home,check):
        self.home=Path(home)
        self.check=check

    def preview(self,source,label):
        self.check()
        if not request_valid("mac_install_assist",dict(source=source,app_name=label)):
            raise Invalid()
        paths=[]
        if source=="downloads":
            path=self.home/"Downloads"
            try:
                st=path.lstat()
                if not stat.S_ISDIR(st.st_mode) or st.st_uid!=os.getuid():
                    raise Invalid()
                paths=[str(path)]
                stamp=(st.st_dev,st.st_ino)
            except OSError:
                raise Invalid() from None
        else:
            stamp=None
        return dict(source=source,label=label,paths=paths,stamp=stamp,files=0,bytes=0)

    def apply(self,source,label,display):
        if self.preview(source,label)!=display:
            raise Invalid()
        if sys.platform!="darwin" or os.geteuid()==0:
            raise Invalid()
        # Only fixed, Apple-provided UI applications. No file/package path
        # or executable name supplied by a remote client can reach open.
        if source=="app_store":
            argv=['/usr/bin/open','-a','/System/Applications/App Store.app']
        else:
            argv=['/usr/bin/open','-a','/System/Library/CoreServices/Finder.app',
                  str(self.home/"Downloads")]
        self.check()
        try:
            p=subprocess.run(argv,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL,cwd="/",timeout=8,check=False,
                             env={'PATH':'/usr/bin:/bin'})
        except (OSError,subprocess.SubprocessError):
            return error('HANDOFF_FAILED','无法打开系统安装入口。未安装软件。')
        self.check()
        if p.returncode!=0:
            return error('HANDOFF_FAILED','无法打开系统安装入口。未安装软件。')
        return dict(ok=True,handoff=True,installed=False,
                    message='已打开系统安装入口。请你在 Mac 自行选择可信软件并完成安装；当前没有核实任何软件已安装。')


class Manager:
    def __init__(self,scope,emit):
        self.scope=scope
        self.emit=emit
        self.home=Path(pwd.getpwuid(os.getuid()).pw_dir)
        self.dead=threading.Event()
        self.online=threading.Event()
        self.generation=0
        self.queue_fd=None
        self.lock=threading.Lock()
        self.results={}
        self.receipts={}
        self.metadata={}
        self.active=None
        self.worker=None
        self.listener=None
        self.snapshot=None
        self.active_kind=None
        self.controls=None
        self.recent=[]
        self.path=scope.folder/'approve-queue'

    def clear_snapshot(self):
        record,self.snapshot=self.snapshot,None
        if record:
            for ref in record["nodes"]:record["free"](ref)

    def connect(self,healthy):
        if healthy and not self.dead.is_set(): self.online.set()
        else:
            if self.online.is_set(): self.generation+=1
            self.online.clear()
            with self.lock:
                for key,row in self.results.items():
                    if '_image' in row:self.results[key]={k:v for k,v in row.items() if k!='_image'}

    def open(self):
        s=self.scope.session
        if s.backup or s.check_only or not any(r["writable"] for r in s.roots):
            return False
        if not self.scope.active(): raise Cancelled()
        self.path.mkdir(mode=0o700)
        self.queue_fd=os.open(self.path,R.DIR)
        st=os.fstat(self.queue_fd)
        if st.st_uid!=os.getuid() or stat.S_IMODE(st.st_mode)!=0o700: raise Cancelled()
        self.listener=threading.Thread(target=self.listen,daemon=True)
        self.listener.start()
        return True

    def close(self):
        self.dead.set()
        self.connect(False)
        if self.listener and self.listener.is_alive(): self.listener.join(timeout=2)
        if self.worker and self.worker.is_alive(): self.worker.join(timeout=2)
        if self.queue_fd is not None and (not self.listener or not self.listener.is_alive()):
            os.close(self.queue_fd)
            self.queue_fd=None
        if not self.worker or not self.worker.is_alive():self.clear_snapshot()
        with contextlib.suppress(OSError): self.path.rmdir()

    def check(self,generation):
        if (self.dead.is_set() or not self.online.is_set() or generation!=self.generation or
            self.scope.session.backup or self.scope.session.check_only or not self.scope.active()):
            raise Cancelled()

    def listen(self):
        # Queue is private to this fresh, short-lived tunnel lease. Writes in
        # both directions become visible only after atomic rename. Never
        # process a request twice, even if an answer cannot be delivered.
        fd=self.queue_fd
        while not self.dead.wait(.08):
            with self.lock:
                if self.active is None and self.snapshot and (not self.online.is_set() or self.snapshot['until']<=time.monotonic()):
                    self.clear_snapshot()
                    for key,row in self.results.items():
                        if '_image' in row:self.results[key]={k:v for k,v in row.items() if k!='_image'}
            try: names=os.listdir(fd)
            except OSError: return
            for name in names:
                if self.dead.is_set(): return
                if not re.fullmatch(r"q-[0-9a-f]{32}",name): continue
                answer='r-'+name[2:]
                try:
                    with os.fdopen(os.open(name,R.READ,dir_fd=fd),'rb') as stream:
                        info=os.fstat(stream.fileno())
                        if (not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or info.st_uid!=os.getuid()
                                or stat.S_IMODE(info.st_mode)!=0o600 or not -1<=time.time()-info.st_mtime<8):
                            raise Invalid()
                        raw=stream.read(16385)
                        if len(raw)>16384: raise Invalid()
                        packet=json.loads(raw.decode("utf-8"))
                    if not isinstance(packet,dict) or set(packet)!={'method','args'}: raise Invalid()
                    os.unlink(name,dir_fd=fd)
                    response=self.dispatch(packet["method"],packet["args"])
                    raw=R.encode(response).encode("utf-8")
                    if len(raw)>MAX_REPLY: raise Invalid()
                except (Cancelled,R.Expired):
                    raw=R.encode(error("OFFLINE","管理请求已停止，请核对本机连接。")).encode()
                except Exception:
                    raw=R.encode(error("INVALID_REQUEST","请重新核对参数和授权。")).encode()
                finally:
                    with contextlib.suppress(OSError): os.unlink(name,dir_fd=fd)
                try:
                    draft=answer+'.tmp'
                    with os.fdopen(os.open(draft,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=fd),'wb') as out:
                        out.write(raw)
                    os.replace(draft,answer,src_dir_fd=fd,dst_dir_fd=fd)
                except OSError:
                    pass

    @contextlib.contextmanager
    def access(self,generation):
        self.check(generation)
        with contextlib.ExitStack() as stack:
            r=R.Reader(str(self.scope.folder),stack)
            if not r.writable: raise Cancelled()
            def check():
                self.check(generation)
                r.check()
            check()
            yield r,check

    def summary(self,job):
        row=self.results[job]
        fields=("job_id","state","completed","phase","processed_bytes","processed_files","files","bytes","code","percent","total_files","total_bytes","bytes_read_back")
        return dict(self.metadata[job],**{k:row[k] for k in fields if k in row})

    def dispatch(self,name,args):
        request=None
        public=R.PUBLIC_NAME.get(name,name)
        parent=None
        if type(args) is dict and "after_job" in args and public in R.ASYNC:
            args=dict(args)
            parent=args.pop("after_job")
            if not isinstance(parent,str) or not re.fullmatch("[0-9a-f]{32}",parent):
                return error('INVALID_INPUT','上一步的任务编号有误。')
        if type(args) is dict and "request_id" in args and public in R.ASYNC:
            args=dict(args)
            request=args.pop("request_id")
            if not isinstance(request,str) or not re.fullmatch("[0-9a-f]{32}",request):
                return error('INVALID_INPUT','请求标识格式不正确。')
        if not request_valid(name,args):
            return error('INVALID_INPUT','管理请求缺少最新版本、操作范围或其他必填参数。')
        epoch=self.generation
        self.check(epoch)
        if name=="desktop_permissions":
            return dict(ok=True,**D.permission_state())
        if name=="mac_action_status":
            with self.lock:
                if "job_id" not in args:
                    ids=[j for j in reversed(self.results) if not args or self.metadata[j].get('flow_id')==args['flow_id']]
                    return dict(ok=True,active_job_id=self.active if self.active in ids else None,jobs=[self.summary(j) for j in ids])
                job=args['job_id']
                packet=self.results.get(job)
                if packet is None:return error("UNKNOWN","本次连接没有此记录。重连后请核对原目标，不要自动重试。")
                # An image is returned only once. Later polling is metadata only.
                if "_image" in packet:
                    self.results[job]={k:v for k,v in packet.items() if k!="_image"}
                    if not self.snapshot or self.snapshot['epoch']!=epoch or time.monotonic()>self.snapshot['until']:
                        return self.results[job]
                return dict(self.metadata[job],**packet)
        if name=="task_control":
            with self.lock:
                job=args["job_id"]
                if self.active!=job or self.active_kind not in ("file_copy","project_build") or self.results[job]["state"] not in ("running","paused"):
                    return error("NOT_ACTIVE","本次连接没有可控制的该任务。")
                cancel,pause=self.controls
                if args['action']=="cancel":cancel.set()
                elif args['action']=="resume":pause.clear()
                else:pause.set()
                return dict(ok=True,job_id=job,completed=False,state="control_requested",action=args['action'])
        if name in ("mac_apps","mac_app_inventory"):
            with self.access(epoch) as (r,check):
                if not manage_home(r,self.home): return error('READ_ONLY','需在 Mac 一键授权并允许主目录读写。')
                try:
                    result=A.AppOps(self.home,check).list_apps(args.get('query',''))
                    if name=="mac_apps" and len(result["apps"])==1:
                        for row in result["apps"]:
                            if row.get("data_only"):continue
                            check()
                            path=(self.home/"Applications" if row['scope']=='user' else Path('/Applications'))/(row['name']+".app")
                            try:row["run_state"]=A._quit_query(row["bundle_id"],path)["state"]
                            except A.AppError:row["run_state"]="unknown"
                    return result
                except A.AppError as exc: return error("APP_DENIED",str(exc))
        with self.lock:
            if request:
                stamp=hashlib.sha256(json.dumps([public,args,parent],sort_keys=True,separators=(',',':')).encode()).digest()
                prior=self.receipts.get(request)
                if prior:
                    digest,job=prior
                    if digest!=stamp:return error("REQUEST_CONFLICT","同一请求编号的目标或参数已变化，拒绝提交。")
                    if job not in self.results:return error("RECEIPT_EXPIRED","旧任务已超出记录范围，请核对原目标，不要重发。")
                    return dict(self.summary(job),ok=True,deduplicated=True,message="已找到原任务，没有再次执行。请用 task_status 查结果。")
                if len(self.receipts)>=2048:return error("LIMIT","本次连接的请求记录已满，请核对后重新连接。")
            if parent and not self.results.get(parent,{}).get('completed'):
                return error("STEP_UNVERIFIED","上一步未核实完成或已过期。本次没有提交。")
            flow=self.metadata[parent]['flow_id'] if parent else None
            if self.active: return dict(error("BUSY","请先在 Mac 处理当前请求。"),active_job_id=self.active)
            now=time.monotonic()
            self.recent=[t for t in self.recent if t>now-60]
            if len(self.recent)>=6:
                return error("SLOW_DOWN","请求过于频繁，请稍后再试。")
            self.recent.append(now)
            while len(self.results)>=32:
                prior_job=next(iter(self.results))
                self.results.pop(prior_job)
                self.metadata.pop(prior_job,None)
            job=secrets.token_hex(16)
            self.metadata[job]=dict(operation=public,submitted_at=int(time.time()),flow_id=flow or job)
            if parent:self.metadata[job]["after_job"]=parent
            if request:
                self.receipts[request]=(stamp,job)
                self.metadata[job]["request_id"]=request
            self.active=job
            self.active_kind=name
            self.controls=(threading.Event(),threading.Event())
            initial=dict(self.metadata[job],ok=True,job_id=job,state="checking",completed=False,
                         message="已提交核对，尚未执行。请查看 Mac 弹窗并用 task_status 查询结果。")
            self.results[job]=initial
            self.worker=threading.Thread(target=self.execute,args=(epoch,job,name,dict(args)),daemon=True)
            self.worker.start()
            return initial

    def execute(self,epoch,job,name,a):
        ops=None
        started=False
        err="操作未开始，目标未改动。"
        result=error('DENIED',err)
        state="rejected"
        def update(stage,display):
            with self.lock:
                if name in ('file_copy','project_build'):
                    self.metadata[job].update(total_files=display['files'],total_bytes=display['bytes'])
                self.results[job]=dict(ok=True,state=stage,job_id=job,completed=False,
                     files=display['files'],bytes=display['bytes'],data_only=display.get('data_only',False),include_data=a.get("include_data",False))
        try:
            with self.access(epoch) as (r,check):
                self.scope.session.inspect()
                if name in R.EXTRA:
                    if name in DESKTOP and not manage_home(r,self.home):raise Invalid()
                    vals=(a,)
                    cancel,pause=self.controls
                    def gate():
                        check()
                        if cancel.is_set():raise UserStop()
                        if pause.is_set():
                            with self.lock:self.results[job]['state']='paused'
                            self.emit('activity','任务已暂停，可在对话中要求继续或取消。')
                            while pause.is_set():
                                check()
                                if cancel.wait(.15):raise UserStop()
                            with self.lock:self.results[job]['state']='running'
                            if cancel.is_set():raise UserStop()
                            check()
                    last_emit=0
                    def progress(count,n,phase,checked=0):
                        nonlocal last_emit
                        total=display['bytes']
                        work=total*(2 if name=='file_copy' else 1)
                        pct=min(99,(count+checked)*100//max(1,work))
                        with self.lock:
                            self.results[job].update(processed_bytes=count,processed_files=n,phase=phase,percent=pct,bytes_read_back=checked)
                        now=time.monotonic()
                        if now-last_emit>=.8:
                            last_emit=now
                            state={'copying':'正在复制','verifying':'回读核验','verified':'副本核验通过','checking_files':'检查项目'}[phase]
                            self.emit('activity','%s · %d%% · 已完成 %d/%d 个文件'%(state,pct,n,display['files']))
                    if name=='file_copy':ops=(L.Copy if 'items' in a else F.Tree)(r,gate,progress)
                    elif name=='file_organize':ops=F.Organize(r,check)
                    elif name=='project_build':ops=L.Build(r,gate,progress)
                    elif name in ('desktop_open','web_open'):ops=D.Open(r,check,name)
                    elif name in ('window_inspect','window_act'):ops=D.Window(self,check,name,epoch,r)
                    else:raise Invalid()
                elif name in ("mac_uninstall","mac_quit","mac_force_quit","mac_install_assist"):
                    if not manage_home(r,self.home):
                        raise Invalid()
                    if name=="mac_install_assist":
                        vals=(a['source'],a['app_name'])
                        ops=InstallAssist(self.home,check)
                    else:
                        vals=(a['bundle_id'],a['scope'],a['expected_version'])
                    if name=="mac_uninstall":
                        ops=A.AppOps(self.home,check)
                        vals+=(a['include_data'],)
                    elif name=="mac_quit":
                        ops=A.QuitOps(self.home,check)
                    elif name=="mac_force_quit":
                        ops=A.ForceQuitOps(self.home,check)
                else:
                    ops=P.PurgeOps(r,check)
                    vals=(a['path'],a['expected_version'])
                display=ops.preview(*vals)
                check()
                if name in ("mac_quit","mac_force_quit") and display['instance']['state']=='closed':
                    result=ops.apply(*vals,display)
                    state='completed' if result.get('ok') else 'failed'
                    return
                update("awaiting_mac",display)
                self.emit('activity','请在 Mac 弹窗核对目标。取消或超时不会执行。')
                answer=prompt(name,display,a.get('include_data',False),check)
                if answer!='CONFIRMED':
                    state='cancelled'
                    msg={'CANCELLED':'已在 Mac 取消。','TIMEOUT':'本机确认超时。'}.get(answer,'无法显示本机确认框。')
                    result=error(answer,msg+'没有执行。')
                else:
                    check()
                    self.scope.session.inspect()
                    update("running",display)
                    started=True
                    result=ops.apply(*vals,display)
                    if name=='mac_uninstall':
                        result.update(data_only=display.get('data_only',False),include_data=a['include_data'])
                        if result.get('ok') and display.get('data_only'):
                            result['message']="只移除了所列思源本地数据。没有卸载任何应用包。"
                    state=('handed_off' if result.get('handoff') else 'completed') if result.get("ok") is True else ('partial' if result.get('partial') or result.get('code')=='PARTIAL' else 'failed')
        except UserStop:
            state="cancelled"
            result=error("CANCELLED","任务已停止，已核验的副本会保留。")
        except R.Refused as e:
            result=e.info
            if started:state="failed"
        except (A.AppError,P.PurgeError) as e:
            result=error("NOT_ALLOWED",str(e))
            # Both implementations return a partial result if any item
            # was removed. A rejected preview or version check touched none.
            if started: state="failed"
        except Invalid:
            result=error("NOT_AUTHORIZED","应用管理需要在 Mac 一键授权并允许主目录读写。")
        except (Cancelled,R.Expired):
            result=error("REVOKED","连接或授权已变化，操作停止。")
            state="interrupted"
        except Exception:
            result=error("CHECK_FAILED","核验未通过，请核对权限、版本及应用运行状态。")
        finally:
            if started and state not in ("completed","partial","failed","handed_off","cancelled"):
                state="interrupted"
                result=error("INTERRUPTED","任务中断，可能只完成一部分，请检查原位置。")
            if isinstance(ops,F.Organize) and state!="completed" and ops.done:
                result.update(moved=len(ops.done),undo_items=ops.done[::-1])
                state="partial"
            if isinstance(ops,F.Tree) and state!="completed":
                result.update(verified_files=len(ops.done),folders_created=ops.created,source_retained=True,
                              resume_hint="请先核对原目标和目录版本。只有原件和副本相符时方可用 resume=true 继续。")
                if ops.created or ops.done:state="partial"
            if isinstance(ops,L.Copy) and state!="completed":
                result.update(verified=ops.done,source_retained=True)
                if ops.done:state="partial"
            out=dict(result,state=state,job_id=job,completed=(state=='completed'),operation=R.PUBLIC_NAME.get(name,name))
            with self.lock:
                for prev in list(self.results):
                    if "_image" in self.results[prev]:self.results[prev]={k:v for k,v in self.results[prev].items() if k!="_image"}
                if name in ("file_copy","project_build"):
                    previous=self.results[job]
                    for k in ("processed_bytes","processed_files","phase","percent","bytes_read_back"):
                        if k in previous:out[k]=previous[k]
                    if state=="completed":out.update(percent=100,phase="completed")
                self.metadata[job]["finished_at"]=int(time.time())
                self.results[job]=out
                self.active=None
            if name=="file_copy" and state=="completed":
                self.emit("activity","复制完成 · 已回读核验 %d 个文件 · 保留原件"%len(ops.done))
            else:self.emit('activity',{"completed":("已核实目标应用退出。" if name in ("mac_quit","mac_force_quit") else "已按本机确认完成操作。"),"handed_off":"已交给系统，请在 Mac 核对结果。","cancelled":("已停止，请核对已完成项。" if started else "本机未确认，没有执行操作。")}.get(state,"管理任务未完成，请在对话中核对结果。"))
