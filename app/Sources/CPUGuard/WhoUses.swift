import SwiftUI

enum UseClass: String, CaseIterable, Identifiable {
    case inLine, agentsOutside, agentRuntime, jApps, system, other

    var id: String { rawValue }

    var title: String {
        switch self {
        case .inLine: return "In line"
        case .agentsOutside: return "Agents outside the line"
        case .agentRuntime: return "Claude itself"
        case .jApps: return "Your apps"
        case .system: return "System"
        case .other: return "Other"
        }
    }

    func cores(_ c: ProcsSnapshot.Classes) -> Double {
        switch self {
        case .inLine: return c.inLine
        case .agentsOutside: return c.agentsOutside
        case .agentRuntime: return c.agentRuntime
        case .jApps: return c.jApps
        case .system: return c.system
        case .other: return c.other
        }
    }
}

struct UseSlice: Equatable, Identifiable {
    var kind: String
    var title: String
    var cores: Double
    var id: String { kind }
}

enum WhoUses {
    static func slices(_ c: ProcsSnapshot.Classes) -> [UseSlice] {
        UseClass.allCases.map { UseSlice(kind: $0.rawValue, title: $0.title, cores: $0.cores(c)) }
            + [UseSlice(kind: "idle", title: "Idle", cores: c.idle)]
    }

    static func fractions(_ c: ProcsSnapshot.Classes) -> [Double]? {
        let cores = slices(c).map { Shown.valid($0.cores, .cores) }
        guard !cores.contains(where: { $0 == nil }) else { return nil }
        let drawn = cores.compactMap { $0 }
        let total = drawn.reduce(0, +)
        guard total > 0 else { return nil }
        return drawn.map { $0 / total }
    }

    static func listed(_ s: UseSlice) -> Bool { Shown.valid(s.cores, .cores).map { $0 >= 0.05 } ?? true }

    static func outsideAgents(_ p: ProcsSnapshot) -> [ProcsSnapshot.Agent] {
        p.agents.filter { ($0.outsideCores ?? $0.ungatedCPU / 100) > 0.05 || !$0.reniced.isEmpty }
            .sorted { ($0.outsideCores ?? $0.ungatedCPU / 100) > ($1.outsideCores ?? $1.ungatedCPU / 100) }
    }

    static func loweredWords(_ a: ProcsSnapshot.Agent, now: Date) -> String {
        guard let last = a.reniced.compactMap({ Elapsed.date($0.at) }).max() else { return "lowered" }
        guard let s = Shown.signedSeconds(now.timeIntervalSince(last)), s >= 0 else { return "lowered" }
        return "lowered " + Elapsed.short(seconds: s) + " ago"
    }

    static func loweredDetail(_ a: ProcsSnapshot.Agent) -> String {
        "Priority lowered to nice +10 for " + a.reniced.map { "\($0.comm) (\($0.pid))" }.joined(separator: ", ") + ". It keeps running; the change cannot be undone."
    }
}

struct ReadOnlyUse: Equatable, Identifiable {
    enum Group: String { case system, jApps }
    var group: Group
    var pid: Int
    var comm: String
    var cores: Double
    var approx: Bool
    var id: String { group.rawValue + String(pid) }
}

extension ProcsSnapshot {
    var readOnlyRows: [ReadOnlyUse] {
        systemTop.map { ReadOnlyUse(group: .system, pid: $0.pid, comm: $0.comm, cores: $0.cores, approx: $0.approx) }
            + jAppsTop.map { ReadOnlyUse(group: .jApps, pid: $0.pid, comm: $0.comm, cores: $0.cores, approx: $0.approx) }
    }
}

struct UseBar: View {
    let classes: ProcsSnapshot.Classes
    @Environment(\.accent) private var theme

    private func color(_ kind: String) -> Color {
        switch kind {
        case "inLine": return theme.color
        case "agentsOutside": return Look.alarm
        case "agentRuntime": return Look.warn
        case "jApps": return Look.label
        case "system": return Look.dim
        case "other": return Look.faint
        default: return Look.selected
        }
    }

    var body: some View {
        let slices = WhoUses.slices(classes)
        let fr = WhoUses.fractions(classes)
        GeometryReader { g in
            HStack(spacing: 1) {
                if let fr {
                    ForEach(Array(slices.enumerated()), id: \.element.id) { i, s in
                        if fr[i] > 0 { Rectangle().fill(color(s.kind)).frame(width: max(2, g.size.width * fr[i])) }
                    }
                }
            }
            .clipShape(RoundedRectangle(cornerRadius: 2))
        }
        .frame(height: 8)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("Where the cores go")
        .accessibilityValue(slices.filter { WhoUses.listed($0) }.map { "\($0.title) \(Shown.cores($0.cores))" }.joined(separator: ", "))
    }
}

