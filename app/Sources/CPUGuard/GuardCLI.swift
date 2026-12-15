import Foundation

// THE ONLY WAY THE APP TOUCHES THE GUARD: run the `cpu-guard` CLI (the one writer of ~/.cpu-guard/).
//   read:   cpu-guard status --json          (every 2 s, GuardModel)
//           cpu-guard procs --json           (every 3 s, AgentsModel: every process, linked to its agent)
//   change: cpu-guard lane set <L> --cores N | --priority high|normal|low | --door open|closed
//           cpu-guard pool set N | pool auto
//           cpu-guard rule add --comm <comm> --label <text>   (future runs of <comm> wait in line; nothing running is touched)
//           cpu-guard lane set <L> --mem GB|auto | --sofia auto|yes|no      cpu-guard pool set-backfill off|safe|easy
//           cpu-guard meter tick --json (every 10 s) | meter set --renice on|off --cores X --after S
//           cpu-guard link refresh (every 15 s while a Mac is linked) | link add|rm|check | link sofia on|off | link set-default on|off | link set-cap N
// Every failure (missing CLI, non-zero exit, timeout, undecodable JSON) is an AppLog error with the command and stderr.
// A call that outlives its timeout is terminated: it is the app's own child process, never a guarded job.
// Every child process the app starts (this CLI, and Connect's install.sh / uninstall.sh / `cpu-guard --version`) goes
// through ONE runner, `Runner.run` below.

enum GuardCommand: Equatable {
    case status
    case procs
    case laneCores(String, Int)
    case lanePriority(String, GuardStatus.Priority)
    case laneDoor(String, open: Bool)
    case pool(Int)
    case poolAuto
    case ruleAdd(comm: String, label: String)
    case laneMem(String, Double?)
    case laneSofia(String, GuardStatus.SofiaChoice)
    case poolBackfill(GuardStatus.BackfillMode)
    case meterTick
    case meterSet(on: Bool, cores: Double, after: Int)
    case linkRefresh
    case linkAdd(name: String, host: String)
    case linkRemove(String)
    case linkCheck(String)
    case linkSofia(on: Bool)
    case linkSetDefault(on: Bool)
    case linkSetCap(Int)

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
        case let .laneMem(l, gb): return ["lane", "set", l, "--mem", gb.map { JobText.gb($0, unit: false) } ?? "auto"]
        case let .laneSofia(l, c): return ["lane", "set", l, "--sofia", c.rawValue]
        case let .poolBackfill(m): return ["pool", "set-backfill", m.rawValue]
        case .meterTick: return ["meter", "tick", "--json"]
        case let .meterSet(on, cores, after):
            return ["meter", "set", "--renice", on ? "on" : "off", "--cores", String(format: "%g", cores), "--after", String(after)]
        case .linkRefresh: return ["link", "refresh"]
        case let .linkAdd(name, host): return ["link", "add", name, "--host", host]
        case let .linkRemove(name): return ["link", "rm", name]
        case let .linkCheck(name): return ["link", "check", name]
        case let .linkSofia(on): return ["link", "sofia", on ? "on" : "off"]
        case let .linkSetDefault(on): return ["link", "set-default", on ? "on" : "off"]
        case let .linkSetCap(n): return ["link", "set-cap", String(n)]
        }
    }

    /// A read (status, procs) or a change. Reads get the short timeout.
    var isRead: Bool { self == .status || self == .procs }
    var timeout: TimeInterval {
        switch self {
        case .linkRefresh, .linkCheck, .linkAdd: return 30
        default: return isRead ? 6 : 12
        }
    }
}

/// A CLI call that exited 0: what it printed.
struct CLIResult {
    var stdout: Data
    var stderr: String
}

/// What one finished program run gave back (any exit code).
struct ProcessOutput: Equatable {
    var status: Int32          // the exit code; -1 when it was stopped at its timeout
    var stdout: Data
    var stderr: String         // trimmed
    var timedOut: Bool
    var stdoutText: String { (String(data: stdout, encoding: .utf8) ?? "").trimmingCharacters(in: .whitespacesAndNewlines) }
}

/// THE ONE PROCESS RUNNER: runs one program to the end, with a timeout. Only the app's own children (the CLI, the
/// Connect scripts), never a guarded job. Blocking: call it off the main thread.
enum Runner {
    /// A GUI app gets launchd's short PATH; the CLI's `#!/usr/bin/env python3` and the Connect scripts must still find
    /// python3 (Homebrew, python.org; Sofia: /usr/local/bin/python3). Put in front of whatever PATH the app has.
    static let pathPrefix = "/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin"

    /// The command as a person would type it, for the log and the Report.
    static func shown(_ exe: String, _ args: [String]) -> String {
        ([exe] + args).map { $0.contains(" ") ? "'\($0)'" : $0 }.joined(separator: " ")
    }

