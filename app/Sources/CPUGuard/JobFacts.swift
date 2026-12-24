import Foundation

struct JobRam: Equatable {
    var free: Double
    var total: Double
    var reserve: Double?

    init?(_ s: GuardStatus?) {
        guard let s, let free = s.memFreeGB, let total = s.memTotalGB, Shown.valid(free, .gb) != nil, Shown.valid(total, .gb) != nil, total > 0 else { return nil }
        self.free = free; self.total = total; self.reserve = s.memReserveGB.flatMap { Shown.valid($0, .gb) }
    }

    var fill: Double? { Shown.fraction(1 - free / total) }
    var value: String { Shown.gb(free, unit: false) }
    var sub: String { "of " + Shown.gb(total) }
    var spoken: String {
        "\(Shown.gb(free)) free for jobs of \(Shown.gb(total))" + (reserve.map { ", \(Shown.gb($0)) kept for you" } ?? "")
    }
}

struct MacChip: Equatable {
    var name: String
    var arch: String
    var remote: Bool

    var text: String { arch.isEmpty ? name : "\(name) \(arch)" }
}

enum MacNames {
    static var localArch: String {
        var u = utsname()
        uname(&u)
        return withUnsafePointer(to: &u.machine) { $0.withMemoryRebound(to: CChar.self, capacity: Int(_SYS_NAMELEN)) { String(cString: $0) } }
    }

    static func local(host: String) -> String {
        let h = host.lowercased()
        if h.contains("macbook-pro") { return "MBP" }
        if h.contains("macbook-air") { return "MBA" }
        if h.contains("mac-mini") { return "Mini" }
        if h.contains("studio") { return "Studio" }
        let first = h.split(separator: "-").first.map(String.init) ?? h
        return first.isEmpty ? "This Mac" : first.prefix(1).uppercased() + first.dropFirst()
    }

    static func peer(_ name: String) -> String { name.prefix(1).uppercased() + name.dropFirst() }
}

enum JobText {
    static func size(_ job: GuardStatus.RunningJob, withCores: Bool = true) -> String? {
        guard let g = job.memNeedGB, Shown.valid(g, .gb) != nil else { return nil }
        let ram = (job.memSource == "default" ? "~" : "") + Shown.gb(g)
        return withCores ? "\(Shown.count(job.remote?.cores ?? job.cores)) cores · \(ram)" : ram
    }

    static func useLine(_ job: GuardStatus.RunningJob, withRam: Bool) -> String? {
        let ram = withRam ? size(job, withCores: false) : nil
        if let r = job.remote { return "\(Shown.count(r.cores)) cores" + (ram.map { " · " + $0 } ?? "") }
        guard let use = job.useText else { return ram }
        return use + (ram.map { " · " + $0 } ?? "")
    }

    static func useWords(_ job: GuardStatus.RunningJob, withRam: Bool) -> String {
        [job.remote == nil ? job.useWords : nil, withRam ? sizeWords(job) : nil].compactMap { $0 }.joined(separator: " ")
    }

    static func remoteChip(_ r: GuardStatus.Remote) -> String {
        let who = MacNames.peer(r.peer)
        switch r.phase {
        case "copying": return "\(who) · copying"
        case "running": return "\(who) · running"
        case "returning": return "\(who) · copying back"
        case "cleaning": return "\(who) · cleaning"
        case "lost": return "\(who) · lost"
        default: return "\(who) · \(r.phase)"
        }
    }

    static func isGuess(_ job: GuardStatus.RunningJob) -> Bool { job.memSource == "default" }

    static func sourceWords(_ source: String?) -> String {
        switch source {
        case "asked": return "the job asked for it"
        case "lane": return "the lane's setting"
        case "learned": return "learned from its past runs"
        case "default": return "a guess of 2 GB a core"
        default: return "source unknown"
        }
    }

