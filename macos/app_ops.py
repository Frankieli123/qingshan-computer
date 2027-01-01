"""SiYuan and selected standalone GUI bundles on the current Mac.

The caller owns the local approval UI. Only an unmodified preview generated on
this machine may be applied. No path, command or executable comes from an RPC.
The only bundle content read is Contents/Info.plist.
"""
import contextlib
import functools
import hashlib
import json
import math
import os
from pathlib import Path
import plistlib
import pwd
import stat
import subprocess
import sys
import time
import unicodedata

SIYUAN = 'org.b3log.siyuan'
# Exact Info.plist CFBundleIdentifier -> accepted installation basenames.
# No broad discovery of utilities, security tools, browsers or system apps.
SUPPORTED = {
    SIYUAN: ('SiYuan', '思源笔记', '思源'),
    'md.obsidian': ('Obsidian',),
    'notion.id': ('Notion',),
    'abnerworks.Typora': ('Typora',),
    'com.logseq.logseq': ('Logseq',),
    'net.cozic.joplin-desktop': ('Joplin',),
    'com.bear-writer': ('Bear',),
    'org.videolan.vlc': ('VLC',),
    'com.colliderli.iina': ('IINA',),
    'org.handbrake.HandBrake': ('HandBrake',),
    'org.audacityteam.audacity': ('Audacity',),
    'com.spotify.client': ('Spotify',),
    'com.figma.Desktop': ('Figma',),
    'com.bohemiancoding.sketch3': ('Sketch',),
    'org.gimp.gimp-2.10': ('GIMP', 'GIMP-2.10'),
    'org.gimp.gimp-3.0': ('GIMP', 'GIMP-3.0'),
    'org.inkscape.Inkscape': ('Inkscape',),
    'org.kde.krita': ('krita','Krita'),
    'org.blenderfoundation.blender': ('Blender',),
    'org.libreoffice.script': ('LibreOffice',),
    'com.tencent.xinWeChat': ('WeChat', '微信'),
    'com.tencent.qq': ('QQ',),
    'com.electron.lark': ('Lark', 'Feishu', '飞书'),
    'com.bytedance.macos.feishu': ('Feishu', '飞书'),
    'org.telegram.desktop': ('Telegram', 'Telegram Desktop'),
    'ru.keepcoder.Telegram': ('Telegram',),
    'com.hnc.Discord': ('Discord',),
    'com.tinyspeck.slackmacgap': ('Slack',),
    'net.whatsapp.WhatsApp': ('WhatsApp',),
    'com.openai.chat': ('ChatGPT',),
    'com.anthropic.claudefordesktop': ('Claude',),
    'com.xmind.xmind.vana.app': ('Xmind', 'XMind'),
    'com.omnigroup.OmniGraffle7': ('OmniGraffle',),
    'com.sublimetext.4': ('Sublime Text',),
    'com.microsoft.VSCode': ('Visual Studio Code',),
    'com.postmanlabs.mac': ('Postman',),
    'com.todesktop.230313mzl4w4u92': ('Cursor',),
    'com.aone.keka': ('Keka',),
    'com.tinyapp.TablePlus': ('TablePlus',),
}
# A deliberately smaller list for the exceptional, locally confirmed force
# quit operation. No system, security, remote-access or helper processes.
FORCE_SUPPORTED = frozenset({
    SIYUAN, 'md.obsidian', 'notion.id', 'abnerworks.Typora',
    'com.logseq.logseq', 'net.cozic.joplin-desktop', 'com.bear-writer',
    'org.videolan.vlc', 'com.colliderli.iina', 'org.handbrake.HandBrake',
    'org.audacityteam.audacity', 'com.spotify.client', 'com.figma.Desktop',
    'com.bohemiancoding.sketch3', 'org.gimp.gimp-2.10', 'org.gimp.gimp-3.0',
    'org.inkscape.Inkscape', 'org.kde.krita', 'org.blenderfoundation.blender',
    'org.libreoffice.script', 'com.xmind.xmind.vana.app',
})
# Never take arbitrary workspace paths from a configuration file.
_DATA = (
    ('SiYuan', 'workspace'),
    ('Library/Application Support/SiYuan', 'support'),
    ('.siyuan', 'state'),
    ('Library/Preferences/org.b3log.siyuan.plist', 'plist'),
    ('Library/Saved Application State/org.b3log.siyuan.savedState', 'folder'),
    ('Library/Caches/org.b3log.siyuan', 'folder'),
    ('Library/Caches/org.b3log.siyuan.ShipIt', 'folder'),
    ('Library/HTTPStorages/org.b3log.siyuan', 'folder'),
    ('Library/WebKit/org.b3log.siyuan', 'folder'),
)
_DIR = os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_DIRECTORY
_READ = os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK
_MAX_FILES = 120000
_MAX_BYTES = 32 * 1024**3
_MAX_DEPTH = 96
_CHANGED = '清单中的项目或版本已经变化，请重新查看并确认。'
_DENIED = '本机没有足够权限，或应用不符合独立卸载条件。请用访达或应用自带的卸载程序。'
_LOCKED = '所选应用仍在运行或无法确认已退出，请在 Mac 完全退出该应用后重试。'
_INVALID = '应用参数无效，请重新选择应用。'
_LIMIT = '项目超过本机单次处理限制，请在访达中处理。'
_BAD_DATA = '思源数据位置未通过本机核验，已停止处理。请先在 Mac 核对工作区。'


