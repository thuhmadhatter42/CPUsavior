import SwiftUI

struct PopoverView: View {
    static let width: CGFloat = 380
    static let listCap: CGFloat = 420

    @ObservedObject var model: GuardModel
    @ObservedObject var agents: AgentsModel = .shared
    @ObservedObject var machine: MachineModel = .shared
    @ObservedObject var prefs: AppPrefs = .shared
    @ObservedObject private var customize = CustomizeCenter.shared
    @ObservedObject private var connect = ConnectModel.shared
    var showMenu: () -> Void = {}
    var gate: (GateRequest) -> Void = { _ in }
    @State private var contentHeight: CGFloat = 200
    @State private var lanesOpen = false
    @State private var open: Set<String> = []
    @State private var otherOpen = false
    @State private var whoOpen = false

    var body: some View {
        if let display = customize.store("display"), let rows = customize.store("rows"), let colors = customize.store("colors"),
           let presets = customize.store("presets"), let links = customize.store("links") {
            content(display: display, rows: rows, colors: colors, presets: presets, links: links)
        }
    }

    private func content(display: CustomizeStore, rows: CustomizeStore, colors: CustomizeStore, presets: CustomizeStore,
                         links: CustomizeStore) -> some View {
        let built = WorkRows.build(status: model.status, agents: agents.agents)
        return VStack(alignment: .leading, spacing: 0) {
            Header(model: model, presets: presets, showMenu: showMenu)
            if connect.state.needsCard || connect.outcome != nil {
                ConnectCard(model: connect).padding(12)
            }
            RingsStrip(machine: machine, display: display, colors: colors, prefs: prefs, status: model.status, procs: agents.snapshot)
                .padding(.top, 14).padding(.bottom, 12)
            GuardStrip(model: model, display: display, links: links).padding(.horizontal, 12).padding(.bottom, 10)
            Hairline()
            if lanesOpen {
                LanesPanel(lanes: built.hiddenLanes, model: model, store: rows) { lanesOpen = false }
            } else {
                list(built.rows, display: display, rows: rows, colors: colors)
            }
            Hairline()
            Footer(model: model, upkeep: UpkeepModel.shared, idle: built.hiddenLanes.count, lanesOpen: lanesOpen) { lanesOpen.toggle() }
        }
        .frame(width: Self.width)
        .background(Look.bg)
    }

    private func list(_ items: [WorkRow], display: CustomizeStore, rows: CustomizeStore, colors: CustomizeStore) -> some View {
        ScrollView(.vertical, showsIndicators: true) {
            VStack(alignment: .leading, spacing: 0) {
                if items.isEmpty {
                    Empty(text: model.status == nil ? "No reading yet." : "Nothing running or waiting.").padding(12)
                }
                ForEach(items) { r in
                    WorkRowView(row: r, model: model, agents: agents, store: rows, colors: colors, expanded: open.contains(r.id),
                                toggle: { if open.contains(r.id) { open.remove(r.id) } else { open.insert(r.id) } }, gate: gate)
                }
                if display.shows("other"), let p = agents.snapshot, let classes = p.classes {
                    WhoUsesSection(procs: p, classes: classes, now: model.now, expanded: whoOpen) { whoOpen.toggle() }
                } else if display.shows("other"), let other = agents.snapshot?.other, !other.isEmpty {
                    OtherRow(other: other, expanded: otherOpen) { otherOpen.toggle() }
                }
                if agents.unsupported {
                    Empty(text: "This cpu-guard has no process view. Connect to Claude Code to update it.").padding(12)
                } else if let e = agents.error {
                    StaleNote(error: e).padding(12)
                }
            }
            .background(GeometryReader { g in Color.clear.preference(key: ContentHeight.self, value: g.size.height) })
        }
        .frame(height: min(max(contentHeight, 44), Self.listCap))
        .onPreferenceChange(ContentHeight.self) { contentHeight = $0 }
    }
}

