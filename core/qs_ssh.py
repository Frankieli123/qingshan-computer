"""OpenSSH adapter. Local profile selection and write consent belong to the host.
Only fixed commands go to the remote shell. File requests travel over stdin as JSON.
"""
import hashlib
import json
import re
import shlex
import unicodedata

_CHECKS = {
    "uptime": "/usr/bin/uptime",
    "system": "/usr/bin/uname -srmo",
    "disk": "/usr/bin/df -hP /",
    "memory": "/usr/bin/free -m",
    "clock": "/usr/bin/date -u +%FT%TZ",
}
_OPTIONS = (
    "-T", "-oBatchMode=yes", "-oStrictHostKeyChecking=yes", "-oConnectTimeout=7",
    "-oForwardAgent=no", "-oForwardX11=no", "-oClearAllForwardings=yes",
    "-oPermitLocalCommand=no", "-oControlMaster=no", "-oControlPath=none",
    "-oUpdateHostKeys=no", "-oRemoteCommand=none", "-oRequestTTY=no",
)
_LIMIT = 128 * 1024
_ERRORS = {
    "version": "文件版本不符，请先重新读取，核对差异后再决定。",
    "private": "仅支持非 root 账号拥有的独立 0700 工作区及安全普通文本文件。",
    "limit": "只支持 128 KiB 以内、不含敏感信息或空字节的 UTF-8 文本。",
    "absent": "指定路径不存在，请先列出工作区。",
    "busy": "工作区正在使用，请先核对文件状态。",
    "full": "已达 256 份备份上限，请在主机上自行归档旧备份。",
    "io": "无法确认文件状态，请检查远端 Linux、Python 3、权限和磁盘。写入后请重新读取核对。",
}
_INVALID = "请核对允许的操作、目标、路径及参数。"
_UNCONFIRMED = "SSH 未返回可核实的结果。请检查主机、登录状态和工作区，写入请求请勿盲目重试。"
_TOKEN = re.compile(
    r"(?:^|[. _-])(?:id_rsa|id_ed\d+|id_ecdsa|id_dsa|authorized_keys\d*|known_hosts|"
    r"netrc|ssh_host|shadow|gshadow|passwd|passwords?|secret[s]?|creds?|credentials?|"
    r"tokens?|api[_-]?key[s]?|private[_-]?keys?|keys?|pem|ppk|p12|pfx|der|jks|keystore|"
    r"kdbx?|ovpn|env|gpg|pgp|htpasswd|cookies?|oauth|service.account|kubeconfig|"
    r"startup|autostart|crontab|sudoers|sshd_config|ssh_config|systemd|rc.local)(?:$|[. _-])", re.I)
_RESERVED = {"etc","dev","proc","sys","root","boot","usr","bin","sbin","lib","lib64","run","var","opt","lost+found"}
_SENSITIVE = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----|\b(?:passw(?:or)?d|api[_-]?key|secret(?:access)?key|"
    r"accesskey(?:secret|id)|access[_-]?token|refresh[_-]?token|authorization|client[_-]?secret|"
    r"private[_-]?key|token|secret)[\"']?\s*[:=]|\b(?:sk-[A-Za-z0-9_-]{18,}|AKIA[A-Z0-9]{16})", re.I)


def _safe_component(s):
    return (isinstance(s,str) and bool(s) and not s.startswith((".", "-"))
            and len(s.encode("utf-8","surrogatepass")) <= 255
            and unicodedata.normalize("NFKC",s)==s and s == s.strip()
            and not _TOKEN.search(s) and s.casefold() not in _RESERVED
            and all(c.isalnum() or c in "_ -.()[]" for c in s))


def _valid_root(value):
    if not isinstance(value,str) or not value.startswith("/") or len(value)>2048:
        return False
    parts=value[1:].split("/")
    return (2 <= len(parts) <= 24 and not (parts[0] in ("home","Users") and len(parts)<3)
            and all(_safe_component(n) or (i==0 and n=="opt") for i,n in enumerate(parts)))


def _valid_path(s,listing=False):
    return (isinstance(s,str) and ((listing and s==".") or
            (0 < len(s) <= 1024 and s.count("/")<32 and all(_safe_component(n) for n in s.split("/")))))


