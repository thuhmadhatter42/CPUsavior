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

    func testEveryDisplayFormatterShowsTheSameMarkForNonFiniteInput() {
        for bad in Self.bad {
            let all = [Shown.number(bad), Shown.cores(bad), Shown.corePhrase(bad), Shown.pointsPhrase(bad), Shown.count(bad), Shown.plain(bad),
                       Shown.gb(bad), Shown.gb(bad, unit: false), Shown.memoryMB(bad), Shown.bytes(bad), Shown.rate(bad), Shown.perSecond(bad),
                       Shown.percent(bad), Shown.percentPoints(bad), Shown.duration(bad)]
            XCTAssertEqual(Set(all), [Shown.mark], "\(bad)")
            XCTAssertEqual(Shown.fraction(bad), 0)
        }
    }
}
