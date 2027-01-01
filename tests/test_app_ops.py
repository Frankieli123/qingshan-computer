"""Run python3 -IB qa/test_app_ops.py. Generated workspace and app fixtures only."""
import importlib.util
import json
import os
from pathlib import Path
import plistlib
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('app_ops', Path(__file__).resolve().parents[1]/'macos/app_ops.py')
a = importlib.util.module_from_spec(spec)
spec.loader.exec_module(a)


def put(p,content=b'fiction'):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(content)
    return p


def app(apps, name='SiYuan', identifier=a.SIYUAN):
    bundle = apps/(name+'.app')
    meta = dict(CFBundleIdentifier=identifier,CFBundleExecutable=name,CFBundlePackageType='APPL')
    put(bundle/'Contents/Info.plist',plistlib.dumps(meta))
    put(bundle/('Contents/MacOS/'+name)).chmod(0o755)
    return bundle


class AppTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        temp = Path(self.tmp.name)
        self.home = temp/'Users/test'
        self.home.mkdir(parents=True)
        self.local = self.home/'Applications'
        self.local.mkdir()
        self.system = temp/'Applications'
        self.system.mkdir()
        self.other = put(self.home/'keep.txt')
        self.trash = put(self.home/'.Trash/keep.txt')
        self.root = self.home/'SiYuan'
        self.doc = put(self.root/'data/assets/image.txt')
        self.conf = put(self.root/'conf/conf.json')
        self.repo = put(self.root/'repo/objects/00/first')
        self.running = patch.object(a,'_check_idle').start()
        patch.object(a,'_actual_locations',return_value=(self.home,self.system)).start()
        self.addCleanup(patch.stopall)
        self.ops = a.AppOps(self.home,lambda:None)

    def tearDown(self):
        self.assertEqual(self.other.read_bytes(),b'fiction')
        self.assertTrue(self.trash.exists())

    def args(self,data=True,query='思源笔记'):
        rows = self.ops.list_apps(query)['apps']
        self.assertEqual(len(rows),1)
        r=rows[0]
        self.assertEqual(len(r['version']),64)
        return r['bundle_id'],r['scope'],r['version'],data

    def test_app_and_data(self):
        b=app(self.system)
        adjacent=app(self.system,'Notion','notion.id')
        (b/'Contents/alias').symlink_to(self.other)
        (self.root/'data/link').symlink_to(self.other)
        support=put(self.home/'Library/Application Support/SiYuan/Cache/some.tmp')
        pref=put(self.home/'.siyuan/workspace.json')
        state=put(self.home/'Library/Preferences/org.b3log.siyuan.plist')
        for q in range(1024):
            put(self.root/'repo/objects'/('%02x'%(q%256))/str(q))
        args=self.args(query='思源')
        self.assertEqual(args,self.args(query='siyuan'))
        self.assertEqual(args[1],'system')
        p=self.ops.preview(*args)
        self.assertEqual(len(p['paths']),5)
        self.assertFalse(p['data_only'])
        self.assertTrue(self.doc.exists())
        out=self.ops.apply(*args,json.loads(json.dumps(p)))
        self.assertTrue(out['ok'],out)
        self.assertEqual(out['removed_items'],5)
        self.assertEqual(out['removed_files'],p['files'])
        self.assertFalse(any(t.exists() for t in (b,self.root,support,pref,state)))
        self.assertTrue(adjacent.exists())

    def test_uninstall_app_only(self):
        b=app(self.local)
        args=self.args(False)
        self.assertEqual(args[1],'user')
        p=self.ops.preview(*args)
        self.assertEqual(p['paths'],[str(b)])
        self.assertTrue(self.ops.apply(*args,p)['ok'])
        self.assertTrue(self.doc.exists())
        with self.assertRaises(a.AppError):self.ops.preview(*args)

    def test_workspace_only(self):
        args=self.args()
        with self.assertRaises(a.AppError):self.ops.preview(*args[:3],False)
        p=self.ops.preview(*args)
        self.assertTrue(p['data_only'])
        self.assertEqual(p['paths'],[str(self.root)])
        self.assertTrue(self.ops.apply(*args,p)['ok'])
        self.assertFalse(self.root.exists())
        self.assertEqual(self.ops.list_apps('SiYuan')['apps'],[])

    def test_unrecognized(self):
        app(self.local,'SiYuan','com.apple.example')
        app(self.local,'Other','org.b3log.siyuan')
        app(self.system,'Safari','com.apple.Safari')
        self.conf.unlink()
        self.assertFalse(self.ops.list_apps()['apps'])

    def test_link_block(self):
        b=app(self.system)
        (self.home/'.siyuan').symlink_to(self.other)
        with self.assertRaises(a.AppError):self.ops.preview(*self.args())
        self.assertTrue(b.exists())

    def test_changed(self):
        b=app(self.local)
        args=self.args()
        p=self.ops.preview(*args)
        self.doc.write_bytes(b'new content')
        out=self.ops.apply(*args,p)
        self.assertFalse(out['ok'] or out['partial'])
        self.assertTrue(b.exists())
        p=self.ops.preview(*args)
        p['paths']=[str(self.other)]
        self.assertFalse(self.ops.apply(*args,p)['ok'])
        self.assertTrue(b.exists())
        self.running.side_effect=a.AppError('仍在运行')
        with self.assertRaises(a.AppError):self.ops.preview(*args)

    def test_non_siyuan(self):
        b=app(self.local,'VLC','org.videolan.vlc')
        args=self.args(False,'vlc')
        with self.assertRaises(a.AppError):self.ops.preview(*args[:3],True)
        with self.assertRaises(a.AppError):self.ops.preview(*args[:3],0)
        with self.assertRaises(a.AppError):self.ops.preview(args[0],'../../',args[2],False)
        with self.assertRaises(a.AppError):self.ops.preview(args[0],'system',args[2],False)
        p=self.ops.preview(*args)
        self.assertTrue(self.ops.apply(*args,p)['ok'])
        self.assertFalse(b.exists())
        self.assertTrue(self.doc.exists())

    def test_partial(self):
        b=app(self.local)
        args=self.args()
        p=self.ops.preview(*args)
        fn=os.unlink
        def block(name,**kw):
            if name=='image.txt':raise PermissionError()
            return fn(name,**kw)
        with patch('os.unlink',side_effect=block):
            out=self.ops.apply(*args,p)
        self.assertFalse(out['ok'])
        self.assertTrue(out['partial'])
        self.assertTrue(self.doc.exists())
        self.assertFalse(b.exists())

    def test_revoke(self):
        args=self.args()
        p=self.ops.preview(*args)
        def revoke():
            if self.ops.last_result and self.ops.last_result['removed_files']:
                raise OSError('session revoked')
        self.ops.check=revoke
        with self.assertRaisesRegex(OSError,'session revoked'):
            self.ops.apply(*args,p)
        self.assertEqual(self.ops.last_result['removed_files'],1)

    def test_missing_markers(self):
        self.conf.unlink()
        self.assertFalse(self.ops.list_apps()['apps'])
        app(self.system)
        with self.assertRaises(a.AppError):self.ops.preview(*self.args())
        self.assertTrue(self.doc.exists())

    def test_limits(self):
        args=self.args()
        with patch.object(a,'_MAX_FILES',2):
            with self.assertRaises(a.AppError): self.ops.preview(*args)
        self.assertTrue(self.doc.exists())

    def test_access_fallback(self):
        app(self.system)
        with patch.object(os, 'supports_dir_fd', set()):
            args=self.args()
            p=self.ops.preview(*args)
            self.assertTrue(self.ops.apply(*args,p)['ok'])

    def test_unrecognized_state(self):
        app(self.local)
        put(self.home/'.siyuan/unknown.dat')
        with self.assertRaisesRegex(a.AppError,'~/.siyuan'):
            self.ops.preview(*self.args())


if __name__=='__main__':
    unittest.main()
