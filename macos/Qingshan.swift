import AppKit
import SwiftUI
import Security
import ServiceManagement

enum Vault {
    static var query:[String:Any] {
        [kSecClass as String:kSecClassGenericPassword,kSecAttrService as String:"QingshanClient.Preview5.LocalRuntime",kSecAttrAccount as String:"current"]
    }
    static func get() -> String? {
        var req=query;req[kSecReturnData as String]=true
        var result:CFTypeRef?
        guard SecItemCopyMatching(req as CFDictionary,&result)==errSecSuccess,let data=result as? Data else{return nil}
        return String(data:data,encoding:.utf8)
    }
    static func store(_ value:String)->Bool {
        var q=query
        let replacement=[kSecValueData as String:Data(value.utf8)]
        let status=SecItemUpdate(q as CFDictionary,replacement as CFDictionary)
        if status==errSecSuccess{return true}
        guard status==errSecItemNotFound else{return false}
        q[kSecValueData as String]=Data(value.utf8)
        q[kSecAttrAccessible as String]=kSecAttrAccessibleWhenUnlockedThisDeviceOnly
        return SecItemAdd(q as CFDictionary,nil)==errSecSuccess
    }
    static func erase()->Bool {
        let status=SecItemDelete(query as CFDictionary)
        return status==errSecSuccess || status==errSecItemNotFound
    }
}

typealias Row=[String:Any]

