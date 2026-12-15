import Foundation
import SwiftUI

enum Ring: String, CaseIterable, Identifiable {
    case memory, cpu, network, jobram
    var id: String { rawValue }
    var title: String {
        switch self {
        case .memory: return "Memory"
        case .cpu: return "CPU"
        case .network: return "Network"
        case .jobram: return "Job RAM"
        }
    }
}

enum RingTint: String, CaseIterable, Identifiable {
    case pressure, accent, white
    var id: String { rawValue }
    var title: String { self == .pressure ? "Pressure" : rawValue.capitalized }

    enum Level: Equatable { case calm, busy, high }

    static func level(fill: Double?) -> Level { (fill ?? 0) >= 0.75 ? .busy : .calm }

    static func level(_ p: MemoryPressure) -> Level {
        switch p {
        case .normal: return .calm
        case .warn: return .busy
        case .critical: return .high
        }
    }

    static func level(_ s: MemoryState) -> Level {
        switch s {
        case .calm, .leftover: return .calm
        case .swapping, .strained: return .busy
        case .critical: return .high
        }
    }

    static func color(_ level: Level, accent: Accent) -> Color {
        switch level {
        case .calm: return accent.color
        case .busy: return Look.warn
        case .high: return Look.alarm
        }
    }

    func color(level: Level, accent: Accent) -> Color {
        switch self {
        case .pressure: return RingTint.color(level, accent: accent)
        case .accent: return accent.color
        case .white: return Look.label
        }
    }
}

@MainActor
final class AppPrefs: ObservableObject {
    static let shared = AppPrefs()
    static let refreshKey = "refreshSeconds"
    static let refreshChoices: [TimeInterval] = [1, 2, 5]
    static let defaultTints: [Ring: RingTint] = [.memory: .pressure, .cpu: .pressure, .network: .accent, .jobram: .pressure]
    static func tintKey(_ r: Ring) -> String { "ringTint.\(r.rawValue)" }

    static let reniceCoresChoices: [Double] = [0.5, 0.8, 1, 2]
    static let reniceAfterChoices: [Int] = [30, 60, 120, 300]
    static let reniceCoresKey = "reniceCores"
    static let reniceAfterKey = "reniceAfter"

    @Published private(set) var refreshSeconds: TimeInterval
    @Published private(set) var reniceCores: Double
    @Published private(set) var reniceAfter: Int
    @Published private(set) var tints: [Ring: RingTint]
    private let defaults: UserDefaults

    init(defaults: UserDefaults = .standard) {
        self.defaults = defaults
        refreshSeconds = AppPrefs.loadRefresh(defaults)
        reniceCores = AppPrefs.loadRenice(defaults, AppPrefs.reniceCoresKey, 0.8, choices: AppPrefs.reniceCoresChoices)
        reniceAfter = AppPrefs.loadRenice(defaults, AppPrefs.reniceAfterKey, 60, choices: AppPrefs.reniceAfterChoices)
        tints = Dictionary(uniqueKeysWithValues: Ring.allCases.map { ($0, AppPrefs.loadTint($0, defaults)) })
    }

    func tint(_ r: Ring) -> RingTint { tints[r] ?? AppPrefs.defaultTints[r] ?? .accent }

    static func loadRefresh(_ d: UserDefaults) -> TimeInterval {
        guard let raw = d.object(forKey: refreshKey) else { return House.pollSeconds }
        guard let v = raw as? Double, refreshChoices.contains(v) else {
            AppLog.shared.error("prefs", "stored \(refreshKey) unreadable (\(raw)), using \(Shown.count(House.pollSeconds)) s")
            return House.pollSeconds
        }
        return v
    }

    static func loadRenice<T: Equatable>(_ d: UserDefaults, _ key: String, _ fallback: T, choices: [T]) -> T {
        guard let raw = d.object(forKey: key) else { return fallback }
        guard let v = raw as? T, choices.contains(v) else {
            AppLog.shared.error("prefs", "stored \(key) unreadable (\(raw)), using \(fallback)")
            return fallback
        }
        return v
    }

    static func loadTint(_ r: Ring, _ d: UserDefaults) -> RingTint {
        let fallback = defaultTints[r] ?? .accent
        guard let raw = d.object(forKey: tintKey(r)) else { return fallback }
        guard let s = raw as? String, let t = RingTint(rawValue: s) else {
            AppLog.shared.error("prefs", "stored \(tintKey(r)) unreadable (\(raw)), using \(fallback.rawValue)")
            return fallback
        }
        return t
    }

    func setRefresh(_ s: TimeInterval) {
        guard AppPrefs.refreshChoices.contains(s) else {
            AppLog.shared.error("prefs", "refresh \(s) s refused: choices are \(AppPrefs.refreshChoices)")
            return
        }
        refreshSeconds = s
        save(s, AppPrefs.refreshKey)
    }

    func setReniceCores(_ v: Double) {
        guard AppPrefs.reniceCoresChoices.contains(v) else {
            AppLog.shared.error("prefs", "renice cores \(v) refused: choices are \(AppPrefs.reniceCoresChoices)")
            return
        }
        reniceCores = v
        save(v, AppPrefs.reniceCoresKey)
    }

    func setReniceAfter(_ v: Int) {
        guard AppPrefs.reniceAfterChoices.contains(v) else {
            AppLog.shared.error("prefs", "renice after \(v) refused: choices are \(AppPrefs.reniceAfterChoices)")
            return
        }
        reniceAfter = v
        save(v, AppPrefs.reniceAfterKey)
    }

    func setTint(_ r: Ring, _ t: RingTint) {
        tints[r] = t
        save(t.rawValue, AppPrefs.tintKey(r))
    }

    private func save(_ v: Any, _ key: String) {
        defaults.set(v, forKey: key)
        if !(defaults.object(forKey: key).map { "\($0)" == "\(v)" } ?? false) {
            AppLog.shared.error("prefs", "save failed: \(key) did not read back as \(v)")
        } else {
            AppLog.shared.info("prefs", "\(key) = \(v)")
        }
    }
}
