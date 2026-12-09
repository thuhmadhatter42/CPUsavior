// THE APP'S TIPS (Board Talk per-app file). Title = the control's legend; body = a phrase, 60 characters at most.
extension HouseTips {
    static let report = HouseTip("REPORT", "Send a report, log attached.")
    static let accent = HouseTip("COLOR", "Pick the accent colour.")
    static let highContrast = HouseTip("HIGH CONTRAST", "Brighter text, no glow.")
    static let pool = HouseTip("POOL", "Cores the guard hands out, all lanes together.")
    static let cores = HouseTip("CORES", "Cores this lane's next job gets.")
    static let priority = HouseTip("PRIORITY", "Who goes in first when the door frees up.")
    static let door = HouseTip("DOOR", "Closed: queued jobs wait. Running ones keep going.")
    static let menu = HouseTip("MORE", "Settings, Quick Keys, Help, Quit.")
    static let refresh = HouseTip("REFRESH", "Read the guard now.")
    static let poolAuto = HouseTip("AUTO", "Pool worked out from this Mac's cores and memory.")
    static let gateThis = HouseTip("GATE THIS", "Future runs wait in line. Running ones keep going.")
    static let load = HouseTip("LOAD", "Load average: 1, 5 and 15 minutes.")
    static let idleLanes = HouseTip("IDLE LANES", "Show or hide lanes with nothing running or waiting.")
    static let agent = HouseTip("AGENT", "Show or hide its biggest processes.")
    static let inLog = HouseTip("DETAILS", "The whole message is in the log: Help, Show Log.")

    /// Every tip above, for the launch check and the test. A tip left out of this list is not checked.
    static let all: [HouseTip] = [report, accent, highContrast, pool, cores, priority, door, menu, refresh, poolAuto, gateThis,
                                  load, idleLanes, agent, inLog]

    /// An agent's CPU, split at the line. Built per row, so not in `all`: its test checks the widest numbers.
    /// nil lane cores (not known yet): the lane sentence is left out, never filled with a guess.
    static func agentCPU(outside: Double, inside: Double, laneCores: Int?) -> HouseTip {
        HouseTip("CPU", "\(ProcText.cores(outside)) outside the line, \(String(format: "%.1f", max(0, inside) / 100)) inside."
                 + (laneCores.map { " Lane: \($0) cores." } ?? ""))
    }
}
