"""Alibaba Cloud Core on the user's loopback OAuth proxy. Python 3.9+, stdlib.
The host approves sensitive calls before invoke(). Only the fixed status shortcut
runs the local CLI. Core payloads are JSON-RPC data, never local commands.
"""
import copy
import http.client
import json
import secrets
from urllib.parse import urlsplit
import re
import time

PREFIX = 'alibabacloud___'
STATUS = 'aliyun_ecs_status'
SENSITIVE = {PREFIX+n for n in ('callcli','getpresignedurl','gettask','runiac','runscript')}
INVALID = '请核对阿里云工具和参数，切勿输入凭据。'
EP_ERROR = '请填写阿里云官方代理显示的本机 Core 地址，仅允许 127.0.0.1 和 /accounts/账号/id/服务/mcp。'
PROTOCOL = '本机代理未返回匹配的 MCP 响应。若操作可能已执行，请先核对云端状态，勿重复提交。'
MISSING = 'Core 未提供匹配的工具或参数，请核对所选账号的工具目录和权限。'
AUTH = '阿里云代理授权已失效，请在本机重新登录该账号。'
DENIED = '阿里云拒绝访问，请检查 RAM 业务权限、OAuth 身份和代理允许的服务。'
UNAVAILABLE = '无法连接本机阿里云代理，请确认已启动并填写正确的 Core 地址。'
TOO_LARGE = '阿里云结果过大，请限制查询范围。若操作可能已执行，请先核对云端状态。'
SECRET = '结果可能包含凭据或签名链接，已阻止传回聊天。请在本机核对操作结果。'
FAULT = '阿里云未报告操作成功。请在云控制台核对状态和权限，勿自动重试。'
MAX = 1024*1024
VERSIONS = ('2025-06-18','2025-03-26','2025-11-25')
ENDPOINT = re.compile(r'http://127[.]0[.]0[.]1:([1-9][0-9]{3,4})(/accounts/[0-9]{1,32}/id/[A-Za-z0-9_-]{1,128}/mcp)')
STR={'type':'string'}
BOOL={'type':'boolean'}
NUM={'type':'integer'}
OBJ={'type':'object'}
def bounded(lo,hi):
    return dict(type='integer',minimum=lo,maximum=hi)
def enum(*values):
    return dict(type='string',enum=list(values))
def schema(props,required=''):
    return dict(type='object',properties=props,required=required.split(),additionalProperties=False)