class AppError(Exception):
    pass


def _require(test, message=_DENIED):
    if not test:
        raise AppError(message)


class _Cancelled(BaseException):
    """Do not let a caller's revocation signal become a recoverable I/O error."""


def _boundary(fn):
    @functools.wraps(fn)
    def invoke(*args, **kw):
        try:
            return fn(*args, **kw)
        except _Cancelled as exc:
            raise exc.args[0] from None
        except OSError:
            raise AppError(_DENIED) from None
    return invoke


def _actual_locations():
    _require(sys.platform == 'darwin' and os.getuid() == os.geteuid() != 0)
    home = Path(pwd.getpwuid(os.getuid()).pw_dir)
    _require(home.parent == Path('/Users') and home.name not in ('Shared', 'Guest', '..'))
    return home, Path('/Applications')


def _stat(fd, name):
    return os.stat(name, dir_fd=fd, follow_symlinks=False)


def _id(st):
    return st.st_dev, st.st_ino, st.st_mode, st.st_uid, st.st_gid


def _marker(st):
    return _id(st) + (st.st_nlink, st.st_size, st.st_mtime_ns, st.st_ctime_ns)


def _digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=True, separators=(',', ':')).encode()).hexdigest()


@contextlib.contextmanager
def _open(parent, name, st):
    fd = os.open(name, _DIR, dir_fd=parent)
    try:
        _require(_marker(os.fstat(fd)) == _marker(st), _CHANGED)
        yield fd
    finally:
        os.close(fd)


@contextlib.contextmanager
def _directory(path, device):
    """Hold all ancestors pinned from /, so a renamed parent invalidates work."""
    _require(path.is_absolute() and path.anchor == '/' and '..' not in path.parts)
    with contextlib.ExitStack() as stack:
        fd = os.open('/', _DIR)
        stack.callback(os.close, fd)
        boot = os.fstat(fd).st_dev
        chain = []
        for part in path.parts[1:]:
            st = _stat(fd, part)
            _require(st.st_dev in (boot, device) and stat.S_ISDIR(st.st_mode))
            chain.append((fd, part, _id(st)))
            fd = stack.enter_context(_open(fd, part, st))
        _require(os.fstat(fd).st_dev == device)
        yield fd, chain


def _writable(fd,checked_path=None):
    if os.access in os.supports_dir_fd:
        _require(os.access('.', os.X_OK | os.W_OK, dir_fd=fd))
    elif checked_path is not None:
        # Some macOS Python 3.9 builds lack faccessat. /Applications is
        # normally root:admin; use the real user's groups and ACLs.
        stable=_id(os.fstat(fd))
        _require(_id(os.lstat(checked_path))==stable and
                 os.access(checked_path,os.W_OK|os.X_OK) and
                 _id(os.lstat(checked_path))==stable)
    else:
        st = os.fstat(fd)
        _require(st.st_uid == os.getuid() and st.st_mode & 0o300 == 0o300)


