// Offline protocol integration. Uses the production pipe framing and protocol,
// synthetic roots only, and a gated callback in place of the approval window.
// No tunnel processes, application discovery or native uninstallers are invoked.
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;
using Map = System.Collections.Generic.Dictionary<string,object>;

namespace Qingshan {
internal static class ProtocolTests {
    const string Alias="电脑测试", Target="电脑测试/样例.txt", Modern="2026-07-28";
    const string ModernKey="io.modelcontextprotocol/protocolVersion";
    static readonly UTF8Encoding UTF=new UTF8Encoding(false,true);
    static int assertions;
    static void Check(bool yes,string reason){
        if(!yes)throw new Exception("Protocol integration: "+reason);assertions++;
    }
    static Map Obj(params object[] fields){
        var result=new Map();
        for(int i=0;i<fields.Length;i+=2)result.Add((string)fields[i],fields[i+1]);
        return result;
    }
    static JavaScriptSerializer Codec(){return new JavaScriptSerializer{MaxJsonLength=2500000};}
    static string Encode(object o){return Codec().Serialize(o);}
    static Map Decode(string text){return (Map)Codec().DeserializeObject(text);}
    static string Req(object id,string method,Map parameters=null) {
        var q=Obj("jsonrpc","2.0","method",method);
        if(id!=null)q.Add("id",id);
        if(parameters!=null)q.Add("params",parameters);
        return Encode(q);
    }
    static Map Result(Map envelope){return (Map)envelope["result"];}
    static int Error(Map envelope){return (int)((Map)envelope["error"])["code"];}
    static Map Payload(Map result) {
        var entries=(object[])result["content"];
        var item=(Map)entries[0];
        Check(entries.Length==1&&(string)item["type"]=="text","text result");
        var d=Decode((string)item["text"]);
        Check((bool)result["isError"]!=((bool)d["ok"]),"error flag and payload agree");
        return d;
    }

    sealed class Chopped:MemoryStream {
        readonly int size;
        internal Chopped(byte[] bytes,int chunk):base(bytes){size=chunk;}
        public override int Read(byte[] data,int offset,int count){return base.Read(data,offset,Math.Min(count,size));}
    }
    sealed class Fixture:IDisposable {
        internal readonly string Dir,FilePath;
        internal readonly Protocol Server;
        internal readonly ManualResetEvent entered=new ManualResetEvent(false),choice=new ManualResetEvent(false),
            ended=new ManualResetEvent(false),running=new ManualResetEvent(false),finish=new ManualResetEvent(false);
        internal volatile bool online=true,pauseDuringExecution,localPause;
        internal volatile string status="cancel";
        internal volatile int reviews;
        internal Map last;
        int worker=-1,after,serial;

