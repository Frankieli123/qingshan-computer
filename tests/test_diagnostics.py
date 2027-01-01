"""Local metadata-only diagnostics tests, without accessing the user's Mac."""
import importlib.util
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

spec=importlib.util.spec_from_file_location("diagnostic_reader",Path(__file__).resolve().parents[1]/"macos/reader.py")
R=importlib.util.module_from_spec(spec)
spec.loader.exec_module(R)

class Diagnostics(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        home=Path(self.tmp.name)/"documents"
        home.mkdir()
        self.root=home
        other=Path(self.tmp.name)/"lease"
        other.mkdir()
        for n in range(7):
            (home/f"report-{n}.txt").write_bytes(b"sample")
        fd=os.open(home,R.DIR)
        self.addCleanup(os.close,fd)
        self.reader=R.Reader.__new__(R.Reader)
        self.reader.roots={"文稿":fd}
        self.reader.locations={"文稿":str(home)}
        self.reader.demo_roots=set()
        self.reader.session=other.stat()
        self.reader.check=lambda:None

    def test_entry_limit(self):
        with patch.object(R,"SCAN_LIMIT",3):
            result=self.reader.folder_usage("文稿",6,2)
        self.assertTrue(result["partial"])
        self.assertIn("entry_limit",result["limits"])
        self.assertEqual(result["entries_examined"],3)
        self.assertEqual(result["visible_files"],3)
        self.assertEqual(len(result["largest_files"]),2)
        self.assertEqual(len(list(self.root.iterdir())),7)

    def test_time_limit(self):
        with patch.object(R,"SCAN_SECONDS",0):
            result=self.reader.folder_usage("文稿",6,2,"report")
        self.assertTrue(result["partial"])
        self.assertIn("time_limit",result["limits"])
        self.assertEqual(result["matches"],[])

    def test_demo_root_privacy(self):
        self.reader.demo_roots={"文稿"}
        self.assertEqual(self.reader.storage_capacity()["filesystems"],[])
        with self.assertRaises(R.Refused):
            self.reader.system_summary()
        with self.assertRaises(R.Refused):
            self.reader.folder_usage("文稿",2,2)

    def test_revoked(self):
        calls=[]
        def check():
            calls.append(1)
            if len(calls)>1:
                raise R.Expired()
        self.reader.check=check
        with self.assertRaises(R.Expired):
            self.reader.folder_usage("文稿",2,2)
        self.assertEqual(len(list(self.root.iterdir())),7)

if __name__=="__main__":
    unittest.main()