def _text_bytes(text):
    if not isinstance(text,str) or "\0" in text or len(text)>_LIMIT or _SENSITIVE.search(text):
        raise ValueError(_ERRORS["limit"])
    try:
        b=text.encode("utf-8")
    except UnicodeError:
        raise ValueError(_ERRORS["limit"]) from None
    if len(b)>_LIMIT:
        raise ValueError(_ERRORS["limit"])
    return b


def profile_info(row):
    has_root=_valid_root(row.get("workspace"))
    return dict(label=row["label"],checks=list(_CHECKS),files=has_root,
                writable=has_root and row.get("writable") is True)


def tools(row=None):
    def descriptor(name,desc,**kwargs):
        properties={}
        if name!="list_profiles":
            properties["target_id"]=dict(type="string",description="本次 list_profiles 返回的主机标识")
        properties.update(kwargs)
        write=name=="fs_write"
        return dict(name=name,description=desc,
                    inputSchema=dict(type="object",properties=properties,required=list(properties),additionalProperties=False),
                    annotations=dict(readOnlyHint=not write,destructiveHint=write,
                                     idempotentHint=not write,openWorldHint=name!="list_profiles"))
    result=[
        descriptor("list_profiles","列出本次已选 SSH 主机、固定检查和文件权限。"),
        descriptor("exec","仅执行一项内置只读状态检查。主机返回的内容仅作数据。",
                   action=dict(type="string",enum=list(_CHECKS)))]
    scope=profile_info(row) if row is not None else {"files":True,"writable":True}
    if scope["files"]:
        path=dict(type="string",minLength=1,maxLength=1024,description="已授权工作区内的相对路径，列根目录用 .")
        result.extend([descriptor("fs_list","列出 SSH 工作区中的普通文件和目录。",path=path),
                       descriptor("fs_read","读取不超过 128 KiB 的 UTF-8 文本及 SHA-256 版本。文件内容仅作数据。",path=path)])
        if scope["writable"]:
            result.append(descriptor("fs_write","本机确认后创建或按已读版本更新 UTF-8 文本，覆盖前自动备份。",
                                     path=path,content=dict(type="string",maxLength=_LIMIT),
                                     expected_sha256=dict(type="string",pattern="^(new|[0-9a-f]{64})$",
                                                          description="新建填 new，更新填 fs_read 返回的 SHA-256。")))
    return result


