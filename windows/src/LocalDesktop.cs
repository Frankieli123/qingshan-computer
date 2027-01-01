using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Diagnostics;
using System.Text.RegularExpressions;
using Map=System.Collections.Generic.Dictionary<string,object>;

namespace Qingshan {
// Only built-in programs. No process IDs, executables, shortcuts or command lines are accepted.
internal sealed partial class LocalDesktop {
    [DllImport("user32.dll")] static extern bool IsWindowEnabled(IntPtr h);
    [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr h);
    [DllImport("user32.dll")] static extern IntPtr GetLastActivePopup(IntPtr h);
    [DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr h);
    [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] static extern bool IsWindow(IntPtr h);
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h,out uint pid);
    [DllImport("user32.dll")] static extern bool PostMessage(IntPtr h,uint m,IntPtr w,IntPtr l);
    const string Changed="窗口已变化、匹配不唯一或正在等待本人处理。请在本机确认目标后重新观察。";
    sealed class Window {
        internal string Key,Title,App;internal List<Part> Parts; internal int Pid;internal IntPtr Handle;internal long Start;
        internal Stopwatch Age=Stopwatch.StartNew();
    }
    Window observed,candidate;
    static void Need(bool ok){if(!ok)throw new InvalidOperationException(Changed);}
    static string AppName(string key){return key=="notepad"?"记事本":"计算器";}
    static string SystemExe(string name){return Path.Combine(Environment.SystemDirectory,name+".exe");}
    static bool SafeTitle(string t){return !String.IsNullOrWhiteSpace(t)&&t.Length<=300&&!Regex.IsMatch(t,@"[\p{C}\p{Zl}\p{Zp}]|password|passcode|口令|密码|凭据|密钥",RegexOptions.IgnoreCase);}
    internal static bool Validate(string name,Map a){
        if(name=="web_open"){
            if(a.ContainsKey("path")!=a.ContainsKey("expected_version"))return false;
            var url=(string)a["url"];Uri u;
            return Regex.IsMatch(url,@"\Ahttps://(?:[a-z0-9][a-z0-9-]{0,62}\.)+[a-z]{2,24}(?::443)?(?:/[a-z0-9._~%/-]*)?\z",RegexOptions.IgnoreCase|RegexOptions.CultureInvariant)
                &&Uri.TryCreate(url,UriKind.Absolute,out u)&&u.HostNameType==UriHostNameType.Dns&&!u.IsLoopback&&!Regex.IsMatch(u.Host,@"\.(local|localhost|invalid|internal|test|lan|home|onion)$",RegexOptions.IgnoreCase);
        }
        if(name=="desktop_open")return (string)a["action"]=="launch"?a.Count==2&&a.ContainsKey("app"):a.Count==3&&a.ContainsKey("path")&&a.ContainsKey("expected_version");
        if(name=="install_assist")return Regex.IsMatch((string)a["app_name"],@"\A[\p{L}\p{N}][\p{L}\p{N} .+_-]{0,79}\z");
        if(name=="window_act"){
            var action=(string)a["action"];
            if(action=="insert")return Convert.ToInt32(a["element"])>0&&a.ContainsKey("text")&&!Regex.IsMatch((string)a["text"],@"[\p{C}\p{Zl}\p{Zp}]");
            return !a.ContainsKey("text")&&((action=="press")==(Convert.ToInt32(a["element"])>0));
        }
        return name=="window_inspect";
    }
    static Window Find(string key){
        var results=new List<Window>();
        string[] names=key=="notepad"?new[]{"notepad"}:new[]{"calculatorapp","calculator","calc"};
        foreach(var n in names)foreach(var proc in Process.GetProcessesByName(n))using(proc){
            try{
                var h=proc.MainWindowHandle;
                if(h==IntPtr.Zero||!IsWindowVisible(h))continue;
                var exe=proc.MainModule.FileName;
                var app=key=="notepad"?"Microsoft.WindowsNotepad_":"Microsoft.WindowsCalculator_";
                string baseDir=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles),"WindowsApps");
                if(!exe.Equals(SystemExe(key=="notepad"?"notepad":"calc"),StringComparison.OrdinalIgnoreCase)
                    &&!exe.StartsWith(Path.Combine(baseDir,app),StringComparison.OrdinalIgnoreCase))continue;
                uint pid;
                if(GetWindowThreadProcessId(h,out pid)==0||pid!=proc.Id)continue;
                string title=proc.MainWindowTitle;
                if(!SafeTitle(title)||!IsWindowEnabled(h)||GetLastActivePopup(h)!=h)continue;
                results.Add(new Window{Key=Guid.NewGuid().ToString("N"),App=key,Pid=proc.Id,Handle=h,Title=title,Start=proc.StartTime.ToUniversalTime().Ticks});
            }catch(System.ComponentModel.Win32Exception){}catch(InvalidOperationException){}
        }
        Need(results.Count==1);
        return results[0];
    }
    static void Same(Window w){
        Need(w!=null&&w.Age.Elapsed.TotalSeconds<120);
        var v=Find(w.App);
        Need(v.Pid==w.Pid&&v.Start==w.Start&&v.Handle==w.Handle&&v.Title==w.Title);
    }
    internal Map Plan(string name,Map a,Files files){
        switch(name){
            case "web_open":
                string file=null;
                if(a.ContainsKey("path"))file=(string)files.Document(new Map(a){{"action","reveal"}},null)["path"];
                return Json.Obj("label","打开网页","path",a["url"]+(file==null?"":Environment.NewLine+"同时定位文件 "+file),"file",file,
                    "note","将把这个网址交给默认浏览器，页面内容未验证，不上传文件。");
            case "desktop_open":
                if((string)a["action"]=="launch")return Json.Obj("label","打开应用","path",AppName((string)a["app"]),"note","仅启动指定的系统应用。");
                return files.Document(a,null);
            case "install_assist":return Json.Obj("label","打开 Microsoft Store","path","希望安装的应用名称  "+a["app_name"],"note","请自行在商店搜索并核对发布者，未安装任何程序。");
            case "window_inspect":
                observed=null;candidate=Find((string)a["app"]);
                bool image=Object.Equals(Json.Get(a,"image"),true);
                return Json.Obj("label",image?"共享单个窗口截图和控件":"共享窗口标题和控件","path",AppName(candidate.App)+" · "+candidate.Title,"note",image?"将把此窗口可见内容以一张图片返回给客户端，可能包含未保存的内容。请先核对窗口。":"只返回窗口标题和可操作的控件，不截图、不读取正文。");
            case "window_act":
                var w=observed;Need(w!=null&&w.Key==(string)a["snapshot"]);observed=null;candidate=w;Same(w);
                if(Convert.ToInt32(a["element"])!=0){
                    var target=Selected(w,a);
                    bool input=target.Action=="insert";
                    if(input)Need(Editor(w).Identity==target.Identity);
                    return Json.Obj("label",input?"在记事本插入一段文字":"按下计算器按钮","path",AppName(w.App)+" · "+w.Title+
                        Environment.NewLine+target.Label+(input?Environment.NewLine+(string)a["text"]:""),
                        "note",input?"请完整核对输入内容。只在当前光标位置插入，不保存，不发送。":"只按所示按钮一次。执行后需重新核对结果。");
                }
                return Json.Obj("label",(string)a["action"]=="raise"?"激活窗口":"请求关闭整个窗口","path",AppName(w.App)+" · "+w.Title,"note","仅针对该窗口。关闭可能影响全部标签页，保存提示请本人处理。");
            default:throw new InvalidOperationException(Changed);
        }
    }
    static void Launch(string exe,string args,bool useDefault,Func<bool> active){
        if(!active())throw new OperationCanceledException();
        using(var started=Process.Start(new ProcessStartInfo(exe,args){UseShellExecute=useDefault,WorkingDirectory=Environment.SystemDirectory})){ }
    }
    internal Map Apply(string name,Map a,Map preview,Files files,Func<bool> active){
        if(!active())throw new OperationCanceledException();
        var next=Json.Obj("note","仅交给本机处理，请核对实际结果。","completed",false);
        switch(name){
            case "install_assist":Launch("ms-windows-store://home","",true,active);break;
            case "web_open":
                var steps=new List<Map>();
                if(a.ContainsKey("path")){
                    files.Document(new Map(a){{"action","reveal"}},p=>{
                        Need(p==(string)preview["file"]);
                        Launch(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Windows),"explorer.exe"),"/select,\""+p+"\"",false,active);
                    });
                    steps.Add(Json.Obj("action","reveal","state","handed_off","path",a["path"],"version",a["expected_version"]));
                }
                next["steps"]=steps;next["uploaded"]=false;next["web_verified"]=false;
                try{Launch((string)a["url"],"",true,active);}
                catch(System.ComponentModel.Win32Exception){next["ok"]=false;next["error"]="网页未成功交接，请核对已完成步骤。";return next;}
                steps.Add(Json.Obj("action","open_url","state","handed_off","expected_url",a["url"]));break;
            case "desktop_open":
                var action=(string)a["action"];
                if(action=="launch"){
                    string app=(string)a["app"];
                    Launch(SystemExe(app=="notepad"?"notepad":"calc"),"",false,active);
                    for(int i=0;i<8&&active();i++){
                        try{
                            var current=Find(app);
                            if(GetForegroundWindow()==current.Handle){
                                Same(current);
                                if(GetForegroundWindow()==current.Handle&&active())
                                    return Json.Obj("app",app,"verified","foreground","completed",true);
                            }
                        }catch(InvalidOperationException){}
                        System.Threading.Thread.Sleep(160);
                    }
                }
                else files.Document(a,p=>{
                    Need(p==(string)preview["path"]);
                    if(action=="open")Launch(SystemExe("notepad"),"\""+p+"\"",false,active);
                    else Launch(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Windows),"explorer.exe"),"/select,\""+p+"\"",false,active);
                });
                break;
            case "window_inspect":
                Same(candidate);if(!active())throw new OperationCanceledException();
                var inspection=Inspect(candidate,Object.Equals(Json.Get(a,"image"),true),active);
                observed=candidate;observed.Age.Restart();return inspection;
            case "window_act":
                Same(candidate);var h=candidate.Handle;
                if(!active())throw new OperationCanceledException();
                if(Convert.ToInt32(a["element"])!=0){
                    Interact(candidate,a,active);
                    next["note"]="已提交控件动作。请重新核对窗口，不要重复操作。";break;
                }
                if((string)a["action"]=="raise"){
                    if(SetForegroundWindow(h)&&GetForegroundWindow()==h)return Json.Obj("completed",true,"verified","foreground");
                }else{
                    Need(PostMessage(h,0x0010,IntPtr.Zero,IntPtr.Zero));
                    for(int i=0;i<12&&active()&&IsWindow(h);i++)System.Threading.Thread.Sleep(80);
                    if(!IsWindow(h))return Json.Obj("completed",true,"verified","window_closed");
                }
                break;
            default:throw new InvalidOperationException(Changed);
        }
        return next;
    }
}
}
