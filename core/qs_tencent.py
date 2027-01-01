"""Tencent Cloud operations for a user-approved account. Python 3.9+, no shell.

The native host must review the exact request before invoking any WRITES.
Only local profiles can be selected. No cloud credentials or arguments
are stored in the short-lived change receipts.
"""
import datetime
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import stat
import time
from urllib.parse import urlsplit

VERSIONS = {"cdn":"2018-06-06","cvm":"2017-03-12","dnspod":"2021-03-23","teo":"2022-09-01","lighthouse":"2020-03-24","cdb":"2017-03-20","makers":"2026-11-13","postgres":"2017-03-12","ssl":"2019-12-05","local":""}
# service, action, local review required, fields (? denotes optional).
SPEC = {
    'cdn_domains': ('cdn', 'DescribeDomains', False, 'limit? offset?'),
    'cdn_purge_status': ('cdn', 'DescribePurgeTasks', False, 'limit? offset? taskId'),
    'cdn_purge_urls': ('cdn', 'PurgeUrlsCache', True, 'urls'),
    'cvm_instances': ('cvm', 'DescribeInstances', False, 'limit? offset? region?'),
    'cvm_reboot': ('cvm', 'RebootInstances', True, 'instanceId region'),
    'cvm_start': ('cvm', 'StartInstances', True, 'instanceId region'),
    'dnspod_change_value': ('dnspod', 'ModifyRecord', True, 'domain expectedValue host recordId type value'),
    'dnspod_create_record': ('dnspod', 'CreateRecord', True, 'domain host ttl? type value'),
    'dnspod_delete_record': ('dnspod', 'DeleteRecord', True, 'domain expectedValue host recordId type'),
    'dnspod_domains': ('dnspod', 'DescribeDomainList', False, 'keyword? limit? offset?'),
    'dnspod_records': ('dnspod', 'DescribeRecordList', False, 'domain host? limit? offset? type?'),
    'edgeone_acceleration_domains': ('teo', 'DescribeAccelerationDomains', False, 'domain? limit? offset? zoneId'),
    'edgeone_change_value': ('teo', 'ModifyDnsRecords', True, 'domain expectedValue host recordId type value zoneId'),
    'edgeone_create_record': ('teo', 'CreateDnsRecord', True, 'domain host ttl? type value zoneId'),
    'edgeone_delete_record': ('teo', 'DeleteDnsRecords', True, 'domain expectedValue host recordId type zoneId'),
    'edgeone_dns_zones': ('teo', 'DescribeZones', False, 'domain? limit? offset?'),
    'edgeone_records': ('teo', 'DescribeDnsRecords', False, 'domain host? limit? offset? type? zoneId'),
    'edgeone_zones': ('teo', 'DescribeZones', False, 'domain? limit? offset? type? zoneId?'),
    'lighthouse_instances': ('lighthouse', 'DescribeInstances', False, 'limit? offset? region?'),
    'lighthouse_reboot': ('lighthouse', 'RebootInstances', True, 'instanceId region'),
    'lighthouse_start': ('lighthouse', 'StartInstances', True, 'instanceId region'),
    'mysql_backups': ('cdb', 'DescribeBackups', False, 'from? instanceId limit? offset? region? to?'),
    'mysql_instances': ('cdb', 'DescribeDBInstances', False, 'limit? offset? region?'),
    'mysql_rename_instance': ('cdb', 'ModifyDBInstanceName', True, 'expectedName instanceId newName region'),
    'pages_bind_domain': ('makers', 'CreateZoneCustomDomain', True, 'domain environment projectId zoneId'),
    'pages_deploy_git': ('makers', 'CreateDeployment', True, 'branch commitHash? environment projectId sourceRevision zoneId'),
    'pages_deployments': ('makers', 'DescribeDeployments', False, 'limit? offset? projectId zoneId'),
    'pages_domains': ('makers', 'DescribeZoneCustomDomains', False, 'projectId zoneId'),
    'pages_environments': ('makers', 'DescribeEnvironments', False, 'projectId zoneId'),
    'pages_git_source': ('makers', 'DescribeProjects', False, 'projectId zoneId'),
    'pages_projects': ('makers', 'DescribeProjects', False, 'keyword? limit? page? zoneId'),
    'pages_workspaces': ('teo', 'DescribeZones', False, 'limit? offset?'),
    'postgres_backups': ('postgres', 'DescribeBaseBackups', False, 'from? instanceId limit? offset? region? to?'),
    'postgres_instances': ('postgres', 'DescribeDBInstances', False, 'limit? offset? region?'),
    'postgres_rename_instance': ('postgres', 'ModifyDBInstanceName', True, 'expectedName instanceId newName region'),
    'ssl_certificates': ('ssl', 'DescribeCertificates', False, 'expiringOnly? keyword? limit? offset?'),
    'ssl_set_alias': ('ssl', 'ModifyCertificateAlias', True, 'certificateId expectedAlias newAlias'),
    'tencent_change_status': ('local', 'local', False, 'ticket'),
    'tencent_connection': ('local', 'local', False, ''),
}
NAMES = frozenset(SPEC)
WRITES = frozenset(n for n, spec in SPEC.items() if spec[2])
TITLES = (
    "查看 CDN 加速域名及 CNAME|根据 taskId 查 CDN 刷新状态|刷新同一 CDN 域名下的公开 URL，会消耗配额|"
    "列出 CVM 云主机|对一台运行中的 CVM 执行软重启，会短暂中断服务|启动一台已关机的 CVM，可能产生费用|"
    "按记录 ID 和原值更新一条 DNSPod 解析|添加一条默认线路 DNSPod 解析|仅删除已核对原值的 DNSPod 记录，可能中断解析|"
    "查看 DNSPod 托管域名|查看 DNSPod 解析，更新前先核对记录 ID 与原值|"
    "查询 EdgeOne 加速域名及 CNAME|按原值更新单条 EdgeOne 普通解析|添加 EdgeOne 普通解析|"
    "删除核对过的 EdgeOne 普通解析，可能中断业务|查看 NS 接入的 EdgeOne 站点|查看 EdgeOne 站点的普通解析|查看 EdgeOne 站点和接入方式|"
    "列出轻量应用服务器|软重启一台运行中的轻量服务器，会中断服务|启动一台已关机的轻量服务器，可能产生费用|"
    "查询 MySQL 备份，按开始时间筛选|列出 MySQL 实例及版本|核对旧名称后调整 MySQL 显示名|"
    "为 Makers 项目的一项环境绑定域名，不改 DNS|使用 pages_git_source 核对过的来源触发构建，生产环境将更新线上网站|"
    "查看 Makers 部署进度和关联分支|核对 Makers 域名、验证类型及所属站点|查看环境标识与分支映射|"
    "核对 Git 仓库和环境，并生成部署前所需的 sourceRevision|按工作区和页码列出 Makers 项目|查询可用的 Makers 空间编号|"
    "查询 PostgreSQL 数据备份，按结束时间筛选|列出 PostgreSQL 实例及版本|核对原名称后调整 PostgreSQL 显示名|"
    "按到期时间查看 SSL 证书|核对原备注后编辑证书备注|查询本次连接中本机留存的提交回执，业务结果需另查|"
    "查看所选腾讯云连接的配置范围，不读取密钥"
).split("|")
assert len(TITLES) == len(SPEC)
TYPES = ["A", "AAAA", "CNAME", "TXT"]
ZONES = ["full", "partial", "partialComposite", "dnsPodAccess"]
RANGES = dict(offset=(0, 1000000), page=(0, 100000), limit=(1, 100))
HELP = {
    "expectedValue":"刚读取并核对的记录原值", "expectedName":"实例当前显示名称",
    "host":"相对主机名，根域填写 @", "domain":"ASCII 域名，不含协议或路径",
    "zoneId":"对应的站点或 Makers 空间 ZoneId", "projectId":"Makers 项目的 ProjectId",
    "sourceRevision":"从 pages_git_source 取得，不要手工构造", "expectedAlias":"当前证书备注，空备注传空字符串",
    "environment":"已核对的环境 Slug，例如 Production 或 Preview", "branch":"关联仓库的分支短名",
    "region":"站点或资源的地域代码", "from":"起始时间 YYYY-MM-DD HH:mm:ss", "to":"结束时间 YYYY-MM-DD HH:mm:ss",
    "ticket":"本次会话的变更回执编号", "page":"从 0 开始的页码",
}
INVALID = "腾讯云参数无效，请核对工具、目标和输入格式。"
CHANGED = "目标不唯一、状态已变化或超出授权范围。请先重新读取并核对。"
ERROR = "腾讯云调用未成功。请检查本机 CLI 版本、登录、地域、网络及该账号权限。"
STORE = "本地回执目录不可用，已阻止提交。"
EXPIRED = "本次连接未找到有效回执。请核对实际资源状态，不要重复提交。"
SENSITIVE = re.compile(r'(?i)(?:AKID[A-Za-z0-9]{12,}|Bearer\s+\S+|-----BEGIN |(?:token|password|accesskey|secretkey|secretid|signature|private_key)\s*[:=]|sk-[A-Za-z0-9_-]{16,}|https?://[^/\s]*@)')
IDENT = r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}"
REGION = r"[a-z][a-z0-9-]{1,39}"
PROFILE = r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}"

