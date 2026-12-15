import XCTest
@testable import CPUGuard

final class LoginItemTests: XCTestCase {
    private let home = "/Applications/CPU Savior.app"
    private let trashed = "/Volumes/J2023/.Trashes/501/swap-idle/app/CPU Savior.app"

    func testEveryWantedStatusAndRecordedPathHasItsPlan() {
        let table: [(wanted: Bool, registered: Bool, recorded: String?, plan: LoginAction)] = [
            (true, true, nil, .reregister),
            (true, true, home, .none),
            (true, true, trashed, .reregister),
            (true, false, nil, .register),
            (true, false, home, .userTurnedOff),
            (true, false, trashed, .register),
            (false, true, nil, .unregister),
            (false, true, home, .unregister),
            (false, true, trashed, .unregister),
            (false, false, nil, .none),
            (false, false, home, .none),
            (false, false, trashed, .none),
        ]
        XCTAssertEqual(table.count, 12)
        XCTAssertEqual(LoginPlan.rules.count, 12)
        for row in table {
            XCTAssertEqual(LoginPlan.decide(wanted: row.wanted, runningPath: home, registered: row.registered, registeredPath: row.recorded), row.plan,
                           "wanted \(row.wanted), registered \(row.registered), recorded \(row.recorded ?? "none")")
        }
    }

    func testACopyOutsideApplicationsNeverTouchesTheItem() {
        for wanted in [true, false] {
            for registered in [true, false] {
                XCTAssertEqual(LoginPlan.decide(wanted: wanted, runningPath: trashed, registered: registered, registeredPath: home), .leaveAlone)
            }
        }
    }

    private final class FakeSystem {
        var registered: Bool
        var calls: [String] = []
        init(registered: Bool) { self.registered = registered }
        var system: LoginSystem {
            LoginSystem(registered: { self.registered },
                        register: { self.calls.append("register"); self.registered = true },
                        unregister: { self.calls.append("unregister"); self.registered = false },
                        status: { self.registered ? "on" : "off" })
        }
    }

    private func scratch() -> (UserDefaults, AppLog, URL) {
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent("login-\(UUID().uuidString)")
        let defaults = UserDefaults(suiteName: "login-\(UUID().uuidString)")!
        return (defaults, AppLog(directory: dir), dir)
    }

    @MainActor func testSwitchedOffInSettingsTurnsTheToggleOffAndDoesNotRegisterAgain() throws {
        let (defaults, log, dir) = scratch()
        defer { try? FileManager.default.removeItem(at: dir) }
        defaults.set(home, forKey: "loginItemRegisteredPath")
        let fake = FakeSystem(registered: false)
        var toggledOff = 0
        LoginItem.sync(wanted: true, runningPath: home, defaults: defaults, system: fake.system, log: log) { toggledOff += 1 }
        XCTAssertEqual(toggledOff, 1)
        XCTAssertEqual(fake.calls, [])
        XCTAssertNil(defaults.string(forKey: "loginItemRegisteredPath"))
        let text = try String(contentsOf: log.fileURL, encoding: .utf8)
        XCTAssertTrue(text.contains("switched off in System Settings"), text)
        LoginItem.sync(wanted: false, runningPath: home, defaults: defaults, system: fake.system, log: log) { toggledOff += 1 }
        XCTAssertEqual([toggledOff, fake.calls.count], [1, 0], "the toggle now says off: nothing more happens")
    }

    @MainActor func testTurningItOnAgainAfterTheUsersOffRegisters() {
        let (defaults, log, dir) = scratch()
        defer { try? FileManager.default.removeItem(at: dir) }
        let fake = FakeSystem(registered: false)
        LoginItem.sync(wanted: true, runningPath: home, defaults: defaults, system: fake.system, log: log) { XCTFail("no one switched it off") }
        XCTAssertEqual(fake.calls, ["register"])
        XCTAssertEqual(defaults.string(forKey: "loginItemRegisteredPath"), home)
    }

    @MainActor func testRegisteredForAnotherCopyMovesToThisOne() {
        let (defaults, log, dir) = scratch()
        defer { try? FileManager.default.removeItem(at: dir) }
        defaults.set(trashed, forKey: "loginItemRegisteredPath")
        let fake = FakeSystem(registered: true)
        LoginItem.sync(wanted: true, runningPath: home, defaults: defaults, system: fake.system, log: log) { XCTFail("still on in Settings") }
        XCTAssertEqual(fake.calls, ["unregister", "register"])
        XCTAssertEqual(defaults.string(forKey: "loginItemRegisteredPath"), home)
    }

    @MainActor func testNoSystemOnAnOldMacLogsAWarning() throws {
        let (defaults, log, dir) = scratch()
        defer { try? FileManager.default.removeItem(at: dir) }
        LoginItem.sync(wanted: true, runningPath: home, defaults: defaults, system: nil, log: log) { XCTFail("not asked") }
        XCTAssertTrue(try String(contentsOf: log.fileURL, encoding: .utf8).contains("needs macOS 13"))
    }
}