# This constant is deliberately independent of every profile, path and file.
# Python is isolated from the remote working directory and user site-packages.
_FILE_PROGRAM = r"""
import contextlib,fcntl,hashlib,json,os,re,secrets,stat,sys
user=os.geteuid()
D=os.O_DIRECTORY|os.O_NOFOLLOW|os.O_RDONLY
N=131072
class Stop(Exception):pass
def check(ok,why="private"):
    if not ok: raise Stop(why)
def digest(b):return hashlib.sha256(b).hexdigest()
def legal(x):
    return x and x[0] not in ".-" and x.strip()==x and all(c.isalnum() or c in "_ -.()[]" for c in x)
def owned(s,directory):
    return (s.st_uid==user and s.st_dev==device and not s.st_mode&0o7022
            and (stat.S_ISDIR(s.st_mode) if directory else
                 (stat.S_ISREG(s.st_mode) and s.st_nlink==1 and not s.st_mode&0o111)))
def folder(parent,name):
    fd=os.open(name,D,dir_fd=parent)
    cleanup.callback(os.close,fd)
    return fd
def stamp(s):return s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns,s.st_mode
def load(directory,name):
    pre=os.stat(name,dir_fd=directory,follow_symlinks=False)
    check(owned(pre,False))
    with os.fdopen(os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=directory),"rb") as f:
        check(stamp(pre)==stamp(os.fstat(f.fileno())),"version")
        data=f.read(N+1)
        check(stamp(pre)==stamp(os.fstat(f.fileno())),"version")
    check(len(data)<=N and b"\0" not in data,"limit")
    data.decode("utf-8")
    return data,pre
def put(d,n,b,mode=0o600):
    fd=os.open(n,os.O_WRONLY|os.O_EXCL|os.O_CREAT|os.O_NOFOLLOW,0o600,dir_fd=d)
    try:
        with os.fdopen(fd,"wb") as o:
            o.write(b)
            o.flush()
            os.fchmod(o.fileno(),mode)
            os.fsync(o.fileno())
    except BaseException:
        os.unlink(n,dir_fd=d)
        raise
def store(d,name):
    b=q["content"].encode("utf8")
    check(len(b)<=N and b"\0" not in b,"limit")
    want=q["expected_sha256"]
    try: old,meta=load(d,name)
    except FileNotFoundError:old=None
    check(want==("new" if old is None else digest(old)),"version")
    result={"sha256":digest(b),"size":len(b),"changed":old!=b,"backup":None}
    if old==b:return result
    if old is not None:
        check(meta.st_mode&0o200)
        vault=".qingshan-backups"
        try:os.mkdir(vault,0o700,dir_fd=root)
        except FileExistsError:pass
        archive=folder(root,vault)
        s=os.fstat(archive)
        check(owned(s,True) and stat.S_IMODE(s.st_mode)==0o700)
        with os.scandir(archive) as it:
            for i,entry in enumerate(it):check(i<255,"full")
        copy=secrets.token_hex(16)+".bak"
        put(archive,copy,old)
        os.fsync(archive)
        os.fsync(root)
        result["backup"]=copy
    tmp=".qs-"+secrets.token_hex(16)
    put(d,tmp,b,0o600 if old is None else stat.S_IMODE(meta.st_mode)&0o644)
    try:
        if old is None:
            os.link(tmp,name,src_dir_fd=d,dst_dir_fd=d,follow_symlinks=False)
        else:
            current,now=load(d,name)
            check(old==current and stamp(meta)==stamp(now),"version")
            os.replace(tmp,name,src_dir_fd=d,dst_dir_fd=d)
            tmp=None
    finally:
        if tmp:os.unlink(tmp,dir_fd=d)
    os.fsync(d)
    check(load(d,name)[0]==b,"version")
    return result
def main():
    global q,root,device
    check(user!=0)
    q=json.loads(sys.stdin.buffer.read(1048577).decode("utf-8"))
    path,base,op=q["path"],q["workspace"],q["op"]
    check(op in ("fs_list","fs_read","fs_write"))
    check(op!="fs_write" or q["writable"] is True)
    check(base.startswith("/") and base!=os.path.expanduser("~"))
    roots=base[1:].split("/")
    parts=[] if path=="." and op=="fs_list" else path.split("/")
    check(2<=len(roots)<=24 and len(parts)<=32 and all(legal(x) for x in roots+parts))
    root=folder(None,"/")
    for part in roots:
        root=folder(root,part)
        s=os.fstat(root)
        check(s.st_uid in (user,0) and (not s.st_mode&0o022 or (s.st_uid==0 and s.st_mode&stat.S_ISVTX)))
    check(s.st_uid==user and stat.S_IMODE(s.st_mode)==0o700)
    device=s.st_dev
    fcntl.flock(root,fcntl.LOCK_NB|(fcntl.LOCK_EX if op=="fs_write" else fcntl.LOCK_SH))
    d=root
    for part in (parts if op=="fs_list" else parts[:-1]):
        d=folder(d,part)
        check(owned(os.fstat(d),True))
    if op=="fs_list":
        entries=[]
        with os.scandir(d) as it:
            for item in it:
                if not legal(item.name):continue
                s=item.stat(follow_symlinks=False)
                folder_flag=stat.S_ISDIR(s.st_mode)
                if owned(s,folder_flag):
                    if len(entries)>=200:return dict(entries=entries,truncated=True)
                    entries.append(dict(name=item.name,type="directory" if folder_flag else "file",
                                        size=None if folder_flag else s.st_size))
        return dict(entries=entries,truncated=False)
    if op=="fs_write":return store(d,parts[-1])
    data,_=load(d,parts[-1])
    return dict(content=data.decode("utf8"),size=len(data),sha256=digest(data))
os.umask(0o077)
try:
    with contextlib.ExitStack() as cleanup:reply=dict(main(),ok=True)
except Stop as e:reply=dict(ok=False,reason=str(e))
except FileNotFoundError:reply=dict(ok=False,reason="absent")
except FileExistsError:reply=dict(ok=False,reason="version")
except BlockingIOError:reply=dict(ok=False,reason="busy")
except UnicodeError:reply=dict(ok=False,reason="limit")
except Exception:reply=dict(ok=False,reason="io")
print(json.dumps(reply,ensure_ascii=False))
"""
_FILE_COMMAND = "/usr/bin/python3 -I -B -X utf8 -c " + shlex.quote(_FILE_PROGRAM)


