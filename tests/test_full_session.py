"""Exercise the native Mac MCP boundary offline. Only the local reader is launched.
All cloud and SSH replies and native confirmation buttons are fixtures.
"""
import contextlib
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import time
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("session_fixtures", Path(__file__).with_name("test_resource_session.py"))
fixtures = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixtures)
S, R, BASIC = fixtures.S, fixtures.R, fixtures.ROWS
rpc, output = fixtures.rpc, fixtures.output
ALI = dict(type="ali_core", label="云甲", profile="accountA", region="cn-hangzhou", instance="i-demo",
           extra="http://127.0.0.1:19080/accounts/10001/id/demo/mcp")
TC = dict(type="tc_account", label="云乙", profile="accountB", region="ap-shanghai", instance="", extra="")
SSH = dict(type="ssh_workspace", label="工作区丙", profile="labhost", region="", instance="", extra="/srv/team")
FULL = [ALI, TC, SSH]
ALL = FULL + BASIC
COUNTS = {"ali_core":(16, 5), "tc_account":(39, 16), "ssh_workspace":(5, 1)}
START = dict(instanceId="ins-demo", region="ap-shanghai")
TASK_TOOL = dict(name="AlibabaCloud___GetTask", inputSchema=dict(type="object",
                 properties={"processID":{"type":"string"}}, required=["processID"]))


def config(rows):
    return S.Session(fixtures.PYTHON, dict(fixtures.CFG, resources=rows))


