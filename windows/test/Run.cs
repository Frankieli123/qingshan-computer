using System;
using System.Collections.Generic;
using System.IO;
using System.Windows.Forms;
using System.Text;
using System.Linq;
namespace Qingshan {
internal static class Suite {
    static void Assert(bool yes,string why){if(!yes)throw new Exception(why);}
    [STAThread] public static void Main(string[] args){
        if(args.Length==0){UpdateContract.Run();ResourceQueries.Run();}
        if(args.Length==2&&args[0]=="office"){
            string dir=Path.GetFullPath(args[1]);
            Assert(Path.GetFileName(dir).StartsWith("qsoffice-")&&Directory.GetParent(dir).FullName=="/tmp","test location");
            using(var service=new Protocol(new Dictionary<string,string>{{"测试",dir}},false,false,false,()=>true,(a,b,c)=>"cancel",s=>{}))
                PipeBridge.Serve(Console.OpenStandardInput(),Console.OpenStandardOutput(),service,()=>true,()=>{});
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
                Assert(app.Text.StartsWith("晴山客户端 · 预览版 "+Protocol.Version),"name and version");
                var mode=app.Controls.OfType<RadioButton>().Single(b=>b.Text=="云与 SSH");
                var fileMode=app.Controls.OfType<RadioButton>().Single(b=>b.Text=="文件与桌面");
                var choose=app.Controls.OfType<Button>().Single(b=>b.Text=="选择文件夹");
                var add=app.Controls.OfType<Button>().Single(b=>b.Text=="添加资源");
                Assert(fileMode.Checked&&choose.Visible&&!mode.Checked&&!add.Visible,"default scope");
                mode.Checked=true;
                Assert(!choose.Visible&&add.Visible&&!app.Controls.OfType<CheckBox>().Any(b=>b.Visible&&b.Text.Contains("读写")),"resource scope");
                app.Controls.OfType<Button>().Single(b=>b.Text=="连接 OpenAI").PerformClick();
                Assert(app.Controls.OfType<Label>().Any(l=>l.Visible&&l.Text.Contains("至少一项")),"no empty resource scope");
                using(var editor=new ResourceEditor(null,new ResourceRow[0])){
                    editor.Shown+=(s,e)=>editor.BeginInvoke(new Action(()=>{
                        editor.Controls.OfType<ComboBox>().Single().SelectedIndex=2;
                        var boxes=editor.Controls.OfType<TextBox>().ToArray();
                        Assert(boxes.Count(t=>t.Enabled)==2,"SSH has no cloud fields");
                        boxes.Single(t=>t.AccessibleName=="显示名称").Text="只读测试";
                        boxes.Single(t=>t.AccessibleName.Contains("SSH")).Text="my-alias";
                        editor.Controls.OfType<Button>().Single(b=>b.Text=="加入列表").PerformClick();
                        if(editor.Selection==null)editor.Close();
                    }));
                    Assert(editor.ShowDialog(app)==DialogResult.OK&&editor.Selection.Spec=="ssh|只读测试|my-alias","SSH reference form");
                }
                fileMode.Checked=true;
                Assert(choose.Visible&&!add.Visible&&!mode.Checked,"back to file scope");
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
