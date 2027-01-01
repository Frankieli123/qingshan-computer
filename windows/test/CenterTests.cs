using System;
using System.Collections.Generic;
using System.IO;
using Map=System.Collections.Generic.Dictionary<string,object>;

namespace Qingshan {
internal static class CenterTests {
    static void Check(bool value,string name){if(!value)throw new Exception("Center: "+name);}
    static Map Call(Protocol svc,string action,Map data,bool expect=true,bool grant=true){
        var r=CenterWire.Dispatch(svc,action,data,grant);
        Check(Object.Equals(r["ok"],expect),action);return r;
    }
    internal static void Run(){
        const string origin="https://example.test:9443";
        Check(CenterSlot.Normalize(origin+"/")==origin,"origin");
        foreach(var bad in new[]{"http://example.test","https://u:p@example.test","https://example.test/a","https://example.test#test","https://example.test/?p=1","https://example.test\\attack","https://example.test\n"}){
            bool blocked=false;try{CenterSlot.Normalize(bad);}catch(InvalidDataException){blocked=true;}
            Check(blocked,"invalid origin");
        }
        var dir=Path.Combine(Path.DirectorySeparatorChar=='\\'?Environment.GetFolderPath(Environment.SpecialFolder.UserProfile):Path.GetTempPath(),"qscenter-"+Guid.NewGuid().ToString("N"));
        const string name="样本",a="样本/a.txt",b="样本/b.txt";
        var roots=new Dictionary<string,string>{{name,dir}};
        var save=Json.Obj("path",a,"expected_version","new","content","示例");
        Directory.CreateDirectory(dir);
        try{
            using(var svc=new Protocol(roots,false,false,false,()=>true,(op,m,f)=>"cancel",s=>{})){
                Call(svc,"list",Json.Obj("path","."));
                Call(svc,"write",save,false);
            }
            using(var svc=new Protocol(roots,true,false,false,()=>true,(op,m,f)=>"cancel",s=>{})){
                Call(svc,"write",save,false,false);
                Call(svc,"mkdir",Json.Obj("path",name+"/新目录"));
                var created=Call(svc,"write",save);
                Call(svc,"write",save,false);
                Check((string)Call(svc,"read",Json.Obj("path",a))["content"]=="示例","roundtrip");
                Call(svc,"delete_permanently",Json.Obj("path",a,"expected_version",created["version"]),false);
                Call(svc,"delete",Json.Obj("path",a,"expected_version","stale"),false);
                var moved=Call(svc,"move",Json.Obj("path",a,"destination",b,"expected_version",created["version"]));
                var trashed=Call(svc,"delete",Json.Obj("path",b,"expected_version",moved["version"]));
                Call(svc,"restore",Json.Obj("path",b,"backup_id",trashed["backup_id"]));
                Check(File.ReadAllText(Path.Combine(dir,"b.txt"))=="示例","recovery");
                svc.Revoke();
                Call(svc,"list",new Map(),false);
            }
        }finally{Directory.Delete(dir,true);}
        Console.WriteLine("PASS center endpoint, dual grants, file operations, stale versions, recovery, stop");
    }
}
}
