using System;
using System.Linq;
using System.Collections.Generic;
using System.IO;
using System.IO.Compression;
using System.Text;
using System.Text.RegularExpressions;
using System.Security.Cryptography;
using Map=System.Collections.Generic.Dictionary<string,object>;

namespace Qingshan {
// Static data only. No build scripts, process launching, dependency resolution or network access.
internal sealed partial class Files {
    const string Rules="qingshan.tests.json";
    static readonly string[] TextTypes={"html","htm","js","mjs","cjs","jsx","ts","tsx","svg","json","css","txt","md"};
    static readonly string[] SiteTypes=TextTypes.Concat("png jpg jpeg gif ico webp avif woff woff2".Split(' ')).ToArray();
    static string Suffix(string p){return Path.GetExtension(p).TrimStart('.').ToLowerInvariant();}
    static string Hex(byte[] hash){return BitConverter.ToString(hash).Replace("-","").ToLowerInvariant();}
    static string Sum(byte[] b){using(var h=SHA256.Create())return Hex(h.ComputeHash(b));}
    static string StreamHash(Stream s){using(var h=SHA256.Create())return Hex(h.ComputeHash(s));}
    internal Map ProjectPlan(Map a,Action check){
        using(var pin=new Pins()){
            var path=Str(a,"path");Require(path.Contains("/"));
            var root=Locate(pin,path,false);
            var inventory=new SortedDictionary<string,string>(StringComparer.Ordinal);
            var names=new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            long total=0;int seen=0,skipped=0;
            Action<string,int> walk=null;
            walk=(dir,depth)=>{
                pin.Chain(dir);
                foreach(var child in Directory.EnumerateFileSystemEntries(dir)){
                    check();Require(++seen<=3000,"静态项目最多扫描 3000 项。");
                    var leaf=Path.GetFileName(child);var ext=Suffix(leaf);
                    if(!VisibleFile(leaf)){skipped++;continue;}
                    Item row;
                    try{row=pin.Check(child);}catch(Policy){skipped++;continue;}
                    if(row.Dir){
                        if(!Safe(leaf)){skipped++;continue;}
                        Require(depth<8,"静态目录超出 8 层。");walk(child,depth+1);continue;
                    }
                    if(!SiteTypes.Contains(ext)){skipped++;continue;}
                    total+=row.Size;
                    Require(row.Size<=16*1024*1024&&total<=64*1024*1024&&inventory.Count<500,"限制为 500 个文件、单件 16 MiB、合计 64 MiB。");
                    var rel=child.Substring(root.Length+1).Replace(Path.DirectorySeparatorChar,'/');
                    Require(names.Add(rel),"静态文件名称冲突。");
                    inventory.Add(rel,row.Version);
                }
            };
            walk(root,0);Require(inventory.Count>0,"没有可检查的静态文件。");
            string dest="",parent="";
            if(Str(a,"mode")=="build"){
                dest=Locate(pin,Str(a,"destination"),true);Require(!Within(dest,root)&&Suffix(dest)=="zip");
                NewTarget(dest);parent=pin.Chain(Parent(dest)).Id;
            }
            return Json.Obj("label",dest!=""?"测试并打包静态项目":Str(a,"mode")=="test"?"测试静态项目":"检查静态项目",
                "path",root+(dest!=""?Environment.NewLine+"→ "+dest:""),
                "note",inventory.Count+" 个文件，跳过 "+skipped+" 项。只检查静态内容，不执行程序或发布。",
                "skipped",skipped,"total_bytes",total,"total_files",inventory.Count,"parent",parent,"root",root,"inventory",inventory,
                "stamp",Hash(Json.Str(inventory)+":"+parent+":"+pin.Chain(root).Id));
        }
    }
    // Strict, bounded JSON parser. It never resolves type tags or constructs objects by name.
    sealed class StaticJson {
        string text;int i,tokens;
        static readonly Regex Number=new Regex(@"\G-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?",RegexOptions.CultureInvariant,TimeSpan.FromSeconds(1));
        void Must(bool v){if(!v)throw new FormatException();}
        void Space(){while(i<text.Length&&" \t\r\n".IndexOf(text[i])>=0)i++;}
        bool Eat(char c){Space();if(i==text.Length||text[i]!=c)return false;i++;return true;}
        string ReadString(){
            Must(Eat('"'));var s=new StringBuilder();
            while(i<text.Length){
                var c=text[i++];if(c=='"')return s.ToString();
                Must(c>=32);
                if(c=='\\'){
                    Must(i<text.Length);var k=text[i++];
                    if(k=='u'){
                        Must(i+4<=text.Length);
                        var code=text.Substring(i,4);Must(Regex.IsMatch(code,@"\A[a-fA-F0-9]{4}\z"));
                        c=(char)Convert.ToInt32(code,16);i+=4;
                    }else{
                        var j="\"\\/bfnrt".IndexOf(k);Must(j>=0);c="\"\\/\b\f\n\r\t"[j];
                    }
                }
                s.Append(c);
            }
            throw new FormatException();
        }
        object Value(int level){
            Space();Must(level<=48&&i<text.Length&&++tokens<=200000);
            if(Eat('{')){
                var row=new Map();if(Eat('}'))return row;
                do{
                    var key=ReadString();Must(!row.ContainsKey(key)&&Eat(':'));row.Add(key,Value(level+1));
                }while(Eat(','));
                Must(Eat('}'));return row;
            }
            if(Eat('[')){
                var rows=new List<object>();if(Eat(']'))return rows;
                do{rows.Add(Value(level+1));}while(Eat(','));
                Must(Eat(']'));return rows;
            }
            if(text[i]=='"')return ReadString();
            foreach(string literal in new[]{"false","true","null"})if(String.CompareOrdinal(text,i,literal,0,literal.Length)==0){i+=literal.Length;return null;}
            var m=Number.Match(text,i);Must(m.Success);i+=m.Length;return m.Value=="2"?2:m.Value=="3"?3:0;
        }
        internal object Parse(string raw){text=raw;var parsed=Value(0);Space();Must(i==text.Length);return parsed;}
    }
    static List<Map> ReadRules(object value,int size){
        var list=value as List<object>;if(size>65536||list==null||list.Count<1||list.Count>100)throw new FormatException();
        var result=new List<Map>();
        foreach(var raw in list){
            var rule=raw as Map;
            if(rule==null||rule.Count!=2||!rule.ContainsKey("file")||!(rule.ContainsKey("contains")||rule.ContainsKey("not_contains"))||
               rule.Values.Any(x=>!(x is string)||((string)x).Length<1||((string)x).Length>256))throw new FormatException();
            result.Add(rule);
        }
        return result;
    }
    static readonly Regex Tags=new Regex(@"<(script|img|source|link)\b[^>]*>",RegexOptions.IgnoreCase|RegexOptions.CultureInvariant,TimeSpan.FromMilliseconds(500));
    static readonly Regex Refs=new Regex(@"\s(src|href)\s*=\s*(?:""([^""]*)""|'([^']*)'|([^\s>]+))",RegexOptions.IgnoreCase|RegexOptions.CultureInvariant,TimeSpan.FromMilliseconds(500));
    static IEnumerable<string> Resources(string path,string html){
        var current=new Uri(new Uri("https://fixture.invalid/"),path);
        foreach(Match tag in Tags.Matches(html))foreach(Match attr in Refs.Matches(tag.Value)){
            if(!attr.Groups[1].Value.Equals(tag.Groups[1].Value.Equals("link",CI)?"href":"src",CI))continue;
            var v=System.Net.WebUtility.HtmlDecode(attr.Groups[2].Value+attr.Groups[3].Value+attr.Groups[4].Value);
            if(v.Length==0||v.StartsWith("#")||v.StartsWith("?")||v.StartsWith("//")||Regex.IsMatch(v,@"^[A-Za-z][A-Za-z0-9+.-]*:"))continue;
            yield return Uri.UnescapeDataString(new Uri(current,v).AbsolutePath.TrimStart('/'));
        }
    }
    static Map Group(Map row,string key){
        if(!row.ContainsKey(key))return new Map();
        var group=row[key] as Map;if(group==null)throw new FormatException();
        return group;
    }
    static IEnumerable<object> ArrayField(Map row,string key){
        if(!row.ContainsKey(key))return new object[0];
        var values=row[key] as List<object>;if(values==null)throw new FormatException();
        return values;
    }
    static IEnumerable<object> Fields(Map row,params string[] keys){
        foreach(string key in keys)if(row.ContainsKey(key))yield return row[key];
    }
    // Same entry points as macos/local_ops.py. No requests or script execution.
    static IEnumerable<object> ExtensionResources(Map row){
        object version=row["manifest_version"];
        if(!Object.Equals(version,2)&&!Object.Equals(version,3))throw new FormatException();
        foreach(string key in new[]{"name","version"})
            if(!row.ContainsKey(key)||String.IsNullOrWhiteSpace(row[key] as string))throw new FormatException();
        foreach(var f in Fields(row,"options_page","devtools_page"))yield return f;
        var background=Group(row,"background");
        foreach(var f in Fields(background,"service_worker","page"))yield return f;
        foreach(var f in ArrayField(background,"scripts"))yield return f;
        foreach(var f in Fields(Group(row,"options_ui"),"page"))yield return f;
        foreach(var f in Fields(Group(row,"side_panel"),"default_path"))yield return f;
        foreach(var key in new[]{"action","browser_action","page_action"}){
            var action=Group(row,key);
            foreach(var f in Fields(action,"default_popup"))yield return f;
            if(action.ContainsKey("default_icon")&&action["default_icon"] is string)yield return action["default_icon"];
            else foreach(var f in Group(action,"default_icon").Values)yield return f;
        }
        foreach(var f in Group(row,"icons").Values)yield return f;
        foreach(var item in ArrayField(row,"content_scripts")){
            var script=item as Map;if(script==null)throw new FormatException();
            foreach(var f in ArrayField(script,"js"))yield return f;
            foreach(var f in ArrayField(script,"css"))yield return f;
        }
    }
    static string ExtensionPath(string value){
        if(String.IsNullOrWhiteSpace(value))throw new FormatException();
        var path=Uri.UnescapeDataString(value.Split('?', '#')[0]);
        if(path.StartsWith("//",StringComparison.Ordinal)||path.IndexOfAny(new[]{':','\\','\0'})>=0)throw new FormatException();
        var parts=path.Split('/');
        if(parts.Contains(".."))throw new FormatException();
        return String.Join("/",parts.Where(x=>x!=""&&x!="."));
    }
    internal Map Project(Map a,Map plan,Action check,Action<long,int,string> progress){
        var inventory=(SortedDictionary<string,string>)plan["inventory"];var path=Str(a,"path");var mode=Str(a,"mode");
        var hashes=new SortedDictionary<string,string>(StringComparer.Ordinal);
        var text=new Dictionary<string,string>(StringComparer.Ordinal);var rules=new List<Map>();
        var issues=new List<Map>();long bytes=0;int passed=0,run=0;
        Action<string,string> issue=(p,x)=>{if(issues.Count<25)issues.Add(Json.Obj("path",p,"issue",x));};
        bool extension=false;
        if(mode=="test"&&!inventory.ContainsKey(Rules))issue(Rules,"缺少测试清单");
        var result=Json.Obj("checked",inventory.Count-(inventory.ContainsKey(Rules)?1:0),"skipped",plan["skipped"],"executed",false,"published",false);
        using(var pin=new Pins()){
            string dest=null,stage=null;bool owned=false;
            try{
                var root=Locate(pin,path,false);pin.Chain(root);
                Require((string)plan["stamp"]==(string)ProjectPlan(a,check)["stamp"],Stale);
                if(mode=="build"){
                    dest=Locate(pin,Str(a,"destination"),true);Require(pin.Chain(Parent(dest)).Id==(string)plan["parent"],Stale);
                    stage=Path.Combine(Parent(dest),".qs-"+Key()+".tmp");
                }
                using(var archive=stage==null?null:new FileStream(stage,FileMode.CreateNew,FileAccess.ReadWrite,FileShare.None)){
                    owned=archive!=null;
                    using(var zip=archive==null?null:new ZipArchive(archive,ZipArchiveMode.Create,true)){
                        foreach(var pair in inventory){
                            check();string shortName=pair.Key;
                            var file=Path.Combine(root,shortName.Replace('/',Path.DirectorySeparatorChar));Require(Within(file,root));pin.Chain(Parent(file));
                            var item=pin.Check(file);Require(item.Version==pair.Value&&!item.Dir,Stale);
                            byte[] b=new byte[checked((int)item.Size)];
                            using(var input=OpenRead(file)){
                                DataHeader(input);int p=0;while(p<b.Length){check();int n=input.Read(b,p,Math.Min(1048576,b.Length-p));Require(n>0,Stale);p+=n;}
                                Require(input.ReadByte()==-1&&pin.Check(file).Version==pair.Value,Stale);
                            }
                            hashes[shortName]=Sum(b);string ext=Suffix(file);
                            if(TextTypes.Contains(ext))try{
                                var body=Utf.GetString(b);if(body.StartsWith("\ufeff",StringComparison.Ordinal))body=body.Substring(1);
                                if(ext=="json"){
                                    var parsed=new StaticJson().Parse(body);
                                    var obj=parsed as Map;
                                    if(shortName=="manifest.json"&&obj!=null&&obj.ContainsKey("manifest_version")){
                                        extension=true;
                                        foreach(var entry in ExtensionResources(obj)){
                                            string resource=entry as string;
                                            string key=ExtensionPath(resource);
                                            if(key==Rules||!inventory.ContainsKey(key)){
                                                if(issues.Count>=25)break;
                                                issues.Add(Json.Obj("path",shortName,"issue","扩展资源不在清单内",
                                                    "resource",resource.Substring(0,Math.Min(resource.Length,150))));
                                            }
                                        }
                                    }
                                    if(shortName==Rules)rules=ReadRules(parsed,b.Length);
                                }
                                if(ext=="html"||ext=="htm")foreach(var r in Resources(shortName,body)){
                                    if(r==Rules||!inventory.ContainsKey(r))issue(shortName,"静态资源未找到 "+r.Substring(0,Math.Min(150,r.Length)));
                                    if(issues.Count>=25)break;
                                }
                                if(mode!="check"&&shortName!=Rules&&inventory.ContainsKey(Rules))text[shortName]=body;
                            }catch(FormatException){issue(shortName,"JSON、测试清单或引用格式异常");}
                            catch(DecoderFallbackException){issue(shortName,"请使用 UTF-8 文本");}
                            catch(RegexMatchTimeoutException){issue(shortName,"静态资源检查超时");}
                            if(zip!=null&&shortName!=Rules){
                                var entry=zip.CreateEntry(shortName,CompressionLevel.Optimal);
                                entry.LastWriteTime=new DateTimeOffset(2000,1,1,0,0,0,TimeSpan.Zero);
                                using(var dst=entry.Open())dst.Write(b,0,b.Length);
                            }
                            bytes+=b.Length;progress(bytes,hashes.Count,"checking_files");
                        }
                    }
                    if(!extension&&!inventory.ContainsKey("index.html"))issue("index.html","缺少首页");
                    var manifest=Hash(String.Concat(hashes.Select(t=>t.Value+"  "+t.Key+"\n")));
                    if(Str(a,"expected_manifest",manifest)!=manifest)issue(".","内容与指定清单不一致");
                    if(mode!="check")foreach(var rule in rules){
                        check();run++;string target;bool contains=rule.ContainsKey("contains");
                        if(text.TryGetValue(Str(rule,"file"),out target)&&target.Contains(Str(rule,contains?"contains":"not_contains"))==contains)passed++;
                        else issue(Rules,"文本断言未通过，编号 "+run);
                    }
                    result["manifest"]=manifest;result["tests_run"]=run;result["tests_passed"]=passed;result["issues"]=issues.ToArray();
                    if(issues.Count>0){
                        result["ok"]=false;result["code"]="CHECK_FAILED";result["error"]="静态检查有异常，未生成产物。";return result;
                    }
                    if(archive!=null){
                        archive.Flush(true);archive.Position=0;
                        using(var zip=new ZipArchive(archive,ZipArchiveMode.Read,true)){
                            Require(zip.Entries.Count==(int)result["checked"],Stale);
                            foreach(var entry in zip.Entries){
                                check();using(var content=entry.Open())Require(StreamHash(content)==hashes[entry.FullName],Stale);
                            }
                        }
                        archive.Position=0;result["artifact_sha256"]=StreamHash(archive);
                    }
                    Require((string)ProjectPlan(a,check)["stamp"]==(string)plan["stamp"],Stale);
                    check();
                }
                if(dest!=null){
                    NewTarget(dest);check();File.Move(stage,dest);owned=false;result["artifact"]=Changed(pin,Str(a,"destination"),dest);
                }
                result["completed"]=true;return result;
            }finally{if(owned)try{File.Delete(stage);}catch(IOException){}}
        }
    }
}
}