def _component(fd, name, device, test):
    st = _stat(fd, name)
    _require(st.st_dev == device and test(st.st_mode))
    return st


def _plist(bundle, device):
    st = _component(bundle, 'Contents', device, stat.S_ISDIR)
    with _open(bundle, 'Contents', st) as fd:
        before = _component(fd, 'Info.plist', device, stat.S_ISREG)
        _require(before.st_nlink == 1 and 0 < before.st_size <= 2097152)
        with os.fdopen(os.open('Info.plist', _READ, dir_fd=fd), 'rb') as f:
            _require(_marker(os.fstat(f.fileno())) == _marker(before), _CHANGED)
            raw = f.read(2097153)
            _require(len(raw) == before.st_size and _marker(os.fstat(f.fileno())) == _marker(before), _CHANGED)
        try:
            p = plistlib.loads(raw)
        except Exception:
            raise AppError(_DENIED) from None
        _require(type(p) is dict and p.get('CFBundlePackageType') == 'APPL')
        bundle_id = p.get('CFBundleIdentifier')
        _require(type(bundle_id) is str and bundle_id in SUPPORTED)
        executable = p.get('CFBundleExecutable')
        _require(type(executable) is str and executable not in ('', '.', '..') and '/' not in executable
                 and '\x00' not in executable)
        _require(not any(p.get(k) for k in ('LSUIElement','LSBackgroundOnly','SMPrivilegedExecutables','LSRequiresNativeExecutionOnly')))
        if bundle_id == SIYUAN:
            _require(executable.casefold() == 'siyuan')
        binary = _component(fd,'MacOS',device,stat.S_ISDIR)
        with _open(fd,'MacOS',binary) as macos:
            program = _component(macos,executable,device,stat.S_ISREG)
            _require(program.st_mode & 0o111 and not program.st_mode & 0o6000)
        return bundle_id, _digest([_marker(before),_marker(program),hashlib.sha256(raw).hexdigest()])


def _workspace(fd, device):
    try:
        _component(fd,'data',device,stat.S_ISDIR)
        st = _component(fd,'conf',device,stat.S_ISDIR)
        with _open(fd,'conf',st) as conf:
            _component(conf,'conf.json',device,stat.S_ISREG)
        return True
    except FileNotFoundError:
        return False


def _recognized(fd, kind, device):
    if kind == 'folder':
        return True
    if _workspace(fd,device):
        return True
    if kind == 'workspace':
        return False
    keys = ('Local Storage','Session Storage','IndexedDB','GPUCache','Code Cache','Cache','Crashpad') if kind == 'support' else (
        'workspace.json','workspaces.json','conf.json','appearance.json','windowState.json','window-state.json')
    for key in keys:
        try:
            _component(fd,key,device,stat.S_ISDIR if kind == 'support' else stat.S_ISREG)
            return True
        except FileNotFoundError:
            continue
    return False


# Fixed program and identifier from the local allowlist. No user scripts,
# shell commands, process arguments, browser or inter-app automation.
_RUNNING_QUERY = """function run(argv) {
  ObjC.import('AppKit');
  var matches = $.NSRunningApplication.runningApplicationsWithBundleIdentifier($(argv[0]));
  return (Number(matches.count) === 0) ? 'closed' : 'active';
}"""


def _check_idle(bundle_id):
    _require(bundle_id in SUPPORTED)
    try:
        proc = subprocess.run(['/usr/bin/osascript','-l','JavaScript','-e',_RUNNING_QUERY,bundle_id],
                              stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                              timeout=6, check=False,env={'PATH':'/usr/bin:/bin'})
        _require(proc.returncode == 0 and proc.stdout.strip() == b'closed',_LOCKED)
        if bundle_id == SIYUAN:
            kernel = subprocess.run(['/usr/bin/pgrep','-ix','(siyuan|siyuan-kernel|siyuan helper.*)'],
                                    stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                                    timeout=5,check=False,env={'PATH':'/usr/bin:/bin'})
            _require(kernel.returncode == 1,_LOCKED)
    except (OSError,subprocess.SubprocessError):
        raise AppError(_LOCKED) from None


