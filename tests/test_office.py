"""Generate genuine Office packages locally, run each via both stdio services read-only."""
import contextlib,importlib.util,json,subprocess,sys,tempfile,zipfile
from pathlib import Path
import docx,openpyxl,xlsxwriter,pptx
ROOT=Path(__file__).resolve().parents[1]
def emit(d):
    word=docx.Document()
    word.add_paragraph('验收文件 😀')
    word.add_paragraph('第二行')
    word.add_table(rows=1,cols=2).cell(0,0).text='UPS 6kVA'
    for i in range(220):word.add_paragraph('第%d段'%i)
    word.save(d/'报价.docx')
    w=openpyxl.Workbook()
    sh=w.active;sh.title='配置'
    sh.append(['产品','单价','内部'])
    sh.append(['逆变器',199,'内部'])
    sh.append(['隐藏',8,9]);sh.row_dimensions[3].hidden=True
    sh.column_dimensions['C'].hidden=True
    sh.append(['总计','=B2*3'])
    w.create_sheet('隐藏表').sheet_state='hidden'
    sh=w.create_sheet('合计');sh['A1']='本季度'
    w.save(d/'库存.xlsx')
    w=xlsxwriter.Workbook(str(d/'计算.xlsx'))
    sh=w.add_worksheet('产品')
    sh.write(0,0,'UPS')
    sh.write_formula(1,0,'=2+3',None,5)
    w.close()
    slides=pptx.Presentation()
    for i in (1,2):
        page=slides.slides.add_slide(slides.slide_layouts[0])
        page.shapes.title.text='介绍 '+str(i)
        page.notes_slide.notes_text_frame.text='备注不能输出'
    slides.save(d/'演示.pptx')
    for name,body in [('错误','<document>'),('不支持','<!DOCTYPE document><document/>'),('超出','X'*4194305)]:
        with zipfile.ZipFile(d/(name+'.docx'),'w',zipfile.ZIP_DEFLATED) as z:z.writestr('word/document.xml',body)
    with zipfile.ZipFile(d/'异常.docx','w') as z:
        z.writestr('word/document.xml','<document/>')
        z.writestr('word/vbaProject.bin','dummy')
def exercise(msg):
    def preview(file,ok=True,**fields):
        data=msg('tools/call',dict(name='file_read',arguments=dict(format='office',path='测试/'+file,**fields)))
        val=json.loads(data['content'][0]['text'])
        assert val['ok']==ok and data['isError']!=ok,(file,str(val)[:200])
        return val
    first=preview('报价.docx')
    assert first['lines'][:3]==['验收文件 😀','第二行','UPS 6kVA'] and first['next_start']==200,first['lines'][:3]
    second=preview('报价.docx',version=first['version'],start=first['next_start'])
    assert first['lines']+second['lines']==first['lines'][:3]+['第%d段'%n for n in range(220)]
    preview('报价.docx',False,start=1)
    preview('报价.docx',False,version='old')
    preview('报价.docx',False,offset=1)
    for n in ['错误','不支持','超出','异常']:preview(n+'.docx',False)
    x=preview('库存.xlsx')
    assert x['sections']==['配置','合计'] and x['lines']==['A1=产品\tB1=单价','A2=逆变器\tB2=199','A4=总计\tB4=[无缓存结果]'],x
    y=preview('库存.xlsx',section=2,version=x['version'])
    assert y['lines']==['A1=本季度'] and y['section_name']=='合计'
    preview('库存.xlsx',False,section=3,version=x['version'])
    assert preview('计算.xlsx')['lines']==['A1=UPS','A2=5']
    p=preview('演示.pptx')
    assert p['lines']==['介绍 1']
    assert preview('演示.pptx',section=2,version=p['version'])['lines']==['介绍 2']
    return first['lines'],second['lines'],x['lines'],y['lines'],p['lines']
def run(base):
    spec=importlib.util.spec_from_file_location('sup',base/'supervisor.py')
    s=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(s)
    with tempfile.TemporaryDirectory(prefix='qsoffice-',dir='/tmp') as temp:
        folder=Path(temp)
        emit(folder)
        ident=folder.stat()
        before={f.name:f.read_bytes() for f in folder.iterdir()}
        config=dict(check=True,roots=[dict(name="测试",path=temp,dev=ident.st_dev,ino=ident.st_ino,writable=False)])
        ses=s.Session('/usr/bin/python3',config)
        ses.check_only=False
        with s.lease(ses) as lease,s.LocalReader(lease) as mac:
            m=exercise(mac.request)
            print("PASS Mac DOCX paragraphs, XLSX sheets, shared strings and caches, PPTX pages, Office limits, old version, hidden sheets/rows/columns")
        with subprocess.Popen(['mono',str(ROOT/'windows/build/Test.exe'),'office',temp],stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True) as proc:
            def req(method,params):
                proc.stdin.write(json.dumps(dict(method=method,params=params,id=1,jsonrpc="2.0"))+'\n');proc.stdin.flush()
                return json.loads(proc.stdout.readline())['result']
            req('initialize',dict(protocolVersion="2025-11-25"))
            try:assert m==exercise(req)
            finally:proc.stdin.close()
        assert proc.returncode==0
        assert before=={f.name:f.read_bytes() for f in folder.iterdir()}
        print("PASS Windows Office cases, identical cross-platform preview text, no change to input files")
if __name__=='__main__':
    if len(sys.argv)==1:run(ROOT/'macos')
    else:
        with tempfile.TemporaryDirectory() as td,zipfile.ZipFile(sys.argv[1]) as z:
            for n in z.namelist():
                if '/Contents/Resources/' in n and n.endswith('.py'):
                    (Path(td)/Path(n).name).write_bytes(z.read(n))
            run(Path(td))
