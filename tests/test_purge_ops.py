"""python3 -IB qa/test_purge_ops.py. Nothing outside the generated fixtures is mutated."""
import ast
import contextlib
import importlib.util
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1] / "macos"


def load(name, file):
    spec = importlib.util.spec_from_file_location(name, ROOT / file)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


r = load("qs_reader", "reader.py")
p = load("qs_purge_test", "purge_ops.py")


class TestPurge(unittest.TestCase):
    def setUp(self):
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.base = Path(self.stack.enter_context(tempfile.TemporaryDirectory(dir="/tmp", prefix="purge330-")))
        self.session = self.base / "session"
        self.root = self.base / "work"
        self.readonly = self.base / "readonly"
        self.outside = self.base / "outside"
        for target in (self.session, self.root, self.readonly, self.outside):
            target.mkdir(mode=0o700)
        self.guard = self.outside / "unchanged.txt"
        self.guard.write_text("preserve")
        config = dict(owner=os.getpid(), until=time.time()+3600, roots=[])
        for name, folder, writable in (("写", self.root, True), ("只读", self.readonly, False)):
            st = folder.stat()
            config["roots"].append(dict(name=name, path=str(folder), writable=writable, dev=st.st_dev, ino=st.st_ino))
        (self.session / "folders.json").write_text(json.dumps(config))
        (self.session / "live").touch()
        self.reader = r.Reader(str(self.session), self.stack)
        self.ops = p.PurgeOps(self.reader, lambda: None)
        self.t = self.root / "要移除"
        self.t.mkdir()
        self.ordinary = self.t / "普通文件.txt"
        self.ordinary.write_text("data")

    def tearDown(self):
        self.assertEqual(self.guard.read_text(), "preserve")
        if self.root.exists():
            self.assertFalse((self.root / ".qingshan-recovery").exists())

    def args(self, path):
        return "写/" + path.relative_to(self.root).as_posix(), r.version(path.lstat())

    def denied(self, path):
        with self.assertRaises(p.PurgeError):
            self.ops.preview(*self.args(path))

    def test_syntax_and_interface(self):
        ast.parse((ROOT / "purge_ops.py").read_text(), feature_version=(3,9))
        params = self.args(self.ordinary)
        pre = self.ops.preview(*params)
        self.assertEqual(pre["paths"], [str(self.ordinary)])
        self.assertEqual(pre["files"], 1)
        self.assertEqual(pre["directories"], 0)
        self.assertEqual(pre["bytes"], 4)
        self.assertEqual(pre["kind"], "file")
        self.assertEqual(json.loads(json.dumps(pre)), pre)
        self.assertEqual(self.ordinary.read_text(), "data")
        self.assertTrue(self.ops.apply(*params, pre)["ok"])
        self.assertFalse(self.ordinary.exists())
        self.assertEqual(list(self.t.iterdir()), [])
        with self.assertRaises(p.PurgeError):
            self.ops.apply(*params, pre)

    def test_real_nonempty_tree(self):
        for name in ("空文件夹", "项目/a", "项目/b"):
            (self.t/name).mkdir(parents=True)
        for j in range(218):
            (self.t/"项目"/"a"/("picture %d.png"%j)).write_bytes(b"abc")
        args = self.args(self.t)
        pre = self.ops.preview(*args)
        self.assertEqual(pre, self.ops.preview(*args))
        self.assertEqual(pre["kind"], "directory")
        self.assertEqual(pre["files"], 219)
        self.assertEqual(pre["directories"], 5)
        self.assertEqual(pre["bytes"], 4+218*3)
        result = self.ops.apply(*args, pre)
        self.assertEqual(result, dict(ok=True,permanent=True,files=219,directories=5,bytes=4+218*3))
        self.assertEqual(list(self.root.iterdir()), [])

    def test_protected_names_and_nested_items(self):
        for name in (".hidden", ".DS_Store", ".qingshan-recovery", "looks.app", "System", "Logo.dmg", "x.key",
                     "Preferences", "写真.photoslibrary", "发票.command", "a∕.pkg", "id_rsa", "z.sh", "x.mobileconfig",
                     "SiYuan", "x\u202e.txt", "._foo", "install.py", "hello.exe", "Info.plist"):
            with self.subTest(name=name):
                f = self.t / name
                f.mkdir()
                self.denied(f)
                self.denied(self.t)
                f.rmdir()
        for name in ("Desktop", "Downloads", "文稿", "Documents", "pictures", "Music"):
            f = self.root / name
            f.mkdir()
            self.denied(f)
            allowed = f / "sample.pdf"
            allowed.touch()
            self.assertEqual(self.ops.preview(*self.args(allowed))["kind"], "file")

    def test_immutable_links_and_special_files(self):
        for magic in (b"#!", b"MZtest", b"\x7fELF", b"\xcf\xfa\xed\xfe"):
            self.ordinary.write_bytes(magic)
            self.denied(self.t)
        self.ordinary.write_bytes(b"ordinary")
        self.ordinary.chmod(0o755)
        self.denied(self.t)
        self.ordinary.chmod(0o600)
        link = self.t / "ref"
        link.symlink_to(self.outside, target_is_directory=True)
        self.denied(self.t)
        self.denied(link / self.guard.name)
        link.unlink()
        os.link(self.guard, link)
        self.denied(self.t)
        link.unlink()
        os.mkfifo(link)
        self.denied(self.t)
        link.unlink()
        with patch.object(r, "visible", return_value=False):
            self.denied(self.ordinary)

    def test_root_readonly_and_malformed(self):
        ignored = self.readonly / "a.txt"
        ignored.touch()
        for target in ("写", "写/.", "写/..", "写/../only", "写//test", "写/.hidden", "/tmp", "只读/a.txt", "", None):
            with self.assertRaises(p.PurgeError):
                self.ops.preview(target, r.version(ignored.lstat()))
        for version in (None, False, "", "new", "v1:12345", "v1:" + "1"*200):
            with self.assertRaises(p.PurgeError):
                self.ops.preview(self.args(self.ordinary)[0], version)
        st = self.t.stat()
        self.reader.identities[(st.st_dev, st.st_ino)] = False
        self.denied(self.t)

    def test_workspace_and_contents_protected(self):
        (self.t/"conf").mkdir()
        (self.t/"conf"/"conf.json").write_text("{}")
        (self.t/"data").mkdir()
        inside = self.t / "data" / "test.txt"
        inside.touch()
        self.denied(self.t)
        self.denied(inside)
        (self.t/"conf"/"conf.json").unlink()
        (self.t/"reader.py").touch()
        (self.t/"Start.command").touch()
        self.denied(self.ordinary)

    def test_stale_descendant_and_preview_replay(self):
        args = self.args(self.t)
        pre = self.ops.preview(*args)
        self.ordinary.write_text("new content")
        self.assertEqual(args, self.args(self.t))
        with self.assertRaises(p.PurgeError):
            self.ops.apply(*args, pre)
        self.assertEqual(self.ordinary.read_text(), "new content")
        pre = self.ops.preview(*args)
        with self.assertRaises(p.PurgeError):
            self.ops.apply(*args, dict(pre, paths=[str(self.guard)]))
        with self.assertRaises(p.PurgeError):
            self.ops.apply(*args, dict(pre, fingerprint="x"))
        with self.assertRaises(p.PurgeError):
            self.ops.apply(*self.args(self.ordinary), pre)
        self.assertTrue(self.t.is_dir())

    def test_mounted_workspace_marker_is_not_opened(self):
        (self.t/"conf").mkdir()
        (self.t/"data").mkdir()
        real = self.reader.inspect
        def guard(parent, part, device):
            if part=="conf":
                raise r.Refused()
            return real(parent, part, device)
        with patch.object(self.reader, "inspect", side_effect=guard):
            self.denied(self.ordinary)
        self.assertTrue(self.ordinary.exists())

    def test_hidden_child_added_between_review_and_apply(self):
        args = self.args(self.t)
        pre = self.ops.preview(*args)
        added = self.t/".DS_Store"
        added.touch()
        with self.assertRaises(p.PurgeError):
            self.ops.apply(*args, pre)
        self.assertTrue(added.is_file() and self.ordinary.is_file())

    def test_capacity_is_shared_by_pending_subdirectories(self):
        for n in ("a", "b"):
            d=self.t/n
            d.mkdir()
            (d/"inside.txt").touch()
        with patch.object(p, "MAX_ITEMS", 5):
            self.denied(self.t)
        with patch.object(p, "MAX_ITEMS", 6):
            self.assertEqual(self.ops.preview(*self.args(self.t))["files"],3)

    def test_root_replaced(self):
        args = self.args(self.ordinary)
        pre = self.ops.preview(*args)
        before = self.base / "before"
        self.root.rename(before)
        self.root.symlink_to(self.outside, target_is_directory=True)
        with self.assertRaises(p.PurgeError):
            self.ops.apply(*args, pre)
        self.assertTrue((before/self.t.name/self.ordinary.name).exists())

    def test_callback_race_preserves_replacement(self):
        args = self.args(self.ordinary)
        pre = self.ops.preview(*args)
        calls = []
        def on_check():
            calls.append(1)
            if len(calls) == 4:  # final callback before the unlink
                self.ordinary.unlink()
                self.ordinary.symlink_to(self.guard)
        self.ops.check = on_check
        with self.assertRaises(p.PurgeError):
            self.ops.apply(*args, pre)
        self.assertEqual(len(calls),4)
        self.assertTrue(self.ordinary.is_symlink())

    def test_callback_parent_replaced(self):
        args = self.args(self.ordinary)
        pre = self.ops.preview(*args)
        calls = []
        before = self.outside / "moved"
        def on_check():
            calls.append(1)
            if len(calls) == 4:
                self.t.rename(before)
                self.t.mkdir()
                (self.t / self.ordinary.name).write_text("replacement")
        self.ops.check=on_check
        with self.assertRaises(p.PurgeError):
            self.ops.apply(*args, pre)
        self.assertEqual((before/self.ordinary.name).read_text(), "data")
        self.assertEqual(self.ordinary.read_text(), "replacement")

    def test_revocation(self):
        args = self.args(self.ordinary)
        pre = self.ops.preview(*args)
        calls = []
        def on_check():
            calls.append(1)
            if len(calls) == 4:
                raise OSError("cancelled")
        self.ops.check = on_check
        with self.assertRaisesRegex(OSError, "cancelled"):
            self.ops.apply(*args, pre)
        self.assertTrue(self.ordinary.exists())
        (self.session/"live").unlink()
        with self.assertRaises(r.Expired):
            self.ops.apply(*args, pre)

    def test_partial(self):
        (self.t/"z.txt").write_text("abcd")
        args=self.args(self.t)
        pre=self.ops.preview(*args)
        original=os.unlink
        count=[]
        def break_after_first(*a,**kw):
            if count: raise PermissionError("do not disclose")
            count.append(1)
            original(*a,**kw)
        with patch.object(os, "unlink", side_effect=break_after_first):
            result=self.ops.apply(*args, pre)
        self.assertFalse(result['ok'])
        self.assertEqual(result['code'], "PARTIAL")
        self.assertEqual(result['files'],1)
        self.assertEqual(len(list(self.t.iterdir())),1)

    def test_caps(self):
        with patch.object(p, "MAX_ITEMS", 1):
            self.denied(self.t)
        with patch.object(p, "MAX_PATH_BYTES", 2):
            self.denied(self.t)


if __name__=="__main__":
    unittest.main()
