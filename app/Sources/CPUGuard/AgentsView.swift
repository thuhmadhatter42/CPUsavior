import SwiftUI

struct AgentDetails: View {
    let agent: ProcsSnapshot.Agent
    let hot: Bool
    let advice: HotAdvice?
    var gating = false
    var gateError: String?
    var gate: (GateRequest) -> Void = { _ in }

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            if hot { hotLine }
            if agent.top.isEmpty { Empty(text: "No process groups in this reading.") }
            ForEach(Array(agent.top.sorted { $0.cpu > $1.cpu }.prefix(6).enumerated()), id: \.offset) { _, g in
                HStack(spacing: 8) {
                    Text("\(g.count)×").font(Look.number(11)).foregroundColor(Look.dim).frame(width: 30, alignment: .trailing)
                    Text(g.comm).font(Look.font(11)).foregroundColor(Look.label).lineLimit(1).truncationMode(.middle)
                    Spacer(minLength: 4)
                    if let k = g.kind, !k.isEmpty {
                        Text(k).font(Look.font(10)).foregroundColor(Look.dim)
                            .padding(.horizontal, 5).padding(.vertical, 1)
                            .background(Look.pill.fill(Look.control))
                    }
                    Text(Shown.pointsPhrase(g.cpu)).font(Look.number(11)).foregroundColor(Look.dim).frame(minWidth: 62, alignment: .trailing)
                }
                .accessibilityElement(children: .combine)
            }
        }
    }

    @ViewBuilder private var hotLine: some View {
        if let a = advice {
            VStack(alignment: .leading, spacing: 4) {
                Text(a.line).font(Look.font(11, .medium)).foregroundColor(Look.alarm).lineLimit(2)
                HStack(spacing: 8) {
                    if a.action == .gate {
                        Button(gating ? "Gating…" : "Gate this") { gate(GateRequest(agent: agent, advice: a)) }
                            .buttonStyle(.accent)
                            .disabled(gating)
                            .tip(HouseTips.gateThis)
                    }
                    Text(gateError.map { "Not gated: \($0)" } ?? a.note)
                        .font(Look.font(11)).foregroundColor(gateError == nil ? Look.dim : Look.alarm).lineLimit(2)
                }
            }
        } else {
            Text("\(Shown.pointsPhrase(agent.ungatedCPU)) outside the line").font(Look.font(11, .medium)).foregroundColor(Look.alarm)
        }
    }
}

struct HotBadge: View {
    var body: some View {
        Text("HOT")
            .font(.system(size: 9, weight: .heavy)).tracking(0.8)
            .foregroundColor(Look.alarm)
            .padding(.horizontal, 5).padding(.vertical, 1.5)
            .background(Look.pill.fill(Look.alarm.opacity(0.16)))
            .overlay(Look.pill.strokeBorder(Look.alarm.opacity(0.55), lineWidth: 0.75))
            .fixedSize()
            .accessibilityLabel("Hot")
    }
}

struct OtherRow: View {
    let other: [ProcsSnapshot.Other]
    let expanded: Bool
    let toggle: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 3) {
            Button(action: toggle) {
                HStack(spacing: 8) {
                    Image(systemName: expanded ? "chevron.down" : "chevron.right").font(.system(size: 8, weight: .bold)).frame(width: 7)
                    Text("Not from an agent").font(Look.font(12, .medium))
                    Text("\(other.count)").font(Look.number(11)).foregroundColor(Look.dim)
                    Spacer(minLength: 4)
                    Text(Shown.cores(other.reduce(0) { $0 + $1.cpu } / 100)).font(Look.number(11, .medium))
                }
                .foregroundColor(Look.label)
                .frame(height: 28)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel("Not from an agent, \(other.count)")
            .accessibilityValue(expanded ? "shown" : "hidden")
            if expanded {
                ForEach(other.sorted { $0.cpu > $1.cpu }) { p in
                    HStack(spacing: 8) {
                        Text(p.comm).font(Look.font(11)).foregroundColor(Look.label).lineLimit(1).truncationMode(.middle)
                        Spacer(minLength: 4)
                        Text(Shown.memoryMB(p.rssMB)).font(Look.number(11)).foregroundColor(Look.dim)
                        Text(Shown.pointsPhrase(p.cpu)).font(Look.number(11)).foregroundColor(Look.dim).frame(minWidth: 62, alignment: .trailing)
                    }
                    .padding(.leading, 15)
                    .accessibilityElement(children: .combine)
                }
                .padding(.bottom, 6)
            }
        }
        .padding(.horizontal, 12)
        .overlay(alignment: .bottom) { Hairline() }
    }
}

struct StaleNote: View {
    let error: CLIError
    var body: some View {
        HStack(spacing: 5) {
            Image(systemName: "exclamationmark.triangle.fill").font(.system(size: 9))
            Text("Process view: \(error.short)")
        }
        .font(Look.font(11)).foregroundColor(Look.alarm)
        .tip(HouseTips.inLog)
    }
}

struct PoolAutoButton: View {
    let on: Bool
    let label: String
    let action: () -> Void
    @Environment(\.accent) private var theme
    @Environment(\.isEnabled) private var enabled

    var body: some View {
        Button { if !on { action() } } label: {
            Text(label)
                .font(Look.number(11, .medium))
                .fixedSize()
                .foregroundColor(on ? theme.ink.color : theme.color)
                .padding(.horizontal, 8).frame(height: 22)
                .background(Look.pill.fill(on ? theme.color : Color.clear))
                .overlay(Look.pill.strokeBorder(theme.color.opacity(on ? 0 : 0.55), lineWidth: 1))
                .contentShape(Look.pill)
        }
        .buttonStyle(.plain)
        .opacity(enabled ? 1 : 0.4)
        .accessibilityLabel(label)
        .accessibilityValue(on ? "on" : "off")
    }
}
