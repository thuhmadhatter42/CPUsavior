import XCTest
@testable import CPUGuard

/// The one process runner (Runner.run): every child the app starts goes through it, the CLI and the Connect scripts alike.
final class RunnerTests: XCTestCase {
    func testOutputAndExitCodeComeBack() {
        guard case let .success(o) = Runner.run("/bin/sh", ["-c", "echo ' out '; echo err >&2; exit 3"], timeout: 5) else { return XCTFail() }
        XCTAssertEqual(o.status, 3)
        XCTAssertEqual(o.stdoutText, "out")
        XCTAssertEqual(o.stderr, "err")
        XCTAssertFalse(o.timedOut)
    }

    func testATooLongRunIsStoppedAndSaysSo() {
        let t0 = Date()
        guard case let .success(o) = Runner.run("/bin/sleep", ["5"], timeout: 0.3) else { return XCTFail() }
        XCTAssertTrue(o.timedOut)
        XCTAssertEqual(o.status, -1)
        XCTAssertLessThan(Date().timeIntervalSince(t0), 3)
    }

    func testThePythonPathGoesInFront() {
        guard case let .success(o) = Runner.run("/bin/sh", ["-c", "echo $PATH"], env: ["PATH": "/x"], timeout: 5) else { return XCTFail() }
        XCTAssertEqual(o.stdoutText, Runner.pathPrefix + ":/x")
    }

    func testAMissingProgramIsNotFound() {
        guard case .failure(.notFound("/nonexistent/x")) = Runner.run("/nonexistent/x", [], timeout: 1) else { return XCTFail() }
    }

    /// A child that ends at once is never read as "no answer": 40 instant runs, none waits out its timeout.
    func testInstantExitsNeverWaitOutTheTimeout() {
        let t0 = Date()
        for _ in 0..<40 {
            guard case let .success(o) = Runner.run("/usr/bin/true", [], timeout: 3) else { return XCTFail() }
            XCTAssertFalse(o.timedOut)
        }
        XCTAssertLessThan(Date().timeIntervalSince(t0), 3)
    }

    /// The log names a command one way, whoever ran it.
    func testACommandIsShownOneWay() {
        XCTAssertEqual(Runner.shown("/x/cpu-guard", ["lane", "set", "a b"]), "/x/cpu-guard lane set 'a b'")
        XCTAssertEqual(GuardCLI(path: "/x/cpu-guard").display(.pool(3)), "/x/cpu-guard pool set 3")
    }
}
