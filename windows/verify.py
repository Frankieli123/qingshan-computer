"""Check the final NSIS payload and the packaged executable bytes."""
import hashlib,subprocess,struct,tempfile,zipfile
from pathlib import Path
root=Path(__file__).resolve().parent
setup=root/'dist'/'Qingshan-Windows-4.5.2-Setup.exe'
def check_machine(f,expected):
    a=f.read_bytes()
    assert a[:2]==b'MZ'
    offset=struct.unpack_from('<I',a,60)[0]
    assert a[offset:offset+4]==b'PE\0\0'
    assert struct.unpack_from('<H',a,offset+4)[0]==expected
check_machine(setup,0x014c)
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
    assert not any(x.name in ('Test.exe','tunnel.dat','Lib.dll') or x.suffix=='.cs' for x in directory.rglob('*'))
    print("PASS extracted installer byte-for-byte payload and architecture verification")
    print("Setup",setup.stat().st_size,hashlib.sha256(setup.read_bytes()).hexdigest())
src=root/'dist'/'Qingshan-Windows-4.5.2-Source.zip'
with zipfile.ZipFile(src,'w',zipfile.ZIP_DEFLATED) as z:
    for p in sorted(root.glob('src/*.cs'))+sorted(root.glob('test/*.cs'))+[root/x for x in ('README.md','Guide.txt','Mark.png','build.sh','installer.nsi','payload.py','verify.py')]:
        z.write(p,'Qingshan-Windows-4.5.2/'+str(p.relative_to(root)))
with zipfile.ZipFile(src) as z:assert z.testzip() is None
print('PASS service, GUI, setup source and tests',src.stat().st_size)
