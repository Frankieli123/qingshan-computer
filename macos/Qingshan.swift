import AppKit
import SwiftUI
import Security
import ServiceManagement

enum Vault {
    static func query(_ center:Bool)->[String:Any] {
        [kSecClass as String:kSecClassGenericPassword,kSecAttrService as String:(center ? "QingshanComputer.HomeDevice" : "QingshanComputer.LocalRuntime"),kSecAttrAccount as String:"current"]
    }
    static func get(center:Bool=false) -> String? {
        var req=query(center);req[kSecReturnData as String]=true
        var result:CFTypeRef?
        guard SecItemCopyMatching(req as CFDictionary,&result)==errSecSuccess,let data=result as? Data else{return nil}
        return String(data:data,encoding:.utf8)
    }
    static func store(_ value:String,center:Bool=false)->Bool {
        var q=query(center)
        let replacement=[kSecValueData as String:Data(value.utf8)]
        let status=SecItemUpdate(q as CFDictionary,replacement as CFDictionary)
        if status==errSecSuccess{return true}
        guard status==errSecItemNotFound else{return false}
        q[kSecValueData as String]=Data(value.utf8)
        q[kSecAttrAccessible as String]=kSecAttrAccessibleWhenUnlockedThisDeviceOnly
        return SecItemAdd(q as CFDictionary,nil)==errSecSuccess
    }
    static func erase(center:Bool=false)->Bool {
        let status=SecItemDelete(query(center) as CFDictionary)
        return status==errSecSuccess || status==errSecItemNotFound
    }
}

