"""Shared center transport contract for macOS and Windows builds."""
import importlib.util
import re
import time
from pathlib import Path
from unittest.mock import Mock

root=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location("center",root/"macos/home_link.py")
link=importlib.util.module_from_spec(spec)
spec.loader.exec_module(link)
win=(root/"windows/src/Center.cs").read_text(encoding="utf-8")
dispatch=win.split("static Map Dispatch(",1)[1].split("default:",1)[0]
actions=re.findall(r'case "([a-z_]+)"',dispatch)
read_only=re.findall(r'case "([a-z_]+)"',dispatch.split("break;",1)[0])
assert sorted(actions)==sorted(link.ACTIONS)==sorted("list read mkdir write move delete restore".split())
assert sorted(read_only)==sorted(link.READ_ONLY)==["list","read"]
for action in actions+["delete_permanently","unknown"]:
    for granted in (False,True):
        reader=Mock()
        reader.home_file.return_value={"ok": True}
        task=dict(id="a"*32,action=action,ttl=30,args={"path":"共享/a"})
        reply=link.receive(task,granted,reader,lambda:None,time.monotonic())
        allowed=action in read_only or (granted and action in actions)
        assert reply["ok"]==allowed and reader.home_file.called==allowed
        if allowed: reader.home_file.assert_called_once_with(action,task["args"])
print("PASS Center shared operations and read-only boundary")
