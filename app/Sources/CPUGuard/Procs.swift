import Foundation

// THE PROCESS VIEW'S CONTRACT: `cpu-guard procs --json` (plan §9; frozen by the CLI in docs/procs-schema.json +
// docs/procs-sample.json). One snapshot of every process, each linked to the nearest `claude` ancestor = one agent.
// The app is a view: it decodes this, keeps a short history for the hot rule, and never reads `ps` itself.
// Decoding follows the schema exactly: every required key must be there (a missing one is a logged decode failure,
// never a made-up default); keys the CLI adds later are ignored (the contract: keys may be added, never removed).
// On failure the CLI still exits 0 and prints {"error": "..."}: that is read first and reported as the CLI's message.

struct ProcsSnapshot: Decodable, Equatable {
    var at: String = ""
    var logicalCPUs: Int = 1
    var load: [Double] = []
    var agents: [Agent] = []
    var other: [Other] = []
    var classes: Classes?
    var systemTop: [Busy] = []
    var jAppsTop: [Busy] = []

    struct Classes: Decodable, Equatable {
        var inLine: Double = 0
        var agentsOutside: Double = 0
        var agentRuntime: Double = 0
        var jApps: Double = 0
        var system: Double = 0
        var other: Double = 0
        var idle: Double = 0

        enum CodingKeys: String, CodingKey {
            case system, other, idle
            case inLine = "in_line", agentsOutside = "agents_outside", agentRuntime = "agent_runtime", jApps = "j_apps"
        }
        init(inLine: Double = 0, agentsOutside: Double = 0, agentRuntime: Double = 0, jApps: Double = 0, system: Double = 0,
             other: Double = 0, idle: Double = 0) {
            self.inLine = inLine; self.agentsOutside = agentsOutside; self.agentRuntime = agentRuntime; self.jApps = jApps
            self.system = system; self.other = other; self.idle = idle
        }
        init(from d: Decoder) throws {
            let c = try d.container(keyedBy: CodingKeys.self)
            inLine = try c.decode(Double.self, forKey: .inLine)
            agentsOutside = try c.decode(Double.self, forKey: .agentsOutside)
            agentRuntime = try c.decode(Double.self, forKey: .agentRuntime)
            jApps = try c.decode(Double.self, forKey: .jApps)
            system = try c.decode(Double.self, forKey: .system)
            other = try c.decode(Double.self, forKey: .other)
            idle = try c.decode(Double.self, forKey: .idle)
        }
    }

    struct Busy: Decodable, Equatable, Identifiable {
        var pid: Int
        var comm: String
        var cores: Double
        var approx: Bool = false
        var id: Int { pid }

        init(pid: Int, comm: String, cores: Double, approx: Bool = false) { self.pid = pid; self.comm = comm; self.cores = cores; self.approx = approx }
    }

    struct Lowered: Decodable, Equatable, Identifiable {
        var pid: Int
        var comm: String
        var at: String
        var id: Int { pid }
    }

    /// One kind of process inside an agent, outside any admitted job: "80 × Google Chrome".
    struct Group: Decodable, Equatable {
        var pid: Int                   // the group's busiest process
        var comm: String
        var count: Int
        var cpu: Double                // percent, 100 = one core; all of it outside the line (top holds ungated groups only)
        var rssMB: Double
        var kind: String?              // the door's word for it: build, browser, custom, agent-runtime; nil = not one it gates
        var gateRule: String?          // builtin:<tool> or custom:<rule id>; nil = nothing would gate it

        /// Claude Code itself or its MCP servers / node helpers: shown, never offered for gating (the contract).
        var isAgentRuntime: Bool { kind == "agent-runtime" }

        enum CodingKeys: String, CodingKey { case pid, comm, count, cpu, kind; case rssMB = "rss_mb", gateRule = "gate_rule" }
        init(pid: Int = 0, comm: String, count: Int = 1, cpu: Double = 0, rssMB: Double = 0, kind: String? = nil, gateRule: String? = nil) {
            self.pid = pid; self.comm = comm; self.count = count; self.cpu = cpu; self.rssMB = rssMB; self.kind = kind; self.gateRule = gateRule
        }
        init(from d: Decoder) throws {
            let c = try d.container(keyedBy: CodingKeys.self)
            pid = try c.decode(Int.self, forKey: .pid)
            comm = try c.decode(String.self, forKey: .comm)
            count = try c.decode(Int.self, forKey: .count)
            cpu = try c.decode(Double.self, forKey: .cpu)
            rssMB = try c.decode(Double.self, forKey: .rssMB)
            kind = try c.decode(String?.self, forKey: .kind)            // required, may be null
            gateRule = try c.decode(String?.self, forKey: .gateRule)    // required, may be null
        }
    }

    /// One Claude session (its subagents run inside it) and everything under it.
    struct Agent: Decodable, Equatable, Identifiable {
        var claudePid: Int
        var folder: String = ""
        var lane: String = ""
        var cpu: Double = 0
        var rssMB: Double = 0
        var procs: Int = 1
        var gatedCPU: Double = 0
        var ungatedCPU: Double = 0
        var top: [Group] = []
        var session: String?
        var outsideCores: Double?
        var hotSince: String?
        var reniced: [Lowered] = []
        var id: Int { claudePid }

