import Foundation

// THE ONLY WAY THE APP TOUCHES THE GUARD: run the `cpu-guard` CLI (the one writer of ~/.cpu-guard/).
//   read:   cpu-guard status --json          (every 2 s, GuardModel)
//           cpu-guard procs --json           (every 3 s, AgentsModel: every process, linked to its agent)
//   change: cpu-guard lane set <L> --cores N | --priority high|normal|low | --door open|closed
//           cpu-guard pool set N | pool auto
//           cpu-guard rule add --comm <comm> --label <text>   (future runs of <comm> wait in line; nothing running is touched)
// Every failure (missing CLI, non-zero exit, timeout, undecodable JSON) is an AppLog error with the command and stderr.
// A call that outlives its timeout is terminated: it is the app's own child process, never a guarded job.

enum GuardCommand: Equatable {
    case status
    case procs
    case laneCores(String, Int)
    case lanePriority(String, GuardStatus.Priority)
    case laneDoor(String, open: Bool)
    case pool(Int)
    case poolAuto
    case ruleAdd(comm: String, label: String)

    /// The argv after the CLI path. Pure, tested: this is what a stepper click turns into.
    var arguments: [String] {
        switch self {
        case .status: return ["status", "--json"]
        case .procs: return ["procs", "--json"]
        case let .laneCores(l, n): return ["lane", "set", l, "--cores", String(n)]
        case let .lanePriority(l, p): return ["lane", "set", l, "--priority", p.rawValue]
        case let .laneDoor(l, open): return ["lane", "set", l, "--door", open ? "open" : "closed"]
        case let .pool(n): return ["pool", "set", String(n)]
        case .poolAuto: return ["pool", "auto"]
        case let .ruleAdd(comm, label):
            return ["rule", "add", "--comm", comm] + (label.isEmpty ? [] : ["--label", label])
        }
    }

    /// A read (status, procs) or a change. Reads get the short timeout.
    var isRead: Bool { self == .status || self == .procs }
    var timeout: TimeInterval { isRead ? 6 : 12 }
}

struct CLIResult {
    var status: Int32
    var stdout: Data
    var stderr: String
    var timedOut: Bool
}

enum CLIError: Error, Equatable, CustomStringConvertible {
    case notFound(String)
    case launch(String, String)
    case exit(String, Int32, String)
    case timeout(String, TimeInterval)
    case decode(String, String)

    /// The CLI is older than the app: it has no such command (argparse: exit 2, "invalid choice").
    var isUnknownCommand: Bool {
        if case let .exit(_, rc, err) = self { return rc == 2 && (err.contains("invalid choice") || err.contains("unknown command")) }
        return false
    }

    var description: String {
        switch self {
        case let .notFound(p): return "cpu-guard not found at \(p)"
        case let .launch(cmd, why): return "could not run \(cmd): \(why)"
        case let .exit(cmd, rc, err): return "\(cmd) exited \(rc)" + (err.isEmpty ? "" : ": \(err)")
        case let .timeout(cmd, t): return "\(cmd) gave no answer in \(Int(t)) s"
        case let .decode(cmd, why): return "\(cmd) printed something that does not read: \(why)"
        }
    }

    /// The short line the popover shows (Board Talk: a phrase).
    var short: String {
        switch self {
        case .notFound: return "cpu-guard command not found."
        case .launch: return "cpu-guard would not start."
        case let .exit(_, rc, _): return "cpu-guard failed (exit \(rc))."
        case .timeout: return "cpu-guard gave no answer."
        case .decode: return "cpu-guard's answer did not read."
        }
    }
}

final class GuardCLI: @unchecked Sendable {
    /// Where the CLI is: env CPU_GUARD_CLI, then the `cliPath` default (debug setting), then ~/.claude/scripts/cpu-guard.
    static func resolvedPath(env: [String: String] = ProcessInfo.processInfo.environment,
                             defaults: UserDefaults = .standard) -> String {
        if let e = env[House.cliEnv], !e.isEmpty { return expand(e) }
        if let d = defaults.string(forKey: "cliPath"), !d.isEmpty { return expand(d) }
        return expand(House.cliDefault)
    }

    static func expand(_ p: String) -> String { (p as NSString).expandingTildeInPath }

    let path: String
    init(path: String = GuardCLI.resolvedPath()) { self.path = path }

    /// The command as a person would type it, for the log and the Report.
    func display(_ cmd: GuardCommand) -> String {
        ([path] + cmd.arguments).map { $0.contains(" ") ? "'\($0)'" : $0 }.joined(separator: " ")
    }

    /// Blocking: call it off the main thread.
    func run(_ cmd: GuardCommand) -> Result<CLIResult, CLIError> {
        let shown = display(cmd)
        guard FileManager.default.isExecutableFile(atPath: path) else { return .failure(.notFound(path)) }
        let p = Process()
        p.executableURL = URL(fileURLWithPath: path)
        p.arguments = cmd.arguments
        var env = ProcessInfo.processInfo.environment
        // A GUI app gets launchd's short PATH; the CLI's `#!/usr/bin/env python3` must still find python3
        // (Sofia: /usr/local/bin/python3).
        env["PATH"] = "/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin" + (env["PATH"].map { ":" + $0 } ?? "")
        p.environment = env
        let out = Pipe(), err = Pipe()
        p.standardOutput = out
        p.standardError = err
        p.standardInput = FileHandle.nullDevice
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
        if done.wait(timeout: .now() + cmd.timeout) == .timedOut {
            timedOut = true
            p.terminate()                       // our own child (the CLI call), never a guarded job
            _ = done.wait(timeout: .now() + 2)
        }
        _ = group.wait(timeout: .now() + 2)
        let stderr = String(data: errData, encoding: .utf8)?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        if timedOut { return .failure(.timeout(shown, cmd.timeout)) }
        if p.terminationStatus != 0 { return .failure(.exit(shown, p.terminationStatus, String(stderr.suffix(600)))) }
        return .success(CLIResult(status: 0, stdout: outData, stderr: stderr, timedOut: false))
    }

    /// status --json, decoded. Decode failures carry the first bytes of what came back.
    func status() -> Result<GuardStatus, CLIError> { read(.status, GuardStatus.decode) }

    /// procs --json, decoded (the process view: every process linked to its agent).
    func procs() -> Result<ProcsSnapshot, CLIError> { read(.procs, ProcsSnapshot.decode) }

    private func read<T>(_ cmd: GuardCommand, _ decode: (Data) throws -> T) -> Result<T, CLIError> {
        switch run(cmd) {
        case let .failure(e): return .failure(e)
        case let .success(r):
            do { return .success(try decode(r.stdout)) }
            catch {
                let head = String(data: r.stdout.prefix(200), encoding: .utf8) ?? "\(r.stdout.count) bytes"
                return .failure(.decode(display(cmd), "\(error) — got: \(head)"))
            }
        }
    }
}
