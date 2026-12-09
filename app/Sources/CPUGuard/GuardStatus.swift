import Foundation

// THE CONTRACT: `cpu-guard status --json` (frozen in the plan §1 and the repo's docs/status-schema.json).
// The app is a view: it decodes this and never reads or writes ~/.cpu-guard/ itself.
// Decoding is lenient on purpose: a field the CLI adds later is ignored, a field it drops falls back to a default,
// so a newer CLI never blanks the popover. A body that is not this shape at all is a logged decode failure.

struct GuardStatus: Decodable, Equatable {
    var version: String = ""
    var host: String = ""
    var pool: Int = 0
    var coresInUse: Int = 0
    var load: [Double] = []
    var lanes: [Lane] = []
    var running: [RunningJob] = []
    var queue: [WaitingJob] = []
    // Added by §9 (plan: activity monitor + calculated pool; CLI 0.1.3). Optional: an older CLI does not send them.
    /// "auto" = the pool is the calculated one (`pool auto`), "set" = J set a number.
    var poolMode: String?
    /// What `pool auto` gives on this Mac, when the CLI sends it (the CLI computes it; the app only shows it: "Auto (N)").
    var poolCalculated: Int?
    /// The 1-minute load at which the head of the line waits (blocked_by "load").
    var loadLimit: Double?

    enum Priority: String, CaseIterable, Identifiable {
        case high, normal, low
        var id: String { rawValue }
        var title: String { rawValue.capitalized }
    }

    struct Lane: Decodable, Equatable, Identifiable {
        /// What the CLI gives a lane it has not seen a job from yet (plan §1: default 4).
        static let defaultCores = 4
        var name: String
        var cores: Int = 4
        var priority: String = "normal"
        var door: String = "open"
        var running: Int = 0
        var waiting: Int = 0
        var id: String { name }
        var doorOpen: Bool { door != "closed" }
        /// Nothing running and nothing waiting: the popover folds these into one "Idle (n)" row.
        var isIdle: Bool { running + waiting == 0 }

