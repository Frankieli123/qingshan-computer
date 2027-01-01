// Optional foreground client for a user-selected Qingshan management center.
// Directly calls the existing file service. No listener, subprocess or desktop commands.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Drawing;
using System.Linq;
using System.Net;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Windows.Forms;
using Map=System.Collections.Generic.Dictionary<string,object>;

namespace Qingshan {
internal sealed partial class Dashboard {
    Button centerButton;
    void OpenCenter(){
        if(checking||connection!=null)return;
        using(var dialog=new CenterDialog(paths,write.Checked,reconnect.Checked,renew.Checked)){
            if(dialog.ShowDialog(this)!=DialogResult.OK)return;
            try{
                connection=new Connection(paths,write.Checked,all,renew.Checked,reconnect.Checked,
                    (title,note)=>Post(()=>{state.Text=title;description.Text=note;}),
                    note=>Post(()=>latest.Text=DateTime.Now.ToString("HH:mm:ss")+"    "+note),
                    Request,end=>Post(()=>{connection=null;EnabledState(false);state.Text="未连接";
                        description.Text=end;latest.Text="晴山管理中心已停止共享。";}));
                EnabledState(true);state.Text="连接中";description.Text="正在核对晴山管理中心及本次授权位置…";
                latest.Text="管理中心   /   "+paths.Count+" 个位置   /   "+(renew.Checked?"自动续期":"24 小时");
                connection.StartCenter(dialog.Origin,dialog.PairCode);
            }catch{Stopped("启动失败。请核对管理中心及授权位置。");}
        }
    }
}

internal sealed class CenterDialog:Surface {
    internal string Origin,PairCode;
    readonly TextBox address,code;
    readonly Label note;
    readonly Button confirm,forget,cancel;
    readonly bool hasRoots;
    bool binding,working;
    protected override void OnPaintBackground(PaintEventArgs e) {
        base.OnPaintBackground(e);
        var g=e.Graphics;var save=g.Save();float ratio=ClientSize.Width/630f;
        if(ratio<=0)return;
        g.TranslateTransform(AutoScrollPosition.X,AutoScrollPosition.Y);
        g.ScaleTransform(ratio,ratio);
        g.SmoothingMode=System.Drawing.Drawing2D.SmoothingMode.AntiAlias;
        Pine.Landscape(g,630,96);
        Pine.Box(g,25,260,580,88,Pine.Paper,9);
        g.Restore(save);
    }
    internal CenterDialog(Dictionary<string,string> roots,bool writable,bool retry,bool automatic)
        :base("晴山管理中心 · Windows",630,532){
        DoubleBuffered=true;StartPosition=FormStartPosition.CenterParent;
        hasRoots=roots.Count!=0;
        var title=L("连接管理中心",24,15,219,40,16,true,Color.White);
        title.BackColor=Color.Transparent;
        var tag=L("WINDOWS   /   设备绑定",26,55,195,24,9,false,Pine.Pale);
        tag.BackColor=Color.Transparent;
        L("管理地址",25,114,110,30,10,true);
        address=Put(new TextBox{AccessibleName="管理中心 HTTPS 地址",MaxLength=512,BorderStyle=BorderStyle.FixedSingle},146,116,458,30);
        L("一次性绑定码",25,157,118,30,10,true);
        code=Put(new TextBox{AccessibleName="一次性绑定码",UseSystemPasswordChar=true,MaxLength=24,BorderStyle=BorderStyle.FixedSingle},146,159,458,30);
        L("填写可信的 HTTPS 地址。绑定由当前 Windows 账户加密保存。",25,193,580,25,9,false,sub);
        L("本次共享",25,225,111,30,11,true);
        L(writable?"申请读写   ·   以管理页与本机共同允许的范围为准":"只读   ·   仅查看所选位置",146,225,458,30,9.4f,true,writable?rust:teal);
        var list=Put(new ListBox{HorizontalScrollbar=true,IntegralHeight=false,BackColor=Pine.Paper,BorderStyle=BorderStyle.None,AccessibleName="核对共享目录"},36,269,555,68);
        foreach(var kv in roots)list.Items.Add(kv.Key+"    "+kv.Value);
        L((retry?"断线自动重连":"断线停止")+"    /    "+(automatic?"自动续期":"最多 24 小时")+"    /    关闭程序后停止共享",25,355,580,30,9,false,sub);
        note=L("",25,390,580,54,9.5f,false,sub);
        forget=B("解除绑定",25,464,128,42,Forget,Color.White,rust);
        cancel=B("取消",280,464,115,42,()=>Close());
        confirm=B("绑定并共享",410,464,194,42,Connect,teal,Color.White);
        CancelButton=cancel;AcceptButton=cancel;
        FormClosing+=(s,e)=>{if(working)e.Cancel=true;};
        LoadBinding();Finish();
    }
    void LoadBinding(){
        binding=CenterSlot.Exists;
        address.ReadOnly=binding;code.Enabled=!binding;forget.Enabled=forget.Visible=binding;confirm.Enabled=hasRoots;
        confirm.Text=binding?"连接并共享":"绑定并共享";address.Clear();code.Clear();
        note.Text=hasRoots?(binding?"绑定已保存。连接前请核对管理地址、授权范围和读写选项。":"请在管理中心创建 Windows 绑定码，再核对上方的授权范围。"):"请先返回主窗口选择共享位置，再连接管理中心。";
        if(binding)try{address.Text=CenterSlot.Load().Origin;}
        catch{confirm.Enabled=false;note.Text="无法读取当前绑定。请在原管理网页撤销，再解除本机绑定。";}
    }
    void Connect(){
        if(!hasRoots||working)return;
        try{
            Origin=CenterSlot.Normalize(address.Text.Trim());
            PairCode=binding?null:code.Text.Trim().ToUpperInvariant();
            if(!binding&&!Regex.IsMatch(PairCode,@"\A[0-9A-F]{24}\z")){
                note.Text="请填写管理中心签发的 24 位绑定码。";return;
            }
        }catch{note.Text="请填写 HTTPS 地址，仅含主机和可选端口，不带路径、参数或账号。";return;}
        if(MessageBox.Show(this,"允许 "+Origin+" 访问本次选定的位置吗？请确认仅可信人员有权操作此管理中心。",
            "核对管理中心",MessageBoxButtons.OKCancel,MessageBoxIcon.Warning,MessageBoxDefaultButton.Button2)!=DialogResult.OK)return;
        code.Clear();DialogResult=DialogResult.OK;Close();
    }
    async void Forget(){
        if(!binding||working)return;
        if(MessageBox.Show(this,"将通知管理中心撤销绑定，并清除此账户的本机绑定。恢复时需重新配对。",
            "解除绑定",MessageBoxButtons.OKCancel,MessageBoxIcon.Question,MessageBoxDefaultButton.Button2)!=DialogResult.OK)return;
        working=true;forget.Enabled=confirm.Enabled=cancel.Enabled=false;note.Text="正在通知管理中心…";
        try{
            bool ok=await System.Threading.Tasks.Task.Run(()=>CenterSlot.Forget());
            LoadBinding();note.Text=ok?"已解除绑定。":"已移除本机绑定。管理中心未确认，请在原管理网页手动撤销。";
        }catch{LoadBinding();note.Text="清除本机记录失败。请在管理网页撤销并检查本机目录权限。";}
        finally{working=false;cancel.Enabled=true;}
    }
}

internal sealed class CenterSlot {
    static readonly byte[] Purpose=Encoding.UTF8.GetBytes("QingshanWindows/Center/1");
    static string FileName{get{return Path.Combine(Connection.PrivateDir,"center.dat");}}
    internal static bool Exists{get{return File.Exists(FileName);}}
    internal readonly string Origin,Binding;
    internal static string Normalize(string input){
        Uri uri;
        if(String.IsNullOrEmpty(input)||input.Length>512||
           !Regex.IsMatch(input,@"\Ahttps://(?:[a-zA-Z0-9.-]+|\[[0-9a-fA-F:]+\])(?::[0-9]{1,5})?/?\z",RegexOptions.IgnoreCase|RegexOptions.CultureInvariant)||
           !Uri.TryCreate(input,UriKind.Absolute,out uri)||uri.Scheme!="https"||uri.Port<1||
           uri.AbsolutePath!="/"||uri.HostNameType==UriHostNameType.Unknown||uri.UserInfo!=""||uri.Query!=""||uri.Fragment!="")
            throw new InvalidDataException();
        return uri.GetLeftPart(UriPartial.Authority);
    }
    internal static string Checked(string value){
        if(value==null||!Regex.IsMatch(value,@"\A[A-Za-z0-9_-]{43}\z"))throw new InvalidDataException();
        return value;
    }
    internal CenterSlot(string origin,string binding){Origin=Normalize(origin);Binding=Checked(binding);}
    internal static CenterSlot Load(){
        if(!Exists||new FileInfo(FileName).Length>16384)throw new InvalidDataException();
        byte[] plain=ProtectedData.Unprotect(File.ReadAllBytes(FileName),Purpose,DataProtectionScope.CurrentUser);
        try{
            var pieces=Encoding.UTF8.GetString(plain).Split('\n');
            if(pieces.Length!=2)throw new InvalidDataException();
            return new CenterSlot(pieces[0],pieces[1]);
        }finally{Array.Clear(plain,0,plain.Length);}
    }
    internal void Save(){
        Directory.CreateDirectory(Connection.PrivateDir);
        byte[] plain=Encoding.UTF8.GetBytes(Origin+"\n"+Binding);
        string temp=FileName+"."+Guid.NewGuid().ToString("N")+".tmp";
        try{
            File.WriteAllBytes(temp,ProtectedData.Protect(plain,Purpose,DataProtectionScope.CurrentUser));
            File.Move(temp,FileName);
        }finally{Array.Clear(plain,0,plain.Length);if(File.Exists(temp))File.Delete(temp);}
    }
    internal static bool Forget(){
        bool ok=false;
        try{
            var slot=Load();
            CenterWire.Post(slot.Origin,slot.Binding,Json.Obj("op","forget"),5000);ok=true;
        }catch{}
        File.Delete(FileName);return ok;
    }
}

internal sealed class CenterOffline:Exception {}
internal sealed class CenterDenied:Exception {}
internal static class CenterWire {
    internal static Map Post(string origin,string bearer,Map obj,int timeout=15000){
        string op=(string)obj["op"];
        byte[] body=Encoding.UTF8.GetBytes(Json.Str(obj));
        if(body.Length>390000){
            if(op!="reply")throw new InvalidDataException();
            body=Encoding.UTF8.GetBytes(Json.Str(Json.Obj("op",op,"id",obj["id"],"result",
                Json.Obj("ok",false,"error","结果过大，请缩小范围。修改结果请先核实，勿直接重试。"))));
        }
        var req=(HttpWebRequest)WebRequest.Create(CenterSlot.Normalize(origin)+"/device");
        req.Method="POST";req.KeepAlive=false;req.AllowAutoRedirect=false;
        req.ContentType="application/json";req.Timeout=req.ReadWriteTimeout=timeout;
        req.AllowWriteStreamBuffering=false;req.ContentLength=body.Length;
        if(bearer!=null)req.Headers[HttpRequestHeader.Authorization]="Bearer "+CenterSlot.Checked(bearer);
        try{
            using(var stream=req.GetRequestStream())stream.Write(body,0,body.Length);
            using(var res=(HttpWebResponse)req.GetResponse()){
                if(res.StatusCode!=HttpStatusCode.OK||res.ContentLength>500000)throw new InvalidDataException();
                using(var source=res.GetResponseStream())
                using(var buffer=new MemoryStream()){
                    byte[] chunk=new byte[8192];int size;
                    while((size=source.Read(chunk,0,chunk.Length))>0){
                        if(buffer.Length+size>500000)throw new InvalidDataException();
                        buffer.Write(chunk,0,size);
                    }
                    var reply=Json.Parse(new UTF8Encoding(false,true).GetString(buffer.ToArray()));
                    if(!Object.Equals(Json.Get(reply,"ok"),true))throw new InvalidDataException();
                    return reply;
                }
            }
        }catch(WebException ex){
            using(var resp=ex.Response as HttpWebResponse){
                if(resp!=null){
                    int status=(int)resp.StatusCode;
                    if(status==401)throw new CenterDenied();
                    if(status>=500||status==429||status==408)throw new CenterOffline();
                }else if(ex.Status==WebExceptionStatus.ConnectionClosed||
                         ex.Status==WebExceptionStatus.ConnectFailure||
                         ex.Status==WebExceptionStatus.NameResolutionFailure||
                         ex.Status==WebExceptionStatus.Timeout||
                         ex.Status==WebExceptionStatus.ReceiveFailure||
                         ex.Status==WebExceptionStatus.SendFailure)throw new CenterOffline();
                throw new InvalidDataException();
            }
        }finally{Array.Clear(body,0,body.Length);}
    }
    internal static Map Dispatch(Protocol service,string action,Map arguments,bool writable){
        switch(action){
            case "list": case "read": break;
            case "write": case "move": case "mkdir": case "delete": case "restore":
                if(!writable)return Json.Obj("ok",false,"error","此次共享为只读。");
                break;
            default:return Json.Obj("ok",false,"error","不支持此操作。");
        }
        try{return service.Invoke("win_"+action,arguments);}
        catch(InvalidOperationException e){return Json.Obj("ok",false,"error",e.Message);}
        catch{return Json.Obj("ok",false,"error","操作未完成。请核对版本及本机权限。");}
    }
}

internal sealed partial class Connection {
    internal void StartCenter(string origin,string pairCode){
        string address=CenterSlot.Normalize(origin);
        new Thread(()=>RunCenter(address,pairCode)){IsBackground=true,Name="Qingshan file center"}.Start();
    }
    CenterSlot PrepareBinding(string origin,string code){
        if(code==null){
            var cached=CenterSlot.Load();
            if(cached.Origin!=origin)throw new InvalidDataException();
            return cached;
        }
        if(CenterSlot.Exists||!Regex.IsMatch(code,@"\A[0-9A-F]{24}\z"))throw new InvalidDataException();
        var reply=CenterWire.Post(origin,null,Json.Obj("op","bind","platform","windows","code",code));
        var slot=new CenterSlot(origin,Json.Get(reply,"binding") as string);
        try{slot.Save();}
        catch{
            try{CenterWire.Post(origin,slot.Binding,Json.Obj("op","forget"),4000);}catch{}
            throw;
        }
        return slot;
    }
    void RunCenter(string origin,string code){
        string message="管理中心连接已结束。",token=null;
        bool active=false,writeAllowed=false;
        var jobs=new HashSet<string>(StringComparer.Ordinal);
        var timer=Stopwatch.StartNew();
        double expires=0,renewAt=0;
        int attempts=0,unauthorized=0;
        try{
            using(var service=new Protocol(roots,write,full,automatic,()=>active&&Live()&&timer.Elapsed.TotalSeconds<expires,ask,log)){
                snapshot=service.RootSnapshot();
                if(!Live())return;
                var slot=PrepareBinding(origin,code);code=null;
                currentService=service;
                while(Live()){
                    try{
                        if(token==null||timer.Elapsed.TotalSeconds>=renewAt){
                            active=false;
                            var started=timer.Elapsed.TotalSeconds;
                            var response=CenterWire.Post(origin,slot.Binding,Json.Obj("op","resume"));
                            token=CenterSlot.Checked(Json.Get(response,"token") as string);
                            int lifetime=Convert.ToInt32(response["expires_in"]);
                            if(lifetime<60||lifetime>900)throw new InvalidDataException();
                            renewAt=started+lifetime*0.8;expires=started+lifetime;
                            writeAllowed=write&&Object.Equals(Json.Get(response,"writable"),true);
                            if(!Live())break;
                            if(!service.SameRoots(snapshot)){message=PositionsChanged;break;}
                            report(writeAllowed?"已连接 · 读写":"已连接 · 只读","晴山管理中心   /   "+origin+"   /   "+roots.Count+" 个位置");
                        }
                        Map poll;
                        var sent=timer.Elapsed.TotalSeconds;
                        try{poll=CenterWire.Post(origin,token,Json.Obj("op","poll"));}
                        catch(CenterDenied){
                            if(++unauthorized>1)throw;
                            token=null;continue;
                        }
                        attempts=unauthorized=0;
                        if(!Live()||timer.Elapsed.TotalSeconds>=expires)break;
                        if(!service.SameRoots(snapshot)){message=PositionsChanged;break;}
                        if(automatic&&lease.Elapsed.TotalHours>=24){lease.Restart();log("共享授权已续期 24 小时。");}
                        if(!poll.ContainsKey("job"))throw new InvalidDataException();
                        if(poll["job"]==null){if(closed.WaitOne(4000))break;continue;}
                        var work=poll["job"] as Map;
                        string id=Json.Get(work,"id") as string;
                        string op=Json.Get(work,"action") as string;
                        var args=Json.Get(work,"args") as Map;
                        double ttl=Convert.ToDouble(Json.Get(work,"ttl"));
                        if(id==null||!Regex.IsMatch(id,@"\A[0-9a-f]{32}\z")||args==null||
                           Double.IsNaN(ttl)||Double.IsInfinity(ttl)||ttl<=0)throw new InvalidDataException();
                        Map result;
                        if(sent+ttl<=timer.Elapsed.TotalSeconds||!jobs.Add(id)){
                            result=Json.Obj("ok",false,"error","任务已过期或已处理，请核对结果。");
                        }else{
                            if(jobs.Count>50000){message="本次会话已达任务上限，请手动重新连接。";break;}
                            active=true;
                            try{result=CenterWire.Dispatch(service,op,args,writeAllowed);}
                            finally{active=false;}
                            log(Object.Equals(Json.Get(result,"ok"),true)?"管理中心文件操作完成。":"管理中心文件操作未完成。");
                        }
                        if(!Live())break;
                        // A missing acknowledgement must never cause local replay.
                        try{CenterWire.Post(origin,token,Json.Obj("op","reply","id",id,"result",result));}
                        catch(CenterDenied){token=null;log("回执未确认，请先核对文件结果。");}
                        catch(CenterOffline){log("回执未确认，请先核对文件结果。");throw;}
                    }catch(CenterOffline){
                        active=false;
                        if(!reconnect||attempts>=6){message="连接中断，请在管理中心核对状态后重连。";break;}
                        int delay=LinkHealth.Delay(attempts++);
                        report("正在重连","已暂停文件操作，"+delay+" 秒后重试。可随时停止共享。");
                        if(closed.WaitOne(1000*delay))break;
                        renewAt=0;
                    }
                }
            }
        }catch(CenterDenied){message="管理中心拒绝授权，请核对绑定或绑定码。";}
        catch(CenterOffline){message="无法确认配对结果。请先在管理中心核对设备，再重试。";}
        catch{message="管理中心连接失败，请核对 HTTPS 证书、绑定码、授权位置及本机设置。";}
        finally{
            active=false;currentService=null;
            if(token!=null)try{CenterWire.Post(origin,token,Json.Obj("op","pause"),3000);}catch{}
            if(revoked)message="管理中心共享已停止。";else if(!Live())message=Expired;
            revoked=true;done(message);
        }
    }
}
}
