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
    @Published private(set) var pendingMem: [String: Double] = [:]
    @Published private(set) var pendingSofia: [String: GuardStatus.SofiaChoice] = [:]
    @Published private(set) var pendingBackfill: GuardStatus.BackfillMode?
    @Published private(set) var pendingLinkOn: Bool?
    @Published private(set) var pendingLinkDefault: Bool?
    @Published private(set) var pendingCap: Int?
    @Published private(set) var pendingRenice: Bool?
    @Published private(set) var linkNote: String?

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
    func memGB(named name: String) -> Double? {
        if let p = pendingMem[name] { return p == 0 ? nil : p }
        return lane(name)?.memGB
    }
    func sofia(named name: String) -> GuardStatus.SofiaChoice {
        pendingSofia[name] ?? lane(name)?.sofia.flatMap(GuardStatus.SofiaChoice.init(rawValue:)) ?? .auto
    }
    var backfill: GuardStatus.BackfillMode {
        pendingBackfill ?? status?.backfill.flatMap(GuardStatus.BackfillMode.init(rawValue:)) ?? .safe
    }
    var linkOn: Bool { pendingLinkOn ?? status?.link?.enabled ?? true }
    var linkDefault: Bool { pendingLinkDefault ?? status?.link?.defaultOn ?? true }
    var capPct: Int { pendingCap ?? status?.link?.capPct ?? GuardStatus.Link.capMax }
    var reniceOn: Bool { pendingRenice ?? (status?.renice == "on") }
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

    func setMem(_ lane: String, _ gb: Double?) { pendingMem[lane] = gb ?? 0; send(.laneMem(lane, gb)) }
    func setSofia(_ lane: String, _ c: GuardStatus.SofiaChoice) { pendingSofia[lane] = c; send(.laneSofia(lane, c)) }
    func setBackfill(_ m: GuardStatus.BackfillMode) { pendingBackfill = m; send(.poolBackfill(m)) }
    func setLink(on: Bool) { pendingLinkOn = on; send(.linkSofia(on: on)) }
    func setLinkDefault(on: Bool) { pendingLinkDefault = on; send(.linkSetDefault(on: on)) }
    func setCap(_ n: Int) { pendingCap = n; send(.linkSetCap(n)) }
    func setRenice(on: Bool, cores: Double, after: Int) { pendingRenice = on; send(.meterSet(on: on, cores: cores, after: after)) }
    func linkAdd(name: String, host: String) { send(.linkAdd(name: name, host: host), note: true) }
    func linkRemove(_ name: String) { send(.linkRemove(name), note: true) }
    func linkCheck(_ name: String) { send(.linkCheck(name), note: true) }

    private func send(_ cmd: GuardCommand, note: Bool = false) {
        let cli = self.cli
        AppLog.shared.info("change", cli.display(cmd))
        queue.async {
            let r = cli.run(cmd)
            let s = cli.status()
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    self.dropPending(cmd)
                    if note { self.linkNote = Self.noteLine(r) }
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

    static func noteLine(_ r: Result<CLIResult, CLIError>) -> String {
        switch r {
        case let .success(res):
            let text = (String(data: res.stdout, encoding: .utf8) ?? "") + "\n" + res.stderr
            return text.split(separator: "\n").map { $0.trimmingCharacters(in: .whitespaces) }.first { !$0.isEmpty } ?? "Done."
        case let .failure(e): return e.short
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
        case let .laneMem(l, g): if pendingMem[l] == (g ?? 0) { pendingMem[l] = nil }
        case let .laneSofia(l, c): if pendingSofia[l] == c { pendingSofia[l] = nil }
        case let .poolBackfill(m): if pendingBackfill == m { pendingBackfill = nil }
        case let .linkSofia(on): if pendingLinkOn == on { pendingLinkOn = nil }
        case let .linkSetDefault(on): if pendingLinkDefault == on { pendingLinkDefault = nil }
        case let .linkSetCap(n): if pendingCap == n { pendingCap = nil }
        case let .meterSet(on, _, _): if pendingRenice == on { pendingRenice = nil }
        case .status, .procs, .ruleAdd, .meterTick, .linkRefresh, .linkAdd, .linkRemove, .linkCheck: break
        }
    }

    var summary: [String] {
        var out = ["CLI: \(cli.path)"]
        if let s = status { out.append("Host \(s.host), CLI \(s.version), pool \(Shown.count(s.pool)), jobs use \(s.inUseText(pool: s.pool)), booked \(Shown.count(s.coresInUse)), lanes \(s.lanes.count), running \(s.running.count), waiting \(s.queue.count)") }
        if let e = error { out.append("Last CLI error: \(e.description)") }
        return out
    }
}
