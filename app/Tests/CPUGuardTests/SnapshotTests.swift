import AppKit
import SwiftUI
import XCTest
@testable import CPUGuard

@MainActor
final class SnapshotTests: DecodingTestCase {
    private func shoot<V: View>(_ name: String, _ view: V, size: CGSize, scale: Int = 2, to dir: URL) throws {
        let rep = try Offscreen.render(view.accentRoot().frame(width: size.width, height: size.height, alignment: .topLeading).background(Look.bg), size: size, scale: scale)
        try XCTUnwrap(rep.representation(using: .png, properties: [:])).write(to: dir.appendingPathComponent("\(name).png"))
    }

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
        let cli = Decoded.cli(path: GuardTests.fakeDir.appendingPathComponent("cpu-guard").path)
        let model = GuardModel(cli: cli)
        let agents = AgentsModel(cli: cli, guardModel: model)
        let machine = MachineModel()
        machine.sample()
        try await Task.sleep(nanoseconds: 400_000_000)
        machine.sample()
        model.refresh(); agents.refresh(force: true)
        try await waitUntil { model.status != nil && agents.snapshot != nil }
        let c = CustomizeCenter.shared
        for s in c.stores { await s.reset() }
        AccentSettings.shared.reset()
        let popover = { PopoverView(model: model, agents: agents, machine: machine) }
        let size = CGSize(width: PopoverView.width, height: 400)
        try shoot("1-popover", popover(), size: size, to: dir)

        model.setCores("Jtools", 6)
        try await waitUntil { model.cores(named: "Jtools") == 6 && model.status?.lanes.first?.cores == 6 }
        try shoot("2-popover-changed-badge", popover(), size: size, to: dir)
        try shoot("3-changed-badge-hover", Text(ChangedBadge.words).font(Look.font(11)).foregroundColor(Look.label)
            .fixedSize(horizontal: false, vertical: true).frame(width: 230, alignment: .leading).padding(10).background(Look.panel)
            .padding(10).background(Look.bg), size: CGSize(width: 270, height: 80), to: dir)

        try shoot("4-ring-details", HStack(alignment: .top, spacing: 10) {
            MemoryDetail(memory: machine.memory)
            CPUDetail(cpu: machine.cpu, load: model.status?.load ?? [], procs: agents.snapshot)
            NetworkDetail(net: machine.net)
        }.padding(10).background(Look.bg), size: CGSize(width: 700, height: 260), to: dir)

        let still = MemoryStats(total: 16 << 30, app: 5 << 30, wired: 2 << 30, compressed: 1 << 30, cached: 4 << 30,
                                swapUsed: 2709 << 20, swapTotal: 3840 << 20, pressure: .normal,
                                flow: SwapFlow(inPerSecond: 196_608, outPerSecond: 0), swappingNow: false)
        var live = still; live.swappingNow = true; live.flow = SwapFlow(inPerSecond: 196_608, outPerSecond: 1_048_576)
        var crit = live; crit.pressure = .critical
        try shoot("12-memory-swap-states", HStack(alignment: .top, spacing: 14) {
            ForEach([("still swap", still), ("swapping now", live), ("critical", crit)], id: \.0) { item in
                VStack(alignment: .leading, spacing: 8) {
                    RingsStrip.memoryGauge(item.1, tint: .pressure, glow: true, accent: Accent.house)
                    MemoryDetail(memory: item.1)
                }
            }
        }.padding(14).background(Look.bg), size: CGSize(width: 800, height: 470), to: dir)

        let built = WorkRows.build(status: model.status, agents: agents.agents)
        let rows = try XCTUnwrap(c.store("rows"))
        try shoot("5-lanes-panel", LanesPanel(lanes: model.status?.lanes ?? [], model: model, store: rows) {}.background(Look.bg),
                  size: CGSize(width: PopoverView.width, height: 200), to: dir)

        let hotRow = try XCTUnwrap(built.rows.first { $0.lane == "CPUsavior" })
        let colors = try XCTUnwrap(c.store("colors"))
        try shoot("6-row-expanded", WorkRowView(row: hotRow, model: model, agents: agents, store: rows, colors: colors, expanded: true)
            .background(Look.bg), size: CGSize(width: PopoverView.width, height: 170), to: dir)
        let runningRow = try XCTUnwrap(built.rows.first { $0.lane == "Jtools" })
        try shoot("6b-running-row-expanded", WorkRowView(row: runningRow, model: model, agents: agents, store: rows, colors: colors, expanded: true)
            .background(Look.bg), size: CGSize(width: PopoverView.width, height: 200), to: dir)

