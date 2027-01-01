import AppKit
import SwiftUI

// Native window smoke test. Uses no login registration, runtime key or live connection.
@main struct MacWindowTests {
    @MainActor static func main() {
        let app=NSApplication.shared
        app.setActivationPolicy(.accessory)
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
