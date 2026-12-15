import Foundation


struct GuardStatus: Decodable, Equatable {
    var version: String = ""
    var host: String = ""
    var pool: Int = 0
    var coresInUse: Int = 0
    var coresBusy: Double?
    var cpuIdle: Double?
    var load: [Double] = []
    var lanes: [Lane] = []
    var running: [RunningJob] = []
    var queue: [WaitingJob] = []
    var poolMode: String?
    var poolCalculated: Int?
    var loadLimit: Double?
    var defaultCores: Int?

    enum Priority: String, CaseIterable, Identifiable {
        case high, normal, low
        var id: String { rawValue }
        var title: String { rawValue.capitalized }
    }

    struct Lane: Decodable, Equatable, Identifiable {
        var name: String
        var cores: Int
        var priority: String = "normal"
        var door: String = "open"
        var running: Int = 0
        var waiting: Int = 0
        var id: String { name }
        var doorOpen: Bool { door != "closed" }

        enum CodingKeys: String, CodingKey { case name, cores, priority, door, running, waiting }
        init(name: String, cores: Int, priority: String = "normal", door: String = "open", running: Int = 0, waiting: Int = 0) {
            self.name = name; self.cores = cores; self.priority = priority; self.door = door; self.running = running; self.waiting = waiting
        }
        init(from d: Decoder) throws {
            let c = try d.container(keyedBy: CodingKeys.self)
            name = try c.decode(String.self, forKey: .name)
            cores = try c.decode(Int.self, forKey: .cores)
            priority = try c.decode(String.self, forKey: .priority)
            door = try c.decode(String.self, forKey: .door)
            running = try c.decode(Int.self, forKey: .running)
            waiting = try c.decode(Int.self, forKey: .waiting)
        }
    }

    struct RunningJob: Decodable, Equatable, Identifiable {
        var ticket: String
        var lane: String = ""
        var who: String = ""
        var label: String = ""
        var cores: Int = 0
        var pids: [Int] = []
        var since: String = ""
        var coresUsed: Double?
        var starting: Bool?
        var id: String { ticket }

        enum CodingKeys: String, CodingKey { case ticket, lane, who, label, cores, pids, since, starting; case coresUsed = "cores_used" }
        init(from d: Decoder) throws {
            let c = try d.container(keyedBy: CodingKeys.self)
            ticket = try c.decode(String.self, forKey: .ticket)
            lane = try c.decode(String.self, forKey: .lane)
            who = try c.decode(String.self, forKey: .who)
            label = try c.decode(String.self, forKey: .label)
            cores = try c.decode(Int.self, forKey: .cores)
            pids = try c.decode([Int].self, forKey: .pids)
            since = try c.decode(String.self, forKey: .since)
            coresUsed = try c.decodeIfPresent(Double.self, forKey: .coresUsed)
            starting = try c.decodeIfPresent(Bool.self, forKey: .starting)
        }

        var useText: String? {
            coresUsed.map { String(format: "%.1f of %d cores", $0, cores) }
        }

        var useWords: String? {
            coresUsed.map { String(format: "Using %.1f of the %d cores it booked", $0, cores) + (starting == true ? ", still starting (counted in full for its first 30 seconds)" : "") + "." }
        }
    }

    struct WaitingJob: Decodable, Equatable, Identifiable {
        var ticket: String
        var lane: String = ""
        var who: String = ""
        var label: String = ""
        var position: Int = 0
        var blockedBy: String = ""
        var since: String = ""
        var reason: String?
        var behind: String?
        var needs: Int?
        var id: String { ticket }

        enum CodingKeys: String, CodingKey { case ticket, lane, who, label, position, since, reason, behind, needs; case blockedBy = "blocked_by" }
        init(from d: Decoder) throws {
            let c = try d.container(keyedBy: CodingKeys.self)
            ticket = try c.decode(String.self, forKey: .ticket)
            lane = try c.decode(String.self, forKey: .lane)
            who = try c.decode(String.self, forKey: .who)
            label = try c.decode(String.self, forKey: .label)
            position = try c.decode(Int.self, forKey: .position)
            blockedBy = try c.decode(String.self, forKey: .blockedBy)
            since = try c.decode(String.self, forKey: .since)
            reason = try c.decodeIfPresent(String.self, forKey: .reason)
            behind = try c.decodeIfPresent(String.self, forKey: .behind)
            needs = try c.decodeIfPresent(Int.self, forKey: .needs)
        }

        var why: String {
            switch blockedBy {
            case "lane busy": return "lane busy"
            case "cores": return "needs cores"
            case "door closed": return "door closed"
            case "load": return "load high"
            case "memory": return "memory pressure"
            case "ready": return "going in"
            default: return blockedBy
            }
        }
    }

