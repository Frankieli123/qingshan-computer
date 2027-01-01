"""Offline integration tests. Only a fixed local helper runs against private fixtures."""
import hashlib
import json
import os
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import qs_ssh as ssh

BASE=dict(type="ssh", label="测试", profile="local-fixture", region="",instance="",
          workspace="/home/somebody/qs", writable=True)


class Contracts(unittest.TestCase):
    def test_catalog(self):
        self.assertEqual({t["name"] for t in ssh.tools()},
                         {"list_profiles","exec","fs_list","fs_write","fs_read"})
        self.assertEqual(len(ssh.tools(dict(BASE,writable=False))),4)
        self.assertEqual(len(ssh.tools(dict(BASE,workspace=""))),2)
        for tool in ssh.tools():
            spec=tool["inputSchema"]
            self.assertFalse(spec["additionalProperties"])
            self.assertEqual("target_id" in spec["required"],tool["name"]!="list_profiles")
            self.assertEqual(tool["annotations"]["readOnlyHint"],tool["name"]!="fs_write")
        listing=ssh.invoke(BASE,"list_profiles",{},None)
        self.assertNotIn(BASE["profile"],json.dumps(listing))
        self.assertNotIn(BASE["workspace"],json.dumps(listing))
        self.assertTrue(listing["profiles"][0]["writable"])

    def test_fixed_checks(self):
        seen=[]
        def run(program,argv,payload):
            self.assertEqual(program,"ssh")
            self.assertEqual(payload,b"")
            self.assertIn("-oStrictHostKeyChecking=yes",argv)
            self.assertIn("-oForwardAgent=no",argv)
            self.assertIn("-oClearAllForwardings=yes",argv)
            self.assertIn("-oBatchMode=yes",argv)
            self.assertIn("-oPermitLocalCommand=no",argv)
            self.assertEqual(argv[-3:-1],["--",BASE["profile"]])
            seen.append(argv[-1])
            return "fixture\n"
        for action in ["uptime","system","disk","memory","clock"]:
            data=ssh.invoke(BASE,"exec",{"action":action},run)
            self.assertEqual(data["stdout"],"fixture")
        self.assertEqual(seen,["/usr/bin/uptime","/usr/bin/uname -srmo","/usr/bin/df -hP /",
                               "/usr/bin/free -m","/usr/bin/date -u +%FT%TZ"])

    def test_reject_before_launch(self):
        seen=[]
        def reject(name,params,row=BASE):
            with self.assertRaises(ValueError):
                ssh.invoke(row,name,params,lambda *args:seen.append(args))
        for bad in ["--other","aa bb","test@other","invalid\n"]:
            reject("exec",{"action":"uptime"},dict(BASE,profile=bad))
        reject("exec",{"action":"uptime","params":[]})
        reject("exec",{"action":"disk -a"})
        reject("fs_list",{"path":".","other":0})
        for root in ["/","/srv","/home/test","/home/owner/.ssh","/root/files","/etc/foo","/srv/private/../files",
                     "/usr/bin/node","/sys/class","/var/log",None]:
            reject("fs_list",{"path":"."},dict(BASE,workspace=root))
        for path in ["/etc/hosts","../home","a/../b","x/y/","z/.ssh/id_rsa","hello/./test","~/.ssh",
                     ".qingshan-backups","secret.pem","my.env","api-key.txt","token.json","client.key",
                     "a/credentials","foo\\bar","A\x00","a\u202eb","foo//test","file\n","a"*256]:
            reject("fs_read",{"path":path})
        params=dict(path="sample",content="text",expected_sha256="new")
        reject("fs_write",params,dict(BASE,writable=False))
        reject("fs_write",dict(params,expected_sha256="unknown"))
        reject("fs_write",dict(params,content="\0"))
        reject("fs_write",dict(params,content="中"*50000))
        self.assertEqual(seen,[])

    def test_omit_errors(self):
        for value in ["NO_RAW_FIXTURE", '{"ok":false,"reason":"NO_RAW_FIXTURE"}',
                      '{"ok": true,"content":"NO_RAW_FIXTURE","size":14,"sha256":"bad"}']:
            with self.assertRaises(ValueError) as ex:
                ssh.invoke(BASE,"fs_read",dict(path="sample"),lambda *args:value)
            self.assertNotIn("NO_RAW_FIXTURE",str(ex.exception))
        def fail(*args):raise RuntimeError("NO_RAW_FIXTURE")
        with self.assertRaises(ValueError) as ex:
            ssh.invoke(BASE,"exec",dict(action="system"),fail)
        self.assertNotIn("NO_RAW_FIXTURE",str(ex.exception))


