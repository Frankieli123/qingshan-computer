import SwiftUI
import AppKit
import CryptoKit

enum UpgradeError: LocalizedError {
    case badSource, badFile, noVersion, missing, offline
    var errorDescription: String? {
        switch self {
        case .badSource: return "正式版来源或版本信息不符合要求。"
        case .badFile: return "安装包大小或 SHA-256 校验失败，已停止。"
        case .noVersion: return "暂时没有可用的正式版。"
        case .missing: return "找不到当前平台的完整安装包。"
        case .offline: return "无法完成更新，请检查 GitHub 连接和系统权限。"
        }
    }
}

struct ReleaseInfo {
    static let repo = "Frankieli123/qingshan-computer"
    static let site = "https://github.com/" + repo
    static let latest = URL(string: "https://api.github.com/repos/" + repo + "/releases/latest")!
    static let maxSize = 96 * 1024 * 1024
    let version: String, sha: String, name: String, url: URL, size: Int
    static func parts(_ s: String) throws -> [Int] {
        guard s.range(of: #"\A(0|[1-9][0-9]{0,5})(\.(0|[1-9][0-9]{0,5})){2}\z"#, options: .regularExpression) != nil else { throw UpgradeError.badSource }
        return s.split(separator: ".").compactMap { Int($0) }
    }
    func newer(than current: String) throws -> Bool {
        try Self.parts(current).lexicographicallyPrecedes(Self.parts(version))
    }
    static func parse(_ data: Data) throws -> ReleaseInfo {
        guard data.count <= 1048576,
              let d = try JSONSerialization.jsonObject(with: data) as? [String:Any],
              d["draft"] as? Bool == false, d["prerelease"] as? Bool == false,
              let tag = d["tag_name"] as? String, tag.hasPrefix("v"),
              let assets = d["assets"] as? [[String:Any]] else {throw UpgradeError.badSource}
        let v = String(tag.dropFirst())
        _ = try parts(v)
        let name = "Qingshan-Mac-\(v).pkg"
        let path = site + "/releases/download/" + tag + "/" + name
        let hits = assets.filter { $0["name"] as? String == name }
        guard hits.count == 1, let asset = hits.first,
              asset["state"] as? String == "uploaded", asset["browser_download_url"] as? String == path,
              let size = asset["size"] as? Int, size > 0, size <= maxSize,
              let sha = asset["digest"] as? String,
              sha.range(of: #"\Asha256:[a-f0-9]{64}\z"#, options:.regularExpression) != nil,
              let url = URL(string: path) else {throw UpgradeError.missing}
        return ReleaseInfo(version:v,sha:String(sha.dropFirst(7)),name:name,url:url,size:size)
    }
    func verify(_ file: URL, current: String) throws {
        guard try newer(than:current) else {throw UpgradeError.badSource}
        let info = try file.resourceValues(forKeys:[.isRegularFileKey,.fileSizeKey,.isSymbolicLinkKey])
        guard info.isSymbolicLink != true, info.isRegularFile == true, info.fileSize == size else {throw UpgradeError.badFile}
        let raw = try Data(contentsOf:file)
        let computed = SHA256.hash(data:raw).map { String(format:"%02x",$0) }.joined()
        guard raw.count == size, computed == sha else {throw UpgradeError.badFile}
    }
}

final class FeedDelegate: NSObject, URLSessionTaskDelegate, @unchecked Sendable {
    let allowAsset: Bool
    init(_ asset: Bool) {allowAsset=asset}
    static func isAsset(_ u:URL) -> Bool {
        u.scheme == "https" && u.user == nil && u.password == nil && (u.port == nil || u.port == 443) &&
          ["release-assets.githubusercontent.com","objects.githubusercontent.com"].contains(u.host ?? "")
    }
    func urlSession(_ session:URLSession, task:URLSessionTask, willPerformHTTPRedirection response:HTTPURLResponse,
                    newRequest request:URLRequest, completionHandler:@escaping (URLRequest?)->Void) {
        guard allowAsset,let url=request.url,Self.isAsset(url) else {completionHandler(nil);return}
        completionHandler(request)
    }
}

enum Feed {
    static let current=Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String ?? "4.4.1"
    static func fetch(_ url:URL,asset:Bool) async throws -> URL {
        let settings=URLSessionConfiguration.ephemeral
        settings.httpCookieStorage=nil
        settings.urlCredentialStorage=nil
        settings.timeoutIntervalForResource=asset ? 150 : 20
        let session=URLSession(configuration:settings,delegate:FeedDelegate(asset),delegateQueue:nil)
        defer {session.finishTasksAndInvalidate()}
        var request=URLRequest(url:url)
        request.setValue("Qingshan-Updates/"+current,forHTTPHeaderField:"User-Agent")
        request.setValue(asset ? "application/octet-stream" : "application/vnd.github+json",forHTTPHeaderField:"Accept")
        let (file,res)=try await session.download(for:request)
        guard let http=res as? HTTPURLResponse,http.statusCode==200 else {
            try? FileManager.default.removeItem(at:file)
            if (res as? HTTPURLResponse)?.statusCode==404 && !asset {throw UpgradeError.noVersion}
            throw UpgradeError.offline
        }
        return file
    }
    static func latest() async throws -> ReleaseInfo {
        let file=try await fetch(ReleaseInfo.latest,asset:false)
        defer {try? FileManager.default.removeItem(at:file)}
        guard (try file.resourceValues(forKeys:[.fileSizeKey]).fileSize ?? 1048577) <= 1048576 else {throw UpgradeError.badSource}
        return try ReleaseInfo.parse(Data(contentsOf:file))
    }
    static func download(_ release: ReleaseInfo) async throws -> URL {
        let file=try await fetch(release.url,asset:true)
        defer {try? FileManager.default.removeItem(at:file)}
        try release.verify(file,current:current)
        let folder=FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString,isDirectory:true)
        try FileManager.default.createDirectory(at:folder,withIntermediateDirectories:false,attributes:[.posixPermissions:0o700])
        let output=folder.appendingPathComponent(release.name)
        try FileManager.default.moveItem(at:file,to:output)
        return output
    }
}

@MainActor final class Updates: ObservableObject {
    @Published var message="连接 GitHub 检查正式版，不发送隧道信息。"
    @Published var item: ReleaseInfo?
    @Published var file: URL?
    @Published var busy=false
    func check() {
        guard !busy else{return}
        busy=true;message="正在检查更新…"
        Task {
            defer {busy=false}
            do {
                let info=try await Feed.latest()
                if try info.newer(than:Feed.current) {
                    item=info;message="发现 \(info.version) 正式版 · "+ByteCountFormatter.string(fromByteCount:Int64(info.size),countStyle:.file)
                } else {item=nil;message="当前版本已是最新。"}
            } catch {message=(error as? UpgradeError)?.errorDescription ?? "检查失败，请稍后重试。"}
        }
    }
    func download() {
        guard !busy, let release=item else{return}
        busy=true;message="正在下载并核对 SHA-256…"
        Task {
            defer {busy=false}
            do {file=try await Feed.download(release); message="校验通过。请先停止共享，再启动安装。"}
            catch {message=(error as? UpgradeError)?.errorDescription ?? "下载失败，当前安装未改变。"}
        }
    }
    func install(stopped:Bool) {
        guard stopped,let file=file,let release=item,!busy else{return}
        let box=NSAlert()
        box.messageText="退出晴山文件连接，安装 \(release.version)？"
        box.informativeText="将打开 macOS 安装器。本版未经过 Apple 公证，请核对系统提示。"
        box.addButton(withTitle:"取消");box.addButton(withTitle:"打开安装器")
        guard box.runModal() == .alertSecondButtonReturn else{return}
        do{
            try release.verify(file,current:Feed.current)
            guard NSWorkspace.shared.open(file) else{throw UpgradeError.offline}
            NSApp.terminate(nil)
        }catch{message="安装器未启动，请重新检查。";self.file=nil}
    }
}