    static func sizeWords(_ job: GuardStatus.RunningJob) -> String? {
        guard let g = job.memNeedGB, Shown.valid(g, .gb) != nil else { return nil }
        let booked = job.memBookedGB.flatMap { Shown.valid($0, .gb) } ?? g
        let held = Shown.gb(g) == Shown.gb(booked) ? "" : " \(Shown.gb(g)) held for it now."
        var s = "Booked \(Shown.count(job.cores)) cores and \(Shown.gb(booked)) of RAM, \(sourceWords(job.memSource)).\(held)"
        if let now = job.memNowGB, Shown.valid(now, .gb) != nil { s += " Holding \(Shown.gb(now)) now" + (job.memPeakGB.flatMap { Shown.valid($0, .gb) != nil ? ", peak \(Shown.gb($0))" : nil } ?? "") + "." }
        return s
    }

    private static func secondsAway(_ iso: String?, now: Date) -> Int? {
        guard let iso, let d = Elapsed.date(iso) else { return nil }
        return Shown.signedSeconds(d.timeIntervalSince(now))
    }

    static func startsIn(_ iso: String?, now: Date) -> String? {
        guard let s = secondsAway(iso, now: now) else { return nil }
        return s < 30 ? "starts soon" : "starts ~" + Elapsed.short(seconds: s)
    }

    static func endsIn(_ job: GuardStatus.RunningJob, now: Date) -> String? {
        guard let s = secondsAway(job.estEnd, now: now) else { return nil }
        if s < 0 { return "running longer than expected" }
        return s < 30 ? "any moment now" : "about " + Elapsed.short(seconds: s) + " from now"
    }

    static func heldUp(_ status: GuardStatus?, _ job: GuardStatus.WaitingJob) -> String? {
        guard let d = status?.backfillDelay, d.head == job.ticket else { return nil }
        guard let seconds = Shown.valid(d.seconds, .seconds), seconds >= 1 else { return nil }
        return Elapsed.text(seconds: Int(seconds)) + ", by jobs that started beside the line"
    }

    static func headReason(_ status: GuardStatus?, _ job: GuardStatus.WaitingJob, now: Date) -> String? {
        guard let status else { return nil }
        let base = status.reason(job)
        guard job.position == 1, !base.contains("starts"), let eta = startsIn(status.headEta, now: now) else { return base }
        return "\(base), \(eta)"
    }

    static func besideTheLine(_ job: GuardStatus.RunningJob) -> Bool { job.how == "backfill" }

    static func keeperChip(_ job: GuardStatus.RunningJob) -> String? { job.keeper == "polling" ? "polling" : nil }

    static func keeperWords(_ job: GuardStatus.RunningJob) -> String {
        "Its cores come back by a timer, not the instant it ends" + (job.keeperWhy.map { ": \($0)." } ?? ".")
    }

    private static func idleSeconds(_ job: GuardStatus.RunningJob, now: Date) -> Int? {
        guard let since = job.idleSince, let s = Shown.signedSeconds(now.timeIntervalSince(since)), s >= 60 else { return nil }
        return s
    }

    private static func spelled(_ seconds: Int) -> String {
        func unit(_ n: Int, _ name: String) -> String? { n == 0 ? nil : "\(n) \(name)\(n == 1 ? "" : "s")" }
        let days = seconds / 86400, hours = seconds % 86400 / 3600, minutes = seconds % 3600 / 60
        let parts = days > 0 ? [unit(days, "day"), unit(hours, "hour")] : [unit(hours, "hour"), unit(minutes, "minute")]
        return parts.compactMap { $0 }.joined(separator: " ")
    }

    static func idleChip(_ job: GuardStatus.RunningJob, now: Date) -> String? {
        idleSeconds(job, now: now).map { "idle " + Elapsed.short(seconds: $0) }
    }

    static func idleSentence(_ job: GuardStatus.RunningJob, now: Date) -> String? {
        idleSeconds(job, now: now).map { "Used almost no CPU for \(spelled($0)). It may be waiting for a person or another program." }
    }

