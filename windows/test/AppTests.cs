// Test only predicates and synthetic plans. No registry changes or launch.
using System;
using System.Reflection;
using Map=System.Collections.Generic.Dictionary<string,object>;
namespace Qingshan {
internal static class AppTests {
    static int count;
    static void Check(bool b) { if(!b) throw new Exception("App test "+(count+1)+" failed"); count++; }
    static void Reject(Action action) {
        try { action(); } catch(InvalidOperationException) { count++;return; }
        throw new Exception("Expected app test rejection");
    }
    public static void Run() {
        count=0;
        Check(Apps.Recognize("SiYuan 3.7.3")=="SiYuan");
        Check(Apps.Recognize("思源笔记")=="SiYuan");
        Check(Apps.Recognize("Obsidian")=="Obsidian");
        Check(Apps.Recognize("Microsoft Visual Studio Code (User)")=="Microsoft Visual Studio Code");
        Check(Apps.Recognize("Cursor (User)")=="Cursor");
        Check(Apps.Recognize("obsidian 1.2.3")=="Obsidian");
        Check(Apps.Recognize("VLC media player")=="VLC media player");
        Check(Apps.Recognize("VLC media player\n")=="");
        Check(Apps.Recognize("SiYuan Security")=="");
        Check(Apps.Recognize("Antivirus")=="");
        Check(Apps.Recognize("Windows Defender")=="");
        Check(Apps.Recognize("晴山文件连接")=="");
        Check(Apps.Recognize("Microsoft Visual Studio Code (User) extra")=="");
        Check(Apps.Recognize("SiYuan\u202eexe")=="");
        Check(Apps.Recognize(null)=="");
        Check(Apps.IsPublisher("SiYuan","Yunnan Liandi Technology Co., Ltd."));
        Check(!Apps.IsPublisher("SiYuan","Yunnan Liandi Technology Co., Ltd. Example"));
        Check(!Apps.IsPublisher("Notion","Microsoft Corporation"));
        Check(!Apps.IsPublisher("VLC",""));
        Check(Apps.Query(" 思源 ")=="思源");
        Reject(()=>Apps.Query(" "));
        Reject(()=>Apps.Query("*"));
        Reject(()=>Apps.Query(@"C:\uninstall.exe"));
        Reject(()=>Apps.Query("SiYuan\r\n"));
        string id="u"+new string('a',24), ver=new string('0',64);
        Apps.Validate(id,ver,false);
        Reject(()=>Apps.Validate(id,ver,true));
        Reject(()=>Apps.Validate("a",ver,false));
        Reject(()=>Apps.Validate(id,"new",false));
        Reject(()=>Apps.Uninstall(id,ver,false,null,()=>false));
        Reject(()=>Apps.Uninstall(id,ver,true,null,()=>true));
        string path=@"C:\Users\Test User\AppData\Local\Programs\SiYuan\Uninstall SiYuan.exe";
        Check(Apps.Registered(path,path));
        Check(Apps.Registered("\""+path+"\"",path));
        Check(!Apps.Registered("\""+path+"\" /S",path));
        Check(!Apps.Registered("cmd.exe",path));
        Check(!Apps.Registered(path+"\r\n",path));
        Check(Apps.Registered("\""+path+"\" /currentuser",path,true));
        Check(!Apps.Registered("\""+path+"\" /currentuser /S",path,true));
        Check(!Apps.Registered("\""+path+"\" /allusers",path,true));
        Check(Apps.WizardMetadata("SiYuan 3.7.3","SiYuan","SiYuan",true));
        Check(!Apps.WizardMetadata("SiYuan","SiYuan","Uninstall SiYuan",false));
        byte[] data=new byte[1024];
        foreach(uint flag in new uint[]{1u,0u,2u,3u,5u,9u,17u}) {
            var words=new uint[]{flag,0xDEADBEEF,0x6C6C754E,0x74666F73,0x74736E49};
            Buffer.BlockCopy(words,0,data,512,20);
            using(var s=new System.IO.MemoryStream(data)) Check(Apps.InteractiveNsis(s)==(flag==1||flag==5||flag==9));
        }
        using(var s=new System.IO.MemoryStream(new byte[3])) Check(!Apps.InteractiveNsis(s));
        Check(Apps.WizardMetadata("Microsoft Visual Studio Code (User)","Visual Studio Code","Uninstall"));
        Check(!Apps.WizardMetadata("SiYuan","SiYuan","Setup"));
        Check(!Apps.WizardMetadata("SiYuan","Notion","Uninstall Notion"));
        var plan=new Map{{"mode","wizard"},{"paths",new[]{path}},{"note","require local approval"},{"label","SiYuan"},{"fingerprint",ver}};
        Check(Apps.Agrees(new Map(plan),plan));
        Check(!Apps.Agrees(plan,null));
        foreach(string field in new[]{"mode","note","label","fingerprint","paths"}) {
            var changed=new Map(plan);changed[field]="different";Check(!Apps.Agrees(plan,changed));
        }
        var other=new Map(plan);other["paths"]=new[]{"other.exe"};Check(!Apps.Agrees(plan,other));
        Check(!(bool)Apps.Report(false,"settings_only","open")["completed"]);
        Check((bool)Apps.Report(false,"settings_only","open")["ok"]);
        Check(!(bool)Apps.Report(false,"wizard","waiting")["completed"]);
        Check((bool)Apps.Report(true,"wizard","verified")["completed"]);
        // A synthetic machine registration must always produce a Settings
        // plan, even if the caller supplies the name of a supported wizard.
        var hidden=BindingFlags.NonPublic|BindingFlags.Instance;
        var appType=typeof(Apps);
        var recordType=appType.GetNestedType("Record",BindingFlags.NonPublic);
        var locksType=appType.GetNestedType("Locks",BindingFlags.NonPublic);
        var record=Activator.CreateInstance(recordType,true);
        recordType.GetField("Name",hidden).SetValue(record,"SiYuan");
        recordType.GetField("Version",hidden).SetValue(record,ver);
        using(var locks=(IDisposable)Activator.CreateInstance(locksType,true)) {
            var planner=appType.GetMethod("Plan",BindingFlags.NonPublic|BindingFlags.Static);
            var manual=(Map)planner.Invoke(null,new[]{record,locks});
            Check((string)manual["mode"]=="settings_only");
            Check(((string[])manual["paths"])[0].Contains("设置"));
            Check(((string)manual["label"]).Contains("SiYuan"));
            Check(((string)manual["note"]).Contains("不会执行卸载"));
            Check(Apps.Agrees(manual,new Map(manual)));
            Check(!Apps.Agrees(manual,plan));
        }
        Console.WriteLine("PASS "+count+" app checks (synthetic, no Windows launches)");
    }
#if APP_TEST_MAIN
    public static void Main() { Run(); }
#endif
}
}
