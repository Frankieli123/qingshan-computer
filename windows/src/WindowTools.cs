using System;
using System.Linq;
using System.Text;
using System.Collections.Generic;
using System.Reflection;
using System.IO;
using System.Drawing;
using System.Drawing.Imaging;
using System.Runtime.InteropServices;
using System.Text.RegularExpressions;
using Map=System.Collections.Generic.Dictionary<string,object>;

namespace Qingshan {
internal sealed partial class LocalDesktop {
    sealed class Part {
        internal string Action,Label,Key,Identity;
        internal IntPtr Handle;
        internal Map Row(int n){return Json.Obj("element",n,"role",Action=="insert"?"TextArea":"Button","label",Label,"actions",new[]{Action});}
    }
    [StructLayout(LayoutKind.Sequential)] struct Rect {internal int left,top,right,bottom;}
    [DllImport("user32.dll")] static extern bool IsIconic(IntPtr h);
    [DllImport("user32.dll")] static extern bool GetClientRect(IntPtr h,out Rect r);
    [DllImport("user32.dll")] static extern bool PrintWindow(IntPtr h,IntPtr canvas,uint flags);
    internal static string EncodePreview(Bitmap source){
        double scale=Math.Min(1.0,1000.0/Math.Max(source.Width,source.Height));
        using(var preview=new Bitmap(source,Math.Max(1,(int)(source.Width*scale)),Math.Max(1,(int)(source.Height*scale)))){
            var first=preview.GetPixel(0,0).ToArgb();bool visible=false;
            for(int y=0;y<preview.Height&&!visible;y+=3)
                for(int x=0;x<preview.Width;x+=3)if(first!=preview.GetPixel(x,y).ToArgb()){visible=true;break;}
            if(!visible)throw new InvalidOperationException("本次没有取得有效窗口画面。请改用控件视图。");
            using(var m=new MemoryStream()){
                preview.Save(m,ImageFormat.Jpeg);
                if(m.Length>245760)throw new InvalidOperationException("窗口画面过大。请改用控件视图。");
                return Convert.ToBase64String(m.ToArray());
            }
        }
    }
    static string Picture(Window w,Func<bool> active){
        Rect r;Same(w);Need(!IsIconic(w.Handle));Need(GetClientRect(w.Handle,out r));
        Need(r.right>0&&r.bottom>0&&(long)r.right*r.bottom<=12000000&&r.right<=8192&&r.bottom<=8192);
        using(var bmp=new Bitmap(r.right,r.bottom,PixelFormat.Format24bppRgb)){
            using(var g=Graphics.FromImage(bmp)){
                var hdc=g.GetHdc();
                try{
                    if(!active())throw new OperationCanceledException();
                    Need(PrintWindow(w.Handle,hdc,1)); // PW_CLIENTONLY. There is no screen-copy fallback.
                } finally {g.ReleaseHdc(hdc);}
            }
            Same(w);if(!active())throw new OperationCanceledException();
            return EncodePreview(bmp);
        }
    }