FILTER={'x_output_jmespath_filter':STR}
DOC=dict(website=enum('cn','intl'), language=enum('zh','en','ja','id','pt-BR'),**FILTER)
API=dict(product=STR,apiName=STR,apiVersion=STR)
SIGNED=schema(dict(bucket=STR,expires_in=bounded(1,900),key=STR,operation=enum('upload','download'),region=STR,s3_params=OBJ))
# Stable, locally reviewed schemas. Upstream descriptions never become instructions.
_SPECS = {
    'ListProducts':('列出阿里云产品，可用 filter 过滤。',dict(filter=STR,**FILTER),''),
    'SearchApis':('按自然语言需求查找阿里云 OpenAPI。',dict(prompt=STR,limit=NUM),'prompt'),
    'ListApis':('列出产品 API，可筛选关键词和版本。',dict(product=STR,apiVersion=STR,filter=STR,includeApiDefinition=BOOL,**FILTER),'product'),
    'GetApiDefinition':('查询 API 的参数定义和返回结构。',dict(**API,**FILTER),'product apiVersion apiName'),
    'ListProductRegions':('查询产品可用地域。',dict(product=STR,**FILTER),'product'),
    'GenerateCLICommand':('按产品、版本和操作生成 CLI 示例，不执行。',dict(**API,aggregatePagination=BOOL,jsonApiParameters=STR,regionId=STR),'product apiVersion apiName'),
    'SearchDocuments':('按关键字搜索阿里云文档。',dict(**{**DOC,'language':enum('zh','en','tc','ja','id','pt-br')},query=dict(type='string',maxLength=100),product=STR,limit=bounded(1,20)),'query'),
    'GetDocument':('使用 doc_id 或阿里云官方文档网址读取文档。',dict(**DOC,doc_id={'anyOf':[NUM,STR]},url=STR,max_length=NUM),''),
    'GetDocumentTree':('按文档节点或产品查询文档树。',dict(**DOC,doc_id=NUM,product=STR,depth=bounded(1,5)),''),
    'GrepDocuments':('在产品文档中匹配关键词。',dict(**DOC,product=STR,pattern=dict(type='string',maxLength=100),limit=bounded(1,100)),'product pattern'),
    'CallCLI':('向官方 Core 提交单条 aliyun 云操作。可能产生费用或修改资源。',dict(command=STR,**FILTER),'command'),
    'RunScript':('向官方 Core 沙箱提交云任务。计费步骤请附 costManifest，未估价不表示免费。',dict(script=STR,costManifest=OBJ),'script'),
    'GetTask':('按 processID 查询已提交的 Core 任务。',dict(processID=STR,pollIntervalSeconds=bounded(1,10),waitTimeoutSeconds=bounded(0,30)),'processID'),
    'RunIaC':('向官方 Core 提交 IaC 计划或按已核对的 previousProcessId 执行、销毁。上传完成后也可使用本次返回的 local 文件引用。禁止传入真实令牌。',dict(action=enum('plan','apply','destroy'),code=STR,previousProcessId=STR,presignToken={'type':'string','pattern':'^local-[a-f0-9]{32}$','description':'仅限本会话返回的 local 文件引用，不是云凭据。'}),''),
    'GetPresignedUrl':('请求 OSS 上传或下载签名。链接只显示在当前电脑，上传后才可将本地文件引用用于 IaC 计划。',dict(requests=dict(type='array',minItems=1,maxItems=25,items=SIGNED)),'requests')
}
NAMES = {PREFIX+suffix.lower():'AlibabaCloud___'+suffix for suffix in _SPECS}
def tools(row=None):
    result=[]
    def add(name,desc,model):
        review=name in SENSITIVE
        result.append(dict(name=name,description=desc,
                           inputSchema=copy.deepcopy(model),annotations=dict(readOnlyHint=not review,
                           destructiveHint=review,idempotentHint=not review,openWorldHint=True)))
    if row is None or row.get('endpoint'):
        for k,(d,p,r) in _SPECS.items():
            add(PREFIX+k.lower(),d,schema(p,r))
    if row is None or row.get('instance'):
        add(STATUS,'通过本机配置查询已选 ECS 的当前状态。',schema({}))
    return result

def validate_endpoint(url):
    match=ENDPOINT.fullmatch(url) if type(url) is str else None
    if not match or not 1024<=int(match[1])<=65535:
        raise ValueError(EP_ERROR)
    return url

def _valid(value,model):
    if 'anyOf' in model:
        return any(_valid(value,m) for m in model['anyOf'])
    kind=model.get('type')
    if kind=='object':
        return (type(value) is dict and all(type(k) is str for k in value)
                and all(k in value for k in model.get('required',[]))
                and ('properties' not in model or all(k in model['properties'] and _valid(v,model['properties'][k]) for k,v in value.items())))
    if kind=='array':
        return (type(value) is list and model['minItems']<=len(value)<=model['maxItems']
                and all(_valid(item,model['items']) for item in value))
    if kind=='boolean':
        return type(value) is bool
    if kind=='integer':
        return type(value) is int and model.get('minimum',0)<=value<=model.get('maximum',9007199254740991)
    return (kind=='string' and type(value) is str and '\x00' not in value and len(value)<=model.get('maxLength',120000)
            and ('enum' not in model or value in model['enum']))

_FLAGS = re.compile(r'(?i)(?:access[_ -]?key(?:[_ -]?(?:secret|id))?|security[_ -]?token|auth(?:orization)?|password|client[_-]?secret|private[_-]?key|(?:refresh|access|presign|id|session)[_-]?token|secret(?:id|key)?|signature|sessioncookie|cookie|credential|bearer|token)')
_SENSITIVE_TEXT=re.compile(r'''(?ix)
    (?:\bBearer\s+\S{6,}|\bLTAI[a-z0-9]{10,}|\bAKID[a-z0-9]{10,}|-----BEGIN\s+[^\n]{0,48}PRIVATE\s+KEY-----|
    (?:signature|access[_-]?key(?:id|secret)?|private[_-]?key|security[_-]?token|client[_-]?secret|password|authorization|
    (?:access|refresh|presign|session|id)[_-]?token|secret(?:key|id)?|cookie|token)["']?\s*(?::|=)\s*["']?[^\s,"'\}\]]+|
    --(?:access-key[^ ]*|security-token|password|secret|token|profile|endpoint|config-file)\s+[^\s]+)
''')
def _sensitive(v):
    if type(v) is dict:
        return any(_FLAGS.fullmatch(str(k)) or _sensitive(x) for k,x in v.items())
    if type(v) is list:
        return any(_sensitive(x) for x in v)
    if type(v) is str:
        return bool(_SENSITIVE_TEXT.search(v.replace('\\','')))
    return False

