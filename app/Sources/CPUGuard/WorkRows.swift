import Foundation

struct WorkRow: Identifiable, Equatable {
    var lane: String
    var running: [GuardStatus.RunningJob] = []
    var waiting: [GuardStatus.WaitingJob] = []
    var agents: [ProcsSnapshot.Agent] = []
    var settings: GuardStatus.Lane?

    var id: String { lane.isEmpty ? "claude-\(agents.first?.claudePid ?? 0)" : lane }
    var name: String { lane.isEmpty ? (agents.first?.name ?? "agent") : lane }
    var lead: GuardStatus.RunningJob? { running.first }
    var moreRunning: [GuardStatus.RunningJob] { Array(running.dropFirst()) }
    var head: GuardStatus.WaitingJob? { running.isEmpty ? waiting.first : nil }
    var extraJobs: [GuardStatus.WaitingJob] { running.isEmpty ? Array(waiting.dropFirst()) : waiting }
    var cpu: Double { agents.reduce(0) { $0 + $1.cpu } }
    var rssMB: Double { agents.reduce(0) { $0 + $1.rssMB } }
    var procs: Int { agents.reduce(0) { $0 + $1.procs } }
    var hasControls: Bool { !lane.isEmpty }
    var activity: ActivityState { !running.isEmpty ? .working : head != nil ? .needsYou : .idle }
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
        for j in status?.running ?? [] { rows[row(j.lane)].running.append(j) }
        for j in (status?.queue ?? []).sorted(by: { $0.position < $1.position }) { rows[row(j.lane)].waiting.append(j) }
        for a in agents {
            if a.lane.isEmpty { rows.append(WorkRow(lane: "", agents: [a])) } else { rows[row(a.lane)].agents.append(a) }
        }
        for i in rows.indices {
            rows[i].running.sort(by: startedBefore)
            rows[i].agents.sort { $0.claudePid < $1.claudePid }
        }
        let shown = Set(rows.map(\.lane))
        let hidden = (status?.lanes ?? []).filter { !shown.contains($0.name) }.sorted { byName($0.name, $0.id, $1.name, $1.id) }
        return (rows.sorted(by: inLineOrder), hidden)
    }

    private static let reportLock = NSLock()
    private static var reportedStarts = Set<String>()

    private static func startDate(_ job: GuardStatus.RunningJob) -> Date? {
        if let d = Elapsed.date(job.since) { return d }
        reportLock.lock(); defer { reportLock.unlock() }
        if reportedStarts.insert(job.ticket).inserted {
            AppLog.shared.error("rows", "running job \(job.ticket) on \(job.lane) has an unreadable start time (\(job.since)): it is listed after the running jobs that have one")
        }
        return nil
    }

    private static func byName(_ a: String, _ aid: String, _ b: String, _ bid: String) -> Bool {
        let c = a.localizedCaseInsensitiveCompare(b)
        return c == .orderedSame ? aid < bid : c == .orderedAscending
    }

    private static func ticketBefore(_ a: String, _ b: String) -> Bool { a.compare(b, options: .numeric) == .orderedAscending }

    private static func startedBefore(_ a: GuardStatus.RunningJob, _ b: GuardStatus.RunningJob) -> Bool {
        switch (startDate(a), startDate(b)) {
        case let (x?, y?) where x != y: return x < y
        case (_?, nil): return true
        case (nil, _?): return false
        default: return ticketBefore(a.ticket, b.ticket)
        }
    }

    static func inLineOrder(_ a: WorkRow, _ b: WorkRow) -> Bool {
        let (ra, rb) = (rank(a.activity), rank(b.activity))
        if ra != rb { return ra < rb }
        switch a.activity {
        case .working:
            guard let ja = a.lead, let jb = b.lead else { return a.id < b.id }
            if startedBefore(ja, jb) { return true }
            return startedBefore(jb, ja) ? false : a.id < b.id
        case .needsYou:
            guard let ha = a.head, let hb = b.head else { return a.id < b.id }
            return ha.position != hb.position ? ha.position < hb.position : ha.ticket != hb.ticket ? ticketBefore(ha.ticket, hb.ticket) : a.id < b.id
        case .idle:
            return byName(a.name, a.id, b.name, b.id)
        }
    }

    private static func rank(_ s: ActivityState) -> Int {
        switch s {
        case .working: return 0
        case .needsYou: return 1
        case .idle: return 2
        }
    }

    static func admittedCores(laneCores: Int, pool: Int) -> Int { max(1, pool > 0 ? min(laneCores, pool) : laneCores) }

    static func changedSinceStart(_ job: GuardStatus.RunningJob, laneCores: Int?, pool: Int) -> Bool {
        guard let laneCores else { return false }
        return job.cores != admittedCores(laneCores: laneCores, pool: pool)
    }
}
