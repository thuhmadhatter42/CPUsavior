import Foundation
import XCTest
@testable import CPUGuard

class DecodingTestCase: XCTestCase {
    override func setUp() {
        super.setUp()
        Decoded.begin()
    }

    override func tearDown() {
        Decoded.end()
        super.tearDown()
    }
}

enum Decoded {
    private static func fresh() -> URL {
        FileManager.default.temporaryDirectory.appendingPathComponent("decoded-\(UUID().uuidString)", isDirectory: true)
    }

    static var logDirectory = fresh()

    static func begin() { logDirectory = fresh() }

    static func end() { try? FileManager.default.removeItem(at: logDirectory) }

    static func status(_ data: Data) throws -> GuardStatus {
        try GuardStatus.decode(data, log: AppLog(directory: logDirectory), drops: RowDrops())
    }

    static func procs(_ data: Data) throws -> ProcsSnapshot {
        try ProcsSnapshot.decode(data, log: AppLog(directory: logDirectory), drops: RowDrops())
    }

    static func cli(path: String = GuardCLI.resolvedPath()) -> GuardCLI {
        GuardCLI(path: path, log: AppLog(directory: logDirectory), drops: RowDrops())
    }
}
