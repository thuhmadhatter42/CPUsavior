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
    var memTotalGB: Double?
    var memAvailGB: Double?
    var memReserveGB: Double?
    var memFreeGB: Double?
    var backfill: String?
    var headEta: String?
    var backfillDelay: BackfillDelay?
    var renice: String?
    var renicedToday: Int?
    var peers: [Peer] = []
    var cleanupPending: Int?
    var cleanupAged: [Aged] = []
    var cleanupCorrupt: [String] = []
    var keepersLost: Int?
    var slotLeaks: Int?
    var link: Link?
    var outsideLine: OutsideLine?

    struct OutsideLine: Decodable, Equatable {
        struct Program: Decodable, Equatable {
            var name: String
            var cores: Double
        }

        var cores: Double
        var top: [Program]
    }

    struct Aged: Decodable, Equatable {
        var peer: String
        var tmp: String
        var ageH: Double
        var note: String

        enum CodingKeys: String, CodingKey { case peer, tmp, note; case ageH = "age_h" }
    }

    struct Link: Decodable, Equatable {
        var enabled: Bool?
        var defaultOn: Bool?
        var capPct: Int?
        static let capMax = 75
        static let capRange = 1...capMax

        enum CodingKeys: String, CodingKey { case enabled; case defaultOn = "default", capPct = "cap_pct" }
        init(enabled: Bool? = nil, defaultOn: Bool? = nil, capPct: Int? = nil) {
            self.enabled = enabled; self.defaultOn = defaultOn; self.capPct = capPct
        }
        init(from d: Decoder) throws {
            let c = try d.container(keyedBy: CodingKeys.self)
            enabled = try c.decodeIfPresent(Bool.self, forKey: .enabled)
            defaultOn = try c.decodeIfPresent(Bool.self, forKey: .defaultOn)
            capPct = try c.decodeIfPresent(Int.self, forKey: .capPct)
        }
    }

    struct BackfillDelay: Decodable, Equatable {
        var head: String
        var seconds: Double
    }

    struct Peer: Decodable, Equatable, Identifiable {
        var name: String
        var host: String = ""
        var reachable: Bool = false
        var arch: String = ""
        var os: String = ""
        var swift: String = ""
        var version: String = ""
        var pool: Int = 0
        var coresFree: Double = 0
        var memFreeGB: Double = 0
        var running: Int = 0
        var waiting: Int = 0
        var checkedAt: String = ""
        var unusable: String?
        var capCores: Double?
        var usedCores: Double?
        var id: String { name }

        enum CodingKeys: String, CodingKey {
            case name, host, reachable, arch, os, swift, version, pool, running, waiting, unusable
            case coresFree = "cores_free", memFreeGB = "mem_free_gb", checkedAt = "checked_at"
            case capCores = "cap_cores", usedCores = "used_cores"
        }
        init(name: String, host: String = "", reachable: Bool = true, arch: String = "", os: String = "", swift: String = "",
             version: String = "", pool: Int = 0, coresFree: Double = 0, memFreeGB: Double = 0, running: Int = 0, waiting: Int = 0,
             checkedAt: String = "", unusable: String? = nil) {
            self.name = name; self.host = host; self.reachable = reachable; self.arch = arch; self.os = os; self.swift = swift
            self.version = version; self.pool = pool; self.coresFree = coresFree; self.memFreeGB = memFreeGB
            self.running = running; self.waiting = waiting; self.checkedAt = checkedAt; self.unusable = unusable
        }
        init(from d: Decoder) throws {
            let c = try d.container(keyedBy: CodingKeys.self)
            name = try c.decode(String.self, forKey: .name)
            host = try c.decode(String.self, forKey: .host)
            reachable = try c.decode(Bool.self, forKey: .reachable)
            arch = try c.decodeIfPresent(String.self, forKey: .arch) ?? ""
            os = try c.decodeIfPresent(String.self, forKey: .os) ?? ""
            swift = try c.decodeIfPresent(String.self, forKey: .swift) ?? ""
            version = try c.decodeIfPresent(String.self, forKey: .version) ?? ""
            pool = try c.decodeIfPresent(Int.self, forKey: .pool) ?? 0
            coresFree = try c.decodeIfPresent(Double.self, forKey: .coresFree) ?? 0
            memFreeGB = try c.decodeIfPresent(Double.self, forKey: .memFreeGB) ?? 0
            running = try c.decodeIfPresent(Int.self, forKey: .running) ?? 0
            waiting = try c.decodeIfPresent(Int.self, forKey: .waiting) ?? 0
            checkedAt = try c.decodeIfPresent(String.self, forKey: .checkedAt) ?? ""
            unusable = try c.decodeIfPresent(String.self, forKey: .unusable)
            capCores = try c.decodeIfPresent(Double.self, forKey: .capCores)
            usedCores = try c.decodeIfPresent(Double.self, forKey: .usedCores)
        }

        var usable: Bool { reachable && unusable == nil }
    }

    struct Remote: Decodable, Equatable {
        var peer: String
        var cores: Int = 0
        var phase: String
        var transferS: Double?
        var runS: Double?

        enum CodingKeys: String, CodingKey { case peer, cores, phase; case transferS = "transfer_s", runS = "run_s" }
        init(peer: String, cores: Int = 0, phase: String, transferS: Double? = nil, runS: Double? = nil) {
            self.peer = peer; self.cores = cores; self.phase = phase; self.transferS = transferS; self.runS = runS
        }
        init(from d: Decoder) throws {
            let c = try d.container(keyedBy: CodingKeys.self)
            peer = try c.decode(String.self, forKey: .peer)
            cores = try c.decodeIfPresent(Int.self, forKey: .cores) ?? 0
            phase = try c.decode(String.self, forKey: .phase)
            transferS = try c.decodeIfPresent(Double.self, forKey: .transferS)
            runS = try c.decodeIfPresent(Double.self, forKey: .runS)
        }
    }

    enum SofiaChoice: String, CaseIterable, Identifiable {
        case auto, yes, no
        var id: String { rawValue }
        var title: String { rawValue.capitalized }
    }

    enum BackfillMode: String, CaseIterable, Identifiable {
        case off, safe, easy
        var id: String { rawValue }
        var title: String { rawValue.capitalized }
        var risk: String {
            switch self {
            case .off: return "The line goes strictly in order. Nothing starts beside it."
            case .safe: return "A small job starts beside the line only if the first job still fits on time."
            case .easy: return "Also lets a job start that past runs say will end in time. A long one can delay the first."
            }
        }
    }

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
        var memGB: Double?
        var offload: String?
        var sofia: String?
        var id: String { name }
        var doorOpen: Bool { door != "closed" }

        enum CodingKeys: String, CodingKey { case name, cores, priority, door, running, waiting, offload, sofia; case memGB = "mem_gb" }
        init(name: String, cores: Int, priority: String = "normal", door: String = "open", running: Int = 0, waiting: Int = 0,
             memGB: Double? = nil, offload: String? = nil, sofia: String? = nil) {
            self.name = name; self.cores = cores; self.priority = priority; self.door = door; self.running = running; self.waiting = waiting
            self.memGB = memGB; self.offload = offload; self.sofia = sofia
        }
        init(from d: Decoder) throws {
            let c = try d.container(keyedBy: CodingKeys.self)
            name = try c.decode(String.self, forKey: .name)
            cores = try c.decode(Int.self, forKey: .cores)
            priority = try c.decode(String.self, forKey: .priority)
            door = try c.decode(String.self, forKey: .door)
            running = try c.decode(Int.self, forKey: .running)
            waiting = try c.decode(Int.self, forKey: .waiting)
            memGB = try c.decodeIfPresent(Double.self, forKey: .memGB)
            offload = try c.decodeIfPresent(String.self, forKey: .offload)
            sofia = try c.decodeIfPresent(String.self, forKey: .sofia)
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
        var kind: String?
        var memNeedGB: Double?
        var memSource: String?
        var memNowGB: Double?
        var memPeakGB: Double?
        var memBookedGB: Double?
        var how: String?
        var keeper: String?
        var keeperWhy: String?
        var host: String?
        var remote: Remote?
        var estEnd: String?
        var jobserver: Bool?
        var coresChanged: Bool?
        var idleSince: Date?
        var id: String { ticket }

        enum CodingKeys: String, CodingKey {
            case ticket, lane, who, label, cores, pids, since, starting, kind, how, keeper, host, remote, jobserver
            case coresUsed = "cores_used", memNeedGB = "mem_need_gb", memSource = "mem_source", memNowGB = "mem_now_gb"
            case memPeakGB = "mem_peak_gb", memBookedGB = "mem_booked_gb", keeperWhy = "keeper_why", estEnd = "est_end", coresChanged = "cores_changed", idleSince = "idle_since"
        }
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
            kind = try c.decodeIfPresent(String.self, forKey: .kind)
            memNeedGB = try c.decodeIfPresent(Double.self, forKey: .memNeedGB)
            memSource = try c.decodeIfPresent(String.self, forKey: .memSource)
            memNowGB = try c.decodeIfPresent(Double.self, forKey: .memNowGB)
            memPeakGB = try c.decodeIfPresent(Double.self, forKey: .memPeakGB)
            memBookedGB = try c.decodeIfPresent(Double.self, forKey: .memBookedGB)
            how = try c.decodeIfPresent(String.self, forKey: .how)
            keeper = try c.decodeIfPresent(String.self, forKey: .keeper)
            keeperWhy = try c.decodeIfPresent(String.self, forKey: .keeperWhy)
            host = try c.decodeIfPresent(String.self, forKey: .host)
            remote = try c.decodeIfPresent(Remote.self, forKey: .remote)
            estEnd = try c.decodeIfPresent(String.self, forKey: .estEnd)
            jobserver = try c.decodeIfPresent(Bool.self, forKey: .jobserver)
            coresChanged = try c.decodeIfPresent(Bool.self, forKey: .coresChanged)
            idleSince = RowDrops.extra(d, "the idle time of \(ticket)") { () throws -> Date? in
                guard let text = try c.decodeIfPresent(String.self, forKey: .idleSince) else { return nil }
                guard let date = Elapsed.date(text) else {
                    throw DecodingError.dataCorruptedError(forKey: .idleSince, in: c, debugDescription: "not a time: \(text)")
                }
                guard let age = Shown.signedSeconds(Date().timeIntervalSince(date)), age >= -60 else {
                    throw DecodingError.dataCorruptedError(forKey: .idleSince, in: c, debugDescription: "too far from now: \(text)")
                }
                return date
            } ?? nil
        }

        var useText: String? {
            coresUsed.map { "\(Shown.cores($0)) of \(cores) cores" }
        }

        var useWords: String? {
            coresUsed.map { "Using \(Shown.cores($0)) of the \(cores) cores it booked" + (starting == true ? ", still starting (counted in full for its first 30 seconds)" : "") + "." }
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
        var kind: String?
        var memNeedsGB: Double?
        var offload: String?
        var id: String { ticket }

        enum CodingKeys: String, CodingKey {
            case ticket, lane, who, label, position, since, reason, behind, needs, kind, offload
            case blockedBy = "blocked_by", memNeedsGB = "mem_needs_gb"
        }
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
            kind = try c.decodeIfPresent(String.self, forKey: .kind)
            memNeedsGB = try c.decodeIfPresent(Double.self, forKey: .memNeedsGB)
            offload = try c.decodeIfPresent(String.self, forKey: .offload)
        }

        var why: String {
            switch blockedBy {
            case "lane busy": return "lane busy"
            case "cores": return "needs cores"
            case "door closed": return "door closed"
            case "load": return "load high"
            case "memory": return "memory pressure"
            case "ram": return "needs RAM"
            case "ceiling": return "ceiling reached"
            case "ready": return "going in"
            case "disk": return "disk busy"
            case "disk job": return "waits for a disk job"
            default: return blockedBy
            }
        }
    }

    enum CodingKeys: String, CodingKey {
        case version, host, pool, load, lanes, running, queue
        case coresInUse = "cores_in_use", poolMode = "pool_mode", poolCalculated = "pool_calculated", loadLimit = "load_limit"
        case defaultCores = "default_cores", coresBusy = "cores_busy", cpu
        case memTotalGB = "mem_total_gb", memAvailGB = "mem_avail_gb", memReserveGB = "mem_reserve_gb", memFreeGB = "mem_free_gb"
        case backfill, peers, renice, link
        case headEta = "head_eta", backfillDelay = "backfill_delay", renicedToday = "reniced_today", cleanupPending = "cleanup_pending"
        case cleanupAged = "cleanup_aged", cleanupCorrupt = "cleanup_corrupt"
        case keepersLost = "keepers_lost", slotLeaks = "slot_leaks", outsideLine = "outside_line"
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
        lanes = try RowDrops.rows(d, c, .lanes, "the lanes", idKey: "name", missing: "name")
        running = try RowDrops.rows(d, c, .running, "the running jobs", idKey: "ticket", missing: "ticket")
        queue = try RowDrops.rows(d, c, .queue, "the waiting jobs", idKey: "ticket", missing: "ticket")
        poolMode = try c.decodeIfPresent(String.self, forKey: .poolMode)
        poolCalculated = try c.decodeIfPresent(Int.self, forKey: .poolCalculated)
        loadLimit = try c.decodeIfPresent(Double.self, forKey: .loadLimit)
        defaultCores = try c.decodeIfPresent(Int.self, forKey: .defaultCores)
        coresBusy = try c.decodeIfPresent(Double.self, forKey: .coresBusy)
        memTotalGB = try c.decodeIfPresent(Double.self, forKey: .memTotalGB)
        memAvailGB = try c.decodeIfPresent(Double.self, forKey: .memAvailGB)
        memReserveGB = try c.decodeIfPresent(Double.self, forKey: .memReserveGB)
        memFreeGB = try c.decodeIfPresent(Double.self, forKey: .memFreeGB)
        backfill = try c.decodeIfPresent(String.self, forKey: .backfill)
        headEta = try c.decodeIfPresent(String.self, forKey: .headEta)
        backfillDelay = try c.decodeIfPresent(BackfillDelay.self, forKey: .backfillDelay)
        renice = try c.decodeIfPresent(String.self, forKey: .renice)
        renicedToday = try c.decodeIfPresent(Int.self, forKey: .renicedToday)
        peers = try RowDrops.rows(d, c, .peers, "the peers", idKey: "name", missing: "name", required: false)
        cleanupPending = try c.decodeIfPresent(Int.self, forKey: .cleanupPending)
        cleanupAged = RowDrops.extra(d, "the kept folders") {
            try RowDrops.rows(d, c, .cleanupAged, "the kept folders", idKey: "tmp", missing: "tmp", required: false)
        } ?? []
        cleanupCorrupt = RowDrops.extra(d, "the unreadable cleanup lists") {
            try c.decodeIfPresent([String].self, forKey: .cleanupCorrupt)
        }.flatMap { $0 } ?? []
        keepersLost = try c.decodeIfPresent(Int.self, forKey: .keepersLost)
        slotLeaks = try c.decodeIfPresent(Int.self, forKey: .slotLeaks)
        link = try c.decodeIfPresent(Link.self, forKey: .link)
        outsideLine = RowDrops.extra(d, "the programs outside the line") {
            try c.decodeIfPresent(OutsideLine.self, forKey: .outsideLine)
        }.flatMap { $0 }
        if c.contains(.cpu), (try? c.decodeNil(forKey: .cpu)) == false {
            cpuIdle = try c.nestedContainer(keyedBy: CPUKeys.self, forKey: .cpu).decodeIfPresent(Double.self, forKey: .idle)
        }
    }

    var guardedUse: Double? {
        if running.contains(where: { $0.coresUsed != nil }) { return running.reduce(0) { $0 + ($1.coresUsed ?? Double($1.cores)) } }
        return coresBusy != nil && running.isEmpty ? 0 : nil
    }
    var use: Double { guardedUse ?? Double(coresInUse) }
    func litCores(pool: Int) -> Int? {
        guard let u = Shown.valid(use, .cores), Shown.valid(Double(pool), .cores) != nil else { return nil }
        let n = Int(u.rounded())
        return u > Double(pool) ? max(n, pool + 1) : min(n, pool)
    }
    func spokenUse(pool: Int) -> String {
        (guardedUse.map { Shown.cores($0) } ?? Shown.count(coresInUse)) + " of \(Shown.count(pool)) cores"
    }
    func inUseText(pool: Int) -> String { (guardedUse.map { Shown.cores($0) } ?? Shown.count(coresInUse)) + "/\(Shown.count(pool))" }

    func cores(forLane lane: String) -> Int? { lanes.first { $0.name == lane }?.cores ?? defaultCores }

    var poolAuto: Bool? { poolMode.map { $0 == "auto" } }

    func reason(_ job: WaitingJob) -> String {
        if let r = job.reason, !r.isEmpty { return r }
        guard job.blockedBy == "load" else { return job.why }
        let now = cpuIdle.map { "CPU \(Shown.percentPoints(100 - $0)) busy" } ?? "CPU busy"
        guard let lim = loadLimit, Shown.valid(lim, .share) != nil else { return now }
        let limText = Shown.plain(lim, .share)
        return "\(now), waits at \(limText)%"
    }

    static func decode(_ data: Data, log: AppLog? = nil, drops: RowDrops? = nil) throws -> GuardStatus {
        try JSONDecoder().decodingRows(log: log, drops: drops).decode(GuardStatus.self, from: data)
    }

    var loadText: String {
        load.isEmpty ? "–" : load.prefix(3).map { Shown.load($0) }.joined(separator: "  ")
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
        guard let d = date(iso), let s = Shown.signedSeconds(now.timeIntervalSince(d)), s >= 0 else { return Shown.mark }
        return text(seconds: s)
    }

    static func short(since iso: String, now: Date = Date()) -> String {
        guard let d = date(iso), let s = Shown.signedSeconds(now.timeIntervalSince(d)), s >= 0 else { return Shown.mark }
        return short(seconds: s)
    }

    static func short(seconds s: Int) -> String {
        guard s >= 0, Double(s) <= Shown.Kind.seconds.ceiling else { return Shown.mark }
        if s < 60 { return "\(s)s" }
        if s < 3600 { return "\(s / 60)m" }
        if s < 86400 { return "\(s / 3600)h" }
        return "\(s / 86400)d"
    }

    static func text(seconds s: Int) -> String {
        guard s >= 0, Double(s) <= Shown.Kind.seconds.ceiling else { return Shown.mark }
        if s < 60 { return "\(s)s" }
        if s < 3600 { return "\(s / 60)m \(s % 60)s" }
        if s < 86400 { return "\(s / 3600)h \((s % 3600) / 60)m" }
        return "\(s / 86400)d \((s % 86400) / 3600)h"
    }
}