typealias Row=[String:Any]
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
    // One explicit user action per child. No credentials in process arguments.
    static func centerRequest(_ request:Row) throws -> Row {
        let proc=try process("home_link")
        let input=Pipe(),output=Pipe()
        proc.standardInput=input;proc.standardOutput=output
        let bytes=try JSONSerialization.data(withJSONObject:request)
        guard bytes.count<4096 else{throw CocoaError(.fileReadCorruptFile)}
        try proc.run()
        try input.fileHandleForWriting.write(contentsOf:bytes)
        try input.fileHandleForWriting.close()
        let response=output.fileHandleForReading.readDataToEndOfFile()
        proc.waitUntilExit()
        guard proc.terminationStatus==0,let data=try JSONSerialization.jsonObject(with:response) as? Row,
              data["ok"] as? Bool == true else{throw CocoaError(.fileReadCorruptFile)}
        return data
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
    @Published var center=false
    @Published var origin=""
    @Published var pairCode=""
    @Published var boundLabel=""
    @Published var boundWrite=false
    var centerBound:Bool {!boundLabel.isEmpty}
    var centerReadOnly:Bool {center && centerBound && !boundWrite}
    var effectiveWrite:Bool {write && !backup && !centerReadOnly}
    func savedCenter()->Row? {
        guard let raw=Vault.get(center:true),
              let data=(try? JSONSerialization.jsonObject(with:Data(raw.utf8))) as? Row,
              data["origin"] is String,data["binding"] is String,data["id"] is String,
              data["label"] is String,data["writable"] is Bool else{return nil}
        return data
    }
    func route(_ value:Int) {
        guard !active && !selecting else{return}
        backup=value==1;center=value==2;pairCode=""
        if center {
            if let saved=savedCenter() {
                origin=saved["origin"] as? String ?? ""
                boundLabel=saved["label"] as? String ?? ""
                boundWrite=saved["writable"] as? Bool == true
                if !boundWrite {write=false}
                status="已绑定。请核对本次共享位置和读写权限。"
            }else{
                boundLabel="";boundWrite=false
                status="请填写可信的私有 HTTPS 地址和管理网页生成的配对码。"
            }
        }
    }
    func bindCenter(){
        guard center && !active && !selecting && !centerBound else{return}
        let address=origin.trimmingCharacters(in:.whitespacesAndNewlines)
        let code=pairCode.trimmingCharacters(in:.whitespacesAndNewlines).uppercased()
        guard address.hasPrefix("https://"),
              code.range(of:#"\A[0-9A-F]{24}\z"#,options:.regularExpression) != nil
              else{status="请检查 HTTPS 地址和 24 位配对码。";return}
        guard Vault.get(center:true)==nil else{route(2);return}
        selecting=true;pairCode="";status="正在绑定管理中心…"
        Task {
            defer {selecting=false}
            do {
                var saved=try await Task.detached {
                    try Local.centerRequest(["op":"bind","origin":address,"code":code])
                }.value
                saved.removeValue(forKey:"ok")
                saved["origin"]=address
                let data=try JSONSerialization.data(withJSONObject:saved)
                guard let value=String(data:data,encoding:.utf8),Vault.store(value,center:true) else{
                    status="钥匙串保存失败，请在管理网页解除本次绑定。";return
                }
                origin=address
                boundLabel=saved["label"] as? String ?? ""
                boundWrite=saved["writable"] as? Bool == true
                write=false
                status="已绑定此 Mac。连接前请核对共享位置，绑定本身不会共享文件。"
            }catch{status="绑定未确认。请核对地址、证书和配对码，并在管理网页检查绑定状态。"}
        }
    }
    func forgetCenter(){
        guard center && !active && !selecting && centerBound else{return}
        let alert=NSAlert()
        alert.messageText="解除管理中心绑定？"
        alert.informativeText="将通知管理中心并删除本机钥匙串中的绑定。下次需要重新配对。"
        alert.addButton(withTitle:"取消");alert.addButton(withTitle:"解除绑定")
        guard alert.runModal() == .alertSecondButtonReturn else{return}
        guard let saved=savedCenter(),let address=saved["origin"] as? String,
              let key=saved["binding"] as? String else{status="钥匙串未允许读取，请在管理网页核对绑定。";return}
        selecting=true;status="正在解绑…"
        Task {
            defer {selecting=false}
            let result=try? await Task.detached {
                try Local.centerRequest(["op":"forget","origin":address,"binding":key])
            }.value
            guard Vault.erase(center:true) else{status="请在钥匙串和管理网页核对绑定。";return}
            boundLabel="";boundWrite=false;origin="";pairCode="";write=false
            status=result != nil ? "已解除绑定。" : "已移除本机绑定。管理中心未确认，请在网页手动解绑。"
        }
    }
    @Published var domain=UserDefaults.standard.string(forKey:"qBackup") ?? ""
    @Published var write=false
    @Published var renew=false
    @Published var full=false
    @Published var roots:[Row]=[]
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
            if !rememberChoices {Choices.clear();UserDefaults.standard.removeObject(forKey:"qHomeRoute")}
        }
    }
    @Published var login=SMAppService.mainApp.status
    @Published var loginNotice=""
    @Published var checking=false
    @Published var preparingInstall=false
    weak var mainWindow:NSWindow?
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
        UserDefaults.standard.removeObject(forKey:"qHomeRoute")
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
                if UserDefaults.standard.bool(forKey:"qHomeRoute") {
                    selecting=false
                    route(2)
                }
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
        let paths=manual,allowed=effectiveWrite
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
        clearSelection();UserDefaults.standard.removeObject(forKey:"qBackup")
        UserDefaults.standard.removeObject(forKey:"qTunnel")
        UserDefaults.standard.removeObject(forKey:"qRemember")
        status="已清除保存的隧道信息。"
    }
    func launch(check:Bool){
        guard !active && !selecting && !preparingInstall && !roots.isEmpty else{return}
        var rows=roots
        for i in rows.indices{rows[i]["writable"]=effectiveWrite && rows[i]["locked"] as? Bool != true}
        let route=center ? origin+" · "+boundLabel : (backup ? domain : "OpenAI · "+String(tunnel.suffix(6)))
        var config:Row=["check":check,"roots":rows,"renew":renew && !backup,"all_mac":full,"backup":backup && !check,"reconnect":reconnect && !backup]
        if !check {
            if center {
                guard centerBound,let saved=savedCenter(),saved["origin"] as? String == origin,
                      saved["label"] as? String == boundLabel,saved["writable"] as? Bool == boundWrite
                      else{status="请先在本机绑定管理中心。";return}
                config["home"]=saved
            }else if backup {
                guard !domain.isEmpty else{status="请填写自有只读备用服务域名。";return}
                config["backup_host"]=domain
            }else {
                guard tunnel.range(of:#"\Atunnel_[a-f0-9]{32}\z"#,options:.regularExpression) != nil else{status="请核对本机 Tunnel ID。";return}
                if secret.isEmpty && remember && UserDefaults.standard.string(forKey:"qTunnel")==tunnel {secret=Vault.get() ?? ""}
                guard secret.hasPrefix("sk-"),!secret.hasPrefix("sk-admin"),secret.count>=16 else{status="需要受限的运行密钥。";return}
                config["key"]=secret;config["tunnel_id"]=tunnel
            }
            let alert=NSAlert()
            alert.messageText="允许本次共享 \(rows.count) 个位置？"
            let access=effectiveWrite ? "可直接修改普通文件、源码和扩展清单。重新加载扩展后，修改可能生效。" : "仅读取普通文件。"
            let duration=renew && !backup ? "应用运行期间自动续期。" : "最长 24 小时。"
            let closing=keep ? "关闭窗口后仍共享。请从菜单栏停止或退出。" : "关闭窗口即停止共享。"
            let retry = !backup && reconnect ? "断线时仅重连本次位置。" : ""
            alert.informativeText="目标 \(route)\n\(access)\n\(duration)\n\(closing)\(retry)\n确认下方目录和工作区可信。"
            let scroll=NSScrollView(frame:NSRect(x:0,y:0,width:385,height:120))
            let list=NSTextView(frame:scroll.contentView.bounds)
            list.isEditable=false;list.isVerticallyResizable=true;list.autoresizingMask=[.width]
            list.string=rows.map{($0["writable"] as? Bool == true ? "读写  " : "只读  ")+($0["path"] as? String ?? "")}.joined(separator:"\n")
            scroll.documentView=list;scroll.hasVerticalScroller=true;alert.accessoryView=scroll
            alert.addButton(withTitle:"取消");alert.addButton(withTitle:"开始共享")
            guard alert.runModal() == .alertSecondButtonReturn else{return}
            if !backup && !center {
                if remember{
                    guard Vault.store(secret) else{status="钥匙串拒绝保存。请核对权限或取消勾选保存。";return}
                    UserDefaults.standard.set(tunnel,forKey:"qTunnel")
                }else if UserDefaults.standard.bool(forKey:"qRemember"){
                    guard Vault.erase() else{status="无法清除上次保存的凭据。";return}
                    UserDefaults.standard.removeObject(forKey:"qTunnel")
                }
                UserDefaults.standard.set(remember,forKey:"qRemember")
            } else if backup {UserDefaults.standard.set(domain,forKey:"qBackup")}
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
            phase=check ? "自检中":"连接中";status="正在核对授权位置…"
            if !check && remember && !backup && !center{secret=""}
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
                                if !check && (state=="ready" || state=="connected") && owner.rememberChoices {
                                    Choices.store(owner.roots,all:owner.full,write:owner.effectiveWrite,renew:owner.renew,backup:owner.backup)
                                    UserDefaults.standard.set(owner.center,forKey:"qHomeRoute")
                                }
                            }
                        }
                    }
                }
                child.waitUntilExit()
                DispatchQueue.main.async{ [weak self] in
                    guard let owner=self,owner.generation==ticket else{return}
                    if owner.status=="正在核对授权位置…"{owner.status="未收到服务响应。请检查 Python 3.9+、运行环境与系统权限。"}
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
                VStack(alignment:.leading){Text("晴山文件连接").font(.title2.bold());Text("macOS   /   "+Feed.current).font(.caption).foregroundStyle(.secondary)}
                Spacer()
                Text(pc.phase).foregroundColor(tint).font(.headline)
            }
            Picker("",selection:$pc.screen){
                Text("连接与授权").tag(0)
                Text("启动与连接").tag(2)
                Text(updates.item == nil ? "软件更新" : "软件更新  •").tag(1)
            }.pickerStyle(.segmented).labelsHidden()
            if pc.screen==0{connection}else if pc.screen==2{settings}else{updatePage}
        }.padding(26).frame(width:640,height:602,alignment:.topLeading).tint(tint)
        .background(WindowTracker(pc:pc))
        .disabled(pc.preparingInstall)
        .onReceive(NotificationCenter.default.publisher(for:NSApplication.didBecomeActiveNotification)){_ in pc.refreshLogin()}
    }
    var connection: some View {
        VStack(alignment:.leading,spacing:13){
            Group{
                HStack(spacing:12){
                    Text("访问权限").font(.headline)
                    Picker("访问权限",selection:Binding(get:{pc.effectiveWrite},set:{pc.write=$0})){
                        Text("只读").tag(false)
                        Text("完全读写").tag(true)
                    }.pickerStyle(.segmented).labelsHidden().frame(width:196)
                    .disabled(pc.centerReadOnly).help("完全读写（含源码和扩展清单）")
                    Spacer()
                    Toggle("自动续期",isOn:$pc.renew)
                }.disabled(pc.backup)
                HStack{
                    Text("连接线路").font(.headline)
                    Spacer()
                    Picker("",selection:Binding(get:{pc.center ? 2 : (pc.backup ? 1 : 0)},set:{pc.route($0)})){
                        Text("晴山管理中心").tag(2)
                        Text("OpenAI 官方").tag(0)
                        Text("自有只读备用").tag(1)
                    }.frame(width:213)
                }
                if pc.center {
                    centerFields
                }else if pc.backup {
                    TextField("自己的备用服务域名，不含路径",text:$pc.domain)
                    Text("备用仅支持只读，不发送 OpenAI 密钥。").foregroundStyle(.secondary)
                }else{
                    TextField("本机专用 Tunnel ID",text:$pc.tunnel)
                    SecureField(pc.remember ? "运行密钥，留空使用已保存的密钥":"运行密钥",text:$pc.secret)
                    HStack{Toggle("用本机钥匙串保存",isOn:$pc.remember);Spacer();Button("忘记连接信息"){pc.forget()}.buttonStyle(.link)}
                }
                Divider()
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
                        Text(pc.effectiveWrite && pc.roots[i]["locked"] as? Bool != true ? "读写" : "只读").foregroundStyle(.secondary)
                    }
                }.frame(minHeight:70,maxHeight:108).listStyle(.bordered)

            }.disabled(pc.active || pc.selecting)
            Spacer(minLength:0)
            if pc.active && !pc.checking {
                Label(pc.keep ? "关窗后继续共享，可从菜单栏停止" : "关窗停止共享，菜单栏保留",systemImage:"menubar.rectangle")
                    .font(.callout).foregroundStyle(.secondary)
            }
            Text(pc.status).font(.callout).foregroundStyle(.secondary).lineLimit(3).textSelection(.enabled)
            HStack{
                if !pc.center {Link("管理隧道",destination:URL(string:"https://platform.openai.com/settings/organization/tunnels")!)}
                Spacer()
                Button("本机自检"){pc.launch(check:true)}.disabled(pc.active || pc.selecting || pc.roots.isEmpty)
                Button(pc.active ? "停止共享" : pc.center ? "连接管理中心" : pc.backup ? "连接备用" : "连接 OpenAI"){
                    if pc.active{pc.stop()}else{pc.launch(check:false)}
                }.buttonStyle(.borderedProminent).disabled(pc.selecting || pc.roots.isEmpty || (pc.center && !pc.centerBound))
            }.controlSize(.large)
        }.textFieldStyle(.roundedBorder)
    }
    @ViewBuilder var centerFields:some View {
        if pc.centerBound {
            HStack {
                Label(pc.boundLabel,systemImage:"link").lineLimit(1)
                Text(pc.boundWrite ? "可申请读写" : "只读绑定").foregroundStyle(.secondary)
                Spacer()
                Button("解除绑定"){pc.forgetCenter()}.buttonStyle(.link)
            }
            Text(pc.origin).lineLimit(1).truncationMode(.middle).textSelection(.enabled)
            Text("停止共享保留绑定。管理网页可随时解绑。").font(.callout).foregroundStyle(.secondary)
        }else{
            TextField("私有管理地址  https://",text:$pc.origin)
            HStack {
                SecureField("一次性配对码",text:$pc.pairCode)
                Button("绑定此 Mac"){pc.bindCenter()}.disabled(pc.pairCode.isEmpty || pc.origin.isEmpty)
            }
            Text("仅在这台 Mac 的钥匙串保存绑定。").font(.callout).foregroundStyle(.secondary)
        }
    }
    var settings: some View {
        VStack(alignment:.leading,spacing:15){
            Label("启动与窗口",systemImage:"menubar.rectangle").font(.headline)
            Toggle("登录 Mac 时打开晴山文件连接",isOn:Binding(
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
                Toggle("记住本次确认的位置、线路和权限选项",isOn:$pc.rememberChoices)
                Text("连接成功后在本机保存。下次打开会重新核对位置，不会加入新磁盘。关闭选项即清除这份记录。密钥仅由钥匙串开关管理。")
                    .font(.callout).foregroundStyle(.secondary).fixedSize(horizontal:false,vertical:true)
                Toggle("管理中心或 OpenAI 断线时自动重连",isOn:$pc.reconnect)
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
        VStack(alignment:.leading,spacing:22){
            Spacer()
            Image(systemName:"arrow.down.circle").font(.system(size:44)).foregroundColor(tint)
            Text("软件更新").font(.title.bold())
            Text(updates.message).textSelection(.enabled)
            if updates.busy {ProgressView().progressViewStyle(.linear)}
            VStack(alignment:.leading,spacing:10){
                Toggle("启动时和运行期间每天检查正式版",isOn:Binding(get:{auto},set:{enabled in
                    auto=enabled
                    if !enabled {automaticDownload=false}
                    else {updates.check()}
                }))
                Toggle("发现新版后自动下载并校验",isOn:Binding(get:{automaticDownload && auto},set:{on in
                    automaticDownload=on && auto
                    if on && auto && updates.item != nil && updates.file==nil {updates.download()}
                })).disabled(!auto)
            }
            Text("自动下载不会中断共享。确认安装时会停止共享，并打开 macOS 安装器。安装包尚未通过 Apple 公证，系统可能提示无法验证开发者。").font(.callout).foregroundStyle(.secondary)
            Spacer()
            HStack{
                Link("更新中心",destination:Feed.pages.deletingLastPathComponent())
                Spacer()
                if updates.item != nil {
                    Button("重新检查"){updates.check()}.buttonStyle(.bordered)
                }
                if updates.file != nil {
                    if let url=updates.file {
                        Button("在访达中显示"){NSWorkspace.shared.activateFileViewerSelecting([url])}
                            .buttonStyle(.bordered)
                    }
                    Button(pc.active ? "停止共享并安装" : "退出并安装"){
                        updates.install(isActive:{pc.active},prepare:{pc.preparingInstall=true;pc.stop()},
                                        finish:{pc.preparingInstall=false})
                    }.disabled(pc.selecting || pc.checking)
                }else if updates.item != nil {
                    Button("下载并校验"){updates.download()}
                }else{
                    Button("检查更新"){updates.check()}
                }
            }.disabled(updates.busy).buttonStyle(.borderedProminent).controlSize(.large)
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
        if UserDefaults.standard.bool(forKey:"autoCheck"){updates.check(automatic:true)}
        periodic=Task { [weak self] in
            while !Task.isCancelled {
                do {try await Task.sleep(nanoseconds:86_400_000_000_000)} catch {return}
                guard let self=self else{return}
                if UserDefaults.standard.bool(forKey:"autoCheck"){self.updates.check(automatic:true)}
            }
        }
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
        Text("晴山文件连接 · "+pc.phase)
        if pc.active {
            Text("已选 \(pc.roots.count) 个位置 · "+(pc.effectiveWrite ? "含读写授权" : "只读"))
            Button(pc.checking ? "停止自检":"停止共享"){pc.stop()}.disabled(pc.phase=="正在停止")
        }
        Divider()
        Button("打开主窗口"){show(0)}
        Button("启动与连接…"){show(2)}
        Button(updates.file != nil ? "新版已就绪…" : updates.item != nil ? "发现新版…" : "软件更新…"){show(1)}
        Divider()
        Button(pc.active ? "停止并退出晴山文件连接" : "退出晴山文件连接"){NSApp.terminate(nil)}
    }
}

private struct MenuIcon:View {
    @ObservedObject var pc:Computer
    @ObservedObject var updates:Updates
    var body:some View {
        let icon = pc.phase=="正在重连" ? "arrow.triangle.2.circlepath" :
            pc.active ? "mountain.2.fill" : updates.item != nil ? "arrow.down.circle" : "mountain.2"
        Image(systemName:icon).accessibilityLabel("晴山文件连接 · "+pc.phase)
    }
}

#if !QS_WINDOW_TEST
@main struct Qingshan:App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) var delegate
    var body:some Scene {
        Window("晴山文件连接",id:"main"){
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
