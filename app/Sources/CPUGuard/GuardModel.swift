import Foundation
import SwiftUI

// The app's model of the guard: the last status the CLI gave, the last error, and the changes J makes.
// (Its sibling AgentsModel reads `procs --json` on its own 3 s clock for the Agents section.)
// Reads every House.pollSeconds; one CLI call at a time on a serial queue (a change, then a fresh read).
// A change shows at once (pending) and is replaced by the CLI's answer on the next read.
// Every change applies to the NEXT admission only; nothing running is touched (the CLI's rule, and this app has
// no control that pauses, stops or kills anything).

@MainActor
final class GuardModel: ObservableObject {
    static let shared = GuardModel()

    @Published private(set) var status: GuardStatus?
    @Published private(set) var error: CLIError?
    @Published private(set) var lastRead: Date?
    @Published private(set) var now = Date()
    /// Changes sent but not yet seen in a status read: lane -> value.
    @Published private(set) var pendingCores: [String: Int] = [:]
    @Published private(set) var pendingPriority: [String: GuardStatus.Priority] = [:]
    @Published private(set) var pendingDoor: [String: Bool] = [:]
    @Published private(set) var pendingPool: Int?
    @Published private(set) var pendingPoolAuto: Bool?

    let cli: GuardCLI
    private let queue = DispatchQueue(label: "cpu-guard.cli")
    private var timer: Timer?
    private var reading = false
    private var failures = 0

    init(cli: GuardCLI = GuardCLI()) {
        self.cli = cli
    }

    var running: Bool { !(status?.running.isEmpty ?? true) }
    var physicalCores: Int {
        var n: Int32 = 0; var size = MemoryLayout<Int32>.size
        if sysctlbyname("hw.physicalcpu", &n, &size, nil, 0) == 0, n > 0 { return Int(n) }
        return ProcessInfo.processInfo.activeProcessorCount
    }

    func start() {
        AppLog.shared.info("cli", "reading \(cli.display(.status)) every \(Int(House.pollSeconds)) s")
        refresh()
        let t = Timer(timeInterval: House.pollSeconds, repeats: true) { [weak self] _ in
            MainActor.assumeIsolated { self?.refresh() }
        }
        RunLoop.main.add(t, forMode: .common)
        timer = t
    }

    func stop() { timer?.invalidate(); timer = nil }

    /// One read. Skipped while one is still out (a slow CLI never piles up calls).
    func refresh() {
        now = Date()
        guard !reading else { return }
        reading = true
        let cli = self.cli
        queue.async {
            let r = cli.status()
            DispatchQueue.main.async { MainActor.assumeIsolated { self.took(r) } }
        }
    }

    private func took(_ r: Result<GuardStatus, CLIError>, own: Bool = false) {
        if !own { reading = false }
        now = Date()
        switch r {
        case let .success(s):
            if error != nil { AppLog.shared.info("cli", "status reads again after \(failures) failed read(s)") }
            failures = 0
            error = nil
            status = s
            lastRead = now
            settlePending(with: s)
        case let .failure(e):
            failures += 1
            // Log the first failure and every change of failure; a steady failure is not 30 lines a minute.
            if e != error { AppLog.shared.error("cli", e.description) }
            else if failures % 150 == 0 { AppLog.shared.error("cli", "still failing (\(failures) reads): \(e.description)") }
            error = e
        }
    }

    private func settlePending(with s: GuardStatus) {
        for (l, v) in pendingCores where s.lanes.first(where: { $0.name == l })?.cores == v { pendingCores[l] = nil }
        for (l, v) in pendingPriority where s.lanes.first(where: { $0.name == l })?.priority == v.rawValue { pendingPriority[l] = nil }
        for (l, v) in pendingDoor where s.lanes.first(where: { $0.name == l })?.doorOpen == v { pendingDoor[l] = nil }
        if let p = pendingPool, s.pool == p { pendingPool = nil }
        if let a = pendingPoolAuto, s.poolAuto == a { pendingPoolAuto = nil }
    }

    // MARK: what the popover shows (a pending change wins until the CLI confirms it)

