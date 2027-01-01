"""Unpack only the pinned official runtime assets. Use a local cache first."""
import hashlib,os,subprocess,zipfile
from pathlib import Path
base=Path(__file__).resolve().parent
cache=Path(os.environ.get("QS_CACHE",base/'cache')).resolve()
cache.mkdir(exist_ok=True)
for arch,digest in [('amd64','8e3ec48552c29c9c5fe030c6217afbbf0c92550821ff56b06e1aa89157e983ad'),('arm64','1450571909ff50bba41d99d0039a580d97ff4d0d54732337226455daaa307469')]:
    prefix=f'tunnel-client-runtime-v0.0.23-windows-{arch}'
    archive=cache/(prefix+'.zip')
    if not archive.exists():
        url='https://github.com/openai/tunnel-client/releases/download/v0.0.23/'+archive.name
        subprocess.run(['curl','-fsSL','--retry','2',url,'-o',str(archive)],check=True)
    if hashlib.sha256(archive.read_bytes()).hexdigest()!=digest:raise SystemExit("Wrong SHA256 "+arch)
    dest=base/'build'/'runtime'/arch
    dest.mkdir(parents=True,exist_ok=True)
    with zipfile.ZipFile(archive) as z:
        for name in ('tunnel-client-runtime.exe','LICENSE','NOTICE',prefix+'-licenses.txt'):
            (dest/('third-party.txt' if name.endswith('-licenses.txt') else name)).write_bytes(z.read(name))
    print("Verified",arch)
