// Local data-only OOXML preview. No extraction, automation, link fetching or calculations.
using System;
using System.Collections.Generic;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Text;
using System.Text.RegularExpressions;
using System.Xml;
using System.Xml.Linq;
using Map=System.Collections.Generic.Dictionary<string,object>;
namespace Qingshan {
internal sealed partial class Files {
    const string PreviewError="无法预览，请检查文件格式、工作表编号、分页位置、加密或大小限制。";
    internal Map OfficeView(Map a,Func<bool> alive){
        return Checked(()=>{
            string path=Str(a,"path"), ext=Path.GetExtension(path).TrimStart('.').ToLowerInvariant();
            int section=a.ContainsKey("section")?(int)Num(a,"section"):1;long start=Num(a,"start");
            Require(!a.ContainsKey("offset")&&start<=120000&&section>=1&&section<=128&&new[]{"docx","xlsx","pptx"}.Contains(ext),Invalid);
            using(var pin=new Pins()){
                string p=Locate(pin,path,false);
                var st=pin.Check(p);Require(!st.Dir&&st.Size<=32*1024*1024,PreviewError);
                Require(!a.ContainsKey("version")&&start==0&&section==1||Str(a,"version","")==st.Version,Stale);
                using(var f=OpenRead(p)){
                    Require(pin.Check(p).Version==st.Version&&alive(),Stale);
                    Map result;
                    try{result=new OfficePreview().Get(f,ext,section,(int)start,alive);}
                    catch(Exception){throw new Policy(PreviewError);}
                    Require(pin.Check(p).Version==st.Version&&alive(),Stale);
                    result["version"]=st.Version;result["path"]=path;result["size"]=st.Size;
                    return result;
                }
            }
        });
    }
    sealed class OfficePreview {
        const int Part=4194304;
        int used,scanned,chars,expanded;
        int? next;
        bool clipped;
        readonly List<string> lines=new List<string>();
        Func<bool> live;
        ZipArchive archive;
        static string Attr(XElement e,string k,string fallback=""){return (string)e.Attribute(k)??fallback;}
        static IEnumerable<XElement> Find(XElement root,string tag){return root.DescendantsAndSelf().Where(e=>e.Name.LocalName==tag);}
        static bool Hidden(XElement e){return Attr(e,"hidden")=="true"||Attr(e,"hidden")=="1";}
        static string Rich(XElement parent){
            return String.Concat(parent.Elements().Where(t=>t.Name.LocalName=="t"||t.Name.LocalName=="r").SelectMany(x=>Find(x,"t")).Select(x=>x.Value));
        }
        XElement Xml(string name){
            Require(live());
            var entry=archive.GetEntry(name);
            Require(entry!=null&&entry.Length>0&&entry.Length<=Part);
            used+=(int)entry.Length;Require(used<=3*Part);
            var bytes=new byte[(int)entry.Length];
            using(var stream=entry.Open()){
                for(int i=0;i<bytes.Length;){
                    int count=stream.Read(bytes,i,bytes.Length-i);
                    Require(count>0);i+=count;
                }
                Require(stream.ReadByte()==-1);
            }
            var limits=new XmlReaderSettings{DtdProcessing=DtdProcessing.Prohibit,XmlResolver=null,MaxCharactersInDocument=Part,MaxCharactersFromEntities=0};
            using(var data=new MemoryStream(bytes)){
                using(var test=XmlReader.Create(data,limits)){
                    int n=0;
                    while(test.Read())Require(test.Depth<96&&(test.NodeType!=XmlNodeType.Element||++n<=120000));
                }
                data.Position=0;
                using(var reader=XmlReader.Create(data,limits))return XElement.Load(reader,LoadOptions.PreserveWhitespace);
            }
        }
        List<Tuple<string,string>> Sections(string root,string doc,string tag,string folder) {
            var links=new Dictionary<string,string>();
            foreach(var edge in Find(Xml(root+"/_rels/"+doc+".rels"),"Relationship")){
                if(Attr(edge,"TargetMode","Internal")!="Internal")continue;
                var p=Attr(edge,"Target");
                if(p.StartsWith("/"+root+"/",StringComparison.Ordinal))p=p.Substring(root.Length+2);
                if(Regex.IsMatch(p,@"\A"+folder+@"/[a-zA-Z0-9_]+\.xml\z"))links.Add(Attr(edge,"Id"),root+"/"+p);
            }
            var options=new List<Tuple<string,string>>();
            foreach(var x in Find(Xml(root+"/"+doc),tag)){
                if(Attr(x,"state","visible")!="visible")continue;
                var id=x.Attributes().Single(v=>v.Name.LocalName=="id"&&v.Name.NamespaceName.Length!=0).Value;
                var name=Attr(x,"name",(options.Count+1).ToString());Require(options.Count<128&&name.Length<=120);
                options.Add(Tuple.Create(name,links[id]));
            }
            return options;
        }
        bool Append(string s,int start){
            if(String.IsNullOrWhiteSpace(s))return true;
            if(++scanned%64==0)Require(live());
            if(scanned<=start)return true;
            if(s.Length>8192){s=s.Substring(0,Char.IsHighSurrogate(s[8191])?8191:8192);clipped=true;}
            if(lines.Count>=200||chars+s.Length>24000){next=scanned-1;return false;}
            chars+=s.Length;lines.Add(s);return true;
        }
        void Sheet(XElement sheet,int start){
            Require(sheet.Name.LocalName=="worksheet");
            var strings=archive.GetEntry("xl/sharedStrings.xml")==null?new string[0]:Find(Xml("xl/sharedStrings.xml"),"si").Select(Rich).ToArray();
            var skip=new HashSet<int>();
            foreach(var c in Find(sheet,"col").Where(Hidden)){
                int lo=Int32.Parse(Attr(c,"min")),hi=Int32.Parse(Attr(c,"max"));
                Require(lo>=1&&hi>=lo&&hi<=16384&&hi-lo<=1000);
                for(int i=lo;i<=hi;i++)skip.Add(i);
            }
            foreach(var row in Find(sheet,"row")){
                if(Hidden(row))continue;
                var fields=new List<string>();
                foreach(var cell in row.Elements().Where(x=>x.Name.LocalName=="c")){
                    string addr=Attr(cell,"r");
                    var match=Regex.Match(addr,@"\A([A-Z]{1,3})[0-9]{1,7}\z");
                    Require(match.Success);
                    int column=0;foreach(char c in match.Groups[1].Value)column=column*26+c-'A'+1;
                    if(skip.Contains(column))continue;
                    var entry=cell.Elements().FirstOrDefault(t=>t.Name.LocalName=="v");
                    string v=entry==null?"":entry.Value;
                    switch(Attr(cell,"t")){
                        case "s":Require(Regex.IsMatch(v,@"\A[0-9]{1,8}\z"));v=strings[Int32.Parse(v)];break;
                        case "inlineStr":v=String.Concat(cell.Elements().Where(t=>t.Name.LocalName=="is").Select(Rich));break;
                        case "b":v=v=="1"?"TRUE":v=="0"?"FALSE":v;break;
                    }
                    if(v==""&&cell.Elements().Any(c=>c.Name.LocalName=="f"))v="[无缓存结果]";
                    if(v!=""){
                        expanded+=addr.Length+v.Length+2;Require(expanded<=8*1024*1024);
                        fields.Add(addr+"="+v);
                    }
                }
                if(!Append(String.Join("\t",fields),start))break;
            }
        }
        internal Map Get(Stream stream,string ext,int section,int start,Func<bool> alive){
            live=alive;
            using(archive=new ZipArchive(stream,ZipArchiveMode.Read,true)){
                var names=archive.Entries.Select(e=>e.FullName).ToArray();
                Require(names.Length<=2000&&names.Distinct().Count()==names.Length&&!names.Any(x=>x.EndsWith("vbaproject.bin",StringComparison.OrdinalIgnoreCase)));
                var parts=ext=="xlsx"?Sections("xl","workbook.xml","sheet","worksheets"):
                    ext=="pptx"?Sections("ppt","presentation.xml","sldId","slides"):
                    new List<Tuple<string,string>>{Tuple.Create("正文","word/document.xml")};
                Require(section<=parts.Count);
                var part=parts[section-1];var content=Xml(part.Item2);
                string note;
                if(ext=="xlsx"){
                    note="仅预览可见工作表和可见行列。单元格显示原值或已保存的公式结果，未重算。日期可能显示为序号。";
                    Sheet(content,start);
                }else{
                    Require(content.Name.LocalName==(ext=="docx"?"document":"sld"));
                    note=ext=="pptx"?"按演示文稿顺序预览指定页的文字，不读取备注或图片。":"段落文字预览，不含图片、页眉或批注。";
                    foreach(var p in Find(content,"p")){
                        var text=String.Concat(p.Descendants().Select(e=>e.Name.LocalName=="t"&&!e.HasElements?e.Value:e.Name.LocalName=="tab"?"\t":e.Name.LocalName=="br"?"\n":""));
                        if(!Append(text,start))break;
                    }
                }
                Require(start<=scanned);
                return Json.Obj("ok",true,"format","office","document_type",ext,"section",section,"section_name",part.Item1,
                    "sections",parts.Select(x=>x.Item1).ToArray(),"start",start,"next_start",next,"lines",lines.ToArray(),
                    "clipped",clipped,"partial",clipped||next.HasValue||start>0||parts.Count>1,"note",note);
            }
        }
    }
}
}