    static func idleWords(_ job: GuardStatus.RunningJob, now: Date) -> String? {
        let name = job.label.isEmpty ? job.lane : "\(job.lane) · \(job.label)"
        return idleSentence(job, now: now).map { "\(name). \($0)" }
    }

    static func chipWords(_ job: GuardStatus.RunningJob, status: GuardStatus?, namesMac: Bool, now: Date) -> [String] {
        var out: [String] = []
        if let r = job.remote {
            out.append("on " + remoteChip(r).replacingOccurrences(of: " · ", with: ", "))
        } else if namesMac, let mac = chip(for: job, status: status) {
            out.append("on " + mac.text)
        }
        if besideTheLine(job) { out.append("beside the line") }
        if let k = keeperChip(job) { out.append(k) }
        if let s = idleSeconds(job, now: now) { out.append("idle for " + spelled(s)) }
        return out
    }

    static func chip(for job: GuardStatus.RunningJob, status: GuardStatus?) -> MacChip? {
        guard let status else { return nil }
        if let h = job.host, !h.isEmpty, h != status.host {
            let peer = status.peers.first { $0.name.lowercased() == h.lowercased() || $0.host == h }
            return MacChip(name: MacNames.peer(peer?.name ?? h), arch: peer?.arch ?? "", remote: true)
        }
        guard !status.peers.isEmpty else { return nil }
        return MacChip(name: MacNames.local(host: status.host), arch: MacNames.localArch, remote: false)
    }

    static func phase(_ r: GuardStatus.Remote) -> String {
        let who = MacNames.peer(r.peer)
        switch r.phase {
        case "copying": return "copying to \(who)"
        case "running": return "running on \(who)"
        case "returning": return "copying back"
        case "cleaning": return "cleaning up \(who)"
        case "lost": return "lost \(who)"
        default: return r.phase
        }
    }

    static func timing(_ r: GuardStatus.Remote) -> String? {
        let parts = [r.transferS.map { "copy " + Shown.duration($0) }, r.runS.map { "run " + Shown.duration($0) }]
            .compactMap { $0 }
        return parts.isEmpty ? nil : parts.joined(separator: " · ")
    }

    static func peerLine(_ p: GuardStatus.Peer) -> String {
        if let why = p.unusable { return why }
        if !p.reachable { return "not answering" }
        return "\(Shown.count(p.coresFree)) cores free · \(Shown.gb(p.memFreeGB)) free"
    }

    static func capLine(_ p: GuardStatus.Peer, capPct: Int?) -> String? {
        guard let cap = p.capCores, let used = p.usedCores else { return nil }
        return "\(Shown.cores(used)) of \(Shown.count(cap)) cores" + (capPct.map { " (\($0)% cap)" } ?? "")
    }

    static func overCap(_ p: GuardStatus.Peer) -> Bool {
        guard let cap = p.capCores, let used = p.usedCores else { return false }
        return used > cap
    }

    static func linkedFree(_ status: GuardStatus?) -> Int? {
        let free = status?.peers.filter { $0.usable }.map { Shown.valid($0.coresFree, .cores) } ?? []
        guard !free.contains(where: { $0 == nil }) else { return nil }
        return Int(free.compactMap { $0 }.reduce(0, +).rounded())
    }

    static func sharesLine(_ job: GuardStatus.RunningJob) -> String? {
        guard job.jobserver == true else { return nil }
        let n = job.remote?.cores ?? job.cores
        return "shares \(n) core\(n == 1 ? "" : "s") across its tools"
    }

    static func leakLine(_ status: GuardStatus?) -> String? {
        let lost = status?.keepersLost ?? 0, leaks = status?.slotLeaks ?? 0
        var parts: [String] = []
        if lost > 0 { parts.append("\(lost) job watcher\(lost == 1 ? "" : "s") lost") }
        if leaks > 0 { parts.append("\(leaks) core slot leak\(leaks == 1 ? "" : "s")") }
        return parts.isEmpty ? nil : "Today: " + parts.joined(separator: ", ") + ". Cores came back when each job ended."
    }

