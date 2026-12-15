import Foundation

enum StepRule {
    private static let lock = NSLock()
    private static var logged = Set<String>()

    static func label(_ shown: String, above: Bool, limit: String) -> String {
        "\(shown) (\(above ? "max" : "min") \(limit))"
    }

    static func note(_ what: String, _ shown: String, limit: String) {
        lock.lock()
        let fresh = logged.insert("\(what)|\(shown)|\(limit)").inserted
        lock.unlock()
        guard fresh else { return }
        AppLog.shared.error("stepper", "\(what) holds \(shown), outside its limit \(limit); showing it and stepping to the nearest end")
    }

    static func target(_ value: Int, in range: ClosedRange<Int>, by delta: Int) -> Int? {
        if value > range.upperBound { return delta < 0 ? range.upperBound : nil }
        if value < range.lowerBound { return delta > 0 ? range.lowerBound : nil }
        let size = abs(delta)
        let raw: Int
        if size <= 1 {
            raw = value + delta
        } else if delta > 0 {
            raw = (value / size + 1) * size
        } else {
            raw = value % size == 0 ? value - size : (value / size) * size
        }
        let to = min(range.upperBound, max(range.lowerBound, raw))
        return to == value ? nil : to
    }
}