@unittest.skipUnless(sys.platform.startswith("linux") and getattr(os,"geteuid",lambda:0)()!=0,
                     "Linux target fixture requires a non-root user")
class Workspace(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(prefix="qsfixture-",dir="/tmp")
        self.addCleanup(tmp.cleanup)
        self.base=Path(tmp.name)
        self.root=self.base/"private"
        self.root.mkdir(mode=0o700)
        self.row=dict(BASE,workspace=str(self.root))

    def run_fixture(self,program,argv,stdin):
        assert program=="ssh" and argv[-1]==ssh._FILE_COMMAND
        assert self.row["workspace"] not in argv[-1]
        command=shlex.split(argv[-1])
        assert command==["/usr/bin/python3","-I","-B","-X","utf8","-c",ssh._FILE_PROGRAM]
        command[0]=sys.executable
        return subprocess.run(command,input=stdin,capture_output=True,check=True,
                              timeout=5,cwd=self.base).stdout.decode()

    def call(self,name,**kwargs):
        return ssh.invoke(self.row,name,kwargs,self.run_fixture)

    def test_lifecycle(self):
        folder=self.root/"项目 A"
        folder.mkdir(mode=0o700)
        path="项目 A/test.txt"
        before="中文脚本只作数据。\nThis is 'data' only."
        row=self.call("fs_write",path=path,content=before,expected_sha256="new")
        self.assertIsNone(row["backup"])
        self.assertEqual(row["sha256"],hashlib.sha256(before.encode()).hexdigest())
        self.assertEqual(self.call("fs_read",path=path)["content"],before)
        self.assertFalse(self.call("fs_write",path=path,content=before,expected_sha256=row["sha256"])["changed"])
        for stale in ("new","0"*64):
            with self.assertRaisesRegex(ValueError,"版本"):
                self.call("fs_write",path=path,content="not written",expected_sha256=stale)
        self.assertEqual((self.root/path).read_text(),before)
        after=self.call("fs_write",path=path,content="after",expected_sha256=row["sha256"])
        self.assertEqual((self.root/".qingshan-backups"/after["backup"]).read_text(),before)
        self.assertEqual([x["name"] for x in self.call("fs_list",path=".")["entries"]],["项目 A"])
        self.assertEqual([x["name"] for x in self.call("fs_list",path="项目 A")["entries"]],["test.txt"])
        self.assertEqual(self.call("fs_read",path=path)["content"],"after")

    def test_paths(self):
        outside=self.base/"other"
        outside.write_text("unshared")
        (self.root/"link").symlink_to(outside)
        (self.root/"folder").symlink_to(self.base)
        os.link(outside,self.root/"hard")
        (self.root/"notes.txt").write_text("safe")
        (self.root/"token.json").write_text("unshared")
        (self.root/"application").write_text("not a document")
        (self.root/"application").chmod(0o700)
        self.assertEqual([x["name"] for x in self.call("fs_list",path=".")["entries"]],["notes.txt"])
        for path in ["link","folder/other","hard","application"]:
            with self.assertRaises(ValueError):
                self.call("fs_read",path=path)
            with self.assertRaises(ValueError):
                self.call("fs_write",path=path,content="unused",expected_sha256="new")
        self.assertEqual(outside.read_text(),"unshared")
        self.root.chmod(0o755)
        with self.assertRaises(ValueError):
            self.call("fs_list",path=".")

    def test_text(self):
        f=self.root/"t"
        for bad in [b"a"*131073,b"a\0b",b"\xff",b"token: FAKE_FIXTURE"]:
            f.write_bytes(bad)
            with self.assertRaises(ValueError):
                self.call("fs_read",path="t")
        f.write_bytes(b"t"*131072)
        self.assertEqual(self.call("fs_read",path="t")["size"],131072)

    def test_backup_unavailable(self):
        file=self.root/"source.txt"
        file.write_text("a")
        (self.root/".qingshan-backups").symlink_to(self.base)
        with self.assertRaises(ValueError):
            self.call("fs_write",path="source.txt",content="b",expected_sha256=hashlib.sha256(b"a").hexdigest())
        self.assertEqual(file.read_text(),"a")


if __name__=="__main__":
    unittest.main()
