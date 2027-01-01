// Visual components shared by the Windows dashboard and the device review dialog.
using System;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Windows.Forms;
namespace Qingshan {
internal static class Pine {
    internal static readonly Color Paper=Color.FromArgb(244,247,245), Ink=Color.FromArgb(17,59,55),
        Pale=Color.FromArgb(231,242,236), Line=Color.FromArgb(219,229,223), Muted=Color.FromArgb(80,105,99);
    internal static GraphicsPath Round(RectangleF r,float radius) {
        float d=Math.Min(Math.Min(r.Width,r.Height),radius*2);
        var p=new GraphicsPath();
        p.AddArc(r.Left,r.Top,d,d,180,90);p.AddArc(r.Right-d,r.Top,d,d,270,90);
        p.AddArc(r.Right-d,r.Bottom-d,d,d,0,90);p.AddArc(r.Left,r.Bottom-d,d,d,90,90);p.CloseFigure();
        return p;
    }
    internal static void Box(Graphics g,int x,int y,int w,int h,Color fill,int curve=12,bool edge=true) {
        using(var b=new SolidBrush(fill))using(var p=Round(new RectangleF(x,y,w,h),curve)){
            g.FillPath(b,p);if(edge)using(var pen=new Pen(Line))g.DrawPath(pen,p);
        }
    }
    static void Ridge(Graphics g,Color c,params int[] a){
        var pts=new Point[a.Length/2];
        for(int i=0;i<pts.Length;i++)pts[i]=new Point(a[2*i],a[2*i+1]);
        using(var b=new SolidBrush(c))g.FillPolygon(b,pts);
    }
    internal static void Landscape(Graphics g,int width,int height) {
        using(var brush=new SolidBrush(Ink))g.FillRectangle(brush,0,0,width,height);
        var state=g.Save();
        g.SetClip(new Rectangle(0,0,width,height));g.TranslateTransform(width-490,height-96);
        using(var mist=new LinearGradientBrush(new Point(0,0),new Point(490,0),Ink,Color.FromArgb(72,126,111)))
            g.FillRectangle(mist,0,0,490,96);
        using(var halo=new SolidBrush(Color.FromArgb(40,248,224,145)))g.FillEllipse(halo,315,8,55,55);
        using(var sun=new SolidBrush(Color.FromArgb(250,214,151)))g.FillEllipse(sun,323,16,39,39);
        Ridge(g,Color.FromArgb(166,194,167),87,96,166,64,191,63,231,38,259,53,294,36,343,64,374,45,387,44,420,26,454,44,490,32,494,98);
        Ridge(g,Color.FromArgb(100,155,132),71,96,169,54,209,68,245,59,261,60,294,74,348,52,373,62,422,40,441,47,496,18,500,98);
        Ridge(g,Color.FromArgb(53,113,99),38,96,132,66,158,72,213,57,278,82,315,73,353,80,428,53,451,61,495,44,498,98);
        Ridge(g,Color.FromArgb(29,84,76),12,96,137,77,155,83,191,73,235,86,252,84,326,94,432,68,444,70,492,54,496,98);
        Ridge(g,Ink,-5,97,-5,70,49,81,96,75,142,84,170,82,233,91,273,97,346,90,384,81,400,85,454,69,500,75,500,104,-5,105);
        foreach(int[] t in new[]{new[]{385,70,13},new[]{401,65,25},new[]{419,60,23},new[]{432,66,15},new[]{454,43,33},new[]{467,55,23},new[]{482,38,45}}){
            int x=t[0],y=t[1],h=t[2],r=h/4;
            Ridge(g,Ink,x,y,x-r,y+h/2,x-r/2,y+h/2,x-r-2,y+h*3/4,x-r/2,y+h*3/4,x-r-4,y+h,x+r+4,y+h,x+r/2,y+h*3/4,x+r+2,y+h*3/4,x+r/2,y+h/2,x+r,y+h/2);
        }
        using(var pen=new Pen(Ink,1.3f))foreach(var pt in new[]{new Point(257,24),new Point(280,17),new Point(274,31)}){
            int x=pt.X,y=pt.Y;
            g.DrawBezier(pen,x-6,y-2,x-3,y-2,x-1,y-1,x,y+1);
            g.DrawBezier(pen,x,y+1,x+1,y-2,x+3,y-3,x+6,y-3);
        }
        using(var fade=new LinearGradientBrush(new Point(-1,0),new Point(134,0),Ink,Color.FromArgb(0,Ink)))
            g.FillRectangle(fade,0,0,133,96);
        g.Restore(state);
    }
    internal static void Folder(Graphics g,int x,int y) {
        var save=g.Save();g.TranslateTransform(x,y);
        Box(g,1,0,15,14,Color.FromArgb(65,130,108),3,false);
        Box(g,1,4,31,20,Color.FromArgb(65,130,108),3,false);
        Box(g,3,7,27,15,Color.White,2,false);
        Box(g,1,10,33,16,Color.FromArgb(129,186,152),3,false);
        g.Restore(save);
    }
}
internal sealed class ConnectionBadge:Label {
    internal ConnectionBadge(){
        SetStyle(ControlStyles.UserPaint|ControlStyles.OptimizedDoubleBuffer|ControlStyles.SupportsTransparentBackColor,true);
        AutoSize=false;BackColor=Color.Transparent;ForeColor=Color.White;
    }
    protected override void OnPaint(PaintEventArgs e){
        var g=e.Graphics;
        g.SmoothingMode=SmoothingMode.AntiAlias;
        bool ok=Text.StartsWith("已连接")||Text=="已通过";
        bool error=Text.Contains("失败")||Text=="未通过";
        float mul=Width/160f;
        int w=Math.Min(Width-2,TextRenderer.MeasureText(Text,Font).Width+(int)(37*mul));
        using(var path=Pine.Round(new RectangleF(1,1,w,Height-2),Height/2-1)){
            using(var bg=new SolidBrush(Color.FromArgb(42,87,79)))g.FillPath(bg,path);
            using(var pen=new Pen(Color.FromArgb(73,112,101)))g.DrawPath(pen,path);
        }
        Color dot=ok?Color.FromArgb(152,235,184):error?Color.FromArgb(254,172,137):Color.FromArgb(242,211,155);
        using(var d=new SolidBrush(dot))g.FillEllipse(d,13*mul,(Height-7*mul)/2,7*mul,7*mul);
        int start=(int)(25*mul);
        TextRenderer.DrawText(g,Text,Font,new Rectangle(start,0,Math.Max(1,w-start-6),Height),
            ForeColor,TextFormatFlags.VerticalCenter|TextFormatFlags.SingleLine|TextFormatFlags.EndEllipsis|TextFormatFlags.NoPrefix);
    }
}
internal sealed class AccessOption:RadioButton {
    bool hover;
    internal AccessOption(){SetStyle(ControlStyles.UserPaint|ControlStyles.OptimizedDoubleBuffer|ControlStyles.ResizeRedraw,true);}
    protected override void OnMouseEnter(EventArgs e){hover=true;Invalidate();base.OnMouseEnter(e);}
    protected override void OnMouseLeave(EventArgs e){hover=false;Invalidate();base.OnMouseLeave(e);}
    protected override void OnCheckedChanged(EventArgs e){base.OnCheckedChanged(e);Invalidate();}
    protected override void OnPaint(PaintEventArgs e){
        var g=e.Graphics;g.SmoothingMode=SmoothingMode.AntiAlias;
        g.Clear(Color.White);
        Color color=Checked?(Enabled?Surface.teal:Pine.Muted):(hover&&Enabled?Color.FromArgb(215,236,226):Pine.Pale);
        Pine.Box(g,0,0,Width-1,Height-1,color,8,false);
        var area=ClientRectangle;
        if(Checked){
            float u=Height/36f;
            float x=(Width-TextRenderer.MeasureText(g,Text,Font).Width-19*u)/2;
            using(var p=new Pen(Color.White,2*u)){
                p.StartCap=p.EndCap=LineCap.Round;
                g.DrawLines(p,new[]{new PointF(x,18*u),new PointF(x+4*u,22*u),new PointF(x+12*u,14*u)});
            }
            int off=(int)(18*u);area.X+=off;area.Width-=off;
        }
        TextRenderer.DrawText(g,Text,Font,area,Checked?Color.White:Pine.Ink,TextFormatFlags.HorizontalCenter|TextFormatFlags.VerticalCenter|TextFormatFlags.NoPrefix);
        if(Focused&&ShowFocusCues)ControlPaint.DrawFocusRectangle(g,new Rectangle(4,4,Width-9,Height-9),ForeColor,color);
    }
}
internal sealed class PineButton:Button {
    internal Color Surround=Color.White;
    bool hover,down;
    internal PineButton(){SetStyle(ControlStyles.UserPaint|ControlStyles.OptimizedDoubleBuffer|ControlStyles.ResizeRedraw,true);}
    protected override void OnMouseEnter(EventArgs e){hover=true;Invalidate();base.OnMouseEnter(e);}
    protected override void OnMouseLeave(EventArgs e){hover=down=false;Invalidate();base.OnMouseLeave(e);}
    protected override void OnMouseDown(MouseEventArgs e){down=true;Invalidate();base.OnMouseDown(e);}
    protected override void OnMouseUp(MouseEventArgs e){down=false;Invalidate();base.OnMouseUp(e);}
    protected override void OnPaint(PaintEventArgs e){
        var g=e.Graphics;g.SmoothingMode=SmoothingMode.AntiAlias;
        g.Clear(Surround);
        Color fill=Enabled?BackColor:Color.FromArgb(240,244,242);
        if(Enabled&&down)fill=ControlPaint.Dark(fill,.08f);
        else if(Enabled&&hover)fill=fill.GetBrightness()>.78?Color.FromArgb(217,236,227):ControlPaint.Light(fill,.12f);
        Pine.Box(g,0,0,Width-1,Height-1,fill,8,false);
        TextRenderer.DrawText(g,Text,Font,ClientRectangle,Enabled?ForeColor:Color.FromArgb(120,140,135),
            TextFormatFlags.HorizontalCenter|TextFormatFlags.VerticalCenter|TextFormatFlags.SingleLine|TextFormatFlags.EndEllipsis|TextFormatFlags.NoPrefix);
        if(Focused&&ShowFocusCues)ControlPaint.DrawFocusRectangle(g,new Rectangle(4,4,Width-9,Height-9),ForeColor,fill);
    }
}
}
