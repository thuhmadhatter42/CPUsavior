import Foundation
import SwiftUI

@MainActor
final class GuardModel: ObservableObject {
    static let shared = GuardModel()

    @Published private(set) var status: GuardStatus?
    @Published private(set) var error: CLIError?
    @Published private(set) var now = Date()
    @Published private(set) var pendingCores: [String: Int] = [:]
    @Published private(set) var pendingPriority: [String: GuardStatus.Priority] = [:]
    @Published private(set) var pendingDoor: [String: Bool] = [:]
    @Published private(set) var pendingPool: Int?
    @Published private(set) var pendingPoolAuto: Bool?

    let cli: GuardCLI
    private let queue = DispatchQueue(label: "cpu-guard.cli")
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
        case let .failure(e):
            failures += 1
            if e != error { AppLog.shared.error("cli", e.description) }
            else if failures % 150 == 0 { AppLog.shared.error("cli", "still failing (\(failures) reads): \(e.description)") }
            error = e
        }
    }

    private func lane(_ name: String) -> GuardStatus.Lane? { status?.lanes.first { $0.name == name } }

    func cores(named name: String) -> Int? { pendingCores[name] ?? status?.cores(forLane: name) }
    func priority(named name: String) -> GuardStatus.Priority {
        pendingPriority[name] ?? lane(name).flatMap { GuardStatus.Priority(rawValue: $0.priority) } ?? .normal
    }
    func doorOpen(named name: String) -> Bool { pendingDoor[name] ?? lane(name)?.doorOpen ?? true }
    var pool: Int { pendingPool ?? status?.pool ?? 0 }
    var poolAuto: Bool { pendingPoolAuto ?? status?.poolAuto ?? false }
    var poolAutoLabel: String {
        if let n = status?.poolCalculated { return "Auto (\(n))" }
        if status?.poolAuto == true, let n = status?.pool { return "Auto (\(n))" }
        return "Auto"
    }
    var poolRange: ClosedRange<Int> { 1...max(physicalCores, status?.pool ?? 1, 1) }
    func coresRange() -> ClosedRange<Int> { 1...max(pool, 1) }


    func setCores(_ lane: String, _ n: Int) { pendingCores[lane] = n; send(.laneCores(lane, n)) }
    func setPriority(_ lane: String, _ p: GuardStatus.Priority) { pendingPriority[lane] = p; send(.lanePriority(lane, p)) }
    func setDoor(_ lane: String, open: Bool) { pendingDoor[lane] = open; send(.laneDoor(lane, open: open)) }
    func setPool(_ n: Int) { pendingPool = n; pendingPoolAuto = false; send(.pool(n)) }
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
            let s = cli.status()
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    self.dropPending(cmd)
                    switch r {
                    case let .failure(e):
                        AppLog.shared.error("change", e.description)
                        self.error = e
                        if case let .success(st) = s { self.status = st }
                    case let .success(res):
                        AppLog.shared.info("change", "\(cli.display(cmd)): exit 0" + (res.stderr.isEmpty ? "" : ", stderr: \(res.stderr)"))
                        self.took(s, own: true)
                    }
                }
            }
        }
    }

    private func dropPending(_ cmd: GuardCommand) {
        switch cmd {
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

    var summary: [String] {
        var out = ["CLI: \(cli.path)"]
        if let s = status { out.append("Host \(s.host), CLI \(s.version), pool \(s.pool), jobs use \(s.inUseText(pool: s.pool)), booked \(s.coresInUse), lanes \(s.lanes.count), running \(s.running.count), waiting \(s.queue.count)") }
        if let e = error { out.append("Last CLI error: \(e.description)") }
        return out
    }
}
