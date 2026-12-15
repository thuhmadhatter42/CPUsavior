import XCTest
@testable import CPUGuard

/// The app's own tests: the status contract decodes, each control turns into the right CLI command,
/// and a real round trip through the fake CLI (Tests/fake-cpu-guard) records exactly that command.
final class GuardTests: XCTestCase {
    static var fakeDir: URL {
        URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
            .appendingPathComponent("fake-cpu-guard")
    }

    func sample() throws -> Data { try Data(contentsOf: Self.fakeDir.appendingPathComponent("status-sample.json")) }

    /// The plan's own example: a status as a CLI before 0.1.3 sends it (none of the optional keys).
    static let planExample = #"{"version":"0.1.0","host":"js-macbook-pro","pool":8,"cores_in_use":4,"load":[5.1,6.0,7.2],"lanes":[{"name":"Jtools","cores":4,"priority":"normal","door":"open","running":1,"waiting":2}],"running":[{"ticket":"t-17","lane":"Jtools","who":"54a32719","label":"waf build","cores":4,"pids":[12345],"since":"2026-12-08T15:01:02-08:00"}],"queue":[{"ticket":"t-18","lane":"Jtools","who":"54a32719","label":"waf build","position":1,"blocked_by":"cores","since":"2026-12-08T15:01:10-08:00"}]}"#

    func testSampleDecodes() throws {
        let s = try GuardStatus.decode(sample())
        XCTAssertEqual(s.pool, 8)
        XCTAssertEqual(s.poolMode, "set")
        XCTAssertEqual(s.poolCalculated, 10)
        XCTAssertEqual(s.defaultCores, 4)
        XCTAssertEqual(s.coresInUse, 6)
        XCTAssertEqual(s.coresBusy, 7.5)
        XCTAssertEqual(try XCTUnwrap(s.guardedUse), 2.4, accuracy: 1e-9, "the running jobs' own use, never the whole Mac's")
        XCTAssertEqual(s.inUseText(pool: 8), "2.4/8")
        XCTAssertEqual(s.litCores(pool: 8), 2)
        var over = s; over.running[0].coresUsed = 7.0
        XCTAssertEqual(over.inUseText(pool: 8), "8.6/8")
        XCTAssertEqual(over.litCores(pool: 8), 9, "past the pool shows one red cell")
        over.running[0].coresUsed = 6.5
        XCTAssertEqual(over.litCores(pool: 8), 9, "8.1 rounds to the pool but is past it, so it still shows red")
        var nearly = s; nearly.running[0].coresUsed = 6.3
        XCTAssertEqual(nearly.litCores(pool: 8), 8, "7.9 is not over")
        var idle = s; idle.running = []
        XCTAssertEqual(idle.inUseText(pool: 8), "0.0/8")
        var unread = s; for i in unread.running.indices { unread.running[i].coresUsed = nil }
        XCTAssertNil(unread.guardedUse, "the process table failed: fall back to booked")
        XCTAssertEqual(unread.inUseText(pool: 8), "6/8")
        XCTAssertEqual(s.load, [5.1, 6.0, 7.2])
        XCTAssertEqual(s.lanes.map(\.name), ["Jtools", "cpu-guard", "beat-key"])
        XCTAssertFalse(s.lanes[2].doorOpen)
        XCTAssertEqual(s.running.first?.pids, [12345])
        XCTAssertEqual(s.queue.map(\.why), ["needs cores", "needs cores", "door closed"])
        XCTAssertEqual(s.queue.map { s.reason($0) }, ["0.5 free, needs 2 to start (4 cores)", "behind Jtools (t-18, #1)", "door closed"])
        XCTAssertEqual(s.queue.map(\.behind), [nil, "t-18", nil])
        XCTAssertEqual(s.queue.first?.needs, 4)
        XCTAssertEqual(s.running.map(\.useText), ["0.8 of 4 cores", "1.6 of 2 cores"])
        XCTAssertEqual(s.running.first?.useWords, "Using 0.8 of the 4 cores it booked.")
        var starting = try XCTUnwrap(s.running.first); starting.starting = true
        XCTAssertEqual(starting.useWords, "Using 0.8 of the 4 cores it booked, still starting (counted in full for its first 30 seconds).")
    }

    func testThePlansOwnExampleDecodes() throws {
        let s = try GuardStatus.decode(Data(Self.planExample.utf8))
        XCTAssertNil(s.coresBusy)
        XCTAssertEqual(s.inUseText(pool: 8), "4/8")
        XCTAssertEqual(s.litCores(pool: 8), 4)
        XCTAssertNil(s.running.first?.useText, "an older CLI sends no real use")
        XCTAssertNil(s.queue.first?.reason)
        XCTAssertEqual(s.reason(try XCTUnwrap(s.queue.first)), "needs cores")
        XCTAssertEqual(s.queue.first?.why, "needs cores")
        XCTAssertEqual(s.running.first?.cores, 4)
    }

