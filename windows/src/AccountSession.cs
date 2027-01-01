using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading.Tasks;
using Map=System.Collections.Generic.Dictionary<string,object>;

namespace Qingshan {
internal sealed partial class ResourceSet {
    string receiptPath;
    readonly Dictionary<string,Map> uploadRefs=new Dictionary<string,Map>();
    readonly object receiptsLock=new object();
    internal void CloseReceipts(){
        lock(receiptsLock){
            uploadRefs.Clear();
            if(receiptPath==null)return;
            try{
                var dir=new DirectoryInfo(receiptPath);
                if((dir.Attributes&FileAttributes.ReparsePoint)==0){
                    foreach(var f in dir.GetFiles()){
                        if((f.Attributes&FileAttributes.ReparsePoint)==0&&Regex.IsMatch(f.Name,@"\A[a-zA-Z0-9._-]{1,150}\z"))f.Delete();
                    }
                    dir.Delete(false);
                }
            }catch{}
            receiptPath=null;
        }
    }
    string Receipts(){
        lock(receiptsLock){
            if(receiptPath==null){
                var d=Path.Combine(Connection.PrivateDir,"session-"+Guid.NewGuid().ToString("N"));
                Directory.CreateDirectory(d);
                if((File.GetAttributes(d)&FileAttributes.ReparsePoint)!=0)throw new IOException();
                receiptPath=d;
            }
            return receiptPath;
        }
    }
    static Map LocalRow(Target t){
        return Json.Obj("type",Keys[t.Kind],"label",t.Label,"profile",t.Profile,"region",t.Region,"instance",t.Instance,"extra",t.Extra);
    }
    // No connection or saved account is read by this installer check.
    internal static bool CheckBundle(){
        var set=new ResourceSet("ali_core|演示甲|offline|cn-hangzhou|i-demo|http://127.0.0.1:8088/accounts/123/id/sample/mcp\ntc_account|演示乙|offline|ap-shanghai||\nssh_workspace|示例|offline|||/srv/qingshan");
        var tools=set.Tools();
        if(tools.Length!=61||tools.Count(t=>!(bool)((Map)t["annotations"])["readOnlyHint"])!=22)return false;
        set.SelfCheck();
        var data=set.Dispatch("list_profiles",new Map(),()=>true,null);
        if(!Object.Equals(data["ok"],true))return false;
        var selected=((Map[])set.Invoke("center-list",new Map())["resources"]).Single(row=>(string)row["type"]=="tc_account");
        try{
            var response=set.Dispatch("tencent_connection",Json.Obj("resource_id",selected["id"]),()=>true,null);
            return Object.Equals(Json.Get(response,"ok"),true)&&Object.Equals(Json.Get(response,"verified"),false);
        }finally{set.CloseReceipts();}
    }
    internal void SelfCheck(){
        if(!items.Any(t=>t.Kind>2))return;
        var req=Json.Obj("op","validate","rows",items.Where(t=>t.Kind>2).Select(LocalRow).ToArray());
        if(!Object.Equals(Json.Get(Advanced.Run(req,()=>true),"ok"),true))throw new InvalidDataException();
    }
    internal Map Dispatch(string name,Map args,Func<bool> active,Func<string,Map,Func<bool>,string> confirm){
        if(!active()||args==null)return Fail(Denied);
        if(name=="center-list"||Names.Contains(name))return Invoke(name,args);
        if(name=="list_profiles"){
            if(args.Count!=0||!items.Any(t=>t.Kind==5))return Fail(Denied);
            return Json.Obj("ok",true,"profiles",items.Where(t=>t.Kind==5).Select(t=>Json.Obj("label",t.Label,
                "id",t.Id,"target_id",t.Id,"files",true,"writable",true,
                "checks",new[]{"uptime","system","disk","memory","clock"})).ToArray());
        }
        var idField=args.ContainsKey("target_id")?"target_id":"resource_id";
        var target=items.FirstOrDefault(x=>x.Kind>2&&x.Id==(Json.Get(args,idField) as string));
        if(target==null||((target.Kind==5)!=(idField=="target_id")))return Fail(Denied);
        var tool=Advanced.Tools(Keys[target.Kind]).FirstOrDefault(t=>name==(string)t["name"]);
        if(tool==null)return Fail(Denied);
        var schema=(Map)tool["inputSchema"];
        var props=(Map)schema["properties"];
        if(args.Keys.Any(k=>!props.ContainsKey(k))||((object[])schema["required"]).Any(k=>!args.ContainsKey((string)k)))return Fail(Denied);
        var parameters=new Map(args);
        parameters.Remove(idField);
        var row=LocalRow(target);
        bool sensitive=!Object.Equals(Json.Get((Map)tool["annotations"],"readOnlyHint"),true);
        if(sensitive){
            if(confirm==null)return Fail("需本人在本机确认。");
            var preview=Json.Str(row)+Environment.NewLine+name+Environment.NewLine+Json.Str(parameters);
            var plan=Json.Obj("label","云与 SSH · 核对本次请求","path",preview,
                "note","检查账号、目标和完整参数。变更可能产生费用、中断服务或覆盖数据。取消则不执行。");
            if(confirm(name,plan,active)!="approved"||!active())return Fail("本次请求未获本机批准。");
        }
        if(!active())return Fail(Denied);
        var req=Json.Obj("op","invoke","row",row,"name",name,"args",parameters,"receipts",Receipts(),"approved",sensitive);
        try{
            if(name=="alibabacloud___runiac"&&parameters.ContainsKey("presignToken")){
                lock(receiptsLock){
                    Map prior;
                    if(!uploadRefs.TryGetValue(target.Id,out prior)||!Object.Equals(Json.Get(prior,"ref"),parameters["presignToken"]))return Fail(Denied);
                    req["prior"]=prior;
                    uploadRefs.Remove(target.Id);
                }
            }
            var result=Advanced.Run(req,active);
            if(result.ContainsKey("local_handoff")){
                if(name!="alibabacloud___getpresignedurl"||!active())return Fail(Denied);
                var privateData=(Map)result["local_handoff"];
                var links=String.Join(Environment.NewLine+Environment.NewLine,((object[])privateData["links"]).Cast<string>());
                privateData.Remove("links");
                var note=Json.Obj("label","OSS 签名地址 · 仅在本机查看","path",links,
                    "note","链接仅供本人在此复制。请勿发送给聊天助手。上传需另行完成。");
                if(confirm==null||confirm("local-oss-handoff",note,active)!="approved"||!active())return Fail("已关闭签名窗口。");
                var visible=Json.Obj("ok",true,"redacted",true,"message","链接仅在本机显示，请确认上传后再提交计划。");
                if(privateData.ContainsKey("ref")){
                    lock(receiptsLock){uploadRefs[target.Id]=privateData;}
                    visible["upload_ref"]=privateData["ref"];
                }
                return visible;
            }
            return result;
        }
        catch{return Fail("组件未完成请求。变更可能已经提交，请核对云端或主机状态，勿重复提交。");}
    }
}

internal static class Advanced {
    static Map Resource(string name){
        using(var s=Assembly.GetExecutingAssembly().GetManifestResourceStream(name))
        using(var r=new StreamReader(s,Encoding.UTF8))return Json.Parse(r.ReadToEnd());
    }
    static readonly Lazy<Map> catalog=new Lazy<Map>(()=>Resource("catalog.json"));
    internal static Map[] Tools(string key){return ((object[])catalog.Value[key]).Cast<Map>().ToArray();}
    static string Check(){
        string arch=Connection.Architecture;
        var d=Path.Combine(AppDomain.CurrentDomain.BaseDirectory,"runtime",arch,"core");
        var expected=(Map)Resource("hashes.json")[arch];
        if(!expected.ContainsKey("python.exe")||!expected.ContainsKey("qs_engine.py")||(File.GetAttributes(d)&FileAttributes.ReparsePoint)!=0)throw new InvalidDataException();
        foreach(var kv in expected){
            var p=Path.Combine(d,kv.Key);
            if((File.GetAttributes(p)&FileAttributes.ReparsePoint)!=0)throw new InvalidDataException();
            using(var f=File.OpenRead(p))
            using(var h=SHA256.Create()){
                var hex=BitConverter.ToString(h.ComputeHash(f)).Replace("-","").ToLowerInvariant();
                if(hex!=(string)kv.Value)throw new InvalidDataException();
            }
        }
        if(Directory.GetFiles(d).Any(f=>!expected.ContainsKey(Path.GetFileName(f)))||Directory.GetDirectories(d).Length!=0)
            throw new InvalidDataException();
        return d;
    }
    internal static Map Run(Map req,Func<bool> live){
        var dir=Check();
        var si=new ProcessStartInfo(Path.Combine(dir,"python.exe"),"-I -B -X utf8 qs_engine.py"){
            CreateNoWindow=true,WorkingDirectory=dir,UseShellExecute=false,RedirectStandardInput=true,
            RedirectStandardOutput=true,RedirectStandardError=true,StandardOutputEncoding=Encoding.UTF8};
        si.EnvironmentVariables.Clear();
        foreach(string k in new[]{"SystemRoot","USERPROFILE","LOCALAPPDATA","APPDATA","TEMP","TMP","HOMEDRIVE","HOMEPATH","PROGRAMDATA","ProgramFiles","ProgramFiles(x86)","ProgramW6432"})
            if(Environment.GetEnvironmentVariable(k)!=null)si.EnvironmentVariables[k]=Environment.GetEnvironmentVariable(k);
        si.EnvironmentVariables["PATH"]=Environment.SystemDirectory;
        if(!live())throw new IOException();
        using(var job=new Job())
        using(var p=Process.Start(si)){
            try{
                job.Add(p);
                var drain=p.StandardError.BaseStream.CopyToAsync(Stream.Null);
                var result=p.StandardOutput.ReadToEndAsync();
                byte[] data=Encoding.UTF8.GetBytes(Json.Str(req)+"\n");
                if(data.Length>890000||!live())throw new IOException();
                p.StandardInput.BaseStream.Write(data,0,data.Length);
                p.StandardInput.Close();
                var time=Stopwatch.StartNew();
                while(!p.WaitForExit(120)){
                    if(!live()||time.Elapsed.TotalSeconds>95)throw new TimeoutException();
                }
                if(!live()||p.ExitCode!=0||!result.Wait(2000)||!drain.Wait(2000)||result.Result.Length>1200000)throw new IOException();
                return Json.Parse(result.Result);
            }finally{try{if(!p.HasExited)p.Kill();}catch{}}
        }
    }
}
}
