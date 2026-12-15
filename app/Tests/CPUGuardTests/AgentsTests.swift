import XCTest
@testable import CPUGuard

final class AgentsTests: DecodingTestCase {
    var fakeCLI: String { GuardTests.fakeDir.appendingPathComponent("cpu-guard").path }
    func procsSample() throws -> ProcsSnapshot {
        try Decoded.procs(Data(contentsOf: GuardTests.fakeDir.appendingPathComponent("procs-sample.json")))
    }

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

    func testTheEnginesSampleDecodes() throws {
        let p = try Decoded.procs(Data(contentsOf: SchemaTests.docs.appendingPathComponent("procs-sample.json")))
        XCTAssertEqual(p.agents.first?.top.map(\.gateRule), [nil, "builtin:browser", nil])
        XCTAssertEqual(p.agents.first?.rssMB, 2900)
        XCTAssertEqual(ProcText.tail(p.agents[0].folder), "10-dev/CPUsavior")
        XCTAssertEqual(p.agents[1].top.first?.kind, "custom")
    }

    func testAMissingRequiredKeyIsADecodeError() throws {
        let good = #"{"at":"t","logical_cpus":4,"load":[1,1,1],"agents":[{"claude_pid":7,"folder":"","lane":"","cpu":300,"rss_mb":1,"procs":2,"gated_cpu":100,"ungated_cpu":200,"top":[{"pid":8,"comm":"make","count":2,"cpu":200,"rss_mb":1,"kind":null,"gate_rule":null}]}],"other":[],"extra":true}"#
        let p = try Decoded.procs(Data(good.utf8))
        XCTAssertEqual(p.agents[0].ungatedCPU, 200)
        XCTAssertEqual(p.agents[0].name, "claude 7", "no lane, no folder: the pid")
        for drop in [#""ungated_cpu":200,"#, #","kind":null"#, #","gate_rule":null"#, #""logical_cpus":4,"#, #","other":[]"#] {
            let bad = good.replacingOccurrences(of: drop, with: "")
            XCTAssertNotEqual(bad, good, drop)
            XCTAssertThrowsError(try Decoded.procs(Data(bad.utf8)), "without \(drop)")
        }
    }

    func testARowWithoutAPidIsDroppedAndTheRestDecode() throws {
        let doc = #"{"at":"t","logical_cpus":4,"load":[1,1,1],"agents":[{"folder":"x","lane":"","cpu":1,"rss_mb":1,"procs":1,"gated_cpu":0,"ungated_cpu":0,"top":[]},{"claude_pid":7,"folder":"","lane":"","cpu":300,"rss_mb":1,"procs":2,"gated_cpu":100,"ungated_cpu":200,"top":[{"comm":"gone","count":1,"cpu":1,"rss_mb":1,"kind":null,"gate_rule":null},{"pid":8,"comm":"make","count":2,"cpu":200,"rss_mb":1,"kind":null,"gate_rule":null}],"reniced":[{"comm":"nopid","at":"t"},{"pid":9,"comm":"cc","at":"t"}]}],"other":[{"comm":"nopid","cpu":1,"rss_mb":1},{"pid":3,"comm":"WindowServer","cpu":5,"rss_mb":1}],"system_top":[{"comm":"x","cores":1,"approx":false},{"pid":4,"comm":"y","cores":2,"approx":false}],"j_apps_top":null}"#
        let p = try Decoded.procs(Data(doc.utf8))
        XCTAssertEqual(p.agents.map(\.claudePid), [7])
        XCTAssertEqual(p.agents[0].top.map(\.comm), ["make"])
        XCTAssertEqual(p.agents[0].reniced.map(\.pid), [9])
        XCTAssertEqual(p.other.map(\.comm), ["WindowServer"])
        XCTAssertEqual(p.systemTop.map(\.pid), [4])
        XCTAssertEqual(p.jAppsTop, [])
    }

    private func freshLog() -> (AppLog, URL) {
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent("drops-\(UUID().uuidString)")
        return (AppLog(directory: dir), dir)
    }

    private func lines(_ log: AppLog) -> [String] {
        ((try? String(contentsOf: log.fileURL, encoding: .utf8)) ?? "").split(separator: "\n").map(String.init)
    }

    func testDroppedRowsLogOneWarningUntilTheCountChanges() throws {
        let (log, dir) = freshLog()
        defer { try? FileManager.default.removeItem(at: dir) }
        let drops = RowDrops()
        for _ in 0..<3 { drops.report("the agents", missing: "process id", dropped: 2, log: log) }
        drops.report("the agents", missing: "process id", dropped: 0, log: log)
        drops.report("the agents", missing: "process id", dropped: 1, log: log)
        let out = lines(log)
        XCTAssertEqual(out.count, 2)
        XCTAssertTrue(out[0].contains("WARN [rows] dropped 2 rows with no process id from the agents; the rest were read"), out[0])
        XCTAssertTrue(out[1].contains("dropped 1 row with no process id"), out[1])
    }