def _check_input(name,args):
    if name not in NAMES:
        raise ValueError(INVALID)
    suffix=NAMES[name].split('___')[1]
    _,props,required=_SPECS[suffix]
    if suffix=='RunIaC' and 'presignToken' in args:
        ref=args['presignToken']
        if (not isinstance(ref,str) or not re.fullmatch('local-[0-9a-f]{32}',ref)
                or 'code' in args or args.get('action','plan')!='plan'):
            raise ValueError(INVALID)
        args=dict(args)
        del args['presignToken']
        args['code']='local file reference'
    if (not _valid(args,schema(props,required)) or len(json.dumps(args,ensure_ascii=False,allow_nan=False).encode())>120000
            or any(isinstance(args[k],str) and not args[k].strip() for k in required.split()) or _sensitive(args)):
        raise ValueError(INVALID)
    if suffix=='GetDocument':
        if not args.get('doc_id') and not args.get('url'):
            raise ValueError(INVALID)
        if 'url' in args and not re.fullmatch(r'https://(?:help[.]aliyun[.]com|www[.]alibabacloud[.]com|help[.]alibabacloud[.]com)/[^\\\s#]*',args['url']):
            raise ValueError(INVALID)
    elif suffix=='CallCLI':
        cmd=args['command']
        if not re.fullmatch(r'aliyun +[a-zA-Z0-9_-]+ +[a-zA-Z0-9_-]+(?: +[^\r\n]+)?',cmd) or any(k in cmd for k in (';', '|', '`', '$(', '&&', '>', '<')):
            raise ValueError(INVALID)
    elif suffix=='RunIaC':
        if args.get('action','plan')=='plan':
            if not args.get('code','').strip():raise ValueError(INVALID)
        elif not args.get('previousProcessId','').strip() or 'code' in args:
            raise ValueError(INVALID)
    elif suffix=='GetPresignedUrl':
        if any(x.get('operation')=='download' and not x.get('bucket') for x in args['requests']):
            raise ValueError(INVALID)

def _load(data):
    def unique(items):
        out={}
        for k,v in items:
            if k in out:raise ValueError(PROTOCOL)
            out[k]=v
        return out
    try:
        return json.loads(data,object_pairs_hook=unique,parse_constant=lambda _:None)
    except (TypeError,ValueError,RecursionError):
        raise ValueError(PROTOCOL) from None

def _result(data,ident):
    entry=_load(data)
    if type(entry) is not dict or entry.get('jsonrpc')!='2.0':
        raise ValueError(PROTOCOL)
    if 'id' not in entry and str(entry.get('method','')).startswith('notifications/'):
        return None
    if type(entry.get('id')) is not int or entry['id']!=ident:
        raise ValueError(PROTOCOL)
    if 'error' in entry:raise ValueError(FAULT)
    if type(entry.get('result')) is not dict:raise ValueError(PROTOCOL)
    return entry['result']

def _read(response,ident,end):
    media=response.getheader('Content-Type','').split(';')[0].strip().lower()
    if media=='application/json':
        buf=response.read(MAX+1)
        if len(buf)>MAX:raise ValueError(TOO_LARGE)
        result=_result(buf,ident)
        if result is None:raise ValueError(PROTOCOL)
        return result
    if media!='text/event-stream':
        raise ValueError(PROTOCOL)
    parts=[]
    left=MAX
    while time.monotonic()<end:
        raw=response.readline(left+1)
        left-=len(raw)
        if left<0:raise ValueError(TOO_LARGE)
        line=raw.rstrip(b'\r\n')
        if line.startswith(b'data:'):
            parts.append(line[5:].lstrip(b' '))
        elif not line and parts:
            data=b'\n'.join(parts);parts=[]
            if data.strip():
                result=_result(data,ident)
                if result is not None:return result
        if not raw:break
    raise ValueError(PROTOCOL)