def _prop(name, key):
    if key in RANGES:
        lo, hi = RANGES[key]
        p = dict(type="integer", minimum=lo, maximum=hi)
    elif key == 'ttl':
        edge = name.startswith("edgeone_")
        p = dict(type="integer", minimum=60 if edge else 1, maximum=86400 if edge else 604800)
    elif key == "recordId" and name.startswith("dnspod_"):
        p = dict(type="integer", minimum=1, maximum=9007199254740991)
    elif key == "urls":
        p = dict(type="array", items=dict(type="string", maxLength=2048), minItems=1, maxItems=10)
    elif key == "expiringOnly":
        p = dict(type="boolean")
    else:
        p = dict(type="string", minLength=0 if key == "expectedAlias" else 1, maxLength=1024 if key in ("expectedValue","value") else 255)
        if key == 'type' and name != 'dnspod_records':
            p["enum"] = ZONES if name == 'edgeone_zones' else TYPES
    if key in HELP:
        p["description"] = HELP[key]
    return p

def _schema(name):
    fields = SPEC[name][3].split()
    props = {k.rstrip('?'):_prop(name,k.rstrip('?')) for k in fields}
    return dict(type="object", properties=props, required=[k for k in fields if not k.endswith('?')], additionalProperties=False)

def tools(row=None):
    return [
        dict(name=n, title=desc.split("，")[0], description=desc + ("。需本机逐次确认，提交后再核对最终状态。" if n in WRITES else "。"),
             inputSchema=_schema(n),
             annotations=dict(readOnlyHint=n not in WRITES, destructiveHint=n in WRITES, idempotentHint=n not in WRITES, openWorldHint=SPEC[n][0]!="local"))
        for n,desc in zip(SPEC,TITLES)
    ]