    enum CodingKeys: String, CodingKey {
        case version, host, pool, load, lanes, running, queue
        case coresInUse = "cores_in_use", poolMode = "pool_mode", poolCalculated = "pool_calculated", loadLimit = "load_limit"
        case defaultCores = "default_cores", coresBusy = "cores_busy", cpu
    }

    private enum CPUKeys: String, CodingKey { case idle }

    init() {}
    init(from d: Decoder) throws {
        let c = try d.container(keyedBy: CodingKeys.self)
        version = try c.decode(String.self, forKey: .version)
        host = try c.decode(String.self, forKey: .host)
        pool = try c.decode(Int.self, forKey: .pool)
        coresInUse = try c.decode(Int.self, forKey: .coresInUse)
        load = try c.decode([Double].self, forKey: .load)
        lanes = try c.decode([Lane].self, forKey: .lanes)
        running = try c.decode([RunningJob].self, forKey: .running)
        queue = try c.decode([WaitingJob].self, forKey: .queue)
        poolMode = try c.decodeIfPresent(String.self, forKey: .poolMode)
        poolCalculated = try c.decodeIfPresent(Int.self, forKey: .poolCalculated)
        loadLimit = try c.decodeIfPresent(Double.self, forKey: .loadLimit)
        defaultCores = try c.decodeIfPresent(Int.self, forKey: .defaultCores)
        coresBusy = try c.decodeIfPresent(Double.self, forKey: .coresBusy)
        if c.contains(.cpu), (try? c.decodeNil(forKey: .cpu)) == false {
            cpuIdle = try c.nestedContainer(keyedBy: CPUKeys.self, forKey: .cpu).decodeIfPresent(Double.self, forKey: .idle)
        }
    }

    var guardedUse: Double? {
        let used = running.compactMap(\.coresUsed)
        if !used.isEmpty { return used.reduce(0, +) }
        return coresBusy != nil && running.isEmpty ? 0 : nil
    }
    var use: Double { guardedUse ?? Double(coresInUse) }
    func litCores(pool: Int) -> Int {
        let n = Int(use.rounded())
        return use > Double(pool) ? max(n, pool + 1) : min(n, pool)
    }
    func inUseText(pool: Int) -> String { (guardedUse.map { String(format: "%.1f", $0) } ?? String(coresInUse)) + "/\(pool)" }

    func cores(forLane lane: String) -> Int? { lanes.first { $0.name == lane }?.cores ?? defaultCores }

    var poolAuto: Bool? { poolMode.map { $0 == "auto" } }

    func reason(_ job: WaitingJob) -> String {
        if let r = job.reason, !r.isEmpty { return r }
        guard job.blockedBy == "load" else { return job.why }
        let now = cpuIdle.map { String(format: "CPU %.0f%% busy", max(0, 100 - $0)) } ?? "CPU busy"
        guard let lim = loadLimit else { return now }
        let limText = lim == lim.rounded() ? String(Int(lim)) : String(format: "%.1f", lim)
        return "\(now), waits at \(limText)%"
    }

    static func decode(_ data: Data) throws -> GuardStatus {
        try JSONDecoder().decode(GuardStatus.self, from: data)
    }

    var loadText: String {
        load.isEmpty ? "–" : load.prefix(3).map { String(format: "%.1f", $0) }.joined(separator: "  ")
    }
}

enum Elapsed {
    static func date(_ iso: String) -> Date? {
        let f = ISO8601DateFormatter()
        f.formatOptions = [.withInternetDateTime]
        if let d = f.date(from: iso) { return d }
        f.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        return f.date(from: iso)
    }

    static func text(since iso: String, now: Date = Date()) -> String {
        guard let d = date(iso) else { return "–" }
        return text(seconds: max(0, Int(now.timeIntervalSince(d))))
    }

    static func short(since iso: String, now: Date = Date()) -> String {
        guard let d = date(iso) else { return "–" }
        return short(seconds: max(0, Int(now.timeIntervalSince(d))))
    }

    static func short(seconds s: Int) -> String {
        if s < 60 { return "\(s)s" }
        if s < 3600 { return "\(s / 60)m" }
        if s < 86400 { return "\(s / 3600)h" }
        return "\(s / 86400)d"
    }

    static func text(seconds s: Int) -> String {
        if s < 60 { return "\(s)s" }
        if s < 3600 { return "\(s / 60)m \(s % 60)s" }
        if s < 86400 { return "\(s / 3600)h \((s % 3600) / 60)m" }
        return "\(s / 86400)d \((s % 86400) / 3600)h"
    }
}
