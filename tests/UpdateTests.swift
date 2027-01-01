import Foundation

@main struct UpdateTests {
    static func main() throws {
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
