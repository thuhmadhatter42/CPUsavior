import AppKit
import SwiftUI
import XCTest
@testable import CPUGuard

/// Draws the popover and a hot agent row off screen into PNGs (the kit's SnapshotTests way), from the fake CLI, so a
/// person or an agent can LOOK at them without launching the app. Runs only when CPU_GUARD_SNAPSHOT_DIR is set:
///   CPU_GUARD_SNAPSHOT_DIR=<dir> swift test --filter SnapshotTests
@MainActor
final class SnapshotTests: XCTestCase {
    private func shoot<V: View>(_ name: String, _ view: V, size: CGSize, scale: Int = 2, to dir: URL) throws {
        let rep = try Offscreen.render(view.accentRoot().frame(width: size.width, height: size.height), size: size, scale: scale)
        try XCTUnwrap(rep.representation(using: .png, properties: [:])).write(to: dir.appendingPathComponent("\(name).png"))
    }

    /// Async test: sleep the task (the models answer on the main queue, which a RunLoop spin here would not drain).
    private func waitUntil(_ cond: () -> Bool) async throws {
        let end = Date().addingTimeInterval(10)
        while !cond() && Date() < end { try await Task.sleep(nanoseconds: 50_000_000) }
        XCTAssertTrue(cond(), "the fake CLI did not answer")
    }

    func testSnapshots() async throws {
        guard let path = ProcessInfo.processInfo.environment["CPU_GUARD_SNAPSHOT_DIR"], !path.isEmpty else {
            throw XCTSkip("set CPU_GUARD_SNAPSHOT_DIR to write the PNGs")
        }
        let dir = URL(fileURLWithPath: path)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        let fakeDir = FileManager.default.temporaryDirectory.appendingPathComponent("fake-cpu-guard-\(UUID().uuidString)")
        setenv("FAKE_CPU_GUARD_DIR", fakeDir.path, 1)
        defer { unsetenv("FAKE_CPU_GUARD_DIR"); try? FileManager.default.removeItem(at: fakeDir) }
        let cli = GuardCLI(path: GuardTests.fakeDir.appendingPathComponent("cpu-guard").path)
        let model = GuardModel(cli: cli)
        let agents = AgentsModel(cli: cli, guardModel: model)
        model.refresh(); agents.refresh(force: true)
        try await waitUntil { model.status != nil && agents.snapshot != nil }
        let size = CGSize(width: 420, height: 900)
        try shoot("1-popover", PopoverView(model: model, agents: agents), size: size, to: dir)

        let parts = try XCTUnwrap(CustomizeCenter.shared.store("popover"))
        await parts.set("agents", false)
        await parts.set("load", false)
        try shoot("2-popover-agents-and-load-hidden", PopoverView(model: model, agents: agents), size: size, to: dir)
        await parts.reset()

        let a = try XCTUnwrap(agents.agents.first)
        let store = try XCTUnwrap(CustomizeCenter.shared.store("agents"))
        try shoot("3-hot-agent-row", AgentRow(agent: a, hot: true, advice: HotAdvice.make(a), laneCores: 4, expanded: true, store: store)
            .padding(12).background(Accent.base.color), size: CGSize(width: 420, height: 170), to: dir)

        // the pills close up (4x): Auto off and on, HOT
        try shoot("4-pills-4x", HStack(spacing: 10) {
            PoolAutoButton(on: false, label: "Auto") {}
            PoolAutoButton(on: true, label: "Auto (10)") {}
            HotBadge()
        }.padding(10).background(Accent.base.color), size: CGSize(width: 240, height: 40), scale: 4, to: dir)
    }
}

/// Off-screen drawing into an explicit bitmap, so the pixels do not depend on the screen of the Mac running the tests.
@MainActor
enum Offscreen {
    static func render<V: View>(_ view: V, size: CGSize? = nil, scale: Int = 2) throws -> NSBitmapImageRep {
        let host = NSHostingView(rootView: view)
        host.appearance = NSAppearance(named: .darkAqua)
        let s = size ?? host.fittingSize
        host.frame = NSRect(x: 0, y: 0, width: ceil(s.width), height: ceil(s.height))
        host.layoutSubtreeIfNeeded()
        let rep = try XCTUnwrap(NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: Int(host.frame.width) * scale,
                                                 pixelsHigh: Int(host.frame.height) * scale, bitsPerSample: 8,
                                                 samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
                                                 colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0))
        rep.size = host.frame.size
        host.cacheDisplay(in: host.bounds, to: rep)
        return rep
    }
}

/// The pills' ends are round (Look.pill). Stroking the bare Capsule() drew a straight bar about half the pill's height
/// at each end, so the outermost lit column ran ~50% of the pill's height; a round end runs about a third.
@MainActor
final class PillTests: XCTestCase {
    /// Lit-run length of the leftmost and rightmost lit columns, as a fraction of the lit box's height.
    private func endRuns<V: View>(_ view: V) throws -> (left: Double, right: Double) {
        let rep = try Offscreen.render(view.fixedSize().padding(6).background(Color.black), scale: 2)
        let data = try XCTUnwrap(rep.bitmapData), row = rep.bytesPerRow, step = rep.samplesPerPixel   // 8-bit RGBA on black
        func lit(_ x: Int, _ y: Int) -> Bool {
            let p = data + y * row + x * step
            return max(p[0], p[1], p[2]) > 76   // 0.3 of full
        }
        var minX = Int.max, maxX = -1, minY = Int.max, maxY = -1
        for y in 0..<rep.pixelsHigh {
            for x in 0..<rep.pixelsWide where lit(x, y) { minX = min(minX, x); maxX = max(maxX, x); minY = min(minY, y); maxY = max(maxY, y) }
        }
        XCTAssertGreaterThanOrEqual(maxX, 0, "nothing drawn")
        guard maxX >= 0 else { return (1, 1) }
        let h = Double(maxY - minY + 1)
        func run(_ x: Int) -> Double { Double((minY...maxY).filter { lit(x, $0) }.count) / h }
        return (run(minX), run(maxX))
    }

    func testPillEndsAreRoundNotCutOff() throws {
        let views: [(String, AnyView)] = [
            ("Auto", AnyView(PoolAutoButton(on: false, label: "Auto") {}.accentRoot())),
            ("HOT", AnyView(HotBadge())),
        ]
        for (name, view) in views {
            let r = try endRuns(view)
            XCTAssertLessThanOrEqual(r.left, 0.42, "\(name): the left end is a straight bar (\(r.left))")
            XCTAssertLessThanOrEqual(r.right, 0.42, "\(name): the right end is a straight bar (\(r.right))")
            print("pill \(name): end runs \(String(format: "%.2f", r.left)) / \(String(format: "%.2f", r.right)) of the height")
        }
    }
}
