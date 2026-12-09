import AppKit

// THE APP'S OWN SHORTCUTS (Quick Keys per-app file). The standard rows (Quick Keys ⇧⌃K, Settings, Quit, Copy...)
// come from QuickKeys.swift. Each row is a menu item with identifier "qk.<id>" in the app menu / status menu;
// StatusController applies the chords with QuickKeys.shared.apply(to:) after every change.
extension QuickKeys {
    nonisolated static let appRows: [QuickKeyDef] = [
        QuickKeyDef("refresh", "Refresh Now", group: "CPU Savior", key: "r", mods: .command),
        QuickKeyDef("showLog", "Show Log in Finder", group: "Help", key: "l", mods: [.command, .option]),
    ]
}
