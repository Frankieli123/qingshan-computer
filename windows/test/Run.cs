using System;
using System.Collections.Generic;
using System.IO;
using System.Windows.Forms;
using System.Text;
using System.Linq;
namespace Qingshan {
internal static class Suite {
    static void Assert(bool yes,string why){if(!yes)throw new Exception(why);}
    static void LinkChecks(){
        CenterTests.Run();
        var monitor=new LinkHealth(true);
        Assert(monitor.Observe(false,1)==LinkHealth.Change.Waiting&&!monitor.Ready,"wait for confirmation");
        Assert(monitor.Observe(true,2)==LinkHealth.Change.Online&&monitor.Ready,"initial response");
        Assert(monitor.Observe(false,3)==LinkHealth.Change.Interrupted&&!monitor.Ready,"pause immediately");
        Assert(monitor.Observe(false,42)==LinkHealth.Change.Waiting&&!monitor.Ready,"wait through outage");
        Assert(monitor.Observe(true,44)==LinkHealth.Change.Online&&monitor.Ready,"recover inside grace");
        Assert(monitor.Observe(false,45)==LinkHealth.Change.Interrupted,"second interruption");
        Assert(monitor.Observe(false,90)==LinkHealth.Change.Restart&&!monitor.Ready,"fresh link needed");
        var manual=new LinkHealth(false);
        manual.Observe(true,1);
        Assert(manual.Observe(false,2)==LinkHealth.Change.Stop&&!manual.Ready,"manual means stop");
        Assert(new LinkHealth(true).Observe(false,101)==LinkHealth.Change.Timeout,"initial timeout");
        Assert(Connection.RetryAllowed(true,true,true,null)&&!Connection.RetryAllowed(true,false,true,null)
            &&!Connection.RetryAllowed(false,true,true,null)&&!Connection.RetryAllowed(true,true,false,null),"bounded retry");
        foreach(var message in new[]{"401","error 403","429","tunnel_not_found","invalid_api_key"})
            Assert(!Connection.RetryAllowed(true,true,true,Connection.Classify(message)),"terminal error");
        var expected=new[]{2,5,10,20,40,60,60};
        for(int i=0;i<expected.Length;i++)Assert(LinkHealth.Delay(i)==expected[i],"retry delay");
        string home=Path.DirectorySeparatorChar=='\\'?Environment.GetFolderPath(Environment.SpecialFolder.UserProfile):Path.GetTempPath();
        string dir=Path.Combine(home,"qstest-"+Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(dir);
        try{
            using(var files=new Files(new Dictionary<string,string>{{"共享",dir}},true)){
                var old=files.RootSnapshot();
                Assert(files.SameRoots(old),"same root");
                old["共享"]="changed";
                Assert(!files.SameRoots(old),"changed root");
                if(Path.DirectorySeparatorChar=='\\'){
                    Directory.Move(dir,dir+"-saved");
                    try{
                        Directory.CreateDirectory(dir);
                        Assert(!files.SameRoots(files.RootSnapshot()),"replacement directory");
                    }finally{Directory.Delete(dir+"-saved");}
                }
            }
        }finally{Directory.Delete(dir);}
        Console.WriteLine("PASS probe timeout, pause, recovery, backoff, changed roots, terminal errors and manual stop");
    }
    static void AccessCheck(){
        Application.EnableVisualStyles();Application.SetCompatibleTextRenderingDefault(false);
        using(var app=new Dashboard()){
            app.Show();Application.DoEvents();
            var options=app.Controls.OfType<RadioButton>();
            var read=options.Single(t=>t.Text=="只读");
            var write=options.Single(t=>t.Text=="完全读写");
            Assert(read.Visible&&write.Visible&&write.Enabled&&read.Checked&&!write.Checked,"visible read and write choices");
            Assert(!read.Bounds.IntersectsWith(write.Bounds)&&write.Bottom<app.Controls.OfType<TextBox>().Min(f=>f.Top),"access row above credentials");
            write.PerformClick();Application.DoEvents();
            Assert(write.Checked&&!read.Checked,"switch write before connecting");
            Assert(app.Controls.OfType<CheckBox>().Single(c=>c.Text=="断线自动重连").Checked,"reconnect available");
            read.PerformClick();Assert(!write.Checked&&read.Checked,"return to read-only");
            app.Close();
        }
        Console.WriteLine("PASS visible access buttons at top and explicit read/write selection");
    }
    [STAThread] public static void Main(string[] args){
        if(args.Length==3&&args[0]=="link-trace"){
            var monitor=new LinkHealth(args[1]=="1");
            int tick=0;
            foreach(char item in args[2]){
                var change=monitor.Observe(item=='1',tick++);
                if(change==LinkHealth.Change.Online)Console.WriteLine("ready");
                if(change==LinkHealth.Change.Interrupted)Console.WriteLine("retry");
                if(change==LinkHealth.Change.Stop){Console.WriteLine("stop");break;}
            }
            return;
        }
        if(args.Length==0){LinkChecks();UpdateContract.Run();}
        if(args.Length==1&&args[0]=="dashboard"){DashboardTests.Capture();return;}
        if(args.Length==1&&args[0]=="link-tests"){LinkChecks();UpdateContract.Run();AccessCheck();return;}
        if(args.Length==1&&args[0]=="public-feed"){
            var release=Release.Latest();
            Assert(release!=null&&release.Bytes>0,"no stable release");
            Console.WriteLine("PASS live Windows update check "+release.Version+" via "+release.Channel);
            return;
        }
        if(args.Length==2&&args[0]=="office"){
            string dir=Path.GetFullPath(args[1]);
            Assert(Path.GetFileName(dir).StartsWith("qsoffice-")&&Directory.GetParent(dir).FullName=="/tmp","test location");
            using(var service=new Protocol(new Dictionary<string,string>{{"测试",dir}},false,false,false,()=>true,(a,b,c)=>"cancel",s=>{}))
                PipeBridge.Serve(Console.OpenStandardInput(),Console.OpenStandardOutput(),service,()=>true,()=>{});
            return;
        }
        if(args.Length==1&&(args[0]=="project-fixture"||args[0]=="readonly-fixture")){
            string parent=Path.DirectorySeparatorChar=='\\'?Environment.GetFolderPath(Environment.SpecialFolder.UserProfile):Path.GetTempPath();
            string root=Path.Combine(parent,"qs-project-"+Guid.NewGuid().ToString("N"));
            Directory.CreateDirectory(root);
            try{
                using(var service=new Protocol(new Dictionary<string,string>{{"测试",root}},args[0]=="project-fixture",false,false,
                      ()=>true,(action,plan,live)=>action=="project_build"?"approved":"cancel",s=>{}))
                    PipeBridge.Serve(Console.OpenStandardInput(),Console.OpenStandardOutput(),service,()=>true,()=>{});
            }finally{Directory.Delete(root,true);}
            return;
        }
        if(args.Length==1&&args[0]=="fixture"){
            string root=Path.Combine(Path.GetTempPath(),"qsf-"+Guid.NewGuid().ToString("N"));
            Directory.CreateDirectory(root);
            try{
                using(var service=new Protocol(new Dictionary<string,string>{{"测试",root}},true,false,false,()=>true,(a,b,c)=>"cancel",s=>{}))
                    PipeBridge.Serve(Console.OpenStandardInput(),Console.OpenStandardOutput(),service,()=>true,()=>{});
            }finally{Directory.Delete(root,false);}
            return;
        }
        if(args.Length==1&&args[0]=="ui"){
            Application.EnableVisualStyles();Application.SetCompatibleTextRenderingDefault(false);
            using(var app=new Dashboard()){
                app.Show();Application.DoEvents();
                Assert(app.Text.StartsWith("晴山文件连接 4.5.4"),"name and version");
                app.UpdateTransfer(Json.Obj("job_id",new string('3',32),"pause_requested",true,"total_bytes",10485760,"total_files",4,"processed_files",2,"percent",53,"phase","verifying"));
                Assert(app.Controls.OfType<ProgressBar>().Single().Visible&&app.Controls.OfType<ProgressBar>().Single().Value==53,"live progress");
                Assert(app.Controls.OfType<Button>().Count(b=>b.Visible&&(b.Text=="继续"||b.Text=="取消复制"))==2,"progress actions");
                app.UpdateTransfer(null);
                Assert(!app.Controls.OfType<ProgressBar>().Single().Visible,"clear progress");
                using(var d=new Approval("win_delete_permanently",Json.Obj("path",@"D:\文稿\示例.txt","bytes",44,"files",1,"directories",0),()=>false)){
                    d.ShowDialog(app);Assert(d.Decision=="cancel","disconnected local review");
                }
                using(var d=new Approval("win_uninstall",Json.Obj("mode","settings_only","label","仅测试","note","只打开面板。","paths",new[]{"Windows 设置"}),()=>true)){
                    d.Shown+=(s,e)=>d.BeginInvoke(new Action(()=>d.AcceptButton.PerformClick()));d.ShowDialog(app);
                    Assert(d.Decision=="cancel","default button safety");
                }
                using(var d=new Approval("file_copy",Json.Obj("label","复制并校验","note","仅测试","path","测试文件"),()=>true)){
                    d.Shown+=(s,e)=>d.BeginInvoke(new Action(()=>d.AcceptButton.PerformClick()));d.ShowDialog(app);
                    Assert(d.Decision=="cancel","V4 review default cancel");
                }
                app.Close();
            }
            Console.WriteLine("PASS GUI startup and three safe cancellation paths");return;
        }
        FileTests.Run();AppTests.Run();ProtocolTests.Run();
        foreach(var a in new[]{"amd64","arm64"})using(var s=Connection.Verified(a))Assert(s.Length>8000000,"size");
        string id="tunnel_"+new string('e',32), key="not-an-actual-key";
        Assert(Connection.ValidId(id)&&!Connection.ValidId(id+"\n")&&Connection.ValidId("tunnel_ab01_"+new string('z',32)),"tunnel id");
        var p=Connection.StartInfo("x.exe",id,key,"QSWin"+new string('c',32),"C:\\A B\\h");
        Assert(!p.Arguments.Contains(key)&&p.EnvironmentVariables["CONTROL_PLANE_API_KEY"]==key&&p.CreateNoWindow&&!p.UseShellExecute,"launch");
        Assert(Connection.Classify("error 401")!=null&&Connection.Classify("429")!=null&&Connection.Classify("200 ok")==null,"diagnostics");
        Assert(Connection.Classify("permission_denied "+key).IndexOf(key)<0,"sanitize");
        Assert(PipeBridge.Run("invalid/pipe")==1,"reject invalid pipe");
        string tmp=Path.GetTempFileName();
        try{File.WriteAllText(tmp,"http://not-a-loopback-host.invalid/");Assert(!Connection.TestHealth(tmp),"loopback only");}finally{File.Delete(tmp);}
        LocalCheck.RoundTrip();
        Console.WriteLine("PASS offline local selfcheck, runtime architecture and digest, arguments, health input, launch status");
    }
}
}
