import SwiftUI

// THE POPOVER: pool used / total, load, what runs, the line, the agents (every process linked to its Claude session),
// and every lane with its three controls. It only shows what `cpu-guard status --json` and `procs --json` said and sends
// `lane set` / `pool set|auto` / `rule add`; it owns no state of the guard.

struct PopoverView: View {
    @ObservedObject var model: GuardModel
    @ObservedObject var agents: AgentsModel = .shared
    @ObservedObject private var customize = CustomizeCenter.shared
    @ObservedObject private var idle = IdleLanesState.shared
    @ObservedObject private var connect = ConnectModel.shared
    var showMenu: () -> Void = {}
    /// "Gate this": the status controller asks J first (an alert), then calls agents.gate.
    var gate: (GateRequest) -> Void = { _ in }
    @Environment(\.accent) private var theme
    @State private var contentHeight: CGFloat = 300

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            header.padding(.horizontal, 16).padding(.top, 14).padding(.bottom, 10)
            if connect.state.needsCard || connect.outcome != nil {
                ConnectCard(model: connect).padding(.horizontal, 16).padding(.bottom, 12)
            }
            hero.padding(.horizontal, 16).padding(.bottom, 14)
            Rule()
            ScrollView(.vertical, showsIndicators: true) {
                VStack(alignment: .leading, spacing: 16) {
                    part("running") { runningSection }
                    part("line") { lineSection }
                    part("agents") { agentsSection }
                    part("lanes") { lanesSection }
                }
                .padding(.horizontal, 16).padding(.vertical, 14)
                .background(GeometryReader { g in Color.clear.preference(key: ContentHeight.self, value: g.size.height) })
            }
            .frame(height: min(max(contentHeight, 60), 540))
            .onPreferenceChange(ContentHeight.self) { contentHeight = $0 }
            Rule()
            footer.padding(.horizontal, 16).padding(.vertical, 10)
        }
        .frame(width: 420)
        .background(Accent.base.color)
    }

    // MARK: header + hero

    private var header: some View {
        HStack(spacing: 8) {
            Text("CPU SAVIOR").font(.system(size: 11, weight: .bold)).tracking(1.6).foregroundColor(.secondary)
            if let h = model.status?.host, !h.isEmpty {
                Text(h).font(.system(size: 11)).foregroundColor(.secondary.opacity(0.7)).lineLimit(1)
            }
            Spacer()
            CustomizeButton("popover")
            IconButton(symbol: "arrow.clockwise", label: "Refresh") { model.refresh() }.tip(HouseTips.refresh)
            ReportButton().tip(HouseTips.report)
            IconButton(symbol: "ellipsis.circle", label: "More") { showMenu() }.tip(HouseTips.menu)
        }
    }

    private var hero: some View {
        let s = model.status
        let inUse = s?.coresInUse ?? 0
        let pool = model.pool
        return VStack(alignment: .leading, spacing: 10) {
            HStack(alignment: .firstTextBaseline, spacing: 6) {
                Text(s == nil ? "–" : "\(inUse)")
                    .font(.system(size: 40, weight: .bold, design: .monospaced))
                    .foregroundColor(model.running ? theme.color : .primary)
                    .accentGlow(HouseGlow.Full.litText, active: model.running)
                Text("/ \(s == nil ? "–" : String(pool))")
                    .font(.system(size: 20, weight: .semibold, design: .monospaced)).foregroundColor(.secondary)
                Text("cores in use").font(.system(size: 12)).foregroundColor(.secondary).padding(.leading, 4)
                Spacer()
                part("load") {
                    VStack(alignment: .trailing, spacing: 2) {
                        Text("LOAD").font(.system(size: 9, weight: .bold)).tracking(1.2).foregroundColor(.secondary)
                        Text(s?.loadText ?? "–").font(.system(size: 12, design: .monospaced)).foregroundColor(.primary)
                    }
                    .accessibilityElement(children: .combine)
                    .tip(HouseTips.load)
                }
            }
            part("bar") { CoreBar(inUse: inUse, pool: pool) }
            part("pool") { poolRow(enabled: s != nil, pool: pool) }
        }
    }

    private func poolRow(enabled: Bool, pool: Int) -> some View {
        HStack(spacing: 8) {
            Text("POOL").font(.system(size: 10, weight: .bold)).tracking(1.2).foregroundColor(.secondary)
            CoreStepper(value: pool, range: model.poolRange, unit: "cores") { model.setPool($0) }
                .disabled(!enabled)
                .tip(HouseTips.pool)
            PoolAutoButton(on: model.poolAuto, label: model.poolAutoLabel) { model.setPoolAuto() }
                .disabled(!enabled)
                .tip(HouseTips.poolAuto)
            Spacer()
        }
    }

    /// One part Customize can hide (area "popover").
    @ViewBuilder private func part<C: View>(_ id: String, @ViewBuilder _ content: @escaping () -> C) -> some View {
        if let s = customize.store("popover") { CustomizePart(store: s, id: id, content: content) }
    }

    // MARK: running

    private var runningSection: some View {
        let jobs = model.status?.running ?? []
        return VStack(alignment: .leading, spacing: 6) {
            SectionHead(title: "RUNNING", count: jobs.count, area: "running")
            if jobs.isEmpty {
                Empty(text: model.status == nil ? "No reading yet." : "Nothing running.")
            } else if let store = customize.store("running") {
                ForEach(jobs) { RunningRow(job: $0, now: model.now, store: store) }
            }
        }
    }

    // MARK: the line

    private var lineSection: some View {
        let q = (model.status?.queue ?? []).sorted { $0.position < $1.position }
        return VStack(alignment: .leading, spacing: 6) {
            SectionHead(title: "THE LINE", count: q.count, area: "line")
            if q.isEmpty {
                Empty(text: model.status == nil ? "No reading yet." : "No one in line.")
            } else if let store = customize.store("line") {
                ForEach(q) { WaitingRow(job: $0, now: model.now, store: store, reason: model.status?.reason($0)) }
            }
        }
    }

    // MARK: agents

    @ViewBuilder private var agentsSection: some View {
        if let store = customize.store("agents") {
            AgentsSection(agents: agents, store: store, gate: gate)
        }
    }

    // MARK: lanes

    private var lanesSection: some View {
        let lanes = model.status?.lanes ?? []
        return VStack(alignment: .leading, spacing: 6) {
            SectionHead(title: "LANES", count: lanes.count, area: "lanes")
            if lanes.isEmpty {
                Empty(text: model.status == nil ? "No reading yet." : "No lanes yet. One appears with its first job.")
            } else if let store = customize.store("lanes") {
                let (active, idleLanes) = GuardStatus.split(lanes)
                ForEach(active) { LaneRow(lane: $0, model: model, store: store) }
                if !idleLanes.isEmpty {
                    IdleLanesRow(count: idleLanes.count, state: idle)
                    if idle.expanded {
                        ForEach(idleLanes) { LaneRow(lane: $0, model: model, store: store) }
                    }
                }
            }
        }
    }

    // MARK: footer

    private var footer: some View {
        VStack(alignment: .leading, spacing: 6) {
            if let e = model.error {
                HStack(spacing: 6) {
                    Image(systemName: "exclamationmark.triangle.fill").foregroundColor(Look.alarm)
                    Text(e.short).foregroundColor(Look.alarm)
                    Text("Help › Show Log").foregroundColor(.secondary)
                }
                .font(.system(size: 11))
                .tip(HouseTips.inLog)
            }
            HStack {
                Text("Changes apply to the next job in. Running jobs keep going.")
                    .font(.system(size: 11)).foregroundColor(.secondary)
                Spacer()
                VersionLabel()
            }
        }
    }
}

