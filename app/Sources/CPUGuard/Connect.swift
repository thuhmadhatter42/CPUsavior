import Foundation
import SwiftUI

enum DottedVersion {
    static func parse(_ text: String) -> [Int]? {
        guard let r = text.range(of: #"\d+(\.\d+)*"#, options: .regularExpression) else { return nil }
        let parts = text[r].split(separator: ".").compactMap { Int($0) }
        return parts.isEmpty ? nil : parts
    }

    static func compare(_ a: [Int], _ b: [Int]) -> ComparisonResult {
        for i in 0..<max(a.count, b.count) {
            let x = i < a.count ? a[i] : 0, y = i < b.count ? b[i] : 0
            if x != y { return x < y ? .orderedAscending : .orderedDescending }
        }
        return .orderedSame
    }

    static func compare(_ a: String, _ b: String) -> ComparisonResult? {
        guard let x = parse(a), let y = parse(b) else { return nil }
        return compare(x, y)
    }
}

enum ConnectState: Equatable {
    case claudeMissing
    case notConnected
    case older(installed: String?, bundled: String)
    case current(String)

    var needsCard: Bool {
        switch self {
        case .current: return false
        default: return true
        }
    }
    var canConnect: Bool { self != .claudeMissing }
}

struct ConnectPaths: Equatable {
    var claudeDir: URL
    var kit: URL?

    static func current(env: [String: String] = ProcessInfo.processInfo.environment, bundle: Bundle = .main) -> ConnectPaths {
        let dir: URL
        if let e = env["CPU_GUARD_CLAUDE_DIR"], !e.isEmpty { dir = URL(fileURLWithPath: (e as NSString).expandingTildeInPath) }
        else { dir = URL(fileURLWithPath: NSHomeDirectory()).appendingPathComponent(".claude", isDirectory: true) }
        return ConnectPaths(claudeDir: dir, kit: bundle.url(forResource: "claude-connect", withExtension: nil))
    }

    var installedCLI: URL { claudeDir.appendingPathComponent("scripts/cpu-guard") }
    var installScript: URL? { kit?.appendingPathComponent("install.sh") }
    var uninstallScript: URL? { kit?.appendingPathComponent("uninstall.sh") }

    var bundledVersion: String? {
        guard let kit, let s = try? String(contentsOf: kit.appendingPathComponent("VERSION"), encoding: .utf8) else { return nil }
        let t = s.trimmingCharacters(in: .whitespacesAndNewlines)
        return t.isEmpty ? nil : t
    }
}

enum ConnectProbe {
    static func installedVersion(of cli: URL, env: [String: String] = ProcessInfo.processInfo.environment,
                                 log: AppLog = .shared) -> String? {
        let cmd = Runner.shown(cli.path, ["--version"])
        switch Runner.run(cli.path, ["--version"], env: env, timeout: 6) {
        case let .failure(e):
            log.error("connect", e.description)
            return nil
        case let .success(o):
            if o.timedOut { log.error("connect", "\(cmd) gave no answer in 6 s"); return nil }
            guard o.status == 0, let v = DottedVersion.parse(o.stdoutText) else {
                log.error("connect", "\(cmd) exited \(o.status) with no version: \(o.stderr.isEmpty ? o.stdoutText : o.stderr)")
                return nil
            }
            return v.map(String.init).joined(separator: ".")
        }
    }

    static func state(paths: ConnectPaths, installed: (URL) -> String? = { installedVersion(of: $0) }) -> ConnectState {
        var isDir: ObjCBool = false
        guard FileManager.default.fileExists(atPath: paths.claudeDir.path, isDirectory: &isDir), isDir.boolValue else { return .claudeMissing }
        let bundled = paths.bundledVersion ?? "0.0.0"
        guard FileManager.default.isExecutableFile(atPath: paths.installedCLI.path) else { return .notConnected }
        guard let v = installed(paths.installedCLI) else { return .older(installed: nil, bundled: bundled) }
        switch DottedVersion.compare(v, bundled) {
        case .some(.orderedAscending): return .older(installed: v, bundled: bundled)
        default: return .current(v)
        }
    }
}

enum ConnectAction: String {
    case connect, disconnect
    var script: String { self == .connect ? "install.sh" : "uninstall.sh" }
    var title: String { self == .connect ? "Connect to Claude Code" : "Disconnect from Claude Code" }
}

struct ConnectOutcome: Equatable {
    var action: ConnectAction
    var ok: Bool
    var message: String
    var detail: String
}

enum ConnectRunner {
    static func run(_ action: ConnectAction, paths: ConnectPaths, env: [String: String] = ProcessInfo.processInfo.environment,
                    log: AppLog = .shared, timeout: TimeInterval = 90) -> ConnectOutcome {
        let script = action == .connect ? paths.installScript : paths.uninstallScript
        guard let script, FileManager.default.fileExists(atPath: script.path) else {
            let m = "This copy of \(House.appName) has no \(action.script) inside it."
            log.error("connect", "\(action.rawValue): no \(action.script) in the bundle (kit: \(paths.kit?.path ?? "none"))")
            return ConnectOutcome(action: action, ok: false, message: m, detail: "")
        }
        let command = "/bin/sh \(script.path)"
        log.info("connect", "\(action.rawValue): running \(command) (Claude folder \(paths.claudeDir.path))")
        switch Runner.run("/bin/sh", [script.path], env: env, timeout: timeout) {
        case let .failure(e):
            log.error("connect", "\(action.rawValue): \(command) did not run: \(e.description)")
            return ConnectOutcome(action: action, ok: false, message: "Could not start the \(action == .connect ? "installer" : "uninstaller").", detail: e.description)
        case let .success(o):
            log.info("connect", "\(action.rawValue): exit \(o.status)")
            if !o.stdoutText.isEmpty { log.info("connect", "\(action.rawValue) stdout: \(o.stdoutText)") }
            if !o.stderr.isEmpty { (o.status == 0 ? log.warn : log.error)("connect", "\(action.rawValue) stderr: \(o.stderr)") }
            let detail = [o.stdoutText, o.stderr].filter { !$0.isEmpty }.joined(separator: "\n")
            if o.timedOut { return ConnectOutcome(action: action, ok: false, message: "It took too long and was stopped.", detail: detail) }
            if o.status == 0 {
                let m = action == .connect ? "Connected. Claude Code sessions that were already open may need a restart."
                                           : "Disconnected. Your lanes and settings are kept."
                return ConnectOutcome(action: action, ok: true, message: m, detail: detail)
            }
            let why = o.stderr.split(separator: "\n").last.map(String.init) ?? "exit \(o.status)"
            return ConnectOutcome(action: action, ok: false, message: "That did not work (exit \(o.status)): \(why)", detail: detail)
        }
    }
}

@MainActor
final class ConnectModel: ObservableObject {
    static let shared = ConnectModel()

