import Foundation

// THE APP'S CUSTOMIZE AREAS (per-app file; a re-paste never overwrites it).
// House rule: screens start bare. Here the facts J named in his spec (2026-12-08: lane, label, cores, how long;
// the line's position, lane, why it waits; each lane's cores, priority and door) start ON, because they are what
// the popover is for. Everything else (who, ticket, pids, per-lane counts) starts off; J adds them himself.
// Agents (J 2026-12-08 21:13, plan §9): the section is on; its rows start near bare: the name, its CPU (what the hot
// rule reads) and the folder (two agents can share a lane). Memory and process count start off.
// Ids never change once shipped: they are the keys of what the user saved.
extension CustomizeArea {
    static let running = CustomizeArea(id: "running", title: "Running", noun: "job", fields: [
        CustomizeField(id: "label", label: "Job", hint: "What the job is, in the agent's words.", on: true, movable: true),
        CustomizeField(id: "cores", label: "Cores", hint: "Cores the job was let in with.", on: true, movable: true),
        CustomizeField(id: "time", label: "Running for", hint: "How long since the job went in.", on: true, movable: true),
        CustomizeField(id: "who", label: "Session", hint: "The first 8 characters of the agent's session id.", movable: true),
        CustomizeField(id: "ticket", label: "Ticket", hint: "The guard's ticket for the job.", movable: true),
        CustomizeField(id: "pids", label: "Process ids", hint: "The shells holding the slot.", movable: true),
    ])

    static let line = CustomizeArea(id: "line", title: "The line", noun: "waiting job", fields: [
        CustomizeField(id: "why", label: "Why it waits", hint: "Lane busy, not enough cores, the Mac's load too high, or the lane's door closed.", on: true, movable: true),
        CustomizeField(id: "time", label: "Waiting for", hint: "How long the job has been in line.", on: true, movable: true),
        CustomizeField(id: "label", label: "Job", hint: "What the job is, in the agent's words.", movable: true),
        CustomizeField(id: "who", label: "Session", hint: "The first 8 characters of the agent's session id.", movable: true),
        CustomizeField(id: "ticket", label: "Ticket", hint: "The guard's ticket for the job.", movable: true),
    ])

    static let lanes = CustomizeArea(id: "lanes", title: "Lanes", noun: "lane", fields: [
        CustomizeField(id: "cores", label: "Cores", hint: "A stepper for the cores the lane's next job gets.", on: true),
        CustomizeField(id: "priority", label: "Priority", hint: "High, normal or low: who goes in first.", on: true),
        CustomizeField(id: "door", label: "Door", hint: "Open or closed: closed holds the lane's queued jobs.", on: true),
        CustomizeField(id: "counts", label: "Running and waiting", hint: "How many of the lane's jobs run and wait.", movable: false),
    ])

    static let agents = CustomizeArea(id: "agents", title: "Agents", noun: "agent", fields: [
        CustomizeField(id: "cpu", label: "CPU", hint: "Cores the agent's processes use right now.", on: true, movable: true),
        CustomizeField(id: "folder", label: "Folder", hint: "The last two folders of where the agent works.", on: true),
        CustomizeField(id: "memory", label: "Memory", hint: "Memory the agent's processes hold.", movable: true),
        CustomizeField(id: "procs", label: "Processes", hint: "How many processes the agent has.", movable: true),
    ])

    /// Every area, in the order the sheet's rail lists them (the popover's order).
    static let all: [CustomizeArea] = [running, line, agents, lanes]
}

enum CustomizeConfig {
    /// nil = this Mac only (UserDefaults "customize.<area>").
    static let server: URL? = nil

    static func backend() -> CustomizeBackend {
        guard let server else { return LocalCustomizeBackend() }
        return ServerCustomizeBackend(base: server)
    }
}
