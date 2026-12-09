import Foundation
import SwiftUI

// CONNECT TO CLAUDE CODE. A friend who installs the .pkg has the app but no `cpu-guard` command and no door hook.
// The app carries both inside Contents/Resources/claude-connect/ (copied by the build from the repo's own files:
// bin/, lib/, hooks/, install.sh, uninstall.sh, VERSION: one source). One click runs that folder's install.sh
// for the current user: it backs settings.json up, is idempotent and never needs sudo. "Disconnect" runs uninstall.sh
// (everything goes to the Trash, never rm; ~/.cpu-guard is kept).
//
// Nothing here runs by itself: the state is only READ (file exists? `cpu-guard --version`), and the two scripts run
// only from a click (the card, or the menu items). Every run is logged: command, exit code, stdout, stderr.
//
// Where Claude Code lives: env CPU_GUARD_CLAUDE_DIR (the same variable install.sh reads, so tests and screenshots
// can point both at a temp folder), else ~/.claude.

/// Dotted version numbers ("0.1.10" > "0.1.2"). Compared as numbers, a missing part counts as 0.
enum DottedVersion {
    /// The first N.N(.N...) in `text` ("cpu-guard 0.1.2 (fake)" -> [0, 1, 2]); nil when there is none.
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

    /// nil when either side has no number in it.
    static func compare(_ a: String, _ b: String) -> ComparisonResult? {
        guard let x = parse(a), let y = parse(b) else { return nil }
        return compare(x, y)
    }
}

enum ConnectState: Equatable {
    case claudeMissing                                   // no Claude Code folder: nothing to connect to
    case notConnected                                    // Claude Code is there, the cpu-guard command is not
    case older(installed: String?, bundled: String)      // installed one is older than this app's (nil = it would not say)
    case current(String)                                 // installed >= bundled: nothing to do

    /// The popover shows the Connect card for these.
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
    /// The bundled kit (Resources/claude-connect). nil = this build has none.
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

    /// The version of the bundled kit (its VERSION file), nil when the kit or file is missing.
    var bundledVersion: String? {
        guard let kit, let s = try? String(contentsOf: kit.appendingPathComponent("VERSION"), encoding: .utf8) else { return nil }
        let t = s.trimmingCharacters(in: .whitespacesAndNewlines)
        return t.isEmpty ? nil : t
    }
}

struct ProcessOutput: Equatable {
    var status: Int32
    var stdout: String
    var stderr: String
    var timedOut: Bool
}

/// Runs one program to the end, with a timeout; its own child only.
enum Runner {
    static func run(_ exe: String, _ args: [String], env: [String: String], timeout: TimeInterval) -> Result<ProcessOutput, CLIError> {
        let shown = ([exe] + args).map { $0.contains(" ") ? "'\($0)'" : $0 }.joined(separator: " ")
        guard FileManager.default.isExecutableFile(atPath: exe) else { return .failure(.notFound(exe)) }
        let p = Process()
        p.executableURL = URL(fileURLWithPath: exe)
        p.arguments = args
        var e = env
        // A GUI app gets launchd's short PATH; the scripts need python3 (Homebrew / python.org live outside it).
        e["PATH"] = "/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin" + (e["PATH"].map { ":" + $0 } ?? "")
        p.environment = e
        let out = Pipe(), err = Pipe()
        p.standardOutput = out; p.standardError = err; p.standardInput = FileHandle.nullDevice
        var outData = Data(), errData = Data()
        let group = DispatchGroup()
        group.enter(); group.enter()
        DispatchQueue.global().async { outData = out.fileHandleForReading.readDataToEndOfFile(); group.leave() }
        DispatchQueue.global().async { errData = err.fileHandleForReading.readDataToEndOfFile(); group.leave() }
        do { try p.run() } catch {
            try? out.fileHandleForWriting.close(); try? err.fileHandleForWriting.close()
            return .failure(.launch(shown, error.localizedDescription))
        }
        let done = DispatchSemaphore(value: 0)
        p.terminationHandler = { _ in done.signal() }
        var timedOut = false
        if done.wait(timeout: .now() + timeout) == .timedOut {
            timedOut = true
            p.terminate()
            _ = done.wait(timeout: .now() + 2)
        }
        _ = group.wait(timeout: .now() + 2)
        let o = String(data: outData, encoding: .utf8) ?? "", s = String(data: errData, encoding: .utf8) ?? ""
        return .success(ProcessOutput(status: timedOut ? -1 : p.terminationStatus,
                                      stdout: o.trimmingCharacters(in: .whitespacesAndNewlines),
                                      stderr: s.trimmingCharacters(in: .whitespacesAndNewlines), timedOut: timedOut))
    }
}

enum ConnectProbe {
    /// `cpu-guard --version` of the installed command. nil: it would not run or printed no number.
    static func installedVersion(of cli: URL, env: [String: String] = ProcessInfo.processInfo.environment) -> String? {
        guard case let .success(o) = Runner.run(cli.path, ["--version"], env: env, timeout: 6), o.status == 0,
              let v = DottedVersion.parse(o.stdout) else { return nil }
        return v.map(String.init).joined(separator: ".")
    }

    /// The card's three states (plus "Claude Code is not here"). `installed` is injected so a test can run without a process.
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
    /// One plain sentence for the card.
    var message: String
    /// What the script printed (stdout then stderr), for the log and the details line.
    var detail: String
}

enum ConnectRunner {
    /// Runs the bundled script for the current user. Blocking: call it off the main thread. Logs command, exit code, stdout, stderr.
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
            if !o.stdout.isEmpty { log.info("connect", "\(action.rawValue) stdout: \(o.stdout)") }
            if !o.stderr.isEmpty { (o.status == 0 ? log.warn : log.error)("connect", "\(action.rawValue) stderr: \(o.stderr)") }
            let detail = [o.stdout, o.stderr].filter { !$0.isEmpty }.joined(separator: "\n")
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

/// What the popover and the menus read. Reads the state at launch, whenever the popover opens, and after a click.
@MainActor
final class ConnectModel: ObservableObject {
    static let shared = ConnectModel()

    @Published private(set) var state: ConnectState = .current("")   // quiet until the first read
    @Published private(set) var outcome: ConnectOutcome?
    @Published private(set) var busy = false
    private var started = false
    let paths: () -> ConnectPaths

    /// `state` lets a test or a screenshot start in a given state; `paths` is where Claude Code and the kit are.
    init(state: ConnectState = .current(""), paths: @escaping () -> ConnectPaths = { ConnectPaths.current() }) {
        self.state = state
        self.paths = paths
    }

    /// Off the main thread: `--version` is a process.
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

// MARK: - the card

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
                .buttonStyle(.borderedProminent).tint(theme.color).controlSize(.small)
            if model.busy { ProgressView().controlSize(.small) }
        }
    }

    private func outcomeRow(_ o: ConnectOutcome) -> some View {
        HStack(alignment: .top, spacing: 6) {
            Image(systemName: o.ok ? "checkmark.circle.fill" : "exclamationmark.triangle.fill").foregroundColor(o.ok ? .green : .orange)
            Text(o.message).font(.system(size: 11)).foregroundColor(o.ok ? .primary : .orange).fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 0)
            Button("OK") { model.dismissOutcome() }.buttonStyle(.plain).font(.system(size: 11, weight: .semibold)).foregroundColor(theme.color)
        }
        .help(o.detail.isEmpty ? "" : o.detail)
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
