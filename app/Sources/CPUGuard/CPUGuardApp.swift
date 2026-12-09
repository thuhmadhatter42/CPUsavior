import AppKit
import Combine
import SwiftUI

// CPU SAVIOR (target and module are still CPUGuard), the menu-bar app: J's window onto the machine-wide CPU door.
// AppKit NSStatusItem + a SwiftUI popover (macOS 12: no MenuBarExtra). No Dock icon (LSUIElement).
//
// House kit, AppKit form (SOP "AppKit window instead of a SwiftUI scene"): the house sheets (Report, Uninstall,
// Doctor, Quick Keys, Customize) hang off one small "CPU Savior" window that shows only while a sheet is open; the
// menu items live in the status item's menu (right-click, or the … button) and in the app's main menu, which
// carries the key equivalents. Menu shortcuts come from Quick Keys rows (identifier "qk.<id>").

@main
enum Main {
    @MainActor static func main() {
        let args = CommandLine.arguments
        LegacyDefaults.migrateOnce()   // before anything reads a default (accent, quick keys, customize)
        if let i = args.firstIndex(of: "--smoke-test"), args.indices.contains(i + 1) {
            exit(Smoke.run(output: URL(fileURLWithPath: args[i + 1])))
        }
        let app = NSApplication.shared
        let delegate = AppDelegate()
        app.delegate = delegate
        app.setActivationPolicy(.accessory)
        withExtendedLifetime(delegate) { app.run() }
    }
}

@MainActor
final class AppDelegate: NSObject, NSApplicationDelegate {
    private var controller: StatusController?

    func applicationDidFinishLaunching(_ note: Notification) {
        AppLog.shared.launchLine()                                         // logging
        HouseTips.checkAtLaunch()                                          // board-talk
        NSApplication.shared.appearance = NSAppearance(named: .darkAqua)   // dark only
        HouseDoctor.appChecks = StatusController.doctorChecks()
        let c = StatusController(model: GuardModel.shared)
        controller = c
        c.install()
        GuardModel.shared.start()
        AgentsModel.shared.start()
        ConnectModel.shared.refresh()
        Task { await CustomizeCenter.shared.refreshAll() }
        if CommandLine.arguments.contains("--open-popover") {           // for screenshots and tests
            DispatchQueue.main.asyncAfter(deadline: .now() + 1.0) { c.showPopover() }
        }
        // Test seam: `--debug-set-cores <lane> <n>` runs the same model call the lane's stepper runs.
        // Only with CPU_GUARD_CLI set (a fake or a scratch CLI), never against the live guard by accident.
        let a = CommandLine.arguments
        if let i = a.firstIndex(of: "--debug-set-cores"), a.indices.contains(i + 2), let n = Int(a[i + 2]),
           ProcessInfo.processInfo.environment[House.cliEnv] != nil {
            let lane = a[i + 1]
            DispatchQueue.main.asyncAfter(deadline: .now() + 2.5) { GuardModel.shared.setCores(lane, n) }
        }
        // Test seams for the Agents section, same rule (CPU_GUARD_CLI set): `--debug-gate <comm>` runs what "Gate this"
        // runs after J confirms (no alert), `--debug-pool-auto` what the Auto button runs.
        if let i = a.firstIndex(of: "--debug-gate"), a.indices.contains(i + 1),
           ProcessInfo.processInfo.environment[House.cliEnv] != nil {
            let comm = a[i + 1]
            DispatchQueue.main.asyncAfter(deadline: .now() + 3.5) {
                let m = AgentsModel.shared
                if let ag = m.agents.first(where: { HotAdvice.make($0)?.comm == comm }), let adv = HotAdvice.make(ag) {
                    m.gate(GateRequest(agent: ag, advice: adv))
                } else {
                    AppLog.shared.error("debug", "--debug-gate: no agent whose top group is \(comm)")
                }
            }
        }
        if a.contains("--debug-pool-auto"), ProcessInfo.processInfo.environment[House.cliEnv] != nil {
            DispatchQueue.main.asyncAfter(deadline: .now() + 2.5) { GuardModel.shared.setPoolAuto() }
        }
        // Test seam: `--debug-open-customize <area>` = what a popover Customize button does (the house window must come up).
        if let i = a.firstIndex(of: "--debug-open-customize"), a.indices.contains(i + 1),
           ProcessInfo.processInfo.environment[House.cliEnv] != nil {
            let area = a[i + 1]
            DispatchQueue.main.asyncAfter(deadline: .now() + 2.0) { CustomizeCenter.shared.open(area) }
        }
    }

