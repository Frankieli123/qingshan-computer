using System;
using System.Collections.Generic;
using System.IO;
using System.Text;
using Map = System.Collections.Generic.Dictionary<string,object>;

namespace Qingshan {
internal static class FileTests {
    [System.Runtime.InteropServices.DllImport("libc",EntryPoint="symlink")]
    static extern int MakeLink(string source,string dest);
    [System.Runtime.InteropServices.DllImport("kernel32.dll",CharSet=System.Runtime.InteropServices.CharSet.Unicode)]
    static extern bool CreateHardLink(string target,string source,IntPtr attrs);
    static int count;
    static void Assert(bool ok,string message){if(!ok)throw new Exception(message);count++;}
    static void Refuse(Action op,string message){
        try{op();}catch(InvalidOperationException){count++;return;}
        throw new Exception("not refused: "+message);
    }
    static Map Args(string path,params object[] pairs){
        var m=new Map{{"path",path}};
        for(int i=0;i<pairs.Length;i+=2)m.Add((string)pairs[i],pairs[i+1]);
        return m;
    }
    static Map Save(Files f,string path,string text,string version="new") {
        return f.Call("win_write",Args(path,"expected_version",version,"content",text));
    }
    static string Version(Files f,string path,string name){
        foreach(var e in (Map[])f.Call("win_list",Args(path))["entries"])if((string)e["name"]==name)return (string)e["version"];
        throw new Exception("name missing "+name);
    }
    public static void Run(){
        count=0;
        string d=Path.Combine(Path.GetTempPath(),"qst-"+Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(d);
        // Temp is under AppData on normal Windows installations. Use a newly
        // generated directory in Documents when the former is excluded.
        if(!Files.AcceptRoot(d)&&Path.DirectorySeparatorChar=='\\'){
            Directory.Delete(d);
            d=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments),"qst-"+Guid.NewGuid().ToString("N"));
            Directory.CreateDirectory(d);
        }
        try {
            Assert(Files.AcceptRoot(d),"root rejected");
            string alias="我的文件",path=alias+"/文稿.txt";
            var roots=new Dictionary<string,string>{{alias,d}};
            using(var f=new Files(roots,true)){
                Assert(((Map[])f.Call("win_list",new Map())["entries"]).Length==1,"alias");
                foreach(var bad in new[]{"../oops.txt","foo/../notes.txt","x\\test.txt","/etc/passwd","name.txt:ads","x.txt.","a. ","a~1.txt","AUX.txt","Com¹.log","Nul .pdf","x\u202e.txt","AppData","cookies","x.cmd","a.bat.txt","a.exe","file.ps1","password.txt","密钥.txt",".env",".ssh","x.lnk","autorun.inf","conout$.txt","ntuser.dat","settings.json","x.lnk.txt","launch.js"}){
                    string invalid=alias+"/"+bad;
                    Refuse(()=>Save(f,invalid,"dummy"),bad+" write");
                    Refuse(()=>f.Call("win_mkdir",Args(invalid)),bad+" mkdir");
                }
                Refuse(()=>Save(f,path,"MZboot"),"binary signature");
                Refuse(()=>Save(f,path,"#!/bin/echo"),"interpreter signature");
                Refuse(()=>Save(f,alias+"/app.config","x"),"config");
                Refuse(()=>f.Call("win_list",Args(alias+"/..")),"escape");
                var newFile=Save(f,path,"你好");
                string link=Path.Combine(d,"link.txt");
                bool linked=Path.DirectorySeparatorChar=='/'?MakeLink(Path.Combine(d,"文稿.txt"),link)==0:CreateHardLink(link,Path.Combine(d,"文稿.txt"),IntPtr.Zero);
                if(linked) {
                    try{
                        Refuse(()=>f.Call("win_read",Args(alias+"/link.txt")),"link read");
                        Refuse(()=>Save(f,alias+"/link.txt","new"),"link collision");
                        Refuse(()=>f.Preview(alias+"/link.txt",(string)newFile["version"]),"link purge");
                    }finally{File.Delete(link);}
                }
                if(Path.DirectorySeparatorChar=='/') {
                    string sub=Path.Combine(d,"direct");
                    Directory.CreateDirectory(sub);
                    var indirect=Path.Combine(d,"indirect");
                    Assert(MakeLink(sub,indirect)==0,"directory link");
                    try{
                        Assert(!Files.AcceptRoot(indirect),"linked root");
                        Refuse(()=>Save(f,alias+"/indirect/test.txt","data"),"linked directory");
                        Assert(!File.Exists(Path.Combine(sub,"test.txt")),"link followed");
                    }finally{File.Delete(indirect);}
                }
                var v=(string)newFile["version"];
                Assert((string)f.Call("win_read",Args(path))["content"]=="你好","UTF-8");
                Refuse(()=>Save(f,path,"x"),"new collision");
                Refuse(()=>Save(f,path,"x","wrong"),"stale write");
                var replaced=Save(f,path,"replacement",v);
                Refuse(()=>f.Call("win_delete",Args(path,"expected_version",v)),"stale delete");
                var soft=f.Call("win_delete",Args(path,"expected_version",replaced["version"]));
                Assert(!File.Exists(Path.Combine(d,"文稿.txt")),"soft delete");
                var restored=f.Call("win_restore",Args(path,"backup_id",replaced["backup_id"]));
                Assert((string)f.Call("win_read",Args(path))["content"]=="你好","restore");
                Refuse(()=>f.Call("win_restore",Args(path,"backup_id",soft["backup_id"])),"restore collision");
                Refuse(()=>f.Call("win_restore",Args(alias+"/other.txt","backup_id",soft["backup_id"])),"other leaf");
                Refuse(()=>f.Call("win_move",Args(path,"expected_version",restored["version"],"destination",alias+"/x.pdf")),"type change");
                string target=alias+"/移动.txt";
                f.Call("win_move",Args(path,"expected_version",restored["version"],"destination",target));
                Assert((string)f.Call("win_read",Args(target))["content"]=="你好","rename");
                var pending=f.Call("win_write",Args(path,"content","第一段","expected_version","new","final",false));
                Refuse(()=>f.Call("win_read",Args(path)),"unfinished");
                Refuse(()=>f.Call("win_write",Args(path,"content","第二段","expected_version","new","upload_id",pending["upload_id"],"offset",1)),"wrong offset");
                f.Call("win_write",Args(path,"content","第二段","expected_version","new","upload_id",pending["upload_id"],"offset",pending["next_offset"]));
                Assert((string)f.Call("win_read",Args(path))["content"]=="第一段第二段","chunks");
                string bpath=alias+"/test.png";
                f.Call("win_write",Args(bpath,"content","AP8AAQ==","encoding","base64","expected_version","new"));
                Assert((string)f.Call("win_read",Args(bpath))["content"]=="AP8AAQ==","base64");
                File.WriteAllText(Path.Combine(d,"big.txt"),new string('a',131071)+"文",new UTF8Encoding(false));
                var a=f.Call("win_read",Args(alias+"/big.txt"));
                Assert((long)a["next_offset"]==131071,"utf8 offset");
                var b=f.Call("win_read",Args(alias+"/big.txt","offset",a["next_offset"],"version",a["version"]));
                Assert((string)b["content"]=="文"&&b["next_offset"]==null,"utf8 second part");
                Refuse(()=>f.Call("win_read",Args(alias+"/big.txt","offset",131071)),"missing version");
                string folder=alias+"/一组";f.Call("win_mkdir",Args(folder));
                Save(f,folder+"/a.txt","1");
                Save(f,folder+"/b.txt","2");
                string dirV=Version(f,alias,"一组");
                Refuse(()=>f.Call("win_delete",Args(folder,"expected_version",dirV)),"nonempty");
                var plan=f.Preview(folder,dirV);
                Assert((int)plan["files"]==2&&(long)plan["bytes"]==2,"plan");
                Refuse(()=>f.Purge(folder,dirV,plan,()=>false),"revoked");
                File.WriteAllText(Path.Combine(d,"一组","b.txt"),"changed");
                Refuse(()=>f.Purge(folder,dirV,plan,()=>true),"changed plan");
                Assert(File.Exists(Path.Combine(d,"一组","a.txt")),"stale plan applied");
                dirV=Version(f,alias,"一组");
                f.Purge(folder,dirV,f.Preview(folder,dirV),()=>true);
                Assert(!Directory.Exists(Path.Combine(d,"一组")),"purge");
                Refuse(()=>f.Preview(alias,"new"),"root");
                var pendingSingle=f.Preview(path,Version(f,alias,"文稿.txt"));
                string expectedV=Version(f,alias,"文稿.txt");
                int tick=0;
                Refuse(()=>f.Purge(path,expectedV,pendingSingle,()=>++tick<3),"lost confirmation before unlink");
                Assert(File.Exists(Path.Combine(d,"文稿.txt")),"revoked file was deleted");
                var one=Save(f,alias+"/single.txt","single");
                var oneV=(string)one["version"];
                var preview=f.Preview(alias+"/single.txt",oneV);
                f.Purge(alias+"/single.txt",oneV,preview,()=>true);
                Assert(!File.Exists(Path.Combine(d,"single.txt")),"single delete");
                Refuse(()=>f.Call("win_list",Args(alias+"/.qingshan-recovery")),"direct access to recovery");
                f.Call("win_mkdir",Args(alias+"/more"));
                for(int i=0;i<201;i++)File.WriteAllText(Path.Combine(d,"more","row"+i+".txt"),"");
                File.WriteAllText(Path.Combine(d,"more",".hidden"),"");
                Assert(((Map[])f.Call("win_list",Args(alias+"/more"))["entries"]).Length==200,"page1");
                Assert(((Map[])f.Call("win_list",Args(alias+"/more","start",200))["entries"]).Length==1,"page2");
                Refuse(()=>f.Preview(alias+"/more",Version(f,alias,"more")),"hidden child");
            }
            using(var ro=new Files(roots,false)){
                Refuse(()=>Save(ro,alias+"/ro.txt","denied"),"read-only write");
                Refuse(()=>ro.Preview(path,Version(ro,alias,"文稿.txt")),"read-only preview");
                Assert((string)ro.Call("win_read",Args(path))["content"]=="第一段第二段","read-only read");
            }
            Console.WriteLine("PASS file operations ({0} assertions)",count);
        }finally{Directory.Delete(d,true);}
    }
#if FILE_TEST_MAIN
    public static void Main(){Run();}
#endif
}
}
