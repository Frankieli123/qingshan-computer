// Windows only. Match a small, local table; never invoke a registry command,
// a client-supplied path, an elevated verb, or a silent uninstall.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Security.Cryptography.X509Certificates;
using System.Security.Principal;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using Microsoft.Win32;
using Microsoft.Win32.SafeHandles;
using Map = System.Collections.Generic.Dictionary<string,object>;

namespace Qingshan {
internal static class Apps {
    const string RegistryRoot = @"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall";
    const string Changed = "应用已变化或无法核验，请重新查询。";
    const string NoData = "Windows 版不附带删除应用数据。请单独核对个人文件。";
    static void Must(bool ok, string reason = Changed) {
        if (!ok) throw new InvalidOperationException(reason);
    }
    static bool Same(string x,string y) { return String.Equals(x,y,StringComparison.OrdinalIgnoreCase); }
    static string Hex(byte[] bytes) { return BitConverter.ToString(bytes).Replace("-","").ToLowerInvariant(); }
    static string Hash(params string[] values) {
        using(var sha=SHA256.Create()) return Hex(sha.ComputeHash(Encoding.UTF8.GetBytes(String.Join("\0",values))));
    }
    // Friendly names and signatures are independent checks. A false negative
    // (different issuer name or installation layout) opens Settings only.
    sealed class Spec {
        internal readonly string Label, Dir, Binary, Wizard;
        internal readonly string[] Aliases, Publishers;
        internal Spec(string names,string dir="",string binary="",string wizard="",string pubs="") {
            Aliases=names.Split('|'); Label=Aliases[0]; Dir=dir; Binary=binary; Wizard=wizard; Publishers=pubs.Split('|');
        }
        internal bool Electron { get { return Wizard.StartsWith("Uninstall ",StringComparison.Ordinal); } }
        internal bool Match(string display) {
            foreach(string a in Aliases) {
                if(!display.StartsWith(a,StringComparison.OrdinalIgnoreCase)) continue;
                if(Regex.IsMatch(display.Substring(a.Length),@"\A(?: [0-9]+(?:\.[0-9]+){1,4})?(?: \((?:User|x64|x86|arm64|64-bit|32-bit|x64, User)\))?\z",RegexOptions.IgnoreCase|RegexOptions.CultureInvariant)) return true;
            }
            return false;
        }
        internal bool Signer(string name) {
            if(String.IsNullOrWhiteSpace(name)) return false;
            foreach(string p in Publishers) if(Same(name,p)) return true;
            return false;
        }
    }
    static readonly Spec[] Known = {
        new Spec("SiYuan|思源笔记|思源","SiYuan","SiYuan.exe","Uninstall SiYuan.exe","Yunnan Liandi Technology Co., Ltd.|云南链滴科技有限公司"),
        new Spec("Obsidian","Obsidian","Obsidian.exe","Uninstall Obsidian.exe","Dynalist Inc.|Dynalist Inc|Obsidian Technologies Inc."),
        new Spec("Notion","Notion","Notion.exe","Uninstall Notion.exe","Notion Labs, Inc.|Notion Labs, Inc"),
        new Spec("Microsoft Visual Studio Code|Visual Studio Code|VS Code","Microsoft VS Code","Code.exe","unins000.exe","Microsoft Corporation"),
        new Spec("Cursor","cursor","Cursor.exe","unins000.exe","Anysphere, Inc.|Anysphere, Inc"),
        new Spec("Typora"), new Spec("VLC media player|VLC"), new Spec("Joplin"),
        new Spec("Logseq"), new Spec("XMind"), new Spec("Figma"), new Spec("Blender"),
        new Spec("Inkscape"), new Spec("Krita"), new Spec("LibreOffice"),
        new Spec("Audacity"), new Spec("HandBrake"), new Spec("Spotify"),
        new Spec("Telegram Desktop|Telegram"), new Spec("Slack"), new Spec("Discord"),
        new Spec("飞书|Feishu"), new Spec("微信|WeChat|Weixin"), new Spec("QQ")
    };
    static Spec Identify(string display) {
        if(display==null || display.Length>120) return null;
        foreach(var spec in Known) if(spec.Match(display)) return spec;
        return null;
    }
    internal static string Recognize(string display) {
        var spec=Identify(display); return spec==null?"":spec.Label;
    }
    internal static bool IsPublisher(string display,string signer) {
        var spec=Identify(display); return spec!=null && spec.Signer(signer);
    }
    internal static string Query(string query) {
        Must(!String.IsNullOrWhiteSpace(query) && query.Length<=64 && !Regex.IsMatch(query,@"[\p{C}*?\\/:]"),"请输入具体应用名。");
        return query.Trim();
    }
    sealed class Record {
        internal Spec Spec;
        internal string Id, Version, Release, Name, Registration, Key;
        internal bool Personal;
    }
    static string Field(RegistryKey key,string field) {
        return key.GetValue(field,null,RegistryValueOptions.DoNotExpandEnvironmentNames) as string ?? "";
    }
    static List<Record> Scan(string query,string id) {
        Must(Environment.OSVersion.Platform==PlatformID.Win32NT,"卸载功能仅可在 Windows 本机使用。");
        var results=new List<Record>();
        var seen=new HashSet<string>();
        foreach(var hive in new[]{RegistryHive.CurrentUser, RegistryHive.LocalMachine}) {
            var views=Environment.Is64BitOperatingSystem ? new[]{RegistryView.Registry64, RegistryView.Registry32} : new[]{RegistryView.Registry32};
            foreach(var view in views)
            using(var baseKey=RegistryKey.OpenBaseKey(hive,view))
            using(var reg=baseKey.OpenSubKey(RegistryRoot,false)) {
                if(reg==null) continue;
                bool user=hive==RegistryHive.CurrentUser;
                foreach(var key in reg.GetSubKeyNames()) {
                    if(key.Length>255||key.Contains("\\")) continue;
                    string handle=(user?"u":"m")+Hash(user?"personal":view.ToString(),key).Substring(0,24);
                    if(id!=null && id!=handle) continue;
                    try {
                        using(var a=reg.OpenSubKey(key,false)) {
                            if(a==null) continue;
                            var name=Field(a,"DisplayName");
                            var s=Identify(name);
                            if(s==null || !String.IsNullOrEmpty(Field(a,"ParentKeyName")) ||
                                Convert.ToString(a.GetValue("SystemComponent",0))!="0" ||
                                Convert.ToString(a.GetValue("NoRemove",0))!="0") continue;
                            if(query!=null && name.IndexOf(query,StringComparison.OrdinalIgnoreCase)<0 && !Array.Exists(s.Aliases,a1=>a1.IndexOf(query,StringComparison.OrdinalIgnoreCase)>=0)) continue;
                            string v=Field(a,"DisplayVersion");
                            if(!Regex.IsMatch(v,@"\A[0-9A-Za-z ._+()-]{0,48}\z")) v="";
                            string uninstall=user && s.Dir!=""?Field(a,"UninstallString"):"";
                            string version=Hash(handle,name,v,Field(a,"Publisher"),Field(a,"InstallDate"),Field(a,"InstallLocation"),uninstall);
                            if(seen.Add(handle)) results.Add(new Record{Spec=s,Id=handle,Version=version,Release=v,Name=name,Personal=user,Registration=uninstall,Key=key});
                        }
                    } catch(UnauthorizedAccessException) { if(id!=null) throw; }
                      catch(System.Security.SecurityException) { if(id!=null) throw; }
                }
            }
        }
        return results;
    }
    public static Map List(string query) {
        var q=query==null?null:Query(query);
        var apps=new List<Map>();
        try {
            foreach(var r in Scan(q,null)) {
                apps.Add(new Map{{"app_id",r.Id},{"name",r.Name},{"version",r.Version},{"display_version",r.Release},
                    {"scope",r.Personal?"user":"machine"},{"supports_data",false},
                    {"mode",r.Personal && r.Spec.Dir!=""?"verify_wizard_or_settings":"settings_only"}});
                if(apps.Count>=30) break;
            }
        } catch(Exception) { throw new InvalidOperationException("无法读取 Windows 应用登记信息。"); }
        return new Map{{"ok",true},{"apps",apps},{"note","只列出已支持的桌面应用登记。未列出不代表未安装。只有通过签名和路径核验的个人安装可直接打开卸载向导，其他条目只打开系统设置。"}};
    }
    internal static void Validate(string id,string version,bool data) {
        Must(!data,NoData);
        Must(id!=null&&version!=null&&Regex.IsMatch(id,@"\A[um][0-9a-f]{24}\z")&&Regex.IsMatch(version,@"\A[0-9a-f]{64}\z"));
    }
    static Record Lookup(string id,string version) {
        var matches=Scan(null,id);
        Must(matches.Count==1 && matches[0].Version==version);
        return matches[0];
    }