    func testTwoOwnersOfTheSameListDoNotResetEachOthersCount() throws {
        let (log, dir) = freshLog()
        defer { try? FileManager.default.removeItem(at: dir) }
        let drops = RowDrops()
        for _ in 0..<3 {
            drops.report("an agent's busiest groups", owner: "7", missing: "process id", dropped: 1, log: log)
            drops.report("an agent's busiest groups", owner: "8", missing: "process id", dropped: 0, log: log)
        }
        let out = lines(log)
        XCTAssertEqual(out.count, 1)
        XCTAssertTrue(out[0].contains("(7)"), out[0])
    }

    func testAnullPidIsDroppedLikeAMissingOne() throws {
        let (log, dir) = freshLog()
        defer { try? FileManager.default.removeItem(at: dir) }
        let doc = #"{"at":"t","logical_cpus":4,"load":[1,1,1],"agents":[],"other":[{"pid":null,"comm":"nullpid","cpu":1,"rss_mb":1},{"pid":3,"comm":"ok","cpu":1,"rss_mb":1}]}"#
        let p = try ProcsSnapshot.decode(Data(doc.utf8), log: log, drops: RowDrops())
        XCTAssertEqual(p.other.map(\.comm), ["ok"])
        XCTAssertEqual(lines(log).count, 1)
    }

    func testTheDecodeItselfWritesTheWarningOncePerChange() throws {
        let (log, dir) = freshLog()
        defer { try? FileManager.default.removeItem(at: dir) }
        let drops = RowDrops()
        let doc = #"{"at":"t","logical_cpus":4,"load":[1,1,1],"agents":[],"other":[{"comm":"zz-unique-row","cpu":1,"rss_mb":1}]}"#
        _ = try ProcsSnapshot.decode(Data(doc.utf8), log: log, drops: drops)
        _ = try ProcsSnapshot.decode(Data(doc.utf8), log: log, drops: drops)
        let out = lines(log)
        XCTAssertEqual(out.count, 1)
        XCTAssertTrue(out[0].contains("dropped 1 row with no process id from the other processes"), out[0])
    }

    func testTwoAgentsEachWithADroppedRowWarnOnceNotEveryPoll() throws {
        let (log, dir) = freshLog()
        defer { try? FileManager.default.removeItem(at: dir) }
        let drops = RowDrops()
        func agent(_ pid: Int) -> String {
            #"{"claude_pid":\#(pid),"folder":"","lane":"","cpu":1,"rss_mb":1,"procs":1,"gated_cpu":0,"ungated_cpu":0,"top":[{"comm":"x","count":1,"cpu":1,"rss_mb":1,"kind":null,"gate_rule":null},{"pid":1,"comm":"y","count":1,"cpu":1,"rss_mb":1,"kind":null,"gate_rule":null}],"reniced":[{"comm":"z","at":"t"}]}"#
        }
        let doc = #"{"at":"t","logical_cpus":4,"load":[1,1,1],"agents":[\#(agent(7)),\#(agent(8))],"other":[]}"#
        for _ in 0..<4 { _ = try ProcsSnapshot.decode(Data(doc.utf8), log: log, drops: drops) }
        XCTAssertEqual(lines(log).count, 4)
    }

