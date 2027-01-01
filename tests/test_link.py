"""Identical healthy / missed probe / recovery events on both platforms, with no live credentials."""
from contextlib import nullcontext
import importlib.util
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import Mock,patch

base=Path(__file__).resolve().parents[1]
def mac(reconnect,events):
    spec=importlib.util.spec_from_file_location('link_test',base/'macos/supervisor.py')
    s=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(s)
    stub=Mock(reconnect=reconnect,check_only=True,note="")
    proc=Mock(stderr=io.BytesIO(b""))
    proc.poll.return_value=None
    phases=[]
    def send(name,_):
        if name in ('ready','retry'):phases.append(name)
    with tempfile.TemporaryDirectory() as tmp,patch.object(s,'lease',return_value=nullcontext(Mock(folder=Path(tmp)))), \
         patch.object(s,'start_client',return_value=proc),patch.object(s,'terminate'),patch.object(s,'emit',send), \
         patch.object(s,'local_ready',side_effect=list(events)+[s.Stopped()]):
        try:s.official_attempt(stub)
        except s.Stopped:pass
        except s.Notice as e:
            assert not reconnect and '自动重连已关闭' in str(e),e
            phases.append("stop")
    return phases

def windows(reconnect,events):
    path=str(base/'windows/build/Test.exe')
    cmd=([path] if os.name=='nt' else ['mono',path])+['link-trace',str(int(reconnect)),''.join(str(int(x)) for x in events)]
    return subprocess.check_output(cmd,text=True,timeout=15).split()

targets={'--windows':[windows],'--mac':[mac]}.get(sys.argv[-1],[mac,windows])
for platform in targets:
    for auto,events,phases in [(True,[1,1,1],['ready']),(True,[1,0,0,1],['ready','retry','ready']),
        (False,[1,0,1],['ready','stop']),(True,[1,0,1,0,1],['ready','retry','ready','retry','ready'])]:
        actual=platform(auto,events)
        assert actual==phases,(platform.__name__,actual,phases)
    print("PASS",platform.__name__,"shared disconnect, resume and opt-out scenarios")
