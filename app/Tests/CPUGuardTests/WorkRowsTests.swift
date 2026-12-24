import XCTest
@testable import CPUGuard

final class WorkRowsTests: DecodingTestCase {
    private func status() throws -> GuardStatus {
        try Decoded.status(Data(contentsOf: GuardTests.fakeDir.appendingPathComponent("status-sample.json")))
    }

    private func procs() throws -> ProcsSnapshot {
        try Decoded.procs(Data(contentsOf: GuardTests.fakeDir.appendingPathComponent("procs-sample.json")))
    }

    func testOneRowPerLaneNoMatterHowManyPlacesItShowsUp() throws {
        let s = try status()
        let agents = [ProcsSnapshot.Agent(claudePid: 1, lane: "Jtools", cpu: 400)]
        let (rows, hidden) = WorkRows.build(status: s, agents: agents)
        XCTAssertEqual(rows.map(\.lane), ["Jtools", "cpu-guard", "beat-key"])
        XCTAssertEqual(Set(rows.map(\.id)).count, rows.count)
        let j = try XCTUnwrap(rows.first)
        XCTAssertEqual(j.running.map(\.ticket), ["t-17"], "running, in the line and in lanes: one row")
        XCTAssertEqual(j.extraJobs.map(\.ticket), ["t-18", "t-19"], "its waiting jobs ride under it")
        XCTAssertEqual(j.agents.map(\.claudePid), [1], "its agent is merged in, not a second row")
        XCTAssertEqual(j.settings?.cores, 4, "the settings live on that same row")
        XCTAssertTrue(hidden.isEmpty)
    }

    func testAWaitingOnlyLaneShowsItsHeadOnTheRowAndTheRestUnder() throws {
        let (rows, _) = WorkRows.build(status: try status(), agents: [])
        let b = try XCTUnwrap(rows.first { $0.lane == "beat-key" })
        XCTAssertTrue(b.running.isEmpty)
        XCTAssertEqual(b.head?.ticket, "t-21")
        XCTAssertTrue(b.extraJobs.isEmpty)
    }

    func testIdleLanesLeaveTheMainViewAndAgentOnlyLanesStay() throws {
        let one = try Decoded.status(Data(contentsOf: GuardTests.fakeDir.appendingPathComponent("status-idle-sample.json")))
        let agents = [ProcsSnapshot.Agent(claudePid: 7, lane: "beat-key", cpu: 120), ProcsSnapshot.Agent(claudePid: 8, folder: "~/x/scratch")]
        let (rows, hidden) = WorkRows.build(status: one, agents: agents)
        XCTAssertEqual(rows.map(\.id), ["Jtools", "beat-key", "claude-8"])
        XCTAssertEqual(hidden.map(\.name), ["cpu-guard"], "idle, no agent: only in Lanes and pool")
        XCTAssertTrue(rows[1].hasControls, "an agent's own row sets its lane's cores")
        XCTAssertFalse(rows[2].hasControls, "an agent with no lane has nothing to set")
        XCTAssertEqual(rows[2].name, "scratch")
    }

