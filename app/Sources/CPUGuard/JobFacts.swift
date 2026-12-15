import Foundation

struct JobRam: Equatable {
    var free: Double
    var total: Double
    var reserve: Double?

    init?(_ s: GuardStatus?) {
        guard let s, let free = s.memFreeGB, let total = s.memTotalGB, free.isFinite, total.isFinite, total > 0 else { return nil }
        self.free = free; self.total = total; self.reserve = s.memReserveGB.flatMap { $0.isFinite ? $0 : nil }
    }

    var fill: Double { min(1, max(0, 1 - max(free, 0) / total)) }
    var value: String { JobText.gb(max(free, 0), unit: false) }
    var sub: String { "of " + JobText.gb(total) }
    var spoken: String {
        "\(JobText.gb(max(free, 0))) free for jobs of \(JobText.gb(total))" + (reserve.map { ", \(JobText.gb($0)) kept for you" } ?? "")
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
    static func gb(_ v: Double, unit: Bool = true) -> String {
        guard v.isFinite else { return "–" }
        let n = v == v.rounded() ? String(Whole.clamped(v)) : String(format: "%.1f", v)
        return unit ? "\(n) GB" : n
    }

    static func size(_ job: GuardStatus.RunningJob, withCores: Bool = true) -> String? {
        guard let g = job.memNeedGB, g.isFinite else { return nil }
        let ram = (job.memSource == "default" ? "~" : "") + gb(g)
        return withCores ? "\(job.remote?.cores ?? job.cores) cores · \(ram)" : ram
    }

    static func useLine(_ job: GuardStatus.RunningJob, withRam: Bool) -> String? {
        let ram = withRam ? size(job, withCores: false) : nil
        if let r = job.remote { return "\(r.cores) cores" + (ram.map { " · " + $0 } ?? "") }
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
        guard let g = job.memNeedGB, g.isFinite else { return nil }
        var s = "Booked \(job.cores) cores and \(gb(g)) of RAM, \(sourceWords(job.memSource))."
        if let now = job.memNowGB, now.isFinite { s += " Holding \(gb(now)) now" + (job.memPeakGB.flatMap { $0.isFinite ? ", peak \(gb($0))" : nil } ?? "") + "." }
        return s
    }

    private static func secondsAway(_ iso: String?, now: Date) -> Int? {
        guard let iso, let d = Elapsed.date(iso) else { return nil }
        return Whole.finite(d.timeIntervalSince(now))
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
        guard let seconds = Whole.finite(d.seconds), seconds >= 1 else { return nil }
        return Elapsed.text(seconds: seconds) + ", by jobs that started beside the line"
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
        let parts = [r.transferS.flatMap { Whole.finite($0) }.map { "copy " + Elapsed.text(seconds: $0) },
                     r.runS.flatMap { Whole.finite($0) }.map { "run " + Elapsed.text(seconds: $0) }]
            .compactMap { $0 }
        return parts.isEmpty ? nil : parts.joined(separator: " · ")
    }

    static func peerLine(_ p: GuardStatus.Peer) -> String {
        if let why = p.unusable { return why }
        if !p.reachable { return "not answering" }
        let cores = Whole.finite(p.coresFree.rounded()).map { "\($0) cores free" } ?? "cores free unknown"
        let ram = p.memFreeGB.isFinite ? "\(gb(p.memFreeGB)) free" : "RAM free unknown"
        return "\(cores) · \(ram)"
    }

    static func capLine(_ p: GuardStatus.Peer, capPct: Int?) -> String? {
        guard let cap = p.capCores, let used = p.usedCores else { return nil }
        return String(format: "%.1f of %.0f cores", used, cap) + (capPct.map { " (\($0)% cap)" } ?? "")
    }

    static func overCap(_ p: GuardStatus.Peer) -> Bool {
        guard let cap = p.capCores, let used = p.usedCores else { return false }
        return used > cap
    }

    static func linkedFree(_ status: GuardStatus?) -> Int {
        Whole.clamped((status?.peers.filter { $0.usable && $0.coresFree.isFinite }.reduce(0) { $0 + max(0, $1.coresFree) } ?? 0).rounded())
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
        guard let n = status?.cleanupPending, n > 0 else { return nil }
        let who = status?.peers.first.map { MacNames.peer($0.name) } ?? "A linked Mac"
        return "\(who): \(n) temp folder\(n == 1 ? "" : "s") left"
    }
}

enum MemSteps {
    static let all: [Double] = [2, 4, 6, 8, 12, 16, 24, 32, 48, 64]

    static func next(from v: Double?, total: Double?) -> Double? {
        let top = total.map { t in all.filter { $0 <= t } } ?? all
        guard let v else { return top.first }
        return top.first { $0 > v }
    }

    static func previous(from v: Double?) -> Double? {
        guard let v else { return nil }
        return all.last { $0 < v }
    }

    static func text(_ v: Double?) -> String { v.map { JobText.gb($0) } ?? "auto" }
}
