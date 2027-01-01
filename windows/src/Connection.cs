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
internal sealed class Connection {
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
        get{return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"QingshanPreview5","Settings");}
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
    readonly ResourceSet resources;
    readonly bool write,full,automatic;
    readonly Action<string,string> report;
    readonly Action<string> log;
    readonly Action<string> done;
    readonly Func<string,Map,Func<bool>,string> ask;
    readonly ManualResetEvent closed=new ManualResetEvent(false);
    volatile bool revoked,linked,pipeEnded,seen,confirmed;
    volatile string problem;
    readonly Stopwatch lease=Stopwatch.StartNew();
    public Connection(Dictionary<string,string> locations,bool writable,bool all,bool renew,Action<string,string> status,Action<string> activity,Func<string,Map,Func<bool>,string> review,Action<string> finish,ResourceSet selected=null){
        Protocol.CheckScope(locations,writable,all,renew,selected);
        resources=selected;
        roots=new Dictionary<string,string>(locations);
        write=writable;full=all;automatic=renew;report=status;log=activity;ask=review;done=finish;
    }
    volatile Protocol currentService;
    internal Map CurrentCopy(){var s=currentService;return s==null?null:s.CurrentCopy();}
    internal bool CopyControl(string id,string op){var s=currentService;return s!=null&&s.LocalControl(id,op);}
    public void Stop(){revoked=true;closed.Set();}
    bool Live(){return !revoked&&!pipeEnded&&(automatic||lease.Elapsed.TotalHours<24);}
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
    void Feedback(object s,DataReceivedEventArgs e){var msg=Classify(e.Data);if(msg!=null)problem=msg;}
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
        }catch{}
        return false;
    }
    internal static bool TestHealth(string file){return Probe(file);}
    void Relay(NamedPipeServerStream channel,Job job,Protocol service) {
        try {
            channel.WaitForConnection();
            uint pid;
            if(!GetNamedPipeClientProcessId(channel.SafePipeHandle,out pid))return;
            using(var peer=Process.GetProcessById((int)pid)) {
                if(!job.Owns(peer)||!String.Equals(peer.MainModule.FileName,Path.Combine(AppDomain.CurrentDomain.BaseDirectory,"Qingshan.exe"),StringComparison.OrdinalIgnoreCase))return;
            }
            linked=true;
            PipeBridge.Serve(channel,channel,service,Live,()=>{seen=true;});
        }catch{}finally{pipeEnded=true;closed.Set();}
    }
    void Run(string id,string key) {
        string message="已停止共享。";
        string health=Path.Combine(PrivateDir,"health-"+Guid.NewGuid().ToString("N")+".url");
        Process child=null;Protocol service=null;Job job=null;NamedPipeServerStream server=null;
        try {
            Directory.CreateDirectory(PrivateDir);
            // Discovery can run before the first poll. File actions need observed
            // control-plane health, not just a listening process.
            service=new Protocol(roots,write,full,automatic,()=>Live()&&problem==null&&confirmed,ask,log,resources);
            currentService=service;
            var access=new PipeSecurity();
            access.SetAccessRuleProtection(true,false);
            using(var user=WindowsIdentity.GetCurrent())access.AddAccessRule(new PipeAccessRule(user.User,PipeAccessRights.FullControl,AccessControlType.Allow));
            string name="QSWin"+Guid.NewGuid().ToString("N");
            server=new NamedPipeServerStream(name,PipeDirection.InOut,1,PipeTransmissionMode.Byte,PipeOptions.Asynchronous,65536,65536,access);
            job=new Job();
            string arch=Architecture;
            using(var file=Verified(arch)){
                if(!Live())return;
                child=new Process{StartInfo=StartInfo(ClientPath(arch),id,key,name,health)};
                child.ErrorDataReceived+=Feedback;child.OutputDataReceived+=Feedback;
                if(!child.Start())throw new InvalidOperationException("官方客户端启动失败。");
                job.Add(child);child.StartInfo.EnvironmentVariables.Remove("CONTROL_PLANE_API_KEY");key=null;
                child.StandardInput.Close();child.BeginErrorReadLine();child.BeginOutputReadLine();
            }
            var t=new Thread(()=>Relay(server,job,service)){IsBackground=true};t.Start();
            bool ready=false;var waiting=Stopwatch.StartNew();
            while(!closed.WaitOne(900)){
                if(!Live()||child.HasExited||problem!=null)break;
                if(linked&&Probe(health)) {
                    confirmed=true;
                    if(!ready){ready=true;report("已连接",resources==null?"OpenAI 已响应，正在共享所选位置。":"已连接 OpenAI，仅开放所选资源，变更需本机确认。");}
                }else if(ready){
                    confirmed=false;message="连接中断，共享已停止。请核对网络后重新连接。";break;
                }else if(waiting.Elapsed.TotalSeconds>100){message="未确认 OpenAI 已连接，请检查网络和 Tunnel ID。";break;}
                else if(linked)report("连接中",seen?"已收到请求，正在核对通道状态。":"本机服务已就绪，等待 OpenAI 首次响应。");
                if(automatic&&lease.Elapsed.TotalHours>=24){lease.Restart();log("连接授权已续期 24 小时");}
            }
            if(!revoked) {
                if(problem!=null)message=problem;
                else if(!automatic&&lease.Elapsed.TotalHours>=24)message="24 小时授权已结束。";
                else if(pipeEnded||child.HasExited)message="连接组件已退出，请检查密钥和隧道设置，再做本机自检。";
            }
        }catch(InvalidOperationException){message="连接未能启动，请检查选中的位置和隧道设置，并运行本机自检。";}
        catch{message="无法启动本机组件，请检查安装是否完整或是否被系统策略阻止。";}
        finally{
            currentService=null;revoked=true;key=null;if(service!=null)service.Revoke();
            if(job!=null)job.Dispose();
            try{if(child!=null&&!child.HasExited)child.Kill();}catch{}
            try{if(server!=null)server.Dispose();}catch{}
            try{if(child!=null)child.Dispose();}catch{}
            try{if(service!=null)service.Dispose();}catch{}
            try{File.Delete(health);}catch{}
            done(message);
        }
    }
}
}
