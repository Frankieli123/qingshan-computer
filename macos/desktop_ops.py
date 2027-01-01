"""Locally approved document applications. Uses named AX actions, never synthesizes keystrokes."""
import sys,os,ctypes as c,time,stat,base64,subprocess,tempfile,secrets,json,re,plistlib
from pathlib import Path
from urllib.parse import urlsplit,unquote
import unicodedata
R=sys.modules['qs_reader']
L=sys.modules['qs_local']
A=sys.modules['qs_app_ops']
BUNDLES={
    "textedit":("com.apple.TextEdit","/System/Applications/TextEdit.app"),
    "preview":("com.apple.Preview","/System/Applications/Preview.app"),
    "calculator":("com.apple.calculator","/System/Applications/Calculator.app"),
    "pages":("com.apple.iWork.Pages","/Applications/Pages.app"),
    "numbers":("com.apple.iWork.Numbers","/Applications/Numbers.app"),
    "keynote":("com.apple.iWork.Keynote","/Applications/Keynote.app"),
    "siyuan":(A.SIYUAN,"/Applications/SiYuan.app"),
    "obsidian":("md.obsidian","/Applications/Obsidian.app")}
APP_INFO="""function run(argv){
  ObjC.import('AppKit');
  var q=$.NSRunningApplication.runningApplicationsWithBundleIdentifier($(argv[0]));
  if (Number(q.count)!==1) return '{}';
  var a=q.objectAtIndex(0);
  return JSON.stringify({pid:Number(a.processIdentifier),start:Number(a.launchDate.timeIntervalSince1970),
                         path:ObjC.unwrap(a.bundleURL.path)});
}"""
def run_fixed(args,timeout=7):
    if sys.platform!='darwin' or os.geteuid()==0:L.stop('UNAVAILABLE','请在 Mac 的当前用户环境中运行。')
    try:
        p=subprocess.run(args,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                   timeout=timeout,check=False,cwd='/',env={'PATH':'/usr/bin:/bin','HOME':str(Path.home())})
    except (OSError,subprocess.SubprocessError):L.stop('UNVERIFIED','系统调用未能核实，请检查 Mac 上的结果。')
    if p.returncode:L.stop('UNAVAILABLE','系统操作未完成，请检查应用和系统权限。')
    return p.stdout

def bundle(key):
    bid,where=BUNDLES[key]
    path=Path(where)
    try:
        st=path.lstat()
        if not stat.S_ISDIR(st.st_mode) or path.resolve()!=path:raise ValueError()
        ident=plistlib.loads((path/'Contents/Info.plist').read_bytes())['CFBundleIdentifier']
        if ident!=bid:raise ValueError()
    except Exception:L.stop('APP_NOT_AVAILABLE','未在支持位置找到匹配的应用。')
    return bid,where,R.version(st)
def instance(key):
    bid,path,version=bundle(key)
    obj=json.loads(run_fixed(['/usr/bin/osascript','-l','JavaScript','-e',APP_INFO,bid]))
    if obj.get('path')!=path or type(obj.get('pid')) is not int or obj['pid']<2 or not obj.get('start'):
        L.stop('NO_APP','请先打开该应用并选中要操作的普通文档窗口。')
    return obj['pid'],obj['start'],version

def public_web(url):
    if not isinstance(url,str) or not 1<len(url)<=1000 or not url.isascii() or any(ord(x)<33 or ord(x)>126 or x in '\\@"' for x in url):return False
    try:
        u=urlsplit(url)
        return (u.scheme=='https' and u.port in (None,443) and not u.username and not u.password
                and not u.query and not u.fragment and bool(re.fullmatch(r'(?:[a-z0-9][a-z0-9-]{0,62}\.)+[a-z]{2,24}',u.hostname or ''))
                and not u.hostname.endswith(('.internal','.localhost','.local','.lan','.home','.test','.invalid')))
    except ValueError:return False

def window_file(ax,window):
    value=ax.document(window)
    if not value:return None
    if value.startswith('/'):target=value
    else:
        u=urlsplit(value)
        if u.scheme!='file' or u.netloc not in ('','localhost') or u.query or u.fragment:return None
        target=unquote(u.path,errors='strict')
    if not target.startswith('/') or '\x00' in target or '/..' in target:return None
    return unicodedata.normalize('NFC',target)
