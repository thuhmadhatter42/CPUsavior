import SwiftUI

struct WorkRowView: View {
    let row: WorkRow
    @ObservedObject var model: GuardModel
    @ObservedObject var agents: AgentsModel
    @ObservedObject var store: CustomizeStore
    @ObservedObject var colors: CustomizeStore
    var expanded = false
    var toggle: () -> Void = {}
    var gate: (GateRequest) -> Void = { _ in }
    @Environment(\.accent) private var theme
    @State private var hover = false

    private var hot: Bool { row.agents.contains { agents.hot.contains($0.id) } }
    private var rowHeight: CGFloat { store.shows("roomy") ? 36 : 28 }
    private var changed: Bool {
        guard let job = row.running else { return false }
        return WorkRows.changedSinceStart(job, laneCores: model.cores(named: row.lane), pool: model.pool)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            line.frame(height: rowHeight)
            if expanded { details.padding(.leading, 20).padding(.bottom, 8) }
            if store.shows("waiting") {
                ForEach(row.extraJobs) {
                    WaitingSubRow(job: $0, now: model.now, reason: model.status?.reason($0), showsLabel: store.shows("label"))
                }
            }
        }
        .padding(.horizontal, 12)
        .background(background)
        .overlay(alignment: .bottom) { Rectangle().fill(Look.strokeRow).frame(height: 1) }
        .onHover { hover = $0 }
    }

    private var background: Color {
        if row.running != nil && colors.shows("tintrows") { return theme.color(0.06) }
        return hover ? Look.rowHover : .clear
    }

    private var line: some View {
        HStack(spacing: 8) {
            Button(action: toggle) {
                HStack(spacing: 8) {
                    StateDot(running: row.running != nil, waiting: row.head != nil)
                    Text(row.name).font(Look.font(12, .medium)).foregroundColor(Look.text)
                        .lineLimit(1).truncationMode(.middle)
                        .layoutPriority(1)
                    if hot { HotBadge() }
                    if changed { ChangedBadge() }
                    if let h = row.head { WhyLabel(job: h, reason: model.status?.reason(h)) }
                    ForEach(store.order.filter(store.shows), id: \.self) { fact($0) }
                    Spacer(minLength: 4)
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel(spoken)
            .accessibilityValue(expanded ? "details shown" : "details hidden")
            .tip(HouseTips.agent)
            if row.hasControls { LaneControls(lane: row.lane, model: model, store: store) }
        }
    }

    private var spoken: String {
        var s = row.name
        if row.running != nil { s += ", running" } else if let h = row.head { s += ", waiting, number \(h.position)" }
        if hot { s += ", hot" }
        if changed { s += ", settings changed since it started" }
        return s
    }

    @ViewBuilder private func fact(_ id: String) -> some View {
        switch id {
        case "cpu":
            if !row.agents.isEmpty {
                HStack(spacing: 2) {
                    Image(systemName: "cpu").font(.system(size: 9))
                    Text(String(format: "%.1f", row.cpu / 100)).font(Look.number(11, .medium))
                }
                .foregroundColor(hot ? Look.alarm : Look.label)
                .fixedSize()
                    .tip(HouseTips.agentCPU(outside: row.agents.reduce(0) { $0 + $1.ungatedCPU },
                                            inside: row.agents.reduce(0) { $0 + $1.gatedCPU }, laneCores: model.cores(named: row.lane)))
            }
        case "time":
            if let since = row.running?.since ?? row.head?.since { Fact(text: Elapsed.short(since: since, now: model.now)) }
        case "label":
            if let l = row.running?.label ?? row.head?.label, !l.isEmpty { Fact(text: l, mono: false) }
        case "memory": if !row.agents.isEmpty { Fact(text: ProcText.memory(row.rssMB)) }
        case "procs": if !row.agents.isEmpty { Fact(text: "\(row.procs)p") }
        case "who": if let w = row.running?.who ?? row.head?.who, !w.isEmpty { Fact(text: w) }
        case "ticket": if let t = row.running?.ticket ?? row.head?.ticket { Fact(text: t) }
        default: EmptyView()
        }
    }

    private var details: some View {
        VStack(alignment: .leading, spacing: 4) {
            if let j = row.running {
                DetailLine(label: "Running", value: j.label.isEmpty ? "–" : j.label)
                DetailLine(label: "Started with", value: "\(j.cores) cores")
            } else if let h = row.head {
                DetailLine(label: "Waiting", value: h.label.isEmpty ? "–" : h.label)
            }
            if store.shows("folder") {
                ForEach(row.agents) { a in DetailLine(label: "Folder", value: ProcText.tail(a.folder)) }
            }
            ForEach(row.agents) { a in
                AgentDetails(agent: a, hot: agents.hot.contains(a.id), advice: agents.hot.contains(a.id) ? agents.advice(a) : nil,
                             gating: agents.advice(a).map { agents.gating.contains($0.comm) } ?? false,
                             gateError: agents.advice(a).flatMap { agents.gateError[$0.comm] }, gate: gate)
            }
            if row.agents.isEmpty && row.running == nil && row.head == nil { Empty(text: "Nothing more to show.") }
        }
    }
}

struct StateDot: View {
    let running: Bool
    let waiting: Bool
    @Environment(\.accent) private var theme

    var body: some View {
        Group {
            if running {
                Circle().fill(theme.color).accentGlow(HouseGlow.Full.led, active: true)
            } else if waiting {
                Circle().strokeBorder(Look.dim, lineWidth: 1.5)
            } else {
                Circle().fill(Look.faint)
            }
        }
        .frame(width: 7, height: 7)
        .accessibilityHidden(true)
    }
}

struct ChangedBadge: View {
    static let words = "Changes applied to a worker that is already running will take effect on their next run."

    var body: some View {
        Image(systemName: "exclamationmark.circle")
            .font(.system(size: 11, weight: .medium))
            .foregroundColor(Look.warn)
            .hoverCard(edge: .top) {
                Text(ChangedBadge.words).font(Look.font(11)).foregroundColor(Look.label)
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(width: 230, alignment: .leading)
                    .padding(10).background(Look.panel)
            }
            .accessibilityLabel("Settings changed")
            .accessibilityValue(ChangedBadge.words)
    }
}

struct WhyLabel: View {
    let job: GuardStatus.WaitingJob
    let reason: String?

    var body: some View {
        HStack(spacing: 3) {
            Text("#\(job.position)").font(Look.number(11, .medium)).foregroundColor(Look.label)
            if job.blockedBy == "door closed" { Image(systemName: "lock.fill").font(.system(size: 9)) }
            if job.blockedBy == "load" { Image(systemName: "gauge").font(.system(size: 9)) }
            Text(reason ?? job.why).font(Look.font(11)).lineLimit(1)
        }
        .foregroundColor(Look.dim)
    }
}

struct WaitingSubRow: View {
    let job: GuardStatus.WaitingJob
    let now: Date
    var reason: String?
    var showsLabel = false

    var body: some View {
        HStack(spacing: 8) {
            Rectangle().fill(Look.strokeStrong).frame(width: 1, height: 14).padding(.leading, 3)
            WhyLabel(job: job, reason: reason)
            if showsLabel && !job.label.isEmpty { Fact(text: job.label, mono: false) }
            Spacer(minLength: 4)
            Fact(text: Elapsed.short(since: job.since, now: now))
        }
        .frame(height: 22)
        .accessibilityElement(children: .combine)
    }
}

struct LaneControls: View {
    let lane: String
    @ObservedObject var model: GuardModel
    @ObservedObject var store: CustomizeStore

    var body: some View {
        HStack(spacing: 6) {
            if store.shows("cores"), let n = model.cores(named: lane) {
                CoreStepper(value: n, range: model.coresRange(), unit: nil) { model.setCores(lane, $0) }.tip(HouseTips.cores)
            }
            if store.shows("priority") {
                PriorityMenu(value: model.priority(named: lane)) { model.setPriority(lane, $0) }
            }
            if store.shows("door") {
                DoorButton(open: model.doorOpen(named: lane)) { model.setDoor(lane, open: $0) }
            }
        }
        .fixedSize()
    }
}

struct PriorityMenu: View {
    let value: GuardStatus.Priority
    let set: (GuardStatus.Priority) -> Void

    var body: some View {
        Button { set(value.next) } label: {
            Image(systemName: value.symbol).font(.system(size: 10, weight: .semibold))
                .foregroundColor(value == .normal ? Look.dim : Look.label)
                .frame(width: 22, height: 22)
                .background(RoundedRectangle(cornerRadius: 5).fill(Look.control))
                .overlay(RoundedRectangle(cornerRadius: 5).strokeBorder(Look.strokeStrong))
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .contextMenu {
            ForEach(GuardStatus.Priority.allCases) { p in Button(p.title) { set(p) } }
        }
        .tip(HouseTips.priority)
        .accessibilityLabel("Priority")
        .accessibilityValue(value.title)
    }
}

struct DoorButton: View {
    let open: Bool
    let set: (Bool) -> Void
    @Environment(\.accent) private var theme

    var body: some View {
        Button { set(!open) } label: {
            Image(systemName: open ? "lock.open" : "lock.fill").font(.system(size: 10, weight: .semibold))
                .foregroundColor(open ? Look.dim : theme.color)
                .frame(width: 22, height: 22)
                .background(RoundedRectangle(cornerRadius: 5).fill(open ? Look.control : theme.color(0.16)))
                .overlay(RoundedRectangle(cornerRadius: 5).strokeBorder(open ? Look.strokeStrong : theme.color(0.6)))
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .tip(HouseTips.door)
        .accessibilityLabel("Door")
        .accessibilityValue(open ? "open, new jobs may start" : "closed, new jobs wait in line")
    }
}

struct CoreStepper: View {
    let value: Int
    let range: ClosedRange<Int>
    let unit: String?
    let set: (Int) -> Void
    @Environment(\.accent) private var theme
    @Environment(\.isEnabled) private var enabled

    var body: some View {
        HStack(spacing: 0) {
            step("minus", value - 1, can: value > range.lowerBound, name: "Fewer cores")
            Text(unit.map { "\(value) \($0)" } ?? "\(value)")
                .font(Look.number(11, .medium))
                .foregroundColor(Look.text)
                .fixedSize()
                .frame(minWidth: 16)
            step("plus", value + 1, can: value < range.upperBound, name: "More cores")
        }
        .frame(height: 22)
        .background(RoundedRectangle(cornerRadius: 5).fill(Look.control))
        .overlay(RoundedRectangle(cornerRadius: 5).strokeBorder(Look.strokeStrong))
        .fixedSize()
        .opacity(enabled ? 1 : 0.4)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("Cores")
        .accessibilityValue("\(value)")
        .accessibilityAdjustableAction { dir in
            switch dir {
            case .increment: if value < range.upperBound { set(value + 1) }
            case .decrement: if value > range.lowerBound { set(value - 1) }
            @unknown default: break
            }
        }
    }

    private func step(_ symbol: String, _ to: Int, can: Bool, name: String) -> some View {
        Button { set(to) } label: {
            Image(systemName: symbol).font(.system(size: 8, weight: .bold)).frame(width: 18, height: 22).contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .foregroundColor(can ? theme.color : Look.faint)
        .disabled(!can)
        .accessibilityLabel(name)
    }
}

struct LanesPanel: View {
    let lanes: [GuardStatus.Lane]
    @ObservedObject var model: GuardModel
    @ObservedObject var store: CustomizeStore
    let back: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: 6) {
                Button(action: back) {
                    HStack(spacing: 4) {
                        Image(systemName: "chevron.left").font(.system(size: 10, weight: .semibold))
                        Text("Lanes and pool").font(Look.font(12, .medium))
                    }
                    .foregroundColor(Look.text)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .keyboardShortcut(.cancelAction)
                Spacer()
            }
            .frame(height: 32).padding(.horizontal, 12)
            Hairline()
            PoolRow(model: model).padding(.horizontal, 12).frame(height: 36)
            Hairline()
            if lanes.isEmpty {
                Empty(text: "No idle lanes. Every lane is on the main view.").padding(12)
            } else {
                ForEach(lanes) { l in
                    HStack(spacing: 8) {
                        StateDot(running: false, waiting: false)
                        Text(l.name).font(Look.font(12, .medium)).foregroundColor(Look.label).lineLimit(1).truncationMode(.middle)
                        Spacer(minLength: 4)
                        LaneControls(lane: l.name, model: model, store: store)
                    }
                    .padding(.horizontal, 12).frame(height: 28)
                    .overlay(alignment: .bottom) { Hairline() }
                }
            }
        }
    }
}

struct PoolRow: View {
    @ObservedObject var model: GuardModel

    var body: some View {
        HStack(spacing: 8) {
            Text("Pool").font(Look.font(11)).foregroundColor(Look.dim)
            CoreStepper(value: model.pool, range: model.poolRange, unit: "cores") { model.setPool($0) }
                .disabled(model.status == nil)
                .tip(HouseTips.pool)
            PoolAutoButton(on: model.poolAuto, label: model.poolAutoLabel) { model.setPoolAuto() }
                .disabled(model.status == nil)
                .tip(HouseTips.poolAuto)
            Spacer(minLength: 0)
        }
    }
}

extension GuardStatus.Priority {
    var symbol: String {
        switch self {
        case .high: return "arrow.up"
        case .normal: return "minus"
        case .low: return "arrow.down"
        }
    }

    var next: GuardStatus.Priority {
        switch self {
        case .high: return .normal
        case .normal: return .low
        case .low: return .high
        }
    }
}