    func testLaneRunningQueueAndPeerRowsWithoutTheirKeyAreDroppedWithOneWarningEach() throws {
        let (log, dir) = freshLog()
        defer { try? FileManager.default.removeItem(at: dir) }
        let drops = RowDrops()
        var doc = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(contentsOf: GuardTests.fakeDir.appendingPathComponent("status-sample.json"))) as? [String: Any])
        var lanes = try XCTUnwrap(doc["lanes"] as? [[String: Any]])
        var running = try XCTUnwrap(doc["running"] as? [[String: Any]])
        var queue = try XCTUnwrap(doc["queue"] as? [[String: Any]])
        var peers = (doc["peers"] as? [[String: Any]]) ?? []
        let kept = (running.count, queue.count, peers.count)
        let keptLanes = lanes.count
        lanes.append(["cores": 1]); doc["lanes"] = lanes
        running.append(["lane": "x"]); queue.append(["ticket": NSNull()]); peers.append(["host": "h"])
        doc["running"] = running; doc["queue"] = queue; doc["peers"] = peers
        let data = try JSONSerialization.data(withJSONObject: doc)
        for _ in 0..<3 {
            let s = try GuardStatus.decode(data, log: log, drops: drops)
            XCTAssertEqual(s.lanes.count, keptLanes)
            XCTAssertEqual(s.running.count, kept.0)
            XCTAssertEqual(s.queue.count, kept.1)
            XCTAssertEqual(s.peers.count, kept.2)
        }
        let out = lines(log)
        XCTAssertEqual(out.count, 4)
        XCTAssertTrue(out.contains { $0.contains("no name from the lanes") })
        XCTAssertTrue(out.contains { $0.contains("no ticket from the running jobs") })
        XCTAssertTrue(out.contains { $0.contains("no ticket from the waiting jobs") })
        XCTAssertTrue(out.contains { $0.contains("no name from the peers") })
    }

    func testTheCLIsErrorDocumentIsItsMessage() {
        XCTAssertThrowsError(try Decoded.procs(Data(#"{"error":"ps failed"}"#.utf8))) { e in
            XCTAssertEqual(e as? ProcsSnapshot.Reported, .init(message: "ps failed"))
        }
        withFake(["FAKE_CPU_GUARD_PROCS_ERROR": "ps failed"]) { cli, _ in
            guard case let .failure(e) = cli.procs() else { return XCTFail("should fail") }
            XCTAssertEqual(e, .reported(cli.display(.procs), "ps failed"))
            XCTAssertEqual(e.description, cli.display(.procs) + " reported: ps failed")
        }
    }

    func testNotTheProcsDocumentIsAnError() {
        XCTAssertThrowsError(try Decoded.procs(Data(#"{"pool":8}"#.utf8)))
        XCTAssertThrowsError(try Decoded.procs(Data("usage: cpu-guard".utf8)))
    }

    func testTexts() {
        XCTAssertEqual(Shown.pointsPhrase(380), "3.8 cores")
        XCTAssertEqual(Shown.pointsPhrase(-5), "0.0 cores")
        XCTAssertEqual(Shown.memoryMB(2900), "2.8 GB")
        XCTAssertEqual(Shown.memoryMB(640.4), "640 MB")
        XCTAssertEqual(ProcText.tail("/Users/x/dev/Jtools/Jtools"), "Jtools/Jtools")
        XCTAssertEqual(ProcText.tail("~/goat-arc/…/10-dev/CPUsavior", parts: 1), "CPUsavior")
        XCTAssertEqual(ProcText.tail(""), "")
        XCTAssertEqual(ProcsSnapshot.Agent(claudePid: 9, folder: "~/dev/beat-key").name, "beat-key")
    }

    private func agent(_ ungated: Double, lane: String = "L", pid: Int = 1) -> ProcsSnapshot.Agent {
        .init(claudePid: pid, lane: lane, cpu: ungated, ungatedCPU: ungated)
    }

    func testHotOnlyAfterThirtySecondsOver() {
        var t = HotTracker()
        let t0 = Date(timeIntervalSince1970: 1_000_000)
        for i in 0..<10 {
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
        let building = ProcsSnapshot.Agent(claudePid: 1, lane: "big", cpu: 900, gatedCPU: 880, ungatedCPU: 20)
        let small = agent(300, lane: "small", pid: 2)
        let cores: (String) -> Int = { $0 == "small" ? 2 : 8 }
        for s in stride(from: 0.0, through: 30, by: 3) { t.step([building, small], laneCores: cores, at: t0 + s) }
        XCTAssertFalse(t.isHot(1, at: t0 + 30), "900% but 880 of it inside the line")
        XCTAssertTrue(t.isHot(2, at: t0 + 30), "300% ungated on a 2-core lane")
        t.step([building], laneCores: cores, at: t0 + 33)
        XCTAssertFalse(t.isHot(2, at: t0 + 33), "gone from the reading: gone from the streaks")
    }

    func testAdviceNamesTheBiggestGroupOutsideTheLine() throws {
        let p = try procsSample()
        let a = try XCTUnwrap(HotAdvice.make(p.agents[0]))
        XCTAssertEqual(a.comm, "Google Chrome")
        XCTAssertEqual(a.action, .gate)
        XCTAssertEqual(a.line, "80 Google Chrome, 7.4 cores, outside the line")
        XCTAssertNil(HotAdvice.make(.init(claudePid: 1, cpu: 500)), "no groups: no advice")
    }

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

    func testStatusWithPoolAutoAndALoadReason() throws {
        let s = try Decoded.status(Data(contentsOf: GuardTests.fakeDir.appendingPathComponent("status-load-sample.json")))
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
        let old = try Decoded.status(Data(GuardTests.planExample.utf8))
        XCTAssertNil(old.poolAuto, "an older CLI sends none of the three")
        XCTAssertNil(old.poolMode)
        XCTAssertNil(old.poolCalculated)
        XCTAssertNil(old.loadLimit)
    }

    private func withFake(_ env: [String: String] = [:], _ body: (GuardCLI, URL) throws -> Void) rethrows {
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent("fake-cpu-guard-\(UUID().uuidString)")
        setenv("FAKE_CPU_GUARD_DIR", dir.path, 1)
        for (k, v) in env { setenv(k, v, 1) }
        defer {
            unsetenv("FAKE_CPU_GUARD_DIR"); for k in env.keys { unsetenv(k) }
            try? FileManager.default.removeItem(at: dir)
        }
        try body(Decoded.cli(path: fakeCLI), dir)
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
            m.gate(g)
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
