"""Run the same disposable extension project on Mac, native Windows and Mono."""
import base64
from contextlib import contextmanager, ExitStack
import hashlib
import importlib.util
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import zipfile

ROOT=Path(__file__).resolve().parents[1]
def digest(data):
    return hashlib.sha256(data).hexdigest()

@contextmanager
def mac(writable):
    spec=importlib.util.spec_from_file_location("project_tests",ROOT/"macos/management.py")
    m=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    with tempfile.TemporaryDirectory(dir=str(Path.home()) if sys.platform=="darwin" else "/tmp") as tmp, ExitStack() as stack:
        session=Path(tmp)/"session"
        session.mkdir(mode=0o700)
        (session/"live").touch()
        root=Path(tmp)/"data"
        root.mkdir()
        s=root.stat()
        row=dict(name="测试",path=str(root),dev=s.st_dev,ino=s.st_ino,writable=writable)
        config=dict(owner=os.getpid(),until=time.time()+120,all_mac=False,route="official",roots=[row])
        (session/"folders.json").write_text(json.dumps(config))
        reader=m.R.Reader(str(session),stack)
        def call(tool,**args):
            if tool=="project_build" and writable:
                builder=m.L.Build(reader,reader.check,lambda *a:None)
                return builder.apply(args,builder.preview(args))
            response=reader.invoke(tool,args)
            return json.loads(response["content"][0]["text"])
        yield call

@contextmanager
def windows(writable):
    cmd=[str(ROOT/"windows/build/Test.exe"),"project-fixture" if writable else "readonly-fixture"]
    if os.name!="nt":cmd.insert(0,"mono")
    with subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,encoding="utf-8") as proc:
        seq=0
        def rpc(method,params):
            nonlocal seq
            seq+=1
            req=dict(jsonrpc="2.0",method=method,params=params,id=seq)
            proc.stdin.write(json.dumps(req)+"\n")
            proc.stdin.flush()
            line=proc.stdout.readline()
            assert line,("no reply",method,proc.poll())
            msg=json.loads(line)
            assert msg.get("id")==seq and "result" in msg,msg
            return msg["result"]
        def invoke(tool,**args):
            result=rpc("tools/call",dict(name=tool,arguments=args))
            return json.loads(result["content"][0]["text"])
        def call(tool,**args):
            data=invoke(tool,**args)
            if tool!="project_build" or not data["ok"]:return data
            for _ in range(200):
                result=invoke("task_status",job_id=data["job_id"])
                if result.get("state") in ("failed","completed","cancelled"):return result
                time.sleep(.025)
            raise AssertionError(result)
        try:
            rpc("initialize",dict(protocolVersion="2025-11-25",capabilities={},clientInfo=dict(name="project-tests",version="1")))
            yield call
        finally:
            proc.stdin.close()
            assert proc.wait(timeout=10)==0