    /// The pipes' bytes, written by the two reader threads and read once both are done (or given up on).
    private final class Collected: @unchecked Sendable {
        private let lock = NSLock()
        private var out = Data(), err = Data()
        func set(out d: Data) { lock.lock(); out = d; lock.unlock() }
        func set(err d: Data) { lock.lock(); err = d; lock.unlock() }
        var both: (Data, Data) { lock.lock(); defer { lock.unlock() }; return (out, err) }
    }

    static func run(_ exe: String, _ args: [String], env: [String: String] = ProcessInfo.processInfo.environment,
                    timeout: TimeInterval) -> Result<ProcessOutput, CLIError> {
        let cmd = shown(exe, args)
        guard FileManager.default.isExecutableFile(atPath: exe) else { return .failure(.notFound(exe)) }
        let p = Process()
        p.executableURL = URL(fileURLWithPath: exe)
        p.arguments = args
        var e = env
        e["PATH"] = pathPrefix + (e["PATH"].map { ":" + $0 } ?? "")
        p.environment = e
        let out = Pipe(), err = Pipe()
        p.standardOutput = out
        p.standardError = err
        p.standardInput = FileHandle.nullDevice
        // The handler is in place before the child starts, so an instant exit cannot slip past it.
        let done = DispatchSemaphore(value: 0)
        p.terminationHandler = { _ in done.signal() }
        let got = Collected()
        let group = DispatchGroup()
        group.enter(); group.enter()
        DispatchQueue.global().async { got.set(out: out.fileHandleForReading.readDataToEndOfFile()); group.leave() }
        DispatchQueue.global().async { got.set(err: err.fileHandleForReading.readDataToEndOfFile()); group.leave() }
        do { try p.run() } catch {
            try? out.fileHandleForWriting.close(); try? err.fileHandleForWriting.close()
            return .failure(.launch(cmd, error.localizedDescription))
        }
        var timedOut = false
        if done.wait(timeout: .now() + timeout) == .timedOut {
            timedOut = true
            p.terminate()                       // our own child, never a guarded job
            _ = done.wait(timeout: .now() + 2)
        }
        _ = group.wait(timeout: .now() + 2)
        let (o, s) = got.both
        return .success(ProcessOutput(status: timedOut ? -1 : p.terminationStatus, stdout: o,
                                      stderr: (String(data: s, encoding: .utf8) ?? "").trimmingCharacters(in: .whitespacesAndNewlines),
                                      timedOut: timedOut))
    }
}

enum CLIError: Error, Equatable, CustomStringConvertible {
    case notFound(String)
    case launch(String, String)
    case exit(String, Int32, String)
    case timeout(String, TimeInterval)
    case decode(String, String)
    case reported(String, String)      // the CLI ran and answered with its own {"error": "..."} document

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
        case let .reported(cmd, why): return "\(cmd) reported: \(why)"
        }
    }

    static func firstLine(_ s: String) -> String? {
        s.split(whereSeparator: \.isNewline).map { $0.trimmingCharacters(in: .whitespaces) }.first { !$0.isEmpty }
    }

    var short: String {
        switch self {
        case .notFound: return "cpu-guard command not found."
        case .launch: return "cpu-guard would not start."
        case let .exit(_, rc, err): return Self.firstLine(err).map { $0.hasSuffix(".") ? $0 : $0 + "." } ?? "cpu-guard failed (exit \(rc))."
        case .timeout: return "cpu-guard gave no answer."
        case .decode: return "cpu-guard's answer did not read."
        case .reported: return "cpu-guard could not take a reading."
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
    func display(_ cmd: GuardCommand) -> String { Runner.shown(path, cmd.arguments) }

    /// Blocking: call it off the main thread. A non-zero exit or a timeout is a failure.
    func run(_ cmd: GuardCommand) -> Result<CLIResult, CLIError> {
        switch Runner.run(path, cmd.arguments, timeout: cmd.timeout) {
        case let .failure(e): return .failure(e)
        case let .success(o):
            if o.timedOut { return .failure(.timeout(display(cmd), cmd.timeout)) }
            if o.status != 0 { return .failure(.exit(display(cmd), o.status, String(o.stderr.suffix(600)))) }
            return .success(CLIResult(stdout: o.stdout, stderr: o.stderr))
        }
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
            catch let e as ProcsSnapshot.Reported { return .failure(.reported(display(cmd), e.message)) }
            catch {
                let head = String(data: r.stdout.prefix(200), encoding: .utf8) ?? "\(r.stdout.count) bytes"
                return .failure(.decode(display(cmd), "\(error) — got: \(head)"))
            }
        }
    }
}
