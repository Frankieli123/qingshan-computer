"""Check the final NSIS payload and the packaged executable bytes."""
import hashlib,json,subprocess,sys,struct,tempfile,zipfile
from pathlib import Path
root=Path(__file__).resolve().parent
setup=root/'dist'/'Qingshan-Windows-5.1.0-Setup.exe'
def check_machine(f,expected):
    a=f.read_bytes()
    assert a[:2]==b'MZ'
    offset=struct.unpack_from('<I',a,60)[0]
    assert a[offset:offset+4]==b'PE\0\0'
    assert struct.unpack_from('<H',a,offset+4)[0]==expected
check_machine(setup,0x014c)
sys.path.insert(0,str(root))
import pack_core
hashes=json.loads((root/'build'/'hashes.json').read_text(encoding='utf-8'))
assert set(hashes)=={'amd64','arm64'}
assert json.loads((root/'build'/'catalog.json').read_text(encoding='utf-8'))==pack_core.catalog()
assert (root/'build'/'core.nsh').read_text(encoding='ascii')==pack_core.macros(hashes)
for manifest in ('hashes.json','catalog.json'):
    assert (root/'build'/manifest).read_bytes() in (root/'build'/'Qingshan.exe').read_bytes()

with tempfile.TemporaryDirectory() as work:
    directory=Path(work)
    subprocess.run(['7z','x','-tNsis','-y','-o'+work,str(setup)],capture_output=True,check=True)
    apps=list(directory.rglob('Qingshan.exe'))
    assert len(apps)==1
    content=apps[0].parent
    expected=['Qingshan.exe','Qingshan.ico','Guide.txt']+['runtime/'+a+'/'+k for a in ['amd64','arm64'] for k in ('tunnel-client-runtime.exe','third-party.txt','LICENSE','NOTICE')]
    for k in expected:
        assert (content/k).read_bytes()==(root/'build'/k).read_bytes(),k
    for arch,machine in [('amd64',0x8664),('arm64',0xaa64)]:check_machine(content/'runtime'/arch/'tunnel-client-runtime.exe',machine)
    for arch,machine in [('amd64',0x8664),('arm64',0xaa64)]:
        core=content/'runtime'/arch/'core'
        assert set(hashes[arch])=={p.name for p in core.iterdir()}
        for name,digest in hashes[arch].items():
            assert pack_core.sha(core/name)==digest==pack_core.sha(root/'build'/'runtime'/arch/'core'/name)
        for path in sorted((root.parent/'core').glob('qs_*.py')):
            assert (core/path.name).read_bytes()==path.read_bytes()
        assert any(p.name.lower()=='license.txt' and p.stat().st_size>0 for p in core.iterdir())
        check_machine(core/'python.exe',machine)
        check_machine(core/'python314.dll',machine)
        assert (core/'python314._pth').read_bytes()==b'python314.zip\r\n.\r\n'
        with zipfile.ZipFile(core/'python314.zip') as z:assert z.testzip() is None
    print('PASS embedded tool catalog, runtime manifests, Python payloads and both CPU targets')
    assert not any(x.name in ('Test.exe','tunnel.dat','Lib.dll') or x.suffix=='.cs' for x in directory.rglob('*'))
    print("PASS extracted installer byte-for-byte payload and architecture verification")
    print("Setup",setup.stat().st_size,hashlib.sha256(setup.read_bytes()).hexdigest())
src=root/'dist'/'Qingshan-Windows-5.1.0-Source.zip'
with zipfile.ZipFile(src,'w',zipfile.ZIP_DEFLATED) as z:
    for p in sorted(root.glob('src/*.cs'))+sorted(root.glob('test/*.cs'))+[root/x for x in ('README.md','Guide.txt','Mark.png','build.sh','installer.nsi','payload.py','pack_core.py','verify.py')]:
        z.write(p,'Qingshan-Windows-5.1.0/windows/'+str(p.relative_to(root)))
    for p in sorted((root.parent/'core').glob('*.py')):
        z.write(p,'Qingshan-Windows-5.1.0/core/'+p.name)
with zipfile.ZipFile(src) as z:assert z.testzip() is None
print('PASS service, GUI, setup source and tests',src.stat().st_size)
