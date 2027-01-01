"""Offline lifecycle and protocol tests. No cloud, desktop or SSH network access."""
import contextlib
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

MAC = Path(__file__).resolve().parents[1] / "macos"
spec = importlib.util.spec_from_file_location("test_supervisor", MAC / "supervisor.py")
S = importlib.util.module_from_spec(spec)
spec.loader.exec_module(S)
R = S.READER
PYTHON = next(p for p in S.PYTHONS if os.access(p, os.X_OK))
ROWS = [
    dict(type="ali", label="测试甲", profile="localA", region="cn-hangzhou", instance="i-exam1"),
    dict(type="tencent", label="测试乙", profile="localB", region="ap-shanghai", instance="ins-exam2"),
    dict(type="ssh", label="测试丙", profile="workbox", region="", instance="")
]
CFG = dict(roots=[], resources=ROWS, check=True, backup=False, renew=False, all_mac=False)
META = {"io.modelcontextprotocol/protocolVersion": R.MODERN}


def rpc(reader, method, **params):
    return reader.handle(json.dumps(dict(jsonrpc="2.0", id=1, method=method, params=params)).encode())


def output(result):
    return json.loads(result["content"][0]["text"])


class TestResources(unittest.TestCase):
    def setUp(self):
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)

    def reader(self, official=False, **settings):
        session = S.Session(PYTHON, dict(CFG, **settings))
        # Test only the official lease's reader. Never launch a tunnel client.
        if official:
            session.check_only = False
        lease = self.stack.enter_context(S.lease(session))
        return session, lease, R.Reader(str(lease.folder), self.stack)

    def test_session_policy(self):
        for changed in [dict(resources=[]), dict(resources=None), dict(resources="invalid"),
                        dict(roots=None), dict(roots=[{}]), dict(all_mac=True), dict(renew=True),
                        dict(write_test=True), dict(backup=True),
                        dict(resources=[dict(ROWS[0], profile="--help")]),
                        dict(resources=[dict(ROWS[0], extra="unknown")])]:
            with self.subTest(fields=list(changed)), self.assertRaises(S.Notice):
                S.Session(PYTHON, dict(CFG, **changed))
        rows = [dict(ROWS[0])]
        session = S.Session(PYTHON, dict(CFG, resources=rows))
        rows[0]["label"] = "changed"
        self.assertEqual(session.resources, ROWS[:1])
        self.assertFalse(session.roots or session.renew or session.backup or session.client)
        with self.assertRaises(S.Notice):
            S.hangzhou(session)

    def test_lease_revalidates_settings(self):
        _, lease, _ = self.reader()
        path = lease.folder / "folders.json"
        cfg = json.loads(path.read_text())
        self.assertNotIn("key", cfg)
        self.assertTrue((lease.folder / "cloud_tools.py").exists())
        self.assertFalse((lease.folder / "office.py").exists())
        for changed in [dict(route="backup"), dict(route="other"), dict(roots=[{}]),
                        dict(resources=[]), dict(renew=True), dict(backup=True),
                        dict(write_test=True), dict(all_mac=True),
                        dict(resources=[dict(ROWS[2], region="invalid")])]:
            path.write_text(json.dumps(dict(cfg, **changed)))
            with self.subTest(fields=list(changed)), self.assertRaises((R.Refused, ValueError)):
                R.Reader(str(lease.folder), self.stack)

    def test_subprocess_selfcheck(self):
        session = S.Session(PYTHON, CFG)
        S.preflight(session)
        self.assertIsNone(session.live_path)
        with S.lease(session) as lease, S.LocalReader(lease) as child:
            names = {t["name"] for t in child.request("tools/list", {})["tools"]}
            self.assertEqual(names, set(R.RESOURCE_TITLES))
            def call(name, **args):
                return output(child.request("tools/call", dict(name=name, arguments=args)))
            resources = call("center-list")["resources"]
            self.assertEqual(len(resources), 3)
            for row in resources:
                self.assertEqual(set(row), {"id","label","type"})
                tool = {"ali":"center-aliyun","tencent":"center-tencent","ssh":"center-ssh"}[row["type"]]
                self.assertEqual(call(tool, id=row["id"])["code"], "OFFLINE_CHECK")
        with patch.object(S, "emit") as emit, patch.object(S, "management_module") as mg, \
                patch.object(S, "official") as official, patch.object(S.signal, "signal"):
            S.run(PYTHON, dict(CFG))
            self.assertEqual(emit.call_args[0][0], "checked")
            mg.assert_not_called()
            official.assert_not_called()

    def test_legacy_and_modern_dispatch(self):
        _, _, reader = self.reader(official=True, resources=ROWS[2:])
        self.assertEqual(rpc(reader, "tools/list")["error"]["code"], -32600)
        modern = rpc(reader, "server/discover", _meta=META)["result"]
        init = rpc(reader, "initialize", protocolVersion="2025-06-18")["result"]
        self.assertEqual(modern["instructions"], init["instructions"])
        self.assertIn("center-list", modern["instructions"])
        self.assertNotIn("device_context", modern["instructions"])
        with patch.object(reader.cloud, "_run") as run:
            for params in (dict(_meta=META), {}):
                tools = rpc(reader, "tools/list", **params)["result"]["tools"]
                self.assertEqual({t["name"] for t in tools}, {"center-list", "center-ssh"})
                for name in set(R.TOOLS) | set(R.PUB) | {"center-aliyun", "center-tencent"}:
                    result = rpc(reader, "tools/call", name=name, arguments={}, **params)
                    self.assertEqual(result["error"]["code"], -32602)
            for name in ("device_context", "mac_status", "window_act", "file_query"):
                self.assertTrue(reader.invoke(name, {})["isError"])
            with self.assertRaises(R.Refused):
                reader._invoke("mac_status", {})
            run.assert_not_called()

    def test_mocked_providers_and_revocation(self):
        session, lease, reader = self.reader(official=True)
        rpc(reader, "initialize")
        def call(name, **args):
            return output(rpc(reader, "tools/call", name=name, arguments=args)["result"])
        rows = {r["type"]:r["id"] for r in call("center-list")["resources"]}
        samples = {
            "ali": ("center-aliyun", '{"Instances":{"Instance":[{"InstanceId":"i-exam1","RegionId":"cn-hangzhou","Status":"Running"}]}}'),
            "tencent": ("center-tencent", '{"Response":{"InstanceSet":[{"InstanceId":"ins-exam2","InstanceState":"RUNNING"}]}}'),
            "ssh": ("center-ssh", "13:34:21 up 3 days, 05:12, 1 user, load average: 0, 0, 0")
        }
        with patch.object(reader.cloud, "_run") as run:
            self.assertFalse(call("center-ssh", id=rows["ali"])["ok"])
            self.assertFalse(call("center-ssh", id=rows["ssh"], extra="x")["ok"])
            run.assert_not_called()
            for key, (tool, data) in samples.items():
                run.return_value = data
                self.assertTrue(call(tool, id=rows[key])["ok"])
                self.assertEqual((lease.folder / "last-action").read_text(), tool)
            self.assertEqual(run.call_count, 3)
            run.side_effect = lambda *_: (session.revoke(), samples["ssh"][1])[1]
            with self.assertRaises(R.Expired):
                call("center-ssh", id=rows["ssh"])
            with self.assertRaises(R.Expired):
                call("center-list")

    def test_expiration_and_heartbeat(self):
        _, _, reader = self.reader(official=True)
        reader.until = time.time() - 1
        with self.assertRaises(R.Expired):
            reader.invoke("center-list", {})
        _, lease, reader = self.reader()
        os.utime(lease.live, (time.time()-60, time.time()-60))
        with self.assertRaises(R.Expired):
            reader.invoke("center-list", {})

    def test_file_mode_does_not_gain_resources(self):
        # Mac /tmp can be a symlink, so use a synthetic ordinary path for Linux CI.
        if sys.platform != "linux":
            self.skipTest("File fixture requires a non-symlink /tmp")
        folder = Path(self.stack.enter_context(tempfile.TemporaryDirectory(dir="/tmp")))
        st = folder.stat()
        root = dict(name="文稿", path=str(folder), dev=st.st_dev, ino=st.st_ino, writable=True)
        _, lease, reader = self.reader(official=True, roots=[root], resources=[])
        self.assertFalse((lease.folder / "cloud_tools.py").exists())
        rpc(reader, "initialize")
        self.assertEqual({r["name"] for r in rpc(reader,"tools/list")["result"]["tools"]}, set(R.PUB))
        for name in R.RESOURCE_TITLES:
            self.assertEqual(rpc(reader, "tools/call", name=name)["error"]["code"], -32602)
            self.assertTrue(reader.invoke(name, {})["isError"])


if __name__ == "__main__":
    unittest.main()