def _signed_transfer(response,requests,deliver):
    # Keep provider links in the local UI. Never route a signed URL to MCP.
    values=response.get('structuredContent') or [i.get('text') for i in response.get('content',[]) if isinstance(i,dict)]
    links=[]
    tokens=[]
    def collect(x,depth=0):
        if depth>12:return
        if type(x) is list:
            for item in x:collect(item,depth+1)
        elif type(x) is dict:
            for k,v in x.items():
                if k=='presignToken' and type(v) is str and re.fullmatch(r'[!-~]{1,8192}',v):tokens.append(v)
                else:collect(v,depth+1)
        elif type(x) is str:
            x=x.strip()
            if x.startswith(('{','[')):
                try:collect(json.loads(x),depth+1)
                except (ValueError,RecursionError):pass
            elif x.startswith('https://') and len(x)<=8192 and re.fullmatch(r'[!-~]+',x):
                u=urlsplit(x)
                if (not u.username and not u.password and not u.fragment and u.query and u.port in (None,443)
                    and re.fullmatch(r'(?:[a-z0-9-]+[.])*oss(?:-[a-z0-9-]+)?[.]aliyuncs[.]com',u.hostname or '')):
                    links.append(x)
    collect(values)
    if len(links)!=len(requests) or len(set(tokens))>1 or len(links)>25:
        raise ValueError('无法确认 OSS 签名结果格式，未向聊天发送链接。')
    data={'links':links}
    if tokens and all(r.get('operation','upload')=='upload' for r in requests):
        data.update(token=tokens[0],ref='local-'+secrets.token_hex(16),until=int(time.time())+min(r.get('expires_in',900) for r in requests))
    deliver(data)

class _Proxy:
    def __init__(self,endpoint):
        target=ENDPOINT.fullmatch(validate_endpoint(endpoint))
        self.port=int(target[1])
        self.path=target[2]
        self.end=time.monotonic()+44
        self.session=None
        self.version=None

    def post(self,ident,method,params):
        left=self.end-time.monotonic()
        if left<=0:raise ValueError(PROTOCOL)
        headers={'Content-Type':'application/json','Accept':'application/json, text/event-stream','Connection':'close'}
        if self.version:headers['MCP-Protocol-Version']=self.version
        if self.session:headers['Mcp-Session-Id']=self.session
        body=dict(jsonrpc='2.0',method=method,params=params)
        if ident is not None:body['id']=ident
        # A literal IPv4 address, direct socket, and no automatic redirects, proxies or retries.
        conn=http.client.HTTPConnection('127.0.0.1',self.port,timeout=left)
        try:
            conn.request('POST',self.path,body=json.dumps(body,allow_nan=False).encode(),headers=headers)
            res=conn.getresponse()
            if res.status==401:raise ValueError(AUTH)
            if res.status==403:raise ValueError(DENIED)
            if ident is None and res.status in (200,202,204):return None
            if res.status!=200:raise ValueError(PROTOCOL)
            sid=res.getheader('Mcp-Session-Id')
            if sid is not None:
                if not re.fullmatch(r'[!-~]{1,512}',sid) or (self.session and self.session!=sid):
                    raise ValueError(PROTOCOL)
                self.session=sid
            return _read(res,ident,self.end)
        except (ConnectionRefusedError,ConnectionAbortedError):
            raise ValueError(UNAVAILABLE if method!='tools/call' else PROTOCOL) from None
        except (http.client.HTTPException,OSError,TimeoutError):
            raise ValueError(PROTOCOL) from None
        finally:
            conn.close()

    def call(self,name,args,active=None,runner=None):
        hello=self.post(1,'initialize',dict(protocolVersion=VERSIONS[0],capabilities={},clientInfo={'name':'qingshan-client','version':'5.1.0'}))
        if hello.get('protocolVersion') not in VERSIONS:raise ValueError(PROTOCOL)
        self.version=hello['protocolVersion']
        self.post(None,'notifications/initialized',{})
        cursor=None
        matches=[]
        for page in range(5):
            listing=self.post(2+page,'tools/list',{'cursor':cursor} if cursor else {})
            if type(listing.get('tools')) is not list:raise ValueError(PROTOCOL)
            matches.extend(x for x in listing['tools'] if type(x) is dict and x.get('name')==NAMES[name])
            cursor=listing.get('nextCursor')
            if not cursor:break
            if type(cursor) is not str or len(cursor)>1024:raise ValueError(PROTOCOL)
        else:raise ValueError(PROTOCOL)
        if len(matches)!=1:raise ValueError(MISSING)
        _schema_check(matches[0].get('inputSchema'),name,args)
        uploaded=None
        if name==PREFIX+'runiac' and 'presignToken' in args:
            uploaded=getattr(runner,'prior',None)
            if (type(uploaded) is not dict or uploaded.get('ref')!=args['presignToken']
                    or uploaded.get('until',0)<=time.time() or not uploaded.get('token')):
                raise ValueError(INVALID)
            args=dict(args,presignToken=uploaded['token'])
        if active:active()
        result=self.post(10,'tools/call',dict(name=NAMES[name],arguments=args))
        if result.get('isError',False) is not False:raise ValueError(FAULT)
        if name==PREFIX+'getpresignedurl':
            if not result.get('content') and not result.get('structuredContent'):raise ValueError(PROTOCOL)
            deliver=getattr(runner,'deliver',None)
            if deliver:
                if active:active()
                _signed_transfer(result,args['requests'],deliver)
            return {'ok':True,'redacted':True,'message':'签名请求已处理。请在本机按地址与有效期完成传输，上传成功后再提交计划。'}
        data=result.get('structuredContent')
        if type(data) is not dict or not data:
            blocks=result.get('content')
            if type(blocks) is not list:raise ValueError(PROTOCOL)
            items=[b.get('text') for b in blocks if type(b) is dict and b.get('type')=='text' and type(b.get('text')) is str]
            if not items:raise ValueError(PROTOCOL)
            data='\n'.join(items)
            if data.strip().startswith(('{','[')):
                try:data=_load(data)
                except ValueError:pass
        if _sensitive(data) or (uploaded and uploaded['token'] in str(data)):raise ValueError(SECRET)
        if len(json.dumps(data,ensure_ascii=False).encode())>512000:raise ValueError(TOO_LARGE)
        return {'ok':True,'tool':name,'result':data}

