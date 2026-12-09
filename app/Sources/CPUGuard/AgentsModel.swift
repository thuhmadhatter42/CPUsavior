import Foundation
import SwiftUI

// The Agents section's model: `cpu-guard procs --json` every 3 s (separate from GuardModel's status read), the hot rule
// over those readings, and "Gate this" (= `cpu-guard rule add`, future runs only). A view of the machine plus one CLI
// call: it never reads ps itself, never writes ~/.cpu-guard/, and has no control that pauses, stops or kills anything.
// Lane cores for the hot rule come from GuardModel's last status (a lane the guard has not seen yet: the CLI's default).

@MainActor
final class AgentsModel: ObservableObject {
    static let shared = AgentsModel(guardModel: GuardModel.shared)

    @Published private(set) var snapshot: ProcsSnapshot?
    @Published private(set) var error: CLIError?
    /// The CLI has no `procs` yet (an older cpu-guard): the section says so and reads once a minute.
    @Published private(set) var unsupported = false
    /// Agents (claude pids) over their line for 30 s.
    @Published private(set) var hot: Set<Int> = []
    /// Comms with a `rule add` on its way; comms gated from this app (this run); the last refusal per comm.
    @Published private(set) var gating: Set<String> = []
    @Published private(set) var gatedHere: Set<String> = []
    @Published private(set) var gateError: [String: String] = [:]

    let cli: GuardCLI
    private weak var guardModel: GuardModel?
    private let queue = DispatchQueue(label: "cpu-guard.procs")
    private var timer: Timer?
    private var reading = false
    private var tracker = HotTracker()
    private var lastGood: Date?
    private var failures = 0
    private var nextTry = Date.distantPast

    init(cli: GuardCLI = GuardCLI(), guardModel: GuardModel?) {
        self.cli = cli
        self.guardModel = guardModel
    }

    var anyHot: Bool { !hot.isEmpty }
    var agents: [ProcsSnapshot.Agent] { snapshot?.sortedAgents ?? [] }

    func start() {
        AppLog.shared.info("procs", "reading \(cli.display(.procs)) every \(Int(House.procsPollSeconds)) s")
        refresh()
        let t = Timer(timeInterval: House.procsPollSeconds, repeats: true) { [weak self] _ in
            MainActor.assumeIsolated { self?.refresh() }
        }
        RunLoop.main.add(t, forMode: .common)
        timer = t
    }

    func stop() { timer?.invalidate(); timer = nil }

    /// One read; skipped while one is out, and while an older CLI is waiting out its minute.
    func refresh(force: Bool = false) {
        guard !reading, force || Date() >= nextTry else { return }
        reading = true
        let cli = self.cli
        queue.async {
            let r = cli.procs()
            DispatchQueue.main.async { MainActor.assumeIsolated { self.took(r) } }
        }
    }

    /// The lane's cores as the guard has them (the hot line is cores × 100). nil before the first status, or when the
    /// CLI does not send default_cores for a lane it has not seen.
    func laneCores(_ lane: String) -> Int? { guardModel?.status?.cores(forLane: lane) }

    func advice(_ a: ProcsSnapshot.Agent) -> HotAdvice? { HotAdvice.make(a, gatedHere: gatedHere) }

    private func took(_ r: Result<ProcsSnapshot, CLIError>, own: Bool = false) {
        if !own { reading = false }
        let now = Date()
        switch r {
        case let .success(s):
            if error != nil || unsupported { AppLog.shared.info("procs", "procs reads again after \(failures) failed read(s)") }
            failures = 0; error = nil; unsupported = false; nextTry = .distantPast
            snapshot = s
            lastGood = now
            let before = hot
            tracker.step(s.agents, laneCores: laneCores, at: now)
            hot = Set(s.agents.filter { tracker.isHot($0.id, at: now) }.map(\.id))
            logHotChanges(from: before, in: s)
        case let .failure(e):
            failures += 1
            // Every failure is counted in the log: each new kind at once, a steady one as a count once a minute.
            if e != error { AppLog.shared.error("procs", e.description) }
            else if failures % 20 == 0 { AppLog.shared.error("procs", "still failing (\(failures) reads): \(e.description)") }
            error = e
            if e.isUnknownCommand {
                if !unsupported { AppLog.shared.warn("procs", "this cpu-guard has no procs command; trying again once a minute") }
                unsupported = true
                nextTry = now.addingTimeInterval(60)
            }
            // no fresh reading: nothing is called hot on old data
            if let g = lastGood, now.timeIntervalSince(g) > HotTracker.maxGap { tracker.reset(); hot = [] }
            if lastGood == nil { hot = [] }
        }
    }

    private func logHotChanges(from before: Set<Int>, in s: ProcsSnapshot) {
        for a in s.agents where hot.contains(a.id) && !before.contains(a.id) {
            AppLog.shared.warn("agents", "\(a.name) (claude \(a.claudePid)) hot: \(advice(a)?.line ?? ProcText.cores(a.ungatedCPU) + " outside the line"), lane cores \(laneCores(a.lane).map(String.init) ?? "unknown")")
        }
        for id in before.subtracting(hot) {
            let name = s.agents.first { $0.id == id }?.name ?? "claude \(id) (gone)"
            AppLog.shared.info("agents", "\(name) no longer hot")
        }
    }

    // MARK: Gate this (future runs only)

    /// Runs `cpu-guard rule add --comm <comm> --label …` once J confirmed, then reads procs again.
    func gate(_ g: GateRequest) {
        guard !gating.contains(g.comm) else { return }
        gating.insert(g.comm)
        gateError[g.comm] = nil
        let cli = self.cli, cmd = g.command
        AppLog.shared.info("change", cli.display(cmd))
        queue.async {
            let r = cli.run(cmd)
            let s = cli.procs()
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    self.gating.remove(g.comm)
                    switch r {
                    case let .success(res):
                        AppLog.shared.info("change", "\(cli.display(cmd)): exit 0" + (res.stderr.isEmpty ? "" : ", stderr: \(res.stderr)"))
                        self.gatedHere.insert(g.comm)
                    case let .failure(e):
                        AppLog.shared.error("change", e.description)
                        self.gateError[g.comm] = e.isUnknownCommand ? "This cpu-guard cannot gate yet." : e.short
                    }
                    self.took(s, own: true)
                }
            }
        }
    }

    /// For the Report and Doctor.
    var summary: [String] {
        var out: [String] = []
        if let s = snapshot {
            out.append("Agents \(s.agents.count) (\(hot.count) hot), other \(s.other.count), logical CPUs \(s.logicalCPUs)")
        }
        if unsupported { out.append("procs: this cpu-guard has no procs command") }
        else if let e = error { out.append("Last procs error: \(e.description)") }
        if !gatedHere.isEmpty { out.append("Gated from the app this run: \(gatedHere.sorted().joined(separator: ", "))") }
        return out
    }
}
