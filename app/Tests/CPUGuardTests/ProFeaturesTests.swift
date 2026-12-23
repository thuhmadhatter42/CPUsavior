import XCTest
@testable import CPUGuard

final class ProFeaturesTests: DecodingTestCase {
    static var fake: URL { GuardTests.fakeDir }

    private func pro() throws -> GuardStatus {
        try Decoded.status(Data(contentsOf: Self.fake.appendingPathComponent("status-pro-sample.json")))
    }

    private func meter() throws -> ProcsSnapshot {
        try Decoded.procs(Data(contentsOf: Self.fake.appendingPathComponent("procs-meter-sample.json")))
    }

    private func withFake(sample: String = "status-pro-sample.json", _ body: (GuardCLI, URL) throws -> Void) rethrows {
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent("fake-cpu-guard-\(UUID().uuidString)")
        setenv("FAKE_CPU_GUARD_DIR", dir.path, 1)
        setenv("FAKE_CPU_GUARD_SAMPLE", Self.fake.appendingPathComponent(sample).path, 1)
        defer { unsetenv("FAKE_CPU_GUARD_DIR"); unsetenv("FAKE_CPU_GUARD_SAMPLE"); try? FileManager.default.removeItem(at: dir) }
        try body(Decoded.cli(path: Self.fake.appendingPathComponent("cpu-guard").path), dir)
    }

    func testTheProSampleDecodesEveryNewField() throws {
        let s = try pro()
        XCTAssertEqual([s.memTotalGB, s.memAvailGB, s.memReserveGB, s.memFreeGB], [32, 14.2, 8, 3.1])
        XCTAssertEqual(s.backfill, "safe")
        XCTAssertNotNil(s.headEta)
        XCTAssertEqual(s.renice, "on")
        XCTAssertEqual(s.renicedToday, 2)
        XCTAssertEqual(s.cleanupPending, 1)
        XCTAssertEqual(s.link, GuardStatus.Link(enabled: true, defaultOn: true, capPct: 75))
        XCTAssertEqual(s.running.map(\.jobserver), [true, false, false])
        XCTAssertEqual([s.keepersLost, s.slotLeaks], [2, 1])
        XCTAssertEqual(s.peers.map(\.name), ["sofia", "mini"])
        XCTAssertEqual(s.peers.map(\.usable), [true, false])
        XCTAssertEqual(s.peers[1].unusable, "away, Tailscale down")
        XCTAssertEqual(s.peers[0].capCores, 9)
        XCTAssertEqual(s.lanes.map(\.sofia), ["auto", "no", "auto", "yes"])
        XCTAssertEqual(s.lanes[0].memGB, 8)
        XCTAssertNil(s.lanes[1].memGB)
        let r = s.running
        XCTAssertEqual(r.map(\.how), ["head", "backfill", "peer"])
        XCTAssertEqual(r.map(\.memSource), ["learned", "default", "asked"])
        XCTAssertEqual(r[1].keeper, "polling")
        XCTAssertEqual(r[1].keeperWhy, "kqueue refused on this volume")
        XCTAssertEqual(r[2].remote, GuardStatus.Remote(peer: "sofia", cores: 8, phase: "running", transferS: 14, runS: 190))
        XCTAssertEqual(s.queue.map(\.blockedBy), ["ram", "cores", "door closed"])
        XCTAssertEqual(s.queue.first?.memNeedsGB, 8)
        XCTAssertEqual(s.queue.last?.offload, "Package needs Swift 5.9; Sofia has 5.7")
    }

    private static let sinceZeroOneNine: [String: [String]] = [
        "": ["mem_total_gb", "mem_avail_gb", "mem_reserve_gb", "mem_free_gb", "backfill", "head_eta", "backfill_delay", "renice", "reniced_today",
             "peers", "cleanup_pending", "cleanup_aged", "cleanup_corrupt", "link", "keepers_lost", "slot_leaks"],
        "running": ["kind", "mem_need_gb", "mem_source", "mem_now_gb", "mem_peak_gb", "how", "est_end", "keeper", "keeper_why", "jobserver", "host", "remote"],
        "queue": ["kind", "mem_needs_gb", "offload"],
        "lanes": ["mem_gb", "offload", "sofia"],
    ]