// Only references to named profiles. Never import a CLI config or SSH key.
struct ResourceTarget:Codable,Equatable {
    let type:String
    let label:String
    let profile:String
    let region:String
    let instance:String
    var extra:String? = nil
    var provider:String {
        switch type {
        case "ali_core":return "阿里云 Core"
        case "tc_account":return "腾讯云账号"
        case "ssh_workspace":return "SSH 工作区"
        case "ali":return "阿里云 ECS"
        case "tencent":return "腾讯云 CVM"
        default:return "SSH"
        }
    }
    var detail:String {
        if let more=extra {return [provider,profile,region,instance,more].filter{!$0.isEmpty}.joined(separator:" · ")}
        return type=="ssh" ? "\(provider) · \(profile) · uptime" : "\(provider) · \(profile) · \(region) · \(instance)"
    }
    var row:[String:String] {
        var vals=["type":type,"label":label,"profile":profile,"region":region,"instance":instance]
        if let more=extra {vals["extra"]=more}
        return vals
    }
    private func matches(_ text:String,_ expression:String)->Bool {
        text.range(of:expression,options:.regularExpression) != nil
    }
    func invalid(in prior:[ResourceTarget])->String? {
        guard prior.count<32 else{return "一个会话最多添加 32 项。"}
        guard ["ali","tencent","ssh","ali_core","tc_account","ssh_workspace"].contains(type) else{return "请选择服务。"}
        guard matches(label,#"\A[\u4E00-\u9FFFA-Za-z0-9._ -]{1,32}\z"#),
              label==label.trimmingCharacters(in:.whitespaces),!label.isEmpty else {
            return "名称可用中文、英文、数字、空格、点、下划线和短横线，最长 32 字。"
        }
        guard !prior.contains(where:{$0.label.lowercased()==label.lowercased()}) else{return "这个名称已被使用。"}
        guard matches(profile,#"\A[A-Za-z0-9][A-Za-z0-9_.-]{0,63}\z"#) else {
            return "请填写本机配置名或别名，以英文字母或数字开头，最长 64 位。"
        }
        if type=="ali_core" {
            guard let endpoint=extra, matches(endpoint,#"\Ahttp://127[.]0[.]0[.]1:[1-9][0-9]{3,4}/accounts/[0-9]{1,32}/id/[A-Za-z0-9_-]{1,128}/mcp\z"#) else{return "请填写本机官方 Core 地址。"}
        }
        if type=="ssh_workspace" {
            guard let root=extra,matches(root,#"\A/(?:home/[A-Za-z0-9_.-]+|srv|data|opt)/[A-Za-z0-9_-][A-Za-z0-9_./-]*\z"#),!root.contains("/.") else{return "请选择独立的绝对工作区路径，例如 /srv/qingshan。"}
        }
        if type=="ssh" || type=="ssh_workspace" {
            guard region.isEmpty,instance.isEmpty else{return "SSH 只能指定本机别名。"}
        } else {
            guard matches(region,#"\A[a-z][a-z0-9-]{1,39}\z"#) else{return "请输入正确的地域代码。"}
            let expression=(type=="ali" || type=="ali_core") ? #"\Ai-[a-z0-9]{1,48}\z"# : #"\Ains-[a-z0-9]{1,48}\z"#
            guard type=="tc_account" || matches(instance,expression) else{return type=="ali" || type=="ali_core" ? "ECS 实例 ID 应以 i- 开头。" : "CVM 实例 ID 应以 ins- 开头。"}
        }
        guard !prior.contains(where:{$0.type==type && $0.profile==profile && $0.region==region && $0.instance==instance && $0.extra==extra})
            else{return "该资源已添加。"}
        return nil
    }
    static func valid(_ list:[ResourceTarget])->Bool {
        guard (1...32).contains(list.count) else{return false}
        var seen=[ResourceTarget]()
        for item in list {
            guard item.invalid(in:seen)==nil else{return false}
            seen.append(item)
        }
        return true
    }
    static func saved(in defaults:UserDefaults = .standard)->[ResourceTarget] {
        guard defaults.bool(forKey:"qRememberResources"),
              let data=defaults.data(forKey:"qResourceReferences"),data.count<32768,
              let rows=try? JSONDecoder().decode([ResourceTarget].self,from:data),valid(rows) else{return []}
        return rows
    }
}

enum Local {
    static let paths=["/usr/bin/python3","/opt/homebrew/bin/python3","/usr/local/bin/python3"]
    static var python:String? {paths.first{FileManager.default.isExecutableFile(atPath:$0)}}
    static func process(_ script:String) throws -> Process {
        guard let bin=python,let file=Bundle.main.url(forResource:script,withExtension:"py") else {throw CocoaError(.fileNoSuchFile)}
        let child=Process()
        child.executableURL=URL(fileURLWithPath:bin)
        child.arguments=["-I","-B","-X","utf8",file.path]+(script=="supervisor" ? [bin]:[])
        child.environment=["PATH":"/usr/bin:/bin","HOME":NSHomeDirectory(),"TMPDIR":NSTemporaryDirectory()]
        child.standardError=FileHandle.nullDevice
        return child
    }
    static func preview(_ manual:[String]?,write:Bool,restore:[Row]?=nil) throws->Row {
        let props:[URLResourceKey]=[.volumeIsLocalKey,.volumeIsReadOnlyKey,.volumeUUIDStringKey]
        let mounts=(FileManager.default.mountedVolumeURLs(includingResourceValuesForKeys:props,options:.skipHiddenVolumes) ?? []).map {url -> Row in
            let v=try? url.resourceValues(forKeys:Set(props))
            return ["path":url.path,"network":v?.volumeIsLocal==false,"readonly":v?.volumeIsReadOnly==true,"uuid":v?.volumeUUIDString ?? ""]
        }
        var config:Row=["mounts":mounts,"full":write]
        if let manual=manual{config["manual"]=manual}
        if let restore=restore{config["restore"]=restore}
        let child=try process("locations")
        let input=Pipe(),output=Pipe()
        child.standardInput=input;child.standardOutput=output
        let body=try JSONSerialization.data(withJSONObject:config)
        try child.run()
        try input.fileHandleForWriting.write(contentsOf:body)
        try input.fileHandleForWriting.close()
        let data=output.fileHandleForReading.readDataToEndOfFile()
        child.waitUntilExit()
        guard child.terminationStatus==0,let result=try JSONSerialization.jsonObject(with:data) as? Row else{throw CocoaError(.fileReadCorruptFile)}
        return result
    }
}

@MainActor final class Computer:ObservableObject {
    @Published var tunnel=UserDefaults.standard.string(forKey:"qTunnel") ?? ""
    @Published var secret=""
    @Published var remember=UserDefaults.standard.bool(forKey:"qRemember")
    @Published var backup=false
    @Published var domain=UserDefaults.standard.string(forKey:"qBackup") ?? ""
    @Published var write=false
    @Published var renew=false
    @Published var full=false
    @Published var roots:[Row]=[]
    @Published private(set) var resources=ResourceTarget.saved()
    @Published private(set) var resourceMode=false
    @Published var rememberResources=UserDefaults.standard.bool(forKey:"qRememberResources") {
        didSet {
            UserDefaults.standard.set(rememberResources,forKey:"qRememberResources")
            saveResources()
        }
    }
    @Published var status="请选择共享位置。默认只读。"
    @Published var phase="未连接"
    @Published var active=false
    @Published var selecting=false
    @Published var screen=0
    @Published var keep=UserDefaults.standard.bool(forKey:"qKeepWindowClosed") {
        didSet {UserDefaults.standard.set(keep,forKey:"qKeepWindowClosed")}
    }
    @Published var reconnect=UserDefaults.standard.object(forKey:"qReconnect") as? Bool ?? true {
        didSet {UserDefaults.standard.set(reconnect,forKey:"qReconnect")}
    }
    @Published var rememberChoices=UserDefaults.standard.bool(forKey:"qRememberChoices") {
        didSet {
            UserDefaults.standard.set(rememberChoices,forKey:"qRememberChoices")
            if !rememberChoices {Choices.clear()}
        }
    }
    @Published var login=SMAppService.mainApp.status
    @Published var loginNotice=""
    @Published var checking=false
    @Published var preparingInstall=false
    weak var mainWindow:NSWindow?
    var hasSelection:Bool {resourceMode ? !resources.isEmpty : !roots.isEmpty}
    var usingBackup:Bool {!resourceMode && backup}
    func selectMode(_ enabled:Bool){
        guard !active && !selecting && !preparingInstall else{return}
        resourceMode=enabled
        status=enabled ? "仅授权下方资源。此模式不共享文件，也不开放桌面操作。" :
            "仅共享下方位置，云和 SSH 暂停使用。"
    }
    private func saveResources(){
        if rememberResources,ResourceTarget.valid(resources),let data=try? JSONEncoder().encode(resources) {
            UserDefaults.standard.set(data,forKey:"qResourceReferences")
        } else {UserDefaults.standard.removeObject(forKey:"qResourceReferences")}
    }
    func addResource(_ item:ResourceTarget)->String? {
        guard resourceMode && !active && !selecting && !preparingInstall else{return "请在断开连接后添加。"}
        if let error=item.invalid(in:resources){return error}
        resources.append(item)
        saveResources()
        status="已添加「\(item.label)」。连接前请核对列表。"
        return nil
    }
    func removeResource(_ item:ResourceTarget){
        guard resourceMode && !active && !selecting && !preparingInstall else{return}
        resources.removeAll{$0==item}
        saveResources()
        status="已移除「\(item.label)」，本机配置未变。"
    }
    func refreshLogin() {login=SMAppService.mainApp.status}
    func setLogin(_ on:Bool) {
        loginNotice=""
        do {
            if on {try SMAppService.mainApp.register()}
            else {try SMAppService.mainApp.unregister()}
        } catch {
            loginNotice="未能更改登录项。请检查系统设置中的「登录项」和应用安装位置。"
        }
        refreshLogin()
    }
    func clearSelection(){
        Choices.clear()
        roots=[];full=false;write=false;renew=false
        status="已清空共享位置和保存的选择。"
    }
    func restoreChoices(){
        guard rememberChoices,let saved=Choices.load(),let rows=saved["rows"] as? [Row],
              !active,!selecting,roots.isEmpty else{return}
        selecting=true
        status="正在核对上次选择的文件夹和磁盘…"
        Task {
            defer {selecting=false}
            do {
                let result=try await Task.detached {try Local.preview(nil,write:false,restore:rows)}.value
                guard rememberChoices,!active,let fresh=result["roots"] as? [Row],fresh.count==rows.count else {
                    status="位置或权限已变化。请重新选择，当前未共享。";return
                }
                roots=fresh;full=saved["all"] as? Bool == true
                backup=saved["backup"] as? Bool == true
                write = !backup && saved["write"] as? Bool == true
                renew = !backup && saved["renew"] as? Bool == true
                status="已恢复上次的 \(fresh.count) 个位置。核对清单并确认连接后才会共享。"
            } catch {status="未能核对上次的位置。请重新选择，当前未共享。"}
        }
    }
    func closed(){
        if ShareState.stopOnClose(active:active,checking:checking,keep:keep){stop()}
    }
    var task:Process?
    var pipe:Pipe?
    private var generation=0
    func choose(all:Bool){
        guard !active && !selecting else{return}
        var manual:[String]?
        if !all{
            let panel=NSOpenPanel()
            panel.canChooseDirectories=true;panel.canChooseFiles=false;panel.allowsMultipleSelection=true
            panel.prompt="选取目录"
            guard panel.runModal() == .OK else{return}
            manual=panel.urls.map{$0.path}
        }
        selecting=true
        status="核对权限和挂载状态…"
        let paths=manual,allowed=write && !backup
        Task {
            defer {selecting=false}
            do {
                let result=try await Task.detached {try Local.preview(paths,write:allowed)}.value
                guard let rows=result["roots"] as? [Row],!rows.isEmpty else {
                    status=result["error"] as? String ?? "没有可共享的位置。";return
                }
                let omitted=result["skipped"] as? [String] ?? []
                roots=rows;full=all
                status="已选择 \(rows.count) 个位置，跳过 \(omitted.count) 项。连接前请核对清单。"
            }catch{status="请检查本机 Python 3.9 或更新版本以及目录权限。"}
        }
    }
    func forget(){
        guard Vault.erase() else{status="钥匙串未允许删除。";return}
        secret="";tunnel="";remember=false;rememberChoices=false;domain="";backup=false
        rememberResources=false;resources=[]
        clearSelection();UserDefaults.standard.removeObject(forKey:"qBackup")
        UserDefaults.standard.removeObject(forKey:"qTunnel")
        UserDefaults.standard.removeObject(forKey:"qRemember")
        status="已清除保存的连接信息和资源列表。"
    }
    // Construct disjoint grants for files and resources on every launch.
    func scope(check:Bool)->Row? {
        if resourceMode {
            guard ResourceTarget.valid(resources) else{return nil}
            return ["check":check,"roots":[Row](),"resources":resources.map{$0.row},
                    "renew":false,"all_mac":false,"backup":false,"reconnect":reconnect]
        }
        guard !roots.isEmpty else{return nil}
        var rows=roots
        for i in rows.indices{rows[i]["writable"]=write && !backup && rows[i]["locked"] as? Bool != true}
        return ["check":check,"roots":rows,"renew":renew && !backup,"all_mac":full,"backup":backup && !check,"reconnect":reconnect && !backup]
    }
    func launch(check:Bool){
        guard !active && !selecting && !preparingInstall, var config=scope(check:check),
              let rows=config["roots"] as? [Row] else{return}
        let route=usingBackup ? domain : "OpenAI · "+String(tunnel.suffix(6))
        if !check {
            if usingBackup {
                guard !domain.isEmpty else{status="请填写自有只读备用服务域名。";return}
                config["backup_host"]=domain
            }else {
                guard tunnel.range(of:#"\Atunnel_[a-f0-9]{32}\z"#,options:.regularExpression) != nil else{status="请核对本机 Tunnel ID。";return}
                if secret.isEmpty && remember && UserDefaults.standard.string(forKey:"qTunnel")==tunnel {secret=Vault.get() ?? ""}
                guard secret.hasPrefix("sk-"),!secret.hasPrefix("sk-admin"),secret.count>=16 else{status="需要受限的运行密钥。";return}
                config["key"]=secret;config["tunnel_id"]=tunnel
            }
            let alert=NSAlert()
            alert.messageText=resourceMode ? "允许查询这 \(resources.count) 项资源？" : "允许本次共享 \(rows.count) 个位置？"
            let access=resourceMode ? "账号级配置可访问所选账号的资源。变更及敏感操作需本机确认。SSH 工作区可读写。不开放本机文件或桌面。" :
                (write && !backup ? "普通文件可以修改、覆盖和移入恢复区。" : "仅读取普通文件。")
            let duration = !resourceMode && renew && !backup ? "应用运行期间自动续期。" : "最长 24 小时。"
            let closing=keep ? "关闭窗口后仍共享。请从菜单栏停止或退出。" : "关闭窗口即停止共享。"
            let retry = !usingBackup && reconnect ? "断线时仅重连本次授权。" : ""
            alert.informativeText="目标 \(route)\n\(access)\n\(duration)\n\(closing)\(retry)\n请核对下方清单和工作区。"
            let scroll=NSScrollView(frame:NSRect(x:0,y:0,width:385,height:120))
            let list=NSTextView(frame:scroll.contentView.bounds)
            list.isEditable=false;list.isVerticallyResizable=true;list.autoresizingMask=[.width]
            if resourceMode {
                list.string=resources.map{"\($0.label) · \($0.detail)"}.joined(separator:"\n")
            } else {
                list.string=rows.map{($0["writable"] as? Bool == true ? "读写  " : "只读  ")+($0["path"] as? String ?? "")}.joined(separator:"\n")
            }
            scroll.documentView=list;scroll.hasVerticalScroller=true;alert.accessoryView=scroll
            alert.addButton(withTitle:"取消");alert.addButton(withTitle:resourceMode ? "允许查询" : "开始共享")
            guard alert.runModal() == .alertSecondButtonReturn else{return}
            if !usingBackup {
                if remember{
                    guard Vault.store(secret) else{status="钥匙串拒绝保存。请核对权限或取消勾选保存。";return}
                    UserDefaults.standard.set(tunnel,forKey:"qTunnel")
                }else if UserDefaults.standard.bool(forKey:"qRemember"){
                    guard Vault.erase() else{status="无法清除上次保存的凭据。";return}
                    UserDefaults.standard.removeObject(forKey:"qTunnel")
                }
                UserDefaults.standard.set(remember,forKey:"qRemember")
            } else {UserDefaults.standard.set(domain,forKey:"qBackup")}
        }
        do{
            var bytes=try JSONSerialization.data(withJSONObject:config)
            bytes.append(10)
            let child=try Local.process("supervisor")
            let input=Pipe(),output=Pipe()
            child.standardInput=input;child.standardOutput=output
            try child.run()
            task=child;pipe=input;active=true;checking=check
            generation+=1
            let ticket=generation
            phase=check ? "自检中":"连接中";status="正在核对本次授权…"
            if !check && remember && !usingBackup{secret=""}
            DispatchQueue.global(qos:.userInitiated).async { [weak self,bytes] in
                do{try input.fileHandleForWriting.write(contentsOf:bytes)}
                catch{try? input.fileHandleForWriting.close()}
                var pending=Data()
                while true {
                    let chunk=output.fileHandleForReading.availableData
                    if chunk.isEmpty {break}
                    pending.append(chunk)
                    while let end=pending.firstIndex(of:10){
                        let row=pending[..<end]
                        pending.removeSubrange(...end)
                        if let result=(try? JSONSerialization.jsonObject(with:row)) as? Row,
                           let msg=result["message"] as? String, let state=result["state"] as? String {
                            DispatchQueue.main.async{ [weak self] in
                                guard let owner=self,owner.generation==ticket else{return}
                                guard owner.phase != "正在停止" else{return}
                                owner.status=msg
                                owner.phase=ShareState.phase(state,current:owner.phase)
                                if !check && !owner.resourceMode && (state=="ready" || state=="connected") && owner.rememberChoices {
                                    Choices.store(owner.roots,all:owner.full,write:owner.write,renew:owner.renew,backup:owner.backup)
                                }
                            }
                        }
                    }
                }
                child.waitUntilExit()
                DispatchQueue.main.async{ [weak self] in
                    guard let owner=self,owner.generation==ticket else{return}
                    if owner.status=="正在核对本次授权…"{owner.status="未收到服务响应。请检查 Python 3.9+、运行环境与系统权限。"}
                    if owner.phase=="正在停止"{owner.status="已停止，本次共享已结束。"}
                    owner.phase="未连接";owner.active=false;owner.checking=false;owner.pipe=nil;owner.task=nil
                }
            }
        }catch{status="服务启动失败，请检查 Python 3.9+ 是否可用。"}
    }
    func stop(){
        guard active else{return}
        phase="正在停止";status="正在撤销本次共享…"
        try? pipe?.fileHandleForWriting.close()
        if let task=task,task.isRunning{task.terminate()}
    }
}

private struct ResourceForm:View {
    @ObservedObject var pc:Computer
    @Environment(\.dismiss) private var dismiss
    @State private var kind="ali"
    @State private var name=""
    @State private var profile=""
    @State private var region=""
    @State private var instance=""
    @State private var extra=""
    var ssh:Bool {kind=="ssh" || kind=="ssh_workspace"}
    @State private var error=""
    var helpText:String {
        switch kind {
        case "ali_core":return "使用本机官方 Core 代理的回环地址。Core 的浏览器授权和 ECS 状态用的命令行配置须属于同一账号，请在本机核对。"
        case "tc_account":return "使用已授权的 tccli 账号。范围覆盖账号可访问的地域，变更须本机逐次确认。"
        case "ssh_workspace":return "预设巡检与文本工作区。主机需非 root 账号，目录权限 0700。写入须确认。"
        case "ali":return "先在这台 Mac 上用 aliyun 登录对应配置，连接后只查询指定 ECS。"
        case "tencent":return "先在这台 Mac 上用 tccli 登录对应配置，连接后只查询指定 CVM。"
        default:return "使用本机 OpenSSH 中已验证、可免交互登录的主机别名。仅运行 uptime。"
        }
    }
    func submit(){
        let item=ResourceTarget(type:kind,label:name.trimmingCharacters(in:.whitespaces),
                                profile:profile.trimmingCharacters(in:.whitespaces),
                                region:ssh ? "" : region.trimmingCharacters(in:.whitespaces),
                                instance:ssh || kind=="tc_account" ? "" : instance.trimmingCharacters(in:.whitespaces),
                                extra:["ali_core","tc_account","ssh_workspace"].contains(kind) ? extra.trimmingCharacters(in:.whitespaces) : nil)
        if let issue=pc.addResource(item){error=issue}else{dismiss()}
    }
    var body:some View {
        VStack(alignment:.leading,spacing:16){
            Text("添加资源").font(.title2.bold())
            Picker("资源类型",selection:$kind){
                Text("阿里云 Core 与 ECS · 账号级").tag("ali_core")
                Text("腾讯云 · 账号级").tag("tc_account")
                Text("SSH · 巡检与工作区").tag("ssh_workspace")
                Text("阿里云 ECS · 只读").tag("ali")
                Text("腾讯云 CVM · 只读").tag("tencent")
                Text("SSH · 只查运行时长").tag("ssh")
            }.pickerStyle(.menu)
                .onChange(of:kind){_ in error="";profile="";region="";instance="";extra=""}
            Text(helpText).foregroundStyle(.secondary).fixedSize(horizontal:false,vertical:true)
            Grid(alignment:.leading,horizontalSpacing:16,verticalSpacing:12){
                GridRow{
                    Text("显示名称")
                    TextField("例如　我的主机",text:$name)
                }
                GridRow{
                    Text(ssh ? "主机别名" : "CLI 配置名")
                    TextField(ssh ? "例如　home-nas" : "例如　work",text:$profile)
                }
                if !ssh {
                    GridRow{
                        Text("地域代码")
                        TextField((kind=="ali" || kind=="ali_core") ? "例如　cn-hangzhou" : "例如　ap-shanghai",text:$region)
                    }
                }
                if !ssh && kind != "tc_account" {
                    GridRow{
                        Text("实例 ID")
                        TextField((kind=="ali" || kind=="ali_core") ? "i- 开头" : "ins- 开头",text:$instance)
                    }
                }
                if kind=="ali_core" || kind=="ssh_workspace" {
                    GridRow {
                        Text(kind=="ali_core" ? "Core 地址" : "主机工作区")
                        TextField(kind=="ali_core" ? "http://127.0.0.1:端口/accounts/…" : "/srv/qingshan",text:$extra)
                    }
                }
            }
            Text("仅填写本地配置的名称和资源信息。请勿输入口令、密钥或令牌。")
                .font(.callout).foregroundStyle(.secondary).fixedSize(horizontal:false,vertical:true)
            if !error.isEmpty {
                Text(error).foregroundColor(.red).fixedSize(horizontal:false,vertical:true)
            }
            HStack{
                Spacer()
                Button("取消"){dismiss()}.keyboardShortcut(.cancelAction)
                Button("添加"){submit()}.keyboardShortcut(.defaultAction).buttonStyle(.borderedProminent)
            }
        }.padding(24).frame(width:480).textFieldStyle(.roundedBorder)
    }
}

private struct ResourceList:View {
    @ObservedObject var pc:Computer
    @State private var adding=false
    var body:some View {
        VStack(alignment:.leading,spacing:10){
            HStack{
                Text("资源  \(pc.resources.count) / 32").font(.headline)
                Spacer()
                Button("添加资源…"){adding=true}.disabled(pc.resources.count>=32)
            }
            if pc.resources.isEmpty {
                VStack(spacing:6){
                    Text("添加云实例或 SSH 主机").font(.headline)
                    Text("使用本机已有的 aliyun、tccli 或 OpenSSH 配置。").foregroundStyle(.secondary)
                }.frame(maxWidth:.infinity,minHeight:92).background(Color.secondary.opacity(0.07),in:RoundedRectangle(cornerRadius:8))
            } else {
                List(pc.resources,id:\.label){ item in
                    HStack{
                        VStack(alignment:.leading,spacing:3){
                            Text(item.label).font(.headline).lineLimit(1)
                            Text(item.detail).font(.caption).foregroundStyle(.secondary)
                                .lineLimit(1).truncationMode(.middle).help(item.detail)
                        }
                        Spacer()
                        Button("移除"){pc.removeResource(item)}.buttonStyle(.borderless)
                    }.padding(.vertical,2)
                }.frame(minHeight:80,maxHeight:114).listStyle(.bordered)
            }
            HStack{
                Toggle("在本机记住清单",isOn:$pc.rememberResources)
                Spacer()
                Text("变更需确认 · 最长 24 小时").font(.callout).foregroundStyle(.secondary)
            }
        }.sheet(isPresented:$adding){ResourceForm(pc:pc)}
    }
}

struct ControlPanel:View {
    @ObservedObject var pc:Computer
    @ObservedObject var updates:Updates
    @AppStorage("autoCheck") private var auto=false
    @AppStorage("autoDownload") private var automaticDownload=false
    private let tint=Color(red:0.09,green:0.46,blue:0.39)
    var body:some View {
        VStack(alignment:.leading,spacing:16){
            HStack(spacing:12){
                Image(systemName:"mountain.2.fill").font(.system(size:28,weight:.medium)).foregroundColor(tint)
                VStack(alignment:.leading){Text("晴山客户端 · 预览版").font(.title2.bold());Text("macOS   /   "+Feed.current).font(.caption).foregroundStyle(.secondary)}
                Spacer()
                Text(pc.phase).foregroundColor(tint).font(.headline)
            }
            Picker("",selection:$pc.screen){
                Text("连接与授权").tag(0)
                Text("启动与连接").tag(2)
                Text(updates.item == nil ? "版本说明" : "版本说明  •").tag(1)
            }.pickerStyle(.segmented).labelsHidden()
            if pc.screen==0{connection}else if pc.screen==2{settings}else{updatePage}
        }.padding(26).frame(width:660,height:656,alignment:.topLeading).tint(tint)
        .background(WindowTracker(pc:pc))
        .disabled(pc.preparingInstall)
        .onReceive(NotificationCenter.default.publisher(for:NSApplication.didBecomeActiveNotification)){_ in pc.refreshLogin()}
    }
    var connection: some View {
        VStack(alignment:.leading,spacing:13){
            Group{
                Picker("本次授权",selection:Binding(get:{pc.resourceMode},set:{pc.selectMode($0)})){
                    Text("文件与电脑").tag(false)
                    Text("云与 SSH").tag(true)
                }.pickerStyle(.segmented)
                HStack{
                    Text("连接线路").font(.headline)
                    Spacer()
                    if pc.resourceMode {
                        Label("OpenAI 官方隧道",systemImage:"lock.shield").foregroundStyle(.secondary)
                    } else {
                        Picker("",selection:$pc.backup){
                            Text("OpenAI 官方").tag(false)
                            Text("自有只读备用").tag(true)
                        }.frame(width:192)
                    }
                }
                if pc.usingBackup {
                    TextField("自己的备用服务域名，不含路径",text:$pc.domain)
                    Text("备用仅支持只读，不发送 OpenAI 密钥。").foregroundStyle(.secondary)
                }else{
                    TextField("本机专用 Tunnel ID",text:$pc.tunnel)
                    SecureField(pc.remember ? "运行密钥，留空使用已保存的密钥":"运行密钥",text:$pc.secret)
                    HStack{Toggle("用本机钥匙串保存",isOn:$pc.remember);Spacer();Button("忘记连接信息"){pc.forget()}.buttonStyle(.link)}
                }
                Divider()
                if pc.resourceMode {ResourceList(pc:pc)}else{fileList}
            }.disabled(pc.active || pc.selecting)
            Spacer(minLength:0)
            if pc.active && !pc.checking {
                Label(pc.keep ? "关窗后继续共享，可从菜单栏停止" : "关窗停止共享，菜单栏保留",systemImage:"menubar.rectangle")
                    .font(.callout).foregroundStyle(.secondary)
            }
            Text(pc.status).font(.callout).foregroundStyle(.secondary).lineLimit(3).textSelection(.enabled)
            HStack{
                Link("管理隧道",destination:URL(string:"https://platform.openai.com/settings/organization/tunnels")!)
                Spacer()
                Button(pc.resourceMode ? "检查配置" : "本机自检"){pc.launch(check:true)}.disabled(pc.active || pc.selecting || !pc.hasSelection)
                Button(pc.active ? (pc.checking ? "停止自检" : "停止共享") : pc.usingBackup ? "连接备用" : "连接 OpenAI"){
                    if pc.active{pc.stop()}else{pc.launch(check:false)}
                }.buttonStyle(.borderedProminent).disabled(pc.selecting || (!pc.active && !pc.hasSelection))
            }.controlSize(.large)
        }.textFieldStyle(.roundedBorder)
    }
    var fileList:some View {
        VStack(alignment:.leading,spacing:13){
            HStack{
                Text("授权位置  \(pc.roots.count)").font(.headline);Spacer()
                Button("选择文件夹"){pc.choose(all:false)}
                Button("一键授权整个 Mac"){pc.choose(all:true)}
                Button("清空"){pc.clearSelection()}
            }
            List(pc.roots.indices,id:\.self){ i in
                HStack{
                    Text(pc.roots[i]["path"] as? String ?? "").lineLimit(1).truncationMode(.middle)
                    Spacer()
                    Text(pc.write && !pc.backup && pc.roots[i]["locked"] as? Bool != true ? "读写" : "只读").foregroundStyle(.secondary)
                }
            }.frame(minHeight:70,maxHeight:108).listStyle(.bordered)
            HStack(spacing:32){
                Toggle("完全读写（普通文件）",isOn:$pc.write)
                Toggle("自动续期",isOn:$pc.renew)
            }.disabled(pc.backup)
        }
    }
    var settings: some View {
        VStack(alignment:.leading,spacing:15){
            Label("启动与窗口",systemImage:"menubar.rectangle").font(.headline)
            Toggle("登录 Mac 时打开晴山客户端预览版",isOn:Binding(
                get:{pc.login == .enabled || pc.login == .requiresApproval},
                set:{pc.setLogin($0)}))
            HStack {
                Text(pc.login == .requiresApproval ? "需要你在系统设置中允许登录项。" :
                     pc.loginNotice.isEmpty ? "登录时只打开应用，连接需要本机确认。" : pc.loginNotice)
                Spacer()
                Button("打开登录项"){SMAppService.openSystemSettingsLoginItems()}.buttonStyle(.link)
            }.font(.callout).foregroundStyle(.secondary)
            Divider()
            Group {
                Toggle("关闭主窗口后继续共享",isOn:$pc.keep)
                Text("菜单栏可随时查看状态、停止共享或退出。关闭此选项后，关窗即停止本次共享。")
                    .font(.callout).foregroundStyle(.secondary)
                Divider()
                Label("连接偏好",systemImage:"folder").font(.headline)
                Toggle("记住文件模式确认的位置、线路和权限选项",isOn:$pc.rememberChoices)
                Text("连接成功后在本机保存。下次打开会重新核对位置，不会加入新磁盘。关闭选项即清除这份记录。密钥仅由钥匙串开关管理。")
                    .font(.callout).foregroundStyle(.secondary).fixedSize(horizontal:false,vertical:true)
                Toggle("OpenAI 连接中断时自动重连",isOn:$pc.reconnect)
                Text("仅在本次授权有效时重试。手动停止、退出应用、授权到期或目录变化后不会恢复共享。")
                    .font(.callout).foregroundStyle(.secondary).fixedSize(horizontal:false,vertical:true)
            }.disabled(pc.active || pc.selecting)
            Spacer(minLength:0)
            if pc.active { Text("如需更改共享偏好，请先停止当前连接。").font(.callout).foregroundStyle(.secondary) }
            HStack {
                Spacer()
                Button("返回连接与授权"){pc.screen=0}.controlSize(.large)
            }
        }.padding(.top,4)
    }
    var updatePage:some View {
        VStack(alignment:.leading,spacing:18){
            Spacer()
            Image(systemName:"mountain.2.fill").font(.system(size:44)).foregroundColor(tint)
            Text("晴山客户端 5.1.0 · 独立预览").font(.title.bold())
            Text("预览版单独安装，不接收正式版更新。此安装包未通过 Apple 公证。")
            Text("请先在本机安装对应的命令行工具并配置账号或 SSH 别名。切换模块前停止连接，重新连接后刷新 ChatGPT 的工具目录。")
            Text("账号级操作需要本机配置云工具或 SSH。不要将密码、密钥或令牌填写在资源信息中。").foregroundStyle(.secondary)
            Button("返回连接与授权"){pc.screen=0}.controlSize(.large)
            Spacer()
        }
    }
}

private struct WindowTracker:NSViewRepresentable {
    let pc:Computer
    final class Probe:NSView {
        weak var owner:Computer?
        override func viewDidMoveToWindow() {
            super.viewDidMoveToWindow()
            if let window=window {owner?.mainWindow=window}
        }
    }
    func makeNSView(context:Context)->Probe {let view=Probe();view.owner=pc;return view}
    func updateNSView(_ view:Probe,context:Context){if let window=view.window{pc.mainWindow=window}}
}

@MainActor final class AppDelegate:NSObject,NSApplicationDelegate {
    let pc=Computer()
    let updates=Updates()
    private var periodic:Task<Void,Never>?
    func applicationDidFinishLaunching(_ notification:Notification) {
        NotificationCenter.default.addObserver(self,selector:#selector(closing(_:)),name:NSWindow.willCloseNotification,object:nil)
        pc.restoreChoices()
    }
    @objc func closing(_ event:Notification){
        guard let window=event.object as? NSWindow,window === pc.mainWindow else{return}
        pc.closed()
    }
    func applicationShouldTerminateAfterLastWindowClosed(_ sender:NSApplication)->Bool{false}
    func applicationWillTerminate(_ notification:Notification){
        periodic?.cancel();pc.stop()
    }
}

private struct MenuControls:View {
    @Environment(\.openWindow) private var openWindow
    @ObservedObject var pc:Computer
    @ObservedObject var updates:Updates
    func show(_ page:Int){
        pc.screen=page
        openWindow(id:"main")
        NSApp.activate(ignoringOtherApps:true)
        pc.mainWindow?.makeKeyAndOrderFront(nil)
    }
    var body:some View {
        Text("晴山客户端 · 预览版 · "+pc.phase)
        if pc.active {
            if pc.resourceMode {
                Text("云与 SSH · \(pc.resources.count) 项资源")
            }else{
                Text("已选 \(pc.roots.count) 个位置 · "+(pc.write && !pc.backup ? "含读写授权" : "只读"))
            }
            Button(pc.checking ? "停止自检":"停止共享"){pc.stop()}.disabled(pc.phase=="正在停止")
        }
        Divider()
        Button("打开主窗口"){show(0)}
        Button("启动与连接…"){show(2)}
        Button(updates.file != nil ? "新版已就绪…" : updates.item != nil ? "发现新版…" : "版本说明…"){show(1)}
        Divider()
        Button(pc.active ? "停止并退出晴山客户端预览版" : "退出晴山客户端预览版"){NSApp.terminate(nil)}
    }
}

private struct MenuIcon:View {
    @ObservedObject var pc:Computer
    @ObservedObject var updates:Updates
    var body:some View {
        let icon = pc.phase=="正在重连" ? "arrow.triangle.2.circlepath" :
            pc.active ? "mountain.2.fill" : updates.item != nil ? "arrow.down.circle" : "mountain.2"
        Image(systemName:icon).accessibilityLabel("晴山客户端 · 预览版 · "+pc.phase)
    }
}

#if !QS_WINDOW_TEST
@main struct Qingshan:App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) var delegate
    var body:some Scene {
        Window("晴山客户端 · 预览版",id:"main"){
            ControlPanel(pc:delegate.pc,updates:delegate.updates)
        }.windowResizability(.contentSize)
        MenuBarExtra {
            MenuControls(pc:delegate.pc,updates:delegate.updates)
        } label: {
            MenuIcon(pc:delegate.pc,updates:delegate.updates)
        }
    }
}
#endif
