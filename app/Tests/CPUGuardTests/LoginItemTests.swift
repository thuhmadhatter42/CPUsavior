import XCTest
@testable import CPUGuard

final class LoginItemTests: XCTestCase {
    private let home = "/Applications/CPU Savior.app"
    private let trashed = "/Volumes/J2023/.Trashes/501/swap-idle/app/CPU Savior.app"

    func testEnabledButRegisteredForAnotherCopyIsRegisteredAgain() {
        XCTAssertEqual(LoginPlan.decide(wanted: true, runningPath: home, registered: true, registeredPath: trashed), .reregister)
    }

    func testEnabledWithNoRecordedPathIsRegisteredAgainOnce() {
        XCTAssertEqual(LoginPlan.decide(wanted: true, runningPath: home, registered: true, registeredPath: nil), .reregister)
    }

    func testEnabledForThisCopyIsLeftAsItIs() {
        XCTAssertEqual(LoginPlan.decide(wanted: true, runningPath: home, registered: true, registeredPath: home), .none)
    }

    func testWantedAndNotRegisteredRegisters() {
        XCTAssertEqual(LoginPlan.decide(wanted: true, runningPath: home, registered: false, registeredPath: nil), .register)
    }

    func testNotWantedUnregistersOnlyWhenRegistered() {
        XCTAssertEqual(LoginPlan.decide(wanted: false, runningPath: home, registered: true, registeredPath: home), .unregister)
        XCTAssertEqual(LoginPlan.decide(wanted: false, runningPath: home, registered: false, registeredPath: nil), .none)
    }

    func testACopyOutsideApplicationsNeverTouchesTheItem() {
        for wanted in [true, false] {
            for registered in [true, false] {
                XCTAssertEqual(LoginPlan.decide(wanted: wanted, runningPath: trashed, registered: registered, registeredPath: home), .leaveAlone)
            }
        }
    }
}
