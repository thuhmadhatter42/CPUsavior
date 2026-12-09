import Foundation

// THE PROCESS VIEW'S CONTRACT: `cpu-guard procs --json` (plan §9; frozen by the CLI in docs/procs-schema.json +
// docs/procs-sample.json). One snapshot of every process, each linked to the nearest `claude` ancestor = one agent.
// The app is a view: it decodes this, keeps a short history for the hot rule, and never reads `ps` itself.
// Decoding is lenient like GuardStatus: new fields are ignored, missing ones fall back, one bad entry is dropped
// (not the whole list). A body with no "agents" key is not this document: a logged decode failure.

struct ProcsSnapshot: Decodable, Equatable {
    var at: String = ""
    var logicalCPUs: Int = 0
    var load: [Double] = []
    var agents: [Agent] = []
    var other: [Other] = []

    /// One kind of process inside an agent: "80 × Google Chrome".
    struct Group: Decodable, Equatable {
        var comm: String
        var count: Int = 1
        var cpu: Double = 0            // percent, 100 = one core
        var rssMB: Double = 0
        var kind: String?              // the door's word for it when it can tell: build, browser, …
        var gateRule: String?          // the rule that would gate it; nil = nothing would
        var gatedCPU: Double = 0       // the part already inside an admitted job (optional field; 0 when absent)

        var ungatedCPU: Double { max(0, cpu - gatedCPU) }

        enum CodingKeys: String, CodingKey { case comm, count, cpu, kind; case rssMB = "rss_mb", gateRule = "gate_rule", gatedCPU = "gated_cpu" }
        init(comm: String, count: Int = 1, cpu: Double = 0, rssMB: Double = 0, kind: String? = nil, gateRule: String? = nil, gatedCPU: Double = 0) {
            self.comm = comm; self.count = count; self.cpu = cpu; self.rssMB = rssMB; self.kind = kind; self.gateRule = gateRule; self.gatedCPU = gatedCPU
        }
        init(from d: Decoder) throws {
            let c = try d.container(keyedBy: CodingKeys.self)
            comm = try c.decode(String.self, forKey: .comm)
            count = (try? c.decodeIfPresent(Int.self, forKey: .count)) ?? 1
            cpu = (try? c.decodeIfPresent(Double.self, forKey: .cpu)) ?? 0
            rssMB = (try? c.decodeIfPresent(Double.self, forKey: .rssMB)) ?? 0
            kind = (try? c.decodeIfPresent(String.self, forKey: .kind)) ?? nil
            gateRule = (try? c.decodeIfPresent(String.self, forKey: .gateRule)) ?? nil
            gatedCPU = (try? c.decodeIfPresent(Double.self, forKey: .gatedCPU)) ?? 0
        }
    }

    /// One Claude session (its subagents run inside it) and everything under it.
    struct Agent: Decodable, Equatable, Identifiable {
        var claudePid: Int
        var folder: String = ""
        var lane: String = ""
        var cpu: Double = 0
        var rssMB: Double = 0
        var procs: Int = 0
        var gatedCPU: Double = 0
        var ungatedCPU: Double = 0
        var top: [Group] = []
        var id: Int { claudePid }

        /// The row's name: the lane, else the folder's last part, else the pid.
        var name: String {
            if !lane.isEmpty { return lane }
            let last = ProcText.tail(folder, parts: 1)
            return last.isEmpty ? "claude \(claudePid)" : last
        }

        enum CodingKeys: String, CodingKey {
            case folder, lane, cpu, procs, top
            case claudePid = "claude_pid", rssMB = "rss_mb", gatedCPU = "gated_cpu", ungatedCPU = "ungated_cpu"
        }
        init(claudePid: Int, folder: String = "", lane: String = "", cpu: Double = 0, rssMB: Double = 0, procs: Int = 0,
             gatedCPU: Double = 0, ungatedCPU: Double? = nil, top: [Group] = []) {
            self.claudePid = claudePid; self.folder = folder; self.lane = lane; self.cpu = cpu; self.rssMB = rssMB
            self.procs = procs; self.gatedCPU = gatedCPU; self.ungatedCPU = ungatedCPU ?? max(0, cpu - gatedCPU); self.top = top
        }
        init(from d: Decoder) throws {
            let c = try d.container(keyedBy: CodingKeys.self)
            claudePid = try c.decode(Int.self, forKey: .claudePid)
            folder = (try? c.decodeIfPresent(String.self, forKey: .folder)) ?? ""
            lane = (try? c.decodeIfPresent(String.self, forKey: .lane)) ?? ""
            cpu = (try? c.decodeIfPresent(Double.self, forKey: .cpu)) ?? 0
            rssMB = (try? c.decodeIfPresent(Double.self, forKey: .rssMB)) ?? 0
            procs = (try? c.decodeIfPresent(Int.self, forKey: .procs)) ?? 0
            gatedCPU = (try? c.decodeIfPresent(Double.self, forKey: .gatedCPU)) ?? 0
            // absent → everything not inside an admitted job
            ungatedCPU = (try? c.decodeIfPresent(Double.self, forKey: .ungatedCPU)) ?? max(0, cpu - gatedCPU)
            top = ((try? c.decodeIfPresent([Lossy<Group>].self, forKey: .top)) ?? []).compactMap(\.value)
        }
    }

