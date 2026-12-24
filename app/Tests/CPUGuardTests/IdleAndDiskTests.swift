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

    func testTheNewTopFieldsChangeNothingElse() throws {
        let plain = try status()
        let full = try status(top: #","outside_line":{"cores":3.4,"top":[{"name":"Xcode","cores":1.1}]},"disk_waiting":null,"disk_normal":null,"disk_limit":null,"disk_holding":false,"disk_opens_at":null"#)
        XCTAssertEqual(plain, full)
    }
}
