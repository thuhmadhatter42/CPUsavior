import Foundation

enum House {
    static let appName = "CPU Savior"
    static let bundleID = "com.jshriver.cpusavior"
    static let reportTo = "js-claude@agentmail.to"
    static let logFolder = appName
    static let logDirEnv = "CPU_GUARD_APP_LOG_DIR"
    static let cliDefault = "~/.claude/scripts/cpu-guard"
    static let cliEnv = "CPU_GUARD_CLI"
    static let pollSeconds: TimeInterval = 2
    static let procsPollSeconds: TimeInterval = 3
    static let maker = "Four Letter Records"

    static var version: String { version(in: .main) }

    static func version(in bundle: Bundle) -> String {
        if let v = bundle.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String, !v.isEmpty { return v }
        if let u = bundle.url(forResource: "VERSION", withExtension: nil),
           let s = try? String(contentsOf: u, encoding: .utf8) {
            let t = s.trimmingCharacters(in: .whitespacesAndNewlines)
            if !t.isEmpty { return t }
        }
        return "0.0.0"
    }

    static var unfilled: [String] {
        let name = "APP" + "_NAME", id = "BUNDLE" + "_ID"
        var out: [String] = []
        if appName.contains(name) { out.append("House.appName") }
        if bundleID.contains(id) { out.append("House.bundleID") }
        if logDirEnv.contains(name) { out.append("House.logDirEnv") }
        if !["contact@fourletterrecords.com", "js-claude@agentmail.to"].contains(reportTo) { out.append("House.reportTo") }
        return out
    }
}