    [StructLayout(LayoutKind.Sequential)] struct TrustFile {
        public uint Size; public IntPtr Path, File, Known;
    }
    [StructLayout(LayoutKind.Sequential)] struct TrustData {
        public uint Size; public IntPtr Callback, Client;
        public uint Ui, Revocation, Choice; public IntPtr File; public uint Action;
        public IntPtr State, Url; public uint Flags, Context; public IntPtr SignatureSettings;
    }
    [StructLayout(LayoutKind.Sequential)] struct FileInfoNative {
        public uint Attributes; public System.Runtime.InteropServices.ComTypes.FILETIME Created,Accessed,Written;
        public uint Serial,High,Low,Links,IndexHigh,IndexLow;
    }
    [DllImport("wintrust.dll",ExactSpelling=true)]
    static extern int WinVerifyTrust(IntPtr hwnd,ref Guid action,ref TrustData data);
    [DllImport("kernel32.dll",CharSet=CharSet.Unicode,SetLastError=true)]
    static extern SafeFileHandle CreateFile(string name,uint access,uint share,IntPtr sa,uint disposition,uint flags,IntPtr template);
    [DllImport("kernel32.dll",SetLastError=true)]
    static extern bool GetFileInformationByHandle(SafeFileHandle h,out FileInfoNative info);

