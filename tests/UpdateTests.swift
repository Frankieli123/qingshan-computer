import Foundation
import CryptoKit

@main struct UpdateTests {
    @MainActor static func main() throws {
        if CommandLine.arguments.count==2 {
            let url=URL(fileURLWithPath:CommandLine.arguments[1])
            let bytes=try Data(contentsOf:url)
            let digest=SHA256.hash(data:bytes).map{String(format:"%02x",$0)}.joined()
            let name=url.lastPathComponent
            let version=Feed.current
            let asset:[String:Any]=["name":name,"state":"uploaded","size":bytes.count,
                "browser_download_url":ReleaseInfo.site+"/releases/download/v"+version+"/"+name,
                "digest":"sha256:"+digest]
            let meta:[String:Any]=["tag_name":"v"+version,"assets":[asset],"draft":false,"prerelease":false]
            let info=try ReleaseInfo.parse(JSONSerialization.data(withJSONObject:meta))
            try info.verify(url,current:"4.4.1")
            precondition((try? info.verify(url,current:version)) == nil)
            print("PASS previous Mac release accepts package and current version rejects self-update")
            return
        }
        let suite="Qingshan.tests."+UUID().uuidString
        let prefs=UserDefaults(suiteName:suite)!
        defer {prefs.removePersistentDomain(forName:suite)}
        precondition(!Updates.shouldDownload(prefs))
        prefs.set(true,forKey:"autoDownload")
        precondition(!Updates.shouldDownload(prefs))
        prefs.set(true,forKey:"autoCheck")
        precondition(Updates.shouldDownload(prefs))
        let root:[String:Any]=["name":"文稿","path":"/tmp/test","dev":123,"ino":7,"locked":false,
                               "volume":false,"key":"discard","tunnel_id":"discard","session":"discard"]
        Choices.store([root],all:true,write:true,renew:true,backup:false,in:prefs)
        let saved=Choices.load(from:prefs)!
        let rows=saved["rows"] as! [[String:Any]]
        precondition(rows.count==1 && rows[0].count==6 && saved["write"] as? Bool == true)
        precondition(!String(data:prefs.data(forKey:Choices.key)!,encoding:.utf8)!.contains("discard"))
        Choices.store([root],all:false,write:true,renew:true,backup:true,in:prefs)
        let limited=Choices.load(from:prefs)!
        precondition(limited["write"] as? Bool == false && limited["renew"] as? Bool == false)
        Choices.clear(in:prefs)
        precondition(Choices.load(from:prefs)==nil)
        precondition(ShareState.stopOnClose(active:true,checking:false,keep:false))
        precondition(!ShareState.stopOnClose(active:true,checking:false,keep:true))
        precondition(ShareState.stopOnClose(active:true,checking:true,keep:true))
        precondition(ShareState.phase("retry",current:"已连接")=="正在重连")
        precondition(ShareState.phase("ready",current:"正在停止")=="正在停止")
        precondition(ShareState.phase("ready",current:"正在重连")=="已连接")
        print("PASS Mac private selections, close behavior, retry states and update consent")
        let asset:[String:Any]=["name":"Qingshan-Mac-4.10.0.pkg","state":"uploaded","size":3,"browser_download_url":ReleaseInfo.site+"/releases/download/v4.10.0/Qingshan-Mac-4.10.0.pkg","digest":"sha256:ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"]
        var release:[String:Any]=["tag_name":"v4.10.0","assets":[asset],"draft":false,"prerelease":false]
        func parse() throws -> ReleaseInfo { try ReleaseInfo.parse(JSONSerialization.data(withJSONObject:release)) }
        let info=try parse()
        let isNew=try info.newer(than:"4.9.0")
        precondition(isNew)
        let f=FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer {try? FileManager.default.removeItem(at:f)}
        try Data("abc".utf8).write(to:f)
        try info.verify(f,current:"4.4.0")
        precondition((try? info.verify(f,current:"4.11.0")) == nil)
        try Data("abd".utf8).write(to:f)
        precondition((try? info.verify(f,current:"4.4.0")) == nil)
        release["prerelease"]=true
        precondition((try? parse()) == nil)
        release["prerelease"]=false;release["draft"]=true
        precondition((try? parse()) == nil)
        release["draft"]=false
        var bad=asset;bad["browser_download_url"]="https://example.org/wrong.pkg"
        release["assets"]=[bad];precondition((try? parse()) == nil)
        precondition(!FeedDelegate.isAsset(URL(string:"https://objects.githubusercontent.com.example.org/asset")!))
        print("PASS macOS update feed, release, size, digest, version and host checks")
    }
}