    /// Keys a newer CLI adds are ignored; a required key that is missing is a decode failure, never a made-up
    /// default (a lane with no cores used to read as 4 cores).
    func testAddedKeysAreIgnoredAndMissingRequiredOnesAreAnError() throws {
        let good = #"{"version":"0.1.0","host":"h","pool":6,"cores_in_use":0,"load":[1,1,1],"extra":{"x":1},"lanes":[{"name":"a","cores":2,"priority":"normal","door":"open","running":0,"waiting":0,"new":true}],"running":[],"queue":[]}"#
        let s = try GuardStatus.decode(Data(good.utf8))
        XCTAssertEqual(s.pool, 6)
        XCTAssertEqual(s.lanes.first?.cores, 2)
        XCTAssertNil(s.poolMode, "an older CLI's status reads without the 0.1.3 keys")
        XCTAssertNil(s.defaultCores, "and without 0.1.4's default_cores")
        for drop in [#""cores":2,"#, #""host":"h","#, #","running":[]"#, #""cores_in_use":0,"#] {
            let bad = good.replacingOccurrences(of: drop, with: "")
            XCTAssertNotEqual(bad, good, drop)
            XCTAssertThrowsError(try GuardStatus.decode(Data(bad.utf8)), "without \(drop)")
        }
    }

    /// The CLI's own frozen sample (docs/status-sample.json) reads.
    func testTheEnginesSampleDecodes() throws {
        let s = try GuardStatus.decode(Data(contentsOf: SchemaTests.docs.appendingPathComponent("status-sample.json")))
        XCTAssertFalse(s.lanes.isEmpty)
    }