def confirmed_document(r,ax,window,doc):
    # Only stat the previously authorized path, never a path supplied by an app.
    st=L.media(r,doc['path'],doc['expected_version'])
    target=L.local_path(r,doc['path'])
    if (not R.same(st,os.lstat(target)) or window_file(ax,window)!=unicodedata.normalize('NFC',target)):
        L.stop("DOCUMENT_MISMATCH","当前窗口与指定文件不一致，或应用未提供可核验路径。请先在本机选中正确的文稿。")

def focused(ax,pid,window=None):
    app=ax.own(ax.app(pid))
    ax.verify(app,pid)
    ax.timeout(app,.4)
    win=ax.get(app,'FocusedWindow')
    if not win or not ax.boolean(app,"Frontmost") or (window and not ax.equal(win,window)):return None
    ax.verify(win,pid)
    if ax.label(win,'Subrole')!='AXStandardWindow' or ax.boolean(win,'Modal') or ax.boolean(win,'Minimized'):return None
    return win

def verify_open(r,app,a,check):
    if permission_state()['accessibility'] is not True:return False
    try:
        ident=instance(app)
        ax=AX()
        try:
            for _ in range(6):
                check()
                w=focused(ax,ident[0])
                if w:
                    try:
                        confirmed_document(r,ax,w,a)
                        check()
                        if focused(ax,ident[0],w) and instance(app)==ident:return True
                    except R.Refused as err:
                        if err.info.get('code')!='DOCUMENT_MISMATCH':raise
                time.sleep(.15)
        finally:ax.close()
    except (OSError,ValueError,AttributeError,R.Refused):pass
    return False

OFFICE_APPS={'xlsx':'numbers','docx':'pages','pptx':'keynote'}

class Open:
    def __init__(self,r,check,kind):
        self.r=r
        self.check=check
        self.kind=kind
    def preview(self,a):
        self.check()
        if self.kind=='web_open':
            R.require(public_web(a['url']))
            note='请核对网站。只在系统默认浏览器中打开此页面。\n'+a['url']
            doc=None
            if 'path' in a:
                doc=Open(self.r,self.check,'desktop_open').preview(dict(a,action='reveal'))
                note+='\n同时在访达定位以下文件，不会上传。\n'+doc['argv'][-1]
            return L.form('打开网页',note,argv=['/usr/bin/open',a['url']],reveal=doc)
        if a['action']=='launch':
            bid,path,stamp=bundle(a['app'])
            return L.form('启动或切换','打开应用\n'+path,argv=['/usr/bin/open',path],stamp=stamp)
        st=L.media(self.r,a['path'],a['expected_version'])
        target=L.local_path(self.r,a['path'])
        if not R.same(st,os.lstat(target)):R.conflict()
        if a['action']=='reveal':
            return L.form('访达定位','在访达中显示文件\n'+target,argv=['/usr/bin/open','-R',target],stamp=R.version(st))
        ext=R.extension(a['path'].split('/')[-1])
        key=OFFICE_APPS.get(ext,'textedit' if ext in ('txt','md','tsv','csv','json') else 'preview')
        if ext in OFFICE_APPS:
            self.r.office(dict(path=a['path'],version=a['expected_version']))
        if key=='preview' and ext not in 'png jpg jpeg pdf heic gif tiff tif bmp'.split():R.policy()
        try:bid,path,stamp=bundle(key)
        except R.Refused:
            if ext not in OFFICE_APPS:raise
            L.stop("APP_NOT_AVAILABLE","未找到 "+R.DESKTOP_APPS[key]+"，仍可用 file_read 的 office 模式预览文字。")
        return L.form('打开文档',path+'\n打开\n'+target+'\n如已授权辅助功能，同时核对前台文稿路径，不返回正文。',app=key,argv=['/usr/bin/open','-a',path,target],stamp=(stamp,R.version(st)))
    def apply(self,a,display):
        if self.preview(a)!=display:R.conflict()
        self.check()
        if self.kind=='web_open':
            steps=[]
            if display['reveal']:
                run_fixed(display['reveal']['argv'])
                steps.append(dict(action='reveal',state='handed_off',path=a['path'],version=a['expected_version']))
                self.check()
            try:run_fixed(display['argv'])
            except (R.Refused,OSError):
                return dict(ok=False,steps=steps,code='WEB_OPEN_FAILED',error='网页打开请求未确认，先核对已执行步骤。')
            steps.append(dict(action='open_url',state='handed_off',expected_url=a['url']))
            return dict(ok=True,handoff=True,steps=steps,uploaded=False,web_verified=False,
                        message='请通过本机已授权的浏览器核对网址。未读取页面或上传文件。')
        run_fixed(display['argv'])
        if a.get('action')=='open' and verify_open(self.r,display['app'],a,self.check):
            return dict(ok=True,app=display['app'],verified='foreground_document',path=a['path'],version=a['expected_version'],
                        message='已核实前台窗口与请求的文稿路径和磁盘版本一致。')
        if a.get('action')=='launch':
            for i in range(8):
                self.check()
                try:
                    instance(a['app'])
                    return dict(ok=True,running=True,app=a['app'],message='已核实目标应用正在运行。')
                except R.Refused:time.sleep(.25)
        return dict(ok=True,handoff=True,message='系统已接收打开请求。尚未核实前台内容。')

