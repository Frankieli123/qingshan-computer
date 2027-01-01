"""Read small Office XML parts from an already-authorized open file, without extraction."""
import re
import zipfile
from xml.etree import ElementTree as ET

PART=4*1024**2
MAX_FILE=32*1024**2
MAX_LINES=200
MAX_TEXT=24000
SECTION_MAX=128
REL='{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id'
def need(condition):
    if not condition:raise ValueError("invalid or unsupported office document")
def tag(node):return node.tag.rsplit('}',1)[-1]
def find(parent,key):
    return (e for e in parent.iter() if tag(e)==key)
def value(node,key):
    return next((e.text or '' for e in node if tag(e)==key),'')
def rich(node):
    # Do not include phonetic annotations or field instructions.
    return ''.join((e.text or '') for sub in node if tag(sub) in ('r','t') for e in find(sub,'t'))
def contents(stream,ext,section,start,check):
    used=0
    clipped=False
    rows=[]
    length=0
    scanned=0
    next_start=None
    def append(text):
        nonlocal length,scanned,next_start,clipped
        if not text.strip():return True
        scanned+=1
        if scanned%64==0:check()
        if scanned<=start:return True
        if len(text)>8192:
            text=text[:8192]
            clipped=True
        if len(rows)>=MAX_LINES or length+len(text)>MAX_TEXT:
            next_start=scanned-1
            return False
        rows.append(text);length+=len(text)
        return True
    with zipfile.ZipFile(stream) as pack:
        names=pack.namelist()
        need(len(names)<=2000 and len(set(names))==len(names))
        need(not any(s.lower().endswith('vbaproject.bin') for s in names))
        def xml(name):
            nonlocal used
            check()
            info=pack.getinfo(name)
            need(0<info.file_size<=PART and not (info.flag_bits&1))
            used+=info.file_size
            need(used<=12*1024**2)
            with pack.open(info) as f:data=f.read(PART+1)
            need(len(data)==info.file_size and b'\x00' not in data)
            need(b'<!DOCTYPE' not in data and b'<!ENTITY' not in data)
            # Decode before parsing so the encoding cannot change during parsing.
            raw=data.decode('utf-8-sig')
            root=ET.fromstring(raw)
            need(sum(1 for _ in root.iter())<=120000)
            return root
        def parts(base,doc,key,folder):
            links={}
            for edge in find(xml(base+'/_rels/'+doc+'.rels'),'Relationship'):
                if edge.get('TargetMode','Internal')!='Internal':continue
                target=edge.get('Target','')
                if target.startswith('/'+base+'/'):target=target[len(base)+2:]
                if re.fullmatch(folder+r'/[a-zA-Z0-9_]+\.xml',target):
                    need(edge.get('Id') not in links)
                    links[edge.get('Id')]=base+'/'+target
            choices=[]
            for item in find(xml(base+'/'+doc),key):
                if item.get('state','visible')!='visible':continue
                ident=item.get(REL) or next((v for k,v in item.attrib.items() if k.startswith('{') and k.endswith('}id')),None)
                need(ident in links)
                choices.append((item.get('name') or str(len(choices)+1),links[ident]))
                need(len(choices)<=SECTION_MAX and len(choices[-1][0])<=120)
            need(1<=section<=len(choices))
            return choices
        if ext=='docx':
            need(section==1)
            choices=[('正文','word/document.xml')]
        elif ext=='xlsx':choices=parts('xl','workbook.xml','sheet','worksheets')
        elif ext=='pptx':choices=parts('ppt','presentation.xml','sldId','slides')
        else:raise ValueError()
        name,key=choices[section-1]
        root=xml(key)
        note='段落文字预览，不含图片、页眉或批注。'
        if ext=='xlsx':
            need(tag(root)=='worksheet')
            shared=[rich(si) for si in find(xml('xl/sharedStrings.xml'),'si')] if 'xl/sharedStrings.xml' in names else []
            hidden=set()
            for col in find(root,'col'):
                if col.get('hidden') in ('1','true'):
                    lo=int(col.get('min','0'));hi=int(col.get('max','0'))
                    need(1<=lo<=hi<=16384 and hi-lo<16384)
                    if hi-lo>1000:raise ValueError()
                    hidden.update(range(lo,hi+1))
            note='仅预览可见工作表和可见行列。单元格为原值或已保存的公式结果，未重算。日期可能显示为序号。'
            volume=0
            for row in find(root,'row'):
                if row.get('hidden') in ('1','true'):continue
                fields=[]
                for cell in row:
                    if tag(cell)!='c':continue
                    addr=cell.get('r','')
                    m=re.fullmatch('([A-Z]{1,3})[0-9]{1,7}',addr)
                    need(m)
                    col=0
                    for c in m.group(1):col=col*26+ord(c)-64
                    if col in hidden:continue
                    v=value(cell,'v')
                    kind=cell.get('t','n')
                    if kind=='s':
                        need(v.isascii() and v.isdecimal() and len(v)<9 and int(v)<len(shared))
                        v=shared[int(v)]
                    elif kind=='inlineStr':v=''.join(rich(x) for x in cell if tag(x)=='is')
                    elif kind=='b':v={'1':'TRUE','0':'FALSE'}.get(v,v)
                    if not v and any(tag(ch)=='f' for ch in cell):v='[无缓存结果]'
                    if v:
                        volume+=len(v)+len(addr)+2
                        need(volume<=8*1024**2)
                        fields.append(addr+'='+v)
                if not append('\t'.join(fields)):break
        else:
            need(tag(root)==('document' if ext=='docx' else 'sld'))
            if ext=='pptx':note='按演示文稿顺序预览指定页的文字，不读取备注或图片。'
            for p in find(root,'p'):
                text=''.join(e.text or '' if tag(e)=='t' else '\t' if tag(e)=='tab' else '\n' if tag(e)=='br' else '' for e in p.iter())
                if not append(text):break
        need(start<=scanned)
        return dict(format='office',document_type=ext,section=section,section_name=name,sections=[x[0] for x in choices],
                    start=start,next_start=next_start,lines=rows,clipped=clipped,
                    partial=clipped or next_start is not None or start>0 or len(choices)>1,note=note)