    private func olderCLI(_ url: URL) throws -> Data {
        var doc = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(contentsOf: url)) as? [String: Any])
        for (part, keys) in Self.sinceZeroOneNine {
            if part.isEmpty {
                for k in keys { doc[k] = nil }
            } else if let rows = doc[part] as? [[String: Any]] {
                doc[part] = rows.map { row in row.filter { !keys.contains($0.key) } }
            }
        }
        return try JSONSerialization.data(withJSONObject: doc)
    }

    func testAnOlderCLIDecodesWithNoneOfIt() throws {
        for name in ["status-sample.json", "status-idle-sample.json", "status-load-sample.json"] {
            let s = try Decoded.status(olderCLI(Self.fake.appendingPathComponent(name)))
            XCTAssertNil(s.memFreeGB, name)
            XCTAssertNil(s.link, name)
            XCTAssertEqual(s.peers, [], name)
            XCTAssertTrue(s.running.allSatisfy { $0.how == nil && $0.keeper == nil && $0.remote == nil && $0.memNeedGB == nil }, name)
            XCTAssertNil(JobRam(s), name)
            XCTAssertTrue(s.running.allSatisfy { $0.jobserver == nil && JobText.sharesLine($0) == nil }, name)
            XCTAssertNil(s.keepersLost, name)
            XCTAssertNil(s.slotLeaks, name)
            XCTAssertNil(JobText.leakLine(s), name)
        }
        let p = try Decoded.procs(Data(contentsOf: Self.fake.appendingPathComponent("procs-sample.json")))
        XCTAssertNil(p.classes)
        XCTAssertEqual(p.systemTop, [])
        XCTAssertTrue(p.agents.allSatisfy { $0.reniced.isEmpty && $0.session == nil })
    }

    func testTheSharedSlotsAndLeakLines() throws {
        let s = try pro()
        XCTAssertEqual(JobText.sharesLine(s.running[0]), "shares 4 cores across its tools")
        XCTAssertNil(JobText.sharesLine(s.running[1]))
        XCTAssertEqual(JobText.leakLine(s), "Today: 2 job watchers lost, 1 core slot leak. Cores came back when each job ended.")
        var calm = s; calm.keepersLost = 0; calm.slotLeaks = 0
        XCTAssertNil(JobText.leakLine(calm))
        var one = s; one.keepersLost = 1; one.slotLeaks = 0
        XCTAssertEqual(JobText.leakLine(one), "Today: 1 job watcher lost. Cores came back when each job ended.")
    }

    func testTheCapStepperNeverOffersMoreThan75() {
        XCTAssertEqual(GuardStatus.Link.capRange, 1...75)
        let src = (try? String(contentsOf: Self.sourceDir.appendingPathComponent("LinkPanes.swift"), encoding: .utf8)) ?? ""
        XCTAssertTrue(src.contains("range: GuardStatus.Link.capRange"))
        XCTAssertFalse(src.contains("25...100"))
    }

    @MainActor func testAFailedChangeShowsTheEnginesReason() {
        let refused = CLIError.exit("cpu-guard link rm sofia", 1, "\nrefused while temp folders wait\nsecond line\n")
        XCTAssertEqual(refused.short, "refused while temp folders wait.")
        XCTAssertEqual(GuardModel.noteLine(.failure(refused)), "refused while temp folders wait.")
        XCTAssertEqual(CLIError.exit("x", 1, "").short, "cpu-guard failed (exit 1).")
        XCTAssertEqual(CLIError.exit("x", 2, "  \n").short, "cpu-guard failed (exit 2).")
    }

    func testUnlinkAsksFirst() throws {
        let src = try String(contentsOf: Self.sourceDir.appendingPathComponent("LinkPanes.swift"), encoding: .utf8)
        XCTAssertTrue(src.contains("confirmationDialog"))
        XCTAssertEqual(src.components(separatedBy: "model.linkRemove").count - 1, 1, "only the dialog's button removes")
        XCTAssertTrue(src.contains("Button { unlinking = p.name }"))
    }

    func testDuplicateProcessNamesKeepOwnRows() throws {
        let p = try meter()
        var twin = p
        twin.systemTop.append(ProcsSnapshot.Busy(pid: 521, comm: "mds_stores", cores: 0.2, approx: true))
        let ids = twin.readOnlyRows.map(\.id)
        XCTAssertEqual(Set(ids).count, ids.count)
        XCTAssertEqual(p.systemTop.map(\.pid), [412, 520])
    }

    func testTheRamRing() throws {
        let j = try XCTUnwrap(JobRam(try pro()))
        XCTAssertEqual(j.value, "3.1")
        XCTAssertEqual(j.sub, "of 32 GB")
        XCTAssertEqual(try XCTUnwrap(j.fill), 1 - 3.1 / 32, accuracy: 1e-9)
        XCTAssertEqual(j.spoken, "3.1 GB free for jobs of 32 GB, 8 GB kept for you")
        var negative = try pro(); negative.memFreeGB = -2
        XCTAssertNil(JobRam(negative), "a negative reading is no reading, never a 0")
    }

    func testRowSizesAndGuesses() throws {
        let r = try pro().running
        XCTAssertEqual(JobText.useLine(r[0], withRam: true), "0.8 of 4 cores · 8 GB")
        XCTAssertEqual(JobText.useLine(r[0], withRam: false), "0.8 of 4 cores")
        XCTAssertEqual(JobText.useLine(r[2], withRam: true), "8 cores · 8 GB")
        XCTAssertEqual(JobText.useLine(r[1], withRam: true), "1.6 of 2 cores · ~4 GB")
        XCTAssertEqual(JobText.size(r[0]), "4 cores · 8 GB")
        XCTAssertEqual(JobText.size(r[1]), "2 cores · ~4 GB")
        XCTAssertFalse(JobText.isGuess(r[0]))
        XCTAssertTrue(JobText.isGuess(r[1]))
        XCTAssertEqual(JobText.sizeWords(r[0]), "Booked 4 cores and 8 GB of RAM, learned from its past runs. Holding 5.2 GB now, peak 6.1 GB.")
        XCTAssertEqual(JobText.sizeWords(r[1])?.contains("a guess of 2 GB a core"), true)
        XCTAssertEqual([JobText.size(r[0], withCores: false), JobText.size(r[1], withCores: false)], ["8 GB", "~4 GB"])
        XCTAssertEqual(JobText.size(r[2]), "8 cores · 8 GB", "a job on another Mac shows the cores it has there")
        var older = r[0]; older.memNeedGB = nil
        XCTAssertNil(JobText.size(older))
    }

    func testAJobPastItsPeakSaysWhatIsHeldAndWhatWasBooked() throws {
        var r = try pro().running[0]
        XCTAssertEqual(r.memBookedGB, 8)
        r.memNeedGB = 1
        XCTAssertEqual(JobText.sizeWords(r), "Booked 4 cores and 8 GB of RAM, learned from its past runs. 1 GB held for it now. Holding 5.2 GB now, peak 6.1 GB.")
        XCTAssertEqual(JobText.size(r), "4 cores · 1 GB")
        r.memBookedGB = nil
        XCTAssertEqual(JobText.sizeWords(r), "Booked 4 cores and 1 GB of RAM, learned from its past runs. Holding 5.2 GB now, peak 6.1 GB.", "an older cpu-guard sends no booked figure")
    }

    func testBackfillChipAndKeeperWarning() throws {
        let r = try pro().running
        XCTAssertEqual(r.map(JobText.besideTheLine), [false, true, false])
        XCTAssertEqual(r.map(JobText.keeperChip), [nil, "polling", nil])
        XCTAssertEqual(JobText.keeperWords(r[1]), "Its cores come back by a timer, not the instant it ends: kqueue refused on this volume.")
        var noWhy = r[1]; noWhy.keeperWhy = nil
        XCTAssertEqual(JobText.keeperWords(noWhy), "Its cores come back by a timer, not the instant it ends.")
    }

    func testTheHeadShowsWhenItStarts() throws {
        var s = try pro()
        let now = Date()
        s.headEta = ISO8601DateFormatter().string(from: now.addingTimeInterval(250))
        let head = try XCTUnwrap(s.queue.first)
        XCTAssertEqual(JobText.headReason(s, head, now: now), "RAM: 3.1 GB free for jobs, needs 8 GB, starts ~4m")
        XCTAssertEqual(JobText.headReason(s, s.queue[1], now: now), s.reason(s.queue[1]), "only the head")
        s.headEta = ISO8601DateFormatter().string(from: now.addingTimeInterval(5))
        XCTAssertEqual(JobText.headReason(s, head, now: now), "RAM: 3.1 GB free for jobs, needs 8 GB, starts soon")
        s.headEta = nil
        XCTAssertEqual(JobText.headReason(s, head, now: now), "RAM: 3.1 GB free for jobs, needs 8 GB")
        var told = head; told.reason = "RAM: 3.1 GB free for jobs, needs 8 GB, starts ~2m"
        s.headEta = ISO8601DateFormatter().string(from: now.addingTimeInterval(250))
        s.queue[0] = told
        XCTAssertEqual(JobText.headReason(s, told, now: now), told.reason, "the engine's own words are never doubled")
        XCTAssertEqual(try pro().queue[0].why, "needs RAM")
    }

    func testMacChipsAndRemotePhases() throws {
        let s = try pro()
        let local = try XCTUnwrap(JobText.chip(for: s.running[0], status: s))
        XCTAssertEqual(local.name, "MBP")
        XCTAssertFalse(local.remote)
        let away = try XCTUnwrap(JobText.chip(for: s.running[2], status: s))
        XCTAssertEqual(away, MacChip(name: "Sofia", arch: "x86_64", remote: true))
        XCTAssertEqual(away.text, "Sofia x86_64")
        var alone = s; alone.peers = []
        XCTAssertNil(JobText.chip(for: alone.running[0], status: alone), "one Mac: no chip to tell apart")
        XCTAssertEqual(JobText.remoteChip(try XCTUnwrap(s.running[2].remote)), "Sofia · running")
        XCTAssertEqual(["copying", "returning", "cleaning", "lost"].map { JobText.remoteChip(GuardStatus.Remote(peer: "sofia", phase: $0)) },
                       ["Sofia · copying", "Sofia · copying back", "Sofia · cleaning", "Sofia · lost"])
        let phases = ["copying", "running", "returning", "cleaning", "lost"].map { JobText.phase(GuardStatus.Remote(peer: "sofia", phase: $0)) }
        XCTAssertEqual(phases, ["copying to Sofia", "running on Sofia", "copying back", "cleaning up Sofia", "lost Sofia"])
        XCTAssertEqual(JobText.timing(try XCTUnwrap(s.running[2].remote)), "copy 14s · run 3m 10s")
        XCTAssertNil(JobText.timing(GuardStatus.Remote(peer: "sofia", phase: "copying")))
        XCTAssertEqual(MacNames.local(host: "js-macbook-pro"), "MBP")
        XCTAssertEqual(MacNames.local(host: "js-mac-pro"), "Js")
    }

    func testLinkedMacsTheCapAndTheTotal() throws {
        let s = try pro()
        XCTAssertEqual(JobText.linkedFree(s), 3, "only a usable Mac counts toward the header")
        let sofia = s.peers[0], mini = s.peers[1]
        XCTAssertEqual(JobText.capLine(sofia, capPct: 75), "6.1 of 9 cores (75% cap)")
        XCTAssertFalse(JobText.overCap(sofia))
        var over = sofia; over.usedCores = 9.4
        XCTAssertTrue(JobText.overCap(over))
        XCTAssertEqual(CapBar.tone(used: 6.1, cap: 9), 0)
        XCTAssertEqual(CapBar.tone(used: 8.2, cap: 9), 1)
        XCTAssertEqual(CapBar.tone(used: 9.4, cap: 9), 2, "past the cap is never drawn in the calm colour")
        XCTAssertEqual(JobText.peerLine(mini), "away, Tailscale down")
        XCTAssertEqual(JobText.peerLine(sofia), "3 cores free · 41 GB free")
        XCTAssertEqual(JobText.cleanupLine(s), "Sofia: 1 temp folder left")
        var none = s; none.cleanupPending = 0
        XCTAssertNil(JobText.cleanupLine(none))
    }

    private func cleanup(_ extra: [String: Any], log: AppLog? = nil) throws -> GuardStatus {
        let url = Self.fake.appendingPathComponent("status-pro-sample.json")
        var doc = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(contentsOf: url)) as? [String: Any])
        doc["cleanup_aged"] = nil
        doc["cleanup_corrupt"] = nil
        doc.merge(extra) { _, new in new }
        return try GuardStatus.decode(JSONSerialization.data(withJSONObject: doc), log: log, drops: RowDrops())
    }

    private func kept(_ note: String, _ age: Double, _ peer: String = "sofia", _ tmp: String = "a") -> [String: Any] {
        ["peer": peer, "tmp": "Downloads/CPU Savior/x-\(tmp)", "age_h": age, "note": note]
    }

    func testTheCleanupLineSaysWhenThePersonIsNeeded() throws {
        let results = "cut off: results of t-1 are kept on sofia in ~/Downloads/CPU Savior/x-a; fetch: rsync"
        let leftover = "folder kept: leftover process 41 of finished job t-2 still running on sofia"
        let waiting = "not cleaned yet: waiting for sofia to be reachable and to show the job gone"
        func line(_ extra: [String: Any]) throws -> String? { JobText.cleanupLine(try cleanup(extra)) }

        XCTAssertEqual(try line([:]), "Sofia: 1 temp folder left")
        XCTAssertEqual(try line(["cleanup_aged": [Any](), "cleanup_corrupt": [Any]()]), "Sofia: 1 temp folder left")
        XCTAssertEqual(try line(["cleanup_aged": [kept(results, 26.4)]]), "Sofia: results of 1 job are still there, 26 hours old")
        XCTAssertEqual(try line(["cleanup_aged": [kept(leftover, 0), kept(results, 0.2), kept(results, 30, "sofia", "b"), kept(results, 99, "mini")]]),
                       "Sofia: results of 2 jobs are still there, oldest 30 hours old")
        XCTAssertEqual(try line(["cleanup_aged": [kept(results, 0.2)]]), "Sofia: results of 1 job are still there, under an hour old")
        XCTAssertEqual(try line(["cleanup_aged": [kept(leftover, 0)]]), "Sofia: 1 folder kept, a finished job is still running")
        XCTAssertEqual(try line(["cleanup_aged": [kept(waiting, 25)]]), "Sofia: 1 temp folder not cleaned, 25 hours old")
        XCTAssertEqual(try line(["cleanup_aged": [kept("some newer reason", 1)]]), "Sofia: 1 temp folder kept, 1 hour old")
        XCTAssertEqual(try line(["cleanup_pending": 0, "cleanup_corrupt": ["mini"]]), "Mini: the cleanup list can't be read")
    }

    func testAnUnreadableCleanupKeyIsLoggedOnceAndTheRestIsRead() throws {
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent("cleanup-\(UUID().uuidString)")
        defer { try? FileManager.default.trashItem(at: dir, resultingItemURL: nil) }
        let log = AppLog(directory: dir)
        let s = try cleanup(["cleanup_aged": "no", "cleanup_corrupt": 3], log: log)
        XCTAssertEqual(s.cleanupAged, [])
        XCTAssertEqual(s.cleanupCorrupt, [])
        XCTAssertEqual(JobText.cleanupLine(s), "Sofia: 1 temp folder left")
        let text = try log.logFiles().map { try String(contentsOf: $0, encoding: .utf8) }.joined()
        XCTAssertTrue(text.contains("could not read the kept folders"), text)
        XCTAssertTrue(text.contains("could not read the unreadable cleanup lists"), text)
    }

    func testTheRamStepper() {
        XCTAssertNil(MemSteps.previous(from: nil))
        XCTAssertEqual(MemSteps.next(from: nil, total: 32), 2)
        XCTAssertEqual(MemSteps.next(from: 8, total: 32), 12)
        XCTAssertNil(MemSteps.next(from: 32, total: 32), "never past the Mac's RAM")
        XCTAssertEqual(MemSteps.previous(from: 8), 6)
        XCTAssertNil(MemSteps.previous(from: 2), "below the first step is auto")
        XCTAssertEqual([nil, 8, 1.5].map { MemSteps.text($0) }, ["auto", "8 GB", "1.5 GB"])
    }

    func testARamValueBelowTheMinimumSaysSoAndMinusIsAuto() {
        let d = MemSteps.display(1, total: 32)
        XCTAssertTrue(d.outside)
        XCTAssertEqual(d.text, "1 GB (min 2 GB or auto)")
        XCTAssertNil(MemSteps.previous(from: 1, total: 32), "minus from below the minimum is auto")
        XCTAssertEqual(MemSteps.next(from: 1, total: 32), 2)
        XCTAssertFalse(MemSteps.display(2, total: 32).outside)
    }

    func testAMacWithUnderTwoGBNeverOffersMore() {
        XCTAssertNil(MemSteps.top(total: 1.5))
        XCTAssertNil(MemSteps.next(from: nil, total: 1.5))
        XCTAssertNil(MemSteps.next(from: 1, total: 1.5))
        XCTAssertNil(MemSteps.previous(from: 8, total: 1.5))
        XCTAssertEqual(MemSteps.display(8, total: 1.5).text, "8 GB (max 1.5 GB)")
        XCTAssertEqual(MemSteps.display(1, total: 1.5).text, "1 GB (auto)", "never asks for the 2 GB the Mac lacks")
    }

    func testBelowTheMinimumWithNoKnownTotalAndTheLoggedLimit() {
        let d = MemSteps.display(1, total: nil)
        XCTAssertEqual(d.text, "1 GB (min 2 GB or auto)")
        XCTAssertEqual(d.limit, "min 2 GB or auto")
        XCTAssertNil(MemSteps.previous(from: 1, total: nil))
        XCTAssertEqual(MemSteps.next(from: 1, total: nil), 2)
        XCTAssertEqual(MemSteps.display(64, total: 32).limit, "max 32 GB")
    }

    func testARamValueAboveTheMacLandsInRangeInOnePress() {
        XCTAssertEqual(MemSteps.previous(from: 64, total: 32), 32)
        XCTAssertEqual(MemSteps.previous(from: 40, total: 36), 32)
        XCTAssertNil(MemSteps.next(from: 64, total: 32), "plus is off while above the RAM")
        XCTAssertEqual(MemSteps.previous(from: 32, total: 32), 24)
    }

    func testEveryNewActionIsOneCLIVerbFromThePlan() {
        let table: [(GuardCommand, [String])] = [
            (.laneMem("Jtools", 8), ["lane", "set", "Jtools", "--mem", "8"]),
            (.laneMem("Jtools", 1.5), ["lane", "set", "Jtools", "--mem", "1.5"]),
            (.laneMem("Jtools", nil), ["lane", "set", "Jtools", "--mem", "auto"]),
            (.laneSofia("Jtools", .no), ["lane", "set", "Jtools", "--sofia", "no"]),
            (.poolBackfill(.easy), ["pool", "set-backfill", "easy"]),
            (.meterTick, ["meter", "tick", "--json"]),
            (.meterSet(on: true, cores: 0.8, after: 60), ["meter", "set", "--renice", "on", "--cores", "0.8", "--after", "60"]),
            (.meterSet(on: false, cores: 1, after: 120), ["meter", "set", "--renice", "off", "--cores", "1", "--after", "120"]),
            (.linkRefresh, ["link", "refresh"]),
            (.linkAdd(name: "sofia", host: "js-mac-pro"), ["link", "add", "sofia", "--host", "js-mac-pro"]),
            (.linkRemove("sofia"), ["link", "rm", "sofia"]),
            (.linkCheck("sofia"), ["link", "check", "sofia"]),
            (.linkSofia(on: false), ["link", "sofia", "off"]),
            (.linkSetDefault(on: true), ["link", "set-default", "on"]),
            (.linkSetCap(75), ["link", "set-cap", "75"]),
        ]
        for (cmd, argv) in table {
            XCTAssertEqual(cmd.arguments, argv)
            XCTAssertFalse(cmd.isRead, "\(argv)")
        }
        XCTAssertEqual(GuardCommand.linkRefresh.timeout, 30)
        XCTAssertEqual(GuardCommand.meterTick.timeout, 12)
    }

    func testTheFakeRecordsEveryNewCommandAndAppliesIt() throws {
        try withFake { cli, dir in
            let cmds: [GuardCommand] = [.laneMem("Jtools", 12), .laneSofia("Jtools", .yes), .poolBackfill(.off),
                                        .meterSet(on: false, cores: 0.8, after: 60), .linkSofia(on: false), .linkSetDefault(on: false),
                                        .linkSetCap(60), .linkCheck("sofia"), .linkRefresh, .meterTick]
            for c in cmds { guard case .success = cli.run(c) else { return XCTFail("\(c.arguments)") } }
            let calls = try String(contentsOf: dir.appendingPathComponent("calls.log"), encoding: .utf8)
            XCTAssertEqual(calls.split(separator: "\n").map(String.init), cmds.map { $0.arguments.joined(separator: " ") })
            guard case let .success(s) = cli.status() else { return XCTFail("status") }
            XCTAssertEqual(s.lanes.first { $0.name == "Jtools" }?.memGB, 12)
            XCTAssertEqual(s.lanes.first { $0.name == "Jtools" }?.sofia, "yes")
            XCTAssertEqual(s.backfill, "off")
            XCTAssertEqual(s.renice, "off")
            XCTAssertEqual(s.link, GuardStatus.Link(enabled: false, defaultOn: false, capPct: 60))
            guard case .success = cli.run(.linkAdd(name: "studio", host: "j-studio")) else { return XCTFail("add") }
            guard case let .success(t) = cli.status() else { return XCTFail("status") }
            XCTAssertEqual(t.peers.map(\.name), ["sofia", "mini", "studio"])
            guard case .success = cli.run(.linkRemove("studio")) else { return XCTFail("rm") }
            guard case let .success(u) = cli.status() else { return XCTFail("status") }
            XCTAssertEqual(u.peers.map(\.name), ["sofia", "mini"])
        }
    }

    func testUpkeepRunsMeterAlwaysAndLinkOnlyWithLinks() {
        let now = Date()
        typealias U = UpkeepModel
        XCTAssertTrue(U.due(.meter, last: nil, now: now, hasLinks: false, nextTry: nil))
        XCTAssertFalse(U.due(.meter, last: now.addingTimeInterval(-9), now: now, hasLinks: false, nextTry: nil))
        XCTAssertTrue(U.due(.meter, last: now.addingTimeInterval(-10), now: now, hasLinks: false, nextTry: nil))
        XCTAssertFalse(U.due(.link, last: nil, now: now, hasLinks: false, nextTry: nil), "no linked Mac: nothing to refresh")
        XCTAssertTrue(U.due(.link, last: now.addingTimeInterval(-15), now: now, hasLinks: true, nextTry: nil))
        XCTAssertFalse(U.due(.link, last: now.addingTimeInterval(-20), now: now, hasLinks: true, nextTry: now.addingTimeInterval(30)),
                       "an older CLI is asked again only after its wait")
        XCTAssertEqual(U.Chore.meter.command.arguments, ["meter", "tick", "--json"])
        XCTAssertEqual(U.Chore.link.command.arguments, ["link", "refresh"])
    }

    @MainActor func testUpkeepCallsTheCLIThroughGuardCLIOnly() async throws {
        try await withFakeAsync { cli, dir in
            let model = GuardModel(cli: cli)
            model.refresh()
            try await self.until { model.status != nil }
            let up = UpkeepModel(cli: cli, guardModel: model)
            up.step()
            let calls = dir.appendingPathComponent("calls.log")
            func seen() -> Set<String> {
                Set(((try? String(contentsOf: calls, encoding: .utf8)) ?? "").split(separator: "\n").map(String.init))
            }
            try await self.until { seen().count >= 2 }
            XCTAssertEqual(seen(), ["meter tick --json", "link refresh"])
        }
    }

    func testUpkeepReadsAnErrorKeyAsFailure() {
        typealias U = UpkeepModel
        XCTAssertEqual(U.reportedError(Data(#"{"error":"no ps"}"#.utf8)), "no ps")
        XCTAssertNil(U.reportedError(Data(#"{"ticked":true,"reniced":[]}"#.utf8)))
        XCTAssertNil(U.reportedError(Data("linked sofia".utf8)))
    }

    @MainActor func testUpkeepSurfacesAMeterErrorAsAPopoverLine() async throws {
        setenv("FAKE_CPU_GUARD_METER_ERROR", "process table unreadable", 1)
        defer { unsetenv("FAKE_CPU_GUARD_METER_ERROR") }
        try await withFakeAsync { cli, _ in
            let model = GuardModel(cli: cli)
            model.refresh()
            try await self.until { model.status != nil }
            let up = UpkeepModel(cli: cli, guardModel: model)
            XCTAssertNil(up.problemLine)
            up.step()
            try await self.until { up.problemLine != nil }
            XCTAssertTrue(up.problemLine?.contains("meter") == true)
            XCTAssertTrue(up.summary.first?.contains("process table unreadable") == true)
        }
    }

    @MainActor func testUpkeepFailureWritesItsLogLineAndTheLineClearsAfterAGoodTick() throws {
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent("upkeep-\(UUID().uuidString)")
        defer { try? FileManager.default.removeItem(at: dir) }
        let log = AppLog(directory: dir)
        let up = UpkeepModel(cli: Decoded.cli(), guardModel: nil, log: log)
        let good = CLIResult(stdout: Data(#"{"ticked":true}"#.utf8), stderr: "")
        func text() -> String { (try? String(contentsOf: log.fileURL, encoding: .utf8)) ?? "" }

        up.took(.meter, .failure(.exit("cpu-guard meter tick", 1, "no ps")), "cpu-guard meter tick")
        XCTAssertEqual(up.problemLine, "Background upkeep is failing (meter): see Help › Show Log.")
        XCTAssertTrue(text().contains("ERROR [upkeep] cpu-guard meter tick exited 1: no ps"), text())

        up.took(.meter, .failure(.exit("cpu-guard meter tick", 1, "no ps")), "cpu-guard meter tick")
        XCTAssertEqual(text().components(separatedBy: "no ps").count - 1, 1, "the same failure is logged once")

        up.took(.meter, .success(good), "cpu-guard meter tick")
        XCTAssertNil(up.problemLine, "a good tick clears the popover line")
        XCTAssertTrue(up.summary.isEmpty)
        XCTAssertTrue(text().contains("INFO [upkeep] cpu-guard meter tick works again"), text())
    }

    @MainActor func testAnErrorKeyInAGoodExitIsAFailureToo() {
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent("upkeep-\(UUID().uuidString)")
        defer { try? FileManager.default.removeItem(at: dir) }
        let log = AppLog(directory: dir)
        let up = UpkeepModel(cli: Decoded.cli(), guardModel: nil, log: log)
        up.took(.meter, .success(CLIResult(stdout: Data(#"{"error":"table unreadable"}"#.utf8), stderr: "")), "cpu-guard meter tick")
        XCTAssertNotNil(up.problemLine)
        XCTAssertTrue((try? String(contentsOf: log.fileURL, encoding: .utf8))?.contains("table unreadable") == true)
    }

    func testTheHeadShowsHowLongJobsBesideTheLineHaveHeldItUp() throws {
        var s = try pro()
        let head = try XCTUnwrap(s.queue.first)
        XCTAssertNil(JobText.heldUp(s, head))
        s.backfillDelay = .init(head: head.ticket, seconds: 95)
        XCTAssertEqual(JobText.heldUp(s, head), "1m 35s, by jobs that started beside the line")
        XCTAssertNil(JobText.heldUp(s, s.queue[1]), "only the head it is holding up")
        s.backfillDelay = .init(head: head.ticket, seconds: 12)
        XCTAssertEqual(JobText.heldUp(s, head), "12s, by jobs that started beside the line")
        s.backfillDelay = .init(head: head.ticket, seconds: 3)
        XCTAssertEqual(JobText.heldUp(s, head), "3s, by jobs that started beside the line")
        s.backfillDelay = .init(head: head.ticket, seconds: 7500)
        XCTAssertEqual(JobText.heldUp(s, head), "2h 5m, by jobs that started beside the line")
        s.backfillDelay = .init(head: head.ticket, seconds: 1e30)
        s.backfillDelay = .init(head: head.ticket, seconds: Shown.Kind.seconds.ceiling)
        XCTAssertNotNil(JobText.heldUp(s, head))
        for over in [Shown.Kind.seconds.ceiling + 1, 1e30, Double.greatestFiniteMagnitude] {
            s.backfillDelay = .init(head: head.ticket, seconds: over)
            XCTAssertNil(JobText.heldUp(s, head), "\(over)")
        }
        for hidden in [0.0, 0.9, -5, -1e30, Double.nan, Double.infinity, -Double.infinity] {
            s.backfillDelay = .init(head: head.ticket, seconds: hidden)
            XCTAssertNil(JobText.heldUp(s, head), "\(hidden)")
        }
        XCTAssertNil(JobText.heldUp(nil, head))
    }

    func testARunningRowShowsWhenItExpectsToEnd() throws {
        let r = try pro().running
        let end = try XCTUnwrap(Elapsed.date(try XCTUnwrap(r[0].estEnd)))
        XCTAssertEqual(JobText.endsIn(r[0], now: end.addingTimeInterval(-250)), "about 4m from now")
        XCTAssertEqual(JobText.endsIn(r[0], now: end.addingTimeInterval(-10)), "any moment now")
        XCTAssertEqual(JobText.endsIn(r[0], now: end.addingTimeInterval(-1800)), "about 30m from now")
        XCTAssertEqual(JobText.endsIn(r[0], now: end), "any moment now")
        XCTAssertEqual(JobText.endsIn(r[0], now: end.addingTimeInterval(1)), "running longer than expected")
        XCTAssertEqual(JobText.endsIn(r[0], now: end.addingTimeInterval(60)), "running longer than expected")
        XCTAssertEqual(JobText.endsIn(r[0], now: end.addingTimeInterval(3 * 3600)), "running longer than expected")
        let ahead: [(Double, String)] = [
            (29, "any moment now"), (30, "about 30s from now"), (59, "about 59s from now"), (60, "about 1m from now"),
            (3599, "about 59m from now"), (3600, "about 1h from now"), (3 * 3600, "about 3h from now"),
            (86399, "about 23h from now"), (86400, "about 1d from now"), (3 * 86400, "about 3d from now"),
        ]
        for (seconds, words) in ahead {
            XCTAssertEqual(JobText.endsIn(r[0], now: end.addingTimeInterval(-seconds)), words, "\(seconds) s ahead")
        }
        XCTAssertNil(JobText.endsIn(r[0], now: Date(timeIntervalSinceReferenceDate: 1e30)))
        XCTAssertNil(JobText.endsIn(r[0], now: Date(timeIntervalSinceReferenceDate: -1e30)))
        XCTAssertNil(JobText.endsIn(r[0], now: Date(timeIntervalSinceReferenceDate: .nan)))
        XCTAssertNil(JobText.endsIn(r[0], now: Date(timeIntervalSinceReferenceDate: .infinity)))
        XCTAssertNil(JobText.endsIn(r[0], now: Date(timeIntervalSinceReferenceDate: -.infinity)))
        XCTAssertNil(JobText.endsIn(r[1], now: end), "no estimate: nothing claimed")
    }

    func testHugeFiniteNumbersDecodeAndRenderWithoutTrapping() throws {
        for huge in [1e30, -1e30] {
            var doc = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(contentsOf: Self.fake.appendingPathComponent("status-pro-sample.json"))) as? [String: Any])
            for key in ["cores_busy", "load_limit", "mem_total_gb", "mem_avail_gb", "mem_reserve_gb", "mem_free_gb"] { doc[key] = huge }
            doc["backfill_delay"] = ["head": "t-18", "seconds": huge]
            var running = try XCTUnwrap(doc["running"] as? [[String: Any]])
            for i in running.indices { for key in ["cores_used", "mem_need_gb", "mem_now_gb", "mem_peak_gb"] { running[i][key] = huge } }
            doc["running"] = running
            var peers = try XCTUnwrap(doc["peers"] as? [[String: Any]])
            for i in peers.indices { for key in ["cores_free", "mem_free_gb", "cap_cores", "used_cores"] { peers[i][key] = huge } }
            doc["peers"] = peers
            let s = try Decoded.status(JSONSerialization.data(withJSONObject: doc))
            _ = s.litCores(pool: 8)
            _ = s.loadText
            for r in s.running { _ = JobText.sizeWords(r); _ = JobText.endsIn(r, now: Date()); _ = r.useText; _ = r.useWords }
            for q in s.queue { _ = JobText.heldUp(s, q) }
            for p in s.peers { _ = JobText.peerLine(p); _ = JobText.capLine(p, capPct: 50) }
            _ = JobText.linkedFree(s)
            _ = Shown.gb(huge)

            var procs = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(contentsOf: Self.fake.appendingPathComponent("procs-sample.json"))) as? [String: Any])
            var other = try XCTUnwrap(procs["other"] as? [[String: Any]])
            for i in other.indices { other[i]["cpu"] = huge; other[i]["rss_mb"] = huge }
            procs["other"] = other
            let p = try Decoded.procs(JSONSerialization.data(withJSONObject: procs))
            for o in p.other { _ = Shown.pointsPhrase(o.cpu); _ = Shown.memoryMB(o.rssMB) }
            _ = Shown.bytes(huge)
            _ = Shown.percent(huge)
        }
    }

    func testNonFiniteNumbersHideTheirLineInsteadOfShowingZero() throws {
        for bad in [Double.nan, .infinity, -.infinity] {
            var s = try Decoded.status(Data(contentsOf: Self.fake.appendingPathComponent("status-pro-sample.json")))
            s.memFreeGB = bad
            s.loadLimit = bad
            for i in s.running.indices { s.running[i].memNeedGB = bad; s.running[i].coresUsed = bad }
            for i in s.peers.indices { s.peers[i].coresFree = bad; s.peers[i].memFreeGB = bad }
            XCTAssertNil(JobRam(s), "\(bad)")
            XCTAssertFalse(s.loadText.contains("nan") || s.loadText.contains("inf"))
            for r in s.running {
                XCTAssertNil(JobText.size(r))
                XCTAssertNil(JobText.sizeWords(r))
            }
            XCTAssertNil(s.litCores(pool: 8), "\(bad)")
            for p in s.peers.filter(\.reachable) where p.unusable == nil {
                let line = JobText.peerLine(p)
                XCTAssertEqual(line, "– cores free · – free")
            }
            XCTAssertNil(JobText.linkedFree(s), "\(bad)")
            let nowBad = Date(timeIntervalSinceReferenceDate: bad)
            XCTAssertEqual(Elapsed.short(since: "2026-12-14T21:25:00-08:00", now: nowBad), "–")
            XCTAssertEqual(Elapsed.text(since: "2026-12-14T21:25:00-08:00", now: nowBad), "–")
            let agent = ProcsSnapshot.Agent(claudePid: 1, folder: "x")
            XCTAssertEqual(WhoUses.loweredWords(agent, now: nowBad), "lowered")
        }
    }

    @MainActor func testTheModelSendsEachControlAsOneCall() async throws {
        try await withFakeAsync { cli, dir in
            let model = GuardModel(cli: cli)
            model.refresh()
            try await self.until { model.status != nil }
            model.setMem("Jtools", 12)
            XCTAssertEqual(model.memGB(named: "Jtools"), 12)
            model.setSofia("Jtools", .no)
            model.setBackfill(.easy)
            model.setLink(on: false)
            model.setLinkDefault(on: false)
            model.setCap(60)
            model.setRenice(on: false, cores: 0.8, after: 60)
            try await self.until { model.capPct == 60 && !model.linkOn && !model.reniceOn && model.backfill == .easy
                && model.sofia(named: "Jtools") == .no && model.pendingMem.isEmpty && model.pendingSofia.isEmpty
                && model.pendingBackfill == nil && model.pendingLinkOn == nil && model.pendingLinkDefault == nil
                && model.pendingCap == nil && model.pendingRenice == nil }
            XCTAssertFalse(model.linkDefault)
            model.setMem("Jtools", nil)
            try await self.until { model.pendingMem.isEmpty && model.memGB(named: "Jtools") == nil }
            model.linkCheck("sofia")
            try await self.until { model.linkNote != nil }
            XCTAssertEqual(model.linkNote, "sofia: reachable, guard 0.1.10")
            let calls = try String(contentsOf: dir.appendingPathComponent("calls.log"), encoding: .utf8).split(separator: "\n").map(String.init)
            XCTAssertEqual(Set(calls), ["lane set Jtools --mem 12", "lane set Jtools --sofia no", "pool set-backfill easy", "link sofia off",
                                        "link set-default off", "link set-cap 60", "meter set --renice off --cores 0.8 --after 60",
                                        "lane set Jtools --mem auto", "link check sofia"])
        }
    }

    private func withFakeAsync(_ body: (GuardCLI, URL) async throws -> Void) async throws {
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent("fake-cpu-guard-\(UUID().uuidString)")
        setenv("FAKE_CPU_GUARD_DIR", dir.path, 1)
        setenv("FAKE_CPU_GUARD_SAMPLE", Self.fake.appendingPathComponent("status-pro-sample.json").path, 1)
        defer { unsetenv("FAKE_CPU_GUARD_DIR"); unsetenv("FAKE_CPU_GUARD_SAMPLE"); try? FileManager.default.removeItem(at: dir) }
        try await body(Decoded.cli(path: Self.fake.appendingPathComponent("cpu-guard").path), dir)
    }

    @MainActor private func until(_ cond: () -> Bool) async throws {
        let end = Date().addingTimeInterval(15)
        while !cond() && Date() < end { try await Task.sleep(nanoseconds: 50_000_000) }
        XCTAssertTrue(cond(), "the fake CLI did not answer in time")
    }

    func testTheMeterProcsDecode() throws {
        let p = try meter()
        let c = try XCTUnwrap(p.classes)
        XCTAssertEqual(c, ProcsSnapshot.Classes(inLine: 1.6, agentsOutside: 3.4, agentRuntime: 0.3, jApps: 2.1, system: 0.9, other: 0.2, idle: 1.5))
        XCTAssertEqual(p.agents.map(\.session), ["55a6e18b", "54a32719"])
        XCTAssertEqual(p.agents[0].reniced.map(\.comm), ["node", "python3.9"])
        XCTAssertEqual(p.agents[0].outsideCores, 3.4)
        XCTAssertNotNil(p.agents[0].hotSince)
        XCTAssertNil(p.agents[1].hotSince)
        XCTAssertEqual(p.systemTop.map(\.comm), ["backupd", "mds_stores"])
        XCTAssertEqual(p.jAppsTop.map(\.comm), ["Pro Tools", "Shortcuts"])
        XCTAssertEqual(p.systemTop.map(\.approx), [true, true])
        XCTAssertEqual(p.jAppsTop.map(\.approx), [false, false])
    }

    func testTheUseBarSumsToWholeAndNeverNegative() throws {
        let c = try XCTUnwrap(try meter().classes)
        XCTAssertEqual(try XCTUnwrap(WhoUses.fractions(c)).reduce(0, +), 1, accuracy: 1e-9)
        XCTAssertEqual(WhoUses.slices(c).map(\.kind), ["inLine", "agentsOutside", "agentRuntime", "jApps", "system", "other", "idle"])
        var odd = c; odd.idle = -0.4; odd.system = -1
        XCTAssertNil(WhoUses.fractions(odd), "a negative slice is no reading, never a smaller bar")
        XCTAssertNil(WhoUses.fractions(ProcsSnapshot.Classes()), "nothing measured draws nothing")
    }

    func testAgentsOutsideTheLineAndTheLoweredBadge() throws {
        let p = try meter()
        XCTAssertEqual(WhoUses.outsideAgents(p).map(\.name), ["CPUsavior", "Jtools"], "most cores outside the line first")
        var calm = p; calm.agents[1].outsideCores = 0.01
        XCTAssertEqual(WhoUses.outsideAgents(calm).map(\.name), ["CPUsavior"], "an agent under 0.05 cores outside is left out")
        let a = p.agents[0]
        let now = try XCTUnwrap(Elapsed.date("2026-12-14T21:24:30-08:00"))
        XCTAssertEqual(WhoUses.loweredWords(a, now: now), "lowered 3m ago")
        XCTAssertEqual(WhoUses.loweredDetail(a), "Priority lowered to nice +10 for node (40201), python3.9 (40330). It keeps running; the change cannot be undone.")
        XCTAssertEqual(WhoUses.loweredWords(p.agents[1], now: now), "lowered")
    }

    func testJAppsAndSystemRowsAreReadOnly() throws {
        let rows = try meter().readOnlyRows
        XCTAssertEqual(rows.map(\.comm), ["backupd", "mds_stores", "Pro Tools", "Shortcuts"])
        XCTAssertEqual(rows.map(\.group), [.system, .system, .jApps, .jApps])
        let src = try String(contentsOf: Self.sourceDir.appendingPathComponent("WhoUses.swift"), encoding: .utf8)
        XCTAssertEqual(src.components(separatedBy: "Button(").count - 1, 1, "WhoUses.swift has one button: the section's own show/hide")
        XCTAssertFalse(src.contains("GuardCommand") || src.contains("model.") || src.contains("cli."), "no CLI call from the read-only view")
        XCTAssertFalse(src.contains("onTapGesture") || src.contains("contextMenu"))
    }

    func testNoViewWritesAnythingItself() throws {
        let banned = ["FileManager.default.createFile", "write(to:", "FileHandle(forWritingAtPath", ".cpu-guard/", "setpriority", "SIGSTOP", "SIGKILL"]
        for name in ["JobFacts", "Chips", "PeerStrip", "WhoUses", "LinkPanes", "Upkeep"] {
            let src = try String(contentsOf: Self.sourceDir.appendingPathComponent("\(name).swift"), encoding: .utf8)
            for b in banned { XCTAssertFalse(src.contains(b), "\(name).swift contains \(b)") }
        }
    }

    static var sourceDir: URL {
        fake.deletingLastPathComponent().deletingLastPathComponent().appendingPathComponent("Sources/CPUGuard")
    }

    func testTheNewTipsKeepBoardTalk() {
        XCTAssertEqual(HouseTips.problems(HouseTips.all), [])
        XCTAssertEqual(HouseTips.full("x").body, "x")
    }

    func testTheNewCustomizeFieldsStartBare() throws {
        let display = try XCTUnwrap(CustomizeArea.all.first { $0.id == "display" })
        XCTAssertEqual(display.field("jobram")?.on, true, "the RAM ring sits beside the cores ring (§11.1)")
        XCTAssertEqual(display.field("other")?.label, "Who's using the Mac")
        let rows = try XCTUnwrap(CustomizeArea.all.first { $0.id == "rows" })
        XCTAssertEqual(rows.field("mem")?.on, false)
        XCTAssertEqual(rows.field("size")?.on, true)
        XCTAssertEqual(rows.field("size")?.needs, "use")
        XCTAssertEqual(rows.field("mac")?.on, false, "a local chip on every row starts off; a job sent away always says so")
        let links = try XCTUnwrap(CustomizeArea.all.first { $0.id == "links" })
        XCTAssertEqual(links.title, "Linked Macs")
    }

    @MainActor func testRenicePrefsKeepToTheirChoices() {
        let d = UserDefaults(suiteName: "cpu-guard-test-\(UUID().uuidString)")!
        XCTAssertEqual(AppPrefs.loadRenice(d, AppPrefs.reniceCoresKey, 0.8, choices: AppPrefs.reniceCoresChoices), 0.8)
        d.set(0.5, forKey: AppPrefs.reniceCoresKey)
        XCTAssertEqual(AppPrefs.loadRenice(d, AppPrefs.reniceCoresKey, 0.8, choices: AppPrefs.reniceCoresChoices), 0.5)
        d.set(7.0, forKey: AppPrefs.reniceCoresKey)
        XCTAssertEqual(AppPrefs.loadRenice(d, AppPrefs.reniceCoresKey, 0.8, choices: AppPrefs.reniceCoresChoices), 0.8, "a stored value off the list is refused")
        d.set(120, forKey: AppPrefs.reniceAfterKey)
        XCTAssertEqual(AppPrefs.loadRenice(d, AppPrefs.reniceAfterKey, 60, choices: AppPrefs.reniceAfterChoices), 120)
    }
}
