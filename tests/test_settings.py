"""No live tunnel, application launch or real directory enumeration."""
import importlib.util,os,sys,tempfile
from pathlib import Path
from unittest.mock import patch
mac=Path(__file__).resolve().parents[1]/"macos"
def module(n):
    s=importlib.util.spec_from_file_location(n,mac/(n+".py"))
    m=importlib.util.module_from_spec(s)
    s.loader.exec_module(m)
    return m
l=module('locations')
s=module('supervisor')
with tempfile.TemporaryDirectory(dir='/tmp') as tmp:
    path=Path(tmp); (path/'manual').mkdir()
    pick=l.plan({'mounts':[],'manual':[str(path/'manual')],'full':False},'/Users/test',[])
    assert len(pick['roots'])==1 and not pick['roots'][0]['writable']
    config={'roots':pick['roots'],'backup':False,'check':False}
    for bad in ('','invalid','tunnel_'+'a'*32+' invalid'):
        try:s.Session('/usr/bin/python3',dict(config,tunnel_id=bad))
        except s.Notice as e:assert 'Tunnel ID' in str(e)
        else:raise AssertionError()
    try:s.Session('/usr/bin/python3',dict(config,backup=True,backup_host='https://example.org/'))
    except s.Notice:pass
    else:raise AssertionError()
    with patch.object(s,'CLIENTS',('/usr/bin/python3',)):
        session=s.Session('/usr/bin/python3',dict(config,tunnel_id='tunnel_'+'a'*32,key='sk-'+'x'*20))
        assert session.tunnel=='tunnel_'+'a'*32
    assert module('backup')._HOST is None
print('PASS manual directory isolation, runtime-only tunnel ID, no built-in relay')

def refused(fn):
    try:fn()
    except (l.SelectionError,s.Notice):return
    raise AssertionError("expected verification to stop")

disk="/Volumes/Case"
mount=dict(path=disk,uuid="sample-id",readonly=False)
names={"/Users/A":((1,2),True),disk:((2,3),True),disk+"/Notes":((2,4),True)}
inputs=dict(mounts=[mount],full=True,manual=["/Users/A",disk])
old=l.plan(inputs,"",[],names.__getitem__)["roots"]
rest=dict(mounts=[mount,dict(path="/Volumes/New",uuid="different")],restore=old)
loaded=l.restore(rest,names.__getitem__)["roots"]
assert [r["name"] for r in loaded]==[r["name"] for r in old]
assert not any(r["writable"] for r in loaded) and len(loaded)==2
refused(lambda:l.restore(dict(rest,mounts=[dict(mount,uuid="replaced")]),names.__getitem__))
refused(lambda:l.restore(dict(rest,mounts=[dict(mount,readonly=True)]),names.__getitem__))
refused(lambda:l.restore(dict(rest,mounts=[]),names.__getitem__))
changed=dict(names);changed[disk]=((2,5),True)
refused(lambda:l.restore(rest,changed.__getitem__))
changed=dict(names);changed["/Users/A"]=((1,2),False)
refused(lambda:l.restore(rest,changed.__getitem__))
nested=l.plan(dict(inputs,manual=[disk+"/Notes"]),"",[],names.__getitem__)["roots"]
assert nested[0]["diskUUID"]==mount["uuid"]
refused(lambda:l.restore(dict(restore=nested,mounts=[dict(mount,uuid="other")]),names.__getitem__))
refused(lambda:l.restore(dict(rest,restore=[old[0],old[0]]),names.__getitem__))
print("PASS remembered locations never expand, swapped media, changed identity, read-only and nested disks")

from unittest.mock import Mock
def run_retry(permit=True, fail=None):
    stub=Mock(reconnect=permit)
    full=Mock(side_effect=[fail if fail else False,s.Stopped()])
    with patch.object(s,"official_attempt",full),patch.object(s,"preflight") as again,patch.object(s,"emit"):
        try:s.official(stub)
        except (s.Notice,s.Stopped):pass
        else:raise AssertionError()
    return full.call_count,again.call_count,stub.wait.call_count
assert run_retry()==(2,1,1)
assert run_retry(False)==(1,0,0)
assert run_retry(True,s.Notice("auth"))==(1,0,0)
assert run_retry(True,s.Stopped())==(1,0,0)
with patch.object(s,"official_attempt",return_value=False),patch.object(s,"preflight") as again,patch.object(s,"emit"):
    stub=Mock(reconnect=True)
    stub.inspect.side_effect=[None,None,s.Notice("different disk")]
    refused(lambda:s.official(stub))
    assert again.call_count==0
print("PASS retry opt-out, stop, changed location and failed authentication")
