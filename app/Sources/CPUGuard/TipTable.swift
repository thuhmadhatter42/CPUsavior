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
    static let agent = HouseTip("ROW", "Show or hide its jobs and biggest processes.")
    static let inLog = HouseTip("DETAILS", "The whole message is in the log: Help, Show Log.")
    static let guardCores = HouseTip("GUARD", "Cores the guarded jobs really use now, of the pool.")
    static let lanesPanel = HouseTip("LANES AND POOL", "Idle lanes and the pool, with their settings.")
    static let presetChip = HouseTip("PRESET", "Switch every Customize area to this preset.")

    static let besideLine = HouseTip("BESIDE THE LINE", "Started early; the first job in line is not held up.")
    static let mem = HouseTip("RAM", "RAM each job in this lane asks for. Auto works it out.")
    static let renice = HouseTip("LOWER", "Hot agent processes get nice +10. Never stopped.")
    static let backfillMode = HouseTip("BACKFILL", "Off, safe or easy: how jobs may start beside the line.")
    static let linkSwitch = HouseTip("SOFIA", "On: jobs may run on Sofia. Off: all stay here.")
    static let linkDefault = HouseTip("DEFAULT", "Whether a job without its own choice may go to Sofia.")
    static let linkCap = HouseTip("CAP", "Most of Sofia's cores and RAM jobs may use. Never crossed.")
    static let laneSofia = HouseTip("THIS LANE", "Auto follows the default. Yes always may, no stays here.")
    static let linkCheck = HouseTip("CHECK", "Test the link to this Mac now.")
    static let linkRemove = HouseTip("UNLINK", "Stop sending jobs to this Mac.")
    static let linkAddHint = HouseTip("LINK A MAC", "Add a Mac by its Tailscale name.")

    static let all: [HouseTip] = [report, accent, highContrast, pool, cores, priority, door, menu, refresh, poolAuto, gateThis,
                                  load, agent, inLog, guardCores, lanesPanel, presetChip,
                                  besideLine, mem, renice, backfillMode, linkSwitch, linkDefault, linkCap, laneSofia,
                                  linkCheck, linkRemove, linkAddHint]

    static func agentCPU(outside: Double, inside: Double, laneCores: Int?) -> HouseTip {
        HouseTip("CPU", "\(Shown.pointsPhrase(outside)) outside the line, \(Shown.cores(inside / 100)) inside."
                 + (laneCores.map { " Lane: \($0) cores." } ?? ""))
    }

    static func waiting(position: Int, reason: String) -> HouseTip {
        HouseTip("WAITING", "#\(position) in line: \(reason)")
    }

    static func idle(_ words: String) -> HouseTip { HouseTip("IDLE", words) }
    static func full(_ text: String) -> HouseTip { HouseTip("FULL TEXT", text) }
    static func jobSize(_ words: String) -> HouseTip { HouseTip("SIZE", words) }
    static func mac(_ words: String) -> HouseTip { HouseTip("MAC", words) }
    static func keeperPolling(_ words: String) -> HouseTip { HouseTip("POLLING", words) }
    static func peer(_ words: String) -> HouseTip { HouseTip("LINKED MAC", words) }
    static func lowered(_ words: String) -> HouseTip { HouseTip("LOWERED", words) }
    static func jobUse(_ words: String) -> HouseTip { HouseTip("USING", words) }
}