    func applicationWillTerminate(_ note: Notification) {
        GuardModel.shared.stop()
        AgentsModel.shared.stop()
        AppLog.shared.info("app", "quit")
    }
}

@MainActor
final class StatusController: NSObject, NSPopoverDelegate {
    let model: GuardModel
    let updater = AppUpdater()                                             // update-check (inert without SUFeedURL)
    private var item: NSStatusItem!
    private let popover = NSPopover()
    private var label: NSHostingView<AnyView>!
    private var houseWindow: NSWindow!
    private var settingsWindow: NSWindow?
    private var bag = Set<AnyCancellable>()

    init(model: GuardModel) { self.model = model }

    // MARK: install

    func install() {
        item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        if let b = item.button {
            b.title = ""
            b.target = self
            b.action = #selector(clicked(_:))
            b.sendAction(on: [.leftMouseUp, .rightMouseUp])
            let host = PassThroughHostingView(rootView: AnyView(StatusLabel(model: model, agents: AgentsModel.shared).accentRoot()))
            host.translatesAutoresizingMaskIntoConstraints = false
            b.addSubview(host)
            NSLayoutConstraint.activate([
                host.leadingAnchor.constraint(equalTo: b.leadingAnchor, constant: 4),
                host.trailingAnchor.constraint(equalTo: b.trailingAnchor, constant: -4),
                host.centerYAnchor.constraint(equalTo: b.centerYAnchor),
            ])
            label = host
            b.setAccessibilityLabel(House.appName)
        }
        model.$status.combineLatest(model.$error).receive(on: RunLoop.main).sink { [weak self] _, _ in self?.resize() }.store(in: &bag)

        popover.behavior = .transient
        popover.animates = false
        popover.appearance = NSAppearance(named: .darkAqua)
        popover.delegate = self
        let root = PopoverView(model: model, showMenu: { [weak self] in self?.popUpMenuAtMouse() },
                               gate: { [weak self] g in self?.confirmGate(g) }).accentRoot()
        popover.contentViewController = NSHostingController(rootView: root)

        buildHouseWindow()
        NSApp.mainMenu = buildMainMenu()
        applyQuickKeys()
        QuickKeys.shared.$overrides.receive(on: RunLoop.main).sink { [weak self] _ in
            DispatchQueue.main.async { self?.applyQuickKeys() }
        }.store(in: &bag)
        observeSheets()
        updater.checkInBackgroundAtLaunch()
        AppLog.shared.info("app", "status item up")
    }

    private func resize() {
        guard let label else { return }
        let w = label.fittingSize.width
        item.length = max(44, w + 8)
    }

    // MARK: clicks

    @objc private func clicked(_ sender: NSStatusBarButton) {
        let e = NSApp.currentEvent
        if e?.type == .rightMouseUp || e?.modifierFlags.contains(.control) == true {
            popover.performClose(nil)
            item.menu = buildMenu()
            item.button?.performClick(nil)
            item.menu = nil
        } else {
            togglePopover()
        }
    }

    func togglePopover() { popover.isShown ? popover.performClose(nil) : showPopover() }

    func showPopover() {
        guard let b = item.button else { return }
        model.refresh()
        ConnectModel.shared.refresh()
        NSApp.activate(ignoringOtherApps: true)
        popover.show(relativeTo: b.bounds, of: b, preferredEdge: .minY)
        popover.contentViewController?.view.window?.makeKey()
    }

    private func popUpMenuAtMouse() {
        let m = buildMenu()
        m.popUp(positioning: nil, at: NSEvent.mouseLocation, in: nil)
    }