// MARK: - rows

struct RunningRow: View {
    let job: GuardStatus.RunningJob
    let now: Date
    @ObservedObject var store: CustomizeStore
    @Environment(\.accent) private var theme

    var body: some View {
        HStack(spacing: 10) {
            Circle().fill(theme.color).frame(width: 7, height: 7).accentGlow(HouseGlow.Full.led, active: true)
            Text(job.lane).font(.system(size: 13, weight: .semibold)).lineLimit(1)
            ForEach(store.order.filter(store.shows), id: \.self) { id in
                Fact(text: fact(id), mono: id != "label")
            }
            Spacer(minLength: 0)
        }
        .padding(.vertical, 2)
        .accessibilityElement(children: .combine)
    }

    private func fact(_ id: String) -> String {
        switch id {
        case "label": return job.label.isEmpty ? "–" : job.label
        case "cores": return "\(job.cores) cores"
        case "time": return Elapsed.text(since: job.since, now: now)
        case "who": return job.who.isEmpty ? "–" : job.who
        case "ticket": return job.ticket
        case "pids": return job.pids.map(String.init).joined(separator: " ")
        default: return ""
        }
    }
}

struct WaitingRow: View {
    let job: GuardStatus.WaitingJob
    let now: Date
    @ObservedObject var store: CustomizeStore
    /// The status's words for why it waits ("load 12.4, limit 11"); nil = the job's own.
    var reason: String? = nil