        let display = try XCTUnwrap(c.store("display"))
        await display.set("load", true)
        await display.set("pool", true)
        await display.set("other", true)
        await rows.set("label", true)
        await rows.set("memory", true)
        await colors.set("tintrows", true)
        try await XCTUnwrap(c.store("presets")).set("chips", true)
        try shoot("7-popover-everything-on", popover(), size: CGSize(width: PopoverView.width, height: 520), to: dir)
        for s in c.stores { await s.reset() }

        try shoot("8-status-label", StatusLabel(model: model, agents: agents)
            .padding(6).background(Look.bar), size: CGSize(width: 140, height: 28), scale: 3, to: dir)

        try shoot("9-controls-squeezed-4x", HStack(spacing: 6) {
            Text("a-very-long-lane-name").lineLimit(1)
            LaneControls(lane: "Jtools", model: model, store: rows)
        }.frame(width: 150, alignment: .leading).padding(6).background(Look.bg), size: CGSize(width: 170, height: 36), scale: 4, to: dir)

        try shoot("10-customize-colors", CustomizeAreaPane(store: colors, preview: CustomizePanes.preview(for: colors, model: model),
                                                           extra: CustomizePanes.extra(for: colors, model: model))
            .background(Accent.base.color), size: CGSize(width: 470, height: 560), to: dir)

