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
    static let current=Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String ?? "5.0.0"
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
    static func shouldDownload(_ defaults:UserDefaults = .standard)->Bool {
        defaults.bool(forKey:"autoCheck") && defaults.bool(forKey:"autoDownload")
    }
    func check(automatic:Bool=false) {
        guard !busy,(!automatic || UserDefaults.standard.bool(forKey:"autoCheck")) else{return}
        busy=true;message="正在检查正式版…"
        Task {
            defer {busy=false}
            do {
                let info=try await Feed.latest()
                guard try info.newer(than:Feed.current) else {
                    item=nil;file=nil;message="当前版本已是最新。";return
                }
                if let url=file,(try? info.verify(url,current:Feed.current)) != nil {
                    item=info;message="版本 \(info.version) 已校验，等待你确认安装。";return
                }
                file=nil;item=info
                message="发现 \(info.version) 正式版 · "+ByteCountFormatter.string(fromByteCount:Int64(info.size),countStyle:.file)
                if Self.shouldDownload(){await retrieve(info)}
            } catch {
                message=(error as? UpgradeError)?.errorDescription ?? "检查失败，请稍后重试。"
            }
        }
    }
    private func retrieve(_ release:ReleaseInfo) async {
        message="正在下载并核对 SHA-256…"
        do {
            file=try await Feed.download(release)
            message="版本 \(release.version) 下载并校验完成，可在方便时安装。"
        } catch {message=(error as? UpgradeError)?.errorDescription ?? "下载失败，当前安装未改变。"}
    }
    func download() {
        guard !busy,file==nil,let release=item else{return}
        busy=true
        Task {defer {busy=false};await retrieve(release)}
    }
    func install(isActive:@escaping ()->Bool,prepare:@escaping ()->Void,finish:@escaping ()->Void) {
        guard let url=file,let release=item,!busy else{return}
        do {try release.verify(url,current:Feed.current)}
        catch {self.file=nil;message="安装包已变化，请重新下载。";return}
        let box=NSAlert()
        box.messageText="安装晴山客户端预览版 \(release.version)？"
        box.informativeText=(isActive() ? "将先停止当前共享，未完成的传输会中断。":"") +
            "将退出应用并打开 macOS 安装器。本版未经过 Apple 公证，请核对系统提示。"
        box.addButton(withTitle:"取消");box.addButton(withTitle:isActive() ? "停止共享并安装" : "退出并安装")
        busy=true
        guard box.runModal() == .alertSecondButtonReturn else{busy=false;return}
        prepare()
        message="正在等待共享结束…"
        Task {
            defer {busy=false;finish()}
            for _ in 0..<150 {
                if !isActive(){break}
                try? await Task.sleep(nanoseconds:100_000_000)
            }
            guard !isActive() else {message="共享尚未停止，未启动安装。请稍后再试。";return}
            do {try release.verify(url,current:Feed.current)}
            catch {message="安装包已变化，请重新下载。";self.file=nil;return}
            guard NSWorkspace.shared.open(url) else {
                message="macOS 未打开安装器。可在访达中查看已校验的安装包。";return
            }
            NSApp.terminate(nil)
        }
    }
}
