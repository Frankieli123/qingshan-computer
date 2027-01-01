"""Reviewed tree replication and batch moves. Use descriptor-pinned file service for all changes."""
import hashlib,os,stat,sys,unicodedata
R=sys.modules['qs_reader']
L=sys.modules['qs_local']

def canonical(path):
    return unicodedata.normalize("NFC",path).casefold()
def clean(path):
    L.plain(path)
    R.require('/' in path)
def fingerprint(r,path,version,check,progress=None):
    L.media(r,path,version)
    with r.item(path,False) as fd:
        if R.version(os.fstat(fd))!=version:R.conflict()
        with os.fdopen(os.dup(fd),'rb') as stream:
            digest=L.file_digest(stream,check,progress)
        if R.version(os.fstat(fd))!=version:R.conflict()
    L.media(r,path,version)
    return digest

class Organize:
    def __init__(self,r,check):
        self.r=r
        self.check=check
        self.done=[]
    def preview(self,a):
        lines=[];seen=set();total=0;plan=[]
        for part in a['items']:
            self.check()
            p,d,v=part['path'],part['destination'],part['expected_version']
            clean(p);clean(d)
            R.require(p.split('/')[0]==d.split('/')[0] and R.extension(p.split('/')[-1])==R.extension(d.split('/')[-1]))
            with self.r.parent(p) as (src,n),self.r.parent(d) as (dst,t):
                i=self.r.existing(src,n,v)
                if not stat.S_ISREG(i.st_mode):R.policy()
                L.media(self.r,p,v)
                self.r.target(dst,t,'new')
                here=os.fstat(dst)
                k=(here.st_dev,here.st_ino,canonical(t))
                if i.st_dev!=here.st_dev or (i.st_dev,i.st_ino) in seen or k in seen:R.conflict()
                seen.update(((i.st_dev,i.st_ino),k))
                plan.append((i.st_dev,i.st_ino,v,k))
                total+=i.st_size
                lines.append(L.local_path(self.r,p)+'\n  → '+L.local_path(self.r,d))
        return L.form('确认批量整理','移动或改名 %d 个文件。遇到变化立即停止，保留已完成的操作并返回反向清单。\n'%len(lines)+'\n'.join(lines),len(lines),total,plan=plan)
    def apply(self,a,preview):
        if self.preview(a)!=preview:R.conflict()
        for i,part in enumerate(a['items']):
            self.check()
            if self.preview(dict(items=[part]))['plan'][0]!=preview['plan'][i]:R.conflict()
            v=self.r.change('mac_move',part)
            self.done.append(dict(path=part['destination'],destination=part['path'],expected_version=v['version']))
        return dict(ok=True,moved=len(self.done),undo_items=self.done[::-1],message='已逐项核对。需要撤销时，请先检查版本并另行确认反向清单。')

