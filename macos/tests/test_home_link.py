"""Offline protocol tests with ephemeral files and an isolated native reader."""
from pathlib import Path
from unittest.mock import Mock
import importlib.util
import tempfile
import sys
import unittest


def load(name):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).resolve().parents[1] / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


link = load("home_link")
s = load("supervisor")


class Native(unittest.TestCase):
    def test_https(self):
        self.assertEqual(link.origin("https://example.org:8443/").port, 8443)
        for addr in ("http://example.org", "https://example.org/device", "https://test@example.org",
                     "https://test.example?query", "https://example.test:0", "https://a.test:65536"):
            with self.assertRaises(link.Invalid):
                link.origin(addr)

    def test_real_reader(self):
        with tempfile.TemporaryDirectory(dir=str(Path.home()) if sys.platform=="darwin" else "/tmp") as shared:
            root = Path(shared).resolve()
            st = root.stat()
            authorized = dict(path=str(root), name="资料", ino=st.st_ino, dev=st.st_dev, writable=True)
            config = dict(home=dict(writable=True), roots=[authorized], renew=True)
            session = s.Session("/usr/bin/python3", config)
            with s.lease(session) as scope, s.LocalReader(scope) as reader:
                call = reader.home_file
                self.assertTrue(call("list", {"path":"."})["ok"])
                out = call("mkdir", dict(path="资料/test"))
                self.assertTrue(out["ok"], out)
                target = "资料/test/a.txt"
                out = call("write", dict(path=target, content="测试", expected_version="new"))
                self.assertTrue(out["ok"], out)
                self.assertEqual(call("read", dict(path=target))["content"], "测试")
                other = "资料/test/b.txt"
                moved = call("move", dict(path=target, destination=other, expected_version=out["version"]))
                trash = call("delete", dict(path=other, expected_version=moved["version"]))
                self.assertTrue(call("restore", dict(path=other, backup_id=trash["backup_id"]))["ok"])
                with self.assertRaises(s.Notice):
                    call("delete_permanently", dict(path=other))
                session.home["writable"] = False
                with self.assertRaises(s.Notice):
                    call("mkdir", dict(path="资料/c"))
                self.assertFalse(call("read",dict(path="资料/../foo"))["ok"])

    def test_auth_retry_and_replay(self):
        ctx = dict(binding="b"*43, id="f"*32, writable=True, label="Mac")
        resumed = dict(ctx, token="s"*43, expires_in=900)
        task = dict(id="c"*32, ttl=150, action="mkdir", args={"path":"dir/one"})
        flow = Mock(side_effect=[resumed, {"job":task}, link.Disconnected(),
                                 resumed, {"job":task}, {"ok":True}, link.Rejected(), link.Rejected()])
        reader = Mock()
        reader.home_file.return_value={"ok":True}
        emit = Mock()
        session = Mock(reconnect=True, roots=[dict(writable=True)])
        link.share(ctx,session,Mock(),reader,emit,channel=flow)
        reader.home_file.assert_called_once_with("mkdir", task["args"])
        self.assertEqual(flow.call_args_list[5].args[0]["result"]["error"],"unverified")
        self.assertEqual(emit.call_args.args[0],"error")
        session.revoke.assert_called_once()

if __name__ == "__main__":
    unittest.main()
