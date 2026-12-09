import SwiftUI

// THE AGENTS SECTION: every Claude session's processes, linked to it (cpu-guard procs --json), most CPU first.
// A hot agent (ungated CPU over its lane's cores for 30 s) gets an amber badge and one line naming what runs outside
// the line, plus "Gate this" when no rule would gate it. Gate this only asks the CLI to make FUTURE runs wait
// (`rule add`); nothing here pauses, stops or kills a process.

struct AgentsSection: View {
    @ObservedObject var agents: AgentsModel
    @ObservedObject var store: CustomizeStore
    let gate: (GateRequest) -> Void
    @State private var open: Set<Int> = []
    @State private var otherOpen = false

    var body: some View {
        let list = agents.agents
        VStack(alignment: .leading, spacing: 6) {
            SectionHead(title: "AGENTS", count: list.count, area: "agents")
            if agents.unsupported {
                Empty(text: "This cpu-guard has no process view. Connect to Claude Code to update it.")
            } else if let s = agents.snapshot {
                if list.isEmpty { Empty(text: "No agents running.") }
                ForEach(list) { a in
                    AgentRow(agent: a, hot: agents.hot.contains(a.id), advice: agents.hot.contains(a.id) ? agents.advice(a) : nil,
                             laneCores: agents.laneCores(a.lane), gating: agents.advice(a).map { agents.gating.contains($0.comm) } ?? false,
                             gateError: agents.advice(a).flatMap { agents.gateError[$0.comm] },
                             expanded: open.contains(a.id), store: store,
                             toggle: { if open.contains(a.id) { open.remove(a.id) } else { open.insert(a.id) } },
                             gate: gate)
                }
                if !s.other.isEmpty {
                    OtherRow(other: s.other, expanded: otherOpen) { otherOpen.toggle() }
                }
                if let e = agents.error { StaleNote(error: e) }
            } else if let e = agents.error {
                StaleNote(error: e)
            } else {
                Empty(text: "No reading yet.")
            }
        }
    }
}

/// One agent. Click the row to show its biggest process groups.
struct AgentRow: View {
    let agent: ProcsSnapshot.Agent
    let hot: Bool
    let advice: HotAdvice?
    let laneCores: Int
    var gating = false
    var gateError: String?
    let expanded: Bool
    @ObservedObject var store: CustomizeStore
    var toggle: () -> Void = {}
    var gate: (GateRequest) -> Void = { _ in }
    @Environment(\.accent) private var theme

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Button(action: toggle) { head }
                .buttonStyle(.plain)
                .accessibilityLabel("\(agent.name), \(ProcText.cores(agent.cpu))\(hot ? ", hot" : "")")
                .accessibilityValue(expanded ? "processes shown" : "processes hidden")
                .accessibilityHint("Shows or hides the agent's biggest processes")
            if hot { hotLine.padding(.leading, 18) }        // under the name: chevron 10 + spacing 8
            if expanded { groups.padding(.leading, 18) }
        }
        .padding(.vertical, 2)
    }

    private var head: some View {
        HStack(spacing: 8) {
            Image(systemName: expanded ? "chevron.down" : "chevron.right")
                .font(.system(size: 9, weight: .bold)).frame(width: 10)
                .foregroundColor(expanded ? theme.color : .secondary)
            VStack(alignment: .leading, spacing: 1) {
                HStack(spacing: 6) {
                    Text(agent.name).font(.system(size: 13, weight: .semibold)).lineLimit(1).truncationMode(.middle)
                    if hot { HotBadge() }
                }
                if store.shows("folder") {
                    let tail = ProcText.tail(agent.folder)
                    if !tail.isEmpty {
                        Text(tail).font(.system(size: 10, design: .monospaced)).foregroundColor(.secondary)
                            .lineLimit(1).truncationMode(.head)
                    }
                }
            }
            Spacer(minLength: 4)
            ForEach(store.order.filter(store.shows), id: \.self) { id in
                fact(id)
            }
        }
        .contentShape(Rectangle())
    }

    @ViewBuilder private func fact(_ id: String) -> some View {
        switch id {
        case "cpu":
            Text(ProcText.cores(agent.cpu))
                .font(.system(size: 12, weight: .semibold, design: .monospaced))
                .foregroundColor(hot ? .orange : .primary)
                .help("\(ProcText.cores(agent.ungatedCPU)) outside the line, \(ProcText.cores(agent.gatedCPU)) inside. Lane cores: \(laneCores).")
        case "memory": Fact(text: ProcText.memory(agent.rssMB))
        case "procs": Fact(text: "\(agent.procs) procs")
        default: EmptyView()
        }
    }

    @ViewBuilder private var hotLine: some View {
        if let a = advice {
            VStack(alignment: .leading, spacing: 4) {
                Text(a.line).font(.system(size: 12, weight: .medium)).foregroundColor(.orange).lineLimit(2)
                HStack(spacing: 8) {
                    if a.action == .gate {
                        Button(gating ? "Gating…" : "Gate this") { gate(GateRequest(agent: agent, advice: a)) }
                            .buttonStyle(GateButtonStyle())
                            .disabled(gating)
                            .tip(HouseTips.gateThis)
                    }
                    Text(gateError.map { "Not gated: \($0)" } ?? a.note)
                        .font(.system(size: 11)).foregroundColor(gateError == nil ? .secondary : .orange).lineLimit(2)
                }
            }
        } else {
            Text("\(ProcText.cores(agent.ungatedCPU)) outside the line")
                .font(.system(size: 12, weight: .medium)).foregroundColor(.orange)
        }
    }

    private var groups: some View {
        VStack(alignment: .leading, spacing: 3) {
            if agent.top.isEmpty { Empty(text: "No process groups in this reading.") }
            ForEach(Array(agent.top.sorted { $0.cpu > $1.cpu }.prefix(6).enumerated()), id: \.offset) { _, g in
                HStack(spacing: 8) {
                    Text("\(g.count) ×").font(.system(size: 11, design: .monospaced)).foregroundColor(.secondary)
                        .frame(width: 36, alignment: .trailing)
                    Text(g.comm).font(.system(size: 12)).lineLimit(1).truncationMode(.middle)
                    Spacer(minLength: 4)
                    if let k = g.kind, !k.isEmpty {
                        Text(k).font(.system(size: 10, weight: .semibold)).foregroundColor(.secondary)
                            .padding(.horizontal, 5).padding(.vertical, 1)
                            .background(Capsule().fill(Color.white.opacity(0.06)))
                    }
                    Text(ProcText.cores(g.cpu)).font(.system(size: 11, design: .monospaced)).foregroundColor(.secondary)
                        .frame(minWidth: 70, alignment: .trailing)
                }
                .accessibilityElement(children: .combine)
            }
        }
    }
}

