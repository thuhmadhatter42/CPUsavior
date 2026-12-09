import AppKit
import SwiftUI
import XCTest
@testable import CPUGuard

/// The AppKit shell: menus take every chord from Quick Keys and decide enabled state in one place; the house window
/// goes away when its last sheet has ended; the status item follows the label's own width. No status item is
/// created here and no window is ever on screen (the test window sits far off every display, never key).
@MainActor
final class AppShellTests: XCTestCase {
    private func items(_ m: NSMenu) -> [NSMenuItem] { m.items.flatMap { [$0] + ($0.submenu.map(items) ?? []) } }
    private func controller() -> StatusController {
        _ = NSApplication.shared                                      // the app menu sets NSApp.windowsMenu / helpMenu
        return StatusController(model: GuardModel(cli: GuardCLI(path: "/nonexistent/cpu-guard")))
    }

    /// Every chord in both menus comes from a Quick Keys row (identifier qk.<id>); none is a literal.
    func testEveryMenuChordIsAQuickKeysRow() {
        let c = controller()
        let appMenu = c.buildMainMenu()
        QuickKeys.shared.apply(to: appMenu)                    // what install() does after building it
        let all = items(appMenu) + items(c.buildMenu())
        let ids = Set(QuickKeys.shared.rows.map(\.id))
        for i in all where !i.isSeparatorItem && i.submenu == nil {
            let qk = i.identifier?.rawValue
            if let qk, qk.hasPrefix("qk.") {
                XCTAssertTrue(ids.contains(String(qk.dropFirst(3))), "\(i.title): \(qk) is no row")
                XCTAssertEqual(i.keyEquivalent, QuickKeys.shared.chord(for: String(qk.dropFirst(3))).menuKeyEquivalent, i.title)
            } else {
                XCTAssertEqual(i.keyEquivalent, "", "\(i.title) has a literal chord")
            }
        }
        let main = items(appMenu)
        for id in ["settings", "quit", "hide", "hideOthers", "undo", "redo", "cut", "copy", "paste", "selectAll", "minimize", "closeWindow", "refresh", "showLog", QuickKeys.quickKeysID] {
            XCTAssertTrue(main.contains { $0.identifier?.rawValue == "qk.\(id)" }, "the app menu has no item for the \(id) row")
        }
    }

    /// Both menus ask validateMenuItem: the app menu's Check for Updates was always enabled (auto-enable ignored the
    /// isEnabled the status menu set). Tests have no updater, so it must read disabled in both.
    func testBothMenusEnableTheSameWay() {
        let c = controller()
        for m in [c.buildMainMenu(), c.buildMenu()] {
            var stack = [m]
            while let x = stack.popLast() { x.update(); stack += x.items.compactMap(\.submenu) }
            let up = items(m).first { $0.action == #selector(StatusController.checkUpdates) }
            XCTAssertEqual(up?.isEnabled, false, m.title)
            let log = items(m).first { $0.title.hasPrefix("Log: ") }
            XCTAssertEqual(log?.isEnabled, false)
        }
    }

    // MARK: the house window

    private func offscreenWindow() -> NSWindow {
        let w = NSWindow(contentRect: NSRect(x: -30000, y: -30000, width: 200, height: 200), styleMask: [.borderless], backing: .buffered, defer: false)
        w.isReleasedWhenClosed = false
        w.orderFront(nil)
        return w
    }

    private func spin(_ s: TimeInterval, until: () -> Bool = { false }) {
        let end = Date().addingTimeInterval(s)
        while Date() < end && !until() { RunLoop.main.run(until: Date().addingTimeInterval(0.01)) }
    }

    /// The flag drops before the sheet has ended; the window must still go once it has, however long that takes.
    /// (The old 0.35 s nudge looked once, found the sheet still attached, and left the window up for good.)
    func testTheWindowGoesWhenTheLastSheetHasEndedHoweverLate() {
        let w = offscreenWindow()
        defer { w.orderOut(nil) }
        let host = SheetHost(window: w)
        host.set(wanted: true)
        let sheet = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 80, height: 40), styleMask: [.titled], backing: .buffered, defer: false)
        w.beginSheet(sheet)
        spin(2) { w.attachedSheet != nil }
        XCTAssertNotNil(w.attachedSheet)
        host.set(wanted: false)
        spin(0.6)
        XCTAssertTrue(w.isVisible, "the sheet is still on it")
        w.endSheet(sheet)
        spin(2) { !w.isVisible }
        XCTAssertFalse(w.isVisible, "the last sheet ended: the window goes")
    }

    func testNoSheetMeansItGoesAtOnceAndAWantedWindowStays() {
        let w = offscreenWindow()
        defer { w.orderOut(nil) }
        let host = SheetHost(window: w)
        host.set(wanted: true)
        let sheet = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 80, height: 40), styleMask: [.titled], backing: .buffered, defer: false)
        w.beginSheet(sheet)
        spin(2) { w.attachedSheet != nil }
        w.endSheet(sheet)
        spin(0.5)
        XCTAssertTrue(w.isVisible, "another sheet is wanted: the window stays")
        host.set(wanted: false)
        XCTAssertFalse(w.isVisible, "nothing on it: gone at once")
    }

    // MARK: the status label's width

    final class Text: ObservableObject { @Published var s = "6/8" }

    func testTheLabelSaysWhenItsWidthChanged() {
        let t = Text()
        struct V: View { @ObservedObject var t: Text; var body: some View { SwiftUI.Text(t.s).font(.system(size: 12, design: .monospaced)).fixedSize() } }
        let host = PassThroughHostingView(rootView: V(t: t))
        var calls = 0
        host.sizeChanged = { calls += 1 }
        let w = offscreenWindow()
        defer { w.orderOut(nil) }
        let box = NSView(frame: NSRect(x: 0, y: 0, width: 120, height: 22))      // the status button's place
        w.contentView?.addSubview(box)
        host.translatesAutoresizingMaskIntoConstraints = false                   // as install() hangs it in the button
        box.addSubview(host)
        NSLayoutConstraint.activate([
            host.leadingAnchor.constraint(equalTo: box.leadingAnchor, constant: 4),
            host.trailingAnchor.constraint(equalTo: box.trailingAnchor, constant: -4),
            host.centerYAnchor.constraint(equalTo: box.centerYAnchor),
        ])
        spin(0.3)
        let before = host.fittingSize.width
        calls = 0
        t.s = "10/10"
        spin(1) { calls > 0 && host.fittingSize.width > before }
        XCTAssertGreaterThan(calls, 0, "a longer label says so")
        XCTAssertGreaterThan(host.fittingSize.width, before)
        XCTAssertLessThan(calls, 10, "no loop")
        XCTAssertNil(host.hitTest(NSPoint(x: 1, y: 1)), "clicks go to the button")
    }
}