    // MARK: menus (the status menu and the main menu carry the same house items)

    private func mi(_ title: String, _ action: Selector, qk: String? = nil, key: String = "", mods: NSEvent.ModifierFlags = []) -> NSMenuItem {
        let i = NSMenuItem(title: title, action: action, keyEquivalent: key)
        i.keyEquivalentModifierMask = mods
        i.target = self
        if let qk { i.identifier = NSUserInterfaceItemIdentifier("qk.\(qk)") }
        return i
    }

    private func helpItems() -> [NSMenuItem] {
        let logItem = NSMenuItem(title: "Log: \(Self.tildePath(AppLog.shared.fileURL.path))", action: nil, keyEquivalent: "")
        logItem.isEnabled = false
        return [
            mi("\(House.appName) Manual", #selector(openManual)),
            mi("What's New", #selector(openWhatsNew)),
            .separator(),
            mi("Run Doctor", #selector(runDoctor)),
            mi("Licenses", #selector(openLicenses)),
            .separator(),
            mi("Send Report…", #selector(openReport)),
            mi("Show Log in Finder", #selector(showLog), qk: "showLog"),
            logItem,
        ]
    }

    /// Connect / Disconnect. Both only on a click; each is disabled when it cannot do anything.
    private func connectItems() -> [NSMenuItem] {
        let st = ConnectModel.shared.state
        let c = mi("Connect to Claude Code", #selector(connectClaude))
        c.isEnabled = st.canConnect && !ConnectModel.shared.busy
        let d = mi("Disconnect from Claude Code", #selector(disconnectClaude))
        d.isEnabled = FileManager.default.fileExists(atPath: ConnectModel.shared.paths().installedCLI.path) && !ConnectModel.shared.busy
        return [c, d]
    }

    func buildMenu() -> NSMenu {
        let m = NSMenu(title: House.appName)
        m.addItem(mi("Refresh Now", #selector(refreshNow), qk: "refresh"))
        m.addItem(.separator())
        m.addItem(mi("About \(House.appName)", #selector(about)))
        let up = mi("Check for Updates…", #selector(checkUpdates))
        up.isEnabled = updater.canCheck
        m.addItem(up)
        m.addItem(mi("Settings…", #selector(openSettings), key: ",", mods: .command))
        m.addItem(mi("Quick Keys", #selector(openQuickKeys), qk: QuickKeys.quickKeysID))
        m.addItem(mi("Customize…", #selector(openCustomize)))
        m.addItem(.separator())
        connectItems().forEach(m.addItem)
        m.addItem(.separator())
        let help = NSMenuItem(title: "Help", action: nil, keyEquivalent: "")
        let hm = NSMenu(title: "Help")
        helpItems().forEach(hm.addItem)
        help.submenu = hm
        m.addItem(help)
        m.addItem(.separator())
        m.addItem(mi("Uninstall \(House.appName)…", #selector(openUninstall)))
        m.addItem(mi("Quit \(House.appName)", #selector(quit), key: "q", mods: .command))
        m.autoenablesItems = false
        QuickKeys.shared.apply(to: m)
        return m
    }

    private func buildMainMenu() -> NSMenu {
        let main = NSMenu()
        let appItem = NSMenuItem(); main.addItem(appItem)
        let app = NSMenu(title: House.appName)
        app.addItem(mi("About \(House.appName)", #selector(about)))
        app.addItem(mi("Check for Updates…", #selector(checkUpdates)))
        app.addItem(.separator())
        app.addItem(mi("Settings…", #selector(openSettings), key: ",", mods: .command))
        app.addItem(mi("Quick Keys", #selector(openQuickKeys), qk: QuickKeys.quickKeysID))
        app.addItem(mi("Refresh Now", #selector(refreshNow), qk: "refresh"))
        app.addItem(.separator())
        connectItems().forEach(app.addItem)
        app.addItem(.separator())
        app.addItem(mi("Uninstall \(House.appName)…", #selector(openUninstall)))
        app.addItem(.separator())
        app.addItem(NSMenuItem(title: "Hide \(House.appName)", action: #selector(NSApplication.hide(_:)), keyEquivalent: "h"))
        app.addItem(mi("Quit \(House.appName)", #selector(quit), key: "q", mods: .command))
        appItem.submenu = app

        let editItem = NSMenuItem(); main.addItem(editItem)
        let edit = NSMenu(title: "Edit")
        edit.addItem(NSMenuItem(title: "Undo", action: Selector(("undo:")), keyEquivalent: "z"))
        let redo = NSMenuItem(title: "Redo", action: Selector(("redo:")), keyEquivalent: "z"); redo.keyEquivalentModifierMask = [.command, .shift]
        edit.addItem(redo)
        edit.addItem(.separator())
        edit.addItem(NSMenuItem(title: "Cut", action: #selector(NSText.cut(_:)), keyEquivalent: "x"))
        edit.addItem(NSMenuItem(title: "Copy", action: #selector(NSText.copy(_:)), keyEquivalent: "c"))
        edit.addItem(NSMenuItem(title: "Paste", action: #selector(NSText.paste(_:)), keyEquivalent: "v"))
        edit.addItem(NSMenuItem(title: "Select All", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a"))
        editItem.submenu = edit

        let winItem = NSMenuItem(); main.addItem(winItem)
        let win = NSMenu(title: "Window")
        win.addItem(NSMenuItem(title: "Close Window", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w"))
        win.addItem(NSMenuItem(title: "Minimize", action: #selector(NSWindow.performMiniaturize(_:)), keyEquivalent: "m"))
        winItem.submenu = win
        NSApp.windowsMenu = win

        let helpItem = NSMenuItem(); main.addItem(helpItem)
        let help = NSMenu(title: "Help")
        helpItems().forEach(help.addItem)
        helpItem.submenu = help
        NSApp.helpMenu = help
        return main
    }

    private func applyQuickKeys() {
        if let m = NSApp.mainMenu { QuickKeys.shared.apply(to: m) }
    }

    // MARK: actions

    @objc func refreshNow() { model.refresh() }
    @objc func about() { popover.performClose(nil); HouseAbout.show() }
    @objc func checkUpdates() { updater.checkForUpdates() }
    @objc func openQuickKeys() { presentSheet { QuickKeys.shared.open() } }
    @objc func openCustomize() { presentSheet { CustomizeCenter.shared.open("lanes") } }
    @objc func openReport() { presentSheet { ReportCenter.shared.open() } }
    @objc func openUninstall() { presentSheet { UninstallCenter.shared.open() } }
    @objc func runDoctor() { presentSheet { DoctorCenter.shared.run() } }
    @objc func openManual() { HouseHelp.open(HouseHelp.manual) }
    @objc func openWhatsNew() { HouseHelp.open(HouseHelp.whatsNew) }
    @objc func openLicenses() { HouseHelp.open(HouseHelp.licenses) }
    @objc func quit() { NSApp.terminate(nil) }

    /// "Gate this": ask first, in plain words (future runs wait; nothing running is touched), then one `rule add`.
    func confirmGate(_ g: GateRequest) {
        popover.performClose(nil)
        let a = NSAlert()
        a.messageText = g.title
        a.informativeText = g.body
        a.addButton(withTitle: g.confirm)
        a.addButton(withTitle: "Cancel")
        NSApp.activate(ignoringOtherApps: true)
        guard a.runModal() == .alertFirstButtonReturn else { AppLog.shared.info("agents", "gate \(g.comm): cancelled"); return }
        AgentsModel.shared.gate(g)
        showPopover()
    }

    @objc func connectClaude() { ConnectModel.shared.run(.connect); showPopover() }

    @objc func disconnectClaude() {
        popover.performClose(nil)
        let a = NSAlert()
        a.messageText = "Disconnect from Claude Code?"
        a.informativeText = "This removes the cpu-guard command and its door from Claude Code. They go to the Trash and your settings.json is backed up first. Your lanes and settings stay. Builds will no longer wait in line."
        a.addButton(withTitle: "Disconnect")
        a.addButton(withTitle: "Cancel")
        NSApp.activate(ignoringOtherApps: true)
        guard a.runModal() == .alertFirstButtonReturn else { AppLog.shared.info("connect", "disconnect: cancelled"); return }
        ConnectModel.shared.run(.disconnect)
        showPopover()
    }

    @objc func showLog() {
        let u = AppLog.shared.fileURL
        if FileManager.default.fileExists(atPath: u.path) { NSWorkspace.shared.activateFileViewerSelecting([u]) }
        else { AppLog.shared.error("help", "no log file at \(u.path)"); NSWorkspace.shared.open(u.deletingLastPathComponent()) }
    }

    @objc func openSettings() {
        popover.performClose(nil)
        if settingsWindow == nil {
            let v = Form { AccentPickerRow().tip(HouseTips.accent) }.padding(20).frame(width: 520).accentRoot()
            let w = NSWindow(contentViewController: NSHostingController(rootView: v))
            w.title = "\(House.appName) Settings"
            w.styleMask = [.titled, .closable]
            w.isReleasedWhenClosed = false
            w.appearance = NSAppearance(named: .darkAqua)
            settingsWindow = w
        }
        NSApp.activate(ignoringOtherApps: true)
        if let w = settingsWindow { place(w) }
        settingsWindow?.makeKeyAndOrderFront(nil)
    }

    /// Centre a window on the screen under the pointer (where J just clicked; he has more than one display).
    private func place(_ w: NSWindow) {
        let mouse = NSEvent.mouseLocation
        guard let screen = NSScreen.screens.first(where: { NSMouseInRect(mouse, $0.frame, false) }) ?? NSScreen.main
        else { w.center(); return }
        let v = screen.visibleFrame, f = w.frame
        w.setFrameOrigin(NSPoint(x: v.midX - f.width / 2, y: v.midY - f.height / 2 + v.height * 0.1))
    }

    // MARK: the house window: hosts the house sheets, shown only while one is open

    private func buildHouseWindow() {
        let root = HouseHost(model: model)
            .accentRoot()
            .quickKeysSheet()
            .reportSheet(extra: { [model] in model.summary + AgentsModel.shared.summary })
            .uninstallSheet(what: "\(House.appName) (the app only; its Claude Code helper stays unless you Disconnect first)")
            .doctorSheet()
            .customizeSheet(preview: { [model] s in Previews.row(for: s, model: model) })
        let w = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 660, height: 600), styleMask: [.titled, .closable], backing: .buffered, defer: false)
        w.contentView = NSHostingView(rootView: root)
        w.title = House.appName
        w.isReleasedWhenClosed = false
        w.appearance = NSAppearance(named: .darkAqua)
        w.backgroundColor = Accent.base.nsColor
        houseWindow = w
    }

    private func presentSheet(_ open: @escaping () -> Void) {
        popover.performClose(nil)
        showHouseWindow()
        DispatchQueue.main.async { open() }
    }

    private func showHouseWindow() {
        guard !houseWindow.isVisible else { return }
        NSApp.activate(ignoringOtherApps: true)
        place(houseWindow)
        houseWindow.makeKeyAndOrderFront(nil)
    }

    /// A sheet opened from inside the popover (a Customize button, the Report button) brings the house window up;
    /// when the last sheet closes, the window goes away again.
    private func observeSheets() {
        let anyOpen = Publishers.CombineLatest4(
            ReportCenter.shared.$showing, UninstallCenter.shared.$showing,
            DoctorCenter.shared.$showing, QuickKeys.shared.$windowOpen)
            .combineLatest(CustomizeCenter.shared.$openArea)
            .map { a, area in a.0 || a.1 || a.2 || a.3 || area != nil }
            .removeDuplicates()
        anyOpen.receive(on: RunLoop.main).sink { [weak self] open in
            guard let self else { return }
            if open {
                if !self.houseWindow.isVisible { self.popover.performClose(nil); self.showHouseWindow() }
            } else {
                DispatchQueue.main.asyncAfter(deadline: .now() + 0.35) { [weak self] in
                    guard let self, self.houseWindow.attachedSheet == nil else { return }
                    self.houseWindow.orderOut(nil)
                }
            }
        }.store(in: &bag)
    }

    // MARK: popover delegate

    nonisolated func popoverDidClose(_ notification: Notification) {}

    // MARK: Doctor's app checks

    static func doctorChecks() -> [DoctorCheck] {
        [
            DoctorCheck(name: "cpu-guard command") {
                let p = GuardCLI.resolvedPath()
                return FileManager.default.isExecutableFile(atPath: p)
                    ? .init(state: .ok, detail: tildePath(p))
                    : .init(state: .fail, detail: "Not found or not executable: \(tildePath(p))")
            },
            DoctorCheck(name: "Claude Code connection") {
                let p = ConnectPaths.current()
                switch ConnectProbe.state(paths: p) {
                case .claudeMissing: return .init(state: .warn, detail: "No Claude Code folder at \(tildePath(p.claudeDir.path)).")
                case .notConnected: return .init(state: .warn, detail: "Not connected. Use Connect to Claude Code.")
                case let .older(i, b): return .init(state: .warn, detail: "Installed \(i ?? "unknown"), this app has \(b). Use Connect to Claude Code.")
                case let .current(v): return .init(state: .ok, detail: "cpu-guard \(v) in \(tildePath(p.claudeDir.path))")
                }
            },
            DoctorCheck(name: "Guard status") {
                switch GuardCLI().status() {
                case let .success(s): return .init(state: .ok, detail: "Pool \(s.pool), \(s.coresInUse) in use, \(s.lanes.count) lanes")
                case let .failure(e): return .init(state: .fail, detail: e.description)
                }
            },
            DoctorCheck(name: "Process view") {
                switch GuardCLI().procs() {
                case let .success(p): return .init(state: .ok, detail: "\(p.agents.count) agents, \(p.other.count) other busy processes")
                case let .failure(e) where e.isUnknownCommand:
                    return .init(state: .warn, detail: "This cpu-guard has no procs command. Use Connect to Claude Code to update it.")
                case let .failure(e): return .init(state: .fail, detail: e.description)
                }
            },
        ]
    }

    static func tildePath(_ p: String) -> String {
        let home = NSHomeDirectory()
        return p.hasPrefix(home) ? "~" + p.dropFirst(home.count) : p
    }
}

/// The status-bar face: cores in use / pool. Lit (accent + house glow) only while a job runs.
/// The number turns amber while any agent is hot (ungated CPU over its lane's cores for 30 s).
struct StatusLabel: View {
    @ObservedObject var model: GuardModel
    @ObservedObject var agents: AgentsModel
    @Environment(\.accent) private var theme

    var body: some View {
        let s = model.status
        let text = s.map { "\($0.coresInUse)/\(model.pool)" } ?? "–/–"
        HStack(spacing: 3) {
            Image(systemName: model.error != nil && s == nil ? "exclamationmark.triangle" : "cpu")
                .font(.system(size: 12, weight: .medium))
            Text(text).font(.system(size: 12, weight: .semibold, design: .monospaced))
                .foregroundColor(agents.anyHot ? Color.orange : nil)
        }
        .foregroundColor(model.running ? theme.color : Color(nsColor: .labelColor))
        .accentGlow(HouseGlow.Full.litText, active: model.running)
        .fixedSize()
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("\(House.appName): \(text) cores in use" + (agents.anyHot ? ", an agent is hot" : ""))
    }
}

/// The house window's own face (seen behind a sheet): the name and the version.
struct HouseHost: View {
    @ObservedObject var model: GuardModel
    var body: some View {
        VStack(spacing: 6) {
            Text("CPU SAVIOR").font(.system(size: 12, weight: .bold)).tracking(1.6).foregroundColor(.secondary)
            VersionLabel()
        }
        .frame(width: 660, height: 600)
        .background(Accent.base.color)
    }
}

/// The status-bar label must not eat the button's clicks.
final class PassThroughHostingView<Content: View>: NSHostingView<Content> {
    override func hitTest(_ point: NSPoint) -> NSView? { nil }
}
