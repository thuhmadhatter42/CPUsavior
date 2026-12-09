import Foundation
import SwiftUI

/// Whether the popover's "Idle (n)" row is open. This Mac only: UserDefaults `idleLanesExpanded` (Bool, default closed).
/// The idle/active split itself is `GuardStatus.split`; nothing here touches the guard's files or the CLI.
@MainActor
final class IdleLanesState: ObservableObject {
    static let shared = IdleLanesState()
    static let key = "idleLanesExpanded"

    @Published private(set) var expanded: Bool
    private let defaults: UserDefaults

    init(defaults: UserDefaults = .standard) {
        self.defaults = defaults
        expanded = IdleLanesState.load(defaults)
    }

    /// The saved state; closed when none is saved or it is unreadable (logged).
    static func load(_ d: UserDefaults) -> Bool {
        guard let raw = d.object(forKey: key) else { return false }
        guard let b = raw as? Bool else {
            AppLog.shared.error("idle-lanes", "stored \(key) unreadable (\(raw)), using closed")
            return false
        }
        return b
    }

    func toggle() { set(!expanded) }

    func set(_ on: Bool) {
        expanded = on
        defaults.set(on, forKey: IdleLanesState.key)
        // UserDefaults.set has no error path: read it back so a failed save is in the log, not silent
        if (defaults.object(forKey: IdleLanesState.key) as? Bool) != on {
            AppLog.shared.error("idle-lanes", "save failed: \(IdleLanesState.key) did not read back as \(on)")
        }
    }
}
