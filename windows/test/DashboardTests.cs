using System;
using System.IO;
using System.Linq;
using System.Drawing;
using System.Windows.Forms;
using System.Collections.Generic;
namespace Qingshan {
internal static class DashboardTests {
    static void Check(bool state,string text){if(!state)throw new Exception(text);}
    static void Snapshot(Form page,string name){
        page.ActiveControl=null;Application.DoEvents();page.Refresh();Application.DoEvents();
        Check(page.Controls.OfType<TextBox>().All(t=>t.Text.Length==0),"only empty test inputs");
        var area=page.ClientRectangle;
        foreach(Control c in page.Controls){
            if(!c.Visible)continue;
            Check(c.Left>=0&&c.Top>=0&&c.Right<=area.Right&&c.Bottom<=area.Bottom,"layout: "+c.Name+" "+c.GetType()+" "+c.Bounds);
        }
        using(var image=new Bitmap(page.Width,page.Height)){
            page.DrawToBitmap(image,new Rectangle(Point.Empty,page.Size));
            var offset=page.PointToScreen(Point.Empty);
            Rectangle region=new Rectangle(offset.X-page.Left,offset.Y-page.Top,area.Width,area.Height);
            if(!new Rectangle(0,0,image.Width,image.Height).Contains(region))region=area;
            using(var crop=image.Clone(region,image.PixelFormat))crop.Save(Path.Combine("build",name+".png"),System.Drawing.Imaging.ImageFormat.Png);
        }
    }
    internal static void Capture(){
        Application.EnableVisualStyles();Application.SetCompatibleTextRenderingDefault(false);
        Check(Dashboard.StartWithCenter(false,false),"new installation");
        Check(!Dashboard.StartWithCenter(true,false),"existing direct connection");
        Check(Dashboard.StartWithCenter(true,true)&&Dashboard.StartWithCenter(false,true),"existing center binding");
        using(var app=new Dashboard()){
            app.Show();Application.DoEvents();
            Func<string,Button> button=(s)=>app.Controls.OfType<Button>().Single(c=>c.Text==s&&c.Visible);
            Check(!app.Controls.OfType<TextBox>().Any(c=>c.Visible),"center hides direct fields");
            Check(button("连接管理中心").Enabled,"center primary");
            Snapshot(app,"home");
            button("OpenAI 隧道").PerformClick();Application.DoEvents();
            Check(app.Controls.OfType<TextBox>().Count(c=>c.Visible)==2&&button("连接 OpenAI").Enabled,"direct route");
            Check(app.Controls.OfType<TextBox>().Count(c=>c.UseSystemPasswordChar)==1,"secret masked");
            Snapshot(app,"direct");
            button("晴山管理中心").PerformClick();Application.DoEvents();
            Check(!app.Controls.OfType<TextBox>().Any(c=>c.Visible),"center hides direct fields again");
            Check(app.Controls.OfType<RadioButton>().Single(c=>c.Text=="只读").Checked,"read only");
            var field=typeof(Dashboard).GetField("paths",System.Reflection.BindingFlags.Instance|System.Reflection.BindingFlags.NonPublic);
            var sample=(Dictionary<string,string>)field.GetValue(app);
            sample.Add("位置1",@"D:\项目\示例文档");
            sample.Add("位置2",@"D:\项目\产品图片");
            typeof(Dashboard).GetMethod("Display",System.Reflection.BindingFlags.Instance|System.Reflection.BindingFlags.NonPublic).Invoke(app,null);
            var list=app.Controls.OfType<ListBox>().Single();
            list.SelectedIndex=0;
            button("移除选中").PerformClick();Application.DoEvents();
            Check(sample.Count==1&&sample.ContainsKey("位置2"),"remove only selected");
            app.Controls.OfType<RadioButton>().Single(b=>b.Text=="完全读写").PerformClick();
            Snapshot(app,"selected");
            button("清空列表").PerformClick();Application.DoEvents();
            Check(sample.Count==0&&!list.Visible,"empty location list");
            using(var review=new CenterDialog(new Dictionary<string,string>{{"位置1",@"D:\项目\示例文档"}},false,true,false)){
                review.Show(app);Application.DoEvents();Snapshot(review,"binding");
                Check(review.Controls.OfType<TextBox>().Any(c=>c.UseSystemPasswordChar&&c.MaxLength==24),"code masked");
                Check(review.AcceptButton==review.CancelButton,"safe default");
                review.Close();
            }
            app.Close();
        }
        Console.WriteLine("PASS Center route, direct route, masked inputs, layout bounds, screenshots");
    }
}
}
