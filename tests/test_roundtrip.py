"""4.3 package tests. macOS dialog and app install locations use private fixtures.
The stdio MCP reader, management server, and file operations are the real code.
No network requests; no changes to existing apps/user files.
"""
import contextlib,importlib.util,json,os,plistlib,sys,tempfile,time,threading,zipfile,ast
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace

def run(base):
    spec=importlib.util.spec_from_file_location('test_s',base/'supervisor.py')
    s=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(s)
    m=s.management_module()
    for path in base.glob("*.py"):ast.parse(path.read_text(),feature_version=(3,9))
    with tempfile.TemporaryDirectory(prefix='qstest',dir='/tmp') as work:
        tmp=Path(work); home=tmp/'people'/'person';home.mkdir(parents=True)
        apps=tmp/'Applications';apps.mkdir()
        ro=tmp/'locked';ro.mkdir()
        def put(p,b=b'x'):
            p.parent.mkdir(parents=True,exist_ok=True)
            p.write_bytes(b);return p
        protected=put(ro/'keep.txt')
        app=apps/'SiYuan.app'
        put(app/'Contents/Info.plist',plistlib.dumps(dict(CFBundleIdentifier=m.A.SIYUAN,CFBundleExecutable='SiYuan',CFBundlePackageType='APPL')))
        put(app/'Contents/MacOS/SiYuan').chmod(0o755)
        (app/'link').symlink_to(protected)
        workspace=home/'SiYuan'
        put(workspace/'conf/conf.json',b'{}')
        put(workspace/'data/notes.sy')
        put(home/'Documents'/'keep.txt')
        for i in range(250):
            put(workspace/'repo/objects'/str(i%13)/str(i))
        m.A._actual_locations=lambda:(home,apps)
        m.A._check_idle=lambda i:None
        def row(name,p,w):
            st=p.stat()
            return dict(name=name,path=str(p),dev=st.st_dev,ino=st.st_ino,writable=w)
        rows=[row("我的文件",home,True),row('位置2',ro,False)]
        cfg=dict(roots=rows,all_mac=True,renew=True,check=True,backup=False)
        def ses():return s.Session('/usr/bin/python3',cfg)
        x=ses()
        s.preflight(x)
        assert "1 个可写位置" in s.write_check(s.Session('/usr/bin/python3',dict(cfg,write_test=True)))
        for case in [x,s.Session('/usr/bin/python3',dict(cfg,backup=True)),
                     s.Session('/usr/bin/python3',dict(cfg,roots=[rows[1]]))]:
            with s.lease(case) as l:
                srv=m.Manager(l,lambda a,b:None)
                assert not srv.open()
                srv.close()
                with s.LocalReader(l) as c:
                    assert not c.call('mac_status',{})['management']['permanent_delete']
        print("PASS genuine preflight, local write probe, backup and check-only isolation")
        x=ses()
        x.check_only=False # isolated fake official connection, no client or key
        x.renew=True
        with s.lease(x) as l:
            # Override only the test process home resolver. Use production stdio reader unchanged.
            stub='import runpy,pwd,sys,types;home=sys.argv.pop(1);pwd.getpwuid=lambda u:types.SimpleNamespace(pw_dir=home);sys.argv=sys.argv[1:];runpy.run_path(sys.argv[0],run_name="__main__")'
            l.reader=l.reader[:-2]+['-c',stub,str(home)]+l.reader[-2:]
            events=[]
            srv=m.Manager(l,lambda a,b:events.append((a,b)))
            srv.home=home
            assert srv.open()
            srv.connect(True)
            try:
                with s.LocalReader(l) as client:
                    def call(name,**args):
                        l.tick()
                        raw=client.request('tools/call',dict(name=name,arguments=args))
                        val=json.loads(raw['content'][0]['text'])
                        assert val['ok']==(not raw['isError'])
                        return val
                    def wait(job):
                        assert job.get('state')=='checking' and not job['completed'],job
                        for i in range(200):
                            v=call("mac_action_status",job_id=job['job_id'])
                            if v.get('state') not in ['checking','awaiting_mac','running']:return v
                            time.sleep(.025)
                        raise AssertionError('not completed')
                    def purge(path):
                        par,leaf=path.rsplit('/',1)
                        target=next(e for e in call('mac_list',path=par)['entries'] if e['name']==leaf)
                        return call("mac_delete_permanently",path=path,expected_version=target['version'])
                    def confirm(*params): return 'CONFIRMED'
                    tools=client.request('tools/list',{})['tools']
                    assert len(tools)==24
                    attrs={t['name']:t['annotations'] for t in tools}
                    for n in ('file_purge','app_uninstall','app_quit','app_force_quit','window_act'):
                        assert attrs[n]['destructiveHint'] and not attrs[n]['readOnlyHint']
                    for n in ('app_query','task_status','file_query','device_context','storage_report','file_read'):assert attrs[n]['readOnlyHint']
                    st=call("mac_status");assert st['management']['app_uninstall'] and st['management']['permanent_delete'] and st['management']['app_quit']
                    assert st['version']=='4.6.0' and st['catalog_size']==24
                    assert st['management']['app_force_quit'] and st['management']['app_install_assist']
                    assert not attrs['install_assist']['destructiveHint'] and not attrs['install_assist']['readOnlyHint']
                    print('PASS 24 MCP tools, version, permissions and annotations')
                    assert st["source_write_roots"]==["我的文件"]
                    source="我的文件/Documents/manifest.json"
                    manifest=json.dumps(dict(manifest_version=3,name="Example",version="1.0"))
                    new=call("mac_write",path=source,expected_version="new",content=manifest)
                    assert new["ok"] and call("file_read",path=source)["content"]==manifest
                    update=call("file_write",path=source,expected_version=new["version"],content=manifest+"\n")
                    assert update["ok"] and update["backup_id"]
                    assert call("mac_read",path=source)["content"]==manifest+"\n"
                    print("PASS stdio MCP direct manifest creation, edit and readback")
                    capacity=call("mac_storage_capacity")
                    assert capacity['ok'] and capacity['filesystems'],capacity
                    assert {label for fs in capacity['filesystems'] for label in fs['locations']}=={"我的文件","位置2"}
                    for fs in capacity['filesystems']:
                        assert fs["used_bytes"]+fs["free_bytes"]==fs["total_bytes"]
                        assert fs["available_bytes"]<=fs["free_bytes"]
                    info=call("mac_system_info")
                    assert info['ok'] and info['architecture'] and 'hostname' not in info and 'serial_number' not in info
                    inv=call("mac_app_inventory")
                    assert inv['ok'] and len(inv['apps'])==1 and inv['apps'][0]['bundle_id']==m.A.SIYUAN
                    root=home/'空间测试'
                    put(root/'video.mp4',b'v'*65536)
                    put(root/'photos'/'one.jpg',b'a'*7777)
                    put(root/'photos'/'two.jpg',b'b'*8888)
                    put(root/'deep'/'more'/'deeper'/'file.txt',b'example')
                    put(root/'passwords.txt',b'SENSITIVE')
                    put(root/'.hidden'/'secret.txt',b'SENSITIVE')
                    put(root/'Library'/'cache.txt',b'SENSITIVE')
                    put(root/'node_modules'/'file.txt',b'SENSITIVE')
                    (root/'linked.txt').symlink_to(protected)
                    (root/'linked_dir').symlink_to(ro,target_is_directory=True)
                    os.link(protected,root/'hardlink.txt')
                    report=call("mac_folder_usage",path="我的文件/空间测试")
                    assert report['ok'] and not report['partial'],report
                    assert report['visible_files']==4 and report['logical_bytes']==65536+7777+8888+7,report
                    assert report['largest_files'][0]['path']=="我的文件/空间测试/video.mp4",report
                    assert {i["path"] for i in report["largest_subfolders"]}=={"我的文件/空间测试/photos","我的文件/空间测试/deep"}
                    data=json.dumps(report,ensure_ascii=False)
                    for forbidden in ('passwords.txt','.hidden','secret.txt','Library','node_modules','linked.txt','linked_dir','hardlink.txt','SENSITIVE'):
                        assert forbidden not in data,forbidden
                    assert report['excluded_entries']>=7
                    short=call("mac_folder_usage",path="我的文件/空间测试",max_depth=1,top_limit=2)
                    assert short['partial'] and "depth_limit" in short["limits"] and len(short["largest_files"])<=2
                    for path in ["../空间测试","我的文件/../空间测试","我的文件/空间测试/Library","我的文件/空间测试/linked_dir","我的文件/空间测试/video.mp4"]:
                        assert not call("mac_folder_usage",path=path)['ok'],path
                    assert call("mac_folder_usage",path="位置2")['ok']
                    assert not call("mac_folder_usage",path="我的文件/空间测试",top_limit=100)['ok']
                    find=call("mac_find_files",path="我的文件/空间测试",query="jpg")
                    assert find['ok'] and len(find['matches'])==2 and find['matching_entries_seen']==2 and not find['more_matches'],find
                    one=call("mac_find_files",path="我的文件/空间测试",query="jpg",limit=1)
                    assert one['more_matches'] and len(one['matches'])==1 and one['matching_entries_seen']==2,one
                    assert not call("mac_find_files",path="我的文件/空间测试",query="password")['ok']
                    assert not call("mac_find_files",path="我的文件/空间测试",query="*.jpg")['ok']
                    assert protected.read_bytes()==b'x' and (root/'passwords.txt').read_bytes()==b'SENSITIVE'
                    (root/'hardlink.txt').unlink()
                    print('PASS read-only volume capacity, system basics, supported-app inventory, metadata usage, exclusions, depth and top limits, locked root and no mutation')
                    ctx=call('device_context',system=True)
                    assert ctx['platform']=='macOS' and len(ctx['session_id'])==32 and ctx['system']['ok'] and len(ctx['available'])==24,ctx
                    assert all(t['name'] in ctx['available'] for t in tools)
                    with patch.object(m.D,"permission_state",return_value=dict(accessibility=False,screen_capture=False)):
                        limited=call("device_context")
                        assert "window_act" not in limited["available"] and limited["unavailable"]["window_inspect"]=="mac_accessibility_required"
                        assert limited["desktop_permissions"]["screen_capture"] is False
                    assert call('storage_report',path='我的文件/不存在')['partial']
                    assert call('storage_report',path='我的文件/空间测试')['folder']['visible_files']==4
                    assert call('file_query',path='我的文件/空间测试',query='jpg',sort='largest')['matches'][0]['path'].endswith('two.jpg')
                    assert call('app_query')['apps'][0]['name']=='SiYuan'
                    assert not call('window_act',snapshot="0"*32,action='delete',element=1)['ok']
                    assert not call('web_open',url='file:///tmp/xxx')['ok']
                    assert not call('web_open',url='https://x.example.com/?password=never')['ok']
                    assert not call('desktop_open',action='launch',app='terminal')['ok']
                    assert not call('file_query',path='我的文件',limit=True)['ok']
                    f=call('file_query',path='我的文件/空间测试',extension='mp4',sort='newest')['matches'][0]
                    m.prompt=confirm
                    copied={"items":[dict(path=f['path'],expected_version=f['version'],destination='我的文件/copy.mp4')]}
                    code='ab'*16
                    ids=dict(session_id=ctx["session_id"],request_id=code)
                    assert not call("file_copy",**copied,request_id=code)["ok"]
                    assert not call("file_copy",**copied,request_id=code,session_id="0"*32)["ok"]
                    pending=call('file_copy',**copied,**ids)
                    ok=wait(pending)
                    again=call("file_copy",**copied,**ids)
                    assert again['deduplicated'] and again['job_id']==ok['job_id'] and again['completed']
                    history=call('task_status')
                    assert history['jobs'][0]['operation']=='file_copy' and history['active_job_id'] is None
                    assert 'copy.mp4' not in str(history) and history['jobs'][0]['finished_at']>=history['jobs'][0]['submitted_at']
                    assert call('file_copy',items=copied['items']*2,**ids)['code']=='REQUEST_CONFLICT'
                    print('PASS receipts, history, different payload conflict, session binding and no double submission')
                    assert ok['percent']==100 and ok['bytes_read_back']==ok['total_bytes'] and ok['processed_files']==1,ok
                    assert ok['completed'] and ok['source_retained'] and (home/'copy.mp4').read_bytes()==(root/'video.mp4').read_bytes(),ok
                    assert not wait(call('file_copy',**copied))['ok']
                    copied['items'][0]['destination']='位置2/ignored.mp4'
                    assert not wait(call('file_copy',**copied))['ok'] and not (ro/'ignored.mp4').exists()
                    copied['items'][0]['destination']='我的文件/oops.mp4'
                    copied['items'][0]['expected_version']='v1:old'
                    assert not wait(call('file_copy',**copied))['ok'] and not (home/'oops.mp4').exists()
                    print('PASS V4 unified catalog, filters, capabilities, input validation, content-verified copy and conflict handling')
                    srv.recent.clear()
                    old_digest=m.L.file_digest
                    for command in ('cancel','resume'):
                        entered=threading.Event()
                        unblock=threading.Event()
                        def gated(stream,check,report=None):
                            entered.set()
                            assert unblock.wait(10)
                            return old_digest(stream,check,report)
                        with patch.object(m.L,'file_digest',gated):
                            info=call('file_copy',items=[dict(path=f['path'],expected_version=f['version'],destination='我的文件/'+command+'.mp4')])
                            jid=info['job_id']
                            assert entered.wait(5)
                            assert call('task_status')['active_job_id']==jid
                            checking=call('task_status',job_id=jid)
                            assert checking['percent']<100 and checking['phase']=='verifying',checking
                            assert call('task_control',job_id=jid,action='pause')['ok']
                            unblock.set()
                            for ii in range(30):
                                if call('task_status',job_id=jid)['state']=='paused':break
                            else:raise AssertionError('not paused')
                            assert call('task_control',job_id=jid,action=command)['ok']
                            for ii in range(30):
                                res=call('task_status',job_id=jid)
                                if res['state'] not in ('paused','running'):break
                            assert res['state']==('completed' if command=='resume' else 'cancelled'),res
                            assert (home/(command+'.mp4')).exists()==(command=='resume')
                            assert not call('task_control',job_id=jid,action='resume')['ok']
                    print('PASS pause, resume, cancel and refusal to replay a finished request')
                    srv.recent.clear()
                    tree=home/'迁移源'
                    put(tree/'小目录/一.txt',b'abc')
                    put(tree/'小目录/二.txt',b'def')
                    (tree/'空目录').mkdir()
                    data=dict(path='我的文件/迁移源',destination='我的文件/迁移目标',expected_version=m.R.version(tree.stat()))
                    test=wait(call('file_copy',**data))
                    assert test.get('verified_files')==2 and test['completed'] and (home/'迁移目标/空目录').is_dir(),test
                    assert not wait(call('file_copy',**data))['ok']
                    retry=wait(call('file_copy',resume=True,**data))
                    assert retry['reused_files']==2 and retry['copied_files']==0,retry
                    put(home/'迁移目标/小目录/一.txt',b'xyz')
                    mismatch=wait(call('file_copy',resume=True,**data))
                    assert not mismatch['ok'] and (tree/'小目录/一.txt').read_bytes()==b'abc',mismatch
                    assert not wait(call('file_copy',**dict(data,destination='我的文件/迁移源/嵌套')))['ok']
                    srv.recent.clear()
                    batch=[dict(path='我的文件/迁移源/小目录/'+name+'.txt',destination='我的文件/'+name+'.txt',expected_version=m.R.version((tree/('小目录/'+name+'.txt')).stat())) for name in ('一','二')]
                    assert not wait(call('file_organize',items=[batch[0],batch[0]]))['ok']
                    moved=wait(call('file_organize',items=batch))
                    assert moved.get('moved')==2,moved
                    assert wait(call('file_organize',items=moved['undo_items']))['completed']
                    assert (tree/'小目录/二.txt').read_bytes()==b'def'
                    print("PASS tree walk, empty directories, matched resume, digest conflict, nested rejection, batch preflight and reverse list")
                    srv.recent.clear()
                    project=home/'webproject'
                    put(project/'index.html',b'<script src="app.js"></script>')
                    check=dict(path='我的文件/webproject',mode='check')
                    assert not wait(call('project_build',**check))['ok']
                    put(project/'app.js',b'// fixture only')
                    put(project/'private.env',b'not included')
                    assert wait(call('project_build',**check))['completed']
                    build=dict(check,mode='build',destination='我的文件/site.zip')
                    tests=dict(check,mode='test')
                    assert not wait(call('project_build',**tests))['ok']
                    rules=project/'qingshan.tests.json'
                    rules.write_text('[{"file":"index.html","contains":"not found"}]')
                    assert not wait(call('project_build',**build))['ok'] and not (home/'site.zip').exists()
                    rules.write_text('[{"file":"index.html","contains":"app.js"},{"file":"app.js","not_contains":"TODO"}]')
                    passed=wait(call('project_build',**tests))
                    assert passed['manifest']=='cf0f3c54960fd4903707dfaa21a955544a7bbb9f5a6795128402289ec62fdfce',passed
                    assert passed['tests_passed']==2 and passed['tests_run']==2,passed
                    assert not wait(call('project_build',**build,expected_manifest='0'*64))['ok'] and not (home/'site.zip').exists()
                    srv.recent.clear()
                    dep=dict(session_id=ctx["session_id"],after_job=passed["job_id"])
                    assert not call("project_build",**build,after_job=passed['job_id'])["ok"]
                    assert not call("project_build",**build,session_id=ctx["session_id"],after_job="0"*32)["ok"]
                    result=wait(call('project_build',**build,expected_manifest=passed['manifest'],**dep))
                    chain=call('task_status',flow_id=passed['job_id'])
                    assert [r["job_id"] for r in chain["jobs"]]==[result["job_id"],passed["job_id"]] and result['after_job']==passed['job_id'],chain
                    hashed=call('file_read',path=build['destination'],version=result['artifact']['version'],format='sha256')
                    assert hashed['sha256']==result['artifact_sha256'] and 'content' not in hashed,hashed
                    assert not call('file_read',path=build['destination'],version='bad',format='sha256')['ok']
                    print('PASS linked test and build, unverified step blocked, local-only digest and stale version')
                    assert result['artifact_sha256']==__import__('hashlib').sha256((home/'site.zip').read_bytes()).hexdigest(),result
                    other=wait(call('project_build',**dict(build,destination='我的文件/again.zip')))
                    assert other['artifact_sha256']==result['artifact_sha256']
                    print("PASS manifest pin, required assertions, mismatch, repeated ZIP and artifact digest")
                    assert result['completed'] and result['executed'] is False,result
                    with zipfile.ZipFile(home/'site.zip') as z:
                        assert set(z.namelist())=={'app.js','index.html'}
                    assert not wait(call('project_build',**build))['ok']
                    print("PASS static check, missing asset, ZIP CRC, skipped sensitive file, no overwrite")
                    srv.recent.clear()
                    with patch.object(m.D,'run_fixed',return_value=b'') as fake:
                        m.prompt=lambda *a:'CANCELLED'
                        assert wait(call('web_open',url='https://example.org/'))['state']=='cancelled' and not fake.called
                        m.prompt=confirm
                        result=wait(call('web_open',url='https://example.org/'))
                        assert result['state']=='handed_off' and not result['completed'] and fake.call_count==1,result
                        assert not call('web_open',url='https://example.org/',path=f['path'])['ok']
                        joint=wait(call('web_open',url='https://example.org/',path=f['path'],expected_version=f['version']))
                        assert not call('web_open',url='https://example.org/',after_job=joint["job_id"],session_id=ctx["session_id"])['ok']
                        assert joint['state']=='handed_off' and not joint['uploaded'] and len(joint['steps'])==2 and fake.call_count==3,joint
                        result=wait(call('desktop_open',action='reveal',path=f['path'],expected_version=f['version']))
                        assert result['state']=='handed_off' and fake.call_args[0][0][1]=='-R',result
                    srv.recent.clear()
                    fakeax=SimpleNamespace(close=lambda:None,free=lambda n:None,cfr=lambda n:n,equal=lambda n,b:n==b,
                        verify=lambda *a:None,text=lambda v:v,act=lambda *a:0,image=lambda *a:"dGVzdA==")
                    fakeax.app=lambda pid:101
                    fakeax.own=lambda obj:obj
                    fakeax.timeout=lambda *a:0
                    fakeax.get=lambda w,k:None
                    fakeax.boolean=lambda w,k:k=="Frontmost"
                    fakeax.label=lambda w,k:'AXStandardWindow'
                    rows4=[dict(element=0,role='window',label='示例',actions=['raise'])]
                    with patch.object(m.D,'AX',return_value=fakeax),patch.object(m.D,'instance',return_value=(101,1,"v1")),patch.object(m.D,'inspect_ui',return_value=(rows4,[1],{},None,False)):
                        obs=call('window_inspect',app='textedit',image=True)
                        for i in range(60):
                            msg=client.request('tools/call',dict(name='task_status',arguments={'job_id':obs['job_id']}))
                            seen=json.loads(msg['content'][0]['text'])
                            if seen['state'] not in ('checking','awaiting_mac','running'):break
                        assert msg['content'][1]['type']=='image'
                        assert len(client.request('tools/call',dict(name='task_status',arguments={'job_id':obs['job_id']}))['content'])==1
                        assert seen['completed'] and seen['elements']==rows4,seen
                        req=dict(snapshot=seen['snapshot'],element=0,action='raise')
                        ran=wait(call('window_act',**req))
                        assert ran['state']=='handed_off' and not ran['completed'],ran
                        assert not wait(call('window_act',**req))['ok']
                        srv.recent.clear()
                        target=put(home/'Documents/同名 报价.txt','示例'.encode())
                        sibling=put(home/'同名 报价.txt',b'other')
                        doc=dict(path='我的文件/Documents/同名 报价.txt',expected_version=m.R.version(target.stat()))
                        fakeax.get=lambda w,k:1 if k=="FocusedWindow" else None
                        fakeax.document=lambda w:target.as_uri()
                        with patch.object(m.D,'permission_state',return_value={'accessibility':True}),patch.object(m.D,'run_fixed',return_value=b''),patch.object(m.D,'bundle',return_value=('id','/Applications/Example.app','v1')):
                            res=wait(call('desktop_open',action='open',**doc))
                            assert res.get('verified')=='foreground_document' and res['completed'],res
                        fakeax.document=lambda w:sibling.as_uri()
                        mismatch=wait(call('window_inspect',app='textedit',**doc))
                        assert not mismatch['ok'] and mismatch.get('code')=='DOCUMENT_MISMATCH',mismatch
                        fakeax.document=lambda w:target.as_uri()
                        inspected=wait(call('window_inspect',app='textedit',**doc))
                        assert inspected['verified']=='document_path',inspected
                        result=wait(call('window_act',snapshot=inspected['snapshot'],element=0,action='raise'))
                        assert result['verified']=='foreground',result
                        inspected=wait(call('window_inspect',app='textedit',**doc))
                        with patch.object(fakeax,'act',return_value=0) as act:
                            fakeax.document=lambda w:sibling.as_uri()
                            denied=wait(call('window_act',snapshot=inspected['snapshot'],element=0,action='raise'))
                            assert not denied['ok'] and not act.called,denied
                        print('PASS document path validation, same-name different path, foreground and changed target in simulated windows')
                    srv.recent.clear()
                    with patch.object(m.D,'run_fixed',return_value=b'') as fake,patch.object(m.D,'bundle',side_effect=lambda k:(k,'/Applications/'+k+'.app','version')):
                        paper=put(home/'报价.docx')
                        with zipfile.ZipFile(paper,'w') as z:z.writestr('word/document.xml','<document><p><t>测试</t></p></document>')
                        info=wait(call('desktop_open',action='open',path='我的文件/报价.docx',expected_version=m.R.version(paper.stat())))
                        assert info['state']=='handed_off' and fake.call_args[0][0][2]=='/Applications/pages.app',info
                        paper.write_bytes(b'bad content')
                        bad=wait(call('desktop_open',action='open',path='我的文件/报价.docx',expected_version=m.R.version(paper.stat())))
                        assert not bad['ok'] and fake.call_count==1
                        print('PASS Office file association and rejection of unreadable package with simulated launcher')
                    print('PASS desktop handoff, local cancellation, snapshot binding and stale action rejection with simulated macOS')
                    srv.recent.clear()
                    file='我的文件/普通.txt'
                    w=call('mac_write',path=file,expected_version='new',content='normal')
                    assert w['ok']
                    d=call('mac_delete',path=file,expected_version=w['version'])
                    assert d['ok'] and d.get('backup_id')
                    assert call('mac_restore',path=file,backup_id=d['backup_id'])['ok']
                    assert (home/'普通.txt').read_text()=='normal'
                    print('PASS existing write, soft-delete, recovery unchanged')
                    m.prompt=lambda *a:'CANCELLED'
                    assert wait(purge(file))['state']=='cancelled' and (home/'普通.txt').exists()
                    m.prompt=lambda *a:'TIMEOUT'
                    assert wait(purge(file))['state']=='cancelled' and (home/'普通.txt').exists()
                    assert not call('mac_delete_permanently',path=file,expected_version=w['version'],confirm=True)['ok']
                    def change(*args):
                        (home/'普通.txt').write_text('changed')
                        return 'CONFIRMED'
                    m.prompt=change
                    assert not wait(purge(file))['ok']
                    assert (home/'普通.txt').read_text()=='changed'
                    m.prompt=confirm
                    assert wait(purge(file))['completed'] and not (home/'普通.txt').exists()
                    put(home/'照片合集'/'一张.png')
                    put(home/'照片合集'/'sub'/'请保留内容.jpg')
                    assert wait(purge('我的文件/照片合集'))['completed'] and not (home/'照片合集').exists()
                    assert not wait(purge('位置2/keep.txt'))['ok']
                    assert protected.exists()
                    print('PASS confirmation cancelled, timed out, modified, permanent file and folder, locked root')
                    srv.recent.clear()
                    r=call('mac_apps',query='思源')
                    assert len(r['apps'])==1,r
                    a=r['apps'][0]
                    args=dict(scope=a['scope'],bundle_id=a['bundle_id'],expected_version=a['version'],include_data=True)
                    # Mock AppKit only, preserve the actual MCP job/approval and target checks.
                    assert a['supports_quit'] and a['supports_force_quit']
                    quit_args={k:v for k,v in args.items() if k!='include_data'}
                    running={'state':'running','pid':222,'launch':12345.5}
                    state=dict(running)
                    sent=[]
                    def appkit(identifier,path,expected=None,*,forced=False):
                        assert identifier==a['bundle_id'] and path==app
                        if expected is None: return dict(state)
                        assert expected==state
                        sent.append((dict(expected),forced))
                        state.clear();state['state']='closed'
                        return {'state':'requested'}
                    m.A._quit_query=appkit
                    def idle(identifier):
                        if state['state']!='closed':raise m.A.AppError('still running')
                    m.A._check_idle=idle
                    assert not wait(call('mac_uninstall',**args))['ok']
                    assert not call('mac_quit',**quit_args,force=True)['ok']
                    m.prompt=lambda *a:'CANCELLED'
                    assert wait(call('mac_quit',**quit_args))['state']=='cancelled' and not sent
                    m.prompt=lambda *a:'TIMEOUT'
                    assert wait(call('mac_quit',**quit_args))['state']=='cancelled' and not sent
                    def restart(*a):
                        state['pid']+=1
                        return 'CONFIRMED'
                    m.prompt=restart
                    assert not wait(call('mac_quit',**quit_args))['ok'] and not sent
                    def revoked(*a):
                        srv.connect(False);srv.connect(True)
                        return 'CONFIRMED'
                    m.prompt=revoked
                    assert wait(call('mac_quit',**quit_args))['state']=='interrupted' and not sent
                    m.prompt=confirm
                    res=wait(call('mac_quit',**quit_args))
                    assert res['completed'] and res['quit_requested'],res
                    assert app.exists() and workspace.exists() and len(sent)==1
                    srv.recent.clear()
                    def unexpected(*a):raise AssertionError("No dialog for closed app")
                    m.prompt=unexpected
                    res=wait(call('mac_quit',**quit_args))
                    assert res['completed'] and res['already_closed'] and len(sent)==1
                    print('PASS normal quit: running blocks uninstall, rejects force, cancel, timeout, instance change, disconnect, confirmed, already closed; no file deletion')
                    assert sent[0][1] is False
                    srv.recent.clear()
                    state.clear();state.update(running)
                    assert not call('mac_force_quit',**dict(quit_args,bundle_id='com.apple.Finder'))['ok']
                    assert not call('mac_force_quit',**quit_args,pid=222)['ok']
                    m.prompt=lambda *a:'CANCELLED'
                    assert wait(call('mac_force_quit',**quit_args))['state']=='cancelled' and len(sent)==1
                    m.prompt=lambda *a:'TIMEOUT'
                    assert wait(call('mac_force_quit',**quit_args))['state']=='cancelled' and len(sent)==1
                    m.prompt=restart
                    assert not wait(call('mac_force_quit',**quit_args))['ok'] and len(sent)==1
                    m.prompt=revoked
                    assert wait(call('mac_force_quit',**quit_args))['state']=='interrupted' and len(sent)==1
                    def confirm_force(kind,display,*rest):
                        assert kind=='mac_force_quit' and display['forced'] is True and display['paths']==[str(app)]
                        return 'CONFIRMED'
                    m.prompt=confirm_force
                    res=wait(call('mac_force_quit',**quit_args))
                    assert res['completed'] and res['forced'] is True and sent[-1][1] is True,res
                    assert len(sent)==2 and app.exists() and workspace.exists()
                    print("PASS force quit: allowlisted target, no PID, separate confirmation, timeout, restart, revocation, completed; no file deletion")
                    srv.recent.clear()
                    # Test installation UI handoff; no installer is invoked.
                    calls=[]
                    install_apply=m.InstallAssist.apply
                    def fake_open(argv,*args,**kwargs):
                        calls.append(argv)
                        return SimpleNamespace(returncode=0)
                    def simulate_handoff(self,*a):
                        with patch.object(m.sys,'platform','darwin'),patch.object(m.os,'geteuid',return_value=501),patch.object(m.subprocess,'run',side_effect=fake_open):
                            return install_apply(self,*a)
                    m.InstallAssist.apply=simulate_handoff
                    install=dict(app_name="SiYuan",source="app_store")
                    assert not call('mac_install_assist',**install,path='file.pkg')['ok']
                    assert not call('mac_install_assist',app_name='https://example.invalid/app',source='app_store')['ok']
                    assert not call('mac_install_assist',**dict(install,source='shell'))['ok']
                    m.prompt=lambda *a:'CANCELLED'
                    assert wait(call('mac_install_assist',**install))['state']=='cancelled' and not calls
                    m.prompt=revoked
                    assert wait(call('mac_install_assist',**install))['state']=='interrupted' and not calls
                    m.prompt=confirm
                    result=wait(call('mac_install_assist',**install))
                    assert result['state']=='handed_off' and not result['completed'] and not result['installed'],result
                    downloads=home/'Downloads'
                    downloads.mkdir()
                    result=wait(call('mac_install_assist',**dict(install,source='downloads')))
                    assert result['state']=='handed_off' and not result['completed'] and not result['installed'],result
                    assert calls==[['/usr/bin/open','-a','/System/Applications/App Store.app'],['/usr/bin/open','-a','/System/Library/CoreServices/Finder.app',str(downloads)]]
                    def swap_downloads(*a):
                        downloads.rmdir()
                        downloads.symlink_to(ro,target_is_directory=True)
                        return 'CONFIRMED'
                    m.prompt=swap_downloads
                    assert not wait(call('mac_install_assist',**dict(install,source='downloads')))['ok'] and len(calls)==2
                    downloads.unlink()
                    print("PASS install handoff: only fixed App Store or Finder, reject path/URL/arbitrary mode, cancel/revoke, no claim software installed, changed Downloads rejected")
                    srv.recent.clear()
                    gate=threading.Event()
                    def delay(*params):
                        gate.wait(3)
                        return "CONFIRMED"
                    m.prompt=delay
                    event=call('mac_uninstall',**args)
                    for _ in range(100):
                        if call('mac_action_status',job_id=event['job_id']).get('state')=='awaiting_mac':break
                        time.sleep(.025)
                    else: raise AssertionError(call('mac_action_status',job_id=event['job_id']))
                    assert call('mac_uninstall',**args)['code']=='BUSY'
                    assert app.exists() and workspace.exists()
                    srv.connect(False);srv.connect(True);gate.set()
                    assert wait(event)['state']=='interrupted'
                    assert workspace.exists() and app.exists()
                    m.prompt=confirm
                    res=wait(call('mac_uninstall',**args))
                    assert res['completed'],res
                    assert not workspace.exists() and not app.exists() and protected.exists() and (home/'Documents/keep.txt').exists()
                    assert not call('mac_apps',query='思源')['apps']
                    assert not wait(call('mac_uninstall',**args))['ok']
                    print('PASS fake SiYuan and notes: waiting, busy, stale approval dropped on disconnect, confirmed removal, absent on recheck')
            finally: srv.close()
            assert not (l.folder/'approve-queue').exists()

if __name__=="__main__":
    root=Path(__file__).resolve().parents[1]
    if len(sys.argv)==1:run(root/'macos')
    else:
        with tempfile.TemporaryDirectory() as td,zipfile.ZipFile(sys.argv[1]) as z:
            base=Path(td)
            for n in z.namelist():
                if '/Contents/Resources/' in n and n.endswith('.py'):
                    (base/Path(n).name).write_bytes(z.read(n))
            run(base)
