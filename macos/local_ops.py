"""Local copy/verify and static-site checks. No downloads and no project code execution."""
import os, stat, sys, secrets, hashlib, contextlib, json, zipfile, tempfile, re
from html.parser import HTMLParser
from pathlib import PurePosixPath
from urllib.parse import urlsplit, unquote
R=sys.modules['qs_reader']
BLOCK=1024*1024
DOCS=set("pdf csv tsv txt md doc docx xlsx xls ppt pptx odt ods json png gif webp bmp heic jpg jpeg tiff tif psd raw dng wav mp3 m4a flac ogg aac avi mkv webm mp4 mov m4v zip 7z rar".split())
STATIC=set("html htm css js mjs cjs jsx ts tsx json txt md svg png jpg jpeg gif ico webp avif woff woff2".split())

def stop(code,msg):
    raise R.Refused(code,msg)
def plain(path):
    R.require(type(path) is str and 0<len(path.encode())<=4096 and len(path.split('/'))<=64 and
              all(R.safe(s) for s in path.split('/')))
    if any(R.RESERVED.search(R.normalized(s)) for s in path.split('/')[1:]): R.policy()
def media(r,path,expected):
    plain(path)
    if path.split('/')[0] in r.demo_roots or R.extension(path.split('/')[-1]) not in DOCS:R.policy()
    with r.item(path,False) as fd:
        st=os.fstat(fd)
        if R.version(st)!=expected:R.conflict()
        if st.st_mode & 0o7111 or os.pread(fd,8,0).startswith(R.MAGIC):R.policy()
        return st

def local_path(r,path):
    root,*parts=path.split('/')
    if not R.same(os.lstat(r.locations[root]),os.fstat(r.roots[root])):R.conflict()
    return os.path.join(r.locations[root],*parts)

def form(label,body,count=0,size=0,**kw):
    if len(body)>3800:stop('SPLIT_REQUEST','清单过长，请分批选择目标。')
    return dict(button=label,body=body,files=count,bytes=size,paths=[],**kw)

def file_digest(stream,check,report=None):
    h=hashlib.sha256()
    while True:
        check()
        chunk=stream.read(BLOCK)
        if not chunk:break
        h.update(chunk)
        if report:report(stream.tell())
    return h.hexdigest()

def available(fd):
    s=os.fstatvfs(fd)
    return max(0,s.f_bavail*(s.f_frsize or s.f_bsize))

