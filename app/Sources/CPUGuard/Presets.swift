import Foundation

struct NamedPreset: Codable, Equatable {
    struct Area: Codable, Equatable {
        var fields: [String: Bool]
        var order: [String]
    }

    var areas: [String: Area]
    var accent: [Double]
    var tints: [String: String]
    var refreshSeconds: Double
}

@MainActor
final class NamedPresets: ObservableObject {
    static let shared = NamedPresets()
    static let key = "namedPresets"
    static let maxName = 24

    @Published private(set) var saved: [String: NamedPreset] = [:]
    @Published private(set) var problem: String?
    private let defaults: UserDefaults

    init(defaults: UserDefaults = .standard) {
        self.defaults = defaults
        guard let data = defaults.data(forKey: NamedPresets.key) else { return }
        do { saved = try JSONDecoder().decode([String: NamedPreset].self, from: data) }
        catch { fail("read", error) }
    }

    var names: [String] { saved.keys.sorted { $0.localizedCaseInsensitiveCompare($1) == .orderedAscending } }

    static func clean(_ name: String) -> String? {
        let t = name.trimmingCharacters(in: .whitespacesAndNewlines)
        return t.isEmpty || t.count > maxName ? nil : t
    }

    static func capture(center: CustomizeCenter, accent: AccentSettings, prefs: AppPrefs) -> NamedPreset {
        var areas: [String: NamedPreset.Area] = [:]
        for s in center.stores { areas[s.id] = .init(fields: s.entry.fields, order: s.entry.order) }
        return NamedPreset(areas: areas, accent: [accent.picked.r, accent.picked.g, accent.picked.b],
                           tints: Dictionary(uniqueKeysWithValues: Ring.allCases.map { ($0.rawValue, prefs.tint($0).rawValue) }),
                           refreshSeconds: prefs.refreshSeconds)
    }

    @discardableResult
    func save(_ name: String, center: CustomizeCenter, accent: AccentSettings, prefs: AppPrefs) -> Bool {
        guard let n = NamedPresets.clean(name) else {
            problem = "A preset name is 1 to \(NamedPresets.maxName) characters."
            AppLog.shared.error("presets", "save refused: name '\(name)'")
            return false
        }
        var next = saved
        next[n] = NamedPresets.capture(center: center, accent: accent, prefs: prefs)
        guard write(next) else { return false }
        AppLog.shared.info("presets", "saved '\(n)'")
        return true
    }

    func delete(_ name: String) {
        var next = saved
        guard next.removeValue(forKey: name) != nil else { return }
        if write(next) { AppLog.shared.info("presets", "deleted '\(name)'") }
    }

    func load(_ name: String, center: CustomizeCenter, accent: AccentSettings, prefs: AppPrefs) async {
        guard let p = saved[name] else {
            problem = "No preset called \(name)."
            AppLog.shared.error("presets", "load refused: no preset '\(name)'")
            return
        }
        for s in center.stores {
            let a = p.areas[s.id] ?? .init(fields: [:], order: [])
            await s.restore(CustomizeEntry.Preset(fields: a.fields, order: a.order))
        }
        if p.accent.count == 3 { accent.set(Accent(p.accent[0], p.accent[1], p.accent[2])) }
        for r in Ring.allCases {
            guard let raw = p.tints[r.rawValue] else { continue }
            if let t = RingTint(rawValue: raw) { prefs.setTint(r, t) } else {
                AppLog.shared.error("presets", "preset '\(name)': saved tint '\(raw)' for \(r.rawValue) no longer exists, left at \(prefs.tint(r).rawValue)")
            }
        }
        prefs.setRefresh(p.refreshSeconds)
        problem = nil
        AppLog.shared.info("presets", "loaded '\(name)'")
    }

    private func write(_ next: [String: NamedPreset]) -> Bool {
        do {
            defaults.set(try JSONEncoder().encode(next), forKey: NamedPresets.key)
            saved = next
            problem = nil
            return true
        } catch {
            fail("save", error)
            return false
        }
    }

    private func fail(_ doing: String, _ error: Error) {
        AppLog.shared.error("presets", "\(doing) failed: \(error)")
        problem = "Presets did not \(doing): \(error.localizedDescription)"
    }
}
