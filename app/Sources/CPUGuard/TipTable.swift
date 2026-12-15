extension HouseTips {
    static let report = HouseTip("REPORT", "Send a report, log attached.")
    static let accent = HouseTip("COLOR", "Pick the accent colour.")
    static let highContrast = HouseTip("HIGH CONTRAST", "Brighter text, no glow.")
    static let pool = HouseTip("POOL", "Cores the guard hands out, all lanes together.")
    static let cores = HouseTip("CORES", "Cores each job in this lane gets.")
    static let priority = HouseTip("PRIORITY", "Click: high, normal, low. High goes in first.")
    static let door = HouseTip("DOOR", "Open: new jobs may start. Closed: they wait in line.")
    static let menu = HouseTip("MORE", "Settings, Quick Keys, Help, Quit.")
    static let refresh = HouseTip("REFRESH", "Read the guard now.")
    static let poolAuto = HouseTip("AUTO", "Pool worked out from this Mac's cores and memory.")
    static let gateThis = HouseTip("GATE THIS", "Future runs wait in line. Running ones keep going.")
    static let load = HouseTip("LOAD", "Load average over 1, 5 and 15 minutes.")
    static let agent = HouseTip("ROW", "Show or hide its job and biggest processes.")
    static let inLog = HouseTip("DETAILS", "The whole message is in the log: Help, Show Log.")
    static let guardCores = HouseTip("GUARD", "Cores the Mac is really using now, of the guard's pool.")
    static let lanesPanel = HouseTip("LANES AND POOL", "Idle lanes and the pool, with their settings.")
    static let presetChip = HouseTip("PRESET", "Switch every Customize area to this preset.")

    static let all: [HouseTip] = [report, accent, highContrast, pool, cores, priority, door, menu, refresh, poolAuto, gateThis,
                                  load, agent, inLog, guardCores, lanesPanel, presetChip]

    static func agentCPU(outside: Double, inside: Double, laneCores: Int?) -> HouseTip {
        HouseTip("CPU", "\(ProcText.cores(outside)) outside the line, \(String(format: "%.1f", max(0, inside) / 100)) inside."
                 + (laneCores.map { " Lane: \($0) cores." } ?? ""))
    }

    static func waiting(position: Int, reason: String) -> HouseTip {
        HouseTip("WAITING", "#\(position) in line: \(reason)")
    }

    static func jobUse(_ words: String) -> HouseTip { HouseTip("USING", words) }
}