        /// The row's name: the lane, else the folder's last part, else the pid.
        var name: String {
            if !lane.isEmpty { return lane }
            let last = ProcText.tail(folder, parts: 1)
            return last.isEmpty ? "claude \(claudePid)" : last
        }

        enum CodingKeys: String, CodingKey {
            case folder, lane, cpu, procs, top, session, reniced
            case outsideCores = "outside_cores", hotSince = "hot_since"
            case claudePid = "claude_pid", rssMB = "rss_mb", gatedCPU = "gated_cpu", ungatedCPU = "ungated_cpu"
        }
        init(claudePid: Int, folder: String = "", lane: String = "", cpu: Double = 0, rssMB: Double = 0, procs: Int = 1,
             gatedCPU: Double = 0, ungatedCPU: Double = 0, top: [Group] = []) {
            self.claudePid = claudePid; self.folder = folder; self.lane = lane; self.cpu = cpu; self.rssMB = rssMB
            self.procs = procs; self.gatedCPU = gatedCPU; self.ungatedCPU = ungatedCPU; self.top = top
        }
        init(from d: Decoder) throws {
            let c = try d.container(keyedBy: CodingKeys.self)
            claudePid = try c.decode(Int.self, forKey: .claudePid)
            folder = try c.decode(String.self, forKey: .folder)
            lane = try c.decode(String.self, forKey: .lane)
            cpu = try c.decode(Double.self, forKey: .cpu)
            rssMB = try c.decode(Double.self, forKey: .rssMB)
            procs = try c.decode(Int.self, forKey: .procs)
            gatedCPU = try c.decode(Double.self, forKey: .gatedCPU)
            ungatedCPU = try c.decode(Double.self, forKey: .ungatedCPU)
            top = try c.decode([Group].self, forKey: .top)
            session = try c.decodeIfPresent(String.self, forKey: .session)
            outsideCores = try c.decodeIfPresent(Double.self, forKey: .outsideCores)
            hotSince = try c.decodeIfPresent(String.self, forKey: .hotSince)
            reniced = try c.decodeIfPresent([Lowered].self, forKey: .reniced) ?? []
        }
    }

    /// A busy process no agent started (WindowServer, an app J runs).
    struct Other: Decodable, Equatable, Identifiable {
        var pid: Int
        var comm: String
        var cpu: Double
        var rssMB: Double
        var id: Int { pid }

        enum CodingKeys: String, CodingKey { case pid, comm, cpu; case rssMB = "rss_mb" }
    }

    /// The CLI's own failure document, `{"error": "..."}`.
    struct Reported: Error, Equatable { let message: String }

    enum CodingKeys: String, CodingKey {
        case at, load, agents, other, classes
        case logicalCPUs = "logical_cpus", systemTop = "system_top", jAppsTop = "j_apps_top"
    }
    private enum ErrorKey: String, CodingKey { case error }

    init(agents: [Agent] = [], other: [Other] = []) { self.agents = agents; self.other = other }
    init(from d: Decoder) throws {
        if let message = try d.container(keyedBy: ErrorKey.self).decodeIfPresent(String.self, forKey: .error) {
            throw Reported(message: message)                 // the error key first: then no other key is promised
        }
        let c = try d.container(keyedBy: CodingKeys.self)
        at = try c.decode(String.self, forKey: .at)
        logicalCPUs = try c.decode(Int.self, forKey: .logicalCPUs)
        load = try c.decode([Double].self, forKey: .load)
        agents = try c.decode([Agent].self, forKey: .agents)
        other = try c.decode([Other].self, forKey: .other)
        classes = try c.decodeIfPresent(Classes.self, forKey: .classes)
        systemTop = try c.decodeIfPresent([Busy].self, forKey: .systemTop) ?? []
        jAppsTop = try c.decodeIfPresent([Busy].self, forKey: .jAppsTop) ?? []
    }

    static func decode(_ data: Data) throws -> ProcsSnapshot {
        try JSONDecoder().decode(ProcsSnapshot.self, from: data)
    }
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

    /// One reading. `laneCores` answers for each agent's lane; an agent whose lane has no known cores has no line, so it
    /// is never over it.
    mutating func step(_ agents: [ProcsSnapshot.Agent], laneCores: (String) -> Int?, at now: Date) {
        var next: [Int: Streak] = [:]
        for a in agents where laneCores(a.lane).map({ Self.over(ungatedCPU: a.ungatedCPU, laneCores: $0) }) ?? false {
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

    /// The group to name: the most CPU outside the line that may be gated. Every group in `top` is already outside
    /// the line; Claude Code's own processes (agent-runtime) are never named or offered (the contract).
    static func pick(_ agent: ProcsSnapshot.Agent) -> ProcsSnapshot.Group? {
        agent.top.filter { !$0.isAgentRuntime && $0.cpu > 0 }.max { a, b in
            a.cpu != b.cpu ? a.cpu < b.cpu : a.comm > b.comm
        }
    }

    static func make(_ agent: ProcsSnapshot.Agent, gatedHere: Set<String> = []) -> HotAdvice? {
        guard let g = pick(agent) else { return nil }
        let action: Action = g.gateRule == nil ? .gate : (gatedHere.contains(g.comm) ? .gatedHere : .escaped)
        return HotAdvice(comm: g.comm, count: g.count, cpu: g.cpu, action: action)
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