/// The amber "HOT" chip beside a hot agent's name.
struct HotBadge: View {
    var body: some View {
        Text("HOT")
            .font(.system(size: 9, weight: .heavy)).tracking(0.8)
            .foregroundColor(.orange)
            .padding(.horizontal, 5).padding(.vertical, 1.5)
            .background(Capsule().fill(Color.orange.opacity(0.16)))
            .overlay(Capsule().strokeBorder(Color.orange.opacity(0.55), lineWidth: 0.75))
            .accessibilityLabel("Hot")
    }
}

struct GateButtonStyle: ButtonStyle {
    @Environment(\.isEnabled) private var enabled

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.system(size: 11, weight: .semibold))
            .foregroundColor(Color(white: 0.08))
            .padding(.horizontal, 9).padding(.vertical, 3)
            .background(Capsule().fill(Color.orange.opacity(configuration.isPressed ? 0.75 : 1)))
            .opacity(enabled ? 1 : 0.5)
    }
}

/// The collapsed "Not from an agent" row: busy processes no Claude session started.
struct OtherRow: View {
    let other: [ProcsSnapshot.Other]
    let expanded: Bool
    let toggle: () -> Void
    @Environment(\.accent) private var theme

    var body: some View {
        VStack(alignment: .leading, spacing: 3) {
            Button(action: toggle) {
                HStack(spacing: 8) {
                    Image(systemName: expanded ? "chevron.down" : "chevron.right")
                        .font(.system(size: 9, weight: .bold)).frame(width: 10)
                    Text("Not from an agent (\(other.count))").font(.system(size: 12, weight: .semibold))
                    Spacer(minLength: 4)
                    Text(ProcText.cores(other.reduce(0) { $0 + $1.cpu }))
                        .font(.system(size: 11, design: .monospaced))
                }
                .foregroundColor(expanded ? theme.color : .secondary)
                .padding(.vertical, 3)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel("Not from an agent, \(other.count)")
            .accessibilityValue(expanded ? "shown" : "hidden")
            if expanded {
                ForEach(other.sorted { $0.cpu > $1.cpu }) { p in
                    HStack(spacing: 8) {
                        Text(p.comm).font(.system(size: 12)).lineLimit(1).truncationMode(.middle)
                        Spacer(minLength: 4)
                        Text(ProcText.memory(p.rssMB)).font(.system(size: 11, design: .monospaced)).foregroundColor(.secondary)
                        Text(ProcText.cores(p.cpu)).font(.system(size: 11, design: .monospaced)).foregroundColor(.secondary)
                            .frame(minWidth: 70, alignment: .trailing)
                    }
                    .padding(.leading, 18)
                    .accessibilityElement(children: .combine)
                }
            }
        }
    }
}

/// The process view did not read this time: say so in the section (the details are in the log).
struct StaleNote: View {
    let error: CLIError
    var body: some View {
        HStack(spacing: 5) {
            Image(systemName: "exclamationmark.triangle.fill").font(.system(size: 9))
            Text("Process view: \(error.short)")
        }
        .font(.system(size: 11)).foregroundColor(.orange)
        .help(error.description)
    }
}

/// "Auto (10)" beside the pool stepper: back to the calculated pool. Lit while the pool follows it.
struct PoolAutoButton: View {
    let on: Bool
    let label: String
    let action: () -> Void
    @Environment(\.accent) private var theme
    @Environment(\.isEnabled) private var enabled

    var body: some View {
        Button { if !on { action() } } label: {
            Text(label)
                .font(.system(size: 11, weight: .semibold, design: .monospaced))
                .foregroundColor(on ? Color(white: 0.08) : theme.color)
                .padding(.horizontal, 8).frame(height: 20)
                .background(Capsule().fill(on ? theme.color : Color.clear))
                .overlay(Capsule().strokeBorder(theme.color.opacity(on ? 0 : 0.55), lineWidth: 1))
                .contentShape(Capsule())
        }
        .buttonStyle(.plain)
        .opacity(enabled ? 1 : 0.4)
        .accessibilityLabel(label)
        .accessibilityValue(on ? "on" : "off")
        .accessibilityHint("Sets the pool to the value worked out from this Mac's cores and memory")
    }
}
