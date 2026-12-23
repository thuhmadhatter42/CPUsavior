import XCTest
@testable import CPUGuard

final class MachineStatsTests: XCTestCase {
    func testCPULoadIsTheShareOfTicksBetweenTwoReadings() throws {
        let a = CPUTicks(user: 100, system: 50, idle: 800, nice: 0)
        let b = CPUTicks(user: 160, system: 70, idle: 900, nice: 20)
        let l = try XCTUnwrap(CPULoad.between(a, b))
        XCTAssertEqual(l.user, 80.0 / 200, accuracy: 1e-9, "nice counts as user, as Activity Monitor does")
        XCTAssertEqual(l.system, 20.0 / 200, accuracy: 1e-9)
        XCTAssertEqual(l.idle, 100.0 / 200, accuracy: 1e-9)
        XCTAssertEqual(try XCTUnwrap(l.busy), 0.5, accuracy: 1e-9)
    }

    func testCPUTicksThatWrappedStillGiveTheRightShare() throws {
        let a = CPUTicks(user: UInt32.max - 9, system: 0, idle: UInt32.max - 29, nice: 0)
        let b = CPUTicks(user: 10, system: 0, idle: 10, nice: 0)
        let l = try XCTUnwrap(CPULoad.between(a, b))
        XCTAssertEqual(try XCTUnwrap(l.busy), 20.0 / 60, accuracy: 1e-9)
    }

    func testNoTicksBetweenReadingsIsNoReading() {
        let a = CPUTicks(user: 1, system: 1, idle: 1, nice: 1)
        XCTAssertNil(CPULoad.between(a, a))
    }

    func testMemoryFollowsActivityMonitorsSplit() {
        let vm = VMCounts(free: 100, active: 500, inactive: 300, wired: 200, speculative: 10, compressed: 50, purgeable: 40,
                          external: 260, internalPages: 640)
        let m = MemoryStats.make(vm: vm, pageSize: 16384, total: 2048 * 16384, swapUsed: 1 << 30, swapTotal: 2 << 30, pressure: .warn)
        XCTAssertEqual(m.app, 600 * 16384, "app memory = internal pages less purgeable")
        XCTAssertEqual(m.wired, 200 * 16384)
        XCTAssertEqual(m.compressed, 50 * 16384)
        XCTAssertEqual(m.cached, 300 * 16384, "cached files = file-backed plus purgeable")
        XCTAssertEqual(m.used, (600 + 200 + 50) * 16384)
        XCTAssertEqual(try XCTUnwrap(m.fill), 850.0 / 2048, accuracy: 1e-9)
        XCTAssertEqual(m.swapUsed, 1 << 30)
        XCTAssertEqual(m.pressure, .warn)
    }

    func testMemoryFillIsFullWhenUsedPassesTotalAndPurgeableOverInternalIsZeroApp() {
        let vm = VMCounts(wired: 4000, compressed: 0, purgeable: 50, internalPages: 10)
        let m = MemoryStats.make(vm: vm, pageSize: 4096, total: 1000 * 4096, swapUsed: 0, swapTotal: 0, pressure: .critical)
        XCTAssertEqual(m.app, 0)
        XCTAssertEqual(m.fill, 1)
    }

    func testPressureLevelsAreTheKernelsThree() {
        XCTAssertEqual(MemoryPressure(rawValue: 1), .normal)
        XCTAssertEqual(MemoryPressure(rawValue: 2), .warn)
        XCTAssertEqual(MemoryPressure(rawValue: 4), .critical)
        XCTAssertNil(MemoryPressure(rawValue: 3))
        XCTAssertEqual(MachineError.unknownPressure(3).description, "kern.memorystatus_vm_pressure_level is 3, not 1, 2 or 4")
    }

    func testNetworkRateSumsInterfacesSeenTwiceAndSurvivesA32BitWrap() throws {
        let a = ["en0": IfCounters(inBytes: UInt32.max - 999, outBytes: 1000, inPackets: 10, outPackets: 10),
                 "en1": IfCounters(inBytes: 0, outBytes: 0, inPackets: 0, outPackets: 0)]
        let b = ["en0": IfCounters(inBytes: 1000, outBytes: 3000, inPackets: 30, outPackets: 14),
                 "en1": IfCounters(inBytes: 400, outBytes: 200, inPackets: 4, outPackets: 2),
                 "utun9": IfCounters(inBytes: 999_999, outBytes: 999_999, inPackets: 9, outPackets: 9)]
        let r = try XCTUnwrap(NetRate.between(a, b, seconds: 2))
        XCTAssertEqual(r.interfaces, 2, "seen twice and moved data; one seen once has no rate yet")
        XCTAssertEqual(r.inPerSecond, (2000.0 + 400) / 2, accuracy: 1e-9)
        XCTAssertEqual(r.outPerSecond, (2000.0 + 200) / 2, accuracy: 1e-9)
        XCTAssertEqual(r.inPacketsPerSecond, (20.0 + 4) / 2, accuracy: 1e-9)
        XCTAssertNil(NetRate.between(a, b, seconds: 0))
    }