    func testTheProcsSampleMergesIntoTheStatusSample() throws {
        let (rows, _) = WorkRows.build(status: try status(), agents: try procs().agents)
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

    private func running(_ extra: String) throws -> GuardStatus.RunningJob {
        let json = #"{"version":"0.1.14","host":"h","pool":8,"cores_in_use":2,"load":[1,1,1],"lanes":[],"queue":[],"running":[{"ticket":"t-1","lane":"a","who":"","label":"","cores":2,"pids":[1],"since":"2026-12-12T10:00:00-08:00"\#(extra)}]}"#
        return try XCTUnwrap(try Decoded.status(Data(json.utf8)).running.first)
    }

    func testTheEngineSaysWhetherSettingsChanged() throws {
        XCTAssertEqual(try running(#","cores_changed":true"#).coresChanged, true)
        XCTAssertEqual(try running(#","lane_cores":4,"asked":2,"cores_changed":false"#).coresChanged, false)
        XCTAssertNil(try running("").coresChanged)
    }

    func testAFurtherLineAlwaysNamesItsJobAndNeverTwice() throws {
        var job = try running("")
        XCTAssertEqual(WorkRows.furtherFacts(job, shown: ["use", "cpu", "time"]), ["ticket", "use", "time"])
        XCTAssertEqual(WorkRows.furtherFacts(job, shown: ["use", "label", "ticket"]), ["ticket", "use", "label"])
        job.label = "unit tests"
        XCTAssertEqual(WorkRows.furtherFacts(job, shown: ["use", "memory", "procs"]), ["label", "use"])
        XCTAssertEqual(WorkRows.furtherFacts(job, shown: ["use", "label", "ticket"]), ["label", "use", "ticket"])
    }

    func testTheSpokenWordsSayWhatTheChipsSay() throws {
        XCTAssertEqual(JobText.chipWords(try running(""), status: nil, namesMac: true, now: Date()), [])
        let away = try running(#","how":"backfill","keeper":"polling","remote":{"peer":"sofia","cores":2,"phase":"returning"}"#)
        XCTAssertEqual(JobText.chipWords(away, status: nil, namesMac: false, now: Date()), ["on Sofia, copying back", "beside the line", "polling"])
    }

    func testFactsThatDoNotFitAreCutShortOrDroppedLastFirst() {
        let items: [(ideal: CGFloat, floor: CGFloat?)] = [(0, nil), (100, 60), (40, nil), (120, 60), (10, nil)]
        XCTAssertEqual(Fit.widths(items, in: 400, spacing: 8), [nil, 100, 40, 120, 10])
        XCTAssertEqual(Fit.widths(items, in: 230, spacing: 8), [nil, 96, 40, 60, 10], "text is cut short before a fact is dropped")
        XCTAssertEqual(Fit.widths(items, in: 180, spacing: 8), [nil, 64, 40, 60, nil], "the last fact goes first")
        XCTAssertEqual(Fit.widths(items, in: 70, spacing: 8), [nil, 70, nil, nil, nil])
        XCTAssertEqual(Fit.widths(items, in: 50, spacing: 8), [nil, 50, nil, nil, nil], "the first text stays while it can be read")
        XCTAssertEqual(Fit.widths(items, in: 29, spacing: 8), [nil, nil, nil, nil, nil], "a scrap of a text is left out whole")
        XCTAssertEqual(Fit.widths([(20, 60)], in: 24, spacing: 8), [20], "a text that fits whole stays however short")
        XCTAssertEqual(Fit.widths(items, in: 0, spacing: 8), [nil, nil, nil, nil, nil])
    }

    func testShortElapsed() {
        XCTAssertEqual(Elapsed.short(seconds: 42), "42s")
        XCTAssertEqual(Elapsed.short(seconds: 252), "4m")
        XCTAssertEqual(Elapsed.short(seconds: 3 * 3600 + 5), "3h")
        XCTAssertEqual(Elapsed.short(seconds: 2 * 86400), "2d")
    }

    private func status(running: [(lane: String, ticket: String, since: String)] = [], queue: [(lane: String, ticket: String, position: Int)] = [],
                        lanes: [String] = []) throws -> GuardStatus {
        func lane(_ n: String) -> String { #"{"name":"\#(n)","cores":2,"priority":"normal","door":"open","running":0,"waiting":0}"# }
        let names = Set(lanes + running.map(\.lane) + queue.map(\.lane)).sorted()
        let run = running.map { #"{"ticket":"\#($0.ticket)","lane":"\#($0.lane)","who":"","label":"","cores":2,"pids":[1],"since":"\#($0.since)"}"# }
        let wait = queue.map { #"{"ticket":"\#($0.ticket)","lane":"\#($0.lane)","who":"","label":"","position":\#($0.position),"blocked_by":"door closed","since":"2026-12-12T10:00:00-08:00"}"# }
        let json = #"{"version":"0.1.9","host":"h","pool":8,"cores_in_use":0,"load":[1,1,1],"lanes":[\#(names.map(lane).joined(separator: ","))],"running":[\#(run.joined(separator: ","))],"queue":[\#(wait.joined(separator: ","))]}"#
        return try Decoded.status(Data(json.utf8))
    }

    private let early = "2026-12-12T10:00:00-08:00"
    private let late = "2026-12-12T10:30:00-08:00"

    func testOrderIsRunningByStartThenWaitingByLinePositionThenIdleByName() throws {
        let s = try status(running: [("later", "t-2", late), ("first", "t-1", early)],
                           queue: [("third", "t-9", 7), ("next", "t-5", 2), ("later", "t-6", 3)])
        let agents = [ProcsSnapshot.Agent(claudePid: 5, lane: "zeta"), ProcsSnapshot.Agent(claudePid: 6, lane: "Alpha"),
                      ProcsSnapshot.Agent(claudePid: 4, folder: "~/x/mid")]
        let (rows, _) = WorkRows.build(status: s, agents: agents)
        XCTAssertEqual(rows.map(\.id), ["first", "later", "next", "third", "Alpha", "claude-4", "zeta"])
        XCTAssertEqual(rows.map(\.activity), [.working, .working, .needsYou, .needsYou, .idle, .idle, .idle])
    }

    func testChangingCPUNumbersNeverReordersRows() throws {
        let s = try status(running: [("b", "t-2", late), ("a", "t-1", early)], queue: [("d", "t-4", 4), ("c", "t-3", 3)])
        let pids = [("a", 10), ("b", 11), ("c", 12), ("d", 13), ("e", 14), ("f", 15)]
        var seen = Set<[String]>()
        var generator = SystemRandomNumberGenerator()
        for _ in 0..<200 {
            let cpus = (0..<pids.count).map { _ in Double.random(in: 0...1200, using: &generator) }
            var agents = zip(pids, cpus).map { ProcsSnapshot.Agent(claudePid: $0.0.1, lane: $0.0.0, cpu: $0.1) }
            agents.shuffle(using: &generator)
            seen.insert(WorkRows.build(status: s, agents: agents).rows.map(\.id))
        }
        XCTAssertEqual(seen, [["a", "b", "c", "d", "e", "f"]], "CPU numbers and input order never move a row")
    }

    func testARowMovesOnlyWhenItsStateChanges() throws {
        let before = try status(running: [("a", "t-1", early)], queue: [("b", "t-2", 1)])
        XCTAssertEqual(WorkRows.build(status: before, agents: []).rows.map(\.id), ["a", "b"])
        let aDone = try status(running: [], queue: [("b", "t-2", 1), ("a", "t-3", 2)])
        XCTAssertEqual(WorkRows.build(status: aDone, agents: []).rows.map(\.id), ["b", "a"], "a finished and re-joined the line behind b")
        let bStarts = try status(running: [("b", "t-2", late)], queue: [("a", "t-3", 1)])
        XCTAssertEqual(WorkRows.build(status: bStarts, agents: []).rows.map(\.activity), [.working, .needsYou])
    }

    func testARunningLanesWaitingJobsDoNotMoveItAmongTheWaiting() throws {
        let s = try status(running: [("a", "t-1", early)], queue: [("a", "t-2", 1), ("z", "t-3", 2)])
        let rows = WorkRows.build(status: s, agents: []).rows
        XCTAssertEqual(rows.map(\.id), ["a", "z"])
        XCTAssertEqual(rows[0].extraJobs.map(\.ticket), ["t-2"])
    }

    func testStartTimeTiesBreakByTicketNumberAndAgentsInARowByPid() throws {
        let s = try status(running: [("x", "t-10", early), ("y", "t-9", early)])
        let agents = [ProcsSnapshot.Agent(claudePid: 30, lane: "x", cpu: 900), ProcsSnapshot.Agent(claudePid: 20, lane: "x", cpu: 1)]
        let rows = WorkRows.build(status: s, agents: agents).rows
        XCTAssertEqual(rows.map(\.id), ["y", "x"], "t-9 before t-10, numerically")
        XCTAssertEqual(rows[1].agents.map(\.claudePid), [20, 30])
    }

    func testAnUnreadableStartTimeListsLastAmongRunningAndIsLogged() throws {
        let s = try status(running: [("broken", "t-1", "not a time"), ("fine", "t-2", late)])
        XCTAssertEqual(WorkRows.build(status: s, agents: []).rows.map(\.id), ["fine", "broken"])
        let log = try String(contentsOf: AppLog.shared.fileURL)
        XCTAssertTrue(log.contains("running job t-1 on broken has an unreadable start time"))
    }

    func testEveryRunningJobOfALaneIsKeptAndNothingIsLogged() throws {
        let lane = "many-\(UUID().uuidString)"
        let s = try status(running: [(lane, "t-12", late), (lane, "t-9", early), (lane, "t-10", early)], queue: [(lane, "t-13", 1)])
        AppLog.shared.info("rows", "before \(lane)")
        let before = try String(contentsOf: AppLog.shared.fileURL)
        XCTAssertTrue(before.contains("before \(lane)"), "the log is readable and written at once")
        let rows = WorkRows.build(status: s, agents: []).rows
        XCTAssertEqual(try String(contentsOf: AppLog.shared.fileURL), before)
        XCTAssertEqual(rows.map(\.id), [lane])
        XCTAssertEqual(rows[0].running.map(\.ticket), ["t-9", "t-10", "t-12"], "oldest first, same start by ticket number")
        XCTAssertEqual(rows[0].lead?.ticket, "t-9")
        XCTAssertEqual(rows[0].moreRunning.map(\.ticket), ["t-10", "t-12"])
        XCTAssertEqual(rows[0].activity, .working)
        XCTAssertNil(rows[0].head)
        XCTAssertEqual(rows[0].extraJobs.map(\.ticket), ["t-13"])
    }

    func testALaneSortsByItsOldestRunningJob() throws {
        let s = try status(running: [("a", "t-3", late), ("b", "t-2", "2026-12-12T10:15:00-08:00"), ("a", "t-1", early)])
        XCTAssertEqual(WorkRows.build(status: s, agents: []).rows.map(\.id), ["a", "b"])
    }

    func testIdleLanesAreInFixedNameOrder() throws {
        let s = try status(lanes: ["zed", "Beta", "alpha"])
        XCTAssertEqual(WorkRows.build(status: s, agents: []).hiddenLanes.map(\.name), ["alpha", "Beta", "zed"])
    }

    func testAHeldJobBlockedByMemoryReadsMemoryPressure() throws {
        let json = #"{"version":"0.1.9","host":"h","pool":8,"cores_in_use":0,"load":[1,1,1],"lanes":[],"running":[],"queue":[{"ticket":"t-1","lane":"a","who":"","label":"","position":1,"blocked_by":"memory","since":"2026-12-12T10:00:00-08:00"}]}"#
        let s = try Decoded.status(Data(json.utf8))
        XCTAssertEqual(try XCTUnwrap(s.queue.first).why, "memory pressure")
    }

    func testStepperAlwaysShowsTheRealValueAndOnePressLandsInRange() {
        let range = 4...16
        XCTAssertEqual(CoreStepper.stepTarget(2, in: range, by: -1), nil, "below the range: only plus")
        XCTAssertEqual(CoreStepper.stepTarget(2, in: range, by: 1), 4, "the first plus sets the min")
        XCTAssertEqual(CoreStepper.stepTarget(40, in: range, by: 1), nil, "above the range: only minus")
        XCTAssertEqual(CoreStepper.stepTarget(40, in: range, by: -1), 16, "the first minus sets the max")
        XCTAssertEqual(CoreStepper.stepTarget(8, in: range, by: 1), 9)
        XCTAssertEqual(CoreStepper.stepTarget(8, in: range, by: -1), 7)
        XCTAssertNil(CoreStepper.stepTarget(16, in: range, by: 1))
        XCTAssertNil(CoreStepper.stepTarget(4, in: range, by: -1))
        XCTAssertEqual(CoreStepper.stepTarget(15, in: range, by: 5), 16, "a step that overshoots lands on the end")
    }

    func testTheLinkCapStepperMatchesTheCLIsRangeAndStepsFromTen() {
        XCTAssertEqual(GuardStatus.Link.capRange, 1...75)
        let range = GuardStatus.Link.capRange
        XCTAssertEqual(Shown.count(10), "10")
        XCTAssertEqual(CoreStepper.stepTarget(10, in: range, by: 5), 15)
        XCTAssertEqual(CoreStepper.stepTarget(10, in: range, by: -5), 5)
        XCTAssertEqual(CoreStepper.stepTarget(5, in: range, by: -5), 1)
        XCTAssertNil(CoreStepper.stepTarget(1, in: range, by: -5))
        XCTAssertEqual(CoreStepper.stepTarget(90, in: range, by: -5), 75)
        XCTAssertEqual(CoreStepper.stepTarget(0, in: range, by: 5), 1)
    }

    func testTheLinkCapReadsOneFiveTen() {
        let range = GuardStatus.Link.capRange
        let up = [1, 5, 10, 15]
        var v = 1
        var seen = [v]
        for _ in 0..<3 { v = CoreStepper.stepTarget(v, in: range, by: 5) ?? v; seen.append(v) }
        XCTAssertEqual(seen, up)
        XCTAssertEqual(CoreStepper.stepTarget(7, in: range, by: -5), 5)
        XCTAssertEqual(CoreStepper.stepTarget(3, in: range, by: -5), 1)
        XCTAssertEqual(CoreStepper.stepTarget(73, in: range, by: 5), 75)
    }

    func testBothSteppersSayWhenTheValueIsOutsideItsRange() {
        let cores = CoreStepper.display(4, range: 1...2, unit: nil)
        XCTAssertTrue(cores.outside)
        XCTAssertEqual(cores.text, "4 (max 2)")
        let low = CoreStepper.display(1, range: 4...16, unit: nil)
        XCTAssertEqual(low.text, "1 (min 4)")
        let cap = CoreStepper.display(90, range: GuardStatus.Link.capRange, unit: "%")
        XCTAssertEqual(cap.text, "90 % (max 75 %)")
        XCTAssertFalse(CoreStepper.display(8, range: 4...16, unit: nil).outside)
        XCTAssertEqual(CoreStepper.display(8, range: 4...16, unit: nil).text, "8")
        let ram = MemSteps.display(64, total: 32)
        XCTAssertTrue(ram.outside)
        XCTAssertEqual(ram.text, "64 GB (max 32 GB)")
        XCTAssertFalse(MemSteps.display(16, total: 32).outside)
        XCTAssertFalse(MemSteps.display(nil, total: 32).outside)
    }
}