# Memory management: every owned CF object belongs to this bounded inspection.
# Objects obtained from arrays remain borrowed until the inspection ends.
P=c.c_void_p
I=c.c_int
N=c.c_long
U=0x08000100
def bind(lib,name,t,*args):
    fn=getattr(lib,name);fn.restype=t;fn.argtypes=list(args)
    return fn

def permission_state():
    # Only check permission status, with no UI requests or screen contents.
    state=dict(accessibility=None,screen_capture=None)
    if sys.platform=='darwin':
        for attr,framework,probe in [('accessibility','ApplicationServices','AXIsProcessTrusted'),
                                     ('screen_capture','CoreGraphics','CGPreflightScreenCaptureAccess')]:
            try:
                lib=c.CDLL('/System/Library/Frameworks/'+framework+'.framework/'+framework)
                state[attr]=bool(bind(lib,probe,c.c_bool)())
            except (OSError,AttributeError):pass
    return state

class AX:
    def __init__(self):
        if sys.platform!='darwin':L.stop("UNAVAILABLE","需要 macOS。")
        self.objects=[]
        self.strings={}
        cf=c.CDLL('/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation')
        ax=c.CDLL('/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices')
        if not bind(ax,'AXIsProcessTrusted',c.c_bool)():
            L.stop('ACCESSIBILITY_REQUIRED','请在 Mac 的系统设置中检查晴山的辅助功能授权。')
        self.free=bind(cf,'CFRelease',None,P)
        self.kind=bind(cf,'CFGetTypeID',c.c_ulong,P)
        self.array=bind(cf,'CFArrayGetTypeID',c.c_ulong)()
        self.booltype=bind(cf,'CFBooleanGetTypeID',c.c_ulong)()
        self.string=bind(cf,'CFStringGetTypeID',c.c_ulong)()
        self.equal=bind(cf,'CFEqual',c.c_bool,P,P)
        self.cfr=bind(cf,'CFRetain',P,P)
        self.valbool=bind(cf,'CFBooleanGetValue',c.c_bool,P)
        self.count=bind(cf,'CFArrayGetCount',N,P)
        self.at=bind(cf,'CFArrayGetValueAtIndex',P,P,N)
        self.make=bind(cf,'CFStringCreateWithCString',P,P,c.c_char_p,c.c_uint)
        self.bytes=bind(cf,'CFStringGetCString',c.c_bool,P,P,N,c.c_uint)
        self.app=bind(ax,'AXUIElementCreateApplication',P,I)
        self.attr=bind(ax,'AXUIElementCopyAttributeValue',I,P,P,c.POINTER(P))
        self.set=bind(ax,'AXUIElementSetAttributeValue',I,P,P,P)
        self.act=bind(ax,'AXUIElementPerformAction',I,P,P)
        self.pid=bind(ax,'AXUIElementGetPid',I,P,c.POINTER(I))
        self.timeout=bind(ax,'AXUIElementSetMessagingTimeout',I,P,c.c_float)
        self.cf=cf
    def own(self,v):
        if v:self.objects.append(v)
        return v
    def close(self):
        while self.objects:self.free(self.objects.pop())
    def text(self,s):
        if s not in self.strings:self.strings[s]=self.own(self.make(None,s.encode(),U))
        return self.strings[s]
    def get(self,obj,field):
        ref=P()
        if obj and self.attr(obj,self.text('AX'+field),c.byref(ref))==0:return self.own(ref.value)
    def label(self,obj,key):
        v=self.get(obj,key)
        if v and self.kind(v)==self.string:
            b=c.create_string_buffer(1024)
            if self.bytes(v,b,len(b),U):
                return ''.join(ch for ch in b.value.decode() if ch.isprintable())[:140]
        return ''
    def document(self,window):
        val=self.get(window,"Document")
        if val and self.kind(val)==self.string:
            data=c.create_string_buffer(16384)
            if self.bytes(val,data,len(data),U):return data.value.decode('utf-8')
        return None

    def boolean(self,obj,key):
        val=self.get(obj,key)
        return bool(val and self.kind(val)==self.booltype and self.valbool(val))
    def children(self,obj):
        v=self.get(obj,'Children')
        if v and self.kind(v)==self.array:
            if self.count(v)>80:self.incomplete=True
            for i in range(min(80,self.count(v))):
                item=self.at(v,i)
                if item:yield item
    def verify(self,obj,pid):
        v=I()
        if not obj or self.pid(obj,c.byref(v))!=0 or v.value!=pid:R.conflict()
    def image(self,pid,title,check):
        cg=c.CDLL('/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics')
        if not bind(cg,'CGPreflightScreenCaptureAccess',c.c_bool)():L.stop("SCREEN_PERMISSION","未授予屏幕录制权限，可改用仅控件模式。")
        items=self.own(bind(cg,'CGWindowListCopyWindowInfo',P,c.c_uint,c.c_uint)(1|16,0))
        if not items:R.conflict()
        data=self.own(bind(self.cf,'CFPropertyListCreateData',P,P,P,N,c.c_ulong,P)(None,items,200,0,None))
        if not data:R.conflict()
        raw=bind(self.cf,'CFDataGetBytePtr',P,P)(data)
        length=bind(self.cf,'CFDataGetLength',N,P)(data)
        rows=[w for w in plistlib.loads(c.string_at(raw,length)) if w.get('kCGWindowOwnerPID')==pid and w.get('kCGWindowLayer')==0]
        if not title or len(rows)!=1 or rows[0].get('kCGWindowName')!=title:R.conflict()
        win=rows[0]['kCGWindowNumber']
        if type(win) is not int or win<=0:R.conflict()
        with tempfile.TemporaryDirectory() as folder:
            out=Path(folder)/'view.jpg'
            check()
            run_fixed(['/usr/sbin/screencapture','-x','-o','-t','jpg','-l',str(win),str(out)])
            run_fixed(['/usr/bin/sips','-Z','1000','-s','formatOptions','55',str(out)])
            check()
            if not 0<out.stat().st_size<245760:L.stop("IMAGE_SIZE","画面超出限制，请改用控件视图。")
            return base64.b64encode(out.read_bytes()).decode()