        enum CodingKeys: String, CodingKey { case name, cores, priority, door, running, waiting }
        init(name: String, cores: Int = Lane.defaultCores, priority: String = "normal", door: String = "open", running: Int = 0, waiting: Int = 0) {
            self.name = name; self.cores = cores; self.priority = priority; self.door = door; self.running = running; self.waiting = waiting
        }
        init(from d: Decoder) throws {
            let c = try d.container(keyedBy: CodingKeys.self)
            name = try c.decode(String.self, forKey: .name)
            cores = (try? c.decodeIfPresent(Int.self, forKey: .cores)) ?? Lane.defaultCores
            priority = (try? c.decodeIfPresent(String.self, forKey: .priority)) ?? "normal"
            door = (try? c.decodeIfPresent(String.self, forKey: .door)) ?? "open"
            running = (try? c.decodeIfPresent(Int.self, forKey: .running)) ?? 0
            waiting = (try? c.decodeIfPresent(Int.self, forKey: .waiting)) ?? 0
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
        var id: String { ticket }

        enum CodingKeys: String, CodingKey { case ticket, lane, who, label, cores, pids, since }
        init(from d: Decoder) throws {
            let c = try d.container(keyedBy: CodingKeys.self)
            ticket = try c.decode(String.self, forKey: .ticket)
            lane = (try? c.decodeIfPresent(String.self, forKey: .lane)) ?? ""
            who = (try? c.decodeIfPresent(String.self, forKey: .who)) ?? ""
            label = (try? c.decodeIfPresent(String.self, forKey: .label)) ?? ""
            cores = (try? c.decodeIfPresent(Int.self, forKey: .cores)) ?? 0
            pids = (try? c.decodeIfPresent([Int].self, forKey: .pids)) ?? []
            since = (try? c.decodeIfPresent(String.self, forKey: .since)) ?? ""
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
        var id: String { ticket }

        enum CodingKeys: String, CodingKey { case ticket, lane, who, label, position, since; case blockedBy = "blocked_by" }
        init(from d: Decoder) throws {
            let c = try d.container(keyedBy: CodingKeys.self)
            ticket = try c.decode(String.self, forKey: .ticket)
            lane = (try? c.decodeIfPresent(String.self, forKey: .lane)) ?? ""
            who = (try? c.decodeIfPresent(String.self, forKey: .who)) ?? ""
            label = (try? c.decodeIfPresent(String.self, forKey: .label)) ?? ""
            position = (try? c.decodeIfPresent(Int.self, forKey: .position)) ?? 0
            blockedBy = (try? c.decodeIfPresent(String.self, forKey: .blockedBy)) ?? ""
            since = (try? c.decodeIfPresent(String.self, forKey: .since)) ?? ""
        }

        /// Why it waits, in J's words.
        var why: String {
            switch blockedBy {
            case "lane busy": return "lane busy"
            case "cores": return "needs cores"
            case "door closed": return "door closed"
            case "load": return "load high"
            case "": return "in line"
            default: return blockedBy
            }
        }
    }

    enum CodingKeys: String, CodingKey {
        case version, host, pool, load, lanes, running, queue
        case coresInUse = "cores_in_use", poolMode = "pool_mode", poolCalculated = "pool_calculated", loadLimit = "load_limit"
    }

    init() {}
    init(from d: Decoder) throws {
        let c = try d.container(keyedBy: CodingKeys.self)
        version = (try? c.decodeIfPresent(String.self, forKey: .version)) ?? ""
        host = (try? c.decodeIfPresent(String.self, forKey: .host)) ?? ""
        pool = try c.decode(Int.self, forKey: .pool)            // no pool = not the status document
        coresInUse = (try? c.decodeIfPresent(Int.self, forKey: .coresInUse)) ?? 0
        load = (try? c.decodeIfPresent([Double].self, forKey: .load)) ?? []
        lanes = try c.decodeIfPresent([Lane].self, forKey: .lanes) ?? []
        running = try c.decodeIfPresent([RunningJob].self, forKey: .running) ?? []
        queue = try c.decodeIfPresent([WaitingJob].self, forKey: .queue) ?? []
        poolMode = (try? c.decodeIfPresent(String.self, forKey: .poolMode)) ?? nil
        poolCalculated = try? c.decodeIfPresent(Int.self, forKey: .poolCalculated)
        loadLimit = try? c.decodeIfPresent(Double.self, forKey: .loadLimit)
    }

    /// The pool follows the calculated value. nil = the CLI does not say (older than 0.1.3).
    var poolAuto: Bool? { poolMode.map { $0 == "auto" } }

    /// Why a job waits, as the line shows it. "load" carries the load and its limit: "load 12.4, limit 11".
    func reason(_ job: WaitingJob) -> String {
        guard job.blockedBy == "load" else { return job.why }
        let now = load.first.map { String(format: "%.1f", $0) } ?? "–"
        guard let lim = loadLimit else { return "load \(now)" }
        let limText = lim == lim.rounded() ? String(Int(lim)) : String(format: "%.1f", lim)
        return "load \(now), limit \(limText)"
    }

    /// The popover's split: a lane with any running or waiting job is active, the rest are idle. CLI order kept in both.
    static func split(_ lanes: [Lane]) -> (active: [Lane], idle: [Lane]) {
        (lanes.filter { !$0.isIdle }, lanes.filter(\.isIdle))
    }

    static func decode(_ data: Data) throws -> GuardStatus {
        try JSONDecoder().decode(GuardStatus.self, from: data)
    }

    var loadText: String {
        load.isEmpty ? "–" : load.prefix(3).map { String(format: "%.1f", $0) }.joined(separator: "  ")
    }
}

/// "since" (ISO-8601 with offset) → "4m 12s". Local time, never UTC (J's rule) — the duration does not care.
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

    static func text(seconds s: Int) -> String {
        if s < 60 { return "\(s)s" }
        if s < 3600 { return "\(s / 60)m \(s % 60)s" }
        if s < 86400 { return "\(s / 3600)h \((s % 3600) / 60)m" }
        return "\(s / 86400)d \((s % 86400) / 3600)h"
    }
}
