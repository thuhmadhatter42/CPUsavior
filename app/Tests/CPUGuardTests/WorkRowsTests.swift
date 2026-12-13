import XCTest
@testable import CPUGuard

final class WorkRowsTests: XCTestCase {
    private func status() throws -> GuardStatus {
        try GuardStatus.decode(Data(contentsOf: GuardTests.fakeDir.appendingPathComponent("status-sample.json")))
    }

    private func procs() throws -> ProcsSnapshot {
        try ProcsSnapshot.decode(Data(contentsOf: GuardTests.fakeDir.appendingPathComponent("procs-sample.json")))
    }

    func testOneRowPerLaneNoMatterHowManyPlacesItShowsUp() throws {
        let s = try status()
        let agents = [ProcsSnapshot.Agent(claudePid: 1, lane: "Jtools", cpu: 400)]
        let (rows, hidden) = WorkRows.build(status: s, agents: agents)
        XCTAssertEqual(rows.map(\.lane), ["Jtools", "cpu-guard", "beat-key"])
        XCTAssertEqual(Set(rows.map(\.id)).count, rows.count)
        let j = try XCTUnwrap(rows.first)
        XCTAssertEqual(j.running?.ticket, "t-17", "running, in the line and in lanes: one row")
        XCTAssertEqual(j.extraJobs.map(\.ticket), ["t-18", "t-19"], "its waiting jobs ride under it")
        XCTAssertEqual(j.agents.map(\.claudePid), [1], "its agent is merged in, not a second row")
        XCTAssertEqual(j.settings?.cores, 4, "the settings live on that same row")
        XCTAssertTrue(hidden.isEmpty)
    }

    func testAWaitingOnlyLaneShowsItsHeadOnTheRowAndTheRestUnder() throws {
        let (rows, _) = WorkRows.build(status: try status(), agents: [])
        let b = try XCTUnwrap(rows.first { $0.lane == "beat-key" })
        XCTAssertNil(b.running)
        XCTAssertEqual(b.head?.ticket, "t-21")
        XCTAssertTrue(b.extraJobs.isEmpty)
    }

    func testIdleLanesLeaveTheMainViewAndAgentOnlyLanesStay() throws {
        let one = try GuardStatus.decode(Data(contentsOf: GuardTests.fakeDir.appendingPathComponent("status-idle-sample.json")))
        let agents = [ProcsSnapshot.Agent(claudePid: 7, lane: "beat-key", cpu: 120), ProcsSnapshot.Agent(claudePid: 8, folder: "~/x/scratch")]
        let (rows, hidden) = WorkRows.build(status: one, agents: agents)
        XCTAssertEqual(rows.map(\.id), ["Jtools", "beat-key", "claude-8"])
        XCTAssertEqual(hidden.map(\.name), ["cpu-guard"], "idle, no agent: only in Lanes and pool")
        XCTAssertTrue(rows[1].hasControls, "an agent's own row sets its lane's cores")
        XCTAssertFalse(rows[2].hasControls, "an agent with no lane has nothing to set")
        XCTAssertEqual(rows[2].name, "scratch")
    }

    func testTheProcsSampleMergesIntoTheStatusSample() throws {
        let (rows, _) = WorkRows.build(status: try status(), agents: try procs().sortedAgents)
        XCTAssertEqual(rows.filter { $0.lane == "Jtools" }.count, 1)
        XCTAssertEqual(rows.map(\.lane), ["Jtools", "cpu-guard", "beat-key", "CPUsavior"])
        XCTAssertEqual(rows.first { $0.lane == "Jtools" }?.cpu, 396)
    }

    func testNoStatusYetStillListsAgents() {
        let (rows, hidden) = WorkRows.build(status: nil, agents: [ProcsSnapshot.Agent(claudePid: 3, lane: "a")])
        XCTAssertEqual(rows.map(\.lane), ["a"])
        XCTAssertNil(rows[0].settings)
        XCTAssertTrue(hidden.isEmpty)
    }

    func testTheChangedBadgeRule() throws {
        let job = try XCTUnwrap(try status().running.first)
        XCTAssertEqual(job.cores, 4)
        XCTAssertFalse(WorkRows.changedSinceStart(job, laneCores: 4, pool: 8))
        XCTAssertTrue(WorkRows.changedSinceStart(job, laneCores: 6, pool: 8), "cores raised after it went in")
        XCTAssertTrue(WorkRows.changedSinceStart(job, laneCores: 2, pool: 8))
        XCTAssertFalse(WorkRows.changedSinceStart(job, laneCores: 12, pool: 4), "the engine caps at the pool: it got all it could")
        XCTAssertTrue(WorkRows.changedSinceStart(job, laneCores: 12, pool: 6), "the pool grew: its next run gets 6")
        XCTAssertFalse(WorkRows.changedSinceStart(job, laneCores: nil, pool: 8), "lane cores not known: no badge on a guess")
        XCTAssertEqual(WorkRows.admittedCores(laneCores: 0, pool: 8), 1)
    }

    func testShortElapsed() {
        XCTAssertEqual(Elapsed.short(seconds: 42), "42s")
        XCTAssertEqual(Elapsed.short(seconds: 252), "4m")
        XCTAssertEqual(Elapsed.short(seconds: 3 * 3600 + 5), "3h")
        XCTAssertEqual(Elapsed.short(seconds: 2 * 86400), "2d")
    }
}
