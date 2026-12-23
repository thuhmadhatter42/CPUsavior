import AppKit
import Combine
import SwiftUI

@main
enum Main {
    @MainActor static func main() {
        let args = CommandLine.arguments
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
    private let ticker = Ticker()
    private var bag = Set<AnyCancellable>()

    func applicationDidFinishLaunching(_ note: Notification) {
        AppLog.shared.launchLine()
        HouseTips.checkAtLaunch()
        NSApplication.shared.appearance = NSAppearance(named: .darkAqua)
        HouseDoctor.appChecks = StatusController.doctorChecks()
        let c = StatusController(model: GuardModel.shared)
        controller = c
        c.install()
        ticker.start(prefs: AppPrefs.shared) {
            GuardModel.shared.refresh()
            MachineModel.shared.sample()
        }
        AgentsModel.shared.start()
        UpkeepModel.shared.start()
        ConnectModel.shared.refresh()
        followLoginSwitch()
    }

    private func followLoginSwitch() {
        guard let behaviour = CustomizeCenter.shared.store("behaviour") else { return }
        Task {
            await behaviour.refresh()
            let switchOff: () -> Void = { Task { await behaviour.set("login", false) } }
            LoginItem.sync(wanted: behaviour.shows("login"), onUserOff: switchOff)
            behaviour.$entry.dropFirst().map { _ in behaviour.shows("login") }.removeDuplicates()
                .sink { LoginItem.sync(wanted: $0, onUserOff: switchOff) }.store(in: &bag)
        }
    }

    func applicationWillTerminate(_ note: Notification) {
        ticker.stop()
        AgentsModel.shared.stop()
        UpkeepModel.shared.stop()
        AppLog.shared.info("app", "quit")
    }
}

@MainActor
final class StatusController: NSObject, NSPopoverDelegate, NSMenuItemValidation {
    let model: GuardModel
    let updater = AppUpdater()
    private var item: NSStatusItem!
    private let popover = NSPopover()
    private var label: NSHostingView<AnyView>!
    private var houseWindow: NSWindow!
    private var sheetHost: SheetHost!
    private var settingsWindow: NSWindow?
    private var bag = Set<AnyCancellable>()

    init(model: GuardModel) { self.model = model }

    func install() {
        item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        if let b = item.button {
            b.title = ""
            b.target = self
            b.action = #selector(clicked(_:))
            b.sendAction(on: [.leftMouseUp, .rightMouseUp])
            let host = PassThroughHostingView(rootView: AnyView(StatusLabel(model: model, agents: AgentsModel.shared).accentRoot()))
            host.sizeChanged = { [weak self] in self?.resize() }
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
        QuickKeys.shared.objectWillChange.receive(on: DispatchQueue.main).sink { [weak self] _ in self?.applyQuickKeys() }.store(in: &bag)
        observeSheets()
        updater.checkInBackgroundAtLaunch()
        AppLog.shared.info("app", "status item up")
    }

    private func resize() {
        guard let label, let item else { return }
        let w = max(32, label.fittingSize.width + 8)
        if item.length != w { item.length = w }
    }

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
        RingClock.shared.live = true
        popover.show(relativeTo: b.bounds, of: b, preferredEdge: .minY)
        popover.contentViewController?.view.window?.makeKey()
    }

    private func popUpMenuAtMouse() {
        let m = buildMenu()
        m.popUp(positioning: nil, at: NSEvent.mouseLocation, in: nil)
    }

    private func mi(_ title: String, _ action: Selector, qk: String? = nil, own: Bool = true) -> NSMenuItem {
        let i = NSMenuItem(title: title, action: action, keyEquivalent: "")
        if own { i.target = self }
        if let qk { i.identifier = NSUserInterfaceItemIdentifier("qk.\(qk)") }
        return i
    }

