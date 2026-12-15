import XCTest
@testable import CPUGuard

/// The Agents section (plan §9): the procs contract decodes to the schema (error key first), the hot rule (30 s over the lane's cores,
/// ungated only), what a hot row says and offers, what Gate this and Auto run, the "load" reason, and real round trips
/// through the fake CLI (rule add, pool auto, an older CLI with no procs).
final class AgentsTests: XCTestCase {
    var fakeCLI: String { GuardTests.fakeDir.appendingPathComponent("cpu-guard").path }
    func procsSample() throws -> ProcsSnapshot {
        try ProcsSnapshot.decode(Data(contentsOf: GuardTests.fakeDir.appendingPathComponent("procs-sample.json")))
    }

    // MARK: the contract

    func testProcsSampleDecodes() throws {
        let p = try procsSample()
        XCTAssertEqual(p.logicalCPUs, 10)
        XCTAssertEqual(p.load, [12.4, 9.8, 7.2])
        XCTAssertEqual(p.agents.map(\.lane), ["CPUsavior", "Jtools"])
        let hot = p.agents[0]
        XCTAssertEqual(hot.claudePid, 31515)
        XCTAssertEqual(hot.ungatedCPU, 812)
        XCTAssertEqual(hot.top.first?.comm, "Google Chrome")
        XCTAssertEqual(hot.top.first?.pid, 40112)
        XCTAssertEqual(hot.top.first?.count, 80)
        XCTAssertNil(hot.top.first?.gateRule)
        XCTAssertEqual(hot.top.filter(\.isAgentRuntime).map(\.comm), ["claude"])
        XCTAssertEqual(p.agents[1].gatedCPU, 380, "the calm agent's build runs inside the line: not in top")
        XCTAssertEqual(p.agents[1].top.map(\.comm), ["claude", "zsh"])
        XCTAssertEqual(p.other.map(\.comm), ["WindowServer", "mds_stores"])
    }

    /// The CLI's own frozen sample (docs/procs-sample.json) reads.
    func testTheEnginesSampleDecodes() throws {
        let p = try ProcsSnapshot.decode(Data(contentsOf: SchemaTests.docs.appendingPathComponent("procs-sample.json")))
        XCTAssertEqual(p.agents.first?.top.map(\.gateRule), [nil, "builtin:browser", nil])
        XCTAssertEqual(p.agents.first?.rssMB, 2900)
        XCTAssertEqual(ProcText.tail(p.agents[0].folder), "10-dev/CPUsavior")
        XCTAssertEqual(p.agents[1].top.first?.kind, "custom")
    }

    /// The schema's required keys are required: a missing one is a decode failure, never a made-up default.
    func testAMissingRequiredKeyIsADecodeError() throws {
        let good = #"{"at":"t","logical_cpus":4,"load":[1,1,1],"agents":[{"claude_pid":7,"folder":"","lane":"","cpu":300,"rss_mb":1,"procs":2,"gated_cpu":100,"ungated_cpu":200,"top":[{"pid":8,"comm":"make","count":2,"cpu":200,"rss_mb":1,"kind":null,"gate_rule":null}]}],"other":[],"extra":true}"#
        let p = try ProcsSnapshot.decode(Data(good.utf8))
        XCTAssertEqual(p.agents[0].ungatedCPU, 200)
        XCTAssertEqual(p.agents[0].name, "claude 7", "no lane, no folder: the pid")
        for drop in [#""ungated_cpu":200,"#, #""pid":8,"#, #","kind":null"#, #","gate_rule":null"#, #""logical_cpus":4,"#, #","other":[]"#] {
            let bad = good.replacingOccurrences(of: drop, with: "")
            XCTAssertNotEqual(bad, good, drop)
            XCTAssertThrowsError(try ProcsSnapshot.decode(Data(bad.utf8)), "without \(drop)")
        }
    }

