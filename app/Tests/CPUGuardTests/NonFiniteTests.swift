import XCTest
@testable import CPUGuard

final class NonFiniteTests: DecodingTestCase {
    private static let bad: [Double] = [.nan, .infinity, -.infinity]

    private func assertClean(_ strings: [String], _ note: String, file: StaticString = #filePath, line: UInt = #line) {
        let standaloneZero = try! NSRegularExpression(pattern: #"(^|[^0-9.])0\.0"#)
        for s in strings {
            let lower = s.lowercased()
            XCTAssertFalse(lower.contains("nan") || lower.contains("inf"), "\(note): \(s)", file: file, line: line)
            XCTAssertTrue(s.contains(Shown.mark), "\(note): \(s) shows no mark", file: file, line: line)
            XCTAssertNil(standaloneZero.firstMatch(in: s, range: NSRange(s.startIndex..., in: s)), "\(note): \(s) shows a fake 0", file: file, line: line)
        }
    }

    func testEveryNumberOfAStatusBeingNonFiniteRendersTheOneMark() throws {
        for bad in Self.bad {
            var s = try Decoded.status(Data(contentsOf: ProFeaturesTests.fake.appendingPathComponent("status-pro-sample.json")))
            s.cpuIdle = bad; s.loadLimit = bad; s.coresBusy = bad
            s.memFreeGB = bad; s.memTotalGB = bad; s.memAvailGB = bad; s.memReserveGB = bad
            s.load = [bad, bad, bad]
            s.backfillDelay = .init(head: s.queue.first?.ticket ?? "", seconds: bad)
            for i in s.running.indices {
                s.running[i].coresUsed = bad; s.running[i].memNeedGB = bad; s.running[i].memNowGB = bad; s.running[i].memPeakGB = bad
            }
            for i in s.peers.indices {
                s.peers[i].coresFree = bad; s.peers[i].memFreeGB = bad; s.peers[i].capCores = bad; s.peers[i].usedCores = bad
            }
            var shown: [String] = [s.loadText]
            for q in s.queue where q.blockedBy == "load" { shown.append(s.reason(q)) }
            for r in s.running {
                shown += [r.useText, r.useWords].compactMap { $0 }
                XCTAssertNil(JobText.size(r)); XCTAssertNil(JobText.sizeWords(r))
            }
            for p in s.peers where p.reachable && p.unusable == nil {
                shown.append(JobText.peerLine(p))
                if let cap = JobText.capLine(p, capPct: 50) { shown.append(cap) }
            }
            XCTAssertNil(JobRam(s))
            for q in s.queue { XCTAssertNil(JobText.heldUp(s, q)) }
            XCTAssertEqual(JobText.linkedFree(s), 0)
            assertClean(shown, "status \(bad)")
        }
    }

    func testEveryNumberOfAProcsSnapshotBeingNonFiniteRendersTheOneMark() throws {
        for bad in Self.bad {
            var p = try Decoded.procs(Data(contentsOf: ProFeaturesTests.fake.appendingPathComponent("procs-sample.json")))
            for i in p.agents.indices {
                p.agents[i].cpu = bad; p.agents[i].rssMB = bad; p.agents[i].gatedCPU = bad; p.agents[i].ungatedCPU = bad
                for j in p.agents[i].top.indices { p.agents[i].top[j].cpu = bad; p.agents[i].top[j].rssMB = bad }
            }
            for i in p.other.indices { p.other[i].cpu = bad; p.other[i].rssMB = bad }
            var shown: [String] = []
            for a in p.agents {
                shown += [Shown.pointsPhrase(a.cpu), Shown.memoryMB(a.rssMB)]
                if let advice = HotAdvice.make(a) {
                    shown.append(advice.line)
                    shown.append(GateRequest(agent: a, advice: advice).label)
                }
            }
            for o in p.other { shown += [Shown.pointsPhrase(o.cpu), Shown.memoryMB(o.rssMB)] }
            shown.append(HouseTips.agentCPU(outside: bad, inside: bad, laneCores: 4).body)
            shown += CPUDetail.top(p).map { Shown.pointsPhrase($0.cpu) }
            assertClean(shown, "procs \(bad)")
        }
    }

    private static let invalid: [Double] = [.nan, .infinity, -.infinity, -1, -0.5, -1e-9, 1e30, -1e30, .greatestFiniteMagnitude, -.greatestFiniteMagnitude]

    func testEveryFormatterShowsTheMarkForNegativeHugeAndNonFiniteInput() {
        for bad in Self.invalid {
            let all = [Shown.number(bad, .cores), Shown.cores(bad), Shown.load(bad), Shown.corePhrase(bad), Shown.pointsPhrase(bad), Shown.count(bad),
                       Shown.plain(bad, .gb), Shown.plain(bad, .cores), Shown.plain(bad, .percent), Shown.gb(bad), Shown.gb(bad, unit: false),
                       Shown.memoryMB(bad), Shown.bytes(bad), Shown.rate(bad), Shown.perSecond(bad), Shown.percent(bad),
                       Shown.percentPoints(bad), Shown.duration(bad)]
            XCTAssertEqual(Set(all), [Shown.mark], "\(bad)")
        }
    }

    func testEachKindAcceptsItsCeilingAndRefusesAnythingPastIt() {
        for kind in Shown.Kind.allCases {
            XCTAssertNotNil(Shown.valid(0, kind))
            XCTAssertNotNil(Shown.valid(kind.ceiling, kind))
            XCTAssertNil(Shown.valid(kind.ceiling.nextUp, kind))
            XCTAssertNil(Shown.valid(-Double.leastNonzeroMagnitude, kind))
        }
        XCTAssertEqual(Shown.cores(4096), "4096.0")
        XCTAssertEqual(Shown.cores(4097), Shown.mark)
        XCTAssertEqual(Shown.gb(1e6), "1000000 GB")
        XCTAssertEqual(Shown.gb(1e6 + 1), Shown.mark)
        XCTAssertEqual(Shown.percentPoints(1000), "1000%")
        XCTAssertEqual(Shown.percentPoints(1001), Shown.mark)
        XCTAssertEqual(Shown.count(1e9), "1000000000")
        XCTAssertEqual(Shown.count(1e9 + 1), Shown.mark)
        XCTAssertEqual(Shown.duration(0), "0s")
        XCTAssertEqual(Shown.duration(Shown.Kind.seconds.ceiling + 1), Shown.mark)
        XCTAssertEqual(Shown.signedSeconds(-3600), -3600)
        XCTAssertNil(Shown.signedSeconds(-Shown.Kind.seconds.ceiling - 1))
        XCTAssertEqual(Shown.bytes(0), "0B")
        XCTAssertEqual(Shown.bytes(1e18 + 1e12), Shown.mark)
    }

    func testIntegersGoThroughTheSameRule() {
        XCTAssertEqual(Shown.count(0), "0")
        XCTAssertEqual(Shown.count(12), "12")
        XCTAssertEqual(Shown.count(-1), Shown.mark)
        XCTAssertEqual(Shown.count(1_000_000_000), "1000000000")
        XCTAssertEqual(Shown.count(1_000_000_001), Shown.mark)
        XCTAssertEqual(Shown.count(Int.max), Shown.mark)
        XCTAssertEqual(Shown.count(Int.min), Shown.mark)
    }

    func testTheMemoryAndJobRamViewModelsShowTheMarkForBadValues() throws {
        var m = MemoryStats(total: UInt64.max / 4, app: UInt64.max / 4, wired: UInt64.max / 4, compressed: UInt64.max / 4, cached: UInt64.max / 4,
                            swapUsed: UInt64.max / 4, swapTotal: UInt64.max / 4, pressure: .normal, flow: nil, swappingNow: false)
        let spoken = MemoryNote.spoken(m)
        XCTAssertTrue(spoken.hasPrefix(Shown.mark + " used"), spoken)
        XCTAssertTrue(spoken.contains(Shown.mark), spoken)
        m.swappingNow = false
        XCTAssertEqual(MemoryNote.line(m), "swap " + Shown.mark)
        for bad in Self.invalid {
            var s = try Decoded.status(Data(contentsOf: ProFeaturesTests.fake.appendingPathComponent("status-pro-sample.json")))
            s.memFreeGB = bad
            XCTAssertNil(JobRam(s), "\(bad)")
            s.memFreeGB = 10; s.memTotalGB = bad
            XCTAssertNil(JobRam(s), "\(bad)")
        }
        var s = try Decoded.status(Data(contentsOf: ProFeaturesTests.fake.appendingPathComponent("status-pro-sample.json")))
        s.memFreeGB = 10; s.memTotalGB = 32; s.memReserveGB = -4
        let ram = try XCTUnwrap(JobRam(s))
        XCTAssertNil(ram.reserve)
        XCTAssertFalse(ram.spoken.contains("kept for you"))
        XCTAssertEqual(ram.value, "10")
        XCTAssertEqual(ram.sub, "of 32 GB")
    }

    func testPublishHelpPrintsUsage() throws {
        let script = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
            .appendingPathComponent("scripts/publish.sh")
        for flag in ["--help", "-h"] {
            let p = Process()
            p.executableURL = URL(fileURLWithPath: "/bin/bash")
            p.arguments = [script.path, flag]
            let out = Pipe()
            p.standardOutput = out
            p.standardError = Pipe()
            try p.run()
            p.waitUntilExit()
            let text = String(data: out.fileHandleForReading.readDataToEndOfFile(), encoding: .utf8) ?? ""
            XCTAssertEqual(p.terminationStatus, 0)
            XCTAssertTrue(text.contains("usage"), text)
            XCTAssertFalse(text.contains("set -e"), text)
        }
    }

    func testEveryDisplayFormatterShowsTheSameMarkForNonFiniteInput() {
        for bad in Self.bad {
            let all = [Shown.number(bad, .cores), Shown.cores(bad), Shown.corePhrase(bad), Shown.pointsPhrase(bad), Shown.count(bad), Shown.plain(bad, .gb),
                       Shown.gb(bad), Shown.gb(bad, unit: false), Shown.memoryMB(bad), Shown.bytes(bad), Shown.rate(bad), Shown.perSecond(bad),
                       Shown.percent(bad), Shown.percentPoints(bad), Shown.duration(bad)]
            XCTAssertEqual(Set(all), [Shown.mark], "\(bad)")
            XCTAssertEqual(Shown.fraction(bad), 0)
        }
    }
}