        try shoot("11-activity-rings-4x", HStack(spacing: 14) {
            ForEach([("working 0", ActivityState.working, 0.0), ("working .3s", .working, 0.3), ("working .8s", .working, 0.8),
                     ("waiting .1s", .needsYou, 0.1), ("waiting .6s", .needsYou, 0.6), ("idle", .idle, 0.0)], id: \.0) { item in
                VStack(spacing: 6) {
                    ActivityRing(state: item.1, frozenAt: item.2)
                    Text(item.0).font(Look.font(9)).foregroundColor(Look.dim).fixedSize()
                }
            }
        }.padding(14).background(Look.bg), size: CGSize(width: 420, height: 60), scale: 4, to: dir)
    }

    func testProSnapshots() async throws {
        guard let path = ProcessInfo.processInfo.environment["CPU_GUARD_SNAPSHOT_DIR"], !path.isEmpty else {
            throw XCTSkip("set CPU_GUARD_SNAPSHOT_DIR to write the PNGs")
        }
        let dir = URL(fileURLWithPath: path)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        let fakeDir = FileManager.default.temporaryDirectory.appendingPathComponent("fake-cpu-guard-\(UUID().uuidString)")
        setenv("FAKE_CPU_GUARD_DIR", fakeDir.path, 1)
        setenv("FAKE_CPU_GUARD_SAMPLE", GuardTests.fakeDir.appendingPathComponent("status-pro-sample.json").path, 1)
        setenv("FAKE_CPU_GUARD_PROCS_SAMPLE", GuardTests.fakeDir.appendingPathComponent("procs-meter-sample.json").path, 1)
        defer {
            unsetenv("FAKE_CPU_GUARD_DIR"); unsetenv("FAKE_CPU_GUARD_SAMPLE"); unsetenv("FAKE_CPU_GUARD_PROCS_SAMPLE")
            try? FileManager.default.removeItem(at: fakeDir)
        }
        let cli = Decoded.cli(path: GuardTests.fakeDir.appendingPathComponent("cpu-guard").path)
        let model = GuardModel(cli: cli)
        let agents = AgentsModel(cli: cli, guardModel: model)
        let machine = MachineModel()
        machine.sample()
        try await Task.sleep(nanoseconds: 400_000_000)
        machine.sample()
        model.refresh(); agents.refresh(force: true)
        try await waitUntil { model.status != nil && agents.snapshot?.classes != nil }
        let c = CustomizeCenter.shared
        for s in c.stores { await s.reset() }
        AccentSettings.shared.reset()
        let status = try XCTUnwrap(model.status)
        let procs = try XCTUnwrap(agents.snapshot)
        let rows = try XCTUnwrap(c.store("rows")), colors = try XCTUnwrap(c.store("colors")), display = try XCTUnwrap(c.store("display"))
        let links = try XCTUnwrap(c.store("links"))

        await display.set("jobram", true)
        await display.set("other", true)
        await display.set("cpu", false)
        await display.set("network", false)
        try shoot("13-popover-pro", PopoverView(model: model, agents: agents, machine: machine), size: CGSize(width: PopoverView.width, height: 560), to: dir)
        try shoot("14-job-ram-ring-and-detail", HStack(alignment: .top, spacing: 14) {
            RingsStrip(machine: machine, display: display, colors: colors, prefs: .shared, status: status, procs: procs).frame(width: 230)
            JobRamDetail(status: status)
        }.padding(14).background(Look.bg), size: CGSize(width: 520, height: 190), to: dir)

        let built = WorkRows.build(status: status, agents: agents.agents)
        func row(_ lane: String) throws -> WorkRow { try XCTUnwrap(built.rows.first { $0.lane == lane }) }
        await rows.set("label", true)
        try shoot("15-rows-ram-backfill-keeper-remote", VStack(spacing: 0) {
            ForEach(["Jtools", "cpu-guard", "thekitchen", "beat-key"], id: \.self) { lane in
                WorkRowView(row: (try? row(lane)) ?? WorkRow(lane: lane), model: model, agents: agents, store: rows, colors: colors)
            }
        }.background(Look.bg), size: CGSize(width: PopoverView.width, height: 150), to: dir)
        try shoot("16-row-remote-expanded", WorkRowView(row: try row("thekitchen"), model: model, agents: agents, store: rows, colors: colors, expanded: true)
            .background(Look.bg), size: CGSize(width: PopoverView.width, height: 150), to: dir)
        try shoot("17-head-waiting-ram-eta", WorkRowView(row: try row("beat-key"), model: model, agents: agents, store: rows, colors: colors, expanded: true)
            .background(Look.bg), size: CGSize(width: PopoverView.width, height: 120), to: dir)
        await rows.set("mem", true)
        try shoot("18-lane-ram-stepper", WorkRowView(row: try row("Jtools"), model: model, agents: agents, store: rows, colors: colors)
            .background(Look.bg), size: CGSize(width: PopoverView.width, height: 40), to: dir)
        await rows.reset()

        var over = status
        over.peers[0].usedCores = 9.8
        try shoot("19-peer-strip", VStack(alignment: .leading, spacing: 8) {
            PeerStrip(status: status, links: links)
            PeerStrip(status: over, links: links)
        }.padding(12).background(Look.bg), size: CGSize(width: PopoverView.width, height: 130), to: dir)

        let classes = try XCTUnwrap(procs.classes)
        try shoot("20-who-using-the-mac", VStack(spacing: 0) {
            WhoUsesSection(procs: procs, classes: classes, now: model.now, expanded: false) {}
            WhoUsesSection(procs: procs, classes: classes, now: model.now, expanded: true) {}
        }.background(Look.bg), size: CGSize(width: PopoverView.width, height: 360), to: dir)

        let linksArea = try XCTUnwrap(c.store("links"))
        try shoot("21-customize-linked-macs", CustomizeAreaPane(store: linksArea, preview: nil, extra: CustomizePanes.extra(for: linksArea, model: model))
            .background(Accent.base.color), size: CGSize(width: 470, height: 760), to: dir)
        let behaviour = try XCTUnwrap(c.store("behaviour"))
        try shoot("22-customize-behaviour-backfill-renice", CustomizeAreaPane(store: behaviour, preview: nil, extra: CustomizePanes.extra(for: behaviour, model: model))
            .background(Accent.base.color), size: CGSize(width: 470, height: 640), to: dir)
        for s in c.stores { await s.reset() }
    }

    func testALongLaneNameLeavesHotAndTheSteppersWhole() async throws {
        let cli = Decoded.cli(path: GuardTests.fakeDir.appendingPathComponent("cpu-guard").path)
        let model = GuardModel(cli: cli)
        let agents = AgentsModel(cli: cli, guardModel: model)
        model.refresh()
        try await waitUntil { model.status != nil }
        for s in CustomizeCenter.shared.stores { await s.reset() }
        let rows = try XCTUnwrap(CustomizeCenter.shared.store("rows")), colors = try XCTUnwrap(CustomizeCenter.shared.store("colors"))
        var job = try XCTUnwrap(model.status?.running.first)
        job.coresChanged = true
        let since = model.now.addingTimeInterval(-23 * 60)
        agents.hot = [99]
        func red(_ rep: NSBitmapImageRep) throws -> Int {
            let data = try XCTUnwrap(rep.bitmapData)
            return (0..<rep.pixelsHigh).reduce(0) { sum, y in
                sum + (0..<rep.pixelsWide).filter { x in
                    let p = data + y * rep.bytesPerRow + x * rep.samplesPerPixel
                    return p[0] > 76 && p[1] < p[0] / 2
                }.count
            }
        }
        let whole = try red(Offscreen.render(HotBadge().padding(4).background(Look.bg), scale: 1))
        XCTAssertGreaterThan(whole, 40, "the badge did not draw")
        func render(_ name: String) throws -> NSBitmapImageRep {
            let row = WorkRow(lane: name, running: [job], agents: [ProcsSnapshot.Agent(claudePid: 99, lane: name, cpu: 400)])
            return try Offscreen.render(WorkRowView(row: row, model: model, agents: agents, store: rows, colors: colors).background(Look.bg),
                                        size: CGSize(width: PopoverView.width, height: 28), scale: 1)
        }
        func columns(_ rep: NSBitmapImageRep, _ count: Int) throws -> [[UInt8]] {
            let data = try XCTUnwrap(rep.bitmapData)
            return (rep.pixelsWide - count..<rep.pixelsWide).map { x in
                (0..<rep.pixelsHigh).flatMap { y in (0..<3).map { data[y * rep.bytesPerRow + x * rep.samplesPerPixel + $0] } }
            }
        }
        await rows.set("cpu", false)
        for (all, idle) in [(false, false), (true, false), (false, true), (true, true)] {
            await rows.set("mem", all)
            job.idleSince = idle ? since : nil
            let short = try render("qq"), long = try render("a-very-long-lane-name-that-goes-on-and-on-forever")
            let controls = Int(NSHostingView(rootView: LaneControls(lane: "qq", model: model, store: rows)).fittingSize.width) + 12
            XCTAssertGreaterThan(controls, all ? 160 : 100, "a control is missing")
            XCTAssertEqual(try columns(short, controls), try columns(long, controls), "the long name moved or cut the row's controls, all controls: \(all), idle: \(idle)")
            XCTAssertGreaterThanOrEqual(try red(long), whole * 9 / 10, "HOT is cut, all controls: \(all), idle: \(idle)")
        }
        await rows.reset()
    }

    func testIdleAndDiskSnapshots() async throws {
        guard let path = ProcessInfo.processInfo.environment["CPU_GUARD_SNAPSHOT_DIR"], !path.isEmpty else {
            throw XCTSkip("set CPU_GUARD_SNAPSHOT_DIR to write the PNGs")
        }
        let dir = URL(fileURLWithPath: path)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        let fakeDir = FileManager.default.temporaryDirectory.appendingPathComponent("fake-cpu-guard-\(UUID().uuidString)")
        try FileManager.default.createDirectory(at: fakeDir, withIntermediateDirectories: true)
        let sample = fakeDir.appendingPathComponent("status-idle-disk.json")
        var json = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(contentsOf: GuardTests.fakeDir.appendingPathComponent("status-sample.json"))) as? [String: Any])
        let now = Date()
        func idle(_ seconds: Double) -> String { ISO8601DateFormatter().string(from: now.addingTimeInterval(-seconds)) }
        var running = try XCTUnwrap(json["running"] as? [[String: Any]])
        running[0]["idle_since"] = idle(23 * 60)
        running[1]["idle_since"] = idle(26 * 3600)
        running[1]["label"] = "swift build -c release with a very long label that must not push the row"
        json["running"] = running
        var queue = try XCTUnwrap(json["queue"] as? [[String: Any]])
        for i in queue.indices {
            queue[i]["blocked_by"] = "disk"
            queue[i]["reason"] = "disk: 40 programs waiting on disk, normal here 3, waits above 24, one job may go in from 14:30"
        }
        queue[queue.count - 1]["blocked_by"] = "disk job"
        queue[queue.count - 1]["reason"] = "disk job: waits for t-17 Jtools (also a disk job)"
        json["queue"] = queue
        try JSONSerialization.data(withJSONObject: json).write(to: sample)
        setenv("FAKE_CPU_GUARD_DIR", fakeDir.path, 1)
        setenv("FAKE_CPU_GUARD_SAMPLE", sample.path, 1)
        defer { unsetenv("FAKE_CPU_GUARD_DIR"); unsetenv("FAKE_CPU_GUARD_SAMPLE"); try? FileManager.default.removeItem(at: fakeDir) }
        let cli = Decoded.cli(path: GuardTests.fakeDir.appendingPathComponent("cpu-guard").path)
        let model = GuardModel(cli: cli)
        let agents = AgentsModel(cli: cli, guardModel: model)
        model.refresh(); agents.refresh(force: true)
        try await waitUntil { model.status != nil && agents.snapshot != nil }
        for s in CustomizeCenter.shared.stores { await s.reset() }
        AccentSettings.shared.reset()
        try shoot("23-popover-idle-and-disk", PopoverView(model: model, agents: agents, machine: MachineModel()),
                  size: CGSize(width: PopoverView.width, height: 440), to: dir)
        let j = try XCTUnwrap(model.status?.running.first)
        let words = try XCTUnwrap(JobText.idleWords(j, now: model.now))
        let rows = try XCTUnwrap(CustomizeCenter.shared.store("rows")), colors = try XCTUnwrap(CustomizeCenter.shared.store("colors"))
        try shoot("24-idle-hover-and-long-lane", VStack(alignment: .leading, spacing: 10) {
            Text(words).font(Look.font(11)).foregroundColor(Look.label).fixedSize(horizontal: false, vertical: true)
                .frame(width: 230, alignment: .leading).padding(10).background(Look.panel)
            WorkRowView(row: WorkRow(lane: "a-very-long-lane-name-that-goes-on-and-on-forever", running: [j]), model: model, agents: agents,
                        store: rows, colors: colors)
        }.background(Look.bg), size: CGSize(width: PopoverView.width, height: 130), to: dir)

        let store = rows
        func row(_ lane: String, _ change: (inout GuardStatus.RunningJob) -> Void = { _ in }) -> WorkRow {
            var job = j
            job.lane = lane
            change(&job)
            return WorkRow(lane: lane, running: [job])
        }
        func view(_ r: WorkRow, expanded: Bool = false) -> WorkRowView {
            WorkRowView(row: r, model: model, agents: agents, store: store, colors: colors, expanded: expanded)
        }
        let long = "a-very-long-lane-name-that-goes-on-and-on-forever"
        try shoot("p1-idle-combos", VStack(spacing: 0) {
            view(row("Jtools"))
            view(row("CPUsavior"))
            view(row("cpusavior-ckapp"))
            view(row("plugin-formats-research"))
            view(row(long))
            view(row(long) { $0.coresChanged = true })
            view(row("Jtools") { $0.how = "backfill" })
            view(row("Jtools") { $0.keeper = "polling" })
            view(WorkRow(lane: "Jtools", running: [row("Jtools").running[0], row("Jtools") { $0.keeper = "polling"; $0.how = "backfill" }.running[0]]))
        }.background(Look.bg), size: CGSize(width: PopoverView.width, height: 320), to: dir)
        let hotJob = WorkRow(lane: long, running: [row(long).running[0]], agents: [ProcsSnapshot.Agent(claudePid: 99, lane: long, cpu: 400)])
        agents.hot = [99]
        try shoot("p5-hot-idle-long", VStack(spacing: 0) {
            view(hotJob)
            view(WorkRow(lane: long, running: [row(long) { $0.coresChanged = true }.running[0]], agents: hotJob.agents))
        }.background(Look.bg), size: CGSize(width: PopoverView.width, height: 70), to: dir)
        func busy(_ lane: String, _ changed: Bool) -> WorkRow {
            WorkRow(lane: lane, running: [row(lane) { $0.idleSince = nil; $0.coresChanged = changed }.running[0]], agents: hotJob.agents)
        }
        try shoot("p6-hot-long", VStack(spacing: 0) {
            view(busy("Jtools", true))
            view(busy("plugin-formats-research", true))
            view(busy(long, false))
            view(busy(long, true))
        }.background(Look.bg), size: CGSize(width: PopoverView.width, height: 126), to: dir)
        await store.set("mem", true)
        try shoot("p7-hot-long-all-controls", VStack(spacing: 0) {
            view(busy("Jtools", true))
            view(busy("plugin-formats-research", true))
            view(busy(long, true))
            view(WorkRow(lane: long, running: [row(long) { $0.coresChanged = true }.running[0]], agents: hotJob.agents))
        }.background(Look.bg), size: CGSize(width: PopoverView.width, height: 126), to: dir)
        await store.reset()
        agents.hot = []
        try shoot("p2-idle-expanded", view(row("cpusavior-ckapp"), expanded: true).background(Look.bg),
                  size: CGSize(width: PopoverView.width, height: 200), to: dir)
        let outside = GuardStatus.OutsideLine(cores: 5, top: [.init(name: "ffmpeg", cores: 2.1), .init(name: "Xcode", cores: 1.0),
                                                              .init(name: "python3", cores: 0.6)])
        var shown = ProcsSnapshot()
        shown.agents = [ProcsSnapshot.Agent(claudePid: 1, lane: "Jtools", cpu: 100, top: [.init(comm: "python3")])]
        shown.other = [ProcsSnapshot.Other(pid: 2, comm: "ffmpeg", cpu: 210, rssMB: 1)]
        let machine = MachineModel()
        machine.sample()
        try await Task.sleep(nanoseconds: 400_000_000)
        machine.sample()
        try shoot("p4-cpu-hover", CPUDetail(cpu: machine.cpu, load: model.status?.load ?? [], procs: shown, outside: outside)
            .background(Look.bg), size: CGSize(width: 236, height: 300), to: dir)
    }
}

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