class Copy:
    def __init__(self,r,check,progress):
        self.r=r
        self.check=check
        self.progress=progress
        self.done=[]

    def preview(self,a):
        r=self.r
        seen=set()
        drives={}
        plan=[]
        body=[]
        total=0
        for t in a['items']:
            self.check()
            p,d,v=t['path'],t['destination'],t['expected_version']
            st=media(r,p,v)
            plain(d)
            if R.extension(p.split('/')[-1])!=R.extension(d.split('/')[-1]):R.policy()
            with r.parent(d) as (fd,leaf):
                r.target(fd,leaf,'new')
                dst=os.fstat(fd)
                key=(dst.st_dev,dst.st_ino,R.normalized(leaf))
                if key in seen:R.conflict()
                seen.add(key)
                drives[dst.st_dev]=drives.get(dst.st_dev,0)+st.st_size
                if drives[dst.st_dev]>available(fd):stop("DISK_FULL","目标磁盘的可用空间不足。")
                plan.append((key,v,st.st_size))
                total+=st.st_size
                body.append(local_path(r,p)+'\n  → '+local_path(r,d))
        return form('复制并核验','复制 %d 个文件，共 %.2f MiB。逐个核验内容，保留原件，不覆盖。仅复制文件内容，不迁移标签或扩展属性。\n\n%s'%
                    (len(plan),total/1048576,'\n'.join(body)),len(plan),total,plan=plan)

    def apply(self,a,display):
        if self.preview(a)!=display:R.conflict()
        count=0
        for i,t in enumerate(a['items']):
            self.check()
            p,d,v=t['path'],t['destination'],t['expected_version']
            with self.r.item(p,False) as src,self.r.parent(d) as (fd,leaf):
                st=os.fstat(src)
                dst=os.fstat(fd)
                if (dst.st_dev,dst.st_ino,R.normalized(leaf))!=display['plan'][i][0] or R.version(st)!=v:R.conflict()
                before_free=available(fd)
                tmp='.qs-copy-'+secrets.token_hex(16)
                out=os.open(tmp,os.O_RDWR|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=fd)
                stage=os.fstat(out)
                try:
                    with os.fdopen(out,'w+b') as f:
                        digest=hashlib.sha256()
                        copied=0
                        while copied<st.st_size:
                            self.check()
                            b=os.read(src,min(st.st_size-copied,BLOCK))
                            if not b:R.conflict()
                            f.write(b)
                            digest.update(b)
                            copied+=len(b)
                            self.progress(count+copied,i,'copying',count)
                        f.flush()
                        os.fsync(f.fileno())
                        f.seek(0)
                        self.progress(count+copied,i,'verifying',count)
                        if file_digest(f,self.check,lambda n:self.progress(count+copied,i,'verifying',count+n))!=digest.hexdigest():stop('VERIFY_FAILED','副本校验失败，原件未修改。')
                        after=os.fstat(f.fileno())
                        if not R.same(stage,after) or not R.visible(after) or after.st_size!=copied or after.st_mode&0o7111:R.conflict()
                    self.check()
                    media(self.r,p,v)
                    if R.version(os.fstat(src))!=v:R.conflict()
                    self.r.check_parent(fd,d)
                    self.r.target(fd,leaf,'new')
                    self.check()
                    final=self.r.transfer(fd,tmp,fd,leaf,after)
                    self.done.append(dict(path=d,version=R.version(final),size=copied,sha256=digest.hexdigest()))
                    self.done[-1].update(available_before=before_free,available_after=available(fd))
                    count+=copied
                    self.progress(count,i+1,'verified',count)
                finally:
                    with contextlib.suppress(OSError):
                        if R.same(os.stat(tmp,dir_fd=fd,follow_symlinks=False),stage):os.unlink(tmp,dir_fd=fd)
        return dict(ok=True,verified=self.done,source_retained=True,bytes=count,message="全部副本已回读核验。未删除原件。")

def reject_constant(_):raise ValueError("JSON")

class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.refs=[]
    def handle_starttag(self,tag,attrs):
        for k,v in attrs:
            if v and ((tag in ('img','script','source') and k=='src') or tag=='link' and k=='href'):
                self.refs.append(v)

RULE_FILE='qingshan.tests.json'
def assertions(data):
    if len(data)>65536:raise ValueError()
    rules=json.loads(data.decode('utf-8-sig'),parse_constant=reject_constant)
    if not isinstance(rules,list) or not 1<=len(rules)<=100:raise ValueError()
    for row in rules:
        if not isinstance(row,dict) or set(row) not in ({"file","contains"},{"file","not_contains"}):raise ValueError()
        if not all(isinstance(x,str) and 1<=len(x)<=256 for x in row.values()):raise ValueError()
    return rules

def extension_resources(manifest):
    """Check common local extension entry points without executing any of them."""
    def paths(group,key):
        values=group.get(key,[])
        if not isinstance(values,list):raise ValueError()
        yield from values
    def fields(group,*keys):
        if not isinstance(group,dict):raise ValueError()
        for key in keys:
            if key in group:yield group[key]
    if (type(manifest.get("manifest_version")) is not int or manifest["manifest_version"] not in (2,3) or
        not all(isinstance(manifest.get(k),str) and manifest[k].strip() for k in ("name","version"))):
        raise ValueError()
    yield from fields(manifest,"options_page","devtools_page")
    background=manifest.get("background",{})
    yield from fields(background,"service_worker","page")
    yield from paths(background,"scripts")
    yield from fields(manifest.get("options_ui",{}),"page")
    yield from fields(manifest.get("side_panel",{}),"default_path")
    for key in ("action","browser_action","page_action"):
        action=manifest.get(key,{})
        yield from fields(action,"default_popup")
        icons=action.get("default_icon",{})
        if isinstance(icons,str):yield icons
        elif isinstance(icons,dict):yield from icons.values()
        else:raise ValueError()
    icons=manifest.get("icons",{})
    if not isinstance(icons,dict):raise ValueError()
    yield from icons.values()
    for item in paths(manifest,"content_scripts"):
        if not isinstance(item,dict):raise ValueError()
        yield from paths(item,"js")
        yield from paths(item,"css")


