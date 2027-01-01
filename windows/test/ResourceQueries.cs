// Offline tests use synthetic references and canned responses only.
// The mock delegate never starts an executable or contacts an account.
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Map=System.Collections.Generic.Dictionary<string,object>;

namespace Qingshan {
internal static class ResourceQueries {
    const string Spec="ali|测试甲|localA|cn-hangzhou|i-exam1\r\ntencent|测试乙|localB|ap-shanghai|ins-exam2\r\nssh|测试丙|workbox";
    const string ECS=@"{""Instances"":{""Instance"":[{""InstanceId"":""i-exam1"",""RegionId"":""cn-hangzhou"",""Status"":""Running"",""Comment"":""EXCLUDED""}]}}";
    const string CVM=@"{""Response"":{""InstanceSet"":[{""InstanceId"":""ins-exam2"",""InstanceState"":""RUNNING"",""Comment"":""EXCLUDED""}]}}";
    const string Uptime="13:34:21 up 3 days, 05:12, 1 user, load average: 0, 0, 0\nEXCLUDED";
    static void Assert(bool ok,string message){if(!ok)throw new Exception("Resource query: "+message);}
    static void Denied(Map reply){
        Assert(Object.Equals(reply["ok"],false)&&!Json.Str(reply).Contains("EXCLUDED"),"reject without raw output");
    }
    internal static void Run(){
        var expanded=new ResourceSet("ali_core|测试 A|dev|cn-hangzhou|i-demo|http://127.0.0.1:8088/accounts/123/id/sample/mcp\ntc_account|测试 B|dev|ap-shanghai||\nssh_workspace|测试 C|workbox|||/srv/qingshan");
        var tools=expanded.Tools();
        Assert(tools.Length==61&&tools.Select(i=>i["name"]).Distinct().Count()==61,"all 60 and list");
        Assert(tools.Count(t=>!(bool)((Map)t["annotations"])["readOnlyHint"])==22,"review gates");
        var prows=(Map[])expanded.Invoke("center-list",new Map())["resources"];
        int prompts=0;
        Func<string,Map,Func<bool>,string> refuse=(n,p,live)=>{prompts++;return "cancel";};
        var change=Json.Obj("resource_id",prows[1]["id"],"region","ap-shanghai","instanceId","ins-demo");
        Denied(expanded.Dispatch("cvm_start",change,()=>false,refuse));
        Assert(prompts==0,"no prompt after revocation");
        Denied(expanded.Dispatch("cvm_start",change,()=>true,refuse));
        Assert(prompts==1,"no CLI without approval");
        change["resource_id"]=prows[0]["id"];
        Denied(expanded.Dispatch("cvm_start",change,()=>true,refuse));
        Assert(prompts==1,"account mismatch");
        Assert(((Map[])expanded.Dispatch("list_profiles",new Map(),()=>true,null)["profiles"]).Length==1,"SSH profiles");
        Denied(expanded.Dispatch("fs_write",Json.Obj("target_id",prows[2]["id"],"path","test.txt","content","hello","expected_sha256","new"),()=>true,refuse));
        Assert(prompts==2,"SSH review");
        Console.WriteLine("PASS 60 account and SSH tools, 22 sensitive, no-dispatch on cancel or stale session");
        var set=new ResourceSet(Spec);
        Assert(set.Count==3&&set.Tools().Length==4,"three selected provider types");
        var listing=set.Invoke("center-list",new Map());
        var rows=(Map[])listing["resources"];
        Assert(rows.Length==3&&rows.All(m=>m.Count==3&&m.ContainsKey("label")),"minimal list");
        var selected=rows.ToDictionary(m=>(string)m["type"],m=>Json.Obj("id",m["id"]));
        int launches=0;
        string cli=null,arguments=null,output=null;
        Func<string,string,string> mock=(bin,parameters)=>{
            launches++;cli=bin;arguments=parameters;return output;
        };
        Denied(set.Query("center-ssh",selected["ali"],mock));
        Denied(set.Query("center-aliyun",selected["tencent"],mock));
        Denied(set.Query("center-tencent",Json.Obj("id",selected["tencent"]["id"],"extra",true),mock));
        Denied(set.Query("center-ssh",Json.Obj("id",1),mock));
        Denied(set.Query("center-list",selected["ali"],mock));
        Denied(new ResourceSet(Spec).Query("center-ssh",selected["ssh"],mock));
        Assert(launches==0,"no execution for mismatched or previous-session identifiers");
        output=ECS;
        var ali=set.Query("center-aliyun",selected["ali"],mock);
        Assert(cli=="aliyun"&&arguments.StartsWith("ecs DescribeInstances ")&&arguments.Contains("--profile localA")&&arguments.Contains("--RegionId cn-hangzhou")&&arguments.Contains("i-exam1"),"Aliyun query");
        Assert((bool)ali["ok"]&&(string)ali["state"]=="Running"&&ali.Count==4&&!Json.Str(ali).Contains("EXCLUDED"),"ECS output");
        output=CVM;
        var tencent=set.Query("center-tencent",selected["tencent"],mock);
        Assert(cli=="tccli"&&arguments.StartsWith("cvm DescribeInstances ")&&arguments.Contains("--profile localB")&&arguments.Contains("--region ap-shanghai")&&arguments.Contains("ins-exam2"),"Tencent query");
        Assert((bool)tencent["ok"]&&(string)tencent["state"]=="RUNNING"&&tencent.Count==4&&!Json.Str(tencent).Contains("EXCLUDED"),"CVM output");
        output=Uptime;
        var ssh=set.Query("center-ssh",selected["ssh"],mock);
        Assert(cli=="ssh"&&arguments.EndsWith("-- workbox uptime")&&arguments.Contains("StrictHostKeyChecking=yes")&&arguments.Contains("BatchMode=yes")&&arguments.Contains("ForwardAgent=no")&&arguments.Contains("ClearAllForwardings=yes"),"preset SSH check");
        Assert((bool)ssh["ok"]&&(string)ssh["uptime"]=="3 days, 05:12"&&ssh.Count==3&&!Json.Str(ssh).Contains("EXCLUDED")&&launches==3,"filtered SSH output");
        foreach(var raw in new[]{ECS.Replace("i-exam1","i-other"),ECS.Replace("cn-hangzhou","cn-beijing"),
            ECS.Replace("Running","invalid raw message"),"{}","EXCLUDED",new string('x',1048577)}){
            output=raw;Denied(set.Query("center-aliyun",selected["ali"],mock));
        }
        output=CVM.Replace("ins-exam2","ins-other");
        Denied(set.Query("center-tencent",selected["tencent"],mock));
        output="EXCLUDED";
        Denied(set.Query("center-ssh",selected["ssh"],mock));
        foreach(var ex in new Exception[]{new FileNotFoundException("EXCLUDED"),new TimeoutException("EXCLUDED"),new InvalidDataException("EXCLUDED")})
            Denied(set.Query("center-aliyun",selected["ali"],(bin,parameters)=>{throw ex;}));
        Console.WriteLine("PASS Windows resource selection, isolated IDs, fixed commands, mocked ECS/CVM/SSH output and error filtering");
    }
}
}
