"""Use the real Mac reader, staging, rename and recovery on disposable folders only."""
import base64
import contextlib
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import zipfile

base=Path(__file__).resolve().parents[1]/"macos"
spec=importlib.util.spec_from_file_location("project_tests",base/"management.py")
m=importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
R=m.R
sample=dict(manifest_version=3,version="1.0.0",name="示例扩展",
            icons={"48":"icon.svg"},options_page="options.html",
            background={"service_worker":"service-worker.js"},
            content_scripts=[dict(matches=["https://example.org/*"],js=["loader.js"],css=["theme.css"])])
def encoded(data):
    return base64.b64encode(data).decode("ascii")

with tempfile.TemporaryDirectory(dir=str(Path.home()) if sys.platform=="darwin" else "/tmp") as tmp, contextlib.ExitStack() as stack:
    root=Path(tmp)
    selected=root/"数据"
    project=selected/"项目"/"extension"
    project.mkdir(parents=True)
    locked=root/"locked"
    locked.mkdir()
    def row(name,d,writable):
        s=d.stat()
        return dict(name=name,path=str(d),dev=s.st_dev,ino=s.st_ino,writable=writable)
    def make_reader(route):
        session=root/route
        session.mkdir(mode=0o700)
        (session/"live").touch()
        settings=dict(owner=os.getpid(),until=time.time()+120,all_mac=True,route=route,
                      roots=[row("磁盘",selected,route!="backup"),row("只读",locked,False)])
        (session/"folders.json").write_text(json.dumps(settings))
        return R.Reader(str(session),stack)
    reader=make_reader("official")
    def call(name,client=reader,**args):
        response=client.invoke(name,args)
        obj=json.loads(response["content"][0]["text"])
        assert obj["ok"]!=response["isError"],obj
        return obj
    assert call("mac_status")["source_write_roots"]==["磁盘"]
    assert call("device_context")["source_write_roots"]==["磁盘"]
    prefix="磁盘/项目/extension/"
    manifest=prefix+"manifest.json"
    def write(name,data,ver="new",tool="file_write",**options):
        r=call(tool,path=prefix+name,content=data,expected_version=ver,**options)
        assert r["ok"],(name,r)
        return r
    text=json.dumps(sample,ensure_ascii=False)
    a=write("manifest.json",text,tool="mac_write")
    assert call("file_read",path=manifest,version=a["version"])["content"]==text
    b=write("manifest.json",json.dumps(dict(sample,version="1.0.1")),a["version"])
    assert b["backup_id"] and (project/R.RECOVERY/b["backup_id"]/"manifest.json").read_text()==text
    for v in ("new",a["version"]):
        assert call("mac_write",path=manifest,content="{}",expected_version=v)["code"]=="CONFLICT"
    assert call("file_trash",path=manifest,expected_version=b["version"])["ok"]
    assert call("mac_restore",path=manifest,backup_id=b["backup_id"])["ok"]
    assert (project/"manifest.json").read_text()==text
    query=call("file_query",path=prefix[:-1],query="manifest.json")
    assert query["matches"][0]["path"]==manifest,query
    print("PASS source create, versioned edit, conflict, search, recovery, both tool names")
    data="// 测试分块".encode()
    first=write("service-worker.js",encoded(data[:4]),encoding="base64",final=False)
    assert not (project/"service-worker.js").exists()
    last=write("service-worker.js",encoded(data[4:]),encoding="base64",upload_id=first["upload_id"],offset=first["next_offset"])
    assert last["published"] and (project/"service-worker.js").read_bytes()==data
    for name,value in [("options.html",'<script src="settings.js"></script>'),("settings.js","// demo"),
        ("icon.svg","<svg/>"),("config.js","// demo"),("theme.css","body{}"),("package.json","{}"),
        ("tsconfig.json","{}"),("sw.js","// demo"),("main.ts","// demo"),("vite.config.ts","// demo")]:
        write(name,value)
    one=write("script.js","// demo")
    moved=call("file_move",path=prefix+"script.js",destination=prefix+"init.js",expected_version=one["version"])
    assert moved["ok"],moved
    write("init.js","// new",moved["version"])
    for name in ("__init__.py","main.py","main.swift","page.tsx","worker.js","index.html"):
        p="磁盘/项目/"+name
        assert call("file_write",path=p,expected_version="new",content="")["ok"],p
    print("PASS service worker UTF-8 split across chunks, JS/TS, Swift, Python, CSS and HTML")
    builder=m.L.Build(reader,reader.check,lambda *args:None)
    build=dict(path=prefix[:-1],mode="build",destination="磁盘/项目/test.zip")
    def pack():
        return builder.apply(build,builder.preview(build))
    missing=pack()
    assert not missing["ok"] and any(i.get("resource")=="loader.js" for i in missing["issues"]),missing
    assert not (selected/"项目/test.zip").exists()
    write("loader.js","// demo")
    packed=pack()
    assert packed["ok"] and not packed["executed"],packed
    with zipfile.ZipFile(selected/"项目/test.zip") as z:
        assert z.read("manifest.json").decode()==text
        assert z.read("service-worker.js")==data and "icon.svg" in z.namelist()
        assert all(R.RECOVERY not in n for n in z.namelist())
    print("PASS MV3 project without index.html, missing asset detection and verified archive")
    for name in ("Library","Applications","LaunchAgents","node_modules","hooks","demo.app","manifest.json"):
        (selected/name).mkdir()
    (project/"linked").symlink_to(locked,target_is_directory=True)
    (project/"symlink.js").symlink_to(locked/"test.js")
    for path in ["只读/manifest.json","磁盘/Library/manifest.json","磁盘/Applications/config.js",
                 "磁盘/LaunchAgents/config.js","磁盘/hooks/config.js","磁盘/demo.app/loader.js",
                 "磁盘/node_modules/init.js","磁盘/manifest.json/config.js",prefix+"../manifest.json",
                 prefix+"linked/manifest.json",prefix+"symlink.js",prefix+"launch.json",prefix+"test.pkg",
                 prefix+"mcp.json",prefix+"private_key.js",prefix+"startup.js",prefix+"sitecustomize.py"]:
        assert not call("mac_write",path=path,content="{}",expected_version="new")["ok"],path
    for data in (b"\x00",b"\xff",b"MZ123",b"#!/bin/sh"):
        assert not call("file_write",path=prefix+"build.js",encoding="base64",content=encoded(data),expected_version="new")["ok"]
    other=make_reader("backup")
    assert not call("mac_status",other)["source_write_roots"]
    assert not call("file_write",other,path=prefix+"build.js",content="// demo",expected_version="new")["ok"]
    assert not list(locked.iterdir())
    print("PASS read-only/backup isolation, unsafe targets, links, invalid binary and protected locations")
