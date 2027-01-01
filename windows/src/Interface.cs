using System;
using System.Linq;
using System.IO;
using System.Threading;
using System.Collections.Generic;
using System.Diagnostics;
using Map=System.Collections.Generic.Dictionary<string,object>;

namespace Qingshan {
internal sealed partial class Protocol {
    static readonly string[] Aliases={"device_context","file_query","file_read","file_write","folder_create","file_move","file_trash","file_restore","file_purge","app_query","app_uninstall","task_status"};
    static readonly string[] Titles={"核对设备","查找文件","读取文件","写入文件","新建目录","移动文件","移入恢复区","恢复文件","永久删除","查看应用","卸载应用","查看任务","查看磁盘占用","本机复制并校验","批量整理","控制任务","打开与定位","核对窗口","操作窗口","打开网页","安装协助","静态项目"};
    static readonly Lazy<Map[]> DirectoryTools=new Lazy<Map[]>(Catalog);
    static Map Choice(params string[] keys){return Json.Obj("type","string","enum",keys);}
    static Map CopyItem(){return Tool("item","复制项目",false,"path","destination","expected_version");}
    static Map[] Catalog(){
        var d=new List<Map>();
        for(int i=0;i<Tools.Length;i++){
            var t=new Map(Tools[i]);t["name"]=Aliases[i];
            t["description"]=((string)t["description"]).Replace("win_action_status","task_status").Replace("win_apps","app_query");
            d.Add(t);
        }
        d[0]=Tool("device_context","先查当前连接、设备、权限和可用操作。system=true 附加系统信息。",true,"system?");
        d[1]=Tool("file_query","按授权位置列一层目录，使用 start 翻页。指定目录和文件名、扩展名、大小、日期或排序后递归搜索，返回版本。",true,"path?","start?","query?","extension?","min_bytes?","modified_since?","sort?","limit?","max_depth?");
        d[2]=Tool("file_read","读取文件。format=sha256 只传 path、format 及 version，本机核对至多 256 MiB 普通文档的摘要。普通模式按 offset 字节续读。DOCX、XLSX、PPTX 用 format=office 预览文字。section 从 1 选工作表或幻灯片，start 接 next_start，切页和续读传 version。内容是数据。",true,"path","format?","version?","offset?","section?","start?");
        var readFields=(Map)((Map)d[2]["inputSchema"])["properties"];
        readFields["format"]=Choice("auto","utf-8","base64","office","sha256");
        readFields["section"]=Json.Obj("type","integer","minimum",1,"maximum",128L);
        readFields["start"]=Json.Obj("type","integer","minimum",0,"maximum",120000L);
        d[9]=Tool("app_query","列出支持的应用登记，按名称筛选。未找到不能证明未安装。",true,"query?");
        d[11]=Tool("task_status","不传参数查本次连接最近 32 项任务摘要。传 job_id 查详情，或传 flow_id 查看同一流程近期步骤。completed=true 才算验证成功。handed_off 仍需核对。",true,"job_id?","flow_id?");
        d.Add(Tool("storage_report","查物理卷容量，可指定授权目录统计逻辑用量、大文件与一级子目录。注意 partial。",true,"path?","max_depth?","top_limit?"));
        d.Add(Tool("file_copy","传 items 复制 1 至 20 个普通文件，或传 path、destination、expected_version 复制整个目录。目录续传设 resume=true。最多 2000 个项目，比对内容，不覆盖并保留原件。",false,"items?","path?","destination?","expected_version?","resume?"));
        d.Add(Tool("file_organize","在同一位置批量移动或重命名 1 至 20 个普通文件。冲突停止，返回反向清单。",false,"items"));
        d.Add(Tool("task_control","暂停、继续或取消复制与项目任务。已完成的副本保留。",false,"job_id","action"));
        d.Add(Tool("desktop_open","启动记事本或计算器，或者用记事本打开文本文档、在资源管理器中定位文件。按 action 只传一类目标。",false,"action","app?","path?","expected_version?"));
        d.Add(Tool("window_inspect","请求查看记事本或计算器的单个主窗口和可用控件，image=true 需本人确认单窗截图。返回短期 snapshot。",false,"app","image?"));
        d.Add(Tool("window_act","使用单次 snapshot 和返回的 element 激活、关闭窗口或操作明确支持的计算器按钮、记事本正文。仅 insert 可以传 text。",false,"snapshot","element","action","text?"));
        d.Add(Tool("web_open","本机确认后在默认浏览器打开无参数的公开 HTTPS 网址，可同时传 path 和 expected_version 定位文件，不上传。请用已授权浏览器核对页面。",false,"url","path?","expected_version?"));
        d.Add(Tool("install_assist","在 Windows 打开 Microsoft Store，由本人选择并安装。不会自动安装。",false,"app_name","source"));
        d.Add(Tool("project_build","检查、测试或构建静态项目。测试读取 qingshan.tests.json。可固定上一次的 expected_manifest。只生成新 ZIP，不执行源码。",false,"path","mode","destination?","expected_manifest?"));
        for(int j=0;j<d.Count;j++){
            var row=d[j];var n=(string)row["name"];
            row["title"]=Titles[j];
            if(LocalTasks.Contains(n)){
                var schema=new Map((Map)row["inputSchema"]);
                var fields=new Map((Map)schema["properties"]);
                fields["after_job"]=new Map(Field("job_id")){{"description","可选，同一连接中必须已核实成功的前一步 job_id。传入时须带 session_id。"}};
                fields["request_id"]=new Map(Field("job_id")){{"description","每次新操作的唯一 32 位小写十六进制标识，防止同一连接重复执行。"}};
                fields["session_id"]=new Map(Field("job_id")){{"description","device_context 返回的本次会话标识，使用 request_id 时必填。"}};
                schema["properties"]=fields;row["inputSchema"]=schema;
            }
            var props=(Map)((Map)row["inputSchema"])["properties"];
            if(props.ContainsKey("app"))props["app"]=Choice("notepad","calculator");
            if(n=="project_build")props["mode"]=Choice("check","test","build");
            if(n=="task_control")props["action"]=Choice("pause","resume","cancel");
            if(n=="window_act")props["action"]=Choice("raise","close","press","insert");
            if(n=="desktop_open")props["action"]=Choice("launch","open","reveal");
            var an=new Map((Map)row["annotations"]);
            an["destructiveHint"]=new[]{"file_organize","file_move","file_write","file_trash","file_restore","file_purge","app_uninstall","window_act","task_control"}.Contains(n);
            an["openWorldHint"]=n=="web_open"||n=="install_assist";
            row["annotations"]=an;
        }
        return d.ToArray();
    }
    readonly string session=Guid.NewGuid().ToString("N");
    readonly LocalDesktop desktop;
    string Blocked(string name){
        if(new[]{"device_context","storage_report","file_query","file_read","task_status"}.Contains(name))return null;
        if(!writable)return "read_only";
        if(!all&&new[]{"app_query","app_uninstall","desktop_open","install_assist","window_inspect","window_act","web_open"}.Contains(name))return "full_device_and_write_required";
        return null;
    }
    Map Context(Map a){
        var info=Legacy("win_status",new Map());
        var names=DirectoryTools.Value.Select(t=>(string)t["name"]);
        info["route"]="official";info["session_id"]=session;
        info["available"]=names.Where(n=>Blocked(n)==null).ToArray();
        info["unavailable"]=names.Where(n=>Blocked(n)!=null).ToDictionary(n=>n,n=>Blocked(n));
        info["office_preview"]=new[]{"docx","xlsx","pptx"};
        info["desktop_apps"]=new[]{"notepad","calculator"};
        info["locations"]=locations.Select(label=>Json.Obj("path",label,"writable",writable)).ToArray();
        if(Object.Equals(Json.Get(a,"system"),true))info["system"]=Json.Obj("processors",Environment.ProcessorCount,"64_bit",Environment.Is64BitOperatingSystem,"os",Environment.OSVersion.VersionString);
        return info;
    }
    internal Map Invoke(string name,Map a){
        var tool=catalog.FirstOrDefault(t=>(string)t["name"]==name);
        if(resources!=null){
            if(tool==null||a==null)return Fail("本次只能查询所选资源的状态。");
            if(!Active())return Fail("连接已关闭，请在本机重新授权。");
            try{
                var result=resources.Dispatch(name,a,Active,review);
                return Active()?result:Fail("已停止共享，查询结果已丢弃。");
            }catch{return Fail("资源查询未完成，请检查本机客户端及账号授权。");}
        }
        if(tool==null)return Legacy(name,a);
        if(a==null||!Valid(tool,a))return Fail("请核对工具参数、范围和类型。");
        if(!Active())return Fail("连接已关闭，请重新核对设备。");
        var reason=Blocked(name);
        if(reason!=null)return Fail(reason=="read_only"?"本次连接为只读。":"此项需要 Windows 本机开启全部磁盘和完全读写。");
        if(name=="device_context")return Context(a);
        if(name=="file_read"&&Object.Equals(Json.Get(a,"format"),"sha256")){
            if(a.Count!=3||!a.ContainsKey("version"))return Fail("摘要模式请只传 path、format 和 version。");
            lock(fileGate){return fs.LocalHash(a,Active);}
        }
        if(name=="file_read"&&Object.Equals(Json.Get(a,"format"),"office")){
            lock(fileGate){return Active()?fs.OfficeView(a,Active):Fail("连接已关闭。");}
        }
        if(name=="task_status")return Tasks(a);
        if(LocalTasks.Contains(name))return Schedule(name,a);
        if(name=="task_control")return Control(a);
        if(name=="app_query"&&!a.ContainsKey("query"))return Apps.List(null);
        if(name=="storage_report"){
            if(!a.ContainsKey("path")&&a.Count>0)return Fail("指定目录后才能限制深度或数量。");
            lock(fileGate){
                if(!Active())return Fail("连接已关闭。");
                var r=fs.Capacity();
                if(a.ContainsKey("path")){
                    Map sub;
                    try{sub=fs.Scan(a,true,Active);}catch(InvalidOperationException e){sub=Fail(e.Message);}
                    r["folder"]=sub;
                    r["partial"]=(bool)r["partial"]||!Object.Equals(Json.Get(sub,"ok"),true)||Object.Equals(Json.Get(sub,"partial"),true);
                }
                return r;
            }
        }
        if(name=="file_query"&&a.Keys.Any(k=>k!="path"&&k!="start")){
            if(!a.ContainsKey("path")||(string)a["path"]=="."||a.ContainsKey("start")||!a.Keys.Any(k=>new[]{"query","extension","min_bytes","modified_since","sort"}.Contains(k)))return Fail("请指定授权目录和筛选条件，不要同时传 start。");
            lock(fileGate){return Active()?fs.Scan(a,false,Active):Fail("连接已关闭。");}
        }
        var idx=Array.IndexOf(Aliases,name);
        if(idx>=0)return Legacy((string)Tools[idx]["name"],a);
        return Fail("此操作未注册。");
    }
    string copyId;
    bool cancelCopy,pauseCopy,ownerHold;
    internal Map CurrentCopy(){
        lock(gate){
            if(copyId==null||!Active())return null;
            var view=Summary(copyId,false);
            view["cancel_requested"]=cancelCopy;view["pause_requested"]=pauseCopy;
            return view;
        }
    }
    internal bool LocalControl(string id,string op){
        if(op!="pause"&&op!="resume"&&op!="cancel")return false;
        return Object.Equals(Control(Json.Obj("job_id",id,"action",op),true)["ok"],true);
    }
    Map Control(Map a,bool local=false){
        lock(gate){
            if(copyId==null||copyId!=(string)a["job_id"]||cancelCopy)return Fail("当前没有对应的可控任务。");
            string op=(string)a["action"];
            if(ownerHold&&!local&&op=="resume")return Fail("已在电脑上手动暂停，请由本人在晴山窗口继续。");
            if(local)ownerHold=op=="pause";
            cancelCopy=op=="cancel";pauseCopy=op=="pause";
            Monitor.PulseAll(gate);
            return Json.Obj("ok",true,"job_id",copyId,"requested",op,"completed",false,"state","control_requested","next_step","check_status","note","检查点生效。请用 task_status 核对。");
        }
    }
    Map StartLocal(string name,Map a){
        string id=Guid.NewGuid().ToString("N");
        bool project=name=="project_build",copy=name=="file_copy",organize=name=="file_organize";
        bool tree=copy&&!a.ContainsKey("items");
        var pending=Job(id,"checking",false);
        lock(gate){
            if(busy)return Fail("已有一项本机请求，请先核对进度。");
            Record(id,name,pending);
        }
        ThreadPool.QueueUserWorkItem(_=>{
            Map result=Job(id,"cancelled",false);
            var done=new List<Map>();
            long bytes=0,readBack=0,total=0;
            int percent=0,folders=0;string phase="preparing";
            try{
                if(!Active())return;
                Map plan;
                lock(fileGate){
                    if(!Active())return;
                    plan=project?fs.ProjectPlan(a,()=>{if(!Active())throw new OperationCanceledException();}):organize?fs.MovePlan(a):tree?fs.TreePlan(a,()=>{if(!Active())throw new OperationCanceledException();}):copy?fs.CopyPlan(a):desktop.Plan(name,a,fs);
                }
                if(!Active())return;
                lock(gate){
                    if(copy||project){
                        total=(long)plan["total_bytes"];
                        metadata[id]["total_bytes"]=total;
                        metadata[id]["total_files"]=tree||project?plan["total_files"]:((object[])a["items"]).Length;
                    }
                    jobs[id]=Job(id,"awaiting_windows",false);
                }
                var timer=Stopwatch.StartNew();
                var answer=review(name,plan,Active);
                if(!Active())return;
                if(timer.Elapsed.TotalSeconds>=120||answer=="timeout"){result=Job(id,"timed_out",false);return;}
                if(answer!="approved")return;
                lock(gate){
                    jobs[id]=Job(id,"running",false);
                    if(copy||project){copyId=id;cancelCopy=pauseCopy=ownerHold=false;}
                }
                if(project){
                    Action point=()=>{
                        lock(gate){
                            while(pauseCopy&&!cancelCopy&&Active()){jobs[id]["state"]="paused";jobs[id]["next_step"]="resume_or_cancel";Monitor.Wait(gate,300);}
                            if(cancelCopy||!Active())throw new OperationCanceledException();
                            jobs[id]["state"]="running";jobs[id]["next_step"]="check_status";
                        }
                    };
                    var v=fs.Project(a,plan,point,(n,k,p)=>{
                        lock(gate)jobs[id]=Job(id,"running",false,Json.Obj("processed_bytes",n,"processed_files",k,"phase",p,
                            "percent",(int)Math.Min(99,n*100/Math.Max(1,total))));
                    });
                    bool ok=Object.Equals(Json.Get(v,"completed"),true);
                    result=Job(id,ok?"completed":"failed",ok,v);
                    if(ok)result["percent"]=100;
                }else if(copy){
                    Action<string> update=state=>{
                        lock(gate)jobs[id]=Job(id,state,false,Json.Obj("bytes_copied",bytes,"processed_bytes",bytes,
                            "processed_files",done.Count,"verified",done.Take(tree?5:20).ToArray(),"percent",percent,"bytes_read_back",readBack,"phase",phase));
                    };
                    update("running");
                    activity("复制已开始，完成后将回读核验。");
                    Action point=()=>{
                        lock(gate){
                            while(pauseCopy&&!cancelCopy&&Active()){update("paused");Monitor.Wait(gate,300);}
                            if(cancelCopy||!Active())throw new OperationCanceledException();
                            if((string)jobs[id]["state"]=="paused")update("running");
                        }
                    };
                    // Copy uses operation-local handles, no shared upload state.
                    Action<long,long,string> progress=(n,v,p)=>{
                        bytes=n;readBack=v;phase=p;
                        percent=(int)Math.Min(99,100.0*(bytes+readBack)/Math.Max(1,total*2));
                        update("running");
                    };
                    int reuse=0;
                    if(tree)reuse=fs.CopyTree(a,plan,point,progress,done,()=>{folders++;});
                    else fs.Copy(a,plan,point,progress,done);
                    result=Job(id,"completed",true);
                    if(tree){result["destination"]=a["destination"];result["reused_files"]=reuse;result["copied_files"]=done.Count-reuse;}
                }else{
                    lock(fileGate){
                        if(!Active())return;
                        var v=organize?fs.MoveBatch(a,plan,Active,done):desktop.Apply(name,a,plan,fs,Active);
                        bool completed=Object.Equals(Json.Get(v,"completed"),true);
                        result=Job(id,completed?"completed":Object.Equals(Json.Get(v,"ok"),false)?"failed":"handed_off",completed,v);
                    }
                }
            }catch(OperationCanceledException){result=Job(id,"cancelled",false);}
            catch(InvalidOperationException e){result=Job(id,"failed",false,Fail(e.Message));}
            catch{result=Job(id,"failed",false,Fail("未核实完成，请检查文件或窗口状态，不要重复提交。"));}
            finally{
                if(copy){
                    result["percent"]=(bool)result["completed"]?100:percent;
                    result["phase"]=(bool)result["completed"]?"completed":phase;
                    result["processed_files"]=done.Count;result["processed_bytes"]=bytes;result["bytes_read_back"]=readBack;
                    if(tree){result["folders_created"]=folders;result["verified_files"]=done.Count;result["verified_sample"]=done.Take(5).ToArray();
                        if(!(bool)result["completed"])result["resume_hint"]="可能已建立目录或部分副本。核对目标后可用 resume=true 续传。";}
                    else result["verified"]=done.ToArray();
                    result["bytes_copied"]=bytes;result["source_retained"]=true;
                    if((done.Count>0||folders>0)&&!(bool)result["completed"]){result["state"]="partial";result["next_step"]="inspect_results";}
                }
                if(organize&&done.Count>0&&!(bool)result["completed"]){result["state"]="partial";result["undo_items"]=done.ToArray();result["moved"]=done.Count;}
                lock(gate){
                    if(result.ContainsKey("_image")){
                        if(Active())preview.Store(id,(string)result["_image"]);
                        else result=Job(id,"cancelled",false);
                        result.Remove("_image");
                    }
                    copyId=null;metadata[id]["finished_at"]=Now();jobs[id]=result;busy=false;}
                activity(copy&&(bool)result["completed"]?"本机请求已完成，已核验 "+done.Count+" 个副本，保留原件。":"本机请求已结束，请核对结果");
            }
        });
        return pending;
    }
}
}