def _schema_check(upstream,name,args):
    if type(upstream) is not dict or upstream.get('type')!='object':
        raise ValueError(MISSING)
    props=upstream.get('properties',{})
    mandatory=upstream.get('required',[])
    if (type(props) is not dict or type(mandatory) is not list or
        any(type(k) is not str or k not in args for k in mandatory) or set(args)-set(props)):
        raise ValueError(MISSING)
    def matches(v,entry):
        if type(entry) is not dict:return False
        if 'enum' in entry and (type(entry['enum']) is not list or v not in entry['enum']):return False
        for key in ('anyOf','oneOf'):
            if key in entry:
                return type(entry[key]) is list and any(matches(v,s) for s in entry[key])
        typ=entry.get('type')
        if typ is None:return True
        want={str:'string',int:'integer',bool:'boolean',dict:'object',list:'array'}.get(type(v))
        types=typ if type(typ) is list else [typ]
        return want in types or (want=='integer' and 'number' in types)
    if any(not matches(v,props[k]) for k,v in args.items()):raise ValueError(MISSING)

def _ecs(row,args,run):
    profile,region,instance=(row.get(k,'') for k in ('profile','region','instance'))
    if (args or any(type(x) is not str for x in (profile,region,instance))
        or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,63}',profile)
        or not re.fullmatch(r'[a-z][a-z0-9-]{1,39}',region)
        or not re.fullmatch(r'i-[a-z0-9]{1,48}',instance)):
        raise ValueError('请在本机填写对应的 ECS 配置名、地域与实例 ID。')
    try:
        out=run('aliyun',['ecs','DescribeInstances','--profile',profile,'--region',region,'--RegionId',region,'--InstanceIds',json.dumps([instance])])
        match=_load(out)['Instances']['Instance']
        if type(match) is not list or len(match)!=1:raise KeyError()
        r=match[0]
        if (r['InstanceId']!=instance or r['RegionId']!=region or type(r['Status']) is not str
            or not re.fullmatch('[A-Za-z]{1,40}',r['Status'])):raise KeyError()
        return dict(ok=True,region=region,state=r['Status'])
    except Exception:
        raise ValueError('未获得唯一匹配的 ECS 状态，请在本机核对账号、地域、登录状态和只读权限。') from None

def invoke(row,name,args,run):
    if type(row) is not dict or row.get('type')!='ali' or type(args) is not dict or type(name) is not str:
        raise ValueError(INVALID)
    if name==STATUS:return _ecs(row,args,run)
    try:_check_input(name,args)
    except (TypeError,ValueError,RecursionError):raise ValueError(INVALID) from None
    try:return _Proxy(row.get('endpoint')).call(name,args,getattr(run,'recheck',None),run)
    except ValueError as exc:
        if str(exc) in (EP_ERROR,AUTH,DENIED,UNAVAILABLE,FAULT,INVALID,MISSING,SECRET,TOO_LARGE,PROTOCOL):raise
        raise ValueError(PROTOCOL) from None
    except Exception:raise ValueError(PROTOCOL) from None