    /// A busy process no agent started (WindowServer, an app J runs).
    struct Other: Decodable, Equatable, Identifiable {
        var pid: Int
        var comm: String = ""
        var cpu: Double = 0
        var rssMB: Double = 0
        var id: Int { pid }

        enum CodingKeys: String, CodingKey { case pid, comm, cpu; case rssMB = "rss_mb" }
        init(from d: Decoder) throws {
            let c = try d.container(keyedBy: CodingKeys.self)
            pid = try c.decode(Int.self, forKey: .pid)
            comm = (try? c.decodeIfPresent(String.self, forKey: .comm)) ?? ""
            cpu = (try? c.decodeIfPresent(Double.self, forKey: .cpu)) ?? 0
            rssMB = (try? c.decodeIfPresent(Double.self, forKey: .rssMB)) ?? 0
        }
    }

    enum CodingKeys: String, CodingKey { case at, load, agents, other; case logicalCPUs = "logical_cpus" }

    init(agents: [Agent] = [], other: [Other] = []) { self.agents = agents; self.other = other }
    init(from d: Decoder) throws {
        let c = try d.container(keyedBy: CodingKeys.self)
        at = (try? c.decodeIfPresent(String.self, forKey: .at)) ?? ""
        logicalCPUs = (try? c.decodeIfPresent(Int.self, forKey: .logicalCPUs)) ?? 0
        load = (try? c.decodeIfPresent([Double].self, forKey: .load)) ?? []
        agents = try c.decode([Lossy<Agent>].self, forKey: .agents).compactMap(\.value)   // no agents key = not this document
        other = ((try? c.decodeIfPresent([Lossy<Other>].self, forKey: .other)) ?? []).compactMap(\.value)
    }

    static func decode(_ data: Data) throws -> ProcsSnapshot {
        try JSONDecoder().decode(ProcsSnapshot.self, from: data)
    }

    /// The Agents section's order: most CPU first (ties: lower pid first, so rows do not swap places).
    var sortedAgents: [Agent] {
        agents.sorted { $0.cpu != $1.cpu ? $0.cpu > $1.cpu : $0.claudePid < $1.claudePid }
    }

    var otherCPU: Double { other.reduce(0) { $0 + $1.cpu } }
}

/// One array element that may fail to decode: the bad one is dropped, the rest of the list stays.
struct Lossy<T: Decodable>: Decodable {
    let value: T?
    init(from d: Decoder) throws { value = try? T(from: d) }
}

/// The row texts, one place.
enum ProcText {
    /// CPU percent as cores: 380 → "3.8 cores".
    static func cores(_ pct: Double) -> String { String(format: "%.1f cores", max(0, pct) / 100) }
    /// "2.8 GB" from 2900 MB, "640 MB" under a gigabyte.
    static func memory(_ mb: Double) -> String {
        mb >= 1024 ? String(format: "%.1f GB", mb / 1024) : "\(Int(mb.rounded())) MB"
    }
    /// The last `parts` folders of a path: "~/goat-arc/…/10-dev/CPUsavior" → "10-dev/CPUsavior".
    static func tail(_ folder: String, parts: Int = 2) -> String {
        let bits = folder.split(separator: "/").map(String.init).filter { !$0.isEmpty && $0 != "…" && $0 != "~" }
        return bits.suffix(parts).joined(separator: "/")
    }
    static func processes(_ n: Int) -> String { n == 1 ? "1 process" : "\(n) processes" }
}

// MARK: - the hot rule (pure, tested)

