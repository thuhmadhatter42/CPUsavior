import Foundation

extension CustomizeArea {
    static let display = CustomizeArea(id: "display", title: "Display", noun: "view", fields: [
        CustomizeField(id: "memory", label: "Memory ring", hint: "RAM in use; the ring fills with memory pressure.", on: true),
        CustomizeField(id: "cpu", label: "CPU ring", hint: "The whole Mac's CPU use right now.", on: true),
        CustomizeField(id: "network", label: "Network ring", hint: "Data in and out per second, as Activity Monitor shows it.", on: true),
        CustomizeField(id: "cores", label: "Guard cores", hint: "The cores the guard has handed out, of its pool.", on: true),
        CustomizeField(id: "pool", label: "Pool controls", hint: "The pool stepper and Auto on the main view.", needs: "cores"),
        CustomizeField(id: "load", label: "Load averages", hint: "The Mac's load average over 1, 5 and 15 minutes, labelled."),
        CustomizeField(id: "other", label: "Not from an agent", hint: "Busy processes that no agent started."),
        CustomizeField(id: "barcpu", label: "CPU in the menu bar", hint: "The CPU percent beside the menu bar icon.", on: true),
        CustomizeField(id: "barcores", label: "Cores in the menu bar", hint: "Cores in use of the pool beside the menu bar icon.", on: true),
    ])

    static let rows = CustomizeArea(id: "rows", title: "Rows", noun: "row", fields: [
        CustomizeField(id: "cpu", label: "CPU", hint: "Cores the row's agent processes use right now.", on: true, movable: true),
        CustomizeField(id: "time", label: "Time", hint: "How long the job has run or waited.", on: true, movable: true),
        CustomizeField(id: "label", label: "Job", hint: "What the job is, in the agent's words.", movable: true),
        CustomizeField(id: "memory", label: "Memory", hint: "Memory the agent's processes hold.", movable: true),
        CustomizeField(id: "procs", label: "Processes", hint: "How many processes the agent has.", movable: true),
        CustomizeField(id: "who", label: "Session", hint: "The first 8 characters of the agent's session id.", movable: true),
        CustomizeField(id: "ticket", label: "Ticket", hint: "The guard's ticket for the job.", movable: true),
        CustomizeField(id: "cores", label: "Cores control", hint: "The stepper for the cores this lane's jobs get.", on: true),
        CustomizeField(id: "priority", label: "Priority control", hint: "High, normal or low: who goes in first.", on: true),
        CustomizeField(id: "door", label: "Door control", hint: "Open lets new jobs in; closed holds them in line.", on: true),
        CustomizeField(id: "waiting", label: "Waiting jobs", hint: "A lane's other jobs in line, under its row.", on: true),
        CustomizeField(id: "folder", label: "Folder", hint: "The last two folders of where the agent works."),
        CustomizeField(id: "roomy", label: "Roomy rows", hint: "Taller rows with more space between them."),
    ])

    static let colors = CustomizeArea(id: "colors", title: "Colors", noun: "colour", fields: [
        CustomizeField(id: "glow", label: "Ring glow", hint: "The rings give off light as they fill.", on: true),
        CustomizeField(id: "tintrows", label: "Running tint", hint: "A faint accent wash behind running rows."),
    ])

    static let behaviour = CustomizeArea(id: "behaviour", title: "Behaviour", noun: "setting", fields: [
        CustomizeField(id: "login", label: "Start at login", hint: "CPU Savior opens by itself when you log in.", on: true),
    ])

    static let presets = CustomizeArea(id: "presets", title: "Presets", noun: "preset", fields: [
        CustomizeField(id: "chips", label: "Preset chips", hint: "P1 P2 P3 in the header switch every area at once."),
    ])

    static let all: [CustomizeArea] = [display, rows, colors, behaviour, presets]
}

enum CustomizeConfig {
    static let server: URL? = nil

    static func backend() -> CustomizeBackend {
        guard let server else { return LocalCustomizeBackend() }
        return ServerCustomizeBackend(base: server)
    }
}