class AppOps:
    def __init__(self,home,check):
        self.home = Path(home)
        self.check = check
        self.last_result = None

    def _live(self):
        try:
            self.check()
        except Exception as exc:
            raise _Cancelled(exc) from None

    def _start(self):
        self._live()
        actual, self.apps = _actual_locations()
        _require(self.home == actual and self.home.name != '..')
        st = self.home.lstat()
        _require(st.st_uid == os.getuid() and stat.S_ISDIR(st.st_mode) and
                 st.st_dev == self.home.parent.lstat().st_dev)
        self.device = st.st_dev

    def _catalog(self, scope):
        _require(scope in ('user','system'), _INVALID)
        root = self.home/'Applications' if scope == 'user' else self.apps
        result = []
        known = {name.casefold()+'.app' for names in SUPPORTED.values() for name in names}
        with _directory(root,self.device) as (parent,chain):
            _writable(parent,root)
            for name in sorted(os.listdir(parent)):
                if name.casefold() not in known:
                    continue
                self._live()
                try:
                    st = _component(parent,name,self.device,stat.S_ISDIR)
                    _require(st.st_uid == os.getuid())
                    with _open(parent,name,st) as bundle:
                        _writable(bundle)
                        bundle_id, info = _plist(bundle,self.device)
                        _require(name[:-4].casefold() in {n.casefold() for n in SUPPORTED[bundle_id]})
                        ver = _digest([scope, name, _id(os.fstat(parent)),_marker(st),info])
                        result.append((root/name,dict(name=name[:-4],bundle_id=bundle_id,scope=scope,version=ver,
                                                       data_only=False,supports_data=(bundle_id==SIYUAN))))
                except (OSError,AppError):
                    continue
        return result

    def _all(self):
        pairs=[]
        for scope in ('user','system'):
            try:
                pairs.extend(self._catalog(scope))
            except (OSError,AppError):
                continue
        # No independently removable copy. Only an independently verified
        # personal workspace can offer a distinct data-only action.
        if not any(row['bundle_id']==SIYUAN for _,row in pairs):
            for suffix in ('SiYuan','Library/Application Support/SiYuan'):
                path=self.home/suffix
                try:
                    with _directory(path.parent,self.device) as (parent,_):
                        st=_component(parent,path.name,self.device,stat.S_ISDIR)
                        _require(st.st_uid==os.getuid())
                        _writable(parent,path.parent)
                        with _open(parent,path.name,st) as fd:
                            _require(_workspace(fd,self.device))
                            _writable(fd)
                        ver=_digest(['workspace-only',str(path),_id(os.fstat(parent)),_marker(st)])
                    pairs.append((None,dict(name='思源笔记（仅本机数据）',scope='user',bundle_id=SIYUAN,
                                            note='未找到当前账户可直接卸载的思源应用包。此项只处理本机数据，不移除应用。',
                                            data_only=True,supports_data=True,version=ver)))
                    break
                except (OSError,AppError):
                    continue
        return pairs

    @_boundary
    def list_apps(self,query=''):
        self._start()
        _require(type(query) is str and len(query)<=100, _INVALID)
        needle = unicodedata.normalize('NFKC',query).strip().casefold()
        rows = []
        for _,app in self._all():
            labels = SUPPORTED[app['bundle_id']]+(app['bundle_id'],app['name'])
            if any(needle in s.casefold() for s in labels):
                rows.append(dict(app,supports_quit=not app['data_only'],
                                 supports_force_quit=not app['data_only'] and app['bundle_id'] in FORCE_SUPPORTED))
        self._live()
        return dict(ok=True,apps=rows, supported='仅显示已支持、当前账户可写的第三方独立应用，应用包可申请正常退出；部分独立应用支持另行本机确认的强制退出。系统应用、浏览器、安全工具和需专用卸载器的应用不在此列。仅思源可另选移除已识别的本机数据。',
                    supported_count=len(SUPPORTED))

    def _plan(self,bundle_id,scope,expected_version,include_data):
        self._start()
        _require(type(bundle_id) is str and bundle_id in SUPPORTED and type(scope) is str and
                 scope in ('user','system') and type(expected_version) is str and len(expected_version)==64
                 and type(include_data) is bool,_INVALID)
        _require(not include_data or bundle_id == SIYUAN,'此应用只支持移除应用本身。')
        choices = [(path,row) for path,row in self._all() if row['scope']==scope and row['bundle_id']==bundle_id
                   and row['version']==expected_version]
        _require(len(choices)==1,_CHANGED)
        app,row = choices[0]
        _require(include_data or not row['data_only'],'当前仅匹配到思源本机工作区，请明确选择移除本机数据。')
        _check_idle(bundle_id)
        self.count = self.bytes = self.files = 0
        self.digest = hashlib.sha256()
        items = []
        paths = [(app,'app')] if app is not None else []
        if include_data:
            paths.extend((self.home/path,kind) for path,kind in _DATA)
        for path,kind in paths:
            self._live()
            present=False
            try:
                with _directory(path.parent,self.device) as (parent,chain):
                    st = _stat(parent,path.name)
                    present=True
                    _require(st.st_dev==self.device and st.st_uid==os.getuid(),_BAD_DATA)
                    _writable(parent,path.parent)
                    if kind == 'plist':
                        _require(stat.S_ISREG(st.st_mode) and st.st_nlink==1,_BAD_DATA)
                    else:
                        _require(stat.S_ISDIR(st.st_mode),_BAD_DATA)
                        with _open(parent,path.name,st) as folder:
                            if kind=='app':
                                current_id,info = _plist(folder,self.device)
                                ver = _digest([scope,path.name,_id(os.fstat(parent)),_marker(st),info])
                                _require(current_id==bundle_id and expected_version==ver,_CHANGED)
                            else:
                                _require(_recognized(folder,kind,self.device),
                                         '未识别 ~/.siyuan 中的旧版配置，请先在 Mac 核对该目录。'
                                         if kind=='state' else _BAD_DATA)
                    anchor = _id(os.fstat(parent))
                    self.digest.update(bytes.fromhex(_digest([str(path),kind,anchor])))
                    tree = self._tree(parent,path.name,st,0)
                    items.append((path,anchor,tree))
            except FileNotFoundError:
                if kind=='app' or present:
                    raise AppError(_CHANGED) from None
                continue
        _require(items and (not row['data_only'] or any(
            i[0] in (self.home/'SiYuan',self.home/'Library/Application Support/SiYuan') for i in items)),_CHANGED)
        self._live()
        return dict(label=row['name'],bundle_id=bundle_id,scope=scope,version=expected_version,
                    include_data=include_data,data_only=row['data_only'],paths=[str(t[0]) for t in items],
                    files=self.files,bytes=self.bytes,fingerprint=self.digest.hexdigest()),items

    def _tree(self,parent,name,st,depth):
        self.count+=1
        _require(self.count<=_MAX_FILES and depth<=_MAX_DEPTH,_LIMIT)
        if self.count%64==0:
            self._live()
        _require(st.st_dev==self.device and st.st_uid==os.getuid())
        _require(not getattr(st,'st_flags',0)&(getattr(stat,'UF_IMMUTABLE',2)|getattr(stat,'SF_IMMUTABLE',131072)))
        marker = _marker(st)
        self.digest.update(bytes.fromhex(_digest([depth,name,marker])))
        children = None
        if stat.S_ISDIR(st.st_mode):
            children=[]
            with _open(parent,name,st) as fd:
                _writable(fd)
                entries=[]
                with os.scandir(fd) as it:
                    for entry in it:
                        entries.append(entry.name)
                        _require(len(entries)+self.count<=_MAX_FILES,_LIMIT)
                        if len(entries)%128==0: self._live()
                for leaf in sorted(entries):
                    children.append(self._tree(fd,leaf,_stat(fd,leaf),depth+1))
                _require(_marker(os.fstat(fd))==marker,_CHANGED)
        else:
            _require(stat.S_ISLNK(st.st_mode) or (stat.S_ISREG(st.st_mode) and st.st_nlink==1))
            self.files+=1
            self.bytes+=st.st_size
            _require(self.bytes<=_MAX_BYTES,_LIMIT)
        return name,marker,children

    @_boundary
    def preview(self,bundle_id,scope,expected_version,include_data=False):
        return self._plan(bundle_id,scope,expected_version,include_data)[0]

    def _delete(self,parent,chain,tree):
        name,marker,children=tree
        st=_stat(parent,name)
        _require(_marker(st)==marker,_CHANGED)
        if children is not None:
            with _open(parent,name,st) as fd:
                childchain=chain+[(parent,name,_id(st))]
                for child in children:
                    self._delete(fd,childchain,child)
        self._live()
        for fd,leaf,key in chain:
            _require(_id(_stat(fd,leaf))==key,_CHANGED)
        last=_stat(parent,name)
        if children is None:
            _require(_marker(last)==marker,_CHANGED)
            os.unlink(name,dir_fd=parent)
            self.last_result['removed_files']+=1
        else:
            _require(_id(last)==_id(st),_CHANGED)
            os.rmdir(name,dir_fd=parent)
            self.last_result['removed_dirs']+=1
        self.last_result['partial']=True

    @_boundary
    def apply(self,bundle_id,scope,expected_version,include_data,preview):
        self.last_result=dict(ok=False,partial=False,removed_files=0,removed_dirs=0,removed_items=0)
        try:
            current,items=self._plan(bundle_id,scope,expected_version,include_data)
            _require(type(preview) is dict and current==preview,_CHANGED)
            for path,anchor,tree in items:
                _check_idle(bundle_id)
                with _directory(path.parent,self.device) as (parent,chain):
                    _require(_id(os.fstat(parent))==anchor,_CHANGED)
                    self._delete(parent,chain,tree)
                    try:
                        _stat(parent,path.name)
                    except FileNotFoundError:
                        self.last_result['removed_items']+=1
                    else:
                        raise AppError(_CHANGED)
            self.last_result.update(ok=True,partial=False)
        except (AppError,OSError) as exc:
            error=str(exc) if isinstance(exc,AppError) else _DENIED
            self.last_result['error']=('部分项目已永久移除。请先在 Mac 核对剩余项目。' if self.last_result['partial'] else '')+error
        return dict(self.last_result)

