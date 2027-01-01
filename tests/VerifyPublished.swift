// Explicit public smoke test after a release. No settings, installer or tunnel access.
import Foundation
@main struct VerifyPublished {
    static func main() async throws {
        let expected=CommandLine.arguments[1]
        let info=try await Feed.query(Feed.sources[2].1).get()
        guard info.version==expected else{throw UpgradeError.badSource}
        let page=await Feed.query(Feed.pages)
        let simulated=try Feed.choose([.failure(UpgradeError.http(403)),page,.success(info)])
        guard simulated.0.version==expected else{throw UpgradeError.badSource}
        let (selected,source)=try await Feed.latest()
        guard selected.version==expected,selected.sha==info.sha else {throw UpgradeError.conflict}
        print("PASS public version and alternate lookup",expected,source)
        let backup=try await Feed.fetch(Feed.alternate(info),asset:true)
        defer {try? FileManager.default.removeItem(at:backup)}
        try info.verify(backup,current:"4.4.1")
        print("PASS macOS URLSession backup package verified",info.size)
        let primary=try await Feed.fetch(info.url,asset:true)
        defer {try? FileManager.default.removeItem(at:primary)}
        try info.verify(primary,current:"4.4.1")
        print("PASS macOS URLSession official package verified",info.size)
    }
}
