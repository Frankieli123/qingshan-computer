"""Shared, account-scoped operations for QingShan's two native clients."""
import copy, json, os, re, signal, subprocess, sys, threading
from pathlib import Path

# The native apps load only their bundled copies. No plugin or relay discovery.
if __name__ == '__main__' and not getattr(sys, 'frozen', False):
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import qs_ali, qs_ssh, qs_tencent

PROVIDERS={'ali_core':qs_ali, 'tc_account':qs_tencent, 'ssh_workspace':qs_ssh}
INVALID='资源配置有误。请核对本机配置名、地域、工作区或官方 Core 地址。'
DENIED='该工具或目标不在本次授权范围内。请重新查询资源清单。'
CANCELLED='本机未确认或会话已结束，没有提交操作。'
ARG_ERROR='参数校验失败，请核对工具定义。'
UNSURE='没有收到可核对的结果。变更可能已提交，请先查询现状，勿重复操作。'
FIELD={'type','label','profile','region','instance','extra'}

def validate(r):
    if (not isinstance(r,dict) or set(r)!=FIELD or any(type(v) is not str for v in r.values())
        or r['type'] not in PROVIDERS or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,63}',r['profile'])
        or not re.fullmatch(r'[A-Za-z0-9_.\- \u4e00-\u9fff]{1,32}',r['label']) or r['label']!=r['label'].strip()
        or len(r['extra'])>512):
        raise ValueError(INVALID)
    t=r['type']
    item={k:r[k] for k in FIELD if k!='extra'}
    if t=='ssh_workspace':
        path=r['extra']
        if r['region'] or r['instance'] or not re.fullmatch(r'/(?:home/[A-Za-z0-9_.-]+|srv|data|opt)/[a-zA-Z0-9_-][A-Za-z0-9_./-]*',path) or any(not p or p.startswith('.') for p in path.split('/')[1:]):
            raise ValueError(INVALID)
        item.update(type='ssh',workspace=path,writable=True)
        if not qs_ssh.profile_info(item)['files']:raise ValueError(INVALID)
    else:
        if not re.fullmatch(r'[a-z][a-z0-9-]{1,39}',r['region']):
            raise ValueError(INVALID)
        if t=='ali_core':
            if not re.fullmatch(r'i-[a-z0-9]{1,48}',r['instance']):
                raise ValueError(INVALID)
            item.update(type='ali',endpoint=qs_ali.validate_endpoint(r['extra']))
        else:
            if r['instance'] or r['extra']:
                raise ValueError(INVALID)
            item['type']='tencent'
    return item

def review_required(t,name):
    if t=='ali_core':
        return name in qs_ali.SENSITIVE
    if t=='tc_account':
        return name in qs_tencent.WRITES
    return name=='fs_write'

def catalog(t):
    result=[]
    for src in PROVIDERS[t].tools():
        tool=copy.deepcopy(src)
        name=tool['name']
        spec=tool['inputSchema']
        spec['additionalProperties']=False
        if name!='list_profiles':
            key='target_id' if t=='ssh_workspace' else 'resource_id'
            spec.setdefault('properties',{})[key]={'type':'string','pattern':'^[a-f0-9]{32}$',
                'description':'本次 center-list 返回的资源 id'}
            spec.setdefault('required',[])
            if key not in spec['required']:
                spec['required'].append(key)
        write=review_required(t,name)
        tool['annotations']={'readOnlyHint':not write,'destructiveHint':write,'openWorldHint':True,'idempotentHint':not write}
        if write and '本机逐次确认' not in tool['description']:tool['description']='须在本机逐次确认。'+tool['description']
        result.append(tool)
    return result

def _check(spec,v):
    types={'string':str,'object':dict,'array':list,'boolean':bool,'integer':int,'number':(int,float)}
    k=spec.get('type')
    if isinstance(k,str) and k in types and (not isinstance(v,types[k]) or k in ('integer','number') and isinstance(v,bool)):
        raise ValueError(ARG_ERROR)
    if 'enum' in spec and v not in spec['enum']:
        raise ValueError(ARG_ERROR)
    if isinstance(v,dict):
        props=spec.get('properties',{})
        if set(spec.get('required',()))-set(v) or (spec.get('additionalProperties') is False and set(v)-set(props)):
            raise ValueError(ARG_ERROR)
        for key,val in v.items():
            if key in props:_check(props[key],val)
    if isinstance(v,str):
        if not spec.get('minLength',0)<=len(v)<=spec.get('maxLength',262144):
            raise ValueError(ARG_ERROR)
    if isinstance(v,list):
        if not spec.get('minItems',0)<=len(v)<=spec.get('maxItems',256):
            raise ValueError(ARG_ERROR)
        if isinstance(spec.get('items'),dict):
            for item in v:_check(spec['items'],item)
    if type(v) in (int,float) and not spec.get('minimum',-2**53)<=v<=spec.get('maximum',2**53):
        raise ValueError(ARG_ERROR)