# A fixed AppKit operation. The application must be the catalogued bundle,
# and the instance (PID + launch time) must still be the one approved locally.
# Never execute application-supplied text, launch a new app, target a PID
# supplied by the caller, or operate on service/helper processes.
_QUIT_QUERY = """function run(argv) {
  ObjC.import('AppKit');
  if (argv.length !== 4) throw Error('bad arguments');
  var matches = $.NSRunningApplication.runningApplicationsWithBundleIdentifier($(argv[0]));
  var count = Number(matches.count);
  if (count === 0) return JSON.stringify({state:'closed'});
  if (count !== 1) return JSON.stringify({state:'ambiguous'});
  var app = matches.objectAtIndex(0);
  var path = ObjC.unwrap(app.bundleURL.path);
  if (path !== argv[1]) return JSON.stringify({state:'ambiguous'});
  var pid = Number(app.processIdentifier);
  var launch = Number(app.launchDate.timeIntervalSince1970);
  if (!Number.isInteger(pid) || pid <= 0 || !Number.isFinite(launch) || launch <= 0)
    return JSON.stringify({state:'ambiguous'});
  if (argv[2] === 'inspect')
    return JSON.stringify({state:'running',pid:pid,launch:launch});
  if (argv[2] !== 'quit' && argv[2] !== 'force') throw Error('bad mode');
  var expected = JSON.parse(argv[3]);
  if (expected.pid !== pid || expected.launch !== launch)
    return JSON.stringify({state:'changed'});
  return JSON.stringify({state:Number(argv[2] === 'force' ? app.forceTerminate : app.terminate) === 1 ? 'requested' : 'refused'});
}"""


