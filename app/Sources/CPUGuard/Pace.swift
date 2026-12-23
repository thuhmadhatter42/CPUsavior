import Foundation

enum Pace {
    static let closedStatusSeconds: TimeInterval = 5
    static let closedProcsSeconds: TimeInterval = 6

    static func status(chosen: TimeInterval, open: Bool) -> TimeInterval {
        open ? chosen : max(chosen, closedStatusSeconds)
    }

    static func procs(open: Bool) -> TimeInterval {
        open ? House.procsPollSeconds : closedProcsSeconds
    }
}
