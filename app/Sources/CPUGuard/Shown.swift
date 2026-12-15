import Foundation

enum Shown {
    static let mark = "–"

    enum Kind: CaseIterable {
        case cores, gb, percent, bytes, seconds, count

        var ceiling: Double {
            switch self {
            case .cores: return 4096
            case .gb: return 1e6
            case .percent: return 1000
            case .bytes: return 1e18
            case .seconds: return 315_360_000
            case .count: return 1e9
            }
        }
    }

    static func valid(_ v: Double, _ kind: Kind) -> Double? {
        v.isFinite && v >= 0 && v <= kind.ceiling ? v : nil
    }

    static func signedSeconds(_ v: Double) -> Int? {
        v.isFinite && abs(v) <= Kind.seconds.ceiling ? Int(v) : nil
    }

    static func fraction(_ v: Double) -> Double { v.isFinite ? min(1, max(0, v)) : 0 }

    static func number(_ v: Double, _ kind: Kind, places: Int = 1) -> String {
        valid(v, kind).map { String(format: "%.\(places)f", $0) } ?? mark
    }

    static func cores(_ v: Double) -> String { number(v, .cores) }

    static func load(_ v: Double) -> String { number(v, .cores) }

    static func corePhrase(_ v: Double) -> String { valid(v, .cores) == nil ? mark : cores(v) + " cores" }

    static func pointsPhrase(_ points: Double) -> String { corePhrase(points / 100) }

    static func count(_ v: Double) -> String { valid(v, .count).map { String(Int($0.rounded())) } ?? mark }

    static func count(_ v: Int) -> String { v >= 0 && Double(v) <= Kind.count.ceiling ? String(v) : mark }

    static func plain(_ v: Double, _ kind: Kind) -> String {
        guard let ok = valid(v, kind) else { return mark }
        return ok == ok.rounded() ? String(Int(ok)) : number(ok, kind)
    }

    static func gb(_ v: Double, unit: Bool = true) -> String {
        guard valid(v, .gb) != nil else { return mark }
        return unit ? "\(plain(v, .gb)) GB" : plain(v, .gb)
    }

    static func memoryMB(_ mb: Double) -> String {
        guard valid(mb / 1024, .gb) != nil else { return mark }
        let ok = mb
        return ok >= 1024 ? number(ok / 1024, .gb) + " GB" : String(Int(ok.rounded())) + " MB"
    }

    static func bytes(_ b: Double) -> String {
        guard var v = valid(b, .bytes) else { return mark }
        let units = ["B", "K", "M", "G", "T"]
        var i = 0
        while v >= 1000 && i < units.count - 1 { v /= 1024; i += 1 }
        if i == 0 { return String(Int(v)) + "B" }
        return v >= 100 ? String(Int(v.rounded())) + units[i] : String(format: "%.1f", v) + units[i]
    }

    static func rate(_ bytesPerSecond: Double) -> String {
        valid(bytesPerSecond, .bytes) == nil ? mark : bytes(bytesPerSecond) + "/s"
    }

    static func perSecond(_ v: Double) -> String { valid(v, .count) == nil ? mark : count(v) + "/s" }

    static func percent(_ fraction: Double) -> String { percentPoints(fraction * 100) }

    static func percentPoints(_ v: Double) -> String {
        valid(v, .percent) == nil ? mark : count(v) + "%"
    }

    static func duration(_ seconds: Double) -> String {
        valid(seconds, .seconds).map { Elapsed.text(seconds: Int($0)) } ?? mark
    }
}
