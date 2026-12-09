import Foundation

// THE RENAME (0.1.2): the app was "CPU Guard", bundle id com.jshriver.cpuguard; it is "CPU Savior", com.jshriver.cpusavior.
// Preferences (accent, Quick Keys, Customize, a cliPath override) lived in the old defaults domain. At the first launch
// of the new app they are copied ONCE into the new domain, never over a key the new domain already has, and the old
// domain is only read, never changed or deleted (the old app may still be installed and running).

enum LegacyDefaults {
    static let doneKey = "legacyDefaultsMigrated"

    /// Copies the old domain's keys into `defaults` once. Returns the keys copied (empty when there was nothing, or it already ran).
    @discardableResult
    static func migrateOnce(from legacyID: String = House.legacyBundleID,
                            into defaults: UserDefaults = .standard,
                            legacy: UserDefaults = .standard,
                            log: AppLog = .shared) -> [String] {
        if defaults.bool(forKey: doneKey) { return [] }
        let old = legacy.persistentDomain(forName: legacyID) ?? [:]
        var copied: [String] = []
        for (k, v) in old.sorted(by: { $0.key < $1.key }) where defaults.object(forKey: k) == nil && !k.hasPrefix("NS") && !k.hasPrefix("SU") {
            defaults.set(v, forKey: k)
            copied.append(k)
        }
        defaults.set(true, forKey: doneKey)
        log.info("migrate", old.isEmpty
            ? "first launch as \(House.appName): no \(legacyID) settings to copy"
            : "first launch as \(House.appName): copied \(copied.count) setting(s) from \(legacyID): \(copied.joined(separator: ", "))")
        return copied
    }
}