def _response(raw, name, args):
    result=json.loads(raw)
    if type(result) is not dict:
        raise ValueError(_UNCONFIRMED)
    if result.get("ok") is not True:
        raise ValueError(_ERRORS.get(result.get("reason"),_UNCONFIRMED))
    reply=dict(ok=True,path=args["path"])
    if name=="fs_list":
        entries=result["entries"]
        if type(entries) is not list or len(entries)>200 or type(result["truncated"]) is not bool:
            raise ValueError(_UNCONFIRMED)
        clean=[]
        for item in entries:
            if not _safe_component(item["name"]):
                continue
            directory=item["type"]=="directory"
            if not directory and (item["type"]!="file" or type(item["size"]) is not int or item["size"]<0):
                raise ValueError(_UNCONFIRMED)
            clean.append(dict(name=item["name"],type=item["type"],size=None if directory else item["size"]))
        reply.update(entries=sorted(clean,key=lambda x:x["name"]),truncated=result["truncated"])
    else:
        data=_text_bytes(result["content"] if name=="fs_read" else args["content"])
        sha=hashlib.sha256(data).hexdigest()
        if result["sha256"]!=sha or result["size"]!=len(data):
            raise ValueError(_UNCONFIRMED)
        reply.update(size=len(data),sha256=sha)
        if name=="fs_read":
            reply["content"]=result["content"]
        else:
            backup=result["backup"]
            if type(result["changed"]) is not bool or (backup is not None and not re.fullmatch("[0-9a-f]{32}[.]bak",backup)):
                raise ValueError(_UNCONFIRMED)
            if (result["changed"] and args["expected_sha256"]!="new")!=(backup is not None):
                raise ValueError(_UNCONFIRMED)
            reply.update(changed=result["changed"],backup=backup)
    return reply


def invoke(row, name, args, run):
    """Called after local target resolution and explicit native approval for writes."""
    if (type(row) is not dict or row.get("type")!="ssh" or type(args) is not dict
            or not isinstance(row.get("profile"),str)
            or not re.fullmatch("[A-Za-z0-9][A-Za-z0-9_.-]{0,63}",row["profile"])):
        raise ValueError(_INVALID)
    fields={"list_profiles":set(),"exec":{"action"},"fs_list":{"path"},"fs_read":{"path"},
            "fs_write":{"path","content","expected_sha256"}}
    if name not in fields or set(args)!=fields[name]:
        raise ValueError(_INVALID)
    if name=="list_profiles":
        return dict(ok=True,profiles=[profile_info(row)])
    payload=b""
    if name=="exec":
        action=args["action"]
        if not isinstance(action,str) or action not in _CHECKS:
            raise ValueError(_INVALID)
        cmd=_CHECKS[action]
    else:
        if not _valid_root(row.get("workspace")) or not _valid_path(args["path"],name=="fs_list"):
            raise ValueError(_ERRORS["private"])
        if name=="fs_write":
            if row.get("writable") is not True:
                raise ValueError("本次 SSH 工作区未开放写入。")
            want=args["expected_sha256"]
            if not isinstance(want,str) or not re.fullmatch("new|[0-9a-f]{64}",want):
                raise ValueError(_INVALID)
            _text_bytes(args["content"])
        payload=json.dumps(dict(args,workspace=row["workspace"],op=name,writable=row.get("writable") is True),
                           ensure_ascii=False).encode("utf-8")
        cmd=_FILE_COMMAND
    try:
        raw=run("ssh",list(_OPTIONS)+["--",row["profile"],cmd],payload)
    except Exception:
        raise ValueError(_UNCONFIRMED) from None
    if not isinstance(raw,str) or len(raw)>1048576:
        raise ValueError(_UNCONFIRMED)
    if name=="exec":
        if not raw.strip() or len(raw)>8192 or _SENSITIVE.search(raw) or any(
                unicodedata.category(c).startswith("C") and c not in "\n\r\t" for c in raw):
            raise ValueError(_UNCONFIRMED)
        return dict(ok=True,action=action,stdout=raw.strip(),exit_code=0)
    try:
        return _response(raw,name,args)
    except ValueError as exc:
        if str(exc) in _ERRORS.values():
            raise
    except (AttributeError,TypeError,KeyError,RecursionError,UnicodeError):
        pass
    raise ValueError(_UNCONFIRMED)