class FullSession(unittest.TestCase):
    def setUp(self):
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.api = R.resource_module().engine()
        self.stack.enter_context(patch("socket.create_connection", side_effect=AssertionError("Unexpected network")))
        self.runner = self.stack.enter_context(patch.object(self.api, "run", side_effect=AssertionError("Unexpected CLI")))

    def reader(self, rows=FULL):
        session = config(rows)
        # Only exercise an official lease in-process. No tunnel or external CLI.
        session.check_only = False
        lease = self.stack.enter_context(S.lease(session))
        reader = R.Reader(str(lease.folder), self.stack)
        self.stack.enter_context(patch.object(reader.cloud, "_run", side_effect=AssertionError("Unexpected basic CLI")))
        self.stack.enter_context(patch.object(subprocess, "Popen", side_effect=AssertionError("Unexpected process")))
        rpc(reader, "initialize", protocolVersion="2025-06-18")
        listed = self.call(reader, "center-list")["resources"]
        self.assertEqual(len(listed), len(rows))
        self.assertTrue(all(set(row) == {"id","type","label"} for row in listed))
        self.assertEqual(len({row["id"] for row in listed}), len(rows))
        return session, reader, {row["type"]:row["id"] for row in listed}

    def call(self, reader, name, success=True, **args):
        packet = rpc(reader, "tools/call", name=name, arguments=args)
        self.assertNotIn("error", packet)
        reply = packet["result"]
        data = output(reply)
        self.assertIs(reply["isError"], not success, data)
        self.assertIs(data["ok"], success, data)
        return data

    def test_full_catalog_and_isolated_stdio(self):
        session = config(ALL)
        with S.lease(session) as lease, S.LocalReader(lease) as client:
            tools = client.request("tools/list", {})["tools"]
            names = {d["name"] for d in tools}
            self.assertEqual(len(tools), 64)
            self.assertEqual(len(names), len(tools))
            self.assertFalse(names & (R.PUB.keys() | R.TOOLS.keys()))
            expected = set(R.RESOURCE_TITLES)
            for kind, (count, sensitive) in COUNTS.items():
                catalog = self.api.catalog(kind)
                self.assertEqual(len(catalog), count)
                self.assertEqual(sum(not d["annotations"]["readOnlyHint"] for d in catalog), sensitive)
                expected.update(d["name"] for d in catalog)
                for tool in catalog:
                    schema = tool["inputSchema"]
                    self.assertFalse(schema["additionalProperties"])
                    if tool["name"] != "list_profiles":
                        self.assertIn("target_id" if kind == "ssh_workspace" else "resource_id", schema["required"])
            self.assertEqual(names, expected)
            def local(name):
                return output(client.request("tools/call", dict(name=name, arguments={})))
            self.assertEqual(len(local("center-list")["resources"]), len(ALL))
            for name in names - {"center-list"}:
                self.assertEqual(local(name)["code"], "OFFLINE_CHECK")

    def test_basics_cannot_gain_account_access(self):
        _, reader, _ = self.reader(BASIC)
        self.assertEqual(set(reader.catalog), set(R.RESOURCE_TITLES))
        for kind in COUNTS:
            for tool in self.api.catalog(kind):
                reply = rpc(reader, "tools/call", name=tool["name"], arguments={})
                self.assertEqual(reply["error"]["code"], -32602)
        for invalid in [dict(BASIC[1], extra=""), dict(TC, instance="ins-single"),
                        dict(SSH, extra="/srv/etc"), dict(ALI, extra="https://example.org/mcp")]:
            with self.assertRaises(S.Notice):
                config([invalid])
        self.runner.assert_not_called()

    def test_every_extended_tool_dispatches_only_to_its_own_adapter(self):
        # Schema fixtures exercise MCP routing and consent. Individual provider
        # behavior (including region and object validation) is tested separately.
        def sample(spec):
            if "enum" in spec:
                return spec["enum"][0]
            if spec.get("type") == "array":
                return [sample(spec["items"])]
            if spec.get("type") == "object":
                return {k:sample(spec["properties"][k]) for k in spec.get("required", [])}
            if spec.get("type") == "integer":
                return spec.get("minimum", 1)
            return "fixture"
        _, reader, ids = self.reader()
        self.assertEqual(len(reader.catalog), 61)
        with patch.object(reader, "resource_review") as review:
            for row in FULL:
                kind = row["type"]
                with patch.object(self.api.PROVIDERS[kind], "invoke", return_value={"ok":True}) as provider:
                    for tool in self.api.catalog(kind):
                        name = tool["name"]
                        with self.subTest(kind=kind, tool=name):
                            if name == "list_profiles":
                                self.call(reader, name)
                                continue
                            key = "target_id" if kind == "ssh_workspace" else "resource_id"
                            args = sample(tool["inputSchema"])
                            args[key] = ids[kind]
                            clean = {k:v for k,v in args.items() if k != key}
                            provider.reset_mock()
                            review.reset_mock()
                            sensitive = not tool["annotations"]["readOnlyHint"]
                            if sensitive:
                                review.return_value = False
                                self.call(reader, name, False, **args)
                                review.assert_called_once_with(row, name, clean)
                                provider.assert_not_called()
                            review.reset_mock()
                            review.return_value = True
                            self.call(reader, name, **args)
                            self.assertEqual(review.call_count, int(sensitive))
                            provider.assert_called_once()
                            actual = provider.call_args.args
                            self.assertEqual(actual[0]["profile"], row["profile"])
                            self.assertEqual(actual[1:3], (name, clean))
        self.runner.assert_not_called()

    def test_resource_ids_and_account_boundaries(self):
        _, old, previous = self.reader(ALL)
        _, reader, ids = self.reader(ALL)
        self.assertFalse(set(ids.values()) & set(previous.values()))
        with patch.object(reader, "resource_review") as review:
            for key in (previous["tc_account"], ids["tencent"], ids["ali_core"], ids["ssh_workspace"]):
                self.call(reader, "cvm_start", False, resource_id=key, **START)
            self.call(reader, "fs_list", False, target_id=ids["ssh"], path=".")
            self.call(reader, "aliyun_ecs_status", False, resource_id=ids["ali"])
            self.call(reader, "center-aliyun", False, id=ids["ali_core"])
            self.call(reader, "list_profiles", False, target_id=ids["ssh_workspace"])
            profiles = self.call(reader, "list_profiles")["profiles"]
            self.assertEqual([r["target_id"] for r in profiles], [ids["ssh_workspace"]])
            self.assertTrue(profiles[0]["files"] and profiles[0]["writable"])
            info = self.call(reader, "tencent_connection", resource_id=ids["tc_account"])
            self.assertFalse(info["verified"])
            review.assert_not_called()
        self.runner.assert_not_called()

    def test_local_denial_and_dialog_contract(self):
        _, reader, ids = self.reader()
        with patch.object(R.sys, "platform", "darwin"), patch.object(subprocess,"run") as dialog:
            for status, response in [(0,b"CANCELLED"), (1,b"APPROVED"), (0,b"")]:
                dialog.return_value = subprocess.CompletedProcess([], status, response)
                reply = self.call(reader,"cvm_start",False,resource_id=ids["tc_account"], **START)
                self.assertIn("确认", reply["error"])
                local = json.loads(dialog.call_args.kwargs["input"])
                self.assertIn(TC["profile"], local.values())
                self.assertIn(START, local.values())
                self.assertNotIn(START["instanceId"], str(dialog.call_args.args))
            dialog.side_effect = subprocess.TimeoutExpired("dialog", 80)
            self.call(reader,"fs_write",False,target_id=ids["ssh_workspace"],path="note.txt",
                      expected_sha256="new",content="example")
            self.assertEqual(dialog.call_count, 4)
        self.runner.assert_not_called()

    def test_tencent_review_once_and_receipt(self):
        _, reader, ids = self.reader()
        rid = ids["tc_account"]
        self.runner.side_effect = [
            json.dumps({"Response":{"InstanceSet":[{"InstanceId":START["instanceId"],"InstanceState":"STOPPED"}]}}),
            json.dumps({"Response":{"RequestId":"fixture"}}),
        ]
        with patch.object(R.sys,"platform","darwin"), patch.object(subprocess,"run") as dialog:
            dialog.side_effect = [subprocess.CompletedProcess([],0,b"APPROVED\n"),
                                  subprocess.CompletedProcess([],0,b"CANCELLED")]
            result = self.call(reader, "cvm_start", resource_id=rid, **START)
            self.assertEqual(result["status"], "submitted")
            self.assertFalse(result["completed"])
            receipt = self.call(reader, "tencent_change_status", resource_id=rid, ticket=result["ticket"])
            self.assertEqual(receipt["status"], "submitted")
            self.assertFalse(receipt["completed"])
            self.call(reader, "cvm_start", False, resource_id=rid, **START)
            self.assertEqual(dialog.call_count, 2)
        self.assertEqual([c.args[1][1] for c in self.runner.call_args_list], ["DescribeInstances","StartInstances"])
        _, second, fresh = self.reader()
        self.call(second, "tencent_change_status", False, resource_id=fresh["tc_account"], ticket=result["ticket"])

    def test_ssh_review_and_result_verification(self):
        _, reader, ids = self.reader()
        target = ids["ssh_workspace"]
        params = dict(path="notes.txt", content="测试", expected_sha256="new")
        content = params["content"].encode()
        digest = hashlib.sha256(content).hexdigest()
        result = dict(ok=True,changed=True,size=len(content),sha256=digest,backup=None)
        self.runner.side_effect = ["1:00 up 2 days",json.dumps(result),json.dumps(dict(result,sha256="wrong"))]
        with patch.object(reader, "resource_review", return_value=True) as review:
            self.assertEqual(self.call(reader,"exec",target_id=target,action="uptime")["exit_code"], 0)
            review.assert_not_called()
            written = self.call(reader,"fs_write",target_id=target,**params)
            review.assert_called_once_with(SSH, "fs_write", params)
            self.assertEqual(written["sha256"], digest)
            self.assertEqual(json.loads(self.runner.call_args.args[2])["workspace"], SSH["extra"])
            self.call(reader,"fs_write",False,target_id=target,**params)
            self.assertEqual(review.call_count, 2)

    def test_core_review_and_result(self):
        _, reader, ids = self.reader()
        rid = ids["ali_core"]
        name = "alibabacloud___gettask"
        params = dict(processID="fixture")
        replies = [{"protocolVersion":"2025-06-18"}, None, {"tools":[TASK_TOOL]},
                   {"structuredContent":{"state":"pending"}}]
        with patch.object(reader,"resource_review",side_effect=[False, True]) as review, \
                patch.object(self.api.qs_ali._Proxy, "post", side_effect=replies) as post:
            self.call(reader,name,False,resource_id=rid,**params)
            post.assert_not_called()
            data = self.call(reader,name,resource_id=rid,**params)
            review.assert_called_with(ALI, name, params)
            self.assertEqual(data["result"], {"state":"pending"})
            self.assertEqual(post.call_args.args[1:], ("tools/call", {"name":"AlibabaCloud___GetTask","arguments":params}))
        self.runner.assert_not_called()

    def test_private_oss_handoff_and_one_use_upload(self):
        _, reader, ids = self.reader()
        rid = ids["ali_core"]
        ali = self.api.qs_ali
        plan = ali.PREFIX + "runiac"
        sign = ali.PREFIX + "getpresignedurl"
        fake_url = "https://example.oss-cn-hangzhou.aliyuncs.com/test?fixture=sample"
        fixture = "offline-example-only"
        seen = []
        def reply(ident, method, params):
            if method == "initialize":
                return {"protocolVersion":"2025-06-18"}
            if method == "tools/list":
                return {"tools":[dict(name=ali.NAMES[t["name"]], inputSchema=t["inputSchema"])
                                 for t in ali.tools() if t["name"] in (sign,plan)]}
            if method == "tools/call":
                seen.append(params["name"])
                if params["name"] == ali.NAMES[sign]:
                    return {"structuredContent":{"items":[{"url":fake_url, "presignToken":fixture}]}}
                self.assertEqual(params["arguments"],dict(action="plan", presignToken=fixture))
                return {"structuredContent":{"status":"received"}}

        with patch.object(reader,"resource_review",return_value=True) as review, \
                patch.object(ali._Proxy, "post", side_effect=reply):
            args = dict(resource_id=rid, requests=[dict(operation="upload")])
            review.side_effect = [True,False]
            cancel = self.call(reader,sign,False,**args)
            review.side_effect = None
            msg = self.call(reader,sign,**args)
            review.assert_called_with(ALI,"local-oss-handoff",[fake_url])
            ref = msg["upload_ref"]
            self.assertRegex(ref, "^local-[a-f0-9]{32}$")
            _, fresh, fresh_ids = self.reader()
            with patch.object(fresh,"resource_review",return_value=True):
                self.call(fresh,plan,False,resource_id=fresh_ids["ali_core"],action="plan",presignToken=ref)
            self.call(reader,plan,False,resource_id=rid,action="plan",presignToken=fixture)
            ok = self.call(reader,plan,resource_id=rid,action="plan",presignToken=ref)
            replay = self.call(reader,plan,False,resource_id=rid,action="plan",presignToken=ref)
            for data in [cancel,msg,ok,replay]:
                self.assertNotIn(fake_url, str(data))
                self.assertNotIn(fixture, str(data))
            self.assertEqual(seen,[ali.NAMES[sign],ali.NAMES[sign],ali.NAMES[plan]])
            self.runner.assert_not_called()

    def test_core_revoked_during_discovery_does_not_submit(self):
        session, reader, ids = self.reader()
        def reply(ident, method, params):
            if method == "initialize":
                return {"protocolVersion":"2025-06-18"}
            if method == "tools/list":
                session.revoke()
                return {"tools":[TASK_TOOL]}
        with patch.object(reader, "resource_review", return_value=True) as review, \
                patch.object(self.api.qs_ali._Proxy, "post", side_effect=reply) as post:
            with self.assertRaises(R.Expired):
                self.call(reader, "alibabacloud___gettask", resource_id=ids["ali_core"], processID="fixture")
            review.assert_called_once()
            self.assertEqual([c.args[1] for c in post.call_args_list],
                             ["initialize", "notifications/initialized", "tools/list"])

    def test_stale_confirmation_and_reply(self):
        session, reader, ids = self.reader()
        with patch.object(reader,"resource_review",side_effect=lambda *_: (session.revoke(),True)[1]):
            with self.assertRaises(R.Expired):
                self.call(reader,"cvm_start",resource_id=ids["tc_account"],**START)
        self.runner.assert_not_called()
        session, reader, ids = self.reader()
        self.runner.side_effect = lambda *_: (session.revoke(), "1:00 up 2 days")[1]
        with self.assertRaises(R.Expired):
            self.call(reader,"exec",target_id=ids["ssh_workspace"],action="uptime")
        self.runner.assert_called_once()
        _, reader, ids = self.reader()
        reader.until = time.time() - 10
        with self.assertRaises(R.Expired):
            self.call(reader,"center-list")


if __name__ == "__main__":
    unittest.main()