struct Header: View {
    @ObservedObject var model: GuardModel
    @ObservedObject var presets: CustomizeStore
    let showMenu: () -> Void

    var body: some View {
        HStack(spacing: 4) {
            Text(House.appName).font(Look.font(13, .medium)).foregroundColor(Look.text)
            Spacer(minLength: 8)
            if presets.shows("chips") { PresetChips(center: .shared) }
            IconButton(symbol: "arrow.clockwise", label: "Refresh") { model.refresh() }.tip(HouseTips.refresh)
            IconButton(symbol: "exclamationmark.bubble", label: "Report") { ReportCenter.shared.open() }.tip(HouseTips.report)
            CustomizeButton("display")
            IconButton(symbol: "ellipsis", label: "More") { showMenu() }.tip(HouseTips.menu)
        }
        .padding(.leading, 12).padding(.trailing, 8)
        .frame(height: 36)
        .background(Look.bar)
        .overlay(alignment: .bottom) { Rectangle().fill(Look.stroke).frame(height: 1) }
    }
}

struct PresetChips: View {
    @ObservedObject var center: CustomizeCenter
    @Environment(\.accent) private var theme

    var body: some View {
        let active = center.stores.first?.entry.active
        HStack(spacing: 2) {
            ForEach(Array(CustomizeEntry.presets.enumerated()), id: \.element) { i, p in
                let on = active == p
                Button { Task { for s in center.stores { await s.choosePreset(p) } } } label: {
                    Text("P\(i + 1)").font(Look.number(10, .medium))
                        .foregroundColor(on ? Look.text : Look.dim)
                        .frame(width: 24, height: 20)
                        .background(Look.pill.fill(on ? theme.color(0.16) : Color.clear))
                        .overlay(Look.pill.strokeBorder(on ? theme.color(0.7) : Look.stroke))
                        .contentShape(Look.pill)
                }
                .buttonStyle(.plain)
                .tip(HouseTips.presetChip)
                .accessibilityLabel("Preset \(i + 1)")
                .accessibilityAddTraits(on ? .isSelected : [])
            }
        }
        .padding(.trailing, 4)
    }
}

struct GuardStrip: View {
    @ObservedObject var model: GuardModel
    @ObservedObject var display: CustomizeStore
    @ObservedObject var links: CustomizeStore
    @Environment(\.accent) private var theme

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            if display.shows("cores") {
                HStack(spacing: 8) {
                    Text("Guard").font(Look.font(11)).foregroundColor(Look.dim)
                    CoreBar(inUse: model.status?.litCores(pool: model.pool), pool: model.pool, booked: model.status?.coresInUse)
                    Text(model.status.map { $0.inUseText(pool: model.pool) } ?? "–/–")
                        .font(Look.number(11, .medium))
                        .foregroundColor(model.running ? theme.color : Look.label)
                        .fixedSize()
                    if links.shows("strip"), let free = JobText.linkedFree(model.status), free > 0 {
                        Text("+ \(Shown.count(free)) free").font(Look.number(11)).foregroundColor(Look.dim).fixedSize()
                    }
                }
                .tip(HouseTips.guardCores)
            }
            PeerStrip(status: model.status, links: links)
            if display.shows("pool") { PoolRow(model: model) }
            if display.shows("load"), let l = model.status?.load, l.count >= 3 {
                HStack(spacing: 10) {
                    Text("Load").font(Look.font(11)).foregroundColor(Look.dim)
                    ForEach(Array(zip(["1m", "5m", "15m"], l.prefix(3))), id: \.0) { k, v in
                        HStack(spacing: 3) {
                            Text(k).font(Look.font(10)).foregroundColor(Look.faint)
                            Text(Shown.load(v)).font(Look.number(11)).foregroundColor(Look.label)
                        }
                    }
                    Spacer(minLength: 0)
                }
                .tip(HouseTips.load)
            }
        }
    }
}