def _quit_query(bundle_id,path,expected=None,*,forced=False):
    _require(bundle_id in SUPPORTED and
             path.name.casefold() in {n.casefold()+'.app' for n in SUPPORTED[bundle_id]},_INVALID)
    _require(type(forced) is bool and (not forced or (bundle_id in FORCE_SUPPORTED and expected is not None)),_INVALID)
    mode='inspect' if expected is None else ('force' if forced else 'quit')
    try:
        p=subprocess.run(['/usr/bin/osascript','-l','JavaScript','-e',_QUIT_QUERY,
                          bundle_id,str(path),mode,json.dumps(expected,separators=(',',':'))],
                         stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                         timeout=6,check=False,env={'PATH':'/usr/bin:/bin'})
        _require(p.returncode==0 and len(p.stdout)<1024,_LOCKED)
        item=json.loads(p.stdout)
        _require(type(item) is dict,_LOCKED)
        state=item.get('state')
        if mode=='inspect' and state=='running':
            _require(set(item)=={'state','pid','launch'} and type(item['pid']) is int and item['pid']>0
                     and type(item['launch']) in (int,float) and math.isfinite(item['launch']) and item['launch']>0,_LOCKED)
        else:
            _require(set(item)=={'state'} and state in
                     (('closed',) if mode=='inspect' else ('closed','requested','refused','changed')),_LOCKED)
        return item
    except (OSError,ValueError,subprocess.SubprocessError):
        raise AppError(_LOCKED) from None


