import AppKit
import SwiftUI

enum HouseAbout {
    static func build(in bundle: Bundle = .main) -> String {
        (bundle.object(forInfoDictionaryKey: "CFBundleVersion") as? String) ?? ""
    }

    static func options(bundle: Bundle = .main) -> [NSApplication.AboutPanelOptionKey: Any] {
        let credits = NSAttributedString(string: House.maker, attributes: [
            .font: NSFont.systemFont(ofSize: 11), .foregroundColor: NSColor.secondaryLabelColor,
        ])
        return [
            .applicationName: House.appName,
            .applicationVersion: House.version(in: bundle),
            .version: build(in: bundle),
            .credits: credits,
        ]
    }

    @MainActor static func show() {
        NSApp.orderFrontStandardAboutPanel(options: options())
        NSApp.activate(ignoringOtherApps: true)
        AppLog.shared.info("about", "\(House.appName) \(House.version)")
    }
}

struct AboutCommands: Commands {
    var body: some Commands {
        CommandGroup(replacing: .appInfo) {
            Button("About \(House.appName)") { HouseAbout.show() }
        }
    }
}

struct VersionLabel: View {
    var body: some View {
        Text("v\(House.version)")
            .font(.system(size: 10, weight: .medium, design: .monospaced))
            .foregroundColor(.secondary)
            .textSelection(.enabled)
            .accessibilityLabel("Version \(House.version)")
    }
}
