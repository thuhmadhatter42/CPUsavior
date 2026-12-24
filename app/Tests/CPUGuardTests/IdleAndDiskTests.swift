import XCTest
@testable import CPUGuard

final class IdleAndDiskTests: DecodingTestCase {
    private let now = Elapsed.date("2026-12-12T12:00:00-08:00")!

    private func status(running: String = "", waiting: String = "", top: String = "", lane: String = "a", label: String = "swift build") throws -> GuardStatus {
        let json = #"{"version":"0.1.19","host":"h","pool":8,"cores_in_use":2,"load":[1,1,1],"lanes":[]\#(top),"# +
            #""running":[{"ticket":"t-1","lane":"\#(lane)","who":"","label":"\#(label)","cores":2,"pids":[1],"since":"2026-12-12T09:00:00-08:00"\#(running)}],"# +
            #""queue":[{"ticket":"t-2","lane":"b","who":"","label":"","position":1,"since":"2026-12-12T11:00:00-08:00","blocked_by":"cores"\#(waiting)}]}"#
        return try Decoded.status(Data(json.utf8))
    }

    private func job(idle seconds: Int, lane: String = "a", label: String = "swift build") throws -> GuardStatus.RunningJob {
        let since = ISO8601DateFormatter().string(from: now.addingTimeInterval(-Double(seconds)))
        return try XCTUnwrap(try status(running: #","idle_since":"\#(since)""#, lane: lane, label: label).running.first)
    }

    private func log() -> String {
        (try? String(contentsOf: AppLog(directory: Decoded.logDirectory).fileURL, encoding: .utf8)) ?? ""
    }

    func testWithoutTheFieldOrWithNullAJobSaysNothing() throws {
        for extra in ["", #","idle_since":null"#] {
            let j = try XCTUnwrap(try status(running: extra).running.first)
            XCTAssertNil(j.idleSince)
            XCTAssertNil(JobText.idleChip(j, now: now))
            XCTAssertNil(JobText.idleWords(j, now: now))
            XCTAssertEqual(JobText.chipWords(j, status: nil, namesMac: false, now: now), [])
        }
        XCTAssertFalse(log().contains("idle time"))
    }

    func testTheRowAndTheHoverAtTenMinutesAnHourAndADay() throws {
        for (seconds, chip, long) in [(600, "idle 10m", "10 minutes"), (59 * 60, "idle 59m", "59 minutes"), (3600, "idle 1h", "1 hour"),
                                      (3900, "idle 1h", "1 hour 5 minutes"), (26 * 3600, "idle 1d", "1 day 2 hours")] {
            let j = try job(idle: seconds)
            XCTAssertEqual(JobText.idleChip(j, now: now), chip)
            XCTAssertEqual(JobText.idleWords(j, now: now), "a · swift build. Used almost no CPU for \(long). It may be waiting for a person or another program.")
            XCTAssertEqual(JobText.chipWords(j, status: nil, namesMac: false, now: now), ["idle for \(long)"])
        }
    }

    func testAJobWithNoLabelNamesItsLaneAndLongNamesStayWhole() throws {
        XCTAssertEqual(JobText.idleWords(try job(idle: 1380, label: ""), now: now),
                       "a. Used almost no CPU for 23 minutes. It may be waiting for a person or another program.")
        let lane = String(repeating: "lane-", count: 20), label = String(repeating: "label ", count: 40)
        let words = try XCTUnwrap(JobText.idleWords(try job(idle: 1380, lane: lane, label: label), now: now))
        XCTAssertTrue(words.hasPrefix("\(lane) · \(label). Used"))
        XCTAssertEqual(JobText.idleChip(try job(idle: 1380, lane: lane, label: label), now: now), "idle 23m")
    }

    func testAStartInTheFutureSaysNothing() throws {
        XCTAssertNil(JobText.idleChip(try job(idle: -30), now: now))
    }

    func testAnUnreadableIdleTimeKeepsTheJobAndIsLoggedOnce() throws {
        for bad in [#""soon""#, "7"] {
            let drops = RowDrops()
            let log = AppLog(directory: Decoded.logDirectory)
            let json = #"{"version":"0.1.19","host":"h","pool":8,"cores_in_use":2,"load":[],"lanes":[],"queue":[],"running":[{"ticket":"t-bad","lane":"a","who":"","label":"","cores":2,"pids":[1],"since":"2026-12-12T09:00:00-08:00","idle_since":\#(bad)}]}"#
            let before = self.log().components(separatedBy: "the idle time of t-bad").count
            for _ in 0..<3 {
                let s = try GuardStatus.decode(Data(json.utf8), log: log, drops: drops)
                XCTAssertEqual(s.running.map(\.ticket), ["t-bad"])
                XCTAssertNil(s.running[0].idleSince)
            }
            XCTAssertEqual(self.log().components(separatedBy: "the idle time of t-bad").count, before + 1)
        }
    }

    func testADiskHoldShowsOnTheWaitingJobInTheEnginesWords() throws {
        let fields = #","disk_waiting":40,"disk_normal":3,"disk_limit":24,"disk_holding":true,"disk_opens_at":"2026-12-12T12:10:00-08:00""#
        let reason = "disk: 40 programs waiting on disk, normal here 3, waits above 24, one job may go in from 12:10"
        let s = try status(waiting: #","reason":"\#(reason)""#, top: fields)
        var w = try XCTUnwrap(s.queue.first)
        w.blockedBy = "disk"
        XCTAssertEqual(JobText.headReason(s, w, now: now), reason)
        XCTAssertEqual(WhyLabel.symbol(w.blockedBy), "internaldrive")
    }

    func testADiskHoldWithNoReasonStillReadsInPlainWords() throws {
        var w = try XCTUnwrap(try status().queue.first)
        w.blockedBy = "disk"
        XCTAssertEqual(w.why, "disk busy")
        w.blockedBy = "disk job"
        XCTAssertEqual(w.why, "waits for a disk job")
        XCTAssertEqual(WhyLabel.symbol(w.blockedBy), "internaldrive")
    }

    func testTheOtherHoldsKeepTheirPictures() {
        XCTAssertEqual(WhyLabel.symbol("door closed"), "lock.fill")
        XCTAssertEqual(WhyLabel.symbol("load"), "gauge")
        for by in ["cores", "memory", "ram", "ceiling", "ready"] { XCTAssertNil(WhyLabel.symbol(by)) }
    }

    private func outside(_ json: String) throws -> GuardStatus.OutsideLine? {
        try status(top: #","outside_line":\#(json)"#).outsideLine
    }

    private func procs() throws -> ProcsSnapshot {
        var p = ProcsSnapshot()
        p.agents = [ProcsSnapshot.Agent(claudePid: 1, lane: "Jtools", cpu: 100)]
        p.other = [ProcsSnapshot.Other(pid: 2, comm: "ffmpeg", cpu: 210, rssMB: 1)]
        return p
    }

    func testTheProgramsOutsideTheLineAreNamed() throws {
        let o = try outside(#"{"cores":3.4,"top":[{"name":"ffmpeg","cores":2.1},{"name":"Xcode","cores":1.0}]}"#)
        XCTAssertEqual(CPUDetail.outsideText(o), "Outside the line: ffmpeg 2.1, Xcode 1.0")
    }

    func testAQuarterOrMoreUnnamedSaysSo() throws {
        let o = try outside(#"{"cores":4.0,"top":[{"name":"ffmpeg","cores":3.0}]}"#)
        XCTAssertEqual(CPUDetail.outsideText(o), "Outside the line: ffmpeg 3.0; the rest is short-lived or system")
    }

    func testNoLineWhenTheFieldIsMissingEmptyOrNull() throws {
        XCTAssertNil(CPUDetail.outsideText(try status().outsideLine))
        XCTAssertNil(CPUDetail.outsideText(try outside(#"{"cores":2,"top":[]}"#)))
        XCTAssertNil(CPUDetail.outsideText(try outside("null")))
    }

    func testAnUnreadableOutsideLineKeepsTheStatusAndIsLoggedOnce() throws {
        let drops = RowDrops()
        let log = AppLog(directory: Decoded.logDirectory)
        let json = #"{"version":"0.1.19","host":"h","pool":8,"cores_in_use":2,"load":[],"lanes":[],"queue":[],"running":[],"outside_line":"lots"}"#
        for _ in 0..<3 { XCTAssertNil(try GuardStatus.decode(Data(json.utf8), log: log, drops: drops).outsideLine) }
        XCTAssertEqual(self.log().components(separatedBy: "the programs outside the line").count, 2)
    }

    func testTheProcsListStaysCompleteAndTheLineOnlyAdds() throws {
        var p = try procs()
        p.agents = [ProcsSnapshot.Agent(claudePid: 1, lane: "Jtools", cpu: 100, top: [.init(comm: "python3")])]
        let top = CPUDetail.top(p)
        XCTAssertEqual(top.map(\.name), ["ffmpeg", "Jtools"])
        let o = try outside(#"{"cores":3.5,"top":[{"name":"ffmpeg","cores":2.1},{"name":"python3","cores":0.6},{"name":"Xcode","cores":0.8}]}"#)
        XCTAssertEqual(CPUDetail.outsideText(o, shown: top.flatMap(\.programs)), "Outside the line: Xcode 0.8")
    }

    func testNamesAlreadyShownCountAsNamedForTheEnding() throws {
        let o = try outside(#"{"cores":4.0,"top":[{"name":"ffmpeg","cores":2.0},{"name":"Xcode","cores":1.5}]}"#)
        XCTAssertEqual(CPUDetail.outsideText(o, shown: ["ffmpeg"]), "Outside the line: Xcode 1.5")
        let short = try outside(#"{"cores":4.0,"top":[{"name":"ffmpeg","cores":2.0},{"name":"Xcode","cores":0.5}]}"#)
        XCTAssertEqual(CPUDetail.outsideText(short, shown: ["ffmpeg"]), "Outside the line: Xcode 0.5; the rest is short-lived or system")
    }

    func testNothingLeftToAddMeansNoLineAndALongNameStillMatches() throws {
        let o = try outside(#"{"cores":9,"top":[{"name":"com.apple.WebKit","cores":2.0}]}"#)
        XCTAssertNil(CPUDetail.outsideText(o, shown: ["com.apple.WebKit.GPU"]))
    }

    func testBadgesStayAheadOfTheNameAndTheIdleChip() {
        let items: [(ideal: CGFloat, floor: CGFloat?)] = [(30, nil), (70, nil), (100, 60)]
        let fit = Fit.widths(lead: (300, 60), items, always: 1, keep: 1, in: 240, spacing: 8)
        XCTAssertEqual(fit.lead, 124)
        XCTAssertEqual(fit.items, [30, 70, nil])
        let narrow = Fit.widths(lead: (300, 60), items, always: 1, keep: 1, in: 150, spacing: 8)
        XCTAssertEqual(narrow.lead, 112)
        XCTAssertEqual(narrow.items, [30, nil, nil])
    }

    func testAnIdleTimeFarFromNowIsLoggedOnceAndAFewSecondsAheadIsNot() throws {
        let iso = ISO8601DateFormatter()
        for (ticket, since, logged) in [("t-old", "1990-01-01T00:00:00Z", 1), ("t-ahead", iso.string(from: Date().addingTimeInterval(3600)), 1),
                                        ("t-skew", iso.string(from: Date().addingTimeInterval(5)), 0)] {
            let drops = RowDrops()
            let log = AppLog(directory: Decoded.logDirectory)
            let json = #"{"version":"0.1.19","host":"h","pool":8,"cores_in_use":2,"load":[],"lanes":[],"queue":[],"running":[{"ticket":"\#(ticket)","lane":"a","who":"","label":"","cores":2,"pids":[1],"since":"2026-12-12T09:00:00-08:00","idle_since":"\#(since)"}]}"#
            for _ in 0..<3 { _ = try GuardStatus.decode(Data(json.utf8), log: log, drops: drops) }
            XCTAssertEqual(self.log().components(separatedBy: "the idle time of \(ticket)").count, logged + 1, ticket)
        }
    }

    func testTheExpandedRowHasTheWholeSentence() throws {
        XCTAssertEqual(JobText.idleSentence(try job(idle: 1380), now: now),
                       "Used almost no CPU for 23 minutes. It may be waiting for a person or another program.")
    }

    func testTheNameShortensBeforeTheIdleChipIsLost() {
        let items: [(ideal: CGFloat, floor: CGFloat?)] = [(70, nil), (100, 60), (20, nil)]
        let fit = Fit.widths(lead: (200, 60), items, keep: 0, in: 240, spacing: 8)
        XCTAssertEqual(fit.lead, 162)
        XCTAssertEqual(fit.items, [70, nil, nil])
    }

    func testTheIdleChipIsLeftOutWholeWhenEvenTheShortNameLeavesNoRoom() {
        let items: [(ideal: CGFloat, floor: CGFloat?)] = [(70, nil), (20, nil)]
        let fit = Fit.widths(lead: (200, 60), items, keep: 0, in: 130, spacing: 8)
        XCTAssertEqual(fit.lead, 130)
        XCTAssertEqual(fit.items, [nil, nil])
    }

    func testARowWithNoIdleChipKeepsTheWholeName() {
        let fit = Fit.widths(lead: (200, 60), [(0, nil), (100, 60)], keep: 0, in: 300, spacing: 8)
        XCTAssertEqual(fit.lead, 200)
        XCTAssertEqual(fit.items, [nil, 92])
    }

    @MainActor func testEightCharactersOfALongNameStay() {
        XCTAssertEqual(WorkRowView.shortest("abcdefghijklmnop"), WorkRowView.shortest("abcd" + String(repeating: "z", count: 40) + "mnop"))
        XCTAssertGreaterThan(WorkRowView.shortest("abcdefghijklmnop"), 40)
    }

    func testTheNewTopFieldsChangeNothingElse() throws {
        let plain = try status()
        let full = try status(top: #","disk_waiting":null,"disk_normal":null,"disk_limit":null,"disk_holding":false,"disk_opens_at":null"#)
        XCTAssertEqual(plain, full)
    }
}