    static func cleanupLine(_ status: GuardStatus?) -> String? {
        guard let status else { return nil }
        let aged = status.cleanupAged
        if let results = keptLine(aged, saying: "results of ", words: {
            "results of \($0) job\($0 == 1 ? " are" : "s are") still there, \($0 == 1 ? "" : "oldest ")\($1)"
        }) { return results }
        if let name = status.cleanupCorrupt.first { return "\(MacNames.peer(name)): the cleanup list can't be read" }
        if let leftover = keptLine(aged, saying: "leftover process", words: { n, _ in
            "\(n) folder\(n == 1 ? "" : "s") kept, a finished job is still running"
        }) { return leftover }
        if let waiting = keptLine(aged, saying: "not cleaned yet", words: {
            "\($0) temp folder\($0 == 1 ? "" : "s") not cleaned, \($0 == 1 ? "" : "oldest ")\($1)"
        }) { return waiting }
        if let other = keptLine(aged, saying: nil, words: {
            "\($0) temp folder\($0 == 1 ? "" : "s") kept, \($0 == 1 ? "" : "oldest ")\($1)"
        }) { return other }
        guard let n = status.cleanupPending, n > 0 else { return nil }
        let who = status.peers.first.map { MacNames.peer($0.name) } ?? "A linked Mac"
        return "\(who): \(n) temp folder\(n == 1 ? "" : "s") left"
    }

    private static func keptLine(_ aged: [GuardStatus.Aged], saying reason: String?, words: (Int, String) -> String) -> String? {
        let hits = aged.filter { item in reason.map { item.note.contains($0) } ?? true }
        guard let first = hits.first else { return nil }
        let there = hits.filter { $0.peer == first.peer }
        return "\(MacNames.peer(first.peer)): " + words(there.count, hoursOld(there.map(\.ageH).max() ?? 0))
    }

    private static func hoursOld(_ hours: Double) -> String {
        guard Shown.valid(hours * 3600, .seconds) != nil else { return "age unknown" }
        let whole = Int(hours)
        if whole < 1 { return "under an hour old" }
        return "\(whole) hour\(whole == 1 ? "" : "s") old"
    }
}

enum MemSteps {
    static let all: [Double] = [2, 4, 6, 8, 12, 16, 24, 32, 48, 64]

    static func top(total: Double?) -> Double? {
        guard let total else { return all.last }
        return all.last { $0 <= total }
    }

    static func next(from v: Double?, total: Double?) -> Double? {
        let top = total.map { t in all.filter { $0 <= t } } ?? all
        guard let v else { return top.first }
        return top.first { $0 > v }
    }

    static func previous(from v: Double?, total: Double? = nil) -> Double? {
        guard let v else { return nil }
        guard let ceiling = top(total: total) else { return nil }
        if v > ceiling { return ceiling }
        return all.last { $0 < v }
    }

    static func display(_ v: Double?, total: Double?) -> (text: String, outside: Bool, limit: String) {
        let shown = text(v)
        guard let v else { return (shown, false, "") }
        let ceiling = top(total: total)
        if let floor = all.first, v < floor {
            if ceiling == nil { return ("\(shown) (auto)", true, "auto, the Mac has under \(Shown.gb(floor))") }
            let limit = "\(Shown.gb(floor)) or auto"
            return (StepRule.label(shown, above: false, limit: limit), true, "min \(limit)")
        }
        guard v > (ceiling ?? 0) else { return (shown, false, "") }
        let limit = Shown.gb(ceiling ?? total ?? 0)
        return (StepRule.label(shown, above: true, limit: limit), true, "max \(limit)")
    }

    static func text(_ v: Double?) -> String { v.map { Shown.gb($0) } ?? "auto" }
}