    private func helpItems() -> [NSMenuItem] {
        let logItem = NSMenuItem(title: "Log: \(Self.tildePath(AppLog.shared.fileURL.path))", action: nil, keyEquivalent: "")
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

    private func connectItems() -> [NSMenuItem] {
        [mi("Connect to Claude Code", #selector(connectClaude)), mi("Disconnect from Claude Code", #selector(disconnectClaude))]
    }

    func buildMenu() -> NSMenu {
        let m = NSMenu(title: House.appName)
        m.addItem(mi("Refresh Now", #selector(refreshNow), qk: "refresh"))
        m.addItem(.separator())
        m.addItem(mi("About \(House.appName)", #selector(about)))
        m.addItem(mi("Check for Updates…", #selector(checkUpdates)))
        m.addItem(mi("Settings…", #selector(openSettings), qk: "settings"))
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
        m.addItem(mi("Quit \(House.appName)", #selector(quit), qk: "quit"))
        QuickKeys.shared.apply(to: m)
        return m
    }

    func buildMainMenu() -> NSMenu {
        let main = NSMenu()
        let appItem = NSMenuItem(); main.addItem(appItem)
        let app = NSMenu(title: House.appName)
        app.addItem(mi("About \(House.appName)", #selector(about)))
        app.addItem(mi("Check for Updates…", #selector(checkUpdates)))
        app.addItem(.separator())
        app.addItem(mi("Settings…", #selector(openSettings), qk: "settings"))
        app.addItem(mi("Quick Keys", #selector(openQuickKeys), qk: QuickKeys.quickKeysID))
        app.addItem(mi("Refresh Now", #selector(refreshNow), qk: "refresh"))
        app.addItem(.separator())
        connectItems().forEach(app.addItem)
        app.addItem(.separator())
        app.addItem(mi("Uninstall \(House.appName)…", #selector(openUninstall)))
        app.addItem(.separator())
        app.addItem(mi("Hide \(House.appName)", #selector(NSApplication.hide(_:)), qk: "hide", own: false))
        app.addItem(mi("Hide Others", #selector(NSApplication.hideOtherApplications(_:)), qk: "hideOthers", own: false))
        app.addItem(mi("Quit \(House.appName)", #selector(quit), qk: "quit"))
        appItem.submenu = app

        let editItem = NSMenuItem(); main.addItem(editItem)
        let edit = NSMenu(title: "Edit")
        edit.addItem(mi("Undo", Selector(("undo:")), qk: "undo", own: false))
        edit.addItem(mi("Redo", Selector(("redo:")), qk: "redo", own: false))
        edit.addItem(.separator())
        edit.addItem(mi("Cut", #selector(NSText.cut(_:)), qk: "cut", own: false))
        edit.addItem(mi("Copy", #selector(NSText.copy(_:)), qk: "copy", own: false))
        edit.addItem(mi("Paste", #selector(NSText.paste(_:)), qk: "paste", own: false))
        edit.addItem(mi("Select All", #selector(NSText.selectAll(_:)), qk: "selectAll", own: false))
        editItem.submenu = edit

        let winItem = NSMenuItem(); main.addItem(winItem)
        let win = NSMenu(title: "Window")
        win.addItem(mi("Close Window", #selector(NSWindow.performClose(_:)), qk: "closeWindow", own: false))
        win.addItem(mi("Minimize", #selector(NSWindow.performMiniaturize(_:)), qk: "minimize", own: false))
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

    func validateMenuItem(_ item: NSMenuItem) -> Bool {
        let c = ConnectModel.shared
        switch item.action {
        case #selector(checkUpdates): return updater.canCheck
        case #selector(connectClaude): return c.state.canConnect && !c.busy
        case #selector(disconnectClaude): return FileManager.default.fileExists(atPath: c.paths().installedCLI.path) && !c.busy
        default: return true
        }
    }

    @objc func refreshNow() { model.refresh() }
    @objc func about() { popover.performClose(nil); HouseAbout.show() }
    @objc func checkUpdates() { updater.checkForUpdates() }
    @objc func openQuickKeys() { presentSheet { QuickKeys.shared.open() } }
    @objc func openCustomize() { presentSheet { CustomizeCenter.shared.open("display") } }
    @objc func openReport() { presentSheet { ReportCenter.shared.open() } }
    @objc func openUninstall() { presentSheet { UninstallCenter.shared.open() } }
    @objc func runDoctor() { presentSheet { DoctorCenter.shared.run() } }
    @objc func openManual() { HouseHelp.open(HouseHelp.manual) }
    @objc func openWhatsNew() { HouseHelp.open(HouseHelp.whatsNew) }
    @objc func openLicenses() { HouseHelp.open(HouseHelp.licenses) }
    @objc func quit() { NSApp.terminate(nil) }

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

    private func place(_ w: NSWindow) {
        let mouse = NSEvent.mouseLocation
        guard let screen = NSScreen.screens.first(where: { NSMouseInRect(mouse, $0.frame, false) }) ?? NSScreen.main
        else { w.center(); return }
        let v = screen.visibleFrame, f = w.frame
        w.setFrameOrigin(NSPoint(x: v.midX - f.width / 2, y: v.midY - f.height / 2 + v.height * 0.1))
    }

    private func buildHouseWindow() {
        let root = HouseHost(model: model)
            .accentRoot()
            .quickKeysSheet()
            .reportSheet(extra: { [model] in model.summary + AgentsModel.shared.summary + UpkeepModel.shared.summary + MachineModel.shared.summary + ["Start at login: \(LoginItem.state)"] })
            .uninstallSheet(what: "\(House.appName) (the app only; its Claude Code helper stays unless you Disconnect first)")
            .doctorSheet()
            .customizeSheet(preview: { [model] s in CustomizePanes.preview(for: s, model: model) },
                            extra: { [model] s in CustomizePanes.extra(for: s, model: model) })
        let w = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 660, height: 600), styleMask: [.titled, .closable], backing: .buffered, defer: false)
        w.contentView = NSHostingView(rootView: root)
        w.title = House.appName
        w.isReleasedWhenClosed = false
        w.appearance = NSAppearance(named: .darkAqua)
        w.backgroundColor = Accent.base.nsColor
        houseWindow = w
        sheetHost = SheetHost(window: w)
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

    private func observeSheets() {
        let anyOpen = Publishers.CombineLatest4(
            ReportCenter.shared.$showing, UninstallCenter.shared.$showing,
            DoctorCenter.shared.$showing, QuickKeys.shared.$windowOpen)
            .combineLatest(CustomizeCenter.shared.$openArea)
            .map { a, area in a.0 || a.1 || a.2 || a.3 || area != nil }
            .removeDuplicates()
        anyOpen.receive(on: RunLoop.main).sink { [weak self] open in
            guard let self else { return }
            self.sheetHost.set(wanted: open)
            if open, !self.houseWindow.isVisible { self.popover.performClose(nil); self.showHouseWindow() }
        }.store(in: &bag)
    }

    nonisolated func popoverDidClose(_ notification: Notification) {
        Task { @MainActor in RingClock.shared.live = false }
    }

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
                case let .success(s): return .init(state: .ok, detail: "Pool \(Shown.count(s.pool)), \(s.inUseText(pool: s.pool)) used by jobs, \(Shown.count(s.coresInUse)) booked, \(s.lanes.count) lanes")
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

enum LabelTone: Equatable {
    case alarm, warn, running, idle

    static func isOverPool(use: Double?, pool: Int) -> Bool { (use ?? 0) > Double(pool) }

    static func pick(hot: Bool, failing: Bool, use: Double?, pool: Int, running: Bool) -> LabelTone {
        if hot || isOverPool(use: use, pool: pool) { return .alarm }
        if failing { return .warn }
        return running ? .running : .idle
    }
}

struct StatusLabel: View {
    @ObservedObject var model: GuardModel
    @ObservedObject var agents: AgentsModel
    @Environment(\.accent) private var theme

    var body: some View {
        let s = model.status
        let text = s.map { $0.inUseText(pool: model.pool) } ?? "–/–"
        let failing = model.error != nil && s == nil
        let overPool = LabelTone.isOverPool(use: s?.use, pool: model.pool)
        let tone = LabelTone.pick(hot: agents.anyHot, failing: failing, use: s?.use, pool: model.pool, running: model.running)
        Text(text)
            .font(.system(size: 12, weight: .semibold, design: .monospaced))
            .foregroundColor(tone == .alarm ? Look.alarm : tone == .warn ? Look.warn : tone == .running ? theme.color : Color(nsColor: .labelColor))
            .accentGlow(HouseGlow.Full.litText, active: model.running)
            .fixedSize()
            .accessibilityElement(children: .ignore)
            .accessibilityLabel("\(House.appName): \(failing ? "no reading" : "guarded jobs use \(s.map { $0.spokenUse(pool: model.pool) } ?? text), \(s?.coresInUse ?? 0) booked")" + (agents.anyHot ? ", an agent is hot" : "") + (overPool ? ", past the pool" : ""))
    }
}

@MainActor
final class SheetHost {
    let window: NSWindow
    private(set) var wanted = false
    private var token: NSObjectProtocol?

    init(window: NSWindow) {
        self.window = window
        token = NotificationCenter.default.addObserver(forName: NSWindow.didEndSheetNotification, object: window, queue: nil) { [weak self] _ in
            MainActor.assumeIsolated { self?.closeIfDone() }
        }
    }

    deinit { if let token { NotificationCenter.default.removeObserver(token) } }

    func set(wanted: Bool) {
        self.wanted = wanted
        closeIfDone()
    }

    private func closeIfDone() {
        guard !wanted, window.attachedSheet == nil, window.isVisible else { return }
        window.orderOut(nil)
    }
}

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

final class PassThroughHostingView<Content: View>: NSHostingView<Content> {
    var sizeChanged: (() -> Void)?
    override func hitTest(_ point: NSPoint) -> NSView? { nil }
    override func invalidateIntrinsicContentSize() {
        super.invalidateIntrinsicContentSize()
        sizeChanged?()
    }
}

@MainActor
final class Ticker {
    private var timer: Timer?
    private var bag = Set<AnyCancellable>()

    func start(prefs: AppPrefs, tick: @escaping () -> Void) {
        prefs.$refreshSeconds.combineLatest(RingClock.shared.$live).map { Pace.status(chosen: $0, open: $1) }.removeDuplicates().sink { [weak self] seconds in
            self?.schedule(seconds, tick)
        }.store(in: &bag)
    }

    func stop() {
        timer?.invalidate()
        timer = nil
        bag.removeAll()
    }

    private func schedule(_ seconds: TimeInterval, _ tick: @escaping () -> Void) {
        timer?.invalidate()
        tick()
        let t = Timer(timeInterval: seconds, repeats: true) { _ in MainActor.assumeIsolated { tick() } }
        t.tolerance = seconds * 0.1
        RunLoop.main.add(t, forMode: .common)
        timer = t
        AppLog.shared.debug("app", "refreshing every \(Shown.count(seconds)) s")
    }
}
