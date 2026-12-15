import Foundation

enum Shown {
    static let mark = "–"

    static func floorZero(_ v: Double) -> Double { v < 0 ? 0 : v }

    static func fraction(_ v: Double) -> Double { v.isFinite ? min(1, max(0, v)) : 0 }

    static func number(_ v: Double, places: Int = 1) -> String {
        v.isFinite ? String(format: "%.\(places)f", v) : mark
    }

    static func cores(_ v: Double) -> String { v.isFinite ? number(floorZero(v)) : mark }

    static func corePhrase(_ v: Double) -> String { v.isFinite ? cores(v) + " cores" : mark }

    static func pointsPhrase(_ points: Double) -> String { corePhrase(points / 100) }

    static func count(_ v: Double) -> String { Whole.finite(v.rounded()).map { String($0) } ?? mark }

    static func plain(_ v: Double) -> String {
        guard v.isFinite else { return mark }
        return v == v.rounded() ? count(v) : number(v)
    }

    static func gb(_ v: Double, unit: Bool = true) -> String {
        guard v.isFinite else { return mark }
        return unit ? "\(plain(v)) GB" : plain(v)
    }

    static func memoryMB(_ mb: Double) -> String {
        guard mb.isFinite else { return mark }
        return mb >= 1024 ? number(mb / 1024) + " GB" : "\(count(mb)) MB"
    }

    static func bytes(_ b: Double) -> String {
        guard b.isFinite else { return mark }
        let units = ["B", "K", "M", "G", "T"]
        var v = floorZero(b), i = 0
        while v >= 1000 && i < units.count - 1 { v /= 1024; i += 1 }
        if i == 0 { return "\(count(v))B" }
        return v >= 100 ? "\(count(v))\(units[i])" : number(v) + units[i]
    }

    static func rate(_ bytesPerSecond: Double) -> String { bytesPerSecond.isFinite ? bytes(bytesPerSecond) + "/s" : mark }

    static func perSecond(_ v: Double) -> String { v.isFinite ? count(v) + "/s" : mark }

    static func percent(_ fraction: Double) -> String { percentPoints(fraction * 100) }

    static func percentPoints(_ v: Double) -> String {
        guard v.isFinite else { return mark }
        return "\(count(min(100, floorZero(v))))%"
    }

    static func duration(_ seconds: Double) -> String {
        Whole.finite(seconds).map { Elapsed.text(seconds: max(0, $0)) } ?? mark
    }
}
