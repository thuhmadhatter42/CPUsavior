import AppKit

extension QuickKeys {
    nonisolated static let appRows: [QuickKeyDef] = [
        QuickKeyDef("refresh", "Refresh Now", group: "CPU Savior", key: "r", mods: .command),
        QuickKeyDef("showLog", "Show Log in Finder", group: "Help", key: "l", mods: [.command, .option]),
    ]
}
