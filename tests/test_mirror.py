"""Offline mirror verification. No network and no real repository writes."""
from pathlib import Path
import copy, hashlib, json, sys, tempfile
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import sync_release as m
p=Path(__file__).resolve().parents[1]/"docs/latest.json"
meta=m.manifest(json.loads(p.read_text()))
def refuse(fn):
    try:fn()
    except ValueError:return
    raise AssertionError("unexpected acceptance")
for change in (dict(draft=True),dict(prerelease=True),dict(tag_name="v4.5.0-test"),dict(assets=[])):
    refuse(lambda:m.manifest(dict(meta,**change)))
for key,value in (("browser_download_url","https://example.org/other"),("size",0),("state","pending"),("digest","wrong")):
    bad=copy.deepcopy(meta);bad["assets"][0][key]=value
    refuse(lambda:m.manifest(bad))
for item in meta["assets"]:
    item.update(size=3,digest="sha256:"+hashlib.sha256(b"abc").hexdigest())
    m.check(b"abc",item)
    refuse(lambda:m.check(b"abd",item))
with tempfile.TemporaryDirectory() as td:
    folder=Path(td)
    for item in meta["assets"]:(folder/item["name"]).write_bytes(b"abc")
    def mock(path,*args):
        if path.startswith("git/matching-refs"):return [{"ref":"refs/heads/updates","object":{"sha":"old"}}]
        if path=="git/commits/old":return {"tree":{"sha":"tree"}}
        if path.startswith("git/trees/tree"):return {"tree":[{"path":"latest.json","sha":"a"},{"path":meta['tag_name']+"/"+meta['assets'][0]['name'],"sha":"conflict"}]}
        raise AssertionError(path)
    with patch.object(m,"api",side_effect=mock):
        refuse(lambda:m.publish(meta,folder))
print("PASS release manifest, exact origin, asset digest and immutable stored versions")