def _binary(program):
    if program not in ('ssh','aliyun','tccli'):
        raise ValueError(DENIED)
    if os.name=='nt':
        if program=='ssh':
            candidates=[Path(os.environ['SystemRoot'])/'System32'/'OpenSSH'/'ssh.exe']
        else:
            vendor='Alibaba Cloud CLI' if program=='aliyun' else 'Tencent Cloud CLI'
            candidates=[Path(os.environ[key])/sub/(program+'.exe') for key in ('ProgramFiles','ProgramFiles(x86)','ProgramW6432') if os.environ.get(key) for sub in ('QingshanCLI',vendor,program)]
    else:
        dirs=['/usr/bin'] if program=='ssh' else ['/opt/homebrew/bin','/usr/local/bin','/usr/bin']
        candidates=[Path(d)/program for d in dirs]
    for p in candidates:
        if p.is_file() and os.access(p,os.X_OK):return p
    raise ValueError('未安装或找不到 '+program+'。请核对安装位置。')

def run(program,argv,stdin_bytes=b''):
    exe=_binary(program)
    if not isinstance(argv,list) or not all(isinstance(v,str) and '\0' not in v for v in argv):
        raise ValueError(ARG_ERROR)
    if os.name=='nt':
        allowed=('SystemRoot','USERPROFILE','LOCALAPPDATA','APPDATA','TEMP','TMP','HOMEDRIVE','HOMEPATH','PROGRAMDATA','ProgramFiles','ProgramFiles(x86)','ProgramW6432')
        env={k:os.environ[k] for k in allowed if os.environ.get(k)}
        env['PATH']=os.path.join(env['SystemRoot'],'System32')+';'+str(exe.parent)
    else:
        env={'HOME':str(Path.home()),'PATH':'/usr/bin:/bin:/opt/homebrew/bin:/usr/local/bin','LANG':'en_US.UTF-8'}
    try:
        f=subprocess.Popen([str(exe)]+argv,env=env,shell=False,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                           stderr=subprocess.DEVNULL,cwd=str(exe.parent),creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),
                           start_new_session=(os.name!='nt'))
        chunks=[]
        def pump():
            try:
                with f.stdout:
                    data=f.stdout.read(2*1024*1024+1)
                    if len(data)>2*1024*1024:f.kill()
                    else:chunks.append(data)
            except OSError:pass
        def feed():
            try:
                with f.stdin:f.stdin.write(stdin_bytes)
            except OSError:pass
        th=threading.Thread(target=pump,daemon=True)
        th.start()
        threading.Thread(target=feed,daemon=True).start()
        try:
            status=f.wait(timeout=40)
            th.join(2)
            if status!=0 or not chunks:raise ValueError(UNSURE)
            return chunks[0].decode('utf-8')
        finally:
            if f.poll() is None:
                if os.name=='nt':f.kill()
                else:
                    try:os.killpg(f.pid,signal.SIGKILL)
                    except ProcessLookupError:pass
                f.wait()
    except (subprocess.SubprocessError,OSError,UnicodeError):
        raise ValueError(UNSURE) from None

def invoke(r,name,args,receipt_dir,approved=False,runner=run):
    row=validate(r)
    t=r['type']
    spec=next((e['inputSchema'] for e in catalog(t) if e['name']==name),None)
    if not spec or name=='list_profiles':raise ValueError(DENIED)
    key='target_id' if t=='ssh_workspace' else 'resource_id'
    spec['properties'].pop(key,None)
    spec['required']=[x for x in spec.get('required',[]) if x!=key]
    if type(args) is not dict or len(json.dumps(args,ensure_ascii=False).encode())>300000:raise ValueError(ARG_ERROR)
    _check(spec,args)
    if review_required(t,name) and approved is not True:raise ValueError(CANCELLED)
    if t=='tc_account':row['_receipts']=str(receipt_dir)
    result=PROVIDERS[t].invoke(row,name,args,runner)
    if not isinstance(result,dict) or len(json.dumps(result,ensure_ascii=False).encode())>650000:
        raise ValueError(UNSURE)
    return result

def main():
    try:
        req=json.loads(sys.stdin.buffer.readline(900000))
        op=req['op']
        if op=='catalog':
            out={k:catalog(k) for k in PROVIDERS}
        elif op=='validate':
            for r in req['rows']:validate(r)
            out={'ok':True}
        elif op=='invoke':
            # The Windows host consumes handoff data over an anonymous local
            # pipe, without exposing this envelope to the MCP response path.
            def local_run(*a,**kw):return run(*a,**kw)
            handoff=[]
            if req['name']=='alibabacloud___getpresignedurl':local_run.deliver=handoff.append
            if req['name']=='alibabacloud___runiac':local_run.prior=req.get('prior')
            out=invoke(req['row'],req['name'],req['args'],req['receipts'],req.get('approved',False),local_run)
            if handoff:out={'local_handoff':handoff[0]}
        else:raise ValueError(DENIED)
    except (json.JSONDecodeError,UnicodeError):out={'ok':False,'error':UNSURE}
    except ValueError as exc:
        message=str(exc)
        out={'ok':False,'error':message if len(message)<200 and re.search('[\u4e00-\u9fff]',message) else UNSURE}
    except Exception:out={'ok':False,'error':UNSURE}
    sys.stdout.buffer.write(json.dumps(out,ensure_ascii=False,separators=(',',':')).encode('utf-8')+b'\n')
if __name__=='__main__':main()
