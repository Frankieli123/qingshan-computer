"""Prepare the private Windows Python runtime and the two embedded manifests."""
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import zipfile

BASE = Path(__file__).resolve().parent
BUILD = BASE / "build"
CORE = BASE.parent / "core"
CACHE = Path(os.environ.get("QS_CACHE", BASE / "cache")).resolve()
VERSION = "3.14.11"
# https://www.python.org/downloads/release/python-31411/
DIGESTS = {
    "amd64":"52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964",
    "arm64":"e3468b4af2bec7dd6390a271f347213b1a18658b0bf33a9d2b73554a2fba536e",
}

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def obtain(arch):
    name=f"python-{VERSION}-embed-{arch}.zip"
    archive=CACHE/name
    if not archive.exists():
        with tempfile.TemporaryDirectory(dir=CACHE) as folder:
            tmp=Path(folder)/name
            url=f"https://www.python.org/ftp/python/{VERSION}/{name}"
            subprocess.run(["curl","--proto","=https","--proto-redir","=https","-fsSL",
                            "--retry","3","--max-time","120",url,"-o",str(tmp)],check=True)
            if sha(tmp)!=DIGESTS[arch]:
                raise SystemExit("Python archive digest mismatch: "+arch)
            tmp.replace(archive)
    if sha(archive)!=DIGESTS[arch]:
        raise SystemExit("Python cache digest mismatch: "+arch)
    return archive

def stage(archive,dest):
    if dest.is_symlink():
        raise SystemExit("Refusing linked output directory")
    dest.mkdir(parents=True,exist_ok=True)
    files={}
    with zipfile.ZipFile(archive) as z:
        for entry in z.infolist():
            if entry.is_dir():
                continue
            name=entry.filename
            if (not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}",name)
                    or name.lower() in files or name.endswith(".")
                    or stat.S_ISLNK(entry.external_attr>>16)):
                raise SystemExit("Unexpected CPython archive layout")
            files[name.lower()]=(name,z.read(entry))
    required={"python.exe","python314.dll","python314.zip","python314._pth","license.txt"}
    if not required<=files.keys():
        raise SystemExit("Incomplete CPython archive: "+str(sorted(required-files.keys())))
    if not files["license.txt"][1]:
        raise SystemExit("Missing Python license")
    # No user site, PYTHONPATH, registry search or ambient local import paths.
    files["python314._pth"]=(files["python314._pth"][0],b"python314.zip\r\n.\r\n")
    for path in sorted(CORE.glob("qs_*.py")):
        if not re.fullmatch("qs_[a-z0-9_]+[.]py",path.name) or path.is_symlink() or path.name in files:
            raise SystemExit("Invalid module name")
        files[path.name]=(path.name,path.read_bytes())
    if not {"qs_engine.py","qs_tencent.py","qs_ssh.py","qs_ali.py"}<=files.keys():
        raise SystemExit("Missing native engine modules")
    hashes={}
    for name,data in sorted(files.values()):
        target=dest/name
        if target.is_symlink():
            raise SystemExit("Refusing linked payload")
        target.write_bytes(data)
        hashes[name]=sha(target)
    if {x.name for x in dest.iterdir()}!=set(hashes):
        raise SystemExit("Stale files in build output; use a clean build directory.")
    return hashes

def macros(hashes):
    guards,install,remove=[],[],[]
    for arch,files in hashes.items():
        rel="runtime\\%s\\core"%arch
        target="$INSTDIR\\"+rel
        guards.append('  !insertmacro Plain "'+target+'"')
        install.append('  SetOutPath "'+target+'"')
        for name in sorted(files):
            full=target+"\\"+name
            guards.append('  !insertmacro Plain "'+full+'"')
            install.append('  File "build\\'+rel+'\\'+name+'"')
            remove.append('  Delete "'+full+'"')
    return "".join("!macro "+name+"\n"+"\n".join(lines)+"\n!macroend\n"
                   for name,lines in [("ProtectCore",guards),("InstallCore",install),("RemoveCore",remove)])

def catalog():
    output=subprocess.run([sys.executable,"-IB",str(CORE/"qs_engine.py")],
                          input=b'{"op":"catalog"}\n',capture_output=True,check=True,timeout=20)
    data=json.loads(output.stdout)
    if {k:len(v) for k,v in data.items()}!={"ali_core":16,"tc_account":39,"ssh_workspace":5}:
        raise SystemExit("Incomplete tool catalog")
    return data

def main():
    CACHE.mkdir(exist_ok=True,parents=True)
    BUILD.mkdir(exist_ok=True)
    hashes={}
    for arch in DIGESTS:
        hashes[arch]=stage(obtain(arch),BUILD/"runtime"/arch/"core")
        print("Verified",arch,"embedded CPython",VERSION,"and",len(hashes[arch]),"engine files")
    (BUILD/"core.nsh").write_text(macros(hashes),encoding="ascii")
    for name,data in [("hashes",hashes),("catalog",catalog())]:
        (BUILD/(name+".json")).write_text(json.dumps(data,separators=(",",":"),ensure_ascii=False),encoding="utf-8")

if __name__=="__main__":
    main()
