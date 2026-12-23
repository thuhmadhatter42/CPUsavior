import XCTest
@testable import CPUGuard

@MainActor
final class PaceTests: XCTestCase {
    func testTheOpenWindowKeepsTheChosenRate() {
        for s in AppPrefs.refreshChoices { XCTAssertEqual(Pace.status(chosen: s, open: true), s) }
        XCTAssertEqual(Pace.procs(open: true), House.procsPollSeconds)
    }

    func testTheClosedWindowReadsSlowerAndNeverFasterThanChosen() {
        for s in AppPrefs.refreshChoices { XCTAssertEqual(Pace.status(chosen: s, open: false), 5) }
        XCTAssertEqual(Pace.status(chosen: 8, open: false), 8)
        XCTAssertGreaterThan(Pace.procs(open: false), Pace.procs(open: true))
    }

    func testAClosedWindowStillCatchesAHotAgent() {
        let gap = 2 * Pace.procs(open: false)
        var t = HotTracker()
        let t0 = Date(timeIntervalSince1970: 1_000_000)
        let busy = ProcsSnapshot.Agent(claudePid: 1, lane: "a", cpu: 900, ungatedCPU: 900)
        for i in 0...3 { t.step([busy], laneCores: { _ in 4 }, at: t0 + Double(i) * gap) }
        XCTAssertTrue(t.isHot(1, at: t0 + 3 * gap), "one skipped read never restarts the streak")
    }
}
