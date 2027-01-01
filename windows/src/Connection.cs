using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.IO.Pipes;
using System.Net;
using System.Runtime.InteropServices;
using System.Security.AccessControl;
using System.Security.Cryptography;
using System.Security.Principal;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using Microsoft.Win32.SafeHandles;
using Map=System.Collections.Generic.Dictionary<string,object>;

namespace Qingshan {
internal static class PipeBridge {
    // Only the fixed stdio adapter runs in the child. File permissions and
    // user confirmation live exclusively in the visible foreground app.
    internal static int Run(string name) {
        if(!Regex.IsMatch(name,@"\AQSWin[0-9a-f]{32}\z"))return 1;
        Environment.SetEnvironmentVariable("CONTROL_PLANE_API_KEY",null);
        try {
            using(var client=new NamedPipeClientStream(".",name,PipeDirection.InOut,PipeOptions.None,TokenImpersonationLevel.Identification)){
                client.Connect(8000);
                var thread=new Thread(()=>{try{Console.OpenStandardInput().CopyTo(client);}catch{}finally{try{client.Dispose();}catch{}}});
                thread.IsBackground=true;thread.Start();
                using(var output=Console.OpenStandardOutput()){
                    var buffer=new byte[8192];int n;
                    while((n=client.Read(buffer,0,buffer.Length))>0){output.Write(buffer,0,n);output.Flush();}
                }
                return 0;
            }
        }catch{return 2;}
    }
    internal static void Serve(Stream input,Stream output,Protocol handler,Func<bool> run,Action first) {
        var utf=new UTF8Encoding(false,true);
        using(var reader=new StreamReader(input,utf,false,8192,true))
        using(var writer=new StreamWriter(output,utf,8192,true){NewLine="\n",AutoFlush=true}){
            var text=new StringBuilder();bool seen=false;
            while(run()){
                int c=reader.Read();if(c<0)return;
                if(c!='\n'){if(c!='\r')text.Append((char)c);if(text.Length>1200000)return;continue;}
                if(!run())return;
                if(!seen){seen=true;first();}
                string response=handler.Respond(text.ToString());text.Clear();
                if(response!=null&&run())writer.WriteLine(response);
            }
        }
    }
}
internal sealed class Job:IDisposable {
    [StructLayout(LayoutKind.Sequential)]struct Limits {
        public long User,Job; public uint Flags; public UIntPtr Minimum,Maximum; public uint Active;
        public UIntPtr Affinity;public uint Priority,Scheduling;
    }
    [StructLayout(LayoutKind.Sequential)]struct Ext {
        public Limits Basic;public ulong Read,Write,Other,ReadBytes,WriteBytes,OtherBytes;
        public UIntPtr Memory,JobMemory,Peak,JobPeak;
    }
    [DllImport("kernel32.dll",CharSet=CharSet.Unicode)] static extern IntPtr CreateJobObject(IntPtr attr,string name);
    [DllImport("kernel32.dll")] static extern bool SetInformationJobObject(IntPtr j,int type,ref Ext data,int bytes);
    [DllImport("kernel32.dll")] static extern bool AssignProcessToJobObject(IntPtr j,IntPtr p);
    [DllImport("kernel32.dll")] static extern bool IsProcessInJob(IntPtr p,IntPtr j,out bool found);
    [DllImport("kernel32.dll")] static extern bool CloseHandle(IntPtr h);
    IntPtr handle;
    public Job(){
        handle=CreateJobObject(IntPtr.Zero,null);
        var data=new Ext();data.Basic.Flags=0x2000; // KILL_ON_JOB_CLOSE
        if(handle==IntPtr.Zero||!SetInformationJobObject(handle,9,ref data,Marshal.SizeOf(typeof(Ext)))){
            Dispose();throw new InvalidOperationException("Windows 无法建立独立连接进程。");
        }
    }
    public void Add(Process p){
        if(!AssignProcessToJobObject(handle,p.Handle))throw new InvalidOperationException("无法管理隧道进程，已停止。");
    }
    public bool Owns(Process p){bool ok;return handle!=IntPtr.Zero&&IsProcessInJob(p.Handle,handle,out ok)&&ok;}
    public void Dispose(){var h=Interlocked.Exchange(ref handle,IntPtr.Zero);if(h!=IntPtr.Zero)CloseHandle(h);}
}
// One incident can span several failed probes. No tool access while offline.
internal sealed class LinkHealth {
    public enum Change { Waiting, Online, Steady, Interrupted, Restart, Stop, Timeout }
    internal const int GraceSeconds=45;
    internal readonly bool retry;
    internal bool Ready{get;private set;}
    internal bool WasOnline{get;private set;}
    internal double Since{get;private set;}
    double outage;
    internal LinkHealth(bool reconnect){retry=reconnect;}
    internal Change Observe(bool healthy,double seconds){
        if(WasOnline&&!Ready&&seconds-outage>=GraceSeconds)return Change.Restart;
        if(healthy){
            if(Ready)return Change.Steady;
            Ready=WasOnline=true;Since=seconds;return Change.Online;
        }
        if(!WasOnline)return seconds>=100?Change.Timeout:Change.Waiting;
        if(!Ready)return Change.Waiting;
        Ready=false;outage=seconds;
        return retry?Change.Interrupted:Change.Stop;
    }
    static readonly int[] Delays={2,5,10,20,40,60};
    internal static int Delay(int attempt){return Delays[Math.Min(attempt,Delays.Length-1)];}
}
internal sealed partial class Connection {
    [DllImport("kernel32.dll")]static extern bool GetNamedPipeClientProcessId(SafePipeHandle pipe,out uint pid);
    [DllImport("kernel32.dll")]static extern void GetNativeSystemInfo(IntPtr info);
    internal static string Architecture {
        get{
            if(Environment.OSVersion.Platform!=PlatformID.Win32NT)return "amd64";
            IntPtr info=Marshal.AllocHGlobal(64);
            try{
                GetNativeSystemInfo(info);int a=Marshal.ReadInt16(info);
                if(a==12)return "arm64";if(a==9)return "amd64";
                throw new InvalidOperationException("请使用 Windows 10 或 11 的 64 位系统。");
            }finally{Marshal.FreeHGlobal(info);}
        }
    }
    internal static string PrivateDir {
        get{return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"Qingshan","Settings");}
    }
    internal static string ClientPath(string arch){
        if(arch!="amd64"&&arch!="arm64")throw new InvalidOperationException("此处理器不受支持。");
        return Path.Combine(AppDomain.CurrentDomain.BaseDirectory,"runtime",arch,"tunnel-client-runtime.exe");
    }
    internal static FileStream Verified(string arch) {
        string hash=arch=="amd64"?"a247a5b2fb67c18ea9633932ef61d001c451e73a49af51aaf164a0b77d24bc72":"039c5774fa2a338c732d33f881f2db0cb6f6e01159e0ad09ea2df5ac67e7ddf7";
        var f=File.Open(ClientPath(arch),FileMode.Open,FileAccess.Read,FileShare.Read);
        try{
            using(var h=SHA256.Create())if(!String.Equals(BitConverter.ToString(h.ComputeHash(f)).Replace("-",""),hash,StringComparison.OrdinalIgnoreCase))
                throw new InvalidOperationException("官方隧道组件校验失败，请重新安装。");
            return f;
        }catch{f.Dispose();throw;}
    }
    readonly Dictionary<string,string> roots;
    readonly bool write,full,automatic,reconnect;
    readonly Action<string,string> report;
    readonly Action<string> log;
    readonly Action<string> done;
    readonly Func<string,Map,Func<bool>,string> ask;
    readonly ManualResetEvent closed=new ManualResetEvent(false);
    volatile bool revoked;
    sealed class Link {
        internal volatile bool linked,pipeEnded,seen,confirmed,finished;
        internal volatile string problem;
        internal void Feedback(object sender,DataReceivedEventArgs e){
            var msg=Classify(e.Data);if(msg!=null)problem=msg;
        }
    }
    Dictionary<string,string> snapshot;
    bool everOnline;
    const string PositionsChanged="授权位置已变化或不可访问。请重新选择位置再连接。";
    const string Expired="24 小时授权已结束。";
    readonly Stopwatch lease=Stopwatch.StartNew();
    public Connection(Dictionary<string,string> locations,bool writable,bool all,bool renew,bool retry,Action<string,string> status,Action<string> activity,Func<string,Map,Func<bool>,string> review,Action<string> finish){
        roots=new Dictionary<string,string>(locations);
        write=writable;full=all;automatic=renew;reconnect=retry;report=status;log=activity;ask=review;done=finish;
    }
    volatile Protocol currentService;
    internal Map CurrentCopy(){var s=currentService;return s==null?null:s.CurrentCopy();}
    internal bool CopyControl(string id,string op){var s=currentService;return s!=null&&s.LocalControl(id,op);}
    public void Stop(){revoked=true;closed.Set();}
    bool Live(){return !revoked&&(automatic||lease.Elapsed.TotalHours<24);}
    internal static bool ValidId(string id){return Regex.IsMatch(id,@"\Atunnel_(?:[a-z0-9]{4}_)?[a-z0-9]{32}\z");}
    public void Start(string id,string key){
        if(!ValidId(id)||key.Length<12||key.Length>2048||!Regex.IsMatch(key,@"\A[!-~]+\z")||key.StartsWith("sk-admin-",StringComparison.OrdinalIgnoreCase))
            throw new InvalidOperationException("请核对 Tunnel ID 和运行密钥。请勿使用管理密钥。");
        var thread=new Thread(()=>Run(id,key)){IsBackground=true,Name="Qingshan official connection"};thread.Start();
    }
    internal static ProcessStartInfo StartInfo(string path,string id,string key,string pipeName,string health) {
        var si=new ProcessStartInfo(path,"run --mcp.command \"./Qingshan.exe --bridge "+pipeName+"\" --mcp.stdio-failure-policy=exit --control-plane.initial-poll-timeout=2s --health.listen-addr=127.0.0.1:0 --health.url-file \""+health+"\""){
            WorkingDirectory=AppDomain.CurrentDomain.BaseDirectory,UseShellExecute=false,CreateNoWindow=true,RedirectStandardError=true,RedirectStandardOutput=true,RedirectStandardInput=true
        };
        si.EnvironmentVariables.Clear();
        foreach(string k in new[]{"SystemRoot","SYSTEMDRIVE","WINDIR","TEMP","TMP","USERPROFILE","APPDATA","LOCALAPPDATA","PROGRAMDATA","OS","PROCESSOR_ARCHITECTURE","NUMBER_OF_PROCESSORS"}){
            var v=Environment.GetEnvironmentVariable(k);if(!String.IsNullOrEmpty(v))si.EnvironmentVariables[k]=v;
        }
        si.EnvironmentVariables["PATH"]=Environment.SystemDirectory;
        si.EnvironmentVariables["CONTROL_PLANE_TUNNEL_ID"]=id;
        si.EnvironmentVariables["CONTROL_PLANE_API_KEY"]=key;
        return si;
    }
    internal static string Classify(string line){
        if(String.IsNullOrEmpty(line))return null;
        if(Regex.IsMatch(line,@"(?i)\b(401|403|unauthorized|forbidden|invalid_api_key|invalid_authentication|permission_denied|tunnel_use_forbidden|tunnel_runtime_key_scope_required)\b"))return "请检查运行密钥、所属组织以及 Tunnels 的 Read 和 Use 权限。";
        if(line.IndexOf("tunnel_not_found",StringComparison.OrdinalIgnoreCase)>=0)return "未找到隧道，请检查 Tunnel ID 及组织关联。";
        if(Regex.IsMatch(line,@"(?i)\b(429|rate_limit_exceeded)\b"))return "官方服务暂时限流，请稍后再连接。";
        if(Regex.IsMatch(line,@"(?i)unknown flag|flag provided but not defined|invalid mcp.command|invalid mcp\.command"))return "隧道客户端的启动参数不兼容。";
        return null;
    }
    static bool Probe(string file) {
        try{
            if(!File.Exists(file)||new FileInfo(file).Length>256)return false;
            var m=Regex.Match(File.ReadAllText(file).Trim(),@"\Ahttp://127[.]0[.]0[.]1:([0-9]{1,5})(?:/[^\s]*)?\z");
            if(!m.Success)return false;
            int port=Int32.Parse(m.Groups[1].Value);if(port<1||port>65535)return false;
            foreach(string segment in new[]{"/readyz","/health/control-plane"}){
                var r=(HttpWebRequest)WebRequest.Create("http://127.0.0.1:"+port+segment);
                r.Proxy=null;r.AllowAutoRedirect=false;r.KeepAlive=false;r.Timeout=1100;r.ReadWriteTimeout=1100;
                using(var res=(HttpWebResponse)r.GetResponse()){
                    if(res.StatusCode!=HttpStatusCode.OK)return false;
                    if(segment!="/readyz")using(var src=new StreamReader(res.GetResponseStream())){
                        var b=new char[32769];int n=src.ReadBlock(b,0,b.Length);if(n==b.Length)return false;
                        var j=Json.Parse(new string(b,0,n));return Object.Equals(Json.Get(j,"status"),"ok")&&Object.Equals(Json.Get(j,"component"),"control-plane");
                    }
                }
            }
        }catch(WebException e){if(e.Response!=null)e.Response.Close();}
        catch{}
        return false;
    }
    internal static bool TestHealth(string file){return Probe(file);}
    void Relay(NamedPipeServerStream channel,Job job,Protocol service,Link link) {
        try {
            channel.WaitForConnection();
            uint pid;
            if(!GetNamedPipeClientProcessId(channel.SafePipeHandle,out pid))return;
            using(var peer=Process.GetProcessById((int)pid)) {
                if(!job.Owns(peer)||!String.Equals(peer.MainModule.FileName,Path.Combine(AppDomain.CurrentDomain.BaseDirectory,"Qingshan.exe"),StringComparison.OrdinalIgnoreCase))return;
            }
            link.linked=true;
            PipeBridge.Serve(channel,channel,service,()=>Live()&&!link.finished,()=>{link.seen=true;});
        }catch{}finally{link.confirmed=false;link.pipeEnded=true;}
    }
    void Run(string id,string key) {
        string message="已停止共享。";
        int attempts=0;
        try{
            while(Live()){
                bool stable=false;
                var link=new Link();
                bool transient=Attempt(id,key,link,out message,out stable);
                if(link.problem!=null){message=link.problem;break;}
                if(!Live()||!RetryAllowed(reconnect,everOnline,transient,link.problem))break;
                if(stable)attempts=0;
                int delay=LinkHealth.Delay(attempts);
                attempts=Math.Min(5,attempts+1);
                report("正在重连","通道中断，"+delay+" 秒后重试。仅使用本次授权位置，可点击停止共享。");
                if(closed.WaitOne(delay*1000))break;
            }
        }catch{message="连接异常，请重新连接或运行本机自检。";}
        finally{
            if(revoked)message="已停止共享。";
            else if(!Live())message=Expired;
            revoked=true;key=null;done(message);
        }
    }
    internal static bool RetryAllowed(bool enabled,bool online,bool transient,string terminal){
        return enabled&&online&&transient&&terminal==null;
    }
    bool Attempt(string id,string key,Link link,out string message,out bool stable){
        message="已停止共享。";stable=false;
        string health=Path.Combine(PrivateDir,"health-"+Guid.NewGuid().ToString("N")+".url");
        Process child=null;Protocol service=null;Job job=null;NamedPipeServerStream server=null;
        try {
            Directory.CreateDirectory(PrivateDir);
            // Discovery can run before the first poll. File actions need observed
            // control-plane health, not just a listening process.
            service=new Protocol(roots,write,full,automatic,()=>Live()&&!link.finished&&!link.pipeEnded&&link.problem==null&&link.confirmed,ask,log);
            if(snapshot==null)snapshot=service.RootSnapshot();
            else if(!service.SameRoots(snapshot)){message=PositionsChanged;return false;}
            currentService=service;
            var access=new PipeSecurity();
            access.SetAccessRuleProtection(true,false);
            using(var user=WindowsIdentity.GetCurrent())access.AddAccessRule(new PipeAccessRule(user.User,PipeAccessRights.FullControl,AccessControlType.Allow));
            string name="QSWin"+Guid.NewGuid().ToString("N");
            server=new NamedPipeServerStream(name,PipeDirection.InOut,1,PipeTransmissionMode.Byte,PipeOptions.Asynchronous,65536,65536,access);
            job=new Job();
            string arch=Architecture;
            using(var file=Verified(arch)){
                if(!Live())return false;
                child=new Process{StartInfo=StartInfo(ClientPath(arch),id,key,name,health)};
                child.ErrorDataReceived+=link.Feedback;child.OutputDataReceived+=link.Feedback;
                if(!child.Start())throw new InvalidOperationException("官方客户端启动失败。");
                job.Add(child);child.StartInfo.EnvironmentVariables.Remove("CONTROL_PLANE_API_KEY");key=null;
                child.StandardInput.Close();child.BeginErrorReadLine();child.BeginOutputReadLine();
            }
            var t=new Thread(()=>Relay(server,job,service,link)){IsBackground=true};t.Start();
            var monitor=new LinkHealth(reconnect);
            var waiting=Stopwatch.StartNew();
            while(!closed.WaitOne(900)){
                if(!Live()||link.problem!=null||link.pipeEnded||child.HasExited)break;
                bool healthy=link.linked&&Probe(health);
                if(!Live()||link.problem!=null||link.pipeEnded||child.HasExited)break;
                if(!healthy)link.confirmed=false;
                var change=monitor.Observe(healthy,waiting.Elapsed.TotalSeconds);
                if(change==LinkHealth.Change.Online){
                    if(!service.SameRoots(snapshot)){message=PositionsChanged;return false;}
                    if(!Live()||link.problem!=null||link.pipeEnded||child.HasExited)break;
                    link.confirmed=true;everOnline=true;
                    report("已连接",write?"正在共享本次授权位置，可读写普通文件和源码。":"正在只读共享。切换完全读写请先停止共享。");
                }else if(change==LinkHealth.Change.Steady){
                    if(waiting.Elapsed.TotalSeconds-monitor.Since>=60)stable=true;
                }else if(change==LinkHealth.Change.Interrupted){
                    report("等待恢复","通道暂时不可用，已暂停文件操作。持续 45 秒将重新连接。");
                }else if(change==LinkHealth.Change.Restart||change==LinkHealth.Change.Stop){
                    message="通道中断，已停止共享。请检查网络后重新连接。";return true;
                }else if(change==LinkHealth.Change.Timeout){
                    message="未确认 OpenAI 已连接，请检查网络和 Tunnel ID。";return true;
                }else if(!monitor.WasOnline&&link.linked){
                    report(everOnline?"正在重连":"连接中",link.seen?"已收到请求，正在核对通道状态。":"本机服务已就绪，等待 OpenAI 首次响应。");
                }
                if(automatic&&lease.Elapsed.TotalHours>=24){lease.Restart();log("连接授权已续期 24 小时");}
            }
            if(link.problem!=null){message=link.problem;return false;}
            if(!Live())return false;
            message="连接组件已退出，请检查隧道配置或运行本机自检。";
            return true;
        }catch(InvalidOperationException){
            message=everOnline?PositionsChanged:"连接未能启动，请检查授权位置、隧道设置并运行本机自检。";return false;
        }catch{message="无法启动本机组件，请检查安装是否完整或是否被系统策略阻止。";return false;}
        finally{
            link.finished=true;link.confirmed=false;currentService=null;key=null;if(service!=null)service.Revoke();
            if(job!=null)job.Dispose();
            try{if(child!=null&&child.HasExited)child.WaitForExit();}catch{}
            try{if(child!=null&&!child.HasExited)child.Kill();}catch{}
            try{if(server!=null)server.Dispose();}catch{}
            try{if(child!=null)child.Dispose();}catch{}
            try{if(service!=null)service.Dispose();}catch{}
            try{File.Delete(health);}catch{}
        }
    }
}
}
