"""After the Windows build, examine both actual tool catalogs without a tunnel."""
import subprocess,json,runpy,sys,plistlib
from pathlib import Path
root=Path(__file__).resolve().parents[1]
reader=runpy.run_path(str(root/'macos/reader.py'))
mac=reader['PUB']
version=reader['SERVER']['version']
assert plistlib.loads((root/'macos/Info.plist').read_bytes())['CFBundleShortVersionString']==version
for filename,marker in [('windows/installer.nsi','!define VERSION "{}"'),
                        ('windows/src/Desktop.cs','AssemblyFileVersion("{}.0")'),
                        ('macos/build.sh','version={}'),('macos/Distribution.xml','version="{}"')]:
    assert marker.format(version) in (root/filename).read_text(),filename
params={'protocolVersion':'2025-11-25','capabilities':{},'clientInfo':{'name':'qs-contract','version':'4.5.4'}}
calls=[dict(jsonrpc='2.0',method=m,id=i,params=p) for i,(m,p) in enumerate([('initialize',params),('tools/list',{})],1)]
cmd=['mono',str(root/'windows/build/Test.exe'),'fixture']
res=subprocess.run(cmd,input=''.join(json.dumps(c)+'\n' for c in calls),capture_output=True,check=True,text=True,timeout=20)
init,listing=[json.loads(l)['result'] for l in res.stdout.splitlines()]
assert init['serverInfo']['version']==version=='4.5.4'
print('PASS shared app, installer and protocol version',version)
win={x['name']:x for x in listing['tools']}
assert len(mac)==24 and len(win)==22 and set(mac)-set(win)=={'app_quit','app_force_quit'}
for osname,d in [('mac',mac),('win',win)]:
    for n,t in d.items():
        assert not n.startswith(('mac_','win_')) and t['title'] and t['description']
        assert 'mac_list' not in str(t) and 'win_action_status' not in str(t)
        s=t['inputSchema']
        assert not s['additionalProperties']
        assert set(s.get('required',[]))<=s['properties'].keys()
    if len(sys.argv)>1:
        Path(sys.argv[1],osname+'-tools.json').write_text(json.dumps(list(d.values()),ensure_ascii=False,indent=2))
for n,t in win.items():
    assert n in mac
    a=mac[n]
    for k in ('readOnlyHint','destructiveHint'):
        assert t['annotations'][k]==a['annotations'][k],(n,k)
    w,m=t['inputSchema'],a['inputSchema']
    if n=='app_uninstall':continue
    if n in ("project_build","file_copy","file_organize","task_status","file_read","web_open","window_act"):
        assert w["properties"].keys()==m["properties"].keys(),n
    assert set(w.get('required',[]))==set(m.get('required',[])),n
    for attr in w['properties'].keys()&m['properties'].keys():
        assert w['properties'][attr]['type']==m['properties'][attr]['type'],(n,attr)
print("PASS 22 common names, operation risk flags, shared parameter types, 2 platform-specific operations")