        internal Fixture(string dir,bool write=true,bool all=false) {
            Dir=dir;FilePath=Path.Combine(dir,"样例.txt");
            Server=new Protocol(new Dictionary<string,string>{{Alias,dir}},write,all,true,Alive,Approve,msg=>{
                if(msg.StartsWith("本机请求",StringComparison.Ordinal))ended.Set();
                if(localPause&&msg.StartsWith("复制已开始",StringComparison.Ordinal)){
                    var info=Server.CurrentCopy();
                    if(info!=null&&Server.LocalControl((string)info["job_id"],"pause"))running.Set();
                }
            });
        }
        bool Alive(){
            if(pauseDuringExecution&&Thread.CurrentThread.ManagedThreadId==worker&&++after==2) {
                // Hold the worker just inside the running phase, while RPCs
                // for status continue on the requesting thread.
                running.Set();if(!finish.WaitOne(5000))return false;
            }
            return online;
        }
        string Approve(string op,Map plan,Func<bool> live) {
            if(op!="win_delete_permanently"&&op!="file_copy"&&op!="file_organize"&&op!="project_build"&&op!="web_open")throw new Exception("Unexpected action");
            reviews++;last=plan;entered.Set();
            if(!choice.WaitOne(5000))return "timeout";
            worker=Thread.CurrentThread.ManagedThreadId;
            return status;
        }
        internal Map[] Frames(string input,int chunk=8192,bool active=true) {
            int first=0;
            using(var src=new Chopped(UTF.GetBytes(input),chunk))
            using(var dst=new MemoryStream()) {
                PipeBridge.Serve(src,dst,Server,()=>active,()=>first++);
                string text=UTF.GetString(dst.ToArray());
                Check(first<=1&&(!text.Any()||first==1),"one activation per request stream");
                Check(!text.Contains("\r")&&(text.Length==0||text.EndsWith("\n",StringComparison.Ordinal)),"LF framing");
                return text.Split(new[]{'\n'},StringSplitOptions.RemoveEmptyEntries).Select(Decode).ToArray();
            }
        }
        internal Map Rpc(string method,Map p=null) {
            int i=++serial;
            var results=Frames(Req(i,method,p)+"\n");
            Check(results.Length==1&&Object.Equals(results[0]["id"],i)&&(string)results[0]["jsonrpc"]=="2.0","request correlation");
            return results[0];
        }
        internal void Initialize() {
            var d=Result(Rpc("initialize",Obj("protocolVersion","2025-11-25","capabilities",Obj(),
                "clientInfo",Obj("name","offline-check","version","1"))));
            Check((string)d["protocolVersion"]=="2025-11-25"&&((Map)d["capabilities"]).ContainsKey("tools")&&
                (string)((Map)d["serverInfo"])["version"]==Protocol.Version,"initialize");
            Check(Frames(Req(null,"notifications/initialized")+"\n").Length==0,"notification needs no response");
        }
        internal Map Tool(string tool,Map a=null,bool ok=true) {
            var d=Payload(Result(Rpc("tools/call",Obj("name",tool,"arguments",a??Obj()))));
            Check((bool)d["ok"]==ok,"unexpected success flag for "+tool);
            return d;
        }
        internal Map Action(string version,bool allowed=true){
            return Tool("win_delete_permanently",Obj("path",Target,"expected_version",version),allowed);
        }
        internal Map Status(string id,bool ok=true){return Tool("win_action_status",Obj("job_id",id),ok);}
        public void Dispose(){
            online=false;choice.Set();finish.Set();
            if(entered.WaitOne(0))ended.WaitOne(5000);
            Server.Dispose();
            foreach(var e in new[]{entered,choice,ended,running,finish})e.Dispose();
        }
    }