struct Footer: View {
    @ObservedObject var model: GuardModel
    @ObservedObject var upkeep: UpkeepModel
    let idle: Int
    let lanesOpen: Bool
    let toggle: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            if let e = model.error {
                HStack(spacing: 6) {
                    Image(systemName: "exclamationmark.triangle.fill").foregroundColor(Look.alarm)
                    Text(e.short).foregroundColor(Look.alarm)
                    Text("Help › Show Log").foregroundColor(Look.dim)
                }
                .font(Look.font(11))
                .padding(.horizontal, 12).padding(.top, 6)
                .tip(HouseTips.inLog)
            }
            if let line = upkeep.problemLine {
                HStack(spacing: 6) {
                    Image(systemName: "exclamationmark.triangle.fill").foregroundColor(Look.warn)
                    Text(line).foregroundColor(Look.warn)
                }
                .font(Look.font(11))
                .padding(.horizontal, 12).padding(.top, 6)
                .tip(HouseTips.inLog)
            }
            if let leak = JobText.leakLine(model.status) {
                Text(leak).font(Look.font(11)).foregroundColor(Look.dim).lineLimit(2)
                    .padding(.horizontal, 12).padding(.top, 6).tip(HouseTips.full(leak))
            }
            HStack(spacing: 6) {
                Button(action: toggle) {
                    HStack(spacing: 4) {
                        Image(systemName: "slider.vertical.3").font(.system(size: 10))
                        Text("Lanes and pool").font(Look.font(11))
                        if idle > 0 { Text("· \(Shown.count(idle)) idle").font(Look.number(11)).foregroundColor(Look.faint) }
                    }
                    .foregroundColor(lanesOpen ? Look.text : Look.dim)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .tip(HouseTips.lanesPanel)
                Spacer()
                VersionLabel()
            }
            .padding(.horizontal, 12)
            .frame(height: 28)
        }
        .background(Look.bar)
    }
}

struct ContentHeight: PreferenceKey {
    static var defaultValue: CGFloat = 0
    static func reduce(value: inout CGFloat, nextValue: () -> CGFloat) { value = max(value, nextValue()) }
}

struct CoreBar: View {
    let inUse: Int?
    let pool: Int
    var booked: Int?
    @Environment(\.accent) private var theme

    var body: some View {
        HStack(spacing: 2) {
            ForEach(0..<max(pool, max(inUse ?? 0, 1)), id: \.self) { i in
                let lit = inUse.map { i < $0 } ?? false
                let over = i >= pool
                RoundedRectangle(cornerRadius: 1.5, style: .continuous)
                    .fill(lit ? (over ? Look.alarm : theme.color) : Look.selected)
                    .frame(height: 6)
                    .accentGlow(HouseGlow.Full.led, active: lit)
            }
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("guarded jobs use about \(Shown.count(inUse)) of \(Shown.count(pool)) cores, \(Shown.count(booked)) booked")
    }
}

struct Fact: View {
    let text: String
    var mono = true
    var body: some View {
        Text(text).font(mono ? Look.number(11) : Look.font(11))
            .foregroundColor(Look.dim).lineLimit(1).truncationMode(.tail)
            .fixedSize(horizontal: mono, vertical: false)
    }
}

struct Empty: View {
    let text: String
    var body: some View { Text(text).font(Look.font(11)).foregroundColor(Look.dim).fixedSize(horizontal: false, vertical: true) }
}

struct Hairline: View {
    var body: some View { Rectangle().fill(Look.stroke).frame(height: 1) }
}

struct IconButton: View {
    let symbol: String
    let label: String
    let action: () -> Void
    @State private var hover = false

    var body: some View {
        Button(action: action) {
            Image(systemName: symbol).font(.system(size: 12, weight: .regular))
                .foregroundColor(hover ? Look.text : Look.dim)
                .frame(width: 24, height: 24)
                .background(RoundedRectangle(cornerRadius: 5).fill(hover ? Look.selected : Color.clear))
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .onHover { hover = $0 }
        .accessibilityLabel(label)
    }
}