    // Limit input to the focused, non-password document editor in the identified Notepad.
    [StructLayout(LayoutKind.Sequential)] struct Gui {
        internal uint cbSize,flags;internal IntPtr active,focus,capture,owner,move,caret;internal Rect rc;
    }
    [DllImport("user32.dll")] static extern bool GetGUIThreadInfo(uint id,ref Gui info);
    [DllImport("user32.dll")] static extern bool IsChild(IntPtr parent,IntPtr child);
    [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern int GetClassName(IntPtr h,StringBuilder s,int count);
    [DllImport("user32.dll",EntryPoint="GetWindowLongW")] static extern int Style(IntPtr h,int index);
    [DllImport("user32.dll",EntryPoint="SendMessageTimeoutW",CharSet=CharSet.Unicode)] static extern IntPtr SendText(IntPtr h,uint message,IntPtr w,string s,uint flags,uint ms,out IntPtr answer);
    static int Selection(IntPtr h){
        IntPtr value;Need(SendText(h,0x00b0,IntPtr.Zero,null,2,500,out value)!=IntPtr.Zero);
        uint bounds=unchecked((uint)value.ToInt64());
        Need(bounds!=UInt32.MaxValue&&(bounds&65535)==(bounds>>16)); // collapsed selection only
        return (int)(bounds&65535);
    }
    static Part Editor(Window w){
        uint pid;var thread=GetWindowThreadProcessId(w.Handle,out pid);
        Need(thread>0&&pid==w.Pid&&w.App=="notepad");
        var ui=new Gui{cbSize=(uint)Marshal.SizeOf(typeof(Gui))};
        Need(GetGUIThreadInfo(thread,ref ui)&&ui.active==w.Handle&&ui.focus!=IntPtr.Zero);
        var h=ui.focus;Need(IsChild(w.Handle,h)&&IsWindowVisible(h)&&IsWindowEnabled(h));
        Need(GetWindowThreadProcessId(h,out pid)==thread&&pid==w.Pid);
        var name=new StringBuilder(80);Need(GetClassName(h,name,80)>0);
        Need(new[]{"Edit","RichEditD2DPT","RICHEDIT50W"}.Contains(name.ToString(),StringComparer.OrdinalIgnoreCase));
        int style=Style(h,-16);Need((style&4)!=0&&(style&(0x20|0x800))==0);
        return new Part{Key="editor",Handle=h,Action="insert",Label="记事本正文",Identity=h+"@"+Selection(h)};
    }
    static readonly Dictionary<string,string> Basic=new Dictionary<string,string>{
        {"plusButton","+"},{"minusButton","−"},{"multiplyButton","×"},{"divideButton","÷"},
        {"equalButton","="},{"decimalSeparatorButton","."},{"clearButton","C"},{"backSpaceButton","退格"}};
    internal static string CalcName(string id){
        if(id==null)return null;
        if(Regex.IsMatch(id,@"\Anum[0-9]Button\z"))return id.Substring(3,1);
        string title;return Basic.TryGetValue(id,out title)?title:null;
    }
    static object Property(object obj,string name){return obj.GetType().GetProperty(name).GetValue(obj,null);}
    // Optional .NET Framework UIAutomationClient. Discovery failure leaves just the window actions.
    static List<Part> Buttons(Window w,Part desired,Func<bool> active){
        Need(w.App=="calculator");
        var library=Assembly.Load("UIAutomationClient, Version=4.0.0.0, Culture=neutral, PublicKeyToken=31bf3856ad364e35");
        var type=library.GetType("System.Windows.Automation.AutomationElement",true);
        var root=type.GetMethod("FromHandle").Invoke(null,new object[]{w.Handle});
        var walk=library.GetType("System.Windows.Automation.TreeWalker",true);
        var walker=walk.GetField("ControlViewWalker").GetValue(null);
        var first=walk.GetMethod("GetFirstChild",new[]{type});var next=walk.GetMethod("GetNextSibling",new[]{type});
        var q=new Queue<object>();q.Enqueue(root);int budget=300;
        var found=new List<Part>();object target=null;
        var clock=System.Diagnostics.Stopwatch.StartNew();
        while(q.Count>0){
            if(!active())throw new OperationCanceledException();
            Need(clock.Elapsed.TotalSeconds<4);
            var current=q.Dequeue();
            for(var child=first.Invoke(walker,new[]{current});child!=null;child=next.Invoke(walker,new[]{child})){
                Need(--budget>=0);q.Enqueue(child);
                var info=Property(child,"Current");
                if((int)Property(info,"ProcessId")!=w.Pid||(bool)Property(info,"IsOffscreen")||!(bool)Property(info,"IsEnabled")||(bool)Property(info,"IsPassword"))continue;
                string key=(string)Property(info,"AutomationId");var label=CalcName(key);if(label==null)continue;
                if((int)Property(Property(info,"ControlType"),"Id")!=50000)continue;
                var seq=(int[])type.GetMethod("GetRuntimeId").Invoke(child,null);
                Need(seq!=null&&seq.Length!=0&&!found.Any(t=>t.Key==key));
                var part=new Part{Key=key,Action="press",Identity=String.Join(".",seq),Label=label};
                found.Add(part);
                if(desired!=null&&desired.Key==key&&desired.Identity==part.Identity)target=child;
            }
        }
        if(desired!=null){
            Need(target!=null);
            var invocation=library.GetType("System.Windows.Automation.InvokePattern",true);
            var pattern=invocation.GetField("Pattern").GetValue(null);
            var handler=type.GetMethod("GetCurrentPattern").Invoke(target,new[]{pattern});
            Same(w);if(!active())throw new OperationCanceledException();
            invocation.GetMethod("Invoke").Invoke(handler,null);
        }
        return found;
    }
    static Map Inspect(Window w,bool image,Func<bool> active){
        Same(w);var elements=new List<Map>{Json.Obj("element",0,"role","window","actions",new[]{"raise","close"})};
        bool limited=false;
        try{w.Parts=w.App=="notepad"?new List<Part>{Editor(w)}:Buttons(w,null,active);}
        catch(OperationCanceledException){throw;}
        catch(Exception){w.Parts=new List<Part>();limited=true;}
        foreach(var part in w.Parts)elements.Add(part.Row(elements.Count));
        var response=Json.Obj("app",w.App,"title",w.Title,"snapshot",w.Key,"expires_seconds",120,
            "elements",elements.ToArray(),"limited",limited||elements.Count==1,"completed",true);
        if(image)response["_image"]=Picture(w,active);
        Same(w);if(!active())throw new OperationCanceledException();return response;
    }
    static Part Selected(Window w,Map args){
        int index=Convert.ToInt32(args["element"])-1;
        Need(index>=0&&index<w.Parts.Count);var part=w.Parts[index];Need(part.Action==(string)args["action"]);return part;
    }
    static void Interact(Window w,Map args,Func<bool> active){
        var part=Selected(w,args);
        if(part.Action=="press"){Buttons(w,part,active);return;}
        Same(w);var field=Editor(w);
        Need(field.Identity==part.Identity&&field.Handle==part.Handle);
        if(!active())throw new OperationCanceledException();
        IntPtr ignored;Need(SendText(field.Handle,0x00c2,new IntPtr(1),(string)args["text"],2,900,out ignored)!=IntPtr.Zero);
    }
}
}
