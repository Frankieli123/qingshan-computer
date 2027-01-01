"""Publish only verified public release assets to the updates branch."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time

REPO="Frankieli123/qingshan-computer"
BRANCH="updates"
RAW=f"https://raw.githubusercontent.com/{REPO}/{BRANCH}/"
VERSION=r"v(?:0|[1-9][0-9]{0,5})(?:[.](?:0|[1-9][0-9]{0,5})){2}"

def require(ok,reason):
    if not ok:
        raise ValueError(reason)

def api(path,body=None,method="POST"):
    command=["gh","api","repos/"+REPO+"/"+path]
    if body is not None:
        command+=["--method",method,"--input","-"]
    return json.loads(subprocess.run(command,input=None if body is None else json.dumps(body).encode(),
                                     stdout=subprocess.PIPE,check=True).stdout)

def manifest(meta):
    tag=meta["tag_name"]
    require(re.fullmatch(VERSION,tag) and meta["draft"] is False and meta["prerelease"] is False,
            "only stable published versions")
    result={k:meta[k] for k in ["tag_name","draft","prerelease","published_at"]}
    result["assets"]=[]
    for name in [f"Qingshan-Mac-{tag[1:]}.pkg",f"Qingshan-Windows-{tag[1:]}-Setup.exe"]:
        [item]=[a for a in meta["assets"] if a["name"]==name]
        require(item["browser_download_url"]==f"https://github.com/{REPO}/releases/download/{tag}/{name}" and
                item["state"]=="uploaded" and type(item["size"]) is int and 0<item["size"]<=96*1024*1024 and
                re.fullmatch("sha256:[a-f0-9]{64}",item["digest"]),"invalid asset")
        result["assets"].append({k:item[k] for k in ("name","size","state","digest","browser_download_url")})
    return result

def check(data,asset):
    require(len(data)==asset["size"] and "sha256:"+hashlib.sha256(data).hexdigest()==asset["digest"],
            "release bytes do not match")

def blob_id(data):
    return hashlib.sha1(b"blob "+str(len(data)).encode()+b"\0"+data).hexdigest()

def entry(name,data):
    blob=api("git/blobs",dict(content=base64.b64encode(data).decode(),encoding="base64"))
    require(blob["sha"]==blob_id(data),"upload mismatch")
    return dict(path=name,mode="100644",type="blob",sha=blob["sha"])

def publish(meta,folder):
    tag=meta["tag_name"]
    refs=api("git/matching-refs/heads/"+BRANCH)
    old=next((v["object"]["sha"] for v in refs if v["ref"]=="refs/heads/"+BRANCH),None)
    tree={}
    current={}
    if old:
        tree["base_tree"]=api("git/commits/"+old)["tree"]["sha"]
        previous=api("git/trees/"+tree["base_tree"]+"?recursive=1")
        require(not previous.get("truncated"),"incomplete previous index")
        current={a["path"]:a["sha"] for a in previous["tree"]}
        require("latest.json" in current,"unexpected branch")
    entries=[]
    files={}
    for asset in meta["assets"]:
        name=asset["name"]
        data=(folder/name).read_bytes()
        check(data,asset)
        path=tag+"/"+name
        require(path not in current or current[path]==blob_id(data),"refusing to replace an existing package")
        files[path]=data
    files["latest.json"]=(json.dumps(meta,ensure_ascii=False,indent=2)+"\n").encode()
    for name,data in files.items():
        if current.get(name)!=blob_id(data):
            entries.append(entry(name,data))
    if entries:
        require(manifest(api("releases/latest"))==meta,"latest release changed")
        tree["tree"]=entries
        tid=api("git/trees",tree)["sha"]
        cid=api("git/commits",dict(message="Verified downloads "+tag,tree=tid,parents=[old] if old else []))["sha"]
        if old:
            api("git/refs/heads/"+BRANCH,dict(sha=cid,force=False),"PATCH")
        else:
            api("git/refs",dict(ref="refs/heads/"+BRANCH,sha=cid))
    for path,data in files.items():
        for attempt in range(5):
            r=subprocess.run(["curl","-fsS","--max-time","35","--proto","=https",RAW+path+"?check="+tag+"-"+str(attempt)],
                             stdout=subprocess.PIPE)
            if r.returncode==0 and r.stdout==data:
                print("PASS mirror",path,len(data),hashlib.sha256(data).hexdigest(),flush=True)
                break
            if attempt==4:
                raise ValueError("public mirror verification failed "+path)
            time.sleep(3+attempt*2)
    print("VERIFIED_RELEASE "+json.dumps(meta,separators=(",",":")))

def main():
    require(os.environ.get("GITHUB_REPOSITORY")==REPO,"incorrect repository")
    meta=manifest(api("releases/latest"))
    tag=meta["tag_name"]
    if os.environ.get("EXPECTED_TAG"):
        require(os.environ["EXPECTED_TAG"]==tag,"unexpected tag")
    with tempfile.TemporaryDirectory() as work:
        for item in meta["assets"]:
            subprocess.run(["gh","release","download",tag,"-R",REPO,"--dir",work,"--pattern",item["name"]],check=True)
        publish(meta,Path(work))

if __name__=="__main__":
    main()
