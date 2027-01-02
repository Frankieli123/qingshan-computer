import AppKit
import SwiftUI

// Native window smoke test. Uses no login registration, runtime key or live connection.
@main struct MacWindowTests {
    @MainActor static func main() {
        let app=NSApplication.shared
        app.setActivationPolicy(.accessory)
        let owner=AppDelegate()
        let pc=owner.pc
        pc.tunnel="";pc.secret="";pc.domain="";pc.remember=false
        let host=NSHostingController(rootView:ControlPanel(pc:pc,updates:owner.updates))
        let window=NSWindow(contentViewController:host)
        window.isReleasedWhenClosed=false
        window.setContentSize(NSSize(width:680,height:650))
        window.orderFrontRegardless()
        // Render only our test view, never a desktop, a saved address, or a real account.
        @MainActor func render(_ name:String) {
            RunLoop.main.run(until:Date(timeIntervalSinceNow:0.2))
            host.view.layoutSubtreeIfNeeded()
            precondition(host.view.bounds.width>=600 && host.view.bounds.height>=500)
            precondition(pc.task==nil)
            guard let folder=ProcessInfo.processInfo.environment["QS_MAC_SCREENSHOTS"],
                  !folder.isEmpty else{return}
            let dir=URL(fileURLWithPath:folder,isDirectory:true)
            try! FileManager.default.createDirectory(at:dir,withIntermediateDirectories:true)
            let bounds=host.view.bounds
            guard let image=host.view.bitmapImageRepForCachingDisplay(in:bounds) else{fatalError("Missing test bitmap")}
            host.view.cacheDisplay(in:bounds,to:image)
            let png=image.representation(using:.png,properties:[:])!
            try! png.write(to:dir.appendingPathComponent(name+".png"),options:.atomic)
        }
        for page in [0,2,1,0] {
            pc.screen=page
            RunLoop.main.run(until:Date(timeIntervalSinceNow:0.18))
            host.view.layoutSubtreeIfNeeded()
            precondition(host.view.bounds.width>=600 && host.view.bounds.height>=500)
            precondition(!pc.active && pc.task==nil)
        }
        precondition(pc.mainWindow === window)
        precondition(!owner.applicationShouldTerminateAfterLastWindowClosed(app))
        precondition(!pc.center && !pc.backup && pc.primaryDisabled)
        render("official")
        pc.route(1)
        precondition(pc.backup && !pc.effectiveWrite && pc.status.contains("备用"))
        pc.route(0)
        precondition(!pc.backup && pc.status.contains("OpenAI"))
        // Populate the model directly. Calling route(2) would query the real Keychain.
        pc.center=true
        pc.status="请填写可信的私有 HTTPS 地址和管理网页生成的配对码。"
        render("center-pair")
        let folder:Row=["path":"/Users/demo/Documents","locked":false]
        let drive:Row=["path":"/Volumes/Media","locked":true,"volume":true]
        pc.roots=[folder,drive]
        precondition(pc.primaryDisabled && pc.primaryTitle=="连接管理中心")
        pc.active=true;pc.checking=true;pc.phase="自检中"
        precondition(!pc.primaryDisabled && pc.primaryTitle=="停止自检")
        pc.stop()
        precondition(pc.primaryDisabled && pc.phase=="正在停止")
        pc.active=false;pc.checking=false;pc.phase="未连接"
        pc.origin="https://center.example.com";pc.boundLabel="工作室 Mac"
        pc.write=true;pc.boundWrite=false
        pc.status="已绑定。请核对本次共享位置和读写权限。"
        precondition(!pc.primaryDisabled && pc.centerReadOnly && !pc.effectiveWrite)
        render("center-bound")
        pc.boundWrite=true
        precondition(pc.effectiveWrite)
        pc.active=true;pc.phase="已连接";pc.status="晴山管理中心已连接。"
        pc.removeLocation("/Volumes/Media")
        pc.route(0)
        precondition(pc.center && pc.roots.count==2 && pc.primaryTitle=="停止共享")
        render("center-sharing")
        pc.phase="正在重连";pc.status="管理中心连接中断，5 秒后尝试重连。"
        window.setContentSize(NSSize(width:640,height:550))
        render("center-retry")
        pc.active=false;pc.phase="未连接";pc.full=true
        pc.removeLocation("/Volumes/Media")
        precondition(pc.roots.count==1 && !pc.full && !pc.primaryDisabled)
        pc.removeLocation("/Users/demo/Documents")
        precondition(pc.roots.isEmpty && pc.primaryDisabled)
        pc.roots=[folder,["path":"/Users/demo/Documents/Reports","locked":true]]
        pc.removeLocation("/Users/demo/Documents/Reports")
        precondition(pc.roots.count==2)
        pc.roots=[folder]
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
