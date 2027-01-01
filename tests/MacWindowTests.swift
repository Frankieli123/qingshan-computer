import AppKit
import SwiftUI

// Native window smoke test. Uses no login registration, runtime key or live connection.
@main struct MacWindowTests {
    @MainActor static func resources(_ pc:Computer) {
        let ali=ResourceTarget(type:"ali",label:"云实例",profile:"team-1",region:"cn-hangzhou",instance:"i-abc12")
        let cvm=ResourceTarget(type:"tencent",label:"Cloud 2",profile:"ops.test",region:"ap-shanghai",instance:"ins-abcde")
        let ssh=ResourceTarget(type:"ssh",label:"家用服务器",profile:"home",region:"",instance:"")
        let invalid=ResourceTarget(type:"ssh",label:"Shell",profile:"-p",region:"",instance:"")
        let duplicate=ResourceTarget(type:"ssh",label:"Other",profile:"home",region:"",instance:"")
        precondition(!pc.resourceMode && !pc.active && !pc.hasSelection)
        pc.roots=[["name":"Test","path":"/tmp/test"]]
        let cloud=ResourceTarget(type:"ali_core",label:"Core",profile:"local",region:"cn-hangzhou",instance:"i-demo",extra:"http://127.0.0.1:8088/accounts/123/id/sample/mcp")
        let tc=ResourceTarget(type:"tc_account",label:"账号 B",profile:"local",region:"ap-shanghai",instance:"",extra:"")
        let remote=ResourceTarget(type:"ssh_workspace",label:"工作区",profile:"demo",region:"",instance:"",extra:"/srv/qingshan")
        precondition(ResourceTarget.valid([cloud,tc,remote]) && cloud.row["extra"]==cloud.extra)
        pc.backup=true;pc.write=true;pc.renew=true;pc.full=true
        pc.selectMode(true)
        precondition(!pc.hasSelection && !pc.usingBackup && pc.scope(check:true)==nil)
        precondition(pc.addResource(invalid) != nil)
        for item in [ali,cvm,ssh] {precondition(pc.addResource(item)==nil)}
        precondition(pc.addResource(duplicate) != nil && pc.addResource(ali) != nil)
        let maximum=(0..<32).map{ResourceTarget(type:"ssh",label:"Host \($0)",profile:"host-\($0)",region:"",instance:"")}
        precondition(ResourceTarget.valid(maximum) && !ResourceTarget.valid(maximum+[ali]))
        for check in [true,false] {
            let grant=pc.scope(check:check)!
            precondition(grant["check"] as? Bool == check)
            precondition((grant["roots"] as? [Row])?.count==0)
            precondition((grant["resources"] as? [[String:String]]) == [ali.row,cvm.row,ssh.row])
            for field in ["all_mac","backup","renew"] {precondition(grant[field] as? Bool == false)}
            precondition(grant["key"]==nil && grant["tunnel_id"]==nil && grant["backup_host"]==nil)
            precondition(JSONSerialization.isValidJSONObject(grant))
        }
        RunLoop.main.run(until:Date(timeIntervalSinceNow:0.18))
        pc.active=true;pc.selectMode(false);pc.removeResource(ssh)
        precondition(pc.resourceMode && pc.resources.count==3)
        pc.active=false;pc.removeResource(ssh)
        precondition(pc.resources.count==2)
        pc.selectMode(false)
        let fileScope=pc.scope(check:false)!
        precondition(pc.hasSelection && pc.usingBackup && fileScope["resources"]==nil)
        precondition((fileScope["roots"] as? [Row])?.first?["writable"] as? Bool == false)
        pc.roots=[];pc.backup=false;pc.write=false;pc.renew=false;pc.full=false
        print("PASS resource editor validation, separate grants, no implicit backup or renewal, session lock")
    }
    @MainActor static func main() {
        let app=NSApplication.shared
        app.setActivationPolicy(.accessory)
        let defaults=UserDefaults.standard
        let saved=defaults.object(forKey:"qResourceReferences")
        let remember=defaults.object(forKey:"qRememberResources")
        defaults.set(false,forKey:"qRememberResources")
        defer {
            defaults.set(saved,forKey:"qResourceReferences")
            defaults.set(remember,forKey:"qRememberResources")
        }
        let owner=AppDelegate()
        let pc=owner.pc
        let host=NSHostingController(rootView:ControlPanel(pc:pc,updates:owner.updates))
        let window=NSWindow(contentViewController:host)
        window.isReleasedWhenClosed=false
        window.orderFrontRegardless()
        for page in [0,2,1,0] {
            pc.screen=page
            RunLoop.main.run(until:Date(timeIntervalSinceNow:0.18))
            host.view.layoutSubtreeIfNeeded()
            precondition(host.view.bounds.width>=600 && host.view.bounds.height>=500)
            precondition(!pc.active && pc.task==nil)
        }
        precondition(pc.mainWindow === window)
        resources(pc)
        precondition(!owner.applicationShouldTerminateAfterLastWindowClosed(app))
        let other=NSWindow()
        pc.active=true;pc.phase="已连接"
        owner.closing(Notification(name:NSWindow.willCloseNotification,object:other))
        precondition(pc.phase=="已连接")
        let event=Notification(name:NSWindow.willCloseNotification,object:window)
        let prior=UserDefaults.standard.object(forKey:"qKeepWindowClosed")
        defer {UserDefaults.standard.set(prior,forKey:"qKeepWindowClosed")}
        pc.keep=true
        owner.closing(event)
        precondition(pc.phase=="已连接")
        pc.keep=false
        owner.closing(event)
        precondition(pc.phase=="正在停止")
        window.close()
        print("PASS native Mac window, three panes, no automatic sharing and main-window close behavior")
    }
}
