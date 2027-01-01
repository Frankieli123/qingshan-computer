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