def run(endpoint):
    with endpoint(False) as call:
        assert call("device_context")["source_write_roots"]==[]
        assert not call("file_write",path="测试/main.js",expected_version="new",content="// demo")["ok"]
    with endpoint(True) as call:
        assert call("device_context")["source_write_roots"]==["测试"]
        prefix="测试/扩展/"
        def ok(tool,**args):
            result=call(tool,**args)
            assert result["ok"],(tool,args,result)
            return result
        ok("folder_create",path=prefix[:-1])
        files={}
        def write(name,body,version="new"):
            files[name]=body.encode()
            return ok("file_write",path=prefix+name,content=body,expected_version=version)
        def pack(mode="build",filename="test.zip",**extra):
            args=dict(mode=mode,path=prefix[:-1],**extra)
            if mode=="build":args["destination"]="测试/"+filename
            return call("project_build",**args)
        mv3=dict(name="小测试",version="1.0",manifest_version=3,background=dict(service_worker="./service-worker.js"),
                 content_scripts=[dict(js=["loader.js"],css=["style.css"],matches=["https://example.org/*"])],
                 action=dict(default_popup="popup.html",default_icon={"16":"icon.svg"}),
                 side_panel=dict(default_path="panel.html?from=home"),icons={"16":"icon.svg"})
        name="manifest.json"
        body=json.dumps(mv3,ensure_ascii=False)
        first=write(name,body)
        last=write(name,"{}",first["version"])
        assert not call("file_write",path=prefix+name,content="{}",expected_version=first["version"])["ok"]
        ok("file_trash",path=prefix+name,expected_version=last["version"])
        recovered=ok("file_restore",path=prefix+name,backup_id=last["backup_id"])
        assert ok("file_read",path=prefix+name)["content"]==body
        files[name]=body.encode()
        data="// 测试分块".encode()
        worker=prefix+"service-worker.js"
        args=dict(path=worker,expected_version="new",encoding="base64")
        part=ok("file_write",content=base64.b64encode(data[:4]).decode(),final=False,**args)
        assert not call("file_read",path=worker)["ok"]
        final=ok("file_write",content=base64.b64encode(data[4:]).decode(),offset=4,upload_id=part["upload_id"],final=True,**args)
        assert final["published"] and ok("file_read",path=worker,version=final["version"])["content"]==data.decode()
        files["service-worker.js"]=data
        hits=ok("file_query",path=prefix[:-1],query="service-worker.js")["matches"]
        assert hits[0]["path"]==worker,hits
        for bad in ["startup.js","autorun.js","x.exe.js","password.js","../oops.js","file.ps1","mcp.json"]:
            assert not call("file_write",path=prefix+bad,content="// demo",expected_version="new")["ok"],bad
        assert not call("file_write",path=prefix+"broken.js",encoding="base64",content="/wA=",expected_version="new")["ok"]
        for f in ["main.py","main.swift","__init__.py"]:
            ok("file_write",path="测试/"+f,expected_version="new",content="")
        for f in ["sw.js","init.js","main.cjs","main.mjs","view.jsx","page.tsx","main.ts","vite.config.ts","config.js"]:
            write(f,"// demo")
        for f in ["tsconfig.json","package.json"]:write(f,"{}")
        write("style.css","body{}")
        write("icon.svg","<svg/>")
        write("popup.html",'<script src="config.js"></script>')
        write("panel.html","<main>Panel</main>")
        rules="qingshan.tests.json"
        write(rules,json.dumps([dict(file="config.js",contains="demo")]))
        failed=pack()
        assert not failed["ok"] and any(x.get("resource")=="loader.js" for x in failed["issues"]),failed
        assert not call("file_read",path="测试/test.zip")["ok"]
        write("loader.js","// demo")
        checked=pack("test")
        fingerprint=digest("".join(digest(files[k])+"  "+k+"\n" for k in sorted(files)).encode())
        assert checked["ok"] and checked["tests_passed"]==1 and checked["manifest"]==fingerprint,checked
        assert not pack(expected_manifest="0"*64)["ok"]
        out=pack(expected_manifest=fingerprint)
        assert out["ok"] and not out["executed"] and out["manifest"]==fingerprint,out
        archive=base64.b64decode(ok("file_read",path="测试/test.zip",format="base64")["content"])
        assert digest(archive)==out["artifact_sha256"],out
        with zipfile.ZipFile(BytesIO(archive)) as z:
            assert sorted(z.namelist())==sorted(set(files)-{rules}),z.namelist()
            for f in z.namelist():assert z.read(f)==files[f],f
        revision=recovered["version"]
        def change(obj):
            nonlocal revision
            revision=write(name,json.dumps(obj),revision)["version"]
            return pack("check")
        assert change(dict(name="v2",version="1",manifest_version=2,background={"scripts":["sw.js"]}))["ok"]
        for invalid in [dict(mv3,manifest_version="3"),dict(mv3,manifest_version=4),dict(mv3,icons=[]),
                        dict(mv3,options_page="../panel.html"),dict(mv3,options_page="https://example.org/panel.html"),
                        dict(mv3,content_scripts=["oops"]),dict(mv3,name="")]:
            assert not change(invalid)["ok"],invalid
        assert not change(dict(name="website"))["ok"]
        write("index.html","<main>Hello</main>")
        assert pack("check")["ok"]
        print("PASS",endpoint.__name__,"source, recovery, split UTF-8, MV2/MV3, PWA, missing assets, verified ZIP",fingerprint)
        return fingerprint

if __name__=="__main__":
    targets={"--mac":[mac],"--windows":[windows]}.get(sys.argv[-1],[mac,windows])
    assert len({run(endpoint) for endpoint in targets})==1