    @Published private(set) var state: ConnectState = .current("")
    @Published private(set) var outcome: ConnectOutcome?
    @Published private(set) var busy = false
    private var started = false
    let paths: () -> ConnectPaths

    init(state: ConnectState = .current(""), paths: @escaping () -> ConnectPaths = { ConnectPaths.current() }) {
        self.state = state
        self.paths = paths
    }

    func refresh() {
        let p = paths()
        DispatchQueue.global().async {
            let s = ConnectProbe.state(paths: p)
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    if s != self.state || !self.started { AppLog.shared.info("connect", "state: \(s)") }
                    self.started = true
                    self.state = s
                }
            }
        }
    }

    func run(_ action: ConnectAction) {
        guard !busy else { return }
        busy = true
        outcome = nil
        let p = paths()
        DispatchQueue.global().async {
            let o = ConnectRunner.run(action, paths: p)
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    self.busy = false
                    self.outcome = o
                    self.refresh()
                    GuardModel.shared.refresh()
                }
            }
        }
    }

    func dismissOutcome() { outcome = nil }
}

struct ConnectCard: View {
    @ObservedObject var model: ConnectModel
    @Environment(\.accent) private var theme

    var body: some View {
        if model.state.needsCard || model.outcome != nil {
            VStack(alignment: .leading, spacing: 8) {
                if model.state.needsCard { cardBody }
                if let o = model.outcome { outcomeRow(o) }
            }
            .padding(12)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(RoundedRectangle(cornerRadius: 8).fill(Color.white.opacity(0.06)))
            .overlay(RoundedRectangle(cornerRadius: 8).stroke(theme.color.opacity(0.45), lineWidth: 1))
        }
    }

    @ViewBuilder private var cardBody: some View {
        Text(Self.title(model.state)).font(.system(size: 13, weight: .semibold))
        Text(Self.body(model.state)).font(.system(size: 12)).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
        HStack {
            Button(model.busy ? "Connecting…" : "Connect to Claude Code") { model.run(.connect) }
                .disabled(!model.state.canConnect || model.busy)
                .buttonStyle(.accent)
            if model.busy { ProgressView().controlSize(.small) }
        }
    }

    private func outcomeRow(_ o: ConnectOutcome) -> some View {
        HStack(alignment: .top, spacing: 6) {
            Image(systemName: o.ok ? "checkmark.circle.fill" : "exclamationmark.triangle.fill").foregroundColor(o.ok ? theme.color : Look.alarm)
            Text(o.message).font(.system(size: 11)).foregroundColor(o.ok ? .primary : Look.alarm).fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 0)
            Button("OK") { model.dismissOutcome() }.buttonStyle(.plain).font(.system(size: 11, weight: .semibold)).foregroundColor(theme.color)
        }
        .tip(HouseTips.inLog)
    }

    static func title(_ s: ConnectState) -> String {
        switch s {
        case .claudeMissing: return "Claude Code isn't installed"
        case .older: return "Connect to Claude Code (update)"
        default: return "Connect to Claude Code"
        }
    }

    static func body(_ s: ConnectState) -> String {
        switch s {
        case .claudeMissing:
            return "\(House.appName) works with Claude Code, and there is no Claude Code folder on this Mac. Install Claude Code, then open this again."
        case .notConnected:
            return "One click adds a small helper to Claude Code so its builds wait in line here instead of all running at once. Nothing is sent anywhere."
        case let .older(installed, bundled):
            return "The helper in Claude Code is " + (installed.map { "version \($0)" } ?? "an unknown version")
                + "; this app has \(bundled). One click updates it."
        case .current:
            return ""
        }
    }
}
