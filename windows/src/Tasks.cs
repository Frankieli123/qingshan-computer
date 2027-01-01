using System;
using System.Collections.Generic;
using System.Linq;
using System.Text;
using System.Security.Cryptography;
using Map=System.Collections.Generic.Dictionary<string,object>;

namespace Qingshan {
internal sealed partial class Protocol {
    internal sealed class PreviewSlot {
        string owner,picture;
        readonly System.Diagnostics.Stopwatch age=new System.Diagnostics.Stopwatch();
        internal void Store(string job,string b){owner=job;picture=b;age.Restart();}
        internal void Clear(){owner=null;picture=null;age.Reset();}
        internal string Take(string job){
            if(age.Elapsed.TotalSeconds>=120)Clear();
            if(job!=owner)return null;
            var b=picture;Clear();return b;
        }
    }
    readonly PreviewSlot preview=new PreviewSlot();
    static readonly string[] LocalTasks={"file_purge","app_uninstall","install_assist","desktop_open","web_open","file_organize","project_build","file_copy","window_act","window_inspect"};
    readonly Dictionary<string,Map> metadata=new Dictionary<string,Map>();
    readonly Dictionary<string,Tuple<string,string>> receipts=new Dictionary<string,Tuple<string,string>>();
    static object Canonical(object v){
        var map=v as Map;
        if(map!=null){
            var ordered=new SortedDictionary<string,object>(StringComparer.Ordinal);
            foreach(var pair in map)ordered.Add(pair.Key,Canonical(pair.Value));
            return ordered;
        }
        var a=v as object[];
        if(a!=null)return a.Select(Canonical).ToArray();
        return v;
    }
    static long Now(){return DateTimeOffset.UtcNow.ToUnixTimeSeconds();}
    void Record(string id,string name,Map pending){
        preview.Clear();busy=true;
        if(order.Count>=32){var old=order.Dequeue();metadata.Remove(old);jobs.Remove(old);}
        order.Enqueue(id);jobs[id]=pending;
        metadata[id]=Json.Obj("submitted_at",Now(),"operation",name,"flow_id",id);
    }
    Map Summary(string job,bool full){
        var row=jobs[job];var result=new Map(metadata[job]);
        if(full){foreach(var item in row)result[item.Key]=item.Value;}
        else foreach(var field in new[]{"job_id","state","completed","phase","processed_bytes","processed_files","total_files","bytes_copied","total_bytes","percent","bytes_read_back"})
            if(row.ContainsKey(field))result[field]=row[field];
        return result;
    }
    Map Tasks(Map a){
        lock(gate){
            if(a.Count>1)return Fail("请用 flow_id 或 job_id 查询一类结果。");
            if(!a.ContainsKey("job_id")){
                var ids=order.Reverse().Where(k=>!a.ContainsKey("flow_id")||Object.Equals(metadata[k]["flow_id"],a["flow_id"])).ToArray();
                return Json.Obj("ok",true,"active_job_id",busy&&ids.Contains(order.Last())?order.Last():null,"jobs",ids.Select(k=>Summary(k,false)).ToArray());
            }
            string job=(string)a["job_id"];
            return jobs.ContainsKey(job)?Summary(job,true):Fail("本次连接没有这条记录，请先核对目标。");
        }
    }
    Map Schedule(string name,Map args){
        var a=new Map(args);
        string request=(string)Json.Get(a,"request_id");
        string parent=(string)Json.Get(a,"after_job");
        if(((request!=null||parent!=null)&&!a.ContainsKey("session_id"))||(a.ContainsKey("session_id")&&(string)a["session_id"]!=session))
            return Fail("请先核对 device_context。使用 after_job 或 request_id 时须带本次 session_id。");
        a.Remove("session_id");a.Remove("request_id");
        string sig=null;
        if(request!=null)using(var hash=SHA256.Create())
            sig=Convert.ToBase64String(hash.ComputeHash(Encoding.UTF8.GetBytes(name+"\n"+Json.Str(Canonical(a)))));
        lock(gate){
            Tuple<string,string> prior;
            if(request!=null&&receipts.TryGetValue(request,out prior)){
                if(prior.Item1!=sig)return Fail("同一请求编号的目标或参数已变化，拒绝提交。");
                if(!jobs.ContainsKey(prior.Item2))return Fail("旧任务已超出记录范围，请核对原目标，不要重发。");
                var old=Summary(prior.Item2,false);
                old["ok"]=true;old["deduplicated"]=true;old["next_step"]="check_status";
                old["message"]="已找到原任务，没有再次执行。请用 task_status 核对。";return old;
            }
            if(request!=null&&receipts.Count>=2048)return Fail("本次连接的请求记录已满，请核对后重新连接。");
            if(parent!=null&&(!jobs.ContainsKey(parent)||!Object.Equals(jobs[parent]["completed"],true)))return Fail("上一步未核实完成或已过期。本次没有提交。");
            var flow=parent==null?null:metadata[parent]["flow_id"];
            a.Remove("after_job");
            if(busy){var conflict=Fail("请先核对上一项任务。");conflict["active_job_id"]=order.Last();return conflict;}
            var idx=Array.IndexOf(Aliases,name);
            if(name=="file_copy"&&(a.ContainsKey("items")?a.Count!=1:!(a.ContainsKey("path")&&a.ContainsKey("destination")&&a.ContainsKey("expected_version"))))return Fail("文件清单与文件夹参数请选择一种。");
            if(name=="project_build"&&(((string)a["mode"]=="build")!=a.ContainsKey("destination")||
                (a.ContainsKey("expected_manifest")&&!System.Text.RegularExpressions.Regex.IsMatch((string)a["expected_manifest"],@"\A[0-9a-f]{64}\z"))))
                return Fail("请核对构建模式、输出路径或内容指纹。");
            if(idx<0&&name!="project_build"&&name!="file_copy"&&name!="file_organize"&&!LocalDesktop.Validate(name,a))return Fail("目标或动作无效，请核对设备支持的操作。");
            var started=idx>=0?Legacy((string)Tools[idx]["name"],a):StartLocal(name,a);
            if(!started.ContainsKey("job_id"))return started;
            var id=(string)started["job_id"];
            if(parent!=null){metadata[id]["flow_id"]=flow;metadata[id]["after_job"]=parent;}
            if(request!=null){receipts[request]=Tuple.Create(sig,id);metadata[id]["request_id"]=request;}
            return Summary(id,true);
        }
    }
}
}
