import AppKit
import SwiftUI
import Security

enum Vault {
    static var query:[String:Any] {
        [kSecClass as String:kSecClassGenericPassword,kSecAttrService as String:"QingshanComputer.LocalRuntime",kSecAttrAccount as String:"current"]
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
    static func preview(_ manual:[String]?,write:Bool) throws->Row {
        let props:[URLResourceKey]=[.volumeIsLocalKey,.volumeIsReadOnlyKey,.volumeUUIDStringKey]
        let mounts=(FileManager.default.mountedVolumeURLs(includingResourceValuesForKeys:props,options:.skipHiddenVolumes) ?? []).map {url -> Row in
            let v=try? url.resourceValues(forKeys:Set(props))
            return ["path":url.path,"network":v?.volumeIsLocal==false,"readonly":v?.volumeIsReadOnly==true,"uuid":v?.volumeUUIDString ?? ""]
        }
        var config:Row=["mounts":mounts,"full":write]
        if let manual=manual{config["manual"]=manual}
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
    @Published var status="请选择共享位置。默认只读。"
    @Published var phase="未连接"
    @Published var active=false
    @Published var selecting=false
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
        secret="";tunnel="";remember=false
        UserDefaults.standard.removeObject(forKey:"qTunnel")
        UserDefaults.standard.removeObject(forKey:"qRemember")
        status="已清除保存的隧道信息。"
    }
    func launch(check:Bool){
        guard !active && !selecting && !roots.isEmpty else{return}
        var rows=roots
        for i in rows.indices{rows[i]["writable"]=write && !backup && rows[i]["locked"] as? Bool != true}
        let route=backup ? domain : "OpenAI · "+String(tunnel.suffix(6))
        var config:Row=["check":check,"roots":rows,"renew":renew && !backup,"all_mac":full,"backup":backup && !check]
        if !check {
            if backup {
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
            let access=write && !backup ? "普通文件可以修改、覆盖和移入恢复区。" : "仅读取普通文件。"
            let duration=renew && !backup ? "本机窗口保持开启时自动续期。" : "最长 24 小时。"
            alert.informativeText="目标 \(route)\n\(access)\n\(duration)\n确认下方目录和工作区可信。"
            let scroll=NSScrollView(frame:NSRect(x:0,y:0,width:385,height:120))
            let list=NSTextView(frame:scroll.contentView.bounds)
            list.isEditable=false;list.isVerticallyResizable=true;list.autoresizingMask=[.width]
            list.string=rows.map{($0["writable"] as? Bool == true ? "读写  " : "只读  ")+($0["path"] as? String ?? "")}.joined(separator:"\n")
            scroll.documentView=list;scroll.hasVerticalScroller=true;alert.accessoryView=scroll
            alert.addButton(withTitle:"取消");alert.addButton(withTitle:"开始共享")
            guard alert.runModal() == .alertSecondButtonReturn else{return}
            if !backup {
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
            task=child;pipe=input;active=true
            generation+=1
            let ticket=generation
            phase=check ? "自检中":"连接中";status="正在核对授权位置…"
            if !check && remember && !backup{secret=""}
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
                                owner.status=msg
                                if ["ready","connected"].contains(state){owner.phase="已连接"}
                                if state=="starting"{owner.phase="连接中"}
                            }
                        }
                    }
                }
                child.waitUntilExit()
                DispatchQueue.main.async{ [weak self] in
                    guard let owner=self,owner.generation==ticket else{return}
                    if owner.status=="正在核对授权位置…"{owner.status="未收到服务响应。请检查 Python 3.9+、运行环境与系统权限。"}
                    owner.phase="未连接";owner.active=false;owner.pipe=nil;owner.task=nil
                }
            }
        }catch{status="服务启动失败，请检查 Python 3.9+ 是否可用。"}
    }
    func stop(){
        guard active else{return}
        phase="正在停止"
        try? pipe?.fileHandleForWriting.close()
        if let task=task,task.isRunning{task.terminate()}
    }
}