    func cores(_ lane: GuardStatus.Lane) -> Int { pendingCores[lane.name] ?? lane.cores }
    func priority(_ lane: GuardStatus.Lane) -> GuardStatus.Priority {
        pendingPriority[lane.name] ?? GuardStatus.Priority(rawValue: lane.priority) ?? .normal
    }
    func doorOpen(_ lane: GuardStatus.Lane) -> Bool { pendingDoor[lane.name] ?? lane.doorOpen }
    var pool: Int { pendingPool ?? status?.pool ?? 0 }
    /// The pool follows the calculated value (the CLI says so in status; an older CLI never does).
    var poolAuto: Bool { pendingPoolAuto ?? status?.poolAuto ?? false }
    /// "Auto (10)": the calculated pool, when the CLI sends it, or the pool itself while it is in auto mode.
    var poolAutoLabel: String {
        if let n = status?.poolCalculated { return "Auto (\(n))" }
        if status?.poolAuto == true, let n = status?.pool { return "Auto (\(n))" }
        return "Auto"
    }
    var poolRange: ClosedRange<Int> { 1...max(physicalCores, status?.pool ?? 1, 1) }
    func coresRange() -> ClosedRange<Int> { 1...max(pool, 1) }

    // MARK: changes, each one CLI call

    func setCores(_ lane: String, _ n: Int) { pendingCores[lane] = n; send(.laneCores(lane, n)) }
    func setPriority(_ lane: String, _ p: GuardStatus.Priority) { pendingPriority[lane] = p; send(.lanePriority(lane, p)) }
    func setDoor(_ lane: String, open: Bool) { pendingDoor[lane] = open; send(.laneDoor(lane, open: open)) }
    func setPool(_ n: Int) { pendingPool = n; pendingPoolAuto = false; send(.pool(n)) }
    /// Back to the calculated pool (`pool auto`). Running jobs keep their cores.
    func setPoolAuto() {
        pendingPoolAuto = true
        if let n = status?.poolCalculated { pendingPool = n }
        send(.poolAuto)
    }

    private func send(_ cmd: GuardCommand) {
        let cli = self.cli
        AppLog.shared.info("change", cli.display(cmd))
        queue.async {
            let r = cli.run(cmd)
            // the read right after the change, on the same queue: the popover shows what the CLI actually kept
            // (it may cap a lane's cores at the pool), and the pending value goes either way
            let s = cli.status()
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    self.dropPending(cmd)
                    switch r {
                    case let .failure(e):
                        AppLog.shared.error("change", e.description)
                        self.error = e
                        if case let .success(st) = s { self.status = st; self.lastRead = Date() }
                    case let .success(res):
                        // the command, its exit and what it printed on stderr: every change is in the log either way
                        AppLog.shared.info("change", "\(cli.display(cmd)): exit 0" + (res.stderr.isEmpty ? "" : ", stderr: \(res.stderr)"))
                        self.took(s, own: true)
                    }
                }
            }
        }
    }

    private func dropPending(_ cmd: GuardCommand) {
        switch cmd {
        // only when no newer click on the same control is still on its way
        case let .laneCores(l, n): if pendingCores[l] == n { pendingCores[l] = nil }
        case let .lanePriority(l, p): if pendingPriority[l] == p { pendingPriority[l] = nil }
        case let .laneDoor(l, o): if pendingDoor[l] == o { pendingDoor[l] = nil }
        case let .pool(n): if pendingPool == n { pendingPool = nil }; if pendingPoolAuto == false { pendingPoolAuto = nil }
        case .poolAuto:
            if pendingPoolAuto == true { pendingPoolAuto = nil }
            if pendingPool == status?.poolCalculated { pendingPool = nil }
        case .status, .procs, .ruleAdd: break
        }
    }

    /// For the Report and Doctor.
    var summary: [String] {
        var out = ["CLI: \(cli.path)"]
        if let s = status { out.append("Host \(s.host), CLI \(s.version), pool \(s.pool), in use \(s.coresInUse), lanes \(s.lanes.count), running \(s.running.count), waiting \(s.queue.count)") }
        if let e = error { out.append("Last CLI error: \(e.description)") }
        return out
    }
}
