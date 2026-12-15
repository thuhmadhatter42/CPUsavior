import Foundation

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

    var isRead: Bool { self == .status || self == .procs }
    var timeout: TimeInterval {
        switch self {
        case .linkRefresh, .linkCheck, .linkAdd: return 30
        default: return isRead ? 6 : 12
        }
    }
}

struct CLIResult {
    var stdout: Data
    var stderr: String
}

struct ProcessOutput: Equatable {
    var status: Int32
    var stdout: Data
    var stderr: String
    var timedOut: Bool
    var stdoutText: String { (String(data: stdout, encoding: .utf8) ?? "").trimmingCharacters(in: .whitespacesAndNewlines) }
}

enum Runner {
    static let pathPrefix = "/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin"

    static func shown(_ exe: String, _ args: [String]) -> String {
        ([exe] + args).map { $0.contains(" ") ? "'\($0)'" : $0 }.joined(separator: " ")
    }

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
            p.terminate()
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
    case reported(String, String)

    var isUnknownCommand: Bool {
        if case let .exit(_, rc, err) = self { return rc == 2 && (err.contains("invalid choice") || err.contains("unknown command")) }
        return false
    }

    var description: String {
        switch self {
        case let .notFound(p): return "cpu-guard not found at \(p)"
        case let .launch(cmd, why): return "could not run \(cmd): \(why)"
        case let .exit(cmd, rc, err): return "\(cmd) exited \(rc)" + (err.isEmpty ? "" : ": \(err)")
        case let .timeout(cmd, t): return Whole.finite(t).map { "\(cmd) gave no answer in \($0) s" } ?? "\(cmd) gave no answer in time"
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
    static func resolvedPath(env: [String: String] = ProcessInfo.processInfo.environment,
                             defaults: UserDefaults = .standard) -> String {
        if let e = env[House.cliEnv], !e.isEmpty { return expand(e) }
        if let d = defaults.string(forKey: "cliPath"), !d.isEmpty { return expand(d) }
        return expand(House.cliDefault)
    }

    static func expand(_ p: String) -> String { (p as NSString).expandingTildeInPath }

    let path: String
    private let log: AppLog
    private let drops: RowDrops
    init(path: String = GuardCLI.resolvedPath(), log: AppLog = .shared, drops: RowDrops = .shared) {
        self.path = path; self.log = log; self.drops = drops
    }

    func display(_ cmd: GuardCommand) -> String { Runner.shown(path, cmd.arguments) }

    func run(_ cmd: GuardCommand) -> Result<CLIResult, CLIError> {
        switch Runner.run(path, cmd.arguments, timeout: cmd.timeout) {
        case let .failure(e): return .failure(e)
        case let .success(o):
            if o.timedOut { return .failure(.timeout(display(cmd), cmd.timeout)) }
            if o.status != 0 { return .failure(.exit(display(cmd), o.status, String(o.stderr.suffix(600)))) }
            return .success(CLIResult(stdout: o.stdout, stderr: o.stderr))
        }
    }

    func status() -> Result<GuardStatus, CLIError> { read(.status) { try GuardStatus.decode($0, log: log, drops: drops) } }

    func procs() -> Result<ProcsSnapshot, CLIError> { read(.procs) { try ProcsSnapshot.decode($0, log: log, drops: drops) } }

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
