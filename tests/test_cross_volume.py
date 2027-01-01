"""Run inside Linux on two temporary mounts, no real device files."""
import importlib.util,os,sys,tempfile,contextlib,hashlib
from pathlib import Path
base=Path(__file__).resolve().parents[1]/'macos'
spec=importlib.util.spec_from_file_location('supervisor',base/'supervisor.py')
s=importlib.util.module_from_spec(spec)
spec.loader.exec_module(s)
m=s.management_module()
# Test only the root admission step on Linux with a substitute for /Volumes.
with tempfile.TemporaryDirectory(dir='/tmp') as x,tempfile.TemporaryDirectory(dir='/dev/shm') as y:
    src=Path(x);dst=Path(y)
    assert src.stat().st_dev!=dst.stat().st_dev
    file=src/'test.mp4'
    file.write_bytes(os.urandom(3500000))
    reader=m.R.Reader.__new__(m.R.Reader)
    reader.check=lambda:None
    reader.identities={}
    reader.roots={}
    reader.locations={'A':x,'B':y}
    reader.demo_roots=set()
    reader.writable={'B'}
    reader.session=base.stat()
    with contextlib.ExitStack() as stack:
        for k,path in reader.locations.items():
            reader.roots[k]=os.open(path,m.R.DIR)
            stack.callback(os.close,reader.roots[k])
        a=dict(items=[dict(path='A/test.mp4',destination='B/copy.mp4',expected_version=m.R.version(file.stat()))])
        def execute(progress):
            ops=m.L.Copy(reader,lambda:None,progress)
            return ops.apply(a,ops.preview(a))
        def abort(*args):raise m.UserStop()
        try:execute(abort)
        except m.UserStop:pass
        else:raise AssertionError()
        assert not list(dst.iterdir()) and file.exists()
        def change(*args):
            if args[1]==0 and args[0]==1048576:file.touch()
        try:execute(change)
        except m.R.Refused:pass
        else:raise AssertionError()
        assert not list(dst.iterdir()) and file.exists()
        a['items'][0]['expected_version']=m.R.version(file.stat())
        from unittest.mock import patch
        with patch.object(m.L,'available',return_value=3):
            try:execute(lambda *x:None)
            except m.R.Refused as err:assert err.info['code']=='DISK_FULL'
            else:raise AssertionError()
        assert not list(dst.iterdir()) and file.exists()
        with patch.object(m.L,'file_digest',return_value='bad'):
            try:execute(lambda *x:None)
            except m.R.Refused as err:assert err.info['code']=='VERIFY_FAILED'
            else:raise AssertionError()
        assert not list(dst.iterdir()) and file.exists()
        out=execute(lambda *x:None)
        assert out['ok'] and (dst/'copy.mp4').read_bytes()==file.read_bytes()
        assert out['verified'][0]['sha256']==hashlib.sha256(file.read_bytes()).hexdigest()
        assert out['verified'][0]['available_before']>0 and out['verified'][0]['available_after']>=0
        assert file.exists() and len(list(dst.iterdir()))==1
        print('PASS two distinct temporary filesystems, 3500000 bytes, cancel, source changed, full disk and failed checksum simulations, empty staging, byte comparison and digest')
        folder=src/'资料';folder.mkdir()
        (folder/'一.txt').write_text('月亮')
        (folder/'二.txt').write_text('太阳')
        (folder/'空').mkdir()
        b=dict(path='A/资料',expected_version=m.R.version(folder.stat()),destination='B/文档')
        def pause_at_one(n,k,phase,*more):
            if phase=='verified' and k==1:raise m.UserStop()
        task=m.F.Tree(reader,lambda:None,pause_at_one)
        try:task.apply(b,task.preview(b))
        except m.UserStop:pass
        else:raise AssertionError()
        assert len(list((dst/'文档').glob('*.txt')))==1
        b['resume']=True
        task=m.F.Tree(reader,lambda:None,lambda *args:None)
        out=task.apply(b,task.preview(b))
        assert out['reused_files']==out['copied_files']==1 and (dst/'文档/空').is_dir()
        for p in folder.glob('*.txt'):assert p.read_bytes()==(dst/'文档'/p.name).read_bytes()
        print('PASS two mounts folder interruption, revalidation, resumed copy, preserved originals and empty directory')
