using System;
using System.Collections.Generic;
using System.Drawing;
using System.Reflection;
using System.Diagnostics;
using System.Runtime.InteropServices;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Threading;
using System.Text;
using System.Windows.Forms;
using Map=System.Collections.Generic.Dictionary<string,object>;

[assembly:System.Runtime.Versioning.TargetFramework(".NETFramework,Version=v4.7.2")]
[assembly:AssemblyTitle("晴山文件连接")]
[assembly:AssemblyDescription("晴山文件连接 for Windows")]
[assembly:AssemblyCompany("晴山")]
[assembly:AssemblyProduct("晴山文件连接")]
[assembly:AssemblyVersion("4.5.4.0")]
[assembly:AssemblyFileVersion("4.5.4.0")]
namespace Qingshan {
internal static class Program {
    [DllImport("user32.dll")]static extern bool SetProcessDPIAware();
    [STAThread] public static int Main(string[] args) {
        if(args.Length==2&&args[0]=="--bridge")return PipeBridge.Run(args[1]);
        if(args.Length!=0)return 1;
        if(Environment.OSVersion.Platform==PlatformID.Win32NT)SetProcessDPIAware();
        Application.EnableVisualStyles();Application.SetCompatibleTextRenderingDefault(false);
        bool owner;
        using(var instance=new Mutex(true,@"Local\QingshanWindowsUI33",out owner)) {
            if(!owner){MessageBox.Show("晴山已打开，请从任务栏切换到原窗口。","晴山文件连接");return 0;}
            try{Application.Run(new Dashboard());}finally{instance.ReleaseMutex();}
        }
        return 0;
    }
}
internal static class LocalOptions {
    static readonly byte[] Purpose=Encoding.UTF8.GetBytes("QingshanWindows/Tunnel/1");
    static string PathName{get{return Path.Combine(Connection.PrivateDir,"tunnel.dat");}}
    public static string[] Load(){
        if(!File.Exists(PathName))return null;
        if(new FileInfo(PathName).Length>24000)throw new InvalidDataException();
        byte[] clear=ProtectedData.Unprotect(File.ReadAllBytes(PathName),Purpose,DataProtectionScope.CurrentUser);
        try{
            var pair=Encoding.UTF8.GetString(clear).Split('\n');
            if(pair.Length!=2||!Connection.ValidId(pair[0]))throw new InvalidDataException();
            return pair;
        }finally{Array.Clear(clear,0,clear.Length);}
    }
    public static void Forget(){if(File.Exists(PathName))File.Delete(PathName);}
    public static void Save(string id,string key){
        Directory.CreateDirectory(Connection.PrivateDir);
        byte[] clear=Encoding.UTF8.GetBytes(id+"\n"+key);string tmp=PathName+"."+Guid.NewGuid().ToString("N");
        try{
            File.WriteAllBytes(tmp,ProtectedData.Protect(clear,Purpose,DataProtectionScope.CurrentUser));
            if(File.Exists(PathName))File.Replace(tmp,PathName,null);else File.Move(tmp,PathName);
        }finally{Array.Clear(clear,0,clear.Length);if(File.Exists(tmp))File.Delete(tmp);}
    }
}
internal class Surface:Form {
    internal static readonly Color dark=Color.FromArgb(22,56,54),sub=Color.FromArgb(72,99,97),
        soft=Color.FromArgb(233,243,240),teal=Color.FromArgb(18,105,91),rust=Color.FromArgb(161,57,35);
    static string Family{get{return Environment.OSVersion.Platform==PlatformID.Win32NT?"Microsoft YaHei UI":"Noto Sans CJK SC";}}
    protected Surface(string title,int w,int h) {
        SuspendLayout();Font=new Font(Family,9.5f);Text=title;
        StartPosition=FormStartPosition.CenterScreen;FormBorderStyle=FormBorderStyle.FixedSingle;
        try{Icon=Icon.ExtractAssociatedIcon(Application.ExecutablePath);}catch{}
        AutoScaleMode=AutoScaleMode.Dpi;AutoScaleDimensions=new SizeF(96,96);ClientSize=new Size(w,h);AutoScroll=true;
        BackColor=Color.White;ForeColor=dark;MaximizeBox=false;
    }
    protected void Finish(){
        ResumeLayout(true); // first scaling uses system DPI
        Shown+=(s,e)=>{
            var area=Screen.FromControl(this).WorkingArea;
            if(Height>area.Height||Width>area.Width) {
                AutoScrollMinSize=ClientSize;
                Size=new Size(Math.Min(area.Width,Width+22),Math.Min(area.Height,Height));
                CenterToScreen();
            }
        };
    }
    protected T Put<T>(T c,int x,int y,int w,int h) where T:Control {
        c.SetBounds(x,y,w,h);Controls.Add(c);return c;
    }
    protected Label L(string text,int x,int y,int w,int h,float size=9.5f,bool bold=false,Color? fg=null) {
        return Put(new Label{Text=text,AutoSize=false,UseMnemonic=false,TextAlign=ContentAlignment.MiddleLeft,ForeColor=fg??dark,Font=new Font(Family,size,bold?FontStyle.Bold:FontStyle.Regular)},x,y,w,h);
    }
    protected Button B(string title,int x,int y,int w,int h,Action act,Color? fill=null,Color? fg=null){
        var b=Put(new Button{FlatStyle=FlatStyle.Flat,Text=title,BackColor=fill??soft,ForeColor=fg??teal,Cursor=Cursors.Hand,UseVisualStyleBackColor=false},x,y,w,h);
        b.FlatAppearance.BorderSize=0;b.Click+=(s,e)=>act();return b;
    }
    protected void Line(int y,int w){Put(new Panel{BackColor=Color.FromArgb(218,230,227)},26,y,w-52,1);}
}
internal sealed class Approval:Surface {
    public string Decision="cancel";
    internal Approval(string name,Map data,Func<bool> active):base("晴山文件连接 · 仅本次授权",564,330){
        bool app=name=="win_uninstall";bool wizard=app&&Object.Equals(data["mode"],"wizard");
        bool other=!app&&name!="win_delete_permanently";
        string label=other?"同意本次操作":app?(wizard?"启动卸载向导":"打开系统设置"):"确认永久删除";
        string note=other?(string)data["note"]:app?(string)data["note"]:"不进入回收站或晴山恢复区。云同步目录中的删除可能同步到其他设备。";
        L(other?(string)data["label"]:app?"卸载应用":"永久删除",24,15,500,34,16,true,rust);
        L(other?"请核对本次操作目标":app?(string)data["label"]:String.Format("共 {0} 个文件、{1} 个文件夹，约 {2:N2} MB",data["files"],data["directories"],Convert.ToDouble(data["bytes"])/1e6),24,52,518,28,10,true);
        var list=Put(new TextBox{Multiline=true,ReadOnly=true,ScrollBars=ScrollBars.Vertical,BackColor=soft,ForeColor=dark,BorderStyle=BorderStyle.FixedSingle,Text=app?String.Join(Environment.NewLine,(string[])data["paths"]):(string)data["path"]},24,88,516,70);
        list.Select(0,0);
        L(note,24,166,517,58,9.5f,false,sub);
        var time=L("",24,263,180,34,9,false,sub);
        var cancel=B("取消",212,260,120,40,()=>Close());
        var confirm=B(label,344,260,196,40,()=>{if(active()){Decision="approved";DialogResult=DialogResult.OK;}Close();},rust,Color.White);
        CancelButton=cancel;AcceptButton=cancel;ActiveControl=cancel;confirm.Enabled=false;
        var watch=Stopwatch.StartNew();
        var timer=new System.Windows.Forms.Timer{Interval=250};timer.Tick+=(s,e)=>{
            int left=120-(int)watch.Elapsed.TotalSeconds;
            if(left<=0||!active()){Decision=left<=0?"timeout":"cancel";Close();return;}
            confirm.Enabled=left<=118;time.Text=left+" 秒后自动取消";
        };
        FormClosed+=(s,e)=>timer.Dispose();timer.Start();StartPosition=FormStartPosition.CenterParent;Finish();
    }
}
internal sealed partial class Dashboard:Surface {
    const int W=704;
    readonly TextBox tunnel,secret;
    readonly CheckBox remember,renew,reconnect;
    readonly RadioButton write,read;
    readonly Label state,description,latest,info;
    readonly ListBox listed;
    readonly Button primary,test,holdTask,endTask;
    readonly ProgressBar transfer;
    readonly Label transferText;
    string currentCopy;
    bool paused;
    readonly System.Windows.Forms.Timer monitor=new System.Windows.Forms.Timer{Interval=350};
    readonly List<Control> edits=new List<Control>();
    readonly Dictionary<string,string> paths=new Dictionary<string,string>();
    Connection connection;
    bool all,checking;
    int next=1;
    Release available;
    bool showingUpdates;
    async void AutoCheck(){
        if(!UpdateCenter.Automatic||Environment.OSVersion.Platform!=PlatformID.Win32NT)return;
        try{
            var found=await System.Threading.Tasks.Task.Run(()=>Release.Latest());
            if(!IsDisposed&&found!=null&&found.Newer&&!showingUpdates){
                available=found;updateButton.Text="更新 "+found.Version;
            }
        }catch{} // Network trouble should never stop sharing.
    }
    readonly Button updateButton;
    void Updates(){
        if(showingUpdates)return;
        showingUpdates=true;
        try{
            using(var page=new UpdateCenter(()=>connection==null&&!checking,available)){
                if(page.ShowDialog(this)==DialogResult.OK)Close();
                available=page.Selected;
                updateButton.Text=available!=null&&available.Newer?"更新 "+available.Version:"软件更新";
            }
        }finally{showingUpdates=false;}
    }
    RadioButton AccessChoice(string label,int x,int width){
        var option=Put(new RadioButton{Text=label,AccessibleName=label,Appearance=Appearance.Button,
            TextAlign=ContentAlignment.MiddleCenter,FlatStyle=FlatStyle.Flat,UseVisualStyleBackColor=false,
            Cursor=Cursors.Hand,BackColor=soft,ForeColor=dark,Font=new Font(Font.FontFamily,10,FontStyle.Bold)},x,84,width,38);
        option.FlatAppearance.BorderSize=0;
        option.FlatAppearance.CheckedBackColor=teal;
        option.CheckedChanged+=(sender,args)=>{
            option.BackColor=option.Checked?teal:soft;
            option.ForeColor=option.Checked?Color.White:dark;
            if(option.Checked&&description!=null&&connection==null)
                description.Text=option==write?"完全读写已选。可以编辑授权位置内的文件、源码和扩展清单。":"只读已选。需要修改文件时，请在连接前选择完全读写。";
        };
        return option;
    }
    internal Dashboard():base("晴山文件连接 4.5.4  ·  Windows",W,638){
        var image=Assembly.GetExecutingAssembly().GetManifestResourceStream("Mark.png");
        if(image!=null)Put(new PictureBox{SizeMode=PictureBoxSizeMode.Zoom,Image=Image.FromStream(image)},26,20,48,48);
        L("晴山文件连接",88,13,320,34,15,true);
        L("WINDOWS    /    4.5.4",90,45,302,21,8.5f,true,sub);
        updateButton=B("软件更新",382,25,128,32,Updates,Color.White,teal);
        state=L("未连接",522,25,155,32,10,true,teal);state.TextAlign=ContentAlignment.MiddleCenter;state.BackColor=soft;
        L("访问权限",26,85,92,36,11,true);
        read=AccessChoice("只读",121,102);
        write=AccessChoice("完全读写",229,134);
        read.Checked=true;
        reconnect=Put(new CheckBox{Text="断线自动重连",Checked=true},383,87,148,33);
        renew=Put(new CheckBox{Text="自动续期",AccessibleDescription="每 24 小时续期"},536,87,137,33);
        Line(130,W);
        L("01    OpenAI 隧道",26,137,245,32,11,true);
        B("新建隧道",469,137,98,30,()=>Open("https://platform.openai.com/settings/organization/tunnels"),Color.White);
        B("申请密钥",572,137,105,30,()=>Open("https://platform.openai.com/settings/organization/api-keys"),Color.White);
        L("Tunnel ID",27,178,110,27,9.5f,true);
        L("运行密钥",27,216,105,27,9.5f,true);
        tunnel=Put(new TextBox{MaxLength=48,AccessibleName="Windows 专用 Tunnel ID",BorderStyle=BorderStyle.FixedSingle},147,179,530,29);
        secret=Put(new TextBox{MaxLength=2048,AccessibleName="运行密钥",UseSystemPasswordChar=true,BorderStyle=BorderStyle.FixedSingle},147,217,530,29);
        remember=Put(new CheckBox{Text="在当前 Windows 账户中加密保存连接信息"},146,249,378,27);
        var forget=B("清除已存信息",544,247,133,30,Forget,Color.White,sub);
        L("请使用 Windows 专用隧道。密钥只在本机填写，不要发给聊天助手。",27,280,648,24,9,false,sub);
        Line(316,W);
        L("02    授权位置",26,327,195,34,11,true);
        var choose=B("选择文件夹",274,329,112,32,Pick);
        var drives=B("一键授权全部磁盘",396,329,164,32,AllDrives);
        var clear=B("清空列表",570,329,107,32,ClearPaths);
        listed=Put(new ListBox{BorderStyle=BorderStyle.FixedSingle,HorizontalScrollbar=true,IntegralHeight=false,ForeColor=dark,BackColor=Color.FromArgb(248,251,250)},27,372,650,76);
        info=L("",27,450,650,26,9,false,sub);
        L("完全读写包含源码和扩展清单。更改权限请先停止共享。自动续期每 24 小时生效。",27,475,650,26,9,false,sub);
        Line(507,W);
        description=L("当前只读。要编辑文件，请在窗口顶部选择「完全读写」。",26,514,652,29,9.3f,true);
        latest=L("本机自检无需密钥，不会联网。",26,544,652,24,8.8f,false,sub);
        centerButton=B("晴山管理中心",152,579,175,40,OpenCenter);
        B("连接说明",26,580,122,39,()=>Open(Path.Combine(AppDomain.CurrentDomain.BaseDirectory,"Guide.txt")),Color.White);
        test=B("本机自检",341,579,129,40,Check);
        primary=B("连接 OpenAI",483,579,194,40,Toggle,teal,Color.White);
        transferText=L("",26,514,652,29,9.3f,true,teal);
        transfer=Put(new ProgressBar{Minimum=0,Maximum=100,Style=ProgressBarStyle.Continuous},27,547,649,18);
        holdTask=B("暂停",222,579,112,40,()=>CopyCommand(paused?"resume":"pause"));
        endTask=B("取消复制",341,579,129,40,()=>CopyCommand("cancel"),Color.White,rust);
        UpdateTransfer(null);
        monitor.Tick+=(s,e)=>UpdateTransfer(connection==null?null:connection.CurrentCopy());
        Shown+=(s,e)=>{monitor.Start();AutoCheck();};
        FormClosed+=(s,e)=>monitor.Dispose();
        edits.AddRange(new Control[]{centerButton,tunnel,secret,remember,forget,choose,drives,clear,listed,read,write,reconnect,renew,test});
        FormClosing+=(s,e)=>{if(connection!=null)connection.Stop();};
        Shown+=(s,e)=>{
            try{var pair=LocalOptions.Load();if(pair!=null){tunnel.Text=pair[0];secret.Text=pair[1];remember.Checked=true;}}
            catch{description.Text="无法读取已存信息，请重新输入或清除。";}
        };
        Display();Finish();
    }
    internal void UpdateTransfer(Map view){
        bool show=view!=null;
        transferText.Visible=transfer.Visible=holdTask.Visible=endTask.Visible=show;
        test.Visible=latest.Visible=description.Visible=!show;
        centerButton.Visible=!show;
        if(!show){currentCopy=null;return;}
        currentCopy=(string)view["job_id"];
        bool stopping=Object.Equals(Json.Get(view,"cancel_requested"),true);
        paused=Object.Equals(Json.Get(view,"pause_requested"),true);
        string phase=(string)Json.Get(view,"phase");
        bool project=Object.Equals(Json.Get(view,"operation"),"project_build");
        endTask.Text=project?"取消构建":"取消复制";
        string state=stopping?"正在取消":paused?(Object.Equals(Json.Get(view,"state"),"paused")?"已暂停":"正在暂停"):project?"检查项目":phase=="verifying"?"回读核验":phase=="verified"?"副本已核验":"正在复制";
        transfer.Value=Convert.ToInt32(Json.Get(view,"percent"));
        transferText.Text=String.Format("{0}   {1}%     已处理 {2}/{3} 个文件     共 {4:N1} MiB",state,transfer.Value,
            Json.Get(view,"processed_files")??0,Json.Get(view,"total_files"),Convert.ToDouble(Json.Get(view,"total_bytes"))/1048576.0);
        holdTask.Text=paused?"继续":"暂停";
        holdTask.Enabled=endTask.Enabled=!stopping;
    }
    void CopyCommand(string op){
        var c=connection;var job=currentCopy;
        if(c==null||job==null)return;
        if(op=="cancel"&&MessageBox.Show(this,"取消当前任务？已完成的副本及原件会保留。","取消任务",MessageBoxButtons.OKCancel,MessageBoxIcon.Question,MessageBoxDefaultButton.Button2)!=DialogResult.OK)return;
        if(connection==c)c.CopyControl(job,op);
        UpdateTransfer(connection==null?null:connection.CurrentCopy());
    }
    void Open(string url){
        try{using(var p=Process.Start(new ProcessStartInfo(url){UseShellExecute=true})){}}
        catch{description.Text="系统未能打开此页面，请查看安装目录内的连接说明。";}
    }
    void Forget(){
        try{LocalOptions.Forget();tunnel.Clear();secret.Clear();remember.Checked=false;description.Text="已清除本机保存的隧道信息。";}
        catch{description.Text="清除失败，请检查本机设置目录权限。";}
    }
    void Display(){
        listed.Items.Clear();
        foreach(var pair in paths)listed.Items.Add("  "+pair.Key+"     "+pair.Value);
        info.Text=paths.Count==0?"未授权任何位置。可选择文件夹，或一次加入当前可用的本地磁盘。":
            (all?"已选择当前可用的本地磁盘":"已选择 "+paths.Count+" 个文件夹")+"。系统、隐藏、链接及受保护项目除外。";
    }
    void ClearPaths(){all=false;paths.Clear();next=1;Display();}
    void Pick(){
        using(var picker=new FolderBrowserDialog{Description="选择可通过这条隧道访问的文件夹",ShowNewFolderButton=true,RootFolder=Environment.SpecialFolder.Desktop}){
            if(picker.ShowDialog(this)!=DialogResult.OK)return;
            string path=picker.SelectedPath;
            if(!Files.AcceptRoot(path)){description.Text="无法授权此位置，请选择可访问的本地普通文件夹。";return;}
            if(all)ClearPaths();
            if(!paths.Values.Contains(path,StringComparer.OrdinalIgnoreCase)&&paths.Count<64)paths["位置"+next++]=path;
            Display();description.Text="已选择共享位置。连接前仍可修改。";
        }
    }
    void AllDrives(){
        var d=new Dictionary<string,string>();int skipped=0;
        try{foreach(var v in DriveInfo.GetDrives()) {
            try{if((v.DriveType!=DriveType.Fixed&&v.DriveType!=DriveType.Removable)||!v.IsReady)continue;
                if(Files.AcceptRoot(v.Name))d[v.Name.Substring(0,1)+"盘"]=v.Name;else ++skipped;
            }catch{++skipped;}
        }}catch{description.Text="无法列出磁盘，请改为选择文件夹。";return;}
        if(d.Count==0){description.Text="未找到可授权的磁盘，请选择文件夹。";return;}
        ClearPaths();foreach(var item in d)paths.Add(item.Key,item.Value);
        all=true;Display();
        description.Text="已加入 "+paths.Count+" 个磁盘"+(skipped>0?"，跳过 "+skipped+" 个不可用磁盘":"")+"。之后插入的新盘不会自动加入。";
    }
    void EnabledState(bool locked){
        foreach(var c in edits)c.Enabled=!locked;
        primary.Enabled=!checking;primary.Text=connection==null?"连接 OpenAI":"停止共享";
        primary.BackColor=connection==null?teal:rust;
    }
    void Post(Action action){
        try{if(IsHandleCreated&&!IsDisposed)BeginInvoke(action);}catch(InvalidOperationException){}
    }
    string Request(string name,Map plan,Func<bool> active){
        if(!active()||IsDisposed)return "cancel";
        try{return (string)Invoke(new Func<string>(()=>{
            if(!active())return "cancel";
            if(WindowState==FormWindowState.Minimized)WindowState=FormWindowState.Normal;
            Activate();
            using(var dialog=new Approval(name,plan,active)){dialog.ShowDialog(this);return dialog.Decision;}
        }));}catch{return "cancel";}
    }
    void Check(){
        checking=true;EnabledState(true);description.Text="正在校验官方组件和本地文件服务…";state.Text="自检中";
        var roots=new Dictionary<string,string>(paths);bool writable=write.Checked;
        ThreadPool.QueueUserWorkItem(_=>{
            string result="已通过",msg="",detail="";
            try{
                using(Connection.Verified(Connection.Architecture)){}
                detail="已核对官方客户端 0.0.23。";
                if(roots.Count>0)using(var f=new Files(roots,writable)){
                    foreach(string key in roots.Keys){f.Call("win_list",Json.Obj("path",key));}
                }
                detail+="已测试 "+roots.Count+" 个位置。";
                LocalCheck.RoundTrip();
                msg="本机自检通过，未联网。";
                detail+="独立样本读写正常。";
            }catch{result="未通过";msg="本机自检未通过。";detail+=detail==""?"官方组件缺失或校验失败，请重新安装。":detail.EndsWith("。")&&!detail.Contains("个位置")?"请检查授权位置和访问权限。":"请检查个人主目录能否创建测试文件。";}
            Post(()=>{checking=false;EnabledState(false);state.Text=result;description.Text=msg;latest.Text=detail;});
        });
    }
    void Toggle(){
        if(connection!=null){connection.Stop();primary.Enabled=false;description.Text="正在停止共享…";return;}
        if(paths.Count==0){description.Text="请先选择文件夹或授权本地磁盘。";return;}
        var id=tunnel.Text.Trim();var key=secret.Text.Trim();
        if(!Connection.ValidId(id)){description.Text="请填写 Windows 专用的完整 Tunnel ID，以 tunnel_ 开头。";tunnel.Focus();return;}
        if(key.Length<12||key.StartsWith("sk-admin-",StringComparison.OrdinalIgnoreCase)){description.Text="请填写 Tunnels 运行密钥，不要使用管理员密钥。";secret.Focus();return;}
        string prompt="即将向有权使用这条隧道的客户端开放"+(all?"下列本机磁盘":"以下文件夹")+"。\n\n"+
            String.Join("\n",paths.Values.Take(8))+(paths.Count>8?"\n另有 "+(paths.Count-8)+" 个位置，请先核对完整列表。":"")+
            "\n\n"+(write.Checked?"【完全读写】允许编辑授权位置内的普通文件、源码和扩展清单，覆盖时保留旧版。\n跨盘复制、永久删除"+(all?"、桌面及应用操作":"")+"将单独在本机确认。":"【只读】本次不能修改文件。")+
            "\n"+(reconnect.Checked?"断线时仅重连本次授权位置。":"断线后不重连。")+(renew.Checked?"窗口打开期间自动续期。":"最长 24 小时。")+"  隧道尾号 "+id.Substring(id.Length-6)+"\n\n请确认隧道只关联了可信工作区。现在连接吗？";
        if(MessageBox.Show(this,prompt,"确认本次共享",MessageBoxButtons.OKCancel,MessageBoxIcon.Warning,MessageBoxDefaultButton.Button2)!=DialogResult.OK)return;
        try{
            if(remember.Checked)LocalOptions.Save(id,key);else LocalOptions.Forget();
            string access=write.Checked?"读写":"只读";
            connection=new Connection(paths,write.Checked,all,renew.Checked,reconnect.Checked,
                (a,b)=>Post(()=>{state.Text=a=="已连接"?a+" · "+access:a;description.Text=b;}),
                a=>Post(()=>latest.Text=DateTime.Now.ToString("HH:mm:ss")+"    "+a),
                Request,end=>Post(()=>{connection=null;EnabledState(false);state.Text="未连接";description.Text=end;latest.Text=DateTime.Now.ToString("HH:mm:ss")+"    已停止共享。更改权限后可重新连接。";}));
            EnabledState(true);state.Text="连接中";description.Text="正在启动已校验的官方隧道客户端。";
            latest.Text=(write.Checked?"完全读写":"只读")+"    /    "+paths.Count+" 个位置    /    "+(renew.Checked?"自动续期":"24 小时");
            connection.Start(id,key);secret.Clear();
            if(remember.Checked)secret.Text=key;
        }catch(InvalidOperationException){Stopped("请检查隧道信息，确认已填写运行密钥。");}
        catch{Stopped("无法保存设置或启动服务，请核对本机权限。");}
    }
    void Stopped(string message){if(connection!=null)connection.Stop();connection=null;state.Text="未连接";description.Text=message;EnabledState(false);}
}
internal static class LocalCheck {
    internal static void RoundTrip(){
        var home=Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
        if(!Files.AcceptRoot(home))throw new IOException();
        string dir=Path.Combine(home,"QingshanTest"+Guid.NewGuid().ToString("N"));
        string leaf=Path.Combine(dir,"sample.txt");
        Directory.CreateDirectory(dir);
        try{
            using(var f=new Files(new Dictionary<string,string>{{"自检",dir}},true)){
                const string path="自检/sample.txt";string value="晴山连接测试 "+Guid.NewGuid().ToString("N");
                f.Call("win_write",Json.Obj("path",path,"expected_version","new","content",value));
                var result=f.Call("win_read",Json.Obj("path",path));
                if(!Object.Equals(result["content"],value))throw new IOException();
            }
        }finally{
            if(File.Exists(leaf))File.Delete(leaf);
            Directory.Delete(dir,false);
        }
    }
}
}