struct ControlPanel:View {
    @StateObject private var pc=Computer()
    @StateObject private var updates=Updates()
    @AppStorage("autoCheck") private var auto=false
    @State private var screen=0
    @State private var started=false
    private let tint=Color(red:0.09,green:0.46,blue:0.39)
    var body:some View {
        VStack(alignment:.leading,spacing:16){
            HStack(spacing:12){
                Image(systemName:"mountain.2.fill").font(.system(size:28,weight:.medium)).foregroundColor(tint)
                VStack(alignment:.leading){Text("晴山文件连接").font(.title2.bold());Text("macOS   /   "+Feed.current).font(.caption).foregroundStyle(.secondary)}
                Spacer()
                Text(pc.phase).foregroundColor(tint).font(.headline)
            }
            Picker("",selection:$screen){
                Text("连接与授权").tag(0)
                Text(updates.item == nil ? "软件更新" : "软件更新  •").tag(1)
            }.pickerStyle(.segmented).labelsHidden()
            if screen==0{connection}else{updatePage}
        }.padding(26).frame(width:640,height:570,alignment:.topLeading).tint(tint)
        .onAppear{if !started{started=true;if auto{updates.check()}}}
        .onReceive(NotificationCenter.default.publisher(for:NSApplication.willTerminateNotification)){_ in pc.stop()}
    }
    var connection: some View {
        VStack(alignment:.leading,spacing:13){
            Group{
                HStack{
                    Text("连接线路").font(.headline)
                    Spacer()
                    Picker("",selection:$pc.backup){
                        Text("OpenAI 官方").tag(false)
                        Text("自有只读备用").tag(true)
                    }.frame(width:192)
                }
                if pc.backup {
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
                    Button("清空"){pc.roots=[];pc.full=false}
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
            }.disabled(pc.active || pc.selecting)
            Spacer(minLength:0)
            Text(pc.status).font(.callout).foregroundStyle(.secondary).lineLimit(3).textSelection(.enabled)
            HStack{
                Link("管理隧道",destination:URL(string:"https://platform.openai.com/settings/organization/tunnels")!)
                Spacer()
                Button("本机自检"){pc.launch(check:true)}.disabled(pc.active || pc.selecting || pc.roots.isEmpty)
                Button(pc.active ? "停止共享" : pc.backup ? "连接备用" : "连接 OpenAI"){
                    if pc.active{pc.stop()}else{pc.launch(check:false)}
                }.buttonStyle(.borderedProminent).disabled(pc.selecting || pc.roots.isEmpty)
            }.controlSize(.large)
        }.textFieldStyle(.roundedBorder)
    }
    var updatePage:some View {
        VStack(alignment:.leading,spacing:22){
            Spacer()
            Image(systemName:"arrow.down.circle").font(.system(size:44)).foregroundColor(tint)
            Text("软件更新").font(.title.bold())
            Text(updates.message).textSelection(.enabled)
            if updates.busy {ProgressView().progressViewStyle(.linear)}
            Toggle("每次打开晴山文件连接时自动检查正式版",isOn:$auto)
            Text("下载后校验文件大小和 SHA-256。安装需停止共享并由你在本机确认。").font(.callout).foregroundStyle(.secondary)
            Spacer()
            HStack{
                Link("查看发布记录",destination:URL(string:ReleaseInfo.site+"/releases")!)
                Spacer()
                if updates.file != nil {
                    Button(pc.active ? "请先停止共享" : "退出并安装"){updates.install(stopped:!pc.active && !pc.selecting)}
                        .disabled(pc.active || pc.selecting)
                }else if updates.item != nil {
                    Button("下载并校验"){updates.download()}
                }else{
                    Button("检查更新"){updates.check()}
                }
            }.disabled(updates.busy).buttonStyle(.borderedProminent).controlSize(.large)
        }
    }
}

final class AppDelegate:NSObject,NSApplicationDelegate {
    func applicationShouldTerminateAfterLastWindowClosed(_ sender:NSApplication)->Bool{true}
}
@main struct Qingshan:App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) var delegate
    var body:some Scene {
        Window("晴山文件连接",id:"main"){ControlPanel()}.windowResizability(.contentSize)
    }
}
