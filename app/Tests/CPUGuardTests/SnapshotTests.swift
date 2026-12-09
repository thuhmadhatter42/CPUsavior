import AppKit
import SwiftUI
import XCTest
@testable import CPUGuard

/// Draws the popover and a hot agent row off screen into PNGs (the kit's SnapshotTests way), from the fake CLI, so a
/// person or an agent can LOOK at them without launching the app. Runs only when CPU_GUARD_SNAPSHOT_DIR is set:
///   CPU_GUARD_SNAPSHOT_DIR=<dir> swift test --filter SnapshotTests
@MainActor
final class SnapshotTests: XCTestCase {
    private func shoot<V: View>(_ name: String, _ view: V, size: CGSize, to dir: URL) throws {
        let host = NSHostingView(rootView: view.accentRoot().frame(width: size.width, height: size.height))
        host.frame = NSRect(origin: .zero, size: size)
        host.appearance = NSAppearance(named: .darkAqua)
        host.layoutSubtreeIfNeeded()
        let rep = try XCTUnwrap(host.bitmapImageRepForCachingDisplay(in: host.bounds))
        host.cacheDisplay(in: host.bounds, to: rep)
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
    }
}