@MainActor
final class PillTests: DecodingTestCase {
    private func endRuns<V: View>(_ view: V) throws -> (left: Double, right: Double) {
        let rep = try Offscreen.render(view.fixedSize().padding(6).background(Color.black), scale: 2)
        let data = try XCTUnwrap(rep.bitmapData), row = rep.bytesPerRow, step = rep.samplesPerPixel
        func lit(_ x: Int, _ y: Int) -> Bool {
            let p = data + y * row + x * step
            return max(p[0], p[1], p[2]) > 76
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

    private func rightEdge<V: View>(_ view: V, width: CGFloat) throws -> Int {
        let rep = try Offscreen.render(view.padding(2).background(Color.black), size: CGSize(width: width, height: 28), scale: 1)
        let data = try XCTUnwrap(rep.bitmapData), row = rep.bytesPerRow, step = rep.samplesPerPixel
        var right = -1
        for y in 0..<rep.pixelsHigh { for x in 0..<rep.pixelsWide where max(data[y * row + x * step], data[y * row + x * step + 1], data[y * row + x * step + 2]) > 76 { right = max(right, x) } }
        return right
    }

    func testAutoPillKeepsItsWholeLabelWhenTheRowIsSqueezed() throws {
        let pill = PoolAutoButton(on: true, label: "Auto (10)") {}.accentRoot()
        let roomy = try rightEdge(HStack(spacing: 0) { pill; Spacer() }, width: 160)
        XCTAssertGreaterThan(roomy, 60, "the pill did not draw")
        let squeezed = try rightEdge(HStack(spacing: 0) { pill }.frame(width: 30, alignment: .leading).frame(width: 160, alignment: .leading), width: 160)
        XCTAssertLessThanOrEqual(abs(squeezed - roomy), 3, "the squeezed pill was cut (right edge \(squeezed) vs \(roomy))")
    }

    func testHotKeepsItsWholeWordInANarrowFrame() throws {
        let roomy = try rightEdge(HStack(spacing: 0) { HotBadge(); Spacer() }, width: 160)
        XCTAssertGreaterThan(roomy, 20, "the badge did not draw")
        let squeezed = try rightEdge(HStack(spacing: 0) { HotBadge() }.frame(width: 12, alignment: .leading).frame(width: 160, alignment: .leading), width: 160)
        XCTAssertLessThanOrEqual(abs(squeezed - roomy), 3, "HOT was cut (right edge \(squeezed) vs \(roomy))")
    }
}