class QuitOps(AppOps):
    """Quit exactly one catalogued GUI bundle, with a bound local approval."""
    forced=False
    def _target(self,bundle_id,scope,expected_version):
        self._start()
        _require(type(bundle_id) is str and bundle_id in SUPPORTED and scope in ('user','system')
                 and type(expected_version) is str and len(expected_version)==64,_INVALID)
        _require(not self.forced or bundle_id in FORCE_SUPPORTED,_INVALID)
        choices=[(path,row) for path,row in self._catalog(scope) if row['bundle_id']==bundle_id
                 and row['version']==expected_version]
        _require(len(choices)==1,_CHANGED)
        return choices[0]

    @_boundary
    def preview(self,bundle_id,scope,expected_version):
        path,row=self._target(bundle_id,scope,expected_version)
        self._live()
        instance=_quit_query(bundle_id,path)
        self._live()
        return dict(label=row['name'],bundle_id=bundle_id,scope=scope,version=expected_version,
                    paths=[str(path)],instance=instance,forced=self.forced,files=0,bytes=0)

    @_boundary
    def apply(self,bundle_id,scope,expected_version,preview):
        current=self.preview(bundle_id,scope,expected_version)
        if current['instance']['state']=='closed':
            _require({k:v for k,v in current.items() if k!='instance'}==
                     {k:v for k,v in preview.items() if k!='instance'},_CHANGED)
            _check_idle(bundle_id)
            self._live()
            return dict(ok=True,already_closed=True,quit_requested=False,forced=False,message='已核实该应用未在运行。')
        _require(current==preview,_CHANGED)
        self._live()
        if self.forced:
            reply=_quit_query(bundle_id,Path(current['paths'][0]),current['instance'],forced=True)
        else:
            reply=_quit_query(bundle_id,Path(current['paths'][0]),current['instance'])
        self._live()
        _require(reply['state'] in ('closed','requested'),'退出请求未发出，应用状态变化或系统拒绝。')
        requested=reply['state']=='requested'
        until=time.monotonic()+25
        while True:
            self._live()
            try:
                _check_idle(bundle_id)
            except AppError:
                if time.monotonic()>=until:
                    return dict(ok=False,code='STILL_RUNNING',quit_requested=requested,forced=self.forced and requested,
                                error=('未确认应用及相关后台程序已退出。仅请求关闭已确认的应用；未结束其他进程、未删除文件。'
                                       if self.forced else '未能确认应用及相关思源后台程序已退出。请在 Mac 处理保存提示；没有强制退出或删除。'))
                time.sleep(.4)
                continue
            self._live()
            return dict(ok=True,quit_requested=requested,already_closed=not requested,forced=self.forced and requested,
                        message=('已核实强制退出。未删除文件。' if self.forced and requested
                                 else '已核实应用退出。没有删除文件。'))


class ForceQuitOps(QuitOps):
    """Separate extraordinary action. Never a fallback from a normal quit."""
    forced=True