    /// On failure the CLI exits 0 and prints {"error": "..."}: the app reports the CLI's words, not "does not read".
    func testTheCLIsErrorDocumentIsItsMessage() {
        XCTAssertThrowsError(try ProcsSnapshot.decode(Data(#"{"error":"ps failed"}"#.utf8))) { e in
            XCTAssertEqual(e as? ProcsSnapshot.Reported, .init(message: "ps failed"))
        }
        withFake(["FAKE_CPU_GUARD_PROCS_ERROR": "ps failed"]) { cli, _ in
            guard case let .failure(e) = cli.procs() else { return XCTFail("should fail") }
            XCTAssertEqual(e, .reported(cli.display(.procs), "ps failed"))
            XCTAssertEqual(e.description, cli.display(.procs) + " reported: ps failed")
        }
    }

    func testNotTheProcsDocumentIsAnError() {
        XCTAssertThrowsError(try ProcsSnapshot.decode(Data(#"{"pool":8}"#.utf8)))
        XCTAssertThrowsError(try ProcsSnapshot.decode(Data("usage: cpu-guard".utf8)))
    }

    func testTexts() {
        XCTAssertEqual(ProcText.cores(380), "3.8 cores")
        XCTAssertEqual(ProcText.cores(-5), "0.0 cores")
        XCTAssertEqual(ProcText.memory(2900), "2.8 GB")
        XCTAssertEqual(ProcText.memory(640.4), "640 MB")
        XCTAssertEqual(ProcText.tail("/Users/x/dev/Jtools/Jtools"), "Jtools/Jtools")
        XCTAssertEqual(ProcText.tail("~/goat-arc/…/10-dev/CPUsavior", parts: 1), "CPUsavior")
        XCTAssertEqual(ProcText.tail(""), "")
        XCTAssertEqual(ProcsSnapshot.Agent(claudePid: 9, folder: "~/dev/beat-key").name, "beat-key")
    }

    // MARK: the hot rule

    private func agent(_ ungated: Double, lane: String = "L", pid: Int = 1) -> ProcsSnapshot.Agent {
        .init(claudePid: pid, lane: lane, cpu: ungated, ungatedCPU: ungated)
    }

    func testHotOnlyAfterThirtySecondsOver() {
        var t = HotTracker()
        let t0 = Date(timeIntervalSince1970: 1_000_000)
        for i in 0..<10 {                       // 0 … 27 s
            t.step([agent(450)], laneCores: { _ in 4 }, at: t0 + Double(i * 3))
            XCTAssertFalse(t.isHot(1, at: t0 + Double(i * 3)), "at \(i * 3) s")
        }
        t.step([agent(450)], laneCores: { _ in 4 }, at: t0 + 30)
        XCTAssertTrue(t.isHot(1, at: t0 + 30))
    }

    func testTheLineIsLaneCoresTimesHundredAndStrictlyAbove() {
        XCTAssertFalse(HotTracker.over(ungatedCPU: 400, laneCores: 4))
        XCTAssertTrue(HotTracker.over(ungatedCPU: 400.1, laneCores: 4))
        XCTAssertTrue(HotTracker.over(ungatedCPU: 250, laneCores: 2))
        XCTAssertFalse(HotTracker.over(ungatedCPU: 250, laneCores: 3))
    }

    func testOneReadingUnderTheLineStartsAgain() {
        var t = HotTracker()
        let t0 = Date(timeIntervalSince1970: 1_000_000)
        t.step([agent(900)], laneCores: { _ in 4 }, at: t0)
        t.step([agent(900)], laneCores: { _ in 4 }, at: t0 + 15)
        t.step([agent(100)], laneCores: { _ in 4 }, at: t0 + 18)
        t.step([agent(900)], laneCores: { _ in 4 }, at: t0 + 21)
        t.step([agent(900)], laneCores: { _ in 4 }, at: t0 + 30)
        XCTAssertFalse(t.isHot(1, at: t0 + 30), "the streak started again at 21 s")
        t.step([agent(900)], laneCores: { _ in 4 }, at: t0 + 51)
        XCTAssertFalse(t.isHot(1, at: t0 + 51), "a 21 s gap: no reading in between, so it starts again")
        for s in stride(from: 54.0, through: 81, by: 3) { t.step([agent(900)], laneCores: { _ in 4 }, at: t0 + s) }
        XCTAssertTrue(t.isHot(1, at: t0 + 81))
        XCTAssertFalse(t.isHot(1, at: t0 + 95), "no reading for 14 s: not called hot on old data")
    }

    func testNoKnownLaneCoresNoLineNeverHot() {
        var t = HotTracker()
        let t0 = Date(timeIntervalSince1970: 1_000_000)
        for s in stride(from: 0.0, through: 60, by: 3) { t.step([agent(900)], laneCores: { _ in nil }, at: t0 + s) }
        XCTAssertFalse(t.isHot(1, at: t0 + 60), "no cores known for its lane: no line to be over")
    }

    func testGatedCPUDoesNotCountAndLaneCoresComeFromTheLane() {
        var t = HotTracker()
        let t0 = Date(timeIntervalSince1970: 1_000_000)
        let building = ProcsSnapshot.Agent(claudePid: 1, lane: "big", cpu: 900, gatedCPU: 880, ungatedCPU: 20)   // its own gated build
        let small = agent(300, lane: "small", pid: 2)
        let cores: (String) -> Int = { $0 == "small" ? 2 : 8 }
        for s in stride(from: 0.0, through: 30, by: 3) { t.step([building, small], laneCores: cores, at: t0 + s) }
        XCTAssertFalse(t.isHot(1, at: t0 + 30), "900% but 880 of it inside the line")
        XCTAssertTrue(t.isHot(2, at: t0 + 30), "300% ungated on a 2-core lane")
        t.step([building], laneCores: cores, at: t0 + 33)
        XCTAssertFalse(t.isHot(2, at: t0 + 33), "gone from the reading: gone from the streaks")
    }

    // MARK: what a hot row says

    func testAdviceNamesTheBiggestGroupOutsideTheLine() throws {
        let p = try procsSample()
        let a = try XCTUnwrap(HotAdvice.make(p.agents[0]))
        XCTAssertEqual(a.comm, "Google Chrome")
        XCTAssertEqual(a.action, .gate)
        XCTAssertEqual(a.line, "80 Google Chrome, 7.4 cores, outside the line")
        XCTAssertNil(HotAdvice.make(.init(claudePid: 1, cpu: 500)), "no groups: no advice")
    }

    /// The contract: suggest gating only groups whose kind is not agent-runtime. Claude Code itself is never named.
    func testClaudeItselfIsNeverOfferedForGating() throws {
        let p = try procsSample()
        XCTAssertEqual(HotAdvice.make(p.agents[1])?.comm, "zsh", "claude (15.6%) is bigger, but it is the agent's own runtime")
        let mcp = ProcsSnapshot.Group(pid: 2, comm: "node", count: 4, cpu: 900, kind: "agent-runtime")
        XCTAssertNil(HotAdvice.make(.init(claudePid: 1, cpu: 900, ungatedCPU: 900, top: [mcp])), "only its runtime: nothing to offer")
    }

    func testARuleThatExistsButDidNotCatchItIsEscaped() {
        let g = ProcsSnapshot.Group(pid: 5, comm: "Google Chrome", count: 80, cpu: 740, kind: "browser", gateRule: "builtin:browser")
        let a = ProcsSnapshot.Agent(claudePid: 1, cpu: 740, ungatedCPU: 740, top: [g])
        let adv = HotAdvice.make(a)
        XCTAssertEqual(adv?.action, .escaped)
        XCTAssertEqual(adv?.line, "80 Google Chrome, 7.4 cores, escaped the line")
        XCTAssertEqual(adv?.note, "Started before CPU Savior or via a wrapper.")
        XCTAssertEqual(HotAdvice.make(a, gatedHere: ["Google Chrome"])?.action, .gatedHere)
    }

    func testGateRequest() throws {
        let p = try procsSample()
        let adv = try XCTUnwrap(HotAdvice.make(p.agents[0]))
        let g = GateRequest(agent: p.agents[0], advice: adv)
        XCTAssertEqual(g.command.arguments, ["rule", "add", "--comm", "Google Chrome", "--label", "CPU Savior: 80 seen in CPUsavior at 7.4 cores"])
        XCTAssertEqual(g.title, "Gate Google Chrome?")
        XCTAssertTrue(g.body.contains("Future runs of Google Chrome will wait in line"))
        XCTAssertTrue(g.body.contains("Nothing running is touched: the 80 running now keep going."))
        XCTAssertFalse(g.body.lowercased().contains("kill"))
    }

    func testCommands() {
        XCTAssertEqual(GuardCommand.procs.arguments, ["procs", "--json"])
        XCTAssertEqual(GuardCommand.poolAuto.arguments, ["pool", "auto"])
        XCTAssertEqual(GuardCommand.ruleAdd(comm: "node", label: "").arguments, ["rule", "add", "--comm", "node"])
        XCTAssertTrue(GuardCommand.procs.isRead)
        XCTAssertFalse(GuardCommand.poolAuto.isRead)
        XCTAssertEqual(GuardCommand.procs.timeout, 6)
        XCTAssertEqual(GuardCommand.ruleAdd(comm: "x", label: "y").timeout, 12)
    }

    // MARK: status additions: pool auto, the load gate

    func testStatusWithPoolAutoAndALoadReason() throws {
        let s = try GuardStatus.decode(Data(contentsOf: GuardTests.fakeDir.appendingPathComponent("status-load-sample.json")))
        XCTAssertEqual(s.poolMode, "auto")
        XCTAssertEqual(s.poolAuto, true)
        XCTAssertEqual(s.poolCalculated, 10)
        XCTAssertEqual(s.loadLimit, 11)
        let head = try XCTUnwrap(s.queue.first)
        XCTAssertEqual(head.blockedBy, "load")
        XCTAssertEqual(head.why, "load high")
        XCTAssertEqual(s.reason(head), "CPU 75% busy, the load gate waits at 11%", "the CLI's own words come first")
        XCTAssertEqual(s.reason(s.queue[1]), "behind CPUsavior (t-22, #1)")
        var bare = head; bare.reason = nil
        XCTAssertEqual(s.reason(bare), "CPU 75% busy, waits at 11%", "an older CLI sends no reason: CPU busy, never the load average")
        var noLimit = s; noLimit.loadLimit = nil
        XCTAssertEqual(noLimit.reason(bare), "CPU 75% busy")
        var half = s; half.loadLimit = 10.5
        XCTAssertEqual(half.reason(bare), "CPU 75% busy, waits at 10.5%")
        var noCPU = s; noCPU.cpuIdle = nil
        XCTAssertEqual(noCPU.reason(bare), "CPU busy, waits at 11%")
        let old = try GuardStatus.decode(Data(GuardTests.planExample.utf8))
        XCTAssertNil(old.poolAuto, "an older CLI sends none of the three")
        XCTAssertNil(old.poolMode)
        XCTAssertNil(old.poolCalculated)
        XCTAssertNil(old.loadLimit)
    }

    // MARK: round trips through the fake CLI

    private func withFake(_ env: [String: String] = [:], _ body: (GuardCLI, URL) throws -> Void) rethrows {
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent("fake-cpu-guard-\(UUID().uuidString)")
        setenv("FAKE_CPU_GUARD_DIR", dir.path, 1)
        for (k, v) in env { setenv(k, v, 1) }
        defer {
            unsetenv("FAKE_CPU_GUARD_DIR"); for k in env.keys { unsetenv(k) }
            try? FileManager.default.removeItem(at: dir)
        }
        try body(GuardCLI(path: fakeCLI), dir)
    }

    func testFakeProcsRuleAddAndPoolAuto() throws {
        try withFake(["FAKE_CPU_GUARD_SAMPLE": GuardTests.fakeDir.appendingPathComponent("status-load-sample.json").path]) { cli, dir in
            guard case let .success(p) = cli.procs() else { return XCTFail("procs failed") }
            XCTAssertEqual(p.agents.count, 2)
            let adv = try XCTUnwrap(HotAdvice.make(p.agents[0]))
            guard case let .success(r) = cli.run(GateRequest(agent: p.agents[0], advice: adv).command) else { return XCTFail("rule add failed") }
            XCTAssertTrue(r.stderr.contains("rule added"))
            guard case let .success(after) = cli.procs() else { return XCTFail("procs failed") }
            XCTAssertEqual(after.agents[0].top[0].gateRule, "custom:r-1")
            XCTAssertEqual(after.agents[0].top[0].kind, "custom")
            XCTAssertEqual(HotAdvice.make(after.agents[0])?.action, .escaped, "the 80 already running still run outside the line")
            guard case .success = cli.run(.pool(6)) else { return XCTFail("pool set failed") }
            guard case let .success(st1) = cli.status() else { return XCTFail("status failed") }
            XCTAssertEqual(st1.poolAuto, false)
            guard case .success = cli.run(.poolAuto) else { return XCTFail("pool auto failed") }
            guard case let .success(st2) = cli.status() else { return XCTFail("status failed") }
            XCTAssertEqual(st2.pool, 10)
            XCTAssertEqual(st2.poolAuto, true)
            let calls = try String(contentsOf: dir.appendingPathComponent("calls.log"), encoding: .utf8)
            XCTAssertEqual(calls, "rule add --comm Google Chrome --label CPU Savior: 80 seen in CPUsavior at 7.4 cores\npool set 6\npool auto\n")
        }
    }

    func testAnOlderCLIWithNoProcsIsUnknownCommand() {
        withFake(["FAKE_CPU_GUARD_NO_PROCS": "1"]) { cli, _ in
            guard case let .failure(e) = cli.procs() else { return XCTFail("should fail") }
            XCTAssertTrue(e.isUnknownCommand, "\(e)")
            XCTAssertEqual(e.short, "fake-cpu-guard: argument command: invalid choice: 'procs' (choose from 'enter', 'leave', 'run', 'status', 'lane', 'pool').")
            guard case .success = cli.status() else { return XCTFail("status still reads") }
        }
        XCTAssertFalse(CLIError.exit("x", 1, "invalid choice").isUnknownCommand, "exit 1 is a real failure")
        XCTAssertFalse(CLIError.timeout("x", 6).isUnknownCommand)
    }

    // MARK: the models, against the fake

    @MainActor private func waitUntil(_ what: String, timeout: TimeInterval = 10, _ cond: () -> Bool) {
        let end = Date().addingTimeInterval(timeout)
        while !cond() && Date() < end { RunLoop.main.run(until: Date().addingTimeInterval(0.05)) }
        XCTAssertTrue(cond(), "timed out waiting for: \(what)")
    }

    @MainActor func testAgentsModelReadsAndGateRunsRuleAddOnce() throws {
        try withFake { cli, dir in
            let m = AgentsModel(cli: cli, guardModel: nil)
            m.refresh(force: true)
            waitUntil("first procs read") { m.snapshot != nil }
            XCTAssertEqual(m.agents.map(\.lane), ["CPUsavior", "Jtools"])
            XCTAssertTrue(m.hot.isEmpty, "one reading is not 30 s")
            XCTAssertNil(m.laneCores("anything"), "no status: no line, never a made-up number")
            let a = m.agents[0]
            let g = GateRequest(agent: a, advice: try XCTUnwrap(m.advice(a)))
            m.gate(g)
            m.gate(g)                                   // a second click while the first is out does nothing
            XCTAssertTrue(m.gating.contains("Google Chrome"))
            waitUntil("rule add done") { m.gating.isEmpty }
            XCTAssertEqual(m.gatedHere, ["Google Chrome"])
            XCTAssertNil(m.gateError["Google Chrome"])
            XCTAssertEqual(m.advice(m.agents[0])?.action, .gatedHere)
            let calls = try String(contentsOf: dir.appendingPathComponent("calls.log"), encoding: .utf8)
            XCTAssertEqual(calls.components(separatedBy: "\n").filter { $0.hasPrefix("rule add") }.count, 1)
        }
    }

    @MainActor func testAgentsModelWithAnOlderCLISaysSoAndBacksOff() {
        withFake(["FAKE_CPU_GUARD_NO_PROCS": "1"]) { cli, _ in
            let m = AgentsModel(cli: cli, guardModel: nil)
            m.refresh(force: true)
            waitUntil("the failed read") { m.error != nil }
            XCTAssertTrue(m.unsupported)
            XCTAssertNil(m.snapshot)
            XCTAssertFalse(m.anyHot)
        }
    }

    @MainActor func testAgentsModelGateFailureIsShownAndLogged() throws {
        try withFake { cli, _ in
            let m = AgentsModel(cli: cli, guardModel: nil)
            m.refresh(force: true)
            waitUntil("first procs read") { m.snapshot != nil }
            let a = m.agents[0]
            setenv("FAKE_CPU_GUARD_FAIL", "1", 1)
            defer { unsetenv("FAKE_CPU_GUARD_FAIL") }
            m.gate(GateRequest(agent: a, advice: try XCTUnwrap(m.advice(a))))
            waitUntil("rule add failed") { m.gating.isEmpty }
            XCTAssertEqual(m.gateError["Google Chrome"], "fake-cpu-guard: told to fail (FAKE_CPU_GUARD_FAIL=1).")
            XCTAssertTrue(m.gatedHere.isEmpty)
            let log = (try? String(contentsOf: AppLog.shared.fileURL, encoding: .utf8)) ?? ""
            XCTAssertTrue(log.contains("rule add --comm 'Google Chrome'"), "the command is in the log")
            XCTAssertTrue(log.contains("exited 1"), "its exit is in the log")
        }
    }

    @MainActor func testPoolAutoFromTheModel() throws {
        try withFake { cli, dir in
            let m = GuardModel(cli: cli)
            m.refresh()
            waitUntil("first status") { m.status != nil }
            XCTAssertFalse(m.poolAuto, "the sample's pool was set by hand")
            XCTAssertEqual(m.poolAutoLabel, "Auto (10)", "the calculated pool, as the CLI sends it")
            m.setPoolAuto()
            XCTAssertTrue(m.poolAuto, "shown at once")
            waitUntil("pool auto confirmed") { m.status?.poolAuto == true && m.pendingPoolAuto == nil }
            XCTAssertEqual(m.pool, 10)
            XCTAssertEqual(m.poolAutoLabel, "Auto (10)", "in auto mode the pool is the calculated value")
            m.setPool(7)
            XCTAssertFalse(m.poolAuto, "a number J sets ends auto at once")
            waitUntil("pool set confirmed") { m.status?.pool == 7 }
            XCTAssertFalse(m.poolAuto)
            let calls = try String(contentsOf: dir.appendingPathComponent("calls.log"), encoding: .utf8)
            XCTAssertEqual(calls, "pool auto\npool set 7\n")
            let log = (try? String(contentsOf: AppLog.shared.fileURL, encoding: .utf8)) ?? ""
            XCTAssertTrue(log.contains("pool auto: exit 0"), "every change's exit is in the log")
        }
    }

    /// A CLI before 0.1.3 sends no mode and no calculated pool: the button says plain "Auto".
    @MainActor func testPoolAutoLabelWithAnOlderCLI() throws {
        let old = FileManager.default.temporaryDirectory.appendingPathComponent("status-old-\(UUID().uuidString).json")
        try Data(GuardTests.planExample.utf8).write(to: old)
        defer { try? FileManager.default.removeItem(at: old) }
        try withFake(["FAKE_CPU_GUARD_SAMPLE": old.path]) { cli, _ in
            let m = GuardModel(cli: cli)
            m.refresh()
            waitUntil("first status") { m.status != nil }
            XCTAssertFalse(m.poolAuto)
            XCTAssertEqual(m.poolAutoLabel, "Auto")
        }
    }
}