    func testNetworkFillIsTheSquareRootOfTheShareOfAGigabit() throws {
        let full = NetRate(inPerSecond: NetRate.scaleBytesPerSecond, outPerSecond: 0, inPacketsPerSecond: 0, outPacketsPerSecond: 0, interfaces: 1)
        XCTAssertEqual(full.fill, 1)
        let quarter = NetRate(inPerSecond: NetRate.scaleBytesPerSecond / 4, outPerSecond: 0, inPacketsPerSecond: 0, outPacketsPerSecond: 0, interfaces: 1)
        XCTAssertEqual(try XCTUnwrap(quarter.fill), 0.5, accuracy: 1e-9)
        let over = NetRate(inPerSecond: NetRate.scaleBytesPerSecond * 3, outPerSecond: 0, inPacketsPerSecond: 0, outPacketsPerSecond: 0, interfaces: 1)
        XCTAssertEqual(over.fill, 1, "beyond the gigabit scale is a full ring, not no reading")
        XCTAssertEqual(Shown.rate(over.inPerSecond), "358M/s")
    }

    func testTextIsAbbreviated() {
        XCTAssertEqual(Shown.bytes(512), "512B")
        XCTAssertEqual(Shown.bytes(1536), "1.5K")
        XCTAssertEqual(Shown.bytes(18.2 * 1024 * 1024 * 1024), "18.2G")
        XCTAssertEqual(Shown.bytes(250 * 1024 * 1024), "250M")
        XCTAssertEqual(Shown.rate(2048), "2.0K/s")
        XCTAssertEqual(Shown.percent(0.474), "47%")
        XCTAssertEqual(Shown.percent(1.0), "100%")
        XCTAssertEqual(Shown.percent(1.01), "–")
        XCTAssertEqual(Shown.percent(nil), "–")
    }

    func testRingPressureLevels() {
        XCTAssertEqual(RingTint.level(fill: 0.2), .calm)
        XCTAssertEqual(RingTint.level(fill: 0.8), .busy)
        XCTAssertEqual(RingTint.level(fill: nil), .calm)
        XCTAssertEqual(RingTint.level(fill: 1), .busy, "a busy CPU is not a disaster: red is only for critical memory")
        XCTAssertEqual(RingTint.level(MemoryPressure.normal), .calm)
        XCTAssertEqual(RingTint.level(MemoryPressure.critical), .high)
    }

    private final class Feed {
        var ticks: [CPUTicks]
        var ifs: [[String: IfCounters]]
        init(ticks: [CPUTicks], ifs: [[String: IfCounters]]) { self.ticks = ticks; self.ifs = ifs }

        var source: MachineSource {
            MachineSource(
                cpuTicks: { [self] in .success(ticks.count > 1 ? ticks.removeFirst() : ticks[0]) },
                vm: { .success(VMCounts(wired: 10, internalPages: 10)) },
                swap: { .success((used: 0, total: 0)) },
                pressure: { .success(.normal) },
                interfaces: { [self] in .success(ifs.count > 1 ? ifs.removeFirst() : ifs[0]) },
                pageSize: 16384, physicalMemory: 16 << 30)
        }
    }

    @MainActor
    func testTheModelReadsFromTheInjectedSourceAfterTwoSamples() throws {
        let feed = Feed(ticks: [CPUTicks(user: 100, system: 50, idle: 850, nice: 0), CPUTicks(user: 160, system: 70, idle: 920, nice: 0)],
                        ifs: [["en0": IfCounters(inBytes: 1000, outBytes: 500, inPackets: 10, outPackets: 5)],
                              ["en0": IfCounters(inBytes: 3000, outBytes: 700, inPackets: 30, outPackets: 7)]])
        let m = MachineModel(source: feed.source)
        let t0 = Date(timeIntervalSince1970: 1_000_000)
        m.sample(now: t0)
        XCTAssertNil(m.cpu, "one reading is no rate yet")
        XCTAssertNotNil(m.memory)
        m.sample(now: t0.addingTimeInterval(2))
        let cpu = try XCTUnwrap(m.cpu)
        XCTAssertEqual(try XCTUnwrap(cpu.busy), 80.0 / 150.0, accuracy: 1e-9)
        let net = try XCTUnwrap(m.net)
        XCTAssertEqual(net.inPerSecond, 1000, accuracy: 1e-9)
        let mem = try XCTUnwrap(m.memory)
        XCTAssertEqual(mem.total, 16 << 30)
        XCTAssertEqual(mem.used, 20 * 16384)
        XCTAssertFalse(m.summary.contains { $0.contains("failing") }, m.summary.joined(separator: "\n"))
    }

