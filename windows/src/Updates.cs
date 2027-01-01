// Local UI only. No MCP method accepts an update link, executable or version.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Net;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading.Tasks;
using System.Windows.Forms;
using Map=System.Collections.Generic.Dictionary<string,object>;

namespace Qingshan {
internal sealed class Release {
    internal const string Repo="Frankieli123/qingshan-computer";
    internal const string Project="https://github.com/"+Repo;
    const string Endpoint="https://api.github.com/repos/"+Repo+"/releases/latest";
    internal const int MaxFile=96*1024*1024;
    internal string Version,Name,Url,Digest;
    internal long Bytes;
    internal bool Newer {get{return new System.Version(Version)>new System.Version(Protocol.Version);}}
    internal static Release Parse(Map d){
        if(!Object.Equals(Json.Get(d,"draft"),false)||!Object.Equals(Json.Get(d,"prerelease"),false))throw new InvalidDataException();
        var tag=Json.Get(d,"tag_name") as string;
        if(tag==null||!Regex.IsMatch(tag,@"\Av(?:0|[1-9][0-9]{0,5})(?:\.(?:0|[1-9][0-9]{0,5})){2}\z"))throw new InvalidDataException();
        var version=tag.Substring(1);
        var name="Qingshan-Windows-"+version+"-Setup.exe";
        var assets=Json.Get(d,"assets") as object[];
        if(assets==null)throw new InvalidDataException();
        var asset=assets.OfType<Map>().Single(t=>Object.Equals(Json.Get(t,"name"),name));
        var url=Project+"/releases/download/"+tag+"/"+name;
        var digest=Json.Get(asset,"digest") as string;
        var size=Convert.ToInt64(Json.Get(asset,"size"));
        if(!Object.Equals(Json.Get(asset,"state"),"uploaded")||!Object.Equals(Json.Get(asset,"browser_download_url"),url)
            ||size<=0||size>MaxFile||digest==null||!Regex.IsMatch(digest,@"\Asha256:[a-f0-9]{64}\z"))throw new InvalidDataException();
        return new Release{Version=version,Name=name,Url=url,Digest=digest.Substring(7),Bytes=size};
    }
    internal static bool ValidAsset(Uri u){
        return u!=null&&u.IsAbsoluteUri&&u.Scheme=="https"&&u.IsDefaultPort&&u.UserInfo==""&&
            (u.Host=="release-assets.githubusercontent.com"||u.Host=="objects.githubusercontent.com");
    }
    // Follow the OS TLS policy, even on legacy .NET Framework installations.
    static Release(){ServicePointManager.SecurityProtocol=SecurityProtocolType.SystemDefault;}
    static HttpWebResponse Open(string url,bool binary){
        var current=new Uri(url);
        for(int i=0;i<4;i++){
            var r=(HttpWebRequest)WebRequest.Create(current);
            r.AllowAutoRedirect=false;r.Timeout=binary?20000:8500;r.ReadWriteTimeout=binary?30000:8500;
            r.CachePolicy=new System.Net.Cache.RequestCachePolicy(System.Net.Cache.RequestCacheLevel.NoCacheNoStore);
            r.UseDefaultCredentials=false;
            if(!binary)r.AutomaticDecompression=DecompressionMethods.GZip|DecompressionMethods.Deflate;
            r.UserAgent="Qingshan-Updates/"+Protocol.Version;
            r.Accept=binary?"application/octet-stream":url==Endpoint?"application/vnd.github+json":"*/*";
            var res=(HttpWebResponse)r.GetResponse();
            if(res.StatusCode==HttpStatusCode.OK)return res;
            using(res){
                if(!binary||!url.StartsWith(Project+"/releases/download/",StringComparison.Ordinal)||!new[]{301,302,303,307,308}.Contains((int)res.StatusCode))throw new InvalidDataException();
                current=new Uri(current,res.Headers["Location"]);
                if(!ValidAsset(current))throw new InvalidDataException();
            }
        }
        throw new InvalidDataException();
    }
    internal const string Pages="https://frankieli123.github.io/qingshan-computer/";
    internal const string Mirror="https://raw.githubusercontent.com/"+Repo+"/updates/";
    internal string Alternate {get{return Mirror+"v"+Version+"/"+Name;}}
    internal string Channel="GitHub";
    internal sealed class UpdateIssue:Exception {internal UpdateIssue(string reason):base(reason){}}
    internal static string Reason(Exception e){
        var web=e as WebException;
        if(web!=null){
            using(var reply=web.Response as HttpWebResponse){
                if(reply!=null){
                    int code=(int)reply.StatusCode;
                    return (code==403?"访问受限 ":code==429?"请求过多 ":code==404?"地址不存在 ":"")+"HTTP "+code;
                }
            }
            if(web.Status==WebExceptionStatus.Timeout)return "连接超时";
            if(web.Status==WebExceptionStatus.NameResolutionFailure)return "域名解析失败";
            if(web.Status==WebExceptionStatus.SecureChannelFailure)return "TLS 连接失败";
            if(web.Status==WebExceptionStatus.ProxyNameResolutionFailure)return "代理地址解析失败";
            if(web.Status==WebExceptionStatus.ConnectFailure)return "无法连接服务器";
            if(web.Status==WebExceptionStatus.TrustFailure)return "证书验证失败";
            return "网络连接失败";
        }
        if(e is UpdateIssue)return e.Message;
        if(e is UnauthorizedAccessException)return "无法读写本机临时文件";
        if(e is IOException)return "文件读写失败";
        return "返回格式或校验信息无效";
    }
    static Release ReadSource(string url){
        using(var res=Open(url,false))using(var s=res.GetResponseStream())using(var buf=new MemoryStream()){
            var bytes=new byte[16384];int n;
            while((n=s.Read(bytes,0,bytes.Length))>0){
                if(buf.Length+n>1024*1024)throw new InvalidDataException();
                buf.Write(bytes,0,n);
            }
            return Parse(Json.Parse(Encoding.UTF8.GetString(buf.ToArray())));
        }
    }
    static bool Temporary(WebException e){
        var response=e.Response as HttpWebResponse;
        if(response!=null){
            int code=(int)response.StatusCode;
            return code==408||code==502||code==503||code==504;
        }
        return e.Status==WebExceptionStatus.Timeout||e.Status==WebExceptionStatus.ConnectFailure||
            e.Status==WebExceptionStatus.ConnectionClosed||e.Status==WebExceptionStatus.ReceiveFailure||
            e.Status==WebExceptionStatus.KeepAliveFailure||e.Status==WebExceptionStatus.SendFailure;
    }
    internal static Release Lookup(Func<string,Release> get){
        string[] locations={Endpoint,Pages+"latest.json",Mirror+"latest.json"};
        string[] labels={"GitHub","更新中心","备用清单"};
        var found=new Release[locations.Length];
        var errors=new string[locations.Length];
        var retry=new bool[locations.Length];
        Action<int> query=i=>{
            try{found[i]=get(locations[i]);errors[i]=null;}
            catch(Exception e){
                retry[i]=e is WebException&&Temporary((WebException)e);
                errors[i]=labels[i]+" "+Reason(e);
            }
        };
        Parallel.For(0,locations.Length,query);
        if(found.All(f=>f==null)&&retry.Any(r=>r)){
            System.Threading.Thread.Sleep(600);
            Parallel.For(0,locations.Length,i=>{if(retry[i])query(i);});
        }
        var known=new Dictionary<string,Release>();
        Release best=null;
        for(int i=0;i<locations.Length;i++){
            var now=found[i];if(now==null)continue;
            Release prior;
            if(known.TryGetValue(now.Version,out prior)&&(prior.Digest!=now.Digest||prior.Bytes!=now.Bytes))
                throw new UpdateIssue("同一版本的校验信息不一致，已停止更新。");
            known[now.Version]=now;
            if(best==null||new System.Version(now.Version)>new System.Version(best.Version)){
                now.Channel=labels[i]+(i==0?"":"（"+(errors[0]??"GitHub 版本较旧")+"）");
                best=now;
            }
        }
        if(best==null)throw new UpdateIssue(String.Join("；",errors));
        return best;
    }
    internal static Release Latest(){return Lookup(ReadSource);}
    internal string WithBackup(Func<string,string> receive){
        string reason;
        try{return receive(Url);}
        catch(WebException e){reason=Reason(e);}
        try{return receive(Alternate);}
        catch(WebException e){throw new UpdateIssue("下载失败。GitHub "+reason+"；备用下载 "+Reason(e));}
    }
    internal void Verify(Stream stream){
        if(!Newer||stream.Length!=Bytes)throw new InvalidDataException();
        stream.Position=0;
        using(var sha=SHA256.Create()){
            if(BitConverter.ToString(sha.ComputeHash(stream)).Replace("-","").ToLowerInvariant()!=Digest)throw new InvalidDataException();
        }
    }
    internal string FileName;
    [System.Runtime.InteropServices.DllImport("kernel32.dll",CharSet=System.Runtime.InteropServices.CharSet.Unicode,SetLastError=true)]
    static extern Microsoft.Win32.SafeHandles.SafeFileHandle CreateFile(string path,uint access,uint share,IntPtr sec,uint creation,uint flags,IntPtr template);
    static void MarkInternet(string file,string url){
        using(var handle=CreateFile(file+":Zone.Identifier",0x40000000,0,IntPtr.Zero,2,0,IntPtr.Zero)){
            if(handle.IsInvalid)throw new IOException();
            using(var stream=new FileStream(handle,FileAccess.Write)){
                var data=Encoding.ASCII.GetBytes("[ZoneTransfer]\\r\\nZoneId=3\\r\\nHostUrl="+url+"\\r\\n");
                stream.Write(data,0,data.Length);stream.Flush(true);
            }
        }
    }
    internal string Download(Action<int> progress){
        if(!Newer)throw new InvalidDataException();
        return WithBackup(address=>Receive(address,progress));
    }
    string Receive(string address,Action<int> progress){
        var dir=Path.Combine(Path.GetTempPath(),"QingshanUpdate-"+Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(dir);
        var file=Path.Combine(dir,Name);
        try{
            using(var res=Open(address,true))using(var source=res.GetResponseStream())
            using(var target=new FileStream(file,FileMode.CreateNew,FileAccess.ReadWrite,FileShare.None)){
                if(res.ContentLength>0&&res.ContentLength!=Bytes)throw new InvalidDataException();
                var data=new byte[65536];int n,last=-1;
                while((n=source.Read(data,0,data.Length))>0){
                    if(target.Position+n>Bytes)throw new InvalidDataException();
                    target.Write(data,0,n);
                    int pc=(int)(target.Position*100/Bytes);if(pc!=last){progress(pc);last=pc;}
                }
                target.Flush(true);Verify(target);
            }
            // Preserve Windows Internet zone and the system's application checks.
            MarkInternet(file,address);
            return file;
        }catch{try{File.Delete(file);Directory.Delete(dir);}catch{}throw;}
    }
}
internal sealed class UpdateCenter:Surface {
    readonly Label current,detail;
    readonly Button action;
    readonly ProgressBar progress;
    readonly Func<bool> ready;
    Release release;
    internal Release Selected {get{return release;}}
    string package {get{return release==null?null:release.FileName;}set{if(release!=null)release.FileName=value;}}
    bool busy;
    internal static string Preference {get{return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"QingshanUpdates","check-on-start");}}
    internal static bool Automatic {get{return File.Exists(Preference);}}
    internal UpdateCenter(Func<bool> ready,Release available):base("晴山文件连接 · 软件更新",550,352){
        this.ready=ready;release=available;
        L("软件更新",26,20,290,34,17,true);
        L("Windows    /    "+Protocol.Version,315,24,208,28,10,true,teal).TextAlign=ContentAlignment.MiddleRight;
        Line(68,550);
        current=L("检查正式版本",26,83,490,31,12,true);
        detail=L("只查询公开发布信息。不会上传隧道配置或文件。",26,116,496,58,9.5f,false,sub);
        progress=Put(new ProgressBar(),26,180,496,9);progress.Visible=false;
        var auto=Put(new CheckBox{Text="每次启动时自动检查更新",Checked=Automatic},26,196,485,33);
        auto.Click+=(s,e)=>{
            try{
                if(auto.Checked){Directory.CreateDirectory(Path.GetDirectoryName(Preference));File.WriteAllText(Preference,"1");}
                else File.Delete(Preference);
            }catch{auto.Checked=Automatic;detail.Text="无法保存检查偏好。";}
        };
        L("更新只在本机确认后启动。系统可能需要再次确认安装。",26,229,503,33,9,false,sub);
        B("更新中心",26,282,112,42,()=>{try{Process.Start(new ProcessStartInfo(Release.Pages){UseShellExecute=true});}catch{detail.Text="无法启动浏览器。";}});
        var close=B("关闭",260,282,96,42,()=>Close());
        action=B("检查更新",368,282,154,42,()=>Run(),teal,Color.White);
        CancelButton=close;StartPosition=FormStartPosition.CenterParent;
        FormClosing+=(s,e)=>{if(busy&&e.CloseReason==CloseReason.UserClosing)e.Cancel=true;};
        Finish();if(available!=null)ShowVersion();
    }
    void ShowVersion(){
        current.Text=release.Newer?"可以升级到 "+release.Version:"未发现更高版本";
        detail.Text=release.Newer?String.Format(release.Channel+"  ·  {0:N1} MiB\n下载后将按 GitHub 记录核对大小与 SHA-256。",release.Bytes/1048576.0):release.Channel+" 显示 "+release.Version+"，不会降级。";
        if(package!=null){current.Text="更新已下载";detail.Text="点击安装会再次核对文件。";action.Text="退出并安装";return;}
        action.Text=release.Newer?"下载并校验":"重新检查";
    }
    async void Run(){
        if(busy)return;
        busy=true;action.Enabled=false;
        try{
            if(release==null||!release.Newer){
                current.Text="正在检查更新…";detail.Text="正在核对 GitHub 和更新中心的正式版信息。";
                release=await Task.Run(()=>Release.Latest());
                if(release==null){current.Text="暂未找到正式发布";detail.Text="稍后可再次检查，当前客户端不受影响。";return;}
                ShowVersion();return;
            }
            if(package==null){
                current.Text="正在下载 "+release.Version;progress.Visible=true;
                var meter=new Progress<int>(p=>{if(!IsDisposed)progress.Value=p;});
                package=await Task.Run(()=>release.Download(p=>((IProgress<int>)meter).Report(p)));
                current.Text="更新已下载，校验通过";detail.Text="请先停止共享并保存工作，然后选择安装。";
                action.Text="退出并安装";return;
            }
            if(!ready()){detail.Text="请先关闭此页，停止共享和自检后再打开更新页。";return;}
            if(MessageBox.Show(this,"将退出晴山文件连接并启动 "+release.Version+" 安装向导。此版本没有发布者签名。是否继续？","安装更新",
                MessageBoxButtons.OKCancel,MessageBoxIcon.Question,MessageBoxDefaultButton.Button2)!=DialogResult.OK)return;
            using(var source=new FileStream(package,FileMode.Open,FileAccess.Read,FileShare.Read)){
                release.Verify(source);
                using(var p=Process.Start(new ProcessStartInfo(package){UseShellExecute=true,WorkingDirectory=Path.GetDirectoryName(package)})){}
            }
            busy=false;DialogResult=DialogResult.OK;Close();
        }catch(Exception e){
            bool lookup=release==null||!release.Newer;
            current.Text=lookup?"版本查询失败":package==null?"下载安装包失败":"安装器未启动";
            detail.Text=lookup?Release.Reason(e)+"。\n可切换网络重试，或从聊天取得离线安装包。":
                (e is InvalidDataException?"大小或 SHA-256 校验失败，已停止。":Release.Reason(e))+" 可打开更新中心核对。";
            package=null;release=null;action.Text="重新检查";
        }finally{busy=false;if(!IsDisposed){action.Enabled=true;progress.Visible=false;}}
    }
}
}