    var body: some View {
        HStack(spacing: 10) {
            Text("\(job.position)").font(.system(size: 12, weight: .semibold, design: .monospaced))
                .foregroundColor(.secondary).frame(width: 18, alignment: .trailing)
            Text(job.lane).font(.system(size: 13, weight: .semibold)).lineLimit(1)
            ForEach(store.order.filter(store.shows), id: \.self) { id in
                if id == "why" {
                    HStack(spacing: 3) {
                        if job.blockedBy == "door closed" { Image(systemName: "lock.fill").font(.system(size: 9)) }
                        if job.blockedBy == "load" { Image(systemName: "gauge").font(.system(size: 9)) }
                        Text(reason ?? job.why)
                    }
                    .font(.system(size: 12)).foregroundColor(.secondary).lineLimit(1)
                } else {
                    Fact(text: fact(id), mono: id != "label")
                }
            }
            Spacer(minLength: 0)
        }
        .padding(.vertical, 2)
        .accessibilityElement(children: .combine)
    }

    private func fact(_ id: String) -> String {
        switch id {
        case "time": return Elapsed.text(since: job.since, now: now)
        case "label": return job.label.isEmpty ? "–" : job.label
        case "who": return job.who.isEmpty ? "–" : job.who
        case "ticket": return job.ticket
        default: return ""
        }
    }
}

struct LaneRow: View {
    let lane: GuardStatus.Lane
    @ObservedObject var model: GuardModel
    @ObservedObject var store: CustomizeStore
    @Environment(\.accent) private var theme

    var body: some View {
        HStack(spacing: 10) {
            VStack(alignment: .leading, spacing: 1) {
                Text(lane.name).font(.system(size: 13, weight: .semibold)).lineLimit(1).truncationMode(.middle)
                if store.shows("counts") {
                    Text("\(lane.running) running · \(lane.waiting) waiting")
                        .font(.system(size: 10, design: .monospaced)).foregroundColor(.secondary)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            if store.shows("cores") {
                CoreStepper(value: model.cores(lane), range: model.coresRange(), unit: nil) { model.setCores(lane.name, $0) }
                    .tip(HouseTips.cores)
            }
            if store.shows("priority") {
                Picker("Priority", selection: Binding(get: { model.priority(lane) }, set: { model.setPriority(lane.name, $0) })) {
                    ForEach(GuardStatus.Priority.allCases) { Text($0.title).tag($0) }
                }
                .pickerStyle(.menu).labelsHidden().controlSize(.small).frame(width: 84)
                .tip(HouseTips.priority)
            }
            if store.shows("door") {
                HStack(spacing: 4) {
                    Toggle("Door", isOn: Binding(get: { model.doorOpen(lane) }, set: { model.setDoor(lane.name, open: $0) }))
                        .toggleStyle(.switch).controlSize(.mini).labelsHidden().tint(theme.color)
                    Text(model.doorOpen(lane) ? "Open" : "Closed")
                        .font(.system(size: 11)).foregroundColor(model.doorOpen(lane) ? .secondary : theme.color)
                        .frame(width: 42, alignment: .leading)
                }
                .tip(HouseTips.door)
            }
        }
        .padding(.vertical, 3)
    }
}

/// The collapsed "Idle (n)" row under the active lanes. Click to show or hide the idle lanes.
struct IdleLanesRow: View {
    let count: Int
    @ObservedObject var state: IdleLanesState
    @Environment(\.accent) private var theme

    var body: some View {
        Button { state.toggle() } label: {
            HStack(spacing: 6) {
                Image(systemName: state.expanded ? "chevron.down" : "chevron.right")
                    .font(.system(size: 9, weight: .bold)).frame(width: 10)
                Text("Idle (\(count))").font(.system(size: 12, weight: .semibold))
                Spacer(minLength: 0)
            }
            .foregroundColor(state.expanded ? theme.color : .secondary)
            .padding(.vertical, 3)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel("Idle lanes, \(count)")
        .accessibilityValue(state.expanded ? "shown" : "hidden")
        .tip(HouseTips.idleLanes)
    }
}

// MARK: - small pieces

/// The lists' natural height: the popover grows with them up to a cap, then scrolls.
struct ContentHeight: PreferenceKey {
    static var defaultValue: CGFloat = 0
    static func reduce(value: inout CGFloat, nextValue: () -> CGFloat) { value = max(value, nextValue()) }
}

/// − n + : one CLI call per click. The value shown is the pending one until the CLI's answer comes back.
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
                .font(.system(size: 12, weight: .semibold, design: .monospaced))
                .foregroundColor(theme.color)
                .frame(minWidth: unit == nil ? 24 : 58)
            step("plus", value + 1, can: value < range.upperBound, name: "More cores")
        }
        .padding(.horizontal, 2).padding(.vertical, 1)
        .overlay(RoundedRectangle(cornerRadius: 6, style: .continuous).strokeBorder(theme.color.opacity(0.55), lineWidth: 1))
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
            Image(systemName: symbol).font(.system(size: 9, weight: .bold)).frame(width: 20, height: 18).contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .foregroundColor(can ? theme.color : .secondary.opacity(0.4))
        .disabled(!can)
        .accessibilityLabel(name)
    }
}