struct WhoUsesSection: View {
    let procs: ProcsSnapshot
    let classes: ProcsSnapshot.Classes
    let now: Date
    let expanded: Bool
    let toggle: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 3) {
            Button(action: toggle) {
                VStack(alignment: .leading, spacing: 4) {
                    HStack(spacing: 8) {
                        Image(systemName: expanded ? "chevron.down" : "chevron.right").font(.system(size: 8, weight: .bold)).frame(width: 7)
                        Text("Who's using the Mac").font(Look.font(12, .medium))
                        Spacer(minLength: 4)
                        Text(Shown.cores(Double(procs.logicalCPUs) - classes.idle) + " busy")
                            .font(Look.number(11)).foregroundColor(Look.dim)
                    }
                    UseBar(classes: classes)
                }
                .foregroundColor(Look.label)
                .padding(.vertical, 6)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel("Who's using the Mac")
            .accessibilityValue(expanded ? "shown" : "hidden")
            if expanded { detail }
        }
        .padding(.horizontal, 12)
        .overlay(alignment: .bottom) { Hairline() }
    }

    @ViewBuilder private var detail: some View {
        VStack(alignment: .leading, spacing: 3) {
            ForEach(WhoUses.slices(classes).filter { WhoUses.listed($0) }) { s in
                line(s.title, Shown.corePhrase(s.cores))
            }
            let outside = WhoUses.outsideAgents(procs)
            if !outside.isEmpty { caption("Agents outside the line") }
            ForEach(outside) { a in agentLine(a) }
            let rows = procs.readOnlyRows
            if !rows.isEmpty { caption("Not yours to change") }
            ForEach(rows) { r in
                line(r.comm, (r.approx ? "~" : "") + Shown.corePhrase(r.cores), tag: r.group == .system ? "system" : "your app")
            }
        }
        .padding(.leading, 15).padding(.bottom, 8)
    }

    private func caption(_ s: String) -> some View {
        Text(s.uppercased()).font(.system(size: 9, weight: .semibold)).tracking(1).foregroundColor(Look.faint).padding(.top, 4)
    }

    private func line(_ a: String, _ b: String, tag: String? = nil) -> some View {
        HStack(spacing: 8) {
            Text(a).font(Look.font(11)).foregroundColor(Look.label).lineLimit(1).truncationMode(.middle)
            if let tag { Text(tag).font(Look.font(10)).foregroundColor(Look.dim) }
            Spacer(minLength: 4)
            Text(b).font(Look.number(11)).foregroundColor(Look.dim).lineLimit(1)
        }
        .accessibilityElement(children: .combine)
        .tip(HouseTips.full("\(a): \(b)"))
    }

    private func agentLine(_ a: ProcsSnapshot.Agent) -> some View {
        let outside = a.outsideCores ?? a.ungatedCPU / 100
        let top = a.top.filter { !$0.isAgentRuntime }.sorted { $0.cpu > $1.cpu }.prefix(2)
            .map { "\($0.count)× \($0.comm)" }.joined(separator: ", ")
        return HStack(spacing: 6) {
            Text(a.name).font(Look.font(11, .medium)).foregroundColor(Look.label).lineLimit(1).truncationMode(.middle).layoutPriority(2)
            if let s = a.session { Text(s).font(Look.number(10)).foregroundColor(Look.faint).lineLimit(1).fixedSize().layoutPriority(1) }
            if !a.reniced.isEmpty {
                StateChip(text: WhoUses.loweredWords(a, now: now), symbol: "arrow.down", tone: .quiet).tip(HouseTips.lowered(WhoUses.loweredDetail(a)))
            }
            Text(top).font(Look.font(11)).foregroundColor(Look.dim).lineLimit(1).truncationMode(.tail).layoutPriority(-1)
            Spacer(minLength: 4)
            Text(Shown.corePhrase(outside)).font(Look.number(11)).foregroundColor(Look.dim).lineLimit(1).fixedSize().layoutPriority(1)
        }
        .accessibilityElement(children: .combine)
        .tip(HouseTips.full("\(a.name): \(top), \(Shown.cores(outside)) cores outside the line"))
    }
}