class Tree:
    def __init__(self,r,check,progress):
        self.r=r;self.check=check;self.progress=progress
        self.done=[];self.created=0;self.reused=0
    def scan(self,base):
        entries={};ignored=0;names=set()
        def walk(path,relative,depth):
            nonlocal ignored
            if depth>20:L.stop('TREE_LIMIT','目录嵌套超过 20 层。')
            self.check()
            with self.r.item(path,True) as folder:
                head=os.fstat(folder)
                entries[relative]=('dir',R.version(head),0)
                with os.scandir(folder) as rows:
                    for entry in rows:
                        self.check()
                        if len(entries)>2000:L.stop('TREE_LIMIT','单次最多处理 2000 个文件和子目录。')
                        name=entry.name
                        if name=='.DS_Store':
                            if not stat.S_ISREG(self.r.inspect(folder,name,head.st_dev).st_mode):R.policy()
                            ignored+=1;continue
                        sub=relative+'/'+name if relative else name
                        full=base+'/'+sub
                        if len(os.fsencode(full))>2048:R.policy()
                        clean(full)
                        if canonical(sub) in names:R.conflict()
                        names.add(canonical(sub))
                        st=self.r.inspect(folder,name,head.st_dev)
                        if stat.S_ISDIR(st.st_mode):walk(full,sub,depth+1)
                        else:
                            v=R.version(st)
                            L.media(self.r,full,v)
                            entries[sub]=('file',v,st.st_size)
                if R.version(os.fstat(folder))!=R.version(head):R.conflict()
        walk(base,'',0)
        return entries,ignored
    def preview(self,a):
        p,d=a['path'],a['destination']
        clean(p);clean(d)
        src,dest=L.local_path(self.r,p),L.local_path(self.r,d)
        first,second=canonical(src),canonical(dest)
        if first==second or first.startswith(second+'/') or second.startswith(first+'/'):R.conflict()
        with self.r.parent(d) as (fd,leaf):
            parent=os.fstat(fd)
            exist=False
            try:
                os.stat(leaf,dir_fd=fd,follow_symlinks=False);exist=True
            except FileNotFoundError:pass
            if exist and not a.get('resume'):R.conflict()
            rows,skip=self.scan(p)
            if rows[''][1]!=a['expected_version']:R.conflict()
            target=self.scan(d)[0] if exist else {}
            for sub,(kind,v,size) in target.items():
                if sub not in rows or rows[sub][0]!=kind or rows[sub][2]!=size:R.conflict()
            size=count=missing=reuse=0
            for sub,(kind,v,n) in rows.items():
                if sub:clean(d+'/'+sub)
                if kind=='file':
                    size+=n;count+=1
                    if sub not in target:missing+=n
                    else:reuse+=1
            if missing>L.available(fd):L.stop('DISK_FULL','可用空间不足，尚未写入。')
        return L.form('确认续传' if exist else '复制文件夹',
            '来源\n%s\n目标\n%s\n%d 个文件，%d 个子目录，%.2f MiB。%d 个同名文件需逐个比对内容。仅复制普通文件内容，跳过 %d 个 .DS_Store。保留所有原件，不覆盖。'%(src,dest,count,len(rows)-count-1,size/1048576,reuse,skip),
            count,size,rows=rows,target=target,location=(parent.st_dev,parent.st_ino),ignored=skip)
    def apply(self,a,plan):
        if self.preview(a)!=plan:R.conflict()
        p,d=a['path'],a['destination']
        rows=plan['rows'];prior=plan['target']
        completed={};bytecount=0
        directories={}
        def pin(rel):
            path=d+'/'+rel if rel else d
            with self.r.item(path,True,changing=True) as fd:
                record=os.fstat(fd)
                key=(record.st_dev,record.st_ino)
                if rel in directories and directories[rel]!=key:R.conflict()
                directories[rel]=key
        for rel in sorted(rows,key=lambda n:(n.count('/'),n)):
            self.check()
            if rows[rel][0]!='dir':continue
            dest=d+'/'+rel if rel else d
            if rel:pin(rel.rpartition('/')[0])
            if rel not in prior:
                self.r.change('mac_mkdir',dict(path=dest))
                self.created+=1
            pin(rel)
        for rel in sorted(rows,key=lambda key:(key not in prior,key)):
            kind,v,n=rows[rel]
            if kind!='file':continue
            self.check()
            pin(rel.rpartition('/')[0])
            src=p+'/'+rel;dst=d+'/'+rel
            idx=len(self.done)
            if rel in prior:
                dv=prior[rel][1]
                h=fingerprint(self.r,src,v,self.check,lambda sz:self.progress(bytecount+sz,idx,'copying',bytecount))
                compare=fingerprint(self.r,dst,dv,self.check,lambda sz:self.progress(bytecount+n,idx,'verifying',bytecount+sz))
                if h!=compare:L.stop('CONTENT_CONFLICT','同名文件内容不同，未覆盖。请选择新的目标文件夹。')
                self.reused+=1
                out=dict(path=dst,version=dv,size=n,sha256=h)
            else:
                def progress(b,k,phase,verified=0):
                    self.progress(b+bytecount,k+idx,phase,verified+bytecount)
                copier=L.Copy(self.r,self.check,progress)
                arg=dict(items=[dict(path=src,destination=dst,expected_version=v)])
                out=copier.apply(arg,copier.preview(arg))['verified'][0]
            self.done.append(out)
            completed[rel]=out['version']
            bytecount+=n
            self.progress(bytecount,len(self.done),'verified',bytecount)
        self.check()
        if self.scan(p)[0]!=rows:R.conflict()
        final,_=self.scan(d)
        if set(final)!=set(rows) or any(final[k][1]!=v for k,v in completed.items()):R.conflict()
        for sub in directories:pin(sub)
        return dict(ok=True,source_retained=True,verified_files=len(self.done),reused_files=self.reused,
                    copied_files=len(self.done)-self.reused,folders_created=self.created,destination=d,
                    bytes=bytecount,ignored_metadata=plan['ignored'],verified_sample=self.done[:5],
                    message='目录和副本逐个核对通过。原件仍在源盘。')
