import Foundation
@testable import CPUGuard

enum Decoded {
    static let logDirectory = FileManager.default.temporaryDirectory.appendingPathComponent("decoded-\(UUID().uuidString)", isDirectory: true)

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
