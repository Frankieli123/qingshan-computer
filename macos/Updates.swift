import SwiftUI
import AppKit
import CryptoKit

enum UpgradeError: LocalizedError {
    case badSource, badFile, missing, conflict, http(Int), unavailable(String)
    var errorDescription: String? {
        switch self {
        case .badSource: return "正式版来源或版本信息不符合要求。"
        case .badFile: return "安装包大小或 SHA-256 校验失败，已停止。"
        case .http(let code):
            switch code {
            case 403:return "访问受限（HTTP 403）"
            case 429:return "请求过多（HTTP 429），请稍后再试"
            case 404:return "地址未找到（HTTP 404）"
            default:return "HTTP \(code)"
            }
        case .missing: return "找不到当前平台的完整安装包。"
        case .conflict: return "同一版本的校验信息不一致，已停止更新。"
        case .unavailable(let message):return message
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
    static let current=Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String ?? "4.5.4"
    static let pages=URL(string:"https://frankieli123.github.io/qingshan-computer/latest.json")!
    static let mirror="https://raw.githubusercontent.com/"+ReleaseInfo.repo+"/updates/"
    static let sources=[("GitHub",ReleaseInfo.latest),("更新中心",pages),("备用清单",URL(string:mirror+"latest.json")!)]
    static func alternate(_ r:ReleaseInfo)->URL {
        URL(string:mirror+"v"+r.version+"/"+r.name)!
    }
    static func reason(_ error:Error)->String {
        if let e=error as? UpgradeError{return e.errorDescription ?? "版本信息无效"}
        if let e=error as? URLError {
            switch e.code {
            case .timedOut: return "连接超时"
            case .cannotFindHost,.dnsLookupFailed: return "无法解析域名"
            case .notConnectedToInternet: return "设备离线"
            case .cannotConnectToHost: return "无法连接服务器"
            case .serverCertificateUntrusted,.secureConnectionFailed: return "安全连接失败"
            default: return "网络错误（\(e.errorCode)）"
            }
        }
        if error is CocoaError {return "本机临时文件读写失败"}
        return "响应无法解析"
    }
    static func fetch(_ url:URL,asset:Bool) async throws -> URL {
        let settings=URLSessionConfiguration.ephemeral
        settings.httpCookieStorage=nil
        settings.urlCredentialStorage=nil
        settings.urlCache=nil
        settings.timeoutIntervalForRequest=asset ? 20 : 7
        settings.timeoutIntervalForResource=asset ? 150 : 9
        let session=URLSession(configuration:settings,delegate:FeedDelegate(asset && url.host=="github.com"),delegateQueue:nil)
        defer {session.finishTasksAndInvalidate()}
        var request=URLRequest(url:url,cachePolicy:.reloadIgnoringLocalCacheData)
        request.setValue("no-cache",forHTTPHeaderField:"Cache-Control")
        request.setValue("Qingshan-Updates/"+current,forHTTPHeaderField:"User-Agent")
        request.setValue(asset ? "application/octet-stream" : url==ReleaseInfo.latest ? "application/vnd.github+json" : "*/*",forHTTPHeaderField:"Accept")
        let (file,res)=try await session.download(for:request)
        guard let http=res as? HTTPURLResponse,http.statusCode==200 else {
            try? FileManager.default.removeItem(at:file)
            throw UpgradeError.http((res as? HTTPURLResponse)?.statusCode ?? 0)
        }
        return file
    }
    typealias Response=Result<ReleaseInfo,Error>
    static func query(_ url:URL) async ->Response {
        do {
            let file=try await fetch(url,asset:false)
            defer {try? FileManager.default.removeItem(at:file)}
            guard (try file.resourceValues(forKeys:[.fileSizeKey]).fileSize ?? 1048577) <= 1048576 else {throw UpgradeError.badSource}
            let info:ReleaseInfo
            do {info=try ReleaseInfo.parse(Data(contentsOf:file))}
            catch let e as UpgradeError {throw e}
            catch {throw UpgradeError.badSource}
            return .success(info)
        }catch{return .failure(error)}
    }
    static func choose(_ replies:[Response]) throws -> (ReleaseInfo,String) {
        var best:ReleaseInfo?
        var channel=""
        var failures=[String]()
        var known=[String:ReleaseInfo]()
        for ((label,_),result) in zip(sources,replies) {
            switch result {
            case .failure(let error):failures.append(label+" "+reason(error))
            case .success(let info):
                if let prior=known[info.version],(prior.sha != info.sha || prior.size != info.size) {
                    throw UpgradeError.conflict
                }
                known[info.version]=info
                if try info.newer(than:best?.version ?? "0.0.0") {best=info;channel=label}
            }
        }
        guard let release=best else {throw UpgradeError.unavailable(failures.joined(separator:"；"))}
        if channel != "GitHub" {
            channel+="（"+(failures.first(where:{$0.hasPrefix("GitHub ")}) ?? "GitHub 版本较旧")+"）"
        }
        return (release,channel)
    }
    static func temporary(_ reply:Response)->Bool {
        guard case .failure(let error)=reply else{return false}
        if let url=error as? URLError {
            return [.networkConnectionLost,.timedOut,.cannotConnectToHost].contains(url.code)
        }
        if let issue=error as? UpgradeError, case .http(let status)=issue {
            return [408,502,503,504].contains(status)
        }
        return false
    }
    static func latest() async throws -> (ReleaseInfo,String) {
        async let first=query(sources[0].1)
        async let second=query(sources[1].1)
        async let third=query(sources[2].1)
        var replies=await [first,second,third]
        if replies.allSatisfy({if case .failure = $0{return true};return false}) && replies.contains(where:temporary) {
            try await Task.sleep(nanoseconds:600_000_000)
            @Sendable func again(_ previous:Response,_ index:Int) async ->Response {
                if temporary(previous){return await query(sources[index].1)}
                return previous
            }
            let old=replies
            async let a=again(old[0],0)
            async let b=again(old[1],1)
            async let c=again(old[2],2)
            replies=await [a,b,c]
        }
        return try choose(replies)
    }
    static func download(_ release:ReleaseInfo,using loader:(URL,Bool) async throws ->URL = fetch) async throws -> (URL,String) {
        guard try release.newer(than:current) else {throw UpgradeError.badSource}
        var failures=[String]()
        for (channel,url) in [("GitHub",release.url),("备用下载",alternate(release))] {
            let file:URL
            do {file=try await loader(url,true)}
            catch {
                if error is CancellationError || Task.isCancelled {throw CancellationError()}
                failures.append(channel+" "+reason(error));continue
            }
            defer {try? FileManager.default.removeItem(at:file)}
            try release.verify(file,current:current)
            let folder=FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString,isDirectory:true)
            try FileManager.default.createDirectory(at:folder,withIntermediateDirectories:false,attributes:[.posixPermissions:0o700])
            let output=folder.appendingPathComponent(release.name)
            do {try FileManager.default.moveItem(at:file,to:output)}
            catch {try? FileManager.default.removeItem(at:folder);throw error}
            return (output,channel)
        }
        throw UpgradeError.unavailable(failures.joined(separator:"；"))
    }
}

@MainActor final class Updates: ObservableObject {
    @Published var message="通过 GitHub 与晴山更新中心查询正式版，不发送隧道信息。"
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
                let (info,channel)=try await Feed.latest()
                guard try info.newer(than:Feed.current) else {
                    item=nil;file=nil
                    message="本机 "+Feed.current+" · "+channel+" 显示 "+info.version+"。没有更高版本。"
                    return
                }
                if let url=file,(try? info.verify(url,current:Feed.current)) != nil {
                    item=info;message="版本 \(info.version) 已校验，等待你确认安装。";return
                }
                file=nil;item=info
                message=channel+" · 发现 \(info.version) 正式版 · "+ByteCountFormatter.string(fromByteCount:Int64(info.size),countStyle:.file)
                if Self.shouldDownload(){await retrieve(info)}
            } catch {
                item=nil;file=nil;message="版本查询失败。"+Feed.reason(error)+"。可切换网络或从聊天取得离线安装包。"
            }
        }
    }
    private func retrieve(_ release:ReleaseInfo) async {
        message="正在下载并核对 SHA-256…"
        do {
            let (url,channel)=try await Feed.download(release)
            file=url
            message=channel+" · 版本 \(release.version) 已通过校验，可在方便时安装。"
        } catch {message="下载未完成。"+Feed.reason(error)+"。当前安装未改变。"}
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
        box.messageText="安装晴山文件连接 \(release.version)？"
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
