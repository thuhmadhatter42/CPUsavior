import Foundation

enum Whole {
    static let limit = 1e9

    static func finite(_ x: Double) -> Int? {
        guard x.isFinite else { return nil }
        return Int(max(-limit, min(limit, x)))
    }
}