/// An agent is HOT when its ungated CPU stays above its lane's cores × 100 for 30 s (plan §9).
/// Fed one snapshot at a time (every 3 s). A streak starts at the first reading over the line and survives only
/// while every reading is over; a gap longer than `maxGap` between readings (the CLI did not answer) starts it again,
/// so a stale reading never makes an agent hot.
struct HotTracker: Equatable {
    static let window: TimeInterval = 30
    static let maxGap: TimeInterval = 10

    struct Streak: Equatable {
        var since: Date
        var last: Date
    }

    private(set) var streaks: [Int: Streak] = [:]

    /// Over the line: ungated CPU above the lane's cores (in percent).
    static func over(ungatedCPU: Double, laneCores: Int) -> Bool { ungatedCPU > Double(max(laneCores, 1)) * 100 }

    /// One reading. `laneCores` answers for each agent's lane.
    mutating func step(_ agents: [ProcsSnapshot.Agent], laneCores: (String) -> Int, at now: Date) {
        var next: [Int: Streak] = [:]
        for a in agents where Self.over(ungatedCPU: a.ungatedCPU, laneCores: laneCores(a.lane)) {
            if let s = streaks[a.id], now.timeIntervalSince(s.last) <= Self.maxGap, now >= s.last {
                next[a.id] = Streak(since: s.since, last: now)
            } else {
                next[a.id] = Streak(since: now, last: now)
            }
        }
        streaks = next     // an agent under the line, or gone, loses its streak
    }

    func isHot(_ id: Int, at now: Date) -> Bool {
        guard let s = streaks[id], now.timeIntervalSince(s.last) <= Self.maxGap else { return false }
        return s.last.timeIntervalSince(s.since) >= Self.window
    }

    mutating func reset() { streaks = [:] }
}

/// What a hot agent's row says and offers. Pure, tested.
struct HotAdvice: Equatable {
    enum Action: Equatable {
        case gate                 // nothing would gate it: offer "Gate this"
        case escaped              // a rule would gate it, yet it runs outside the line
        case gatedHere            // J gated it from this app; these started before the rule
    }

    var comm: String
    var count: Int
    var cpu: Double
    var action: Action

    /// The group to name: the most CPU outside the line (cpu minus its gated part).
    static func pick(_ agent: ProcsSnapshot.Agent) -> ProcsSnapshot.Group? {
        agent.top.filter { $0.ungatedCPU > 0 }.max { a, b in
            a.ungatedCPU != b.ungatedCPU ? a.ungatedCPU < b.ungatedCPU : a.comm > b.comm
        }
    }

    static func make(_ agent: ProcsSnapshot.Agent, gatedHere: Set<String> = []) -> HotAdvice? {
        guard let g = pick(agent) else { return nil }
        let action: Action = g.gateRule == nil ? .gate : (gatedHere.contains(g.comm) ? .gatedHere : .escaped)
        return HotAdvice(comm: g.comm, count: g.count, cpu: g.ungatedCPU, action: action)
    }

    /// "80 Google Chrome, 7.4 cores, outside the line"
    var line: String {
        let cores = String(format: "%.1f", cpu / 100)
        return "\(count) \(comm), \(cores) cores, " + (action == .gate ? "outside the line" : "escaped the line")
    }

    /// The small line under it.
    var note: String {
        switch action {
        case .gate: return "Future runs wait; running ones keep going."
        case .escaped: return "Started before CPU Savior or via a wrapper."
        case .gatedHere: return "Gated. These started before the rule; new ones wait."
        }
    }
}

/// What "Gate this" runs and asks. Pure, tested.
struct GateRequest: Equatable, Identifiable {
    var comm: String
    var count: Int
    var cpu: Double
    var agentName: String
    var id: String { comm }

    init(agent: ProcsSnapshot.Agent, advice: HotAdvice) {
        comm = advice.comm; count = advice.count; cpu = advice.cpu; agentName = agent.name
    }

    /// The rule's label, kept in config.json beside it (what `rule ls` shows).
    var label: String { "CPU Savior: \(count) seen in \(agentName) at \(String(format: "%.1f", cpu / 100)) cores" }
    var command: GuardCommand { .ruleAdd(comm: comm, label: label) }

    var title: String { "Gate \(comm)?" }
    var body: String {
        let now = count == 1 ? "the one running now keeps going" : "the \(count) running now keep going"
        return "Future runs of \(comm) will wait in line for a CPU slot, like builds do. Nothing running is touched: \(now)."
    }
    var confirm: String { "Gate Future Runs" }
}