# Only actions of visible document controls. Modal sheets are never traversed.
SAFE_BUTTON=re.compile(r'^(?:Next Page|Previous Page|Zoom In|Zoom Out|Actual Size|Thumbnails|Rotate Left|Rotate Right|下一页|上一页|放大|缩小|实际大小|缩略图|向左旋转|向右旋转)$',re.I)
CALC=re.compile(r'^(?:[0-9+−=.,%×÷*/±-]|AC|C|Clear|All Clear|Add|Equals|Subtract|Divide|Multiply|加|减|乘|除|等于|清除|全部清除|小数点)$',re.I)
RISK=re.compile('password|passcode|login|unlock|authentication|credential|token|sign in|授权|密码|口令|凭据|密钥|验证|登录',re.I)
MENU={'zoom_in':('Zoom In','放大'),'zoom_out':('Zoom Out','缩小'),'select_all':('Select All','全选'),
      'export_pdf':('Export as PDF…','Export as PDF...','导出为PDF…','导出为 PDF…','导出为 PDF...','导出为PDF...')}
def inspect_ui(ax,key,pid,check):
    ax.incomplete=False
    app=ax.own(ax.app(pid))
    ax.verify(app,pid)
    ax.timeout(app,.35)
    window=ax.get(app,'FocusedWindow') or ax.get(app,'MainWindow')
    if not window:L.stop('NO_WINDOW','目标应用没有可用的文稿窗口。')
    ax.verify(window,pid)
    title=ax.label(window,'Title')
    if (ax.label(window,'Subrole')!='AXStandardWindow' or ax.boolean(window,'Modal') or
             ax.boolean(window,'Minimized') or RISK.search(title)):
        L.stop('MANUAL','窗口已最小化，或需要本人处理。')
    nodes=[window]
    rows=[dict(element=0,role='window',label=title,actions=['raise'])]
    close=ax.get(window,'CloseButton')
    if close and ax.boolean(close,'Enabled'):rows[0]['actions'].append('close')
    pending=[(window,0)]
    visited=0
    until=time.monotonic()+6
    truncated=False
    while pending:
        visited+=1
        if visited>210 or time.monotonic()>until or len(nodes)>=145:
            truncated=True
            break
        obj,depth=pending.pop()
        if visited%12==1:check()
        role=ax.label(obj,'Role')
        sub=ax.label(obj,'Subrole')
        if role in ('AXSheet','AXDialog','AXPopover') or sub in ('AXSecureTextField','AXDialog','AXSystemDialog'):
            L.stop('MANUAL','存在对话框或受保护的输入框，请由本人处理。')
        if role in ('AXButton','AXScrollBar','AXTextArea','AXCheckBox','AXPopUpButton','AXTextField','AXRadioButton','AXSlider','AXTabGroup'):
            ax.verify(obj,pid)
            label=ax.label(obj,'Title') or ax.label(obj,'Description')
            if RISK.search(label):L.stop('MANUAL','检测到敏感控件，请在本机操作。')
            actions=[]
            if ax.boolean(obj,'Enabled'):
                if role=='AXButton' and (SAFE_BUTTON.fullmatch(label) or key=='calculator' and CALC.fullmatch(label)):actions=['press']
                if role=='AXScrollBar':actions=['increment','decrement']
                if role=='AXTextArea' and key=='textedit' and ax.boolean(obj,'Focused'):actions=['insert']
            rows.append(dict(element=len(nodes),role=role[2:],label=label,actions=actions))
            nodes.append(obj)
        if depth>=10 and role not in ('AXTextArea','AXTextField','AXStaticText','AXWebArea'):
            if next(ax.children(obj),None):truncated=True
        if depth<10 and role not in ('AXTextArea','AXTextField','AXStaticText','AXWebArea'):
            pending.extend((x,depth+1) for x in reversed(list(ax.children(obj))))
    menus={}
    if key in ('textedit','preview'):
        bar=ax.get(app,'MenuBar')
        for top in ax.children(bar):
            if ax.label(top,'Title') not in ('File','Edit','View','文件','编辑','显示','视图'):continue
            for menu in ax.children(top):
                for opt in ax.children(menu):
                    name=ax.label(opt,'Title')
                    for cmd,values in MENU.items():
                        if name in values and ax.boolean(opt,'Enabled'):
                            ax.verify(opt,pid)
                            menus[cmd]=opt
        rows[0]['actions'].extend(sorted(menus))
    return rows,nodes,menus,close,truncated or ax.incomplete