class Build:
    def __init__(self,r,check,progress):
        self.r=r
        self.check=check
        self.progress=progress
        self.done=[]

    def preview(self,a):
        root=a['path']
        plain(root)
        if root.split('/')[0] in self.r.demo_roots or '/' not in root:R.policy()
        rows=[]
        total=0
        excluded=0
        seen=0
        def walk(path,depth):
            nonlocal total,excluded,seen
            with self.r.item(path,True) as fd,os.scandir(fd) as it:
                for entry in it:
                    self.check()
                    seen+=1
                    if seen>3000:stop('LIMIT','单次静态构建最多检查 3000 项。')
                    reserved=R.RESERVED.search(R.normalized(entry.name))
                    if not R.safe(entry.name) or (reserved and not R.project_leaf(entry.name)):
                        excluded+=1
                        continue
                    try:st=self.r.inspect(fd,entry.name,os.fstat(fd).st_dev)
                    except R.Refused:
                        excluded+=1
                        continue
                    p=path+'/'+entry.name
                    if stat.S_ISDIR(st.st_mode):
                        if reserved:
                            excluded+=1
                            continue
                        if depth>=8:stop('LIMIT','静态项目深度超过 8 层。')
                        walk(p,depth+1)
                    elif not st.st_mode&0o7111 and R.source_suffix(entry.name) in STATIC:
                        total+=st.st_size
                        if len(rows)>=500 or total>64*1024**2 or st.st_size>16*1024**2:stop("LIMIT","静态构建限制 500 个文件、单件 16 MiB、合计 64 MiB。")
                        rows.append((p,R.version(st)))
                    else:excluded+=1
        walk(root,0)
        if not rows:stop('EMPTY','未找到支持的静态文件。')
        action='测试静态项目' if a['mode']=='test' else '检查静态项目'
        if len({p.casefold() for p,v in rows})!=len(rows):stop("CONFLICT","静态文件名称存在大小写冲突。")
        d=''
        parent_id=None
        if a['mode']=='build':
            d=a['destination']
            plain(d)
            if local_path(self.r,d).casefold().startswith(local_path(self.r,root).casefold()+'/'):R.policy()
            if R.extension(d.split('/')[-1])!='zip':R.policy()
            with self.r.parent(d) as (fd,n):
                self.r.target(fd,n,'new')
                parent=os.fstat(fd)
                parent_id=(parent.st_dev,parent.st_ino)
            action='检查并打包'
        return form(action,action+'\n'+local_path(self.r,root)+'\n共 %d 个静态文件，跳过 %d 项。检查引用和 JSON，测试和打包按清单验证文本，不运行项目代码。'%(len(rows),excluded)+
                    ('\n输出到 '+local_path(self.r,d) if d else ''),len(rows),total,plan=sorted(rows),skipped=excluded,parent_id=parent_id)
    def apply(self,a,display):
        if self.preview(a)!=display:R.conflict()
        root=a['path']
        paths={p[len(root)+1:] for p,v in display['plan']}
        errors=[]
        rules=[]; passed=0; digests={}; texts={}; count=0
        if a['mode']=='test' and RULE_FILE not in paths:errors.append(dict(path=RULE_FILE,issue='缺少测试清单'))
        need_text=RULE_FILE in paths and a['mode']!='check'
        paths.discard(RULE_FILE)
        is_extension=False
        with tempfile.TemporaryFile(dir=self.r.path) as tmp:
            with zipfile.ZipFile(tmp,'w',zipfile.ZIP_DEFLATED) as out:
                for i,(p,v) in enumerate(display['plan']):
                    self.check()
                    short=p[len(root)+1:]
                    with self.r.item(p,False) as fd:
                        if R.version(os.fstat(fd))!=v:R.conflict()
                        with os.fdopen(os.dup(fd),'rb') as src:b=src.read(16*1024**2+1)
                        if R.version(os.fstat(fd))!=v or len(b)!=os.fstat(fd).st_size:R.conflict()
                    if b.startswith(R.MAGIC):R.policy()
                    digests[short]=hashlib.sha256(b).hexdigest()
                    try:
                        if short==RULE_FILE:
                            rules=assertions(b)
                        elif short.lower().endswith(('.htm','.html','.txt','.css','.md','.js','.mjs','.cjs','.ts','.tsx','.jsx','.svg','.json')):
                            body=b.decode('utf-8-sig')
                            if short.lower().endswith('.json'):
                                obj=json.loads(body,parse_constant=reject_constant)
                                if short=='manifest.json' and isinstance(obj,dict) and 'manifest_version' in obj:
                                    is_extension=True
                                    for ref in extension_resources(obj):
                                        if not isinstance(ref,str) or not ref.strip():raise ValueError()
                                        raw=unquote(ref.split('?',1)[0].split('#',1)[0])
                                        if raw.startswith('//') or any(c in raw for c in (':','\\','\0')) or '..' in raw.split('/'):
                                            raise ValueError()
                                        resource='/'.join(p for p in raw.split('/') if p not in ('','.'))
                                        if (resource==RULE_FILE or resource not in paths) and len(errors)<25:
                                            errors.append(dict(path=short,issue='扩展资源不在清单内',resource=ref[:150]))
                            if need_text:texts[short]=body
                        if short.lower().endswith(('.htm','.html')):
                            parser=Links()
                            parser.feed(body)
                            parser.close()
                            for href in parser.refs:
                                u=urlsplit(href)
                                if u.netloc or u.scheme or not u.path:continue
                                ref=os.path.normpath(os.path.join(os.path.dirname(short),unquote(u.path))).lstrip('/')
                                if ref not in paths and len(errors)<25:errors.append(dict(path=short,issue='静态资源不在清单内',resource=ref[:150]))
                    except (UnicodeError,ValueError,RecursionError):
                        errors.append(dict(path=short,issue='编码、JSON 或引用格式异常'))
                    if a['mode']=='build' and short!=RULE_FILE:
                        info=zipfile.ZipInfo(short)
                        info.compress_type=zipfile.ZIP_DEFLATED
                        info.external_attr=0o100644<<16
                        out.writestr(info,b)
                    count+=len(b)
                    self.progress(count,i+1,'checking_files')
            self.check()
            if not is_extension and 'index.html' not in paths:
                errors.append(dict(path='index.html',issue='缺少首页或浏览器扩展清单'))
            manifest=hashlib.sha256(''.join(digests[k]+'  '+k+'\n' for k in sorted(digests,key=lambda s:s.encode('utf-16-be'))).encode()).hexdigest()
            if a.get('expected_manifest',manifest)!=manifest:errors.append(dict(path='.',issue='内容与指定清单不一致'))
            if a['mode']!='check':
                for i,rule in enumerate(rules):
                    self.check()
                    data=texts.get(rule['file'])
                    try:
                        valid=data is not None and ((rule.get('contains',rule.get('not_contains')) in data)==('contains' in rule))
                    except UnicodeError:valid=False
                    if valid:passed+=1
                    else:errors.append(dict(path=RULE_FILE,rule=i+1,issue='文本断言未通过'))
            if self.preview(a)!=display:R.conflict()
            result=dict(ok=not errors,issues=errors[:25],manifest=manifest,tests_passed=passed,tests_run=0 if a['mode']=='check' else len(rules),
                checked=len(paths),skipped=display['skipped'],executed=False,published=False)
            if errors:result.update(code='CHECK_FAILED',error='静态检查有异常，未生成构建产物。')
            if not errors and a['mode']=='build':
                size=tmp.tell()
                tmp.seek(0)
                with zipfile.ZipFile(tmp) as z:
                    if set(z.namelist())!=paths:R.conflict()
                    for k in paths:
                        self.check()
                        if hashlib.sha256(z.read(k)).hexdigest()!=digests[k]:R.conflict()
                tmp.seek(0)
                h=hashlib.sha256()
                for block in iter(lambda:tmp.read(1048576),b''):h.update(block)
                result['artifact_sha256']=h.hexdigest()
                tmp.seek(0)
                if self.preview(a)!=display:R.conflict()
                with self.r.parent(a['destination']) as (fd,leaf):
                    self.check()
                    parent=os.fstat(fd)
                    if display['parent_id']!=(parent.st_dev,parent.st_ino):R.conflict()
                    result['artifact']=self.r.publish(fd,leaf,a['destination'],'new',tmp,size)
            return result
