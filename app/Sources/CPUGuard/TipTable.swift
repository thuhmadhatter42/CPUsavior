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

    /// Every tip above, for the launch check and the test. A tip left out of this list is not checked.
    static let all: [HouseTip] = [report, accent, highContrast, pool, cores, priority, door, menu, refresh]
}
