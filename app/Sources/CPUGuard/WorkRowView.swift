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
    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            line.frame(height: rowHeight)
            ForEach(row.moreRunning) { runningLine($0) }
            if expanded { details.padding(.leading, 20).padding(.bottom, 8) }
            if store.shows("waiting") {
                ForEach(row.extraJobs) {
                    WaitingSubRow(job: $0, now: model.now, reason: JobText.headReason(model.status, $0, now: model.now), showsLabel: store.shows("label"))
                }
            }
        }
        .padding(.horizontal, 12)
        .background(background)
        .overlay(alignment: .bottom) { Rectangle().fill(Look.strokeRow).frame(height: 1) }
        .onHover { hover = $0 }
    }

    private var background: Color {
        if !row.running.isEmpty && colors.shows("tintrows") { return theme.color(0.06) }
        return hover ? Look.rowHover : .clear
    }

    private var line: some View {
        HStack(spacing: 8) {
            Button(action: toggle) {
                HStack(spacing: 8) {
                    ActivityRing(state: row.activity)
                    if row.lead.flatMap({ JobText.idleChip($0, now: model.now) }) == nil {
                        name.layoutPriority(3)
                        if hot { HotBadge() }
                        if row.lead?.coresChanged == true { ChangedBadge() }
                        FitRow(items: lineItems)
                    } else {
                        FitRow(lead: FitItem("name", floor: Self.shortest(row.name)) { name }, items: badgeItems + lineItems,
                               always: badgeItems.count, keep: JobChip.Kind.idle.rawValue)
                    }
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

    private func runningLine(_ job: GuardStatus.RunningJob) -> some View {
        HStack(spacing: 8) {
            ActivityRing(state: .working).frame(width: 12).padding(.leading, -4)
            if job.coresChanged == true { ChangedBadge() }
            FitRow(items: chipItems(job) + WorkRows.furtherFacts(job, shown: store.order.filter(store.shows)).map { factItem($0, job) })
        }
        .frame(height: 22)
        .accessibilityElement(children: .combine)
        .accessibilityLabel(spokenJob(job))
    }

    static func shortest(_ name: String) -> CGFloat {
        let kept = name.count <= 8 ? name : "\(name.prefix(4))…\(name.suffix(4))"
        return (kept as NSString).size(withAttributes: [.font: NSFont.systemFont(ofSize: 12, weight: .medium)]).width.rounded(.up) + 2
    }

    private var name: some View {
        Text(row.name).font(Look.font(12, .medium)).foregroundColor(Look.text).lineLimit(1).truncationMode(.middle)
    }

    private var badgeItems: [FitItem] {
        var items: [FitItem] = []
        if hot { items.append(FitItem("hot") { HotBadge() }) }
        if row.lead?.coresChanged == true { items.append(FitItem("changed") { ChangedBadge() }) }
        return items
    }

    private var lineItems: [FitItem] {
        var items: [FitItem] = []
        if let j = row.lead { items += chipItems(j) }
        if let h = row.head {
            items.append(FitItem("why", floor: 60) { WhyLabel(job: h, reason: JobText.headReason(model.status, h, now: model.now)) })
        }
        return items + store.order.filter(store.shows).map { factItem($0, row.lead) }
    }

    private func chipItems(_ job: GuardStatus.RunningJob) -> [FitItem] {
        JobChip.Kind.allCases.map { kind in
            FitItem(kind.rawValue, floor: kind == .polling || kind == .idle ? nil : 60) { JobChip(kind: kind, job: job, status: model.status, now: model.now) }
        }
    }

    private func factItem(_ id: String, _ job: GuardStatus.RunningJob?) -> FitItem {
        let cuts = id == "label" || id == "use"
        return FitItem(id, floor: cuts ? 60 : nil, cap: id == "label" ? 160 : nil) { fact(id, job) }
    }

    private func spokenChips(_ job: GuardStatus.RunningJob) -> String {
        JobText.chipWords(job, status: model.status, namesMac: store.shows("mac"), now: model.now).map { ", " + $0 }.joined()
    }

    private func spokenJob(_ job: GuardStatus.RunningJob) -> String {
        var s = "\(row.name), also running \(job.ticket)"
        if !job.label.isEmpty { s += ", \(job.label)" }
        s += spokenChips(job)
        if let words = job.useWords { s += ", \(words)" }
        if job.coresChanged == true { s += ", settings changed since it started" }
        return s
    }

    private var spoken: String {
        var s = row.name
        s += ", \(row.activity.words)"
        if row.running.count > 1 { s += ", \(Shown.count(row.running.count)) jobs" }
        if let h = row.head { s += ", number \(h.position), \(model.status?.reason(h) ?? h.why)" }
        if let j = row.lead { s += spokenChips(j) }
        if let words = row.lead?.useWords { s += ", \(words)" }
        if hot { s += ", hot" }
        if row.lead?.coresChanged == true { s += ", settings changed since it started" }
        return s
    }

    @ViewBuilder private func fact(_ id: String, _ job: GuardStatus.RunningJob?) -> some View {
        switch id {
        case "use":
            if let j = job { UseFact(job: j, withRam: store.shows("size")) }
        case "mac":
            if let j = job { MacFact(job: j, status: model.status) }
        case "cpu":
            if !row.agents.isEmpty {
                HStack(spacing: 2) {
                    Image(systemName: "cpu").font(.system(size: 9))
                    Text(Shown.cores(row.cpu / 100)).font(Look.number(11, .medium))
                }
                .foregroundColor(hot ? Look.alarm : Look.label)
                .fixedSize()
                    .tip(HouseTips.agentCPU(outside: row.agents.reduce(0) { $0 + $1.ungatedCPU },
                                            inside: row.agents.reduce(0) { $0 + $1.gatedCPU }, laneCores: model.cores(named: row.lane)))
            }
        case "time":
            if let since = job?.since ?? row.head?.since { Fact(text: Elapsed.short(since: since, now: model.now)) }
        case "label":
            if let l = job?.label ?? row.head?.label, !l.isEmpty { Fact(text: l, mono: false) }
        case "memory": if !row.agents.isEmpty { Fact(text: Shown.memoryMB(row.rssMB)) }
        case "procs": if !row.agents.isEmpty { Fact(text: "\(Shown.count(row.procs))p") }
        case "who": if let w = job?.who ?? row.head?.who, !w.isEmpty { Fact(text: w) }
        case "ticket": if let t = job?.ticket ?? row.head?.ticket { Fact(text: t) }
        default: EmptyView()
        }
    }

    private var details: some View {
        VStack(alignment: .leading, spacing: 4) {
            ForEach(row.running) { runningDetails($0, named: row.running.count > 1) }
            if let h = row.head {
                DetailLine(label: "Waiting", value: h.label.isEmpty ? "–" : h.label)
                if let held = JobText.heldUp(model.status, h) { DetailLine(label: "Held up", value: held) }
            }
            if let h = row.head, let o = h.offload { DetailLine(label: "Other Mac", value: o == "eligible" ? "may run there" : o) }
            if store.shows("folder") {
                ForEach(row.agents) { a in DetailLine(label: "Folder", value: ProcText.tail(a.folder)) }
            }
            ForEach(row.agents) { a in
                AgentDetails(agent: a, hot: agents.hot.contains(a.id), advice: agents.hot.contains(a.id) ? agents.advice(a) : nil,
                             gating: agents.advice(a).map { agents.gating.contains($0.comm) } ?? false,
                             gateError: agents.advice(a).flatMap { agents.gateError[$0.comm] }, gate: gate)
            }
            if row.agents.isEmpty && row.running.isEmpty && row.head == nil { Empty(text: "Nothing more to show.") }
        }
    }

    @ViewBuilder private func runningDetails(_ j: GuardStatus.RunningJob, named: Bool) -> some View {
        if named { DetailLine(label: "Ticket", value: j.ticket) }
        DetailLine(label: "Running", value: j.label.isEmpty ? "–" : j.label)
        DetailLine(label: "Started with", value: "\(j.remote?.cores ?? j.cores) cores")
        if j.remote == nil, let use = j.useText { DetailLine(label: "Using now", value: use + (j.starting == true ? ", starting" : "")) }
        if let end = JobText.endsIn(j, now: model.now) { DetailLine(label: "Expected to end", value: end) }
        if let r = j.remote {
            DetailLine(label: "Away on", value: JobText.chip(for: j, status: model.status)?.text ?? MacNames.peer(r.peer))
            DetailLine(label: "Stage", value: JobText.phase(r))
            if let t = JobText.timing(r) { DetailLine(label: "Time", value: t) }
        }
        if let s = JobText.sharesLine(j) { DetailLine(label: "Tools", value: s) }
        if let g = j.memNeedGB, Shown.valid(g, .gb) != nil {
            DetailLine(label: "RAM", value: "\(Shown.gb(g)), \(JobText.sourceWords(j.memSource))")
        }
        if let idle = JobText.idleSentence(j, now: model.now) {
            Text(idle).font(Look.font(11)).foregroundColor(Look.label).fixedSize(horizontal: false, vertical: true)
        }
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

    static func symbol(_ blockedBy: String) -> String? {
        switch blockedBy {
        case "door closed": return "lock.fill"
        case "load": return "gauge"
        case "disk", "disk job": return "internaldrive"
        default: return nil
        }
    }

    var body: some View {
        HStack(spacing: 3) {
            Text("#\(Shown.count(job.position))").font(Look.number(11, .medium)).foregroundColor(Look.label)
            Text("·").font(Look.font(11))
            if let symbol = Self.symbol(job.blockedBy) { Image(systemName: symbol).font(.system(size: 9)) }
            Text(reason ?? job.why).font(Look.font(11)).lineLimit(1).truncationMode(.tail)
        }
        .foregroundColor(Look.dim)
        .tip(HouseTips.waiting(position: job.position, reason: reason ?? job.why))
    }
}

struct WaitingSubRow: View {
    let job: GuardStatus.WaitingJob
    let now: Date
    var reason: String?
    var showsLabel = false

    var body: some View {
        HStack(spacing: 8) {
            ActivityRing(state: .needsYou).frame(width: 12).padding(.leading, -4)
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
            if store.shows("mem") {
                MemStepper(value: model.memGB(named: lane), total: model.status?.memTotalGB) { model.setMem(lane, $0) }.tip(HouseTips.mem)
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
    let engineValue: Int
    let range: ClosedRange<Int>
    let unit: String?
    var step = 1
    let set: (Int) -> Void
    @Environment(\.accent) private var theme
    @Environment(\.isEnabled) private var enabled

    init(value: Int, range: ClosedRange<Int>, unit: String?, step: Int = 1, set: @escaping (Int) -> Void) {
        self.engineValue = value
        self.range = range
        self.unit = unit
        self.step = step
        self.set = set
    }

    static func stepTarget(_ value: Int, in range: ClosedRange<Int>, by delta: Int) -> Int? {
        StepRule.target(value, in: range, by: delta)
    }

    static func display(_ value: Int, range: ClosedRange<Int>, unit: String?) -> (text: String, outside: Bool) {
        let shown = unit.map { "\(Shown.count(value)) \($0)" } ?? Shown.count(value)
        guard !range.contains(value) else { return (shown, false) }
        let above = value > range.upperBound
        let limit = above ? range.upperBound : range.lowerBound
        let limitText = unit.map { "\(Shown.count(limit)) \($0)" } ?? Shown.count(limit)
        return (StepRule.label(shown, above: above, limit: limitText), true)
    }

    private var shown: (text: String, outside: Bool) {
        let d = Self.display(engineValue, range: range, unit: unit)
        if d.outside { StepRule.note("cores", d.text, limit: "\(range.lowerBound)...\(range.upperBound)") }
        return d
    }

    var body: some View {
        let value = engineValue
        let display = shown
        return HStack(spacing: 0) {
            stepButton("minus", Self.stepTarget(value, in: range, by: -step), name: "Fewer cores")
            Text(display.text)
                .font(Look.number(11, .medium))
                .foregroundColor(display.outside ? Look.warn : Look.text)
                .fixedSize()
                .frame(minWidth: 16)
            stepButton("plus", Self.stepTarget(value, in: range, by: step), name: "More cores")
        }
        .frame(height: 22)
        .background(RoundedRectangle(cornerRadius: 5).fill(Look.control))
        .overlay(RoundedRectangle(cornerRadius: 5).strokeBorder(Look.strokeStrong))
        .fixedSize()
        .opacity(enabled ? 1 : 0.4)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("Cores")
        .accessibilityValue(display.text)
        .accessibilityAdjustableAction { dir in
            switch dir {
            case .increment: if let to = Self.stepTarget(value, in: range, by: step) { set(to) }
            case .decrement: if let to = Self.stepTarget(value, in: range, by: -step) { set(to) }
            @unknown default: break
            }
        }
    }

    private func stepButton(_ symbol: String, _ to: Int?, name: String) -> some View {
        Button { if let to { set(to) } } label: {
            Image(systemName: symbol).font(.system(size: 8, weight: .bold)).frame(width: 18, height: 22).contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .foregroundColor(to == nil ? Look.faint : theme.color)
        .disabled(to == nil)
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
                        ActivityRing(state: .idle)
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
