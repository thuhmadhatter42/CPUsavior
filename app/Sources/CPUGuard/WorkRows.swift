import Foundation

struct WorkRow: Identifiable, Equatable {
    var lane: String
    var running: GuardStatus.RunningJob?
    var waiting: [GuardStatus.WaitingJob] = []
    var agents: [ProcsSnapshot.Agent] = []
    var settings: GuardStatus.Lane?

    var id: String { lane.isEmpty ? "claude-\(agents.first?.claudePid ?? 0)" : lane }
    var name: String { lane.isEmpty ? (agents.first?.name ?? "agent") : lane }
    var head: GuardStatus.WaitingJob? { running == nil ? waiting.first : nil }
    var extraJobs: [GuardStatus.WaitingJob] { running == nil ? Array(waiting.dropFirst()) : waiting }
    var cpu: Double { agents.reduce(0) { $0 + $1.cpu } }
    var rssMB: Double { agents.reduce(0) { $0 + $1.rssMB } }
    var procs: Int { agents.reduce(0) { $0 + $1.procs } }
    var hasControls: Bool { !lane.isEmpty }
}

enum WorkRows {
    static func build(status: GuardStatus?, agents: [ProcsSnapshot.Agent]) -> (rows: [WorkRow], hiddenLanes: [GuardStatus.Lane]) {
        var rows: [WorkRow] = []
        var index: [String: Int] = [:]
        func row(_ lane: String) -> Int {
            if let i = index[lane] { return i }
            rows.append(WorkRow(lane: lane, settings: status?.lanes.first { $0.name == lane }))
            index[lane] = rows.count - 1
            return rows.count - 1
        }
        for j in status?.running ?? [] {
            let i = row(j.lane)
            if let was = rows[i].running {
                AppLog.shared.error("rows", "lane \(j.lane) has two running jobs (\(was.ticket), \(j.ticket)): the engine runs one per lane; showing \(was.ticket)")
            } else {
                rows[i].running = j
            }
        }
        for j in (status?.queue ?? []).sorted(by: { $0.position < $1.position }) { rows[row(j.lane)].waiting.append(j) }
        for a in agents {
            if a.lane.isEmpty { rows.append(WorkRow(lane: "", agents: [a])) } else { rows[row(a.lane)].agents.append(a) }
        }
        let shown = Set(rows.map(\.lane))
        return (rows, (status?.lanes ?? []).filter { !shown.contains($0.name) })
    }

    static func admittedCores(laneCores: Int, pool: Int) -> Int { max(1, pool > 0 ? min(laneCores, pool) : laneCores) }

    static func changedSinceStart(_ job: GuardStatus.RunningJob, laneCores: Int?, pool: Int) -> Bool {
        guard let laneCores else { return false }
        return job.cores != admittedCores(laneCores: laneCores, pool: pool)
    }
}