    static string Verified(string path, SafeFileHandle file,Spec spec) {
        var f=new TrustFile{Size=(uint)Marshal.SizeOf(typeof(TrustFile)),File=file.DangerousGetHandle()};
        var d=new TrustData{Size=(uint)Marshal.SizeOf(typeof(TrustData)),Ui=2,Revocation=1,Choice=1,Flags=0x80|0x2000};
        var action=new Guid("00aac56b-cd44-11d0-8cc2-00c04fc295ee");
        try {
            f.Path=Marshal.StringToCoTaskMemUni(path);
            d.File=Marshal.AllocHGlobal((int)f.Size);
            Marshal.StructureToPtr(f,d.File,false);
            Must(WinVerifyTrust(new IntPtr(-1),ref action,ref d)==0);
            using(var signer=new X509Certificate2(X509Certificate.CreateFromSignedFile(path))) {
                Must(spec.Signer(signer.GetNameInfo(X509NameType.SimpleName,false)));
                return Hash(Convert.ToBase64String(signer.RawData));
            }
        } finally {
            if(d.File!=IntPtr.Zero) Marshal.FreeHGlobal(d.File);
            if(f.Path!=IntPtr.Zero) Marshal.FreeCoTaskMem(f.Path);
            GC.KeepAlive(file);
        }
    }
    // Keep each parent open without delete sharing and reject links. Files
    // remain pinned against replacement until CreateProcess returns.
    sealed class Locks : IDisposable {
        readonly List<IDisposable> owned=new List<IDisposable>();
        public void Dispose() {
            for(int i=owned.Count-1;i>=0;i--) owned[i].Dispose();
            owned.Clear();
        }
        SafeFileHandle Pin(string path,bool directory) {
            var h=CreateFile(path,directory?0x80u:0x80000000u,directory?3u:1u,IntPtr.Zero,3,0x02200000,IntPtr.Zero);
            owned.Add(h);
            FileInfoNative i;
            Must(!h.IsInvalid);
            Must(GetFileInformationByHandle(h,out i));
            Must((i.Attributes&0x400)==0 && (((i.Attributes&0x10)!=0)==directory));
            Must(directory || (i.Links==1 && i.High==0 && i.Low>0 && i.Low<=512u*1024*1024));
            return h;
        }
        internal void DirectoryChain(string path) {
            string root=Path.GetPathRoot(path);
            Must(Regex.IsMatch(root,@"\A[A-Za-z]:\\\z") && new DriveInfo(root).DriveType==DriveType.Fixed);
            string p=root;
            foreach(var part in path.Substring(root.Length).Split('\\')) {
                Must(!String.IsNullOrWhiteSpace(part) && part!="." && part!=".." && !Regex.IsMatch(part,@"[\p{C}:]"));
                p=Path.Combine(p,part); Pin(p,true);
            }
        }
        internal string Sign(string path,Spec spec,out string hash) {
            var h=Pin(path,false);
            string signer=Verified(path,h,spec);
            var f=new FileStream(h,FileAccess.Read);
            owned.Add(f);
            using(var sha=SHA256.Create()) { f.Position=0; hash=Hex(sha.ComputeHash(f)); }
            return signer;
        }
    }
    // Registration is compared for identity only; it is never parsed or executed.
    internal static bool Registered(string registration,string expected,bool electron=false) {
        return !String.IsNullOrWhiteSpace(expected) && (Same(registration,expected) || Same(registration,"\""+expected+"\"") ||
                (electron && Same(registration,"\""+expected+"\" /currentuser")));
    }
    // Electron Builder usually puts the application's own description in
    // both files. Check the NSIS firstheader for an interactive uninstaller
    // rather than assuming the file's name tells us what it does.
    internal static bool InteractiveNsis(Stream s) {
        var block=new byte[512];
        for(int i=0;i<16384;i++) {
            int n=s.Read(block,0,block.Length);
            if(n<28) return false;
            if(BitConverter.ToUInt32(block,4)==0xDEADBEEF &&
               BitConverter.ToUInt32(block,8)==0x6C6C754E &&
               BitConverter.ToUInt32(block,12)==0x74666F73 &&
               BitConverter.ToUInt32(block,16)==0x74736E49) {
                uint flags=BitConverter.ToUInt32(block,0);
                return (flags&~15u)==0 && (flags&3u)==1;
            }
            if(n!=512) return false;
        }
        return false;
    }
    internal static bool WizardMetadata(string name,string product,string description,bool nsis=false) {
        var spec=Identify(name);
        if(spec==null || spec.Dir=="") return false;
        bool named=!String.IsNullOrWhiteSpace(product) && spec.Match(product);
        if(spec.Electron) return named && nsis;
        if(String.IsNullOrWhiteSpace(description)) return false;
        string d=description.ToLowerInvariant();
        bool isUninstaller=d.Contains("uninstall") || d.Contains("卸载");
        return isUninstaller && (named || Array.Exists(spec.Aliases,n=>description.IndexOf(n,StringComparison.OrdinalIgnoreCase)>=0));
    }
    static string Target(Record r,Locks locks,out string fingerprint) {
        Must(r.Personal && r.Spec.Dir!="");
        using(var principal=WindowsIdentity.GetCurrent())
            Must(!new WindowsPrincipal(principal).IsInRole(WindowsBuiltInRole.Administrator));
        string local=Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
        string home=Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
        Must(Path.IsPathRooted(home) && Same(local,Path.Combine(home,"AppData","Local")));
        var folder=Path.Combine(local,"Programs",r.Spec.Dir);
        locks.DirectoryChain(folder);
        var exe=Path.Combine(folder,r.Spec.Binary);
        var wizard=Path.Combine(folder,r.Spec.Wizard);
        Must(Registered(r.Registration,wizard,r.Spec.Electron));
        string a,b;
        string sig=locks.Sign(exe,r.Spec,out a);
        Must(sig==locks.Sign(wizard,r.Spec,out b));
        string product=FileVersionInfo.GetVersionInfo(exe).ProductName;
        Must(product!=null && r.Spec.Match(product));
        var metadata=FileVersionInfo.GetVersionInfo(wizard);
        bool nsis=false;
        if(r.Spec.Electron) using(var stream=File.OpenRead(wizard)) nsis=InteractiveNsis(stream);
        Must(WizardMetadata(r.Name,metadata.ProductName,metadata.FileDescription,nsis));
        fingerprint=Hash("wizard",r.Version,wizard,a,b,sig);
        return wizard;
    }
    static Map Plan(Record r,Locks locks) {
        string wizard="",fingerprint;
        try { wizard=Target(r,locks,out fingerprint); }
        catch(Exception) { locks.Dispose(); fingerprint=Hash("settings",r.Version); }
        bool direct=wizard!="";
        return new Map{{"label",r.Name+(r.Personal?"（当前用户）":"（系统安装）")},
            {"paths",direct?new[]{wizard}:new[]{"Windows 设置 → 应用 → 已安装的应用"}},
            {"files",0},{"bytes",0L},{"fingerprint",fingerprint},{"mode",direct?"wizard":"settings_only"},
            {"note",direct?"将启动已核验的原厂卸载向导，请在本机完成。不会另行删除个人数据，卸载选项和空间以向导为准。":"只会打开 Windows 已安装的应用页面。请手动选中目标后卸载，晴山不会执行卸载或删除数据。"}};
    }
    public static Map Preview(string appId,string expectedVersion,bool includeData) {
        Validate(appId,expectedVersion,includeData);
        try { using(var locks=new Locks()) return Plan(Lookup(appId,expectedVersion),locks); }
        catch(Exception) { throw new InvalidOperationException(Changed); }
    }
    internal static bool Agrees(Map latest,Map shown) {
        if(shown==null || latest==null) return false;
        foreach(string field in new[]{"mode","fingerprint","label","note"}) {
            if(!latest.ContainsKey(field)||!shown.ContainsKey(field)||!(latest[field] is string) ||
                !Object.Equals(latest[field],shown[field])) return false;
        }
        if(!latest.ContainsKey("paths") || !shown.ContainsKey("paths")) return false;
        var a=latest["paths"] as string[]; var b=shown["paths"] as string[];
        return a!=null && b!=null && a.Length==1 && b.Length==1 && a[0]==b[0];
    }
    static bool Missing(string path) {
        try { File.GetAttributes(path); return false; }
        catch(FileNotFoundException) { return true; }
        catch(DirectoryNotFoundException) { return true; }
    }
    static bool Deregistered(string key) {
        foreach(var view in Environment.Is64BitOperatingSystem ? new[]{ RegistryView.Registry64, RegistryView.Registry32 } : new[]{RegistryView.Registry32}) {
            using(var hive=RegistryKey.OpenBaseKey(RegistryHive.CurrentUser,view))
            using(var reg=hive.OpenSubKey(RegistryRoot,false)) {
                if(reg==null || Array.Exists(reg.GetSubKeyNames(),k=>Same(k,key))) return false;
            }
        }
        return true;
    }
    internal static Map Report(bool verified,string mode,string text) {
        return new Map{{"ok",true},{"completed",verified},{"mode",mode},{"message",text},{"note",text}};
    }
    public static Map Uninstall(string appId,string expectedVersion,bool includeData,Map preview,Func<bool> live) {
        Validate(appId,expectedVersion,includeData);
        bool launched=false;
        try {
            string wizard,exe,registryName;
            using(var locks=new Locks()) {
                Must(live());
                var record=Lookup(appId,expectedVersion);
                var plan=Plan(record,locks);
                registryName=record.Key;
                Must(Agrees(plan,preview) && live());
                if((string)plan["mode"]=="settings_only") {
                    using(var p=Process.Start(new ProcessStartInfo("ms-settings:appsfeatures"){UseShellExecute=true})) {}
                    return Report(false,"settings_only","已打开 Windows 设置，请手动选择应用并完成卸载。尚未验证卸载结果。");
                }
                wizard=((string[])plan["paths"])[0];
                exe=Path.Combine(Path.GetDirectoryName(wizard),record.Spec.Binary);
                var start=new ProcessStartInfo(wizard){UseShellExecute=false,WorkingDirectory=Environment.SystemDirectory,
                    Arguments=record.Spec.Electron?"/currentuser":""};
                start.EnvironmentVariables.Clear();
                foreach(string key in new[]{"SystemRoot","WINDIR","SystemDrive","TEMP","TMP","USERPROFILE","APPDATA","LOCALAPPDATA","ProgramData","ProgramFiles","ProgramFiles(x86)","CommonProgramFiles","HOMEDRIVE","HOMEPATH","USERNAME","USERDOMAIN","COMPUTERNAME","PROCESSOR_ARCHITECTURE","OS","PUBLIC"}) {
                    var v=Environment.GetEnvironmentVariable(key);
                    if(!String.IsNullOrEmpty(v)) start.EnvironmentVariables[key]=v;
                }
                start.EnvironmentVariables["PATH"]=Environment.SystemDirectory;
                Must(live());
                using(var p=Process.Start(start)) { Must(p!=null); launched=true; }
            }
            // Some installers relaunch a helper and return immediately. An
            // exit status is insufficient evidence that the app was removed.
            for(int i=0;i<90 && live();i++) {
                Thread.Sleep(500);
                if(live() && Missing(exe) && Missing(wizard) && Deregistered(registryName))
                    return Report(true,"wizard","已确认应用登记及该副本的主程序和卸载程序均已移除。未主动清理个人数据。");
            }
        } catch(Exception) {
            if(!launched) throw new InvalidOperationException("应用已变化、连接中断或无法启动本机向导，请在 Windows 设置核对。");
        }
        return Report(false,"wizard","已打开原厂卸载向导。尚未确认移除，请核对本机向导和应用清单，不要自动重试。");
    }
}
}
