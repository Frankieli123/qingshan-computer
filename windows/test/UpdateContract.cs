using System;
using System.IO;
using Map=System.Collections.Generic.Dictionary<string,object>;
namespace Qingshan {
internal static class UpdateContract {
    static void Reject(Action op){try{op();}catch(InvalidDataException){return;}throw new Exception("invalid feed accepted");}
    internal static void Run(){
        string name="Qingshan-Windows-4.10.0-Setup.exe";
        string url=Release.Project+"/releases/download/v4.10.0/"+name;
        var asset=Json.Obj("name",name,"state","uploaded","size",3,"browser_download_url",url,"digest","sha256:ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad");
        var meta=Json.Obj("tag_name","v4.10.0","draft",false,"prerelease",false,"assets",new object[]{asset});
        var ready=Release.Parse(Json.Parse(Json.Str(meta)));
        if(!ready.Newer||Release.ValidAsset(new Uri("https://github.com.example.org/asset"))||Release.ValidAsset(new Uri("http://release-assets.githubusercontent.com/bad")))throw new Exception("update policy");
        ready.Verify(new MemoryStream(new byte[]{97,98,99}));
        Reject(()=>ready.Verify(new MemoryStream(new byte[]{97,98,100})));
        Reject(()=>ready.Verify(new MemoryStream(new byte[]{97,98})));
        ready.Version="4.0.0";Reject(()=>ready.Verify(new MemoryStream(new byte[]{97,98,99})));
        meta["draft"]=true;Reject(()=>Release.Parse(meta));meta["draft"]=false;
        meta["prerelease"]=true;Reject(()=>Release.Parse(meta));meta["prerelease"]=false;
        asset["browser_download_url"]="https://example.org/"+name;Reject(()=>Release.Parse(meta));asset["browser_download_url"]=url;
        asset["digest"]="invalid";Reject(()=>Release.Parse(meta));
        Console.WriteLine("PASS updater version checks, official release source, pre-release exclusion, integrity and downgrade rejection");
    }
}
}
