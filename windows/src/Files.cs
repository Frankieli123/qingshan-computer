// QingShan for Windows. Only accepts paths relative to a locally selected root.
// Windows directory handles pin traversed components until the operation returns.
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using Microsoft.Win32.SafeHandles;
using Map = System.Collections.Generic.Dictionary<string,object>;

namespace Qingshan {
internal sealed partial class Files : IDisposable {
    const string Denied="仅可访问授权范围内的普通文件和文件夹。系统、隐藏、链接及敏感项目受保护。";
    const string Stale="版本或位置已变化，请先重新列出目录。";
    const string Invalid="参数无效，请核对路径、版本和偏移量。";
    const string Io="无法完成操作，请核对文件、恢复区、占用情况及磁盘权限。";
    const string Vault=".qingshan-recovery";
    const int TextMax=131072, BinaryMax=49152;
    static readonly UTF8Encoding Utf=new UTF8Encoding(false,true);
    static readonly bool Win=Path.DirectorySeparatorChar=='\\';
    static readonly StringComparison CI=StringComparison.OrdinalIgnoreCase;
    static readonly Regex Bad=new Regex(
        @"^(?:con|conin\$|conout\$|prn|aux|nul|com[0-9]|lpt[0-9])(?:[ .]|$)|"+
        @"^(?:Windows|System32|SysWOW64|WinSxS|Program Files.*|ProgramData|AppData|MSOCache|System Volume Information|WindowsApps|WpSystem|Recovery|Boot|EFI|PerfLogs|Config[.]Msi|autorun.*|desktop[.]ini|Startup|Start Menu|PowerShell|WindowsPowerShell|MicrosoftEdge|User Data|Profiles?|Profile [0-9]+|Firefox|Chrome|Chromium|BraveSoftware|Mozilla|Cookies|Login Data|Web Data|History|Local State|NTUSER.*|node_modules|hooks?|githooks|Preferences|Secure Preferences|MCP[.]json|package[.]json|tsconfig[.]json|settings[.]json|Makefile|Dockerfile|conftest[.]py|__init__[.]py|setup[.]py|launch[.]json|tasks[.]json)$|"+
        @"(?:^|[. _-])(?:env|id_rsa|id_dsa|id_ed25519|id_ecdsa|authorized_keys|known_hosts|aws|ssh|gnupg|pem|p12|pfx|der|ppk|jks|pgp|gpg|asc|rdp|ovpn|vpn|kdbx?|keys?|tokens?|wallets?|keepass|bitwarden|shadow|netrc|passwd|sam|credentials?|secrets?|settings|config|configuration|authtoken|auth|cookie|cookies|sessions?|oauth|keepassxc|wallet|recovery|seed|identity)(?:[. _-]|$)|"+
        @"password|passphrase|credential|secret|api[ _-]?key|private[ _-]?key|access[ _-]?key|token|keychain|keystore|密码|私钥|密钥|凭据|口令|令牌|钥匙串|"+
        @"[.](?:config|conf|ini|sqlite3?|sqlite-wal|db|db3|db-wal|logins|log|dmp|bak|hiv|vhd|exe|dll|com|scr|sys|cpl|pif|bin|ocx|drv|ax|msi|msp|msix|appx|appxbundle|msixbundle|appinstaller|msc|lnk|url|scf|website|library-ms|search-ms|settingcontent-ms|appref-ms|bat|cmd|ps1|psd1|psm1|ps1xml|wsh|wsf|wsc|reg|inf|hta|chm|hlp|vbs?|vbe|js|jse|mjs|cjs|jar|class|py[wc]?|pyd|pth|sh|bash|zsh|rb|pl|hta|vhdx?|iso|docm|dotm|xlsm|xlam|pptm|ppam|xsl|xll|sct|gadget|code-workspace|pst|ost)(?:$|[.])",
        RegexOptions.IgnoreCase|RegexOptions.CultureInvariant);
    static readonly Regex ProtectedDir=new Regex(@"^(Users|Documents|Desktop|Pictures|Music|Downloads|Videos|Favorites|OneDrive(?: - .*)?|SiYuan|思源笔记)$",RegexOptions.IgnoreCase|RegexOptions.CultureInvariant);
    static readonly string Profile=Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
    static bool Safe(string s) {
        if(String.IsNullOrEmpty(s)||s.Length>240)return false;
        var n=s.Normalize(NormalizationForm.FormKC);
        return n.Trim()==n && !n.StartsWith(".") && !n.StartsWith("$") && !n.EndsWith(".") &&
            !Regex.IsMatch(n,@"[\\/:*?""<>|~\p{Cc}\p{Cf}\p{Zl}\p{Zp}]") && !Bad.IsMatch(n);
    }
    // Applies only to the last component of a regular file, never to a directory.
    static readonly Regex SourceType=new Regex(
        @"\A[.](?:[cm]?js|jsx|[cm]?ts|tsx|css|scss|sass|less|html?|jsonc?|svg|vue|svelte|py|swift|cs|c|cc|cpp|cxx|h|hh|hpp|java|go|rs|lua|php|rb|kt|kts|dart|scala|xml|sql|graphql|wat|toml|ya?ml)\z",
        RegexOptions.IgnoreCase|RegexOptions.CultureInvariant);
    static bool SourceLeaf(string name) {
        if(String.IsNullOrEmpty(name)||name.Length>240)return false;
        string n=name.Normalize(NormalizationForm.FormKC).ToLowerInvariant();
        string ext=Path.GetExtension(n);
        if(!SourceType.IsMatch(ext)||!Path.GetExtension(name).Equals(ext,CI))return false;
        string stem=n.Substring(0,n.Length-ext.Length);
        if(Regex.IsMatch(stem,@"(?:^|[. _-])(?:startup|autorun|launch|sitecustomize|usercustomize|preinstall|postinstall|hooks?)(?:[. _-]|$)"))return false;
        if(Regex.IsMatch(n,@"^(?:mcp|tasks|extensions|devcontainer|settings|launch)[.]jsonc?$"))return false;
        if(Regex.IsMatch(ext,@"^[.](?:[cm]?js|jsx|ts|tsx|py|swift|rb|lua|php)$")){
            if(stem=="config"||stem=="settings"||stem=="profile")return true;
            if(stem.EndsWith(".config",StringComparison.Ordinal))stem=stem.Substring(0,stem.Length-7);
        }
        return Safe(stem);
    }
    static bool VisibleFile(string name){return Safe(name)||SourceLeaf(name);}
    static void EditName(string p){
        if(!SourceLeaf(Path.GetFileName(p)))DataName(p);
    }
    static void EditHeader(Stream stream,string path){
        DataHeader(stream);
        if(!SourceLeaf(Path.GetFileName(path)))return;
        var decoder=Utf.GetDecoder();
        var bytes=new byte[8192];var chars=new char[Utf.GetMaxCharCount(bytes.Length)];
        int count;
        do{
            count=stream.Read(bytes,0,bytes.Length);
            Require(Array.IndexOf(bytes,(byte)0,0,count)<0,"源码必须是 UTF-8 文本。");
            decoder.GetChars(bytes,0,count,chars,0,count==0);
        }while(count>0);
        stream.Position=0;
    }
    sealed class Policy : InvalidOperationException { public Policy(string text) : base(text){} }
    static void Require(bool value,string msg=Denied){if(!value)throw new Policy(msg);}
    static string Hash(string text) {
        using(var h=SHA256.Create())return BitConverter.ToString(h.ComputeHash(Utf.GetBytes(text))).Replace("-","").ToLowerInvariant();
    }
    static string Str(Map a,string k,string d=null) {
        object v; if(a.TryGetValue(k,out v)){Require(v is string,Invalid);return (string)v;}
        Require(d!=null,Invalid); return d;
    }
    static long Num(Map a,string k) {
        object v;if(!a.TryGetValue(k,out v))return 0;
        Require((v is long || v is int)&&Convert.ToInt64(v)>=0,Invalid);return Convert.ToInt64(v);
    }
    static string Parent(string p){return Path.GetDirectoryName(p);}
    static bool Within(string p,string r){return p.Equals(r,CI)||p.StartsWith(r.TrimEnd(Path.DirectorySeparatorChar)+Path.DirectorySeparatorChar,CI);}
    [StructLayout(LayoutKind.Sequential)]
    struct HandleInfo {
        internal uint flags,createdLow,createdHigh,accessLow,accessHigh,writeLow,writeHigh,volume,sizeHigh,sizeLow,links,indexHigh,indexLow;
    }
    [DllImport("kernel32.dll",CharSet=CharSet.Unicode,SetLastError=true)]
    static extern SafeFileHandle CreateFile(string p,uint access,uint share,IntPtr sec,uint mode,uint flags,IntPtr template);
    [DllImport("kernel32.dll",SetLastError=true)]
    static extern bool GetFileInformationByHandle(SafeFileHandle h,out HandleInfo info);
    [DllImport("kernel32.dll",CharSet=CharSet.Unicode,SetLastError=true)]
    static extern uint GetFinalPathNameByHandle(SafeFileHandle h,StringBuilder name,uint len,uint flags);
    static void Canonical(SafeFileHandle h,string p) {
        // Reject unexpected mount transitions and DOS short-name aliases.
        var full=new StringBuilder(1024);
        uint size=GetFinalPathNameByHandle(h,full,(uint)full.Capacity,0);
        Require(size>0&&size<full.Capacity);
        var name=full.ToString();
        if(name.StartsWith(@"\\?\",StringComparison.Ordinal))name=name.Substring(4);
        Require(name.TrimEnd('\\').Equals(p.TrimEnd('\\'),CI));
    }
    static FileStream OpenRead(string p){
        if(!Win)return File.Open(p,FileMode.Open,FileAccess.Read,FileShare.Read);
        var h=CreateFile(p,0x80000000,1,IntPtr.Zero,3,0x00200000,IntPtr.Zero);
        try{
            Require(!h.IsInvalid);
            HandleInfo info;Require(GetFileInformationByHandle(h,out info));
            Require(info.links==1&&(info.flags&(uint)(FileAttributes.Directory|FileAttributes.Device|FileAttributes.ReparsePoint|FileAttributes.System|FileAttributes.Hidden|FileAttributes.Offline))==0);
            Canonical(h,p);
            return new FileStream(h,FileAccess.Read);
        }catch{h.Dispose();throw;}
    }
    sealed class Item {
        public string Id,Version,P;
        public bool Dir,ReadOnly;
        public long Size;
    }
    sealed class Pins:IDisposable {
        readonly List<SafeFileHandle> pins=new List<SafeFileHandle>();
        readonly Dictionary<string,Item> dirs=new Dictionary<string,Item>(StringComparer.OrdinalIgnoreCase);
        public void Dispose(){foreach(var h in pins)h.Dispose(); pins.Clear(); dirs.Clear();}
        public Item Check(string p,bool keep=false,bool internalDir=false) {
            Item item;
            if(keep&&dirs.TryGetValue(p,out item))return item;
            bool drive=p==Path.GetPathRoot(p);
            var attr=File.GetAttributes(p);
            var block=FileAttributes.ReparsePoint|FileAttributes.Device|FileAttributes.Offline;
            if(!drive&&!internalDir)block|=FileAttributes.Hidden|FileAttributes.System;
            Require((attr&block)==0);
            bool dir=(attr&FileAttributes.Directory)!=0;
            Require(!keep||dir);
            item=new Item{P=p,Dir=dir,ReadOnly=!dir&&(attr&FileAttributes.ReadOnly)!=0};
            if(Win) {
                // OPEN_REPARSE_POINT | BACKUP_SEMANTICS. No delete-sharing.
                var h=CreateFile(p,0x80,3,IntPtr.Zero,3,0x02200000,IntPtr.Zero);
                try {
                    HandleInfo info;
                    Require(!h.IsInvalid);
                    Require(GetFileInformationByHandle(h,out info));
                    Canonical(h,p);
                    Require((((FileAttributes)info.flags)&block)==0 && ((info.flags&16)!=0)==dir && (dir||info.links==1));
                    item.Size=dir?0:((long)info.sizeHigh<<32)|info.sizeLow;
                    item.Id=info.volume+":"+info.indexHigh+":"+info.indexLow+":"+info.createdHigh+":"+info.createdLow;
                    item.Version="v1:"+Hash(item.Id+":"+info.writeHigh+":"+info.writeLow+":"+item.Size+":"+info.flags);
                    if(keep){pins.Add(h);h=null;}
                }finally{if(h!=null)h.Dispose();}
            }else {
                // Non-Windows path used exclusively by the isolated Mono tests.
                item.Id=p;item.Size=dir?0:new FileInfo(p).Length;
                item.Version="v1:"+Hash(p+":"+File.GetLastWriteTimeUtc(p).Ticks+":"+item.Size+":"+attr);
            }
            if(keep)dirs.Add(p,item);
            return item;
        }
        public Item Chain(string p) {
            Require(!String.IsNullOrEmpty(p));
            var vol=Path.GetPathRoot(p);
            if(Win) {
                Require(Regex.IsMatch(vol,@"^[A-Za-z]:\\$"));
                var users=Path.Combine(vol,"Users");
                if(Within(p,users)&&!p.Equals(users,CI))Require(Profile.Length>0&&Within(p,Profile));
            }
            var cur=vol;var info=Check(cur,true);
            foreach(string leaf in p.Substring(vol.Length).Split(new[]{Path.DirectorySeparatorChar},StringSplitOptions.RemoveEmptyEntries)) {
                Require(Safe(leaf));
                cur=Path.Combine(cur,leaf);info=Check(cur,true);
            }
            return info;
        }
    }
    static string Clean(string p){
        Require(!String.IsNullOrWhiteSpace(p)&&Path.IsPathRooted(p)&&(!Win||Regex.IsMatch(p,@"^[a-zA-Z]:\\")));
        var full=Path.GetFullPath(p);var root=Path.GetPathRoot(full);
        if(!full.Equals(root,CI))full=full.TrimEnd(Path.DirectorySeparatorChar);
        Require(full.TrimEnd(Path.DirectorySeparatorChar).Equals(p.TrimEnd(Path.DirectorySeparatorChar),CI));
        if(Win) {
            var d=new DriveInfo(root);
            Require(d.IsReady&&(d.DriveType==DriveType.Fixed||d.DriveType==DriveType.Removable));
        }
        return full;
    }
    public static bool AcceptRoot(string absolutePath) {
        try{using(var pin=new Pins()){pin.Chain(Clean(absolutePath));return true;}}catch{return false;}
    }
    readonly Dictionary<string,string> roots=new Dictionary<string,string>();
    readonly Dictionary<string,string> ids=new Dictionary<string,string>();
    readonly bool write;
    bool disposed;
    public Files(Dictionary<string,string> roots,bool writable){
        write=writable;
        try{
            Require(roots!=null&&roots.Count>0&&roots.Count<=128);
            foreach(var pair in roots)using(var pin=new Pins()){
                Require(Safe(pair.Key));var p=Clean(pair.Value);this.roots.Add(pair.Key,p);ids.Add(pair.Key,pin.Chain(p).Id);
            }
        }catch{throw new InvalidOperationException("所选位置不受支持、受保护或暂时不可访问。");}
    }
    internal Dictionary<string,string> RootSnapshot(){return new Dictionary<string,string>(ids);}
    internal bool SameRoots(Dictionary<string,string> snapshot){
        if(snapshot.Count!=roots.Count)return false;
        try{
            using(var pin=new Pins()){
                foreach(var pair in roots){
                    string original;
                    if(!snapshot.TryGetValue(pair.Key,out original)||original!=ids[pair.Key]||
                       pin.Chain(Clean(pair.Value)).Id!=original)return false;
                }
            }
            return true;
        }catch{return false;}
    }
    void Mutable(string p) {
        Require(write&&!roots.Values.Any(r=>Within(r,p))&&!p.Equals(Profile,CI)&&!ProtectedDir.IsMatch(Path.GetFileName(p)));
        if(Win)Require(!p.Equals(Path.Combine(Path.GetPathRoot(p),"Users"),CI));
    }
    string Locate(Pins pin,string path,bool change,bool file=false) {
        Require(path.Length<=4096);
        var bits=path.Split('/');Require(bits.Length<=64&&roots.ContainsKey(bits[0]));
        string root=roots[bits[0]],p=root;
        Require(pin.Chain(root).Id==ids[bits[0]],Stale);
        for(int i=1;i<bits.Length;i++) {
            Require(Safe(bits[i])||(file&&i==bits.Length-1&&SourceLeaf(bits[i])));p=Path.Combine(p,bits[i]);
            if(change)Require(!Regex.IsMatch(bits[i],@"^(SiYuan|思源笔记)$",RegexOptions.IgnoreCase));
        }
        Require(Within(p,root)&&(!Win||p.Length<248));
        if(Win&&Within(p,Path.Combine(Path.GetPathRoot(p),"Users"))&&!p.Equals(Path.Combine(Path.GetPathRoot(p),"Users"),CI))
            Require(Profile.Length>0&&Within(p,Profile));
        if(change)Mutable(p);
        if(bits.Length>1)pin.Chain(Parent(p));
        return p;
    }
    static Map Result(string path){return new Map{{"ok",true},{"path",path}};}
    static Map Changed(Pins pin,string path,string p) {
        var r=Result(path);r["version"]=pin.Check(p).Version;return r;
    }
    Map ListDir(Pins pin,string path,Map a) {
        int start=(int)Math.Min(Int32.MaxValue,Num(a,"start"));
        var rows=new List<Map>();
        if(path==".") {
            foreach(var root in roots.Keys.OrderBy(k=>k))rows.Add(new Map{{"name",root},{"type","directory"},{"size",null}});
        }else{
            string p=Locate(pin,path,false);pin.Chain(p);
            foreach(var child in Directory.EnumerateFileSystemEntries(p)){
                try{
                    var name=Path.GetFileName(child);if(!VisibleFile(name))continue;
                    if(Win&&p.Equals(Path.Combine(Path.GetPathRoot(p),"Users"),CI)&&!child.Equals(Profile,CI))continue;
                    var st=pin.Check(child);if(st.Dir&&!Safe(name))continue;
                    rows.Add(new Map{{"name",name},{"type",st.Dir?"directory":"file"},{"size",st.Dir?null:(object)st.Size},{"version",st.Version}});
                }catch(Exception e){if(!(e is IOException||e is UnauthorizedAccessException||e is InvalidOperationException||e is ArgumentException))throw;}
                Require(rows.Count<=100000,"目录过大，请选择子目录。");
            }
            rows.Sort((x,y)=>StringComparer.Ordinal.Compare((string)x["name"],(string)y["name"]));
        }
        var r=Result(path);bool more=rows.Count-start>200;
        r["entries"]=rows.Skip(start).Take(200).ToArray();r["truncated"]=more;r["next_start"]=more?(object)(start+200):null;
        return r;
    }
    Map Read(Pins pin,string path,Map a){
        var p=Locate(pin,path,false,true);var st=pin.Check(p);Require(!st.Dir);
        string fmt=Str(a,"format","auto"),version=Str(a,"version","");
        Require(fmt=="auto"||fmt=="utf-8"||fmt=="base64",Invalid);
        long offset=Num(a,"offset");Require(offset<=st.Size,Invalid);
        Require((version==""&&offset==0)||version==st.Version,Stale);
        var data=new byte[(int)Math.Min(st.Size-offset,fmt=="base64"?BinaryMax:TextMax)];
        using(var f=OpenRead(p)){
            Require(pin.Check(p).Version==st.Version,Stale);f.Position=offset;
            for(int i=0;i<data.Length;){int n=f.Read(data,i,data.Length-i);Require(n>0,Stale);i+=n;}
            Require(pin.Check(p).Version==st.Version,Stale);
        }
        string content=null;int count=data.Length;
        if(fmt!="base64"&&Array.IndexOf(data,(byte)0)<0) {
            int trim=offset+count<st.Size?3:0;
            for(int n=count;n>=Math.Max(0,count-trim);n--){
                try{content=Utf.GetString(data,0,n);count=n;break;}catch(DecoderFallbackException){}
            }
        }
        string encoding="utf-8";
        if(content==null){
            Require(fmt!="utf-8","请改用 base64 或核对 UTF-8 字节偏移量。");
            count=Math.Min(count,BinaryMax);encoding="base64";content=Convert.ToBase64String(data,0,count);
        }
        var r=Result(path);r["content"]=content;r["size"]=st.Size;r["encoding"]=encoding;r["offset"]=offset;r["version"]=st.Version;
        r["next_offset"]=offset+count<st.Size?(object)(offset+count):null;return r;
    }
    // All creation/rename/restore targets must be data files. Never stage
    // executable code, application preferences or shell integration files.
    static void DataName(string p){
        Require(Regex.IsMatch(Path.GetExtension(p),
            @"^\.(txt|md|markdown|csv|tsv|pdf|rtf|docx|xlsx|pptx|odt|ods|odp|png|jpe?g|gif|bmp|webp|ico|woff2?|tiff?|heic|avif|mp[34]|m4[av]|flac|wav|ogg|mov|mkv|webm|srt|vtt|zip|7z|rar|tar|gz)$",
            RegexOptions.IgnoreCase|RegexOptions.CultureInvariant),"仅支持普通文档、项目源码、扩展清单、图片、音视频或压缩文件。");
    }
    static void DataHeader(Stream stream) {
        int x=stream.ReadByte(),y=stream.ReadByte();
        Require(!((x=='M'&&y=='Z')||(x=='#'&&y=='!')||(x==127&&y=='E')));
        stream.Position=0;
    }
    static bool Missing(string p){
        try{File.GetAttributes(p);return false;}catch(FileNotFoundException){return true;}
    }
    static void NewTarget(string p) {Require(Missing(p),"目标已存在，请重新选择路径。");}
    static Item Existing(Pins pin,string p,string expected,bool emptyOnly=true) {
        Require(!String.IsNullOrEmpty(expected)&&expected!="new",Invalid);
        var i=pin.Check(p); Require(i.Version==expected,Stale); Require(!i.ReadOnly);
        if(i.Dir&&emptyOnly)Require(!Directory.EnumerateFileSystemEntries(p).Any(),"普通移动或回收仅支持空文件夹。");
        return i;
    }
    static void Transfer(Pins pin,Item before,string dest) {
        NewTarget(dest);Existing(pin,before.P,before.Version);
        if(before.Dir)Directory.Move(before.P,dest);else File.Move(before.P,dest);
        var after=pin.Check(dest);Require(!Win||before.Id==after.Id,Stale);
    }
    static string Archive(Pins pin,string p,string id,bool create) {
        Require(Regex.IsMatch(id,@"\A[0-9a-f]{32}\z"),Invalid);
        string d=Path.Combine(Parent(p),Vault);
        if(create&&!Directory.Exists(d)) {
            Directory.CreateDirectory(d);
            pin.Check(d,true,true);
            if(Win)File.SetAttributes(d,File.GetAttributes(d)|FileAttributes.Hidden);
        }else pin.Check(d,true,true);
        var entry=Path.Combine(d,id);
        if(create){NewTarget(entry);Directory.CreateDirectory(entry);}
        pin.Check(entry,true);
        return Path.Combine(entry,Path.GetFileName(p));
    }
    static string Key(){return Guid.NewGuid().ToString("N");}
    sealed class Upload {
        public string Id,Path,Expected,Encoding,ParentId;
        public readonly MemoryStream Body=new MemoryStream();
    }
    Upload upload;
    void Drop(){if(upload!=null)upload.Body.Dispose();upload=null;}
    public void Dispose(){Drop();disposed=true;}
    Map Write(Pins pin,string path,string p,Map args){
        EditName(p);
        var expected=Str(args,"expected_version");var format=Str(args,"encoding","utf-8");
        var offset=Num(args,"offset");var id=Str(args,"upload_id","");var content=Str(args,"content");
        Require(format=="utf-8"||format=="base64",Invalid);
        Require(!args.ContainsKey("final")||args["final"] is bool,Invalid);
        bool final=!args.ContainsKey("final")||(bool)args["final"];
        Require(content.Length<=TextMax,Invalid);
        var bytes=format=="utf-8"?Utf.GetBytes(content):Convert.FromBase64String(content);
        Require((final||bytes.Length>0)&&(format=="utf-8"?bytes.Length<=TextMax&&!content.Contains("\0"):bytes.Length<=BinaryMax),Invalid);
        var parentId=pin.Chain(Parent(p)).Id;
        Item old=null;
        if(expected=="new")NewTarget(p);
        else {old=Existing(pin,p,expected);Require(!old.Dir);}
        if(id==""){
            Require(offset==0,Invalid);
            Drop();
            upload=new Upload{Id=Key(),Path=path,Expected=expected,Encoding=format,ParentId=parentId};
        }else Require(upload!=null&&id==upload.Id&&path==upload.Path&&expected==upload.Expected&&format==upload.Encoding&&
            parentId==upload.ParentId&&offset==upload.Body.Length,Stale);
        Require(offset+bytes.Length<=128L*1024*1024,"单个文件最多写入 128 MiB。");
        upload.Body.Write(bytes,0,bytes.Length);
        if(!final){
            var pending=Result(path);pending["upload_id"]=upload.Id;pending["next_offset"]=upload.Body.Length;pending["published"]=pending["final"]=false;return pending;
        }
        var tmp=Path.Combine(Parent(p),".qs-"+Key()+".tmp");
        string backup=null,backupPath=null;bool staged=false;
        try{
            upload.Body.Position=0;EditHeader(upload.Body,p);
            using(var f=new FileStream(tmp,FileMode.CreateNew,FileAccess.Write,FileShare.None)){
                staged=true;upload.Body.CopyTo(f);f.Flush(true);
            }
            if(old!=null) {
                backup=Key();backupPath=Archive(pin,p,backup,true);
                Transfer(pin,old,backupPath);
            }
            try{File.Move(tmp,p);staged=false;}
            catch{
                if(backupPath!=null)try{if(Missing(p))File.Move(backupPath,p);}catch{}
                throw;
            }
            var r=Changed(pin,path,p);r["published"]=r["final"]=true;r["size"]=upload.Body.Length;r["next_offset"]=null;
            if(backup!=null)r["backup_id"]=backup;return r;
        }finally{
            Drop();
            if(staged)try{File.Delete(tmp);}catch{}
        }
    }
    Map Invoke(string name,Map a) {
        Require(!disposed&&a!=null,Invalid);
        var path=Str(a,"path",name=="win_list"?".":null);
        using(var pin=new Pins()){
            if(name=="win_list")return ListDir(pin,path,a);
            if(name=="win_read")return Read(pin,path,a);
            Require(write,"当前位置仅允许读取。");
            var p=Locate(pin,path,true,name!="win_mkdir");
            if(name=="win_write")return Write(pin,path,p,a);
            if(name=="win_mkdir"){
                NewTarget(p);Directory.CreateDirectory(p);pin.Check(p,true);return Changed(pin,path,p);
            }
            if(name=="win_restore"){
                NewTarget(p);
                var src=Archive(pin,p,Str(a,"backup_id"),false);var st=pin.Check(src);
                if(st.Dir)Require(Safe(Path.GetFileName(p)));
                else{EditName(p);using(var f=OpenRead(src))EditHeader(f,p);}
                Transfer(pin,st,p);return Changed(pin,path,p);
            }
            var before=Existing(pin,p,Str(a,"expected_version"));
            if(before.Dir)Require(Safe(Path.GetFileName(p)));
            if(name=="win_delete"){
                if(!before.Dir)EditName(p);
                string id=Key();var dest=Archive(pin,p,id,true);Transfer(pin,before,dest);
                var r=Result(path);r["backup_id"]=id;return r;
            }
            Require(name=="win_move",Invalid);
            var destination=Str(a,"destination");
            Require(destination.Split('/')[0]==path.Split('/')[0]);
            var target=Locate(pin,destination,true,true);
            if(before.Dir)Require(Safe(Path.GetFileName(target)));
            if(!before.Dir) {
                EditName(target);Require(Path.GetExtension(target).Equals(Path.GetExtension(p),CI),"移动文件必须保留原扩展名。");
                using(var f=OpenRead(p))EditHeader(f,p);
            }
            Transfer(pin,before,target);return Changed(pin,destination,target);
        }
    }
    static Map Checked(Func<Map> operation) {
        try{return operation();}
        catch(Policy){throw;}
        catch{throw new InvalidOperationException(Io);}
    }
    public Map Call(string name,Map args){return Checked(()=>Invoke(name,args));}

    sealed class Plan {
        public List<Item> Order=new List<Item>();
        public long Bytes;
        public int Files,Directories;
        public StringBuilder Fingerprint=new StringBuilder();
    }
    void Scan(Plan plan,string p,int depth,Func<bool> live) {
        Require(live(),"连接已断开。");
        Require(depth<=60&&plan.Files+plan.Directories<20000&&p.Length<248,"目录过大，请分成更小的子目录处理。");
        Require(Safe(Path.GetFileName(p)));Mutable(p);
        using(var pin=new Pins()){
            pin.Chain(Parent(p));var i=pin.Check(p);Require(!i.ReadOnly);
            if(i.Dir) {
                pin.Check(p,true);plan.Directories++;
                var names=new List<string>();
                foreach(var child in Directory.EnumerateFileSystemEntries(p)){
                    Require(names.Count<20000,"目录过大，请分成更小的子目录处理。");names.Add(child);
                }
                names.Sort(StringComparer.Ordinal);
                foreach(var child in names)Scan(plan,child,depth+1,live);
                Require(pin.Check(p).Version==i.Version,Stale);
            }else{
                plan.Files++;plan.Bytes=checked(plan.Bytes+i.Size);
            }
            plan.Order.Add(i);plan.Fingerprint.Append(p).Append('\0').Append(i.Version).Append('\n');
        }
    }
    Map Prepare(Plan plan,string path,string expected,Func<bool> live) {
        Require(!disposed&&write&&live(),"读写授权已结束。");
        using(var pin=new Pins()){
            string p=Locate(pin,path,true);
            var start=Existing(pin,p,expected,false);
            Scan(plan,p,0,live);
            Require(pin.Check(p).Version==start.Version,Stale);
            return new Map{{"ok",true},{"path",p},{"files",plan.Files},{"directories",plan.Directories},
                {"bytes",plan.Bytes},{"fingerprint",Hash(plan.Fingerprint.ToString())}};
        }
    }
    public Map Preview(string path,string expectedVersion){
        return Checked(()=>Prepare(new Plan(),path,expectedVersion,()=>true));
    }
    public Map Purge(string path,string expectedVersion,Map preview,Func<bool> live){
        bool started=false;
        try{
            return Checked(()=>{
                var plan=new Plan();var check=Prepare(plan,path,expectedVersion,live);
                Require(Str(preview,"fingerprint")==Str(check,"fingerprint")&&Str(preview,"path")==Str(check,"path"),Stale);
                foreach(var old in plan.Order)using(var pin=new Pins()){
                    pin.Chain(Parent(old.P));var now=pin.Check(old.P);
                    // Removing a child updates a directory's own modification time.
                    Require(now.Id==old.Id&&now.Dir==old.Dir&&(now.Dir||now.Version==old.Version),Stale);
                    Require(live(),"连接已断开。");started=true;
                    if(now.Dir)Directory.Delete(now.P,false);else File.Delete(now.P);
                }
                var r=Result(path);r["removed_files"]=plan.Files;r["removed_directories"]=plan.Directories;
                r["bytes"]=plan.Bytes;return r;
            });
        }catch{
            if(started)throw new InvalidOperationException("操作中断，部分项目可能已永久删除，请先核对目录。");
            throw;
        }
    }
}
}