    static void Framing(string dir){
        using(var c=new Fixture(dir)){
            Check(Error(c.Rpc("tools/list"))==-32600,"legacy initialization required");
            var mixed=c.Frames(Req("来回","initialize",Obj("protocolVersion","2025-03-26"))+"\r\n"+
                Req(null,"notifications/initialized")+"\r\n"+Req(2,"ping")+"\n"+Req(3,"tools/list")+"\n",1);
            Check(mixed.Length==3&&(string)mixed[0]["id"]=="来回"&&
                (string)Result(mixed[0])["protocolVersion"]=="2025-03-26"&&Result(mixed[1]).Count==0,"fragmented UTF-8 framing");
            var list=(object[])Result(mixed[2])["tools"];
            string[] expected={"device_context","file_query","file_read","file_write","folder_create","file_move","file_trash","file_restore","file_purge","app_query","app_uninstall","task_status","storage_report","file_copy","file_organize","task_control","desktop_open","window_inspect","window_act","web_open","install_assist","project_build"};
            Check(list.Length==22&&new HashSet<string>(list.Cast<Map>().Select(row=>(string)row["name"])).SetEquals(expected),"exact tool names");
            foreach(Map item in list){
                string name=(string)item["name"];
                var sch=(Map)item["inputSchema"];var props=(Map)sch["properties"];var ann=(Map)item["annotations"];
                bool read=new[]{"device_context","file_query","file_read","app_query","task_status","storage_report"}.Contains(name);
                Check((string)sch["type"]=="object"&&!(bool)sch["additionalProperties"]&&
                    ((object[])sch["required"]).Cast<string>().All(key=>props.ContainsKey(key)),"schema "+name);
                Check((bool)ann["readOnlyHint"]==read&&(bool)ann["destructiveHint"]==new[]{"file_organize","file_write","file_move","file_trash","file_restore","file_purge","app_uninstall","task_control","window_act"}.Contains(name),"annotations "+name);
                if(name=="file_write")Check((int)((Map)props["content"])["maxLength"]==131072&&
                    (long)((Map)props["offset"])["maximum"]==9007199254740991L,"write boundaries");
            }
            Check(Error(c.Rpc("unknown/method"))==-32601,"unsupported method");
            var malformed=c.Frames("{!\n"+Req(4,"ping")+"\n");
            Check(malformed.Length==2&&malformed[0].ContainsKey("error")&&(int)malformed[1]["id"]==4,"bad line does not consume next request");
            Check(c.Frames(Req(1,"ping")).Length==0,"partial frame at EOF");
            Check(c.Frames(Req(2,"ping")+"\n",16,false).Length==0,"disconnected reader");
            Check(c.Frames(new string('x',1200001)+"\n"+Req(3,"ping")+"\n").Length==0,"oversized unterminated line stops reader");
            var ping=Req(1,"ping");
            Check(c.Frames(ping.PadRight(1200000)+"\n").Length==1,"maximum allowed frame");
        }
        using(var c=new Fixture(dir)){
            var m=Obj(ModernKey,Modern);
            var d=Result(c.Rpc("server/discover",Obj("_meta",m)));
            Check(((object[])d["supportedVersions"]).Contains(Modern)&&((Map)d["_meta"]).ContainsKey("io.modelcontextprotocol/serverInfo")&&
                (string)d["resultType"]=="complete","modern discovery");
            var list=Result(c.Rpc("tools/list",Obj("_meta",m)));
            Check((string)list["resultType"]=="complete"&&((object[])list["tools"]).Length==22,"modern tools");
            var call=Result(c.Rpc("tools/call",Obj("_meta",m,"name","win_status")));
            var status=Payload(call);
            Check((string)call["resultType"]=="complete"&&(bool)status["writable"]&&
                (bool)status["auto_renew"]&&!(bool)status["app_uninstall"]&&
                (string)((object[])status["roots"])[0]==Alias,"modern status");
            Check(Error(c.Rpc("tools/list",Obj("_meta",Obj(ModernKey,"2099-01-01"))))==-32022,"version mismatch");
            Check(Error(c.Rpc("tools/list"))==-32600,"stateless discovery did not initialize legacy state");
        }
    }
    static void Standard(string dir){
        using(var c=new Fixture(dir)){
            c.Initialize();
            c.Tool("win_status",Obj("extra",true),false);
            c.Tool("win_read",Obj("format","base64"),false);
            c.Tool("win_read",Obj("path",Target,"format","html"),false);
            c.Tool("win_list",Obj("start",-1),false);
            c.Tool("win_list",Obj("start",9007199254740992L),false);
            c.Tool("win_list",Obj("start",9007199254740991L));
            c.Tool("win_write",Obj("path",Target,"expected_version","new","content","test","final","true"),false);
            c.Tool("win_write",Obj("path",Target,"expected_version","new","content",new string('a',131073)),false);
            c.Tool("win_write",Obj("path",Target,"expected_version","new","content",new string('你',50000)),false);
            c.Tool("win_action_status",Obj("job_id","broken"),false);
            c.Tool("win_apps",Obj("query","演示"),false);
            c.Tool("win_uninstall",Obj("app_id","sample","include_data",false,"expected_version","v1"),false);
            Check(!File.Exists(c.FilePath),"invalid writes created nothing");
            var d=c.Tool("win_write",Obj("path",Target,"expected_version","new","content",new string('a',131072),"final",false));
            Check(!File.Exists(c.FilePath)&&(int)d["next_offset"]==131072,"staging invisible");
            var save=c.Tool("win_write",Obj("path",Target,"expected_version","new","content","😀结尾","upload_id",d["upload_id"],"offset",d["next_offset"]));
            var read=c.Tool("win_read",Obj("path",Target));
            Check((int)read["next_offset"]==131072&&Object.Equals(read["version"],save["version"]),"chunk boundaries");
            var tail=c.Tool("win_read",Obj("path",Target,"offset",read["next_offset"],"version",read["version"]));
            Check((string)tail["content"]=="😀结尾"&&tail["next_offset"]==null,"UTF-8 tail");
            var replace=c.Tool("win_write",Obj("path",Target,"expected_version",read["version"],"content","新版本"));
            c.Tool("win_read",Obj("path",Target,"offset",read["next_offset"],"version",read["version"]),false);
            c.Tool("win_delete",Obj("path",Target,"expected_version",read["version"]),false);
            var soft=c.Tool("win_delete",Obj("path",Target,"expected_version",replace["version"]));
            Check(!File.Exists(c.FilePath),"normal delete");
            c.Tool("win_restore",Obj("path",Target,"backup_id",soft["backup_id"]));
            Check(File.ReadAllText(c.FilePath)=="新版本"&&c.reviews==0,"restore does not trigger permanent deletion");
        }
        using(var c=new Fixture(dir,false,true)){
            c.Initialize();
            var status=c.Tool("win_status");
            Check(!(bool)status["writable"]&&!(bool)status["app_uninstall"]&&!(bool)status["permanent_delete"],"readonly status");
            var v=(string)c.Tool("win_read",Obj("path",Target))["version"];
            c.Tool("win_write",Obj("path",Target,"expected_version",v,"content","denied"),false);
            c.Tool("win_delete",Obj("path",Target,"expected_version",v),false);
            c.Tool("win_mkdir",Obj("path",Alias+"/new"),false);
            c.Action(v,false);
            c.Tool("win_uninstall",Obj("app_id","sample","include_data",false,"expected_version","v1"),false);
            Check(c.reviews==0&&File.ReadAllText(c.FilePath)=="新版本","readonly preserved");
        }
        using(var c=new Fixture(dir,true,true)){
            c.Initialize();
            c.Tool("win_uninstall",Obj("app_id","sample","include_data",true,"expected_version","v1"),false);
            Check(c.reviews==0,"app data flag refused");
        }
    }
    static void ActionFlow(string dir,string mode){
        string id;
        using(var c=new Fixture(dir)){
            File.WriteAllText(c.FilePath,"original",UTF);
            c.Initialize();
            string v=(string)c.Tool("win_read",Obj("path",Target))["version"];
            var initial=c.Action(v); id=(string)initial["job_id"];
            Check(id.Length==32&&(string)initial["state"]=="checking"&&!(bool)initial["completed"],"submitted != complete");
            Check(c.entered.WaitOne(5000)&&c.reviews==1&&
                (string)c.last["path"]==c.FilePath&&(int)c.last["files"]==1&&(long)c.last["bytes"]==8,"local review "+mode);
            var awaiting=c.Status(id);
            Check((string)awaiting["state"]=="awaiting_windows"&&!(bool)awaiting["completed"],"waiting status");
            c.Action(v,false);
            Check(c.reviews==1&&File.Exists(c.FilePath),"busy rejection");
            c.status="approved";
            switch(mode){
                case "cancelled":c.status="cancel";break;
                case "timed_out":c.status="timeout";break;
                case "offline":c.online=false;break;
                case "revoked":c.Server.Revoke();break;
                case "changed":File.WriteAllText(c.FilePath,"changed locally",UTF);break;
                case "completed":c.pauseDuringExecution=true;break;
            }
            c.choice.Set();
            if(mode=="completed"){
                Check(c.running.WaitOne(5000),"execution phase reached");
                var running=c.Status(id);
                Check(!((bool)running["completed"])&&(string)running["state"]=="running","running status");
                c.finish.Set();
            }
            Check(c.ended.WaitOne(5000),"terminal activity "+mode);
            if(mode=="offline"||mode=="revoked"){
                c.Status(id,false);c.Tool("win_status",null,false);
            }else{
                var terminal=c.Status(id,mode!="changed");
                Check((string)terminal["state"]==(mode=="changed"?"failed":mode)&&(bool)terminal["completed"]==(mode=="completed"),"terminal state "+mode);
            }
            if(mode=="completed")Check(!File.Exists(c.FilePath),"permanent deletion");
            else Check(File.ReadAllText(c.FilePath)==(mode=="changed"?"changed locally":"original"),"preserved "+mode);
        }
        using(var next=new Fixture(dir)){
            next.Initialize(); next.Status(id,false);
            Check(next.reviews==0,"old connection has no job in a new session");
        }
    }
    static void Unified(string dir){
        string sample=Path.Combine(dir,"季度报价.txt");
        string target=Path.Combine(dir,"副本.txt");
        File.WriteAllText(sample,"Test 具体样例",UTF);
        string session;
        using(var c=new Fixture(dir,true,false)){
            c.Initialize();
            var context=c.Tool("device_context",Obj("system",true));
            session=(string)context["session_id"];
            Check(session.Length==32&&context.ContainsKey("system")&&((Map)context["unavailable"]).ContainsKey("window_act"),"scoped capabilities");
            var report=c.Tool("storage_report",Obj("path",Alias,"max_depth",2));
            Check((bool)((Map)report["folder"])["ok"],"scan");
            Check(!((bool)((Map)c.Tool("storage_report",Obj("path",Alias+"/无此目录"))["folder"])["ok"]),"partial");
            c.Tool("storage_report",Obj("max_depth",1),false);
            c.Tool("storage_report",Obj("path",Alias,"max_depth",9),false);
            c.Tool("desktop_open",Obj("app","calculator","action","launch"),false);
            var scan=c.Tool("file_query",Obj("path",Alias,"query","报价","extension","txt","sort","newest","limit",2));
            var hits=(object[])scan["matches"];Check(hits.Length==1,"file filter");
            var row=(Map)hits[0];string path=(string)row["path"];
            var item=Obj("path",path,"destination",Alias+"/副本.txt","expected_version",row["version"]);
            c.Tool("file_copy",Obj("items",new[]{Obj("path",path)}),false);
            var request=new string('a',32);
            var arg=Obj("items",new[]{item},"request_id",request,"session_id",session);
            c.Tool("file_copy",Obj("items",new[]{item},"request_id",request,"session_id",new string('0',32)),false);
            c.Tool("file_copy",Obj("items",new[]{item},"request_id",request),false);
            var job=c.Tool("file_copy",arg);
            Check(c.entered.WaitOne(4000),"copy review");
            var history=c.Tool("task_status");
            Check((string)history["active_job_id"]==(string)job["job_id"]&&!Encode(history).Contains("报价"),"recent summary");
            var repeat=c.Tool("file_copy",arg);
            Check((bool)repeat["deduplicated"]&&(string)repeat["job_id"]==(string)job["job_id"],"deduplicate while waiting");
            c.Tool("file_copy",Obj("items",new[]{item,item},"request_id",request,"session_id",session),false);
            Check((string)c.Tool("task_status",Obj("job_id",job["job_id"]))["state"]=="awaiting_windows","approval phase");
            c.localPause=true;c.status="approved";c.choice.Set();
            Check(c.running.WaitOne(4000),"local pause");
            Check(SpinWait.SpinUntil(()=>Object.Equals(c.Server.CurrentCopy()["state"],"paused"),2500),"paused checkpoint");
            Check(!File.Exists(target),"no publication while paused");
            c.Tool("task_control",Obj("job_id",job["job_id"],"action","resume"),false);
            Check(!c.Server.LocalControl(new string('2',32),"resume"),"wrong id rejected");
            Check(c.Server.LocalControl((string)job["job_id"],"resume"),"owner resumed");
            Check(c.ended.WaitOne(4000),"worker returned");
            var state=c.Tool("task_status",Obj("job_id",job["job_id"]));
            Check((int)state["percent"]==100&&(int)state["bytes_read_back"]==(int)state["total_bytes"]&&c.Server.CurrentCopy()==null,"verified progress");
            Check((bool)state["completed"]&&((object[])state["verified"]).Length==1&&File.ReadAllText(target)==File.ReadAllText(sample),"content copy");
            var same=Obj("destination",Alias+"/副本.txt","expected_version",row["version"],"path",path);
            var result=c.Tool("file_copy",Obj("items",new[]{same},"request_id",request,"session_id",session));
            Check((bool)result["deduplicated"]&&(bool)result["completed"]&&c.reviews==1,"stable on ordering");
            Check(((object[])c.Tool("task_status")["jobs"]).Length==1&&state.ContainsKey("finished_at")&&(string)state["operation"]=="file_copy","finished task history");
            c.ended.Reset();
            var next=c.Tool("file_copy",Obj("items",new[]{item}));
            Check(c.ended.WaitOne(4000),"conflict");
            var conflict=c.Tool("task_status",Obj("job_id",next["job_id"]),false);
            Check((string)conflict["state"]=="failed"&&c.reviews==1&&File.Exists(sample),"no overwrite");
            c.Tool("task_control",Obj("job_id",next["job_id"],"action","resume"),false);
        }
        using(var c=new Fixture(dir,true,true)){
            c.Initialize();
            Check((string)c.Tool("device_context")["session_id"]!=session,"new session");
            Check(((object[])c.Tool("task_status")["jobs"]).Length==0,"session-scoped tasks");
            foreach(string url in new[]{"file:///tmp/a","https://example.com/?secret","https://localhost/","https://10.0.0.1/foo","https://a.example.com@b.example.com"})c.Tool("web_open",Obj("url",url),false);
            c.Tool("desktop_open",Obj("action","launch","app","unknown"),false);
            c.Tool("window_act",Obj("action","close","snapshot","abc","element",0),false);
            var review=c.Tool("web_open",Obj("url","https://example.com/"));
            Check(c.entered.WaitOne(4000),"web approval");
            c.choice.Set();Check(c.ended.WaitOne(4000),"web cancel");
            Check((string)c.Tool("task_status",Obj("job_id",review["job_id"]))["state"]=="cancelled","no browser control on cancel");
        }
        using(var c=new Fixture(dir,true,false)){
            c.Initialize();
            var v=c.Tool("file_read",Obj("path",Alias+"/季度报价.txt"))["version"];
            c.localPause=true;c.status="approved";c.choice.Set();
            var job=c.Tool("file_copy",Obj("items",new[]{Obj("path",Alias+"/季度报价.txt","destination",Alias+"/取消副本.txt","expected_version",v)}));
            Check(c.running.WaitOne(4000),"pause before local cancel");
            Check(c.Server.LocalControl((string)job["job_id"],"cancel"),"local cancel");
            Check(c.ended.WaitOne(4000)&&!File.Exists(Path.Combine(dir,"取消副本.txt"))&&File.Exists(sample),"cancel leaves original");
        }
        Console.WriteLine("PASS local owner pause, refusal of remote resume, owner resume, cancellation and verified progress");
        File.Delete(sample);File.Delete(target);
        Console.WriteLine("PASS V4 capability filtering, reports, search, schema, copy, conflict and desktop cancellation");
    }
    static Map Perform(Fixture c,string tool,Map args,bool ok=true){
        c.ended.Reset();c.choice.Set();c.status="approved";
        var id=c.Tool(tool,args)["job_id"];
        Check(c.ended.WaitOne(5000),"wait "+tool);
        return c.Tool("task_status",Obj("job_id",id),ok);
    }
    static void Batch(string d){
        Directory.CreateDirectory(Path.Combine(d,"源目录","空白"));
        Directory.CreateDirectory(Path.Combine(d,"源目录","资料"));
        File.WriteAllText(Path.Combine(d,"源目录","资料","一.txt"),"abc");
        using(var c=new Fixture(d)){
            c.Initialize();
            var list=(object[])c.Tool("file_query",Obj("path",Alias))["entries"];
            var root=list.Cast<Map>().First(t=>(string)t["name"]=="源目录");
            var a=Obj("path",Alias+"/源目录","destination",Alias+"/副本目录","expected_version",root["version"]);
            var result=Perform(c,"file_copy",a);
            Check((bool)result["completed"]&&Directory.Exists(Path.Combine(d,"副本目录","空白")),"directories");
            Perform(c,"file_copy",a,false);
            a["resume"]=true;
            Check((int)Perform(c,"file_copy",a)["reused_files"]==1,"reverified");
            File.WriteAllText(Path.Combine(d,"副本目录","资料","一.txt"),"xyz");
            Perform(c,"file_copy",a,false);
            string path=Alias+"/副本目录/资料/一.txt";
            var row=Obj("path",path,"destination",Alias+"/临时.txt","expected_version",c.Tool("file_read",Obj("path",path))["version"]);
            Perform(c,"file_organize",Obj("items",new[]{row,row}),false);
            var renamed=Perform(c,"file_organize",Obj("items",new[]{row}));
            Perform(c,"file_organize",Obj("items",renamed["undo_items"]));
            Check((string)c.Tool("file_read",Obj("path",path))["content"]=="xyz","restore change");
        }
        Console.WriteLine("PASS Windows nested directory copy, resume and content conflict, batch move and undo");
    }
    static void Projects(string d){
        string site=Path.Combine(d,"site"),zip=Path.Combine(d,"result.zip");Directory.CreateDirectory(site);
        File.WriteAllText(Path.Combine(site,"index.html"),"<script src=\"app.js\"></script>");
        using(var c=new Fixture(d)){
            c.Initialize();
            var a=Obj("path",Alias+"/site","mode","check");
            Perform(c,"project_build",a,false);
            File.WriteAllText(Path.Combine(site,"app.js"),"// fixture only");
            File.WriteAllText(Path.Combine(site,"private.env"),"omitted");
            Perform(c,"project_build",a);
            a["mode"]="test";Perform(c,"project_build",a,false);
            var file=Path.Combine(site,"qingshan.tests.json");
            File.WriteAllText(file,"[{}]");Perform(c,"project_build",a,false);
            File.WriteAllText(file,"[{\"file\":\"index.html\",\"contains\":\"missing\"}]");Perform(c,"project_build",a,false);
            File.WriteAllText(file,"[{\"file\":\"index.html\",\"contains\":\"app.js\"},{\"file\":\"app.js\",\"not_contains\":\"TODO\"}]");
            var t=Perform(c,"project_build",a);
            Check((string)t["manifest"]=="cf0f3c54960fd4903707dfaa21a955544a7bbb9f5a6795128402289ec62fdfce","cross-platform manifest");
            Check((int)t["tests_passed"]==2,"test pass and count");
            a["mode"]="build";a["destination"]=Alias+"/result.zip";a["expected_manifest"]=new string('0',64);
            Perform(c,"project_build",a,false);Check(!File.Exists(zip),"blocked changed content");
            a["expected_manifest"]=t["manifest"];
            a["after_job"]=t["job_id"];
            c.Tool("project_build",a,false);
            a["session_id"]=c.Tool("device_context")["session_id"];
            a["after_job"]=new string('0',32);
            c.Tool("project_build",a,false);
            a["after_job"]=t["job_id"];
            var done=Perform(c,"project_build",a);
            var chain=c.Tool("task_status",Obj("flow_id",t["job_id"]));
            Check(((object[])chain["jobs"]).Length==2&&Object.Equals(done["after_job"],t["job_id"]),"dependency flow");
            var hash=c.Tool("file_read",Obj("path",a["destination"],"version",((Map)done["artifact"])["version"],"format","sha256"));
            Check(Object.Equals(hash["sha256"],done["artifact_sha256"])&&!hash.ContainsKey("content"),"digest only");
            c.Tool("file_read",Obj("path",a["destination"],"version","bad","format","sha256"),false);
            Check((bool)done["completed"]&&File.Exists(zip),"build");
            using(var f=File.OpenRead(zip))using(var z=new System.IO.Compression.ZipArchive(f,System.IO.Compression.ZipArchiveMode.Read))
                Check(z.Entries.Count==2&&z.GetEntry("app.js")!=null&&z.GetEntry("index.html")!=null,"restricted archive");
            Perform(c,"project_build",a,false);
            a["destination"]=Alias+"/same.zip";
            Check((string)Perform(c,"project_build",a)["artifact_sha256"]==(string)done["artifact_sha256"],"repeatable zip");
            Check(Directory.GetFiles(d,".qs-*.tmp").Length==0,"no staging remains");
        }
        Console.WriteLine("PASS Windows static assets, JSON assertions, manifest binding, verified ZIP, repeatability, no overwrite");
    }
    static void WindowContract(string d){
        var slot=new Protocol.PreviewSlot();
        slot.Store("a","encoded");Check(slot.Take("b")==null&&slot.Take("a")=="encoded"&&slot.Take("a")==null,"single-use image");
        slot.Store("a","encoded");slot.Clear();Check(slot.Take("a")==null,"discard preview");
        using(var bmp=new System.Drawing.Bitmap(1300,600)){
            bool refused=false;try{LocalDesktop.EncodePreview(bmp);}catch(InvalidOperationException){refused=true;}
            Check(refused,"blank preview");
            using(var g=System.Drawing.Graphics.FromImage(bmp))g.FillRectangle(System.Drawing.Brushes.Blue,200,100,350,220);
            using(var m=new MemoryStream(Convert.FromBase64String(LocalDesktop.EncodePreview(bmp))))
            using(var image=System.Drawing.Image.FromStream(m))Check(image.Width==1000&&image.Height<600,"bounded JPEG");
        }
        Check(LocalDesktop.CalcName("num7Button")=="7"&&LocalDesktop.CalcName("equalButton")=="="&&LocalDesktop.CalcName("signInButton")==null,"fixed calculator controls");
        using(var c=new Fixture(d,true,true)){
            c.Initialize();var snap=Guid.NewGuid().ToString("N");
            c.Tool("window_inspect",Obj("app","notepad","image","true"),false);
            c.Tool("window_act",Obj("element",0,"action","insert","snapshot",snap,"text","a"),false);
            c.Tool("window_act",Obj("element",1,"action","insert","snapshot",snap,"text","a\nb"),false);
            c.Tool("window_act",Obj("element",1,"action","press","snapshot",snap,"text","a"),false);
            c.Tool("web_open",Obj("url","https://example.org/","path",Alias+"/test.txt"),false);
            File.WriteAllText(c.FilePath,"test");var version=c.Tool("file_read",Obj("path",Target))["version"];
            c.entered.Reset();c.ended.Reset();c.status="cancel";c.choice.Set();
            var job=c.Tool("web_open",Obj("url","https://example.org/","path",Target,"expected_version",version));
            Check(c.entered.WaitOne(3000)&&c.ended.WaitOne(3000)&&((string)c.last["path"]).Contains("https://example.org/")&&((string)c.last["path"]).Contains("样例.txt"),"web and file target preview");
            Check((string)c.Tool("task_status",Obj("job_id",job["job_id"]))["state"]=="cancelled","web handoff cancellation");
        }
        Console.WriteLine("PASS Windows synthetic single-window preview, image lifetime, calculator filters, input limits and web with file preview");
    }
    static void ResourceScope(string dir){
        var roots=new Dictionary<string,string>();
        var local=new Dictionary<string,string>{{Alias,dir}};
        var selection=ResourceRow.Selection(new[]{new ResourceRow("ssh","只读测试","my-alias","","")});
        Action<Action> reject=action=>{
            bool invalid=false;try{action();}catch(ArgumentException){invalid=true;}
            Check(invalid,"invalid or mixed resource selection");
        };
        reject(()=>Protocol.CheckScope(roots,false,false,false,null));
        reject(()=>Protocol.CheckScope(local,false,false,false,selection));
        reject(()=>Protocol.CheckScope(roots,true,false,false,selection));
        reject(()=>Protocol.CheckScope(roots,false,true,false,selection));
        reject(()=>Protocol.CheckScope(roots,false,false,true,selection));
        reject(()=>new ResourceRow("ssh","无效|额外字段","my-alias","",""));
        reject(()=>new ResourceRow("ssh","无效","my-alias\nextra","",""));
        reject(()=>ResourceRow.Selection(new ResourceRow[0]));
        reject(()=>new ResourceSet("ssh|无效|--invalid"));
        reject(()=>new ResourceSet("ssh|无效|one two"));
        bool live=false;
        using(var p=new Protocol(roots,false,false,false,()=>live,null,s=>{},selection)){
            var info=Result(Decode(p.Respond(Req(1,"initialize"))));
            Check(((string)info["instructions"]).Contains("center-list"),"resource instructions");
            var catalog=(object[])Result(Decode(p.Respond(Req(2,"tools/list"))))["tools"];
            var names=catalog.Cast<Map>().Select(t=>(string)t["name"]).ToArray();
            Check(names.Contains("center-list")&&names.Contains("center-ssh")&&names.All(n=>n.StartsWith("center-")),"resources only catalog");
            Func<string,Map,Map> call=(name,args)=>Payload(Result(Decode(p.Respond(Req(3,"tools/call",Obj("name",name,"arguments",args))))));
            Check(!(bool)call("center-list",Obj())["ok"],"unconfirmed session");
            live=true;
            var listed=call("center-list",Obj());
            Check((bool)listed["ok"]&&((object[])listed["resources"]).Length==1&&!Encode(listed).Contains("my-alias"),"local profile excluded");
            foreach(string n in new[]{"device_context","file_read","file_query","file_write","task_status","window_act","desktop_open","storage_report","win_status","win_list","win_write","win_apps","win_uninstall","win_action_status"})
                Check(!(bool)call(n,Obj())["ok"],"not available in resource session "+n);
            Check(!(bool)call("center-list",Obj("extra",true))["ok"],"extra fields refused");
            Check(!(bool)call("center-ssh",Obj("command","test"))["ok"],"unpublished command refused");
            p.Revoke();
            Check(!(bool)call("center-list",Obj())["ok"],"resource lease revoked");
        }
        using(var c=new Fixture(dir)){
            c.Initialize();c.Tool("center-list",Obj(),false);c.Tool("center-ssh",Obj(),false);
        }
        Console.WriteLine("PASS isolated Windows resource session, clean catalog, validation, offline and revoked requests");
    }
    public static void Run(){
        assertions=0;
        string d=Path.Combine(Path.GetTempPath(),"qsprotocol-"+Guid.NewGuid().ToString("N"));
        if(Path.DirectorySeparatorChar=='\\')d=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments),Path.GetFileName(d));
        Directory.CreateDirectory(d);
        try {
            Framing(d);
            ResourceScope(d);
            Standard(d);
            Unified(d);
            Batch(d);
            Projects(d);
            WindowContract(d);
            foreach(string mode in new[]{"cancelled","timed_out","offline","revoked","changed","completed"})ActionFlow(d,mode);
            Console.WriteLine("PASS protocol integration ({0} assertions, simulated approval and connection)",assertions);
        }finally{Directory.Delete(d,true);}
    }
#if PROTOCOL_TEST_MAIN
    public static void Main(){Run();}
#endif
}
}