/// One cell per pool core; the cores in use are lit.
struct CoreBar: View {
    let inUse: Int
    let pool: Int
    @Environment(\.accent) private var theme

    var body: some View {
        HStack(spacing: 3) {
            ForEach(0..<max(pool, max(inUse, 1)), id: \.self) { i in
                let lit = i < inUse
                let over = i >= pool
                RoundedRectangle(cornerRadius: 2, style: .continuous)
                    .fill(lit ? (over ? Look.alarm : theme.color) : Color.white.opacity(0.07))
                    .frame(height: 8)
                    .accentGlow(HouseGlow.Full.led, active: lit)
            }
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("\(inUse) of \(pool) cores in use")
    }
}

/// Shows its content only while its field in `store` is on; follows the switch live.
struct CustomizePart<Content: View>: View {
    @ObservedObject var store: CustomizeStore
    let id: String
    @ViewBuilder let content: () -> Content
    var body: some View { if store.shows(id) { content() } }
}

struct SectionHead: View {
    let title: String
    let count: Int
    let area: String

    var body: some View {
        HStack(spacing: 6) {
            Text(title).font(.system(size: 10, weight: .bold)).tracking(1.4).foregroundColor(.secondary)
            Text("\(count)").font(.system(size: 10, weight: .semibold, design: .monospaced)).foregroundColor(.secondary.opacity(0.7))
            Spacer()
            CustomizeButton(area)
        }
    }
}

struct Fact: View {
    let text: String
    var mono = true
    var body: some View {
        Text(text).font(.system(size: 12, design: mono ? .monospaced : .default))
            .foregroundColor(.secondary).lineLimit(1).truncationMode(.tail)
    }
}

struct Empty: View {
    let text: String
    var body: some View { Text(text).font(.system(size: 12)).foregroundColor(.secondary.opacity(0.7)).padding(.vertical, 2) }
}

struct Rule: View {
    var body: some View { Rectangle().fill(Color.white.opacity(0.07)).frame(height: 1) }
}

struct IconButton: View {
    let symbol: String
    let label: String
    let action: () -> Void
    var body: some View {
        Button(action: action) {
            Image(systemName: symbol).font(.system(size: 13, weight: .medium)).frame(width: 24, height: 24).contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .foregroundColor(.secondary)
        .accessibilityLabel(label)
    }
}

// MARK: - Customize previews (one real row per area, drawn from the live status when there is one)

enum Previews {
    @MainActor static func row(for store: CustomizeStore, model: GuardModel) -> AnyView? {
        let s = model.status
        switch store.id {
        case "running":
            guard let j = s?.running.first ?? sampleRunning else { return nil }
            return AnyView(RunningRow(job: j, now: model.now, store: store))
        case "line":
            guard let j = s?.queue.first ?? sampleWaiting else { return nil }
            return AnyView(WaitingRow(job: j, now: model.now, store: store))
        case "lanes":
            let l = s?.lanes.first ?? GuardStatus.Lane(name: "Jtools", cores: 4, running: 1, waiting: 2)
            return AnyView(LaneRow(lane: l, model: model, store: store).disabled(true))
        case "agents":
            let a = AgentsModel.shared.agents.first ?? sampleAgent
            return AnyView(AgentRow(agent: a, hot: false, advice: nil, laneCores: AgentsModel.shared.laneCores(a.lane),
                                    expanded: false, store: store).disabled(true))
        default: return nil
        }
    }

    private static let sampleAgent = ProcsSnapshot.Agent(
        claudePid: 31515, folder: "~/dev/Jtools/Jtools", lane: "Jtools", cpu: 395, rssMB: 1800, procs: 12, gatedCPU: 380, ungatedCPU: 15,
        top: [.init(pid: 31515, comm: "claude", count: 1, cpu: 15, rssMB: 600, kind: "agent-runtime")])
    private static let sampleRunning: GuardStatus.RunningJob? = try? JSONDecoder().decode(GuardStatus.RunningJob.self, from: Data(
        #"{"ticket":"t-1","lane":"Jtools","who":"54a32719","label":"waf build","cores":4,"pids":[12345],"since":"2026-12-08T15:01:02-08:00"}"#.utf8))
    private static let sampleWaiting: GuardStatus.WaitingJob? = try? JSONDecoder().decode(GuardStatus.WaitingJob.self, from: Data(
        #"{"ticket":"t-2","lane":"Jtools","who":"7c21aa03","label":"waf test","position":1,"blocked_by":"lane busy","since":"2026-12-08T15:04:55-08:00"}"#.utf8))
}