    func testSomethingElseIsADecodeError() {
        XCTAssertThrowsError(try GuardStatus.decode(Data(#"{"hello":1}"#.utf8)))
        XCTAssertThrowsError(try GuardStatus.decode(Data("cpu-guard: waiting".utf8)))
    }

    func testEachControlIsTheRightCommand() {
        XCTAssertEqual(GuardCommand.status.arguments, ["status", "--json"])
        XCTAssertEqual(GuardCommand.laneCores("Jtools", 3).arguments, ["lane", "set", "Jtools", "--cores", "3"])
        XCTAssertEqual(GuardCommand.lanePriority("Jtools", .high).arguments, ["lane", "set", "Jtools", "--priority", "high"])
        XCTAssertEqual(GuardCommand.laneDoor("beat-key", open: false).arguments, ["lane", "set", "beat-key", "--door", "closed"])
        XCTAssertEqual(GuardCommand.laneDoor("beat-key", open: true).arguments, ["lane", "set", "beat-key", "--door", "open"])
        XCTAssertEqual(GuardCommand.pool(6).arguments, ["pool", "set", "6"])
    }

    func testElapsed() {
        XCTAssertEqual(Elapsed.text(seconds: 42), "42s")
        XCTAssertEqual(Elapsed.text(seconds: 252), "4m 12s")
        XCTAssertEqual(Elapsed.text(seconds: 7260), "2h 1m")
        let now = Elapsed.date("2026-12-08T15:05:02-08:00")!
        XCTAssertEqual(Elapsed.text(since: "2026-12-08T15:01:02-08:00", now: now), "4m 0s")
        XCTAssertEqual(Elapsed.text(since: "not a time", now: now), "–")
    }

    func testCLIPathOrder() {
        let d = UserDefaults(suiteName: "cpu-guard-test-\(UUID().uuidString)")!
        XCTAssertEqual(GuardCLI.resolvedPath(env: [:], defaults: d), NSHomeDirectory() + "/.claude/scripts/cpu-guard")
        d.set("/tmp/x", forKey: "cliPath")
        XCTAssertEqual(GuardCLI.resolvedPath(env: [:], defaults: d), "/tmp/x")
        XCTAssertEqual(GuardCLI.resolvedPath(env: ["CPU_GUARD_CLI": "/tmp/y"], defaults: d), "/tmp/y")
    }

    // MARK: round trip through the fake CLI

    private func withFake(_ body: (GuardCLI, URL) throws -> Void) rethrows {
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent("fake-cpu-guard-\(UUID().uuidString)")
        setenv("FAKE_CPU_GUARD_DIR", dir.path, 1)
        defer { unsetenv("FAKE_CPU_GUARD_DIR"); unsetenv("FAKE_CPU_GUARD_FAIL"); try? FileManager.default.removeItem(at: dir) }
        try body(GuardCLI(path: Self.fakeDir.appendingPathComponent("cpu-guard").path), dir)
    }

    func testFakeRoundTripRecordsTheLaneSetCommand() throws {
        try withFake { cli, dir in
            guard case let .success(before) = cli.status() else { return XCTFail("status failed") }
            XCTAssertEqual(before.lanes.first { $0.name == "Jtools" }?.cores, 4)
            guard case .success = cli.run(.laneCores("Jtools", 3)) else { return XCTFail("lane set failed") }
            guard case .success = cli.run(.laneDoor("beat-key", open: true)) else { return XCTFail("door failed") }
            guard case .success = cli.run(.pool(6)) else { return XCTFail("pool failed") }
            let calls = try String(contentsOf: dir.appendingPathComponent("calls.log"), encoding: .utf8)
            XCTAssertEqual(calls, "lane set Jtools --cores 3\nlane set beat-key --door open\npool set 6\n")
            guard case let .success(after) = cli.status() else { return XCTFail("status failed") }
            XCTAssertEqual(after.lanes.first { $0.name == "Jtools" }?.cores, 3)
            XCTAssertEqual(after.pool, 6)
        }
    }

    /// A lane's cores: its own, else the engine's default_cores for a lane with no job yet, else not known (never 4).
    func testLaneCoresComeFromTheLaneOrTheEnginesDefault() throws {
        var s = try GuardStatus.decode(sample())
        s.defaultCores = 6
        XCTAssertEqual(s.cores(forLane: "cpu-guard"), 2)
        XCTAssertEqual(s.cores(forLane: "a-new-lane"), 6)
        s.defaultCores = nil
        XCTAssertEqual(s.cores(forLane: "Jtools"), 4)
        XCTAssertNil(s.cores(forLane: "a-new-lane"), "a CLI before 0.1.4: not known, not made up")
    }

    func testAFailingCLIIsAnErrorWithItsStderr() throws {
        try withFake { cli, _ in
            setenv("FAKE_CPU_GUARD_FAIL", "1", 1)
            // status exits 1 when it cannot read the machine (sysctl, 0.1.4): an error with its words, never a status
            guard case let .failure(.exit(_, src, serr)) = cli.status() else { return XCTFail("status should fail") }
            XCTAssertEqual(src, 1)
            XCTAssertTrue(serr.contains("told to fail"))
            guard case let .failure(e) = cli.run(.laneCores("Jtools", 2)) else { return XCTFail("should fail") }
            guard case let .exit(cmd, rc, err) = e else { return XCTFail("wrong error \(e)") }
            XCTAssertEqual(rc, 1)
            XCTAssertTrue(cmd.hasSuffix("lane set Jtools --cores 2"))
            XCTAssertTrue(err.contains("told to fail"))
        }
    }

    func testAMissingCLIIsNotFound() {
        let r = GuardCLI(path: "/nonexistent/cpu-guard").status()
        guard case .failure(.notFound) = r else { return XCTFail("expected notFound, got \(r)") }
    }

    func testGuardedUseCountsBookedCoresForJobsWithoutAReading() throws {
        var s = try GuardStatus.decode(sample())
        XCTAssertGreaterThan(s.running.count, 0)
        s.running = [s.running[0], s.running[0], s.running[0]]
        s.running[0].coresUsed = 1.5; s.running[0].cores = 4
        s.running[1].coresUsed = nil; s.running[1].cores = 3
        s.running[2].coresUsed = 0.5; s.running[2].cores = 2
        XCTAssertEqual(try XCTUnwrap(s.guardedUse), 1.5 + 3 + 0.5, accuracy: 1e-9)
        XCTAssertEqual(s.inUseText(pool: 8), "5.0/8")
    }

    func testSpokenUseReadsOfCores() throws {
        let s = try GuardStatus.decode(sample())
        XCTAssertEqual(s.spokenUse(pool: 8), "2.4 of 8 cores")
    }

    func testLabelTurnsRedPastThePoolOnly() {
        typealias T = LabelTone
        XCTAssertEqual(T.pick(hot: false, failing: false, use: 8.1, pool: 8, running: true), .alarm)
        XCTAssertEqual(T.pick(hot: false, failing: false, use: 8.0, pool: 8, running: true), .running)
        XCTAssertEqual(T.pick(hot: false, failing: false, use: 7.9, pool: 8, running: false), .idle)
        XCTAssertEqual(T.pick(hot: true, failing: false, use: 1, pool: 8, running: true), .alarm)
        XCTAssertEqual(T.pick(hot: false, failing: true, use: nil, pool: 0, running: false), .warn)
        XCTAssertEqual(T.pick(hot: false, failing: true, use: 9, pool: 8, running: false), .alarm)
    }
}