    @MainActor
    func testTicksThatDidNotAdvanceGiveNoCPUReadingInsteadOfAFakeOne() {
        let still = CPUTicks(user: 5, system: 5, idle: 5, nice: 0)
        let m = MachineModel(source: Feed(ticks: [still], ifs: [[:]]).source)
        m.sample()
        m.sample()
        XCTAssertNil(m.cpu)
    }

    @MainActor
    func testAnOldCopyOfTheMemoryCountsKeepsTheSwapRate() throws {
        var counts = [VMCounts(swapouts: 0), VMCounts(swapouts: 100), VMCounts(swapouts: 100), VMCounts(swapouts: 300)]
        var source = Feed(ticks: [CPUTicks(user: 5, system: 5, idle: 5, nice: 0)], ifs: [[:]]).source
        source.vm = { .success(counts.removeFirst()) }
        let m = MachineModel(source: source)
        let t0 = Date(timeIntervalSince1970: 1_000_000)
        m.sample(now: t0)
        m.sample(now: t0 + 2)
        XCTAssertEqual(try XCTUnwrap(m.memory?.flow?.outPerSecond), 50 * 16384, accuracy: 1e-6)
        m.sample(now: t0 + 4)
        XCTAssertEqual(try XCTUnwrap(m.memory?.flow?.outPerSecond), 50 * 16384, accuracy: 1e-6, "macOS answered with an old copy")
        m.sample(now: t0 + 6)
        XCTAssertEqual(try XCTUnwrap(m.memory?.flow?.outPerSecond), 50 * 16384, accuracy: 1e-6)
    }

    @MainActor
    func testAnOldCopyOfTheTicksKeepsTheLastReading() throws {
        let a = CPUTicks(user: 100, system: 50, idle: 850, nice: 0), b = CPUTicks(user: 160, system: 70, idle: 920, nice: 0)
        let c = CPUTicks(user: 170, system: 70, idle: 1010, nice: 0)
        let m = MachineModel(source: Feed(ticks: [a, b, b, c], ifs: [[:]]).source)
        m.sample(); m.sample()
        XCTAssertEqual(try XCTUnwrap(m.cpu?.busy), 80.0 / 150.0, accuracy: 1e-9)
        m.sample()
        XCTAssertEqual(try XCTUnwrap(m.cpu?.busy), 80.0 / 150.0, accuracy: 1e-9, "macOS answered with an old copy")
        m.sample()
        XCTAssertEqual(try XCTUnwrap(m.cpu?.busy), 0.1, accuracy: 1e-9)
    }

    @MainActor
    func testTheLiveSourceReadsMemoryAndNetworkWithoutFailing() {
        let m = MachineModel()
        m.sample()
        XCTAssertNotNil(m.memory)
        XCTAssertFalse(m.summary.contains { $0.contains("failing") }, m.summary.joined(separator: "\n"))
    }

    func testNonFiniteNumbersShowTheNoReadingDashNotAZero() {
        for bad in [Double.nan, .infinity, -.infinity] {
            XCTAssertEqual(Shown.bytes(bad), "–")
            XCTAssertEqual(Shown.rate(bad), "–")
            XCTAssertEqual(Shown.percent(bad), "–")
            XCTAssertEqual(Shown.pointsPhrase(bad), "–")
            XCTAssertEqual(Shown.memoryMB(bad), "–")
            XCTAssertEqual(Shown.gb(bad), "–")
        }
    }

    private func mem(pressure: MemoryPressure = .normal, swapUsed: UInt64, swapping: Bool) -> MemoryStats {
        MemoryStats.make(vm: VMCounts(wired: 10, internalPages: 10), pageSize: 4096, total: 100 * 4096, swapUsed: swapUsed,
                         swapTotal: swapUsed == 0 ? 0 : 4 << 30, pressure: pressure, flow: nil, swappingNow: swapping)
    }

    func testSwapFlowIsPagesMovedPerSecondInBytes() throws {
        let a = VMCounts(swapins: 100, swapouts: 50)
        let b = VMCounts(swapins: 112, swapouts: 50)
        let f = try XCTUnwrap(SwapFlow.between(a, b, seconds: 2, pageSize: 16384))
        XCTAssertEqual(f.inPerSecond, 12.0 * 16384 / 2, accuracy: 1e-9)
        XCTAssertEqual(f.outPerSecond, 0)
    }