def _require(ok, msg=INVALID):
    if not ok:
        raise ValueError(msg)

def _text(x):
    return type(x) is str and not re.search(r'[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]', x) and not SENSITIVE.search(x)

def _domain(s):
    return type(s) is str and len(s)<=253 and "." in s and all(
        re.fullmatch(r"[a-zA-Z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", part) for part in s.split("."))

def _args(row, name, a):
    _require(type(row) is dict and row.get('type')=='tencent' and not row.get('instance'))
    _require(type(row.get('profile')) is str and re.fullmatch(PROFILE,row['profile']))
    _require(type(row.get('region')) is str and re.fullmatch(REGION,row['region']))
    _require(type(name) is str and name in NAMES and type(a) is dict)
    schema = _schema(name)
    _require(set(schema["required"])<=a.keys()<=schema["properties"].keys())
    for k,v in a.items():
        rule=schema["properties"][k]
        if rule['type']=='integer':
            _require(type(v) is int and rule['minimum']<=v<=rule['maximum'])
        elif rule['type']=='boolean':
            _require(type(v) is bool)
        elif rule['type']=='array':
            _require(type(v) is list and 1<=len(v)<=10 and all(_text(item) and 1<=len(item)<=2048 for item in v))
        else:
            _require(_text(v) and rule['minLength']<=len(v)<=rule['maxLength'])
            _require(not v.startswith('-') and not v.lower().startswith(('file://','fileb://')))
            _require('enum' not in rule or v in rule['enum'])
            if k in ('zoneId','projectId','taskId','certificateId','instanceId','recordId'):
                _require(re.fullmatch(IDENT,v))
            elif k == 'type' and name=='dnspod_records':
                _require(re.fullmatch('[A-Z0-9]{1,12}',v))
            elif k == 'region':
                _require(re.fullmatch(REGION,v))
            elif k == 'host':
                _require(v=='@' or all(re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_-]{0,62}',s) for s in v.split('.')))
            elif k == 'domain':
                _require(_domain(v))
            elif k in ('from','to'):
                try:
                    _require(datetime.datetime.strptime(v,'%Y-%m-%d %H:%M:%S').strftime('%Y-%m-%d %H:%M:%S')==v)
                except ValueError:
                    raise ValueError(INVALID) from None
            elif k == 'ticket':
                _require(re.fullmatch(r'[a-f0-9]{32}',v))
            elif k == 'commitHash':
                _require(re.fullmatch(r'[a-fA-F0-9]{7,64}',v))
            elif k == 'sourceRevision':
                _require(re.fullmatch(r'[a-f0-9]{64}',v))
            elif k == 'branch':
                _require(not v.startswith(('refs/','/','.')) and not v.endswith(('/','.')) and
                         not re.search(r'\s|\.\.|//|@\{|[~^:?*\[\\]',v))
    if "from" in a and "to" in a:
        _require(a["from"]<=a["to"])
    if 'value' in a:
        value=a['value']
        if a['type'] in ['A','AAAA']:
            try:
                _require('%' not in value and ipaddress.ip_address(value).version==(4 if a['type']=='A' else 6))
            except ValueError:
                raise ValueError(INVALID) from None
        elif a['type']=='CNAME':
            _require(_domain(value.rstrip('.')))
    if "urls" in a:
        hosts=set()
        for url in a["urls"]:
            try:
                x=urlsplit(url)
                _require(x.scheme in ("http","https") and _domain(x.hostname) and x.username is None and
                         x.password is None and not x.port and not x.query and not x.fragment and '\\' not in url and
                         not re.search(r"\s",url) and x.netloc.lower()==x.hostname)
                _require(not x.hostname.endswith((".local",".internal",".localhost",".lan")) and not x.hostname.split('.')[-1].isdigit())
                hosts.add(x.hostname)
            except ValueError:
                raise ValueError(INVALID) from None
        _require(len(hosts)==1)

def _digest(data):
    return hashlib.sha256(json.dumps(data,sort_keys=True,separators=(',',':')).encode()).hexdigest()

def _pick(data,keys):
    _require(type(data) is dict, ERROR)
    item={}
    for k in keys.split():
        v=data.get(k)
        if type(v) in (bool,int) or (_text(v) and len(v)<=1024):
            item[k]=v
        elif k in ('EffectiveDNS','Branches') and type(v) is list:
            item[k]=[s for s in v if _text(s) and len(s)<=255][:100]
    return item

def _rows(reply,key):
    values=reply.get(key)
    if values is None and (reply.get('TotalCount')==0 or (key in reply and not reply.get('TotalCount'))):
        values=[]
    _require(type(values) is list and all(type(x) is dict for x in values),ERROR)
    return values

def _one(items):
    found=list(items)
    _require(len(found)==1,CHANGED)
    return found[0]

def _filter(name,value):
    return dict(Name=name,Values=[value])

def _file(row,ticket):
    location=row.get('_receipts')
    _require(isinstance(location,(str,Path)) and location, STORE)
    folder=Path(location)
    try:
        _require(folder.is_absolute() and not folder.is_symlink() and folder.is_dir(), STORE)
        if os.name=='posix':
            st=folder.stat()
            _require(st.st_uid==os.getuid() and not st.st_mode&0o077, STORE)
    except OSError:
        raise ValueError(STORE) from None
    return folder/("tc-"+_digest([row['label'],row['profile'],row['region'],ticket])+".json")

def _record(path,name,status,new=False):
    data=dict(name=name,status=status,timestamp=int(time.time()))
    tmp=path if new else path.with_suffix('.'+secrets.token_hex(12)+'.tmp')
    try:
        with os.fdopen(os.open(str(tmp),os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),'w',encoding='utf-8') as f:
            json.dump(data,f)
        if not new:
            os.replace(tmp,path)
    except OSError:
        raise ValueError(STORE) from None

def _status(row,ticket):
    path=_file(row,ticket)
    try:
        st=path.lstat()
        _require(stat.S_ISREG(st.st_mode) and st.st_size<=512, EXPIRED)
        data=json.loads(path.read_text(encoding='utf-8'))
        _require(type(data) is dict and set(data)=={'name','status','timestamp'} and data['name'] in WRITES and
                 type(data['timestamp']) is int and 0<=time.time()-data['timestamp']<=86400 and
                 data['status'] in ('pending','submitted','unknown'), EXPIRED)
    except (OSError,TypeError,ValueError):
        raise ValueError(EXPIRED) from None
    return dict(ok=True,ticket=ticket,completed=False,notice="仅显示本地提交记录，最终状态需再查询。",**data)

class _Account:
    def __init__(self,row,name,args,run):
        self.row,self.name,self.a,self.run=row,name,args,run
        self.region=args.get('region',row['region'])
        self.offset=args.get('offset',args.get('page',0))
        self.limit=args.get('limit',20)
        self.page=dict(Offset=self.offset, Limit=self.limit)

    def api(self,op,**params):
        service,action,write,_=SPEC[op]
        _require(service!='local' and (not write or op==self.name))
        argv=[service,action,'--profile',self.row['profile'],'--version',VERSIONS[service],'--output','json']
        if service in ('cvm','lighthouse','cdb','postgres','makers'):
            argv+=['--region',self.region]
        for k,v in params.items():
            if v is None:
                continue
            if type(v) in (list,dict):
                v=json.dumps(v,ensure_ascii=False,separators=(',',':'))
            elif type(v) is int:
                v=str(v)
            _require(_text(v) and not v.startswith('-') and not v.lower().startswith(('file://','fileb://')))
            argv+=['--'+k,v]
        try:
            raw=self.run('tccli',argv)
            result=json.loads(raw)
            result=result.get("Response",result)
            _require(type(result) is dict and "Error" not in result and 'ErrorCode' not in result, ERROR)
        except Exception:
            raise ValueError(ERROR) from None
        if not write and _text(result.get('RequestId')) and result.get('RequestId'):
            try:
                _record(_file(self.row,'last-read'),op,'verified')
            except ValueError:
                pass
        return result

    def submit(self,**params):
        _require(self.name in WRITES)
        ticket=secrets.token_hex(16)
        path=_file(self.row,ticket)
        _record(path,self.name,'pending',True)
        try:
            result=self.api(self.name,**params)
            _require(bool(_pick(result,'RequestId TaskId DeploymentId RecordId Id CertificateId')), ERROR)
            _record(path,self.name,'submitted')
        except Exception:
            try:
                _record(path,self.name,'unknown')
            except ValueError:
                pass
            raise ValueError('提交结果不明确。请先查询实际资源和本机回执，勿重复提交。回执号 '+ticket) from None
        return dict(ok=True,ticket=ticket,status='submitted',completed=False,
                    notice='已收到腾讯云回执，需重新查询实际状态。',
                    **_pick(result,'TaskId DeploymentId RecordId Id CertificateId'))

    def listing(self,response,key,fields,transform=None,items=None):
        values=_rows(response,key) if items is None else items
        result=[]
        for x in values:
            row=_pick(x,fields)
            if transform:
                row.update(transform(x))
            result.append(row)
        total=response.get('TotalCount',response.get('TotalNumber'))
        if key in ('DomainList','RecordList'):
            total=(response.get('DomainCountInfo') or {}).get('DomainTotal') if key=='DomainList' else (response.get('RecordCountInfo') or {}).get('TotalCount')
        data=dict(ok=True,items=result,count=len(result))
        if type(total) is int:
            data.update(total=total)
        if 'Limit' in self.page and 'limit?' in SPEC[self.name][3]:
            data['limit']=self.limit
            data['page' if self.name=='pages_projects' else 'offset']=self.offset
        if SPEC[self.name][0] in ('cvm','lighthouse','cdb','postgres','makers'):
            data['region']=self.region
        return data

    def compute(self):
        prefix=self.name.split('_')[0]
        if self.name.endswith('_instances'):
            return self.listing(self.api(self.name,**self.page),'InstanceSet',
                'InstanceId InstanceName InstanceState InstanceType CPU Memory OsName ExpiredTime Zone BundleId')
        i=self.a['instanceId']
        resp=self.api(prefix+'_instances',InstanceIds=[i])
        item=_one(_rows(resp,'InstanceSet'))
        reboot=self.name.endswith('_reboot')
        _require(item.get('InstanceId')==i and item.get('InstanceState')==('RUNNING' if reboot else 'STOPPED'),CHANGED)
        return self.submit(InstanceIds=[i],StopType='SOFT' if reboot else None)

    def database(self):
        a=self.a
        pg=self.name.startswith('postgres_')
        key='DBInstanceSet' if pg else 'Items'
        if self.name.endswith('_instances'):
            fields=('DBInstanceId DBInstanceName DBInstanceVersion DBMajorVersion DBInstanceStatus DBInstanceCpu DBInstanceMemory DBInstanceStorage ExpireTime'
                    if pg else 'InstanceId InstanceName EngineVersion EngineType Status Memory Volume Cpu DeadlineTime')
            return self.listing(self.api(self.name,**self.page),key,fields)
        i=a['instanceId']
        lookup=dict(Filters=[_filter("db-instance-id",i)]) if pg else dict(InstanceIds=[i])
        if self.name.endswith('_backups'):
            time_fields=(dict(MinFinishTime=a.get('from'),MaxFinishTime=a.get('to')) if pg
                         else dict(MinStartTime=a.get('from'),MaxStartTime=a.get('to')))
            reply=self.api(self.name,**(lookup if pg else dict(InstanceId=i)),**self.page,**time_fields)
            items=_rows(reply,'BaseBackupSet' if pg else 'Items')
            _require(all(x.get('DBInstanceId' if pg else 'InstanceId',i)==i for x in items),CHANGED)
            return self.listing(reply,'','State Status Size StartTime FinishTime ExpireTime Progress', items=items)
        item=_one(_rows(self.api('postgres_instances' if pg else 'mysql_instances', **lookup),key))
        field='DBInstance' if pg else 'Instance'
        _require(item.get(field+'Id')==i and item.get(field+'Name')==a['expectedName'] and
                 a['newName'].strip() and a['newName']!=a['expectedName'],CHANGED)
        return self.submit(InstanceName=a['newName'],**{field+'Id':i})

    def ssl(self):
        if self.name=='ssl_certificates':
            return self.listing(self.api(self.name,ExpirationSort='ASC',FilterExpiring=int(self.a.get('expiringOnly',False)),
                                         SearchKey=self.a.get('keyword'),**self.page),'Certificates',
                                'CertificateId Domain Alias Status StatusName CertBeginTime CertEndTime IsExpiring')
        i=self.a['certificateId']
        cert=_one(_rows(self.api('ssl_certificates',CertIds=[i]),'Certificates'))
        _require(cert.get('CertificateId')==i and 'Alias' in cert and
                 (cert['Alias'] or '')==self.a['expectedAlias'] and self.a['newAlias']!=self.a['expectedAlias'],CHANGED)
        return self.submit(CertificateId=i,Alias=self.a['newAlias'])

    def cdn(self):
        if self.name=='cdn_domains':
            return self.listing(self.api(self.name,**self.page),'Domains','Domain Cname Status ServiceType Area')
        if self.name=='cdn_purge_status':
            reply=self.api(self.name,TaskId=self.a['taskId'],**self.page)
            _require(all(str(v.get('TaskId'))==self.a['taskId'] for v in _rows(reply,'PurgeLogs')),CHANGED)
            return self.listing(reply,'PurgeLogs','TaskId Status PurgeType CreateTime')
        host=urlsplit(self.a['urls'][0]).hostname
        reply=self.api('cdn_domains',Filters=[_filter("domain",host)],Limit=100)
        _one(x for x in _rows(reply,'Domains') if x.get('Domain','').lower()==host)
        return self.submit(Urls=self.a['urls'])

    def zones(self):
        a=self.a
        kind={'pages_workspaces':'pages','edgeone_dns_zones':'full'}.get(self.name,a.get('type'))
        fields={'zone-name':a.get('domain'),'zone-id':a.get('zoneId'),'zone-type':kind}
        filters=[_filter(k,v) for k,v in fields.items() if v]
        reply=self.api(self.name,Filters=filters or None,**self.page)
        items=[x for x in _rows(reply,'Zones') if
               (x.get('Type')==kind if kind else x.get('Type') in ZONES) and
               (not a.get('domain') or x.get('ZoneName','').lower()==a['domain'].lower()) and
               (not a.get('zoneId') or x.get('ZoneId')==a['zoneId'])]
        return self.listing(reply,'Zones','ZoneId ZoneName Type Status ActiveStatus Paused',items=items)

    def dns(self):
        a=self.a
        edge=self.name.startswith('edgeone_')
        if self.name=='dnspod_domains':
            return self.listing(self.api(self.name,Keyword=a.get('keyword'),**self.page),'DomainList',
                                'DomainId Name Punycode RecordCount DNSStatus Status EffectiveDNS')
        if self.name=='edgeone_acceleration_domains':
            filters=[_filter('domain-name',a['domain'])] if 'domain' in a else None
            reply=self.api(self.name,ZoneId=a['zoneId'],Filters=filters,**self.page)
            items=[x for x in _rows(reply,'AccelerationDomains') if x.get('ZoneId',a['zoneId'])==a['zoneId'] and
                   ('domain' not in a or x.get('DomainName','').lower()==a['domain'].lower())]
            return self.listing(reply,'AccelerationDomains','ZoneId DomainName Cname DomainStatus',items=items)
        domain=a['domain'].lower()
        host=a.get('host','').lower()
        kind=a.get('type')
        create=self.name.endswith('_create_record')
        delete=self.name.endswith('_delete_record')
        writing=self.name in WRITES
        query=dict(Offset=0,Limit=100) if writing else self.page
        if edge:
            zid=a['zoneId']
            zone=_one(_rows(self.api('edgeone_zones',Filters=[_filter('zone-id',zid)]),'Zones'))
            _require(zone.get('Type')=='full' and zone.get('ZoneId')==zid and zone.get('ZoneName','').lower()==domain,CHANGED)
            fqdn=domain if host=='@' else (host+'.'+domain if host else None)
            if fqdn:
                _require(len(fqdn)<=253)
            filters=[_filter(k,v) for k,v in [('name',fqdn),('type',kind),('id',a.get('recordId'))] if v]
            reply=self.api('edgeone_records',ZoneId=zid,Filters=filters or None,**query)
            key='DnsRecords'
            matches=[x for x in _rows(reply,key) if x.get('ZoneId',zid)==zid and (not fqdn or x.get('Name','').lower()==fqdn)
                     and (x.get('Type')==kind if kind else x.get('Type') in TYPES)]
            fields='RecordId Name Type Content Location TTL Status'
        else:
            reply=self.api('dnspod_records',Domain=domain,SubDomain=host or None,RecordType=kind,ErrorOnEmpty='no',**query)
            key='RecordList'
            matches=[x for x in _rows(reply,key) if (not host or x.get('Name','').lower()==host) and (not kind or x.get('Type')==kind)]
            fields='RecordId Name Type Value Line LineId TTL Status'
        if not writing:
            return self.listing(reply,key,fields,items=matches)
        if create:
            _require(not matches and not _rows(reply,key),CHANGED)
            if edge:
                return self.submit(ZoneId=zid,Name=fqdn,Type=kind,Content=a['value'],TTL=a.get('ttl',300),Location='Default')
            return self.submit(Domain=domain,SubDomain=host,RecordType=kind,Value=a['value'],RecordLine='默认',TTL=a.get('ttl'))
        rid=a['recordId']
        current=_one(x for x in matches if x.get('RecordId')==rid)
        _require(current.get('Content' if edge else 'Value')==a['expectedValue'] and
                 (delete or a['value']!=a['expectedValue']),CHANGED)
        if edge:
            if delete:
                return self.submit(ZoneId=zid,RecordIds=[rid])
            return self.submit(ZoneId=zid,DnsRecords=[dict(RecordId=rid,Content=a['value'])])
        if delete:
            return self.submit(Domain=domain,RecordId=rid)
        _require(type(current.get('TTL')) is int and current.get('Line') and current.get('Status') in ('ENABLE','DISABLE'),CHANGED)
        return self.submit(Domain=domain,SubDomain=host,RecordType=kind,RecordId=rid,Value=a['value'],
                           RecordLine=current['Line'],RecordLineId=current.get('LineId') or None,TTL=current['TTL'],
                           Status=current['Status'],Weight=current.get('Weight') or None)

    def project_domains(self,ids):
        reply=self.api('pages_domains',**ids)
        def detail(x):
            out={}
            dns=((x.get('OwnershipVerification') or {}).get('DnsVerification') or {})
            if _text(dns.get('RecordType')):
                out['VerificationType']=dns['RecordType']
            return out
        result=self.listing(reply,'PagesDomains','Domain Env Status Cname Type',detail)
        if result['items']:
            try:
                zones=self.api('edgeone_zones',Limit=100,Offset=0)
                rows=_rows(zones,'Zones')
                result['partialZoneMatch']=zones.get('TotalCount',len(rows))>len(rows)
                for d in result['items']:
                    host=d.get('Domain','').lower()
                    found=[z for z in rows if _domain(z.get('ZoneName')) and z.get('Type') in ZONES and
                           (host==z['ZoneName'].lower() or host.endswith('.'+z['ZoneName'].lower()))]
                    if found:
                        d['site']=_pick(max(found,key=lambda z:len(z['ZoneName'])),'ZoneId ZoneName Type')
            except ValueError:
                result['partialZoneMatch']=True
        return result

    def pages(self):
        a=self.a
        ids=dict(ZoneId=a['zoneId'])
        deploy_fields='DeploymentId Env Status RepoBranch RepoCommitHash CreatedOn ModifiedOn'
        if self.name=='pages_projects':
            return self.listing(self.api(self.name,**ids,Query=a.get('keyword'),**self.page),'Projects',
                                'ZoneId ProjectId Name Provider Status PresetDomain PresetDomainStatus',
                                lambda x:dict(Deployment=_pick(x.get('Deployment') or {},deploy_fields)))
        ids['ProjectId']=a['projectId']
        if self.name=='pages_deployments':
            return self.listing(self.api(self.name,**ids,**self.page),'Deployments',deploy_fields)
        if self.name=='pages_domains':
            return self.project_domains(ids)
        envreply=self.api('pages_environments',**ids)
        envs=self.listing(envreply,'Environments','Slug Name AutoDeploy Branches')
        if self.name=='pages_environments':
            return envs
        if self.name in WRITES:
            env=_one(x for x in envs['items'] if x.get('Slug')==a['environment'])
        if self.name=='pages_bind_domain':
            bindings=_rows(self.api('pages_domains',**ids),'PagesDomains')
            _require(all(b.get('Domain','').lower()!=a['domain'].lower() for b in bindings),CHANGED)
            return self.submit(**ids,Domain=a['domain'],Env=a['environment'])
        reply=self.api('pages_projects',ZoneId=ids['ZoneId'],ProjectIds=[ids['ProjectId']])
        row=_one(_rows(reply,'Projects'))
        _require(row.get('ProjectId')==ids['ProjectId'] and row.get('ZoneId')==ids['ZoneId'],CHANGED)
        source=_pick(row,'ProjectId ZoneId Provider RepoOwner RepoName RepoBranch')
        revision=_digest([self.row['profile'],self.region,source,envs['items'],row.get('ModifiedOn')])
        if self.name=='pages_git_source':
            return dict(ok=True,sourceRevision=revision,source=source,environments=envs['items'])
        _require(secrets.compare_digest(revision,a['sourceRevision']),CHANGED)
        provider=source.get('Provider','')
        _require(provider.lower() in ('github','gitee','gitlab','coding') and source.get('RepoOwner') and
                 source.get('RepoName') and source.get('RepoBranch'), CHANGED)
        branch=a['branch']
        if env['Slug']=='Production':
            _require(branch==source.get('RepoBranch'),CHANGED)
        else:
            _require(branch!=source.get('RepoBranch'),CHANGED)
        if env.get('Branches'):
            _require(branch in env['Branches'] or '*' in env['Branches'],CHANGED)
        return self.submit(**ids,Env=a['environment'],Provider=provider,ViaMeta='Api',RepoBranch=branch,
                           RepoCommitHash=a.get('commitHash'))

    def invoke(self):
        if self.name=='tencent_change_status':
            return _status(self.row,self.a['ticket'])
        if self.name=='tencent_connection':
            data=dict(ok=True,region=self.region,scope='当前选定的本机腾讯云配置，实际权限由云端账号控制。',
                      verified=False,notice='此查询不检查当前登录。上次成功的云请求不能保证当前账号仍有效。')
            try:
                path=_file(self.row,'last-read')
                st=path.lstat()
                if stat.S_ISREG(st.st_mode) and st.st_size<=512:
                    item=json.loads(path.read_text(encoding='utf-8'))
                    if (item.get('status')=='verified' and item.get('name') in NAMES-WRITES and
                            type(item.get('timestamp')) is int and 0<=time.time()-item['timestamp']<=86400):
                        data.update(lastVerifiedAt=item['timestamp'],lastRead=item['name'])
            except (AttributeError,ValueError,KeyError,TypeError,OSError):
                pass
            return data
        if self.name in ('pages_workspaces','edgeone_zones','edgeone_dns_zones'):
            return self.zones()
        service=SPEC[self.name][0]
        handler={'cvm':self.compute,'lighthouse':self.compute,'cdb':self.database,'postgres':self.database,
                 'ssl':self.ssl,'cdn':self.cdn,'teo':self.dns,'dnspod':self.dns,'makers':self.pages}[service]
        return handler()

def invoke(row,name,args,run):
    """Dispatch an exact tool after local approval. Service errors never echo raw output."""
    try:
        _args(row,name,args)
        return _Account(row,name,args,run).invoke()
    except ValueError as exc:
        msg=str(exc)
        if msg in (ERROR,INVALID,CHANGED,STORE,EXPIRED) or re.fullmatch('提交结果不明确。请先查询实际资源和本机回执，勿重复提交。回执号 [a-f0-9]{32}',msg):
            raise ValueError(msg) from None
        raise ValueError(ERROR) from None
    except Exception:
        raise ValueError(ERROR) from None