class Window:
    def __init__(self,manager,check,kind,epoch,reader):
        self.r=reader
        self.manager=manager
        self.check=check
        self.kind=kind
        self.epoch=epoch

    def preview(self,a):
        self.check()
        if self.kind=='window_inspect':
            k=a['app']
            if a.get('image') and k not in ('preview','textedit'):R.policy()
            inst=instance(k)
            doc=None
            line=''
            if 'path' in a:
                doc=dict(path=a['path'],expected_version=a['expected_version'])
                L.media(self.r,doc['path'],doc['expected_version'])
                line='\n仅限文稿 '+L.local_path(self.r,doc['path'])
            return L.form('允许查看','仅查看 '+R.DESKTOP_APPS[k]+' 当前的普通文档窗口。请先核对窗口并移开敏感内容。\n将返回窗口标题和控件名称'+
                ('，以及该文档窗口的一张截图。' if a.get('image') else '。不截屏，不获取正文。')+line,identity=inst,doc=doc)
        record=self.manager.snapshot
        if not record or record['ref']!=a['snapshot'] or time.monotonic()>record['until'] or record['epoch']!=self.epoch:
            L.stop('STALE_WINDOW','窗口快照过期，请重新查看窗口。')
        k=record['app']
        doc=record.get('doc')
        if doc:L.media(self.r,doc['path'],doc['expected_version'])
        if instance(k)!=record['identity']:R.conflict()
        n=a['element'];cmd=a['action']
        rows=record['rows']
        if n>=len(rows) or cmd not in rows[n]['actions']:R.policy()
        labels=dict(raise_window='切换窗口',close='关此窗口',press='点击',increment='向后滚动',decrement='向前滚动',insert='插入文字',
                    zoom_in='放大',zoom_out='缩小',select_all='全选',export_pdf='打开导出面板')
        label=labels['raise_window' if cmd=='raise' else cmd]
        return L.form(label,'应用 '+R.DESKTOP_APPS[k]+'\n窗口 '+rows[0]['label']+('\n文稿 '+L.local_path(self.r,doc['path']) if doc else '')+'\n操作 '+label+' · '+rows[n]['label']+
            ('\n将替换文稿中的当前选择。请核对下列文本\n'+a['text'] if cmd=='insert' else ''),snapshot=a['snapshot'])

    def apply(self,a,display):
        if self.preview(a)!=display:R.conflict()
        manager=self.manager
        old=manager.snapshot
        observing=self.kind=='window_inspect'
        k=a['app'] if observing else old['app']
        ident=display['identity'] if observing else old['identity']
        doc=display.get('doc') if observing else old.get('doc')
        ax=AX()
        try:
            rows,nodes,menus,close,truncated=inspect_ui(ax,k,ident[0],self.check)
            self.check()
            if instance(k)!=ident:R.conflict()
            if doc:confirmed_document(self.r,ax,nodes[0],doc)
            if observing:
                reply=dict(ok=True,app=k,elements=rows,truncated=truncated,expires_seconds=120)
                if doc:reply.update(verified='document_path',path=doc['path'],version=doc['expected_version'])
                if a.get("image"):
                    if truncated:L.stop('INCOMPLETE','控件树未完全核验，请使用无截图模式。')
                    reply['_image']=ax.image(ident[0],rows[0]['label'],self.check)
                    if instance(k)!=ident:R.conflict()
                    again=inspect_ui(ax,k,ident[0],self.check)
                    if doc:confirmed_document(self.r,ax,again[1][0],doc)
                    if again[-1] or rows!=again[0] or not ax.equal(again[1][0],nodes[0]):R.conflict()
                self.check()
                reply['snapshot']=secrets.token_hex(16)
                manager.clear_snapshot()
                manager.snapshot=dict(ref=reply['snapshot'],doc=doc,epoch=self.epoch,app=k,identity=ident,rows=rows,truncated=truncated,
                    until=time.monotonic()+120,free=ax.free,nodes=[ax.cfr(n) for n in nodes])
                return reply
            cmd=a['action'];n=a['element']
            if truncated!=old['truncated'] or rows!=old['rows'] or n>=len(nodes) or not ax.equal(old['nodes'][0],nodes[0]) or not ax.equal(old['nodes'][n],nodes[n]):R.conflict()
            if time.monotonic()>old['until']:R.conflict()
            manager.clear_snapshot()
            obj=menus.get(cmd,close if cmd=='close' else nodes[n])
            ax.verify(obj,ident[0])
            self.check()
            if doc:confirmed_document(self.r,ax,nodes[0],doc)
            if cmd=='insert':
                code=ax.set(obj,ax.text('AXSelectedText'),ax.text(a['text']))
            else:
                action={'raise':'AXRaise','increment':'AXIncrement','decrement':'AXDecrement'}.get(cmd,'AXPress')
                code=ax.act(obj,ax.text(action))
            if code!=0:L.stop('NOT_VERIFIED','系统未确认该动作，先查看实际结果，不要重复执行。')
            self.check()
            # AX success alone is not proof of application state.
            time.sleep(.25)
            self.check()
            if cmd=='raise' and focused(ax,ident[0],nodes[0]):
                if doc:confirmed_document(self.r,ax,nodes[0],doc)
                if instance(k)==ident:return dict(ok=True,verified='foreground',action=cmd)
            if cmd=='close':
                app=ax.own(ax.app(ident[0]))
                windows=ax.get(app,'Windows')
                if windows and ax.kind(windows)==ax.array and all(not ax.equal(nodes[0],ax.at(windows,i)) for i in range(ax.count(windows))):
                    return dict(ok=True,window_closed=True)
            return dict(ok=True,handoff=True,dispatched=True,action=cmd,
                        message='已提交控件动作。请在本机完成导出并核对文件。' if cmd=='export_pdf' else '系统已接收。请重新查看窗口核实结果，不要重复操作。')
        finally:ax.close()