    func testSwapFlowRefusesBackwardsCountersAndNoElapsedTime() {
        let a = VMCounts(swapins: 100, swapouts: 50)
        XCTAssertNil(SwapFlow.between(a, VMCounts(swapins: 99, swapouts: 50), seconds: 1, pageSize: 4096))
        XCTAssertNil(SwapFlow.between(a, VMCounts(swapins: 100, swapouts: 49), seconds: 1, pageSize: 4096))
        XCTAssertNil(SwapFlow.between(a, a, seconds: 0, pageSize: 4096))
    }

    private let t0 = Date(timeIntervalSince1970: 1_000_000)
    private let page = SwapFlow(inPerSecond: 0, outPerSecond: 16384.0 / 2)

    func testOneStrayPageIsNotSwapping() {
        var w = SwapWindow()
        w.push(page, seconds: 2, at: t0)
        XCTAssertFalse(w.swappingOut(now: t0))
    }

    func testSustainedOneMegabytePerSecondIsSwapping() {
        var w = SwapWindow()
        for i in 1...5 { w.push(SwapFlow(inPerSecond: 0, outPerSecond: 1_048_576), seconds: 2, at: t0.addingTimeInterval(Double(i) * 2)) }
        XCTAssertTrue(w.swappingOut(now: t0.addingTimeInterval(10)))
    }

    func testABurstFadesAfterTheTimeWindowWhateverTheRefreshSetting() {
        var w = SwapWindow()
        w.push(SwapFlow(inPerSecond: 0, outPerSecond: 20 * 1_048_576), seconds: 5, at: t0)
        XCTAssertTrue(w.swappingOut(now: t0.addingTimeInterval(5)))
        w.push(SwapFlow(inPerSecond: 0, outPerSecond: 0), seconds: 5, at: t0.addingTimeInterval(5))
        w.push(SwapFlow(inPerSecond: 0, outPerSecond: 0), seconds: 5, at: t0.addingTimeInterval(10))
        XCTAssertFalse(w.swappingOut(now: t0.addingTimeInterval(10.5)), "a 5 s refresh keeps nothing older than 10 s")
        XCTAssertEqual(w.entries.count, 2)
    }

    func testClearingTheWindowDropsStaleSwapping() {
        var w = SwapWindow()
        w.push(SwapFlow(inPerSecond: 0, outPerSecond: 8 * 1_048_576), seconds: 2, at: t0)
        XCTAssertTrue(w.swappingOut(now: t0))
        w.clear()
        XCTAssertFalse(w.swappingOut(now: t0))
    }

    func testStillSwapIsGreyActiveSwapIsWarnCriticalIsAlarm() {
        let still = mem(swapUsed: 2709 << 20, swapping: false)
        XCTAssertEqual(still.state, .leftover)
        XCTAssertEqual(RingTint.level(still.state), .calm)
        XCTAssertEqual(MemoryNote.line(still), "swap 2.6G")
        XCTAssertEqual(MemoryNote.color(still.state), Look.dim)

        let live = mem(swapUsed: 2709 << 20, swapping: true)
        XCTAssertEqual(live.state, .swapping)
        XCTAssertEqual(RingTint.level(live.state), .busy)
        XCTAssertEqual(MemoryNote.line(live), "swapping")
        XCTAssertEqual(MemoryNote.color(live.state), Look.warn)

        let crit = mem(pressure: .critical, swapUsed: 2709 << 20, swapping: true)
        XCTAssertEqual(crit.state, .critical)
        XCTAssertEqual(RingTint.level(crit.state), .high)
        XCTAssertEqual(MemoryNote.color(crit.state), Look.alarm)
    }

    func testPressureWarnWithoutSwapAndNoSwapAtAll() {
        XCTAssertEqual(mem(pressure: .warn, swapUsed: 0, swapping: false).state, .strained)
        let none = mem(swapUsed: 0, swapping: false)
        XCTAssertEqual(none.state, .calm)
        XCTAssertNil(MemoryNote.line(none))
    }

    func testReadersReturnSwapAndPressureOnThisMac() throws {
        _ = try MachineReader.vm().get()
        let swap = try MachineReader.swap().get()
        XCTAssertLessThanOrEqual(swap.used, swap.total)
        _ = try MachineReader.pressure().get()
    }

    func testUnknownPressureIsNamedNotGuessed() {
        XCTAssertNil(MemoryPressure(rawValue: 0))
        XCTAssertNil(MemoryPressure(rawValue: 3))
        XCTAssertEqual(MachineError.unknownPressure(0).description, "kern.memorystatus_vm_pressure_level is 0, not 1, 2 or 4")
    }
}
