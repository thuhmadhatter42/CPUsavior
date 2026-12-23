import XCTest
@testable import CPUGuard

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
        XCTAssertLessThan(Pace.procs(open: false) + 3, HotTracker.maxGap)
    }
}
