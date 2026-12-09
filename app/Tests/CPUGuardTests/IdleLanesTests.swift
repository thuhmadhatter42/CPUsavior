import XCTest
@testable import CPUGuard

/// The idle/active split of the lane list, and the remembered open/closed state of the "Idle (n)" row.
@MainActor
final class IdleLanesTests: XCTestCase {
    private var suite: String!
    private var defaults: UserDefaults!

    override func setUp() async throws {
        suite = "IdleLanesTests.\(UUID().uuidString)"
        defaults = UserDefaults(suiteName: suite)
    }

    override func tearDown() async throws { defaults.removePersistentDomain(forName: suite) }

    private let lanes: [GuardStatus.Lane] = [
        .init(name: "idle-a", cores: 2, running: 0, waiting: 0),
        .init(name: "runs", cores: 2, running: 1, waiting: 0),
        .init(name: "idle-b", cores: 2, running: 0, waiting: 0),
        .init(name: "waits", cores: 2, running: 0, waiting: 2),
        .init(name: "both", cores: 2, running: 1, waiting: 1),
    ]

    func testSplitIsRunningPlusWaitingZero() {
        let (active, idle) = GuardStatus.split(lanes)
        XCTAssertEqual(active.map(\.name), ["runs", "waits", "both"])
        XCTAssertEqual(idle.map(\.name), ["idle-a", "idle-b"], "CLI order kept")
        XCTAssertEqual(active.count + idle.count, lanes.count, "nothing is dropped")
    }

    func testAllIdleAndNoLanes() {
        let (a, i) = GuardStatus.split(lanes.filter(\.isIdle))
        XCTAssertTrue(a.isEmpty)
        XCTAssertEqual(i.count, 2)
        let (a0, i0) = GuardStatus.split([])
        XCTAssertTrue(a0.isEmpty && i0.isEmpty)
    }

    func testAClosedDoorWithNothingQueuedIsStillIdle() {
        XCTAssertTrue(GuardStatus.Lane(name: "x", cores: 2, door: "closed").isIdle)
        XCTAssertFalse(GuardStatus.Lane(name: "x", cores: 2, door: "closed", waiting: 1).isIdle)
    }

    func testTheSampleSplit() throws {
        let s = try GuardStatus.decode(Data(contentsOf: GuardTests.fakeDir.appendingPathComponent("status-sample.json")))
        let (active, idle) = GuardStatus.split(s.lanes)
        XCTAssertEqual(active.map(\.name), ["Jtools", "cpu-guard", "beat-key"])
        XCTAssertTrue(idle.isEmpty)
        let one = try GuardStatus.decode(Data(contentsOf: GuardTests.fakeDir.appendingPathComponent("status-idle-sample.json")))
        let (a2, i2) = GuardStatus.split(one.lanes)
        XCTAssertEqual(a2.map(\.name), ["Jtools"])
        XCTAssertEqual(i2.map(\.name), ["beat-key", "cpu-guard"])
    }

    func testExpandedStateIsRememberedAndDefaultsClosed() {
        let s = IdleLanesState(defaults: defaults)
        XCTAssertFalse(s.expanded)
        XCTAssertNil(defaults.object(forKey: IdleLanesState.key), "nothing saved until clicked")
        s.toggle()
        XCTAssertTrue(s.expanded)
        XCTAssertEqual(defaults.object(forKey: IdleLanesState.key) as? Bool, true)
        XCTAssertTrue(IdleLanesState(defaults: defaults).expanded, "the next launch")
        s.toggle()
        XCTAssertFalse(IdleLanesState(defaults: defaults).expanded)
    }

    func testUnreadableStoredValueMeansClosed() {
        defaults.set("banana", forKey: IdleLanesState.key)
        XCTAssertFalse(IdleLanesState(defaults: defaults).expanded)
    }
}
