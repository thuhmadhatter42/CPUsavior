import SwiftUI

struct RingsStrip: View {
    @ObservedObject var machine: MachineModel
    @ObservedObject var display: CustomizeStore
    @ObservedObject var colors: CustomizeStore
    @ObservedObject var prefs: AppPrefs
    var status: GuardStatus?
    var procs: ProcsSnapshot?
    @Environment(\.accent) private var theme

    var body: some View {
        let shown = Ring.allCases.filter { display.shows($0.rawValue) }
        if !shown.isEmpty {
            HStack(spacing: 0) {
                ForEach(Array(shown.enumerated()), id: \.element) { i, r in
                    if i > 0 { Spacer(minLength: 8) }
                    gauge(r).hoverCard { detail(r) }
                }
            }
            .frame(maxWidth: .infinity)
            .padding(.horizontal, shown.count == 1 ? 0 : 22)
        }
    }

    private func gauge(_ r: Ring) -> RingGauge {
        let glow = colors.shows("glow")
        switch r {
        case .memory:
            return Self.memoryGauge(machine.memory, tint: prefs.tint(.memory), glow: glow, accent: theme)
        case .cpu:
            let c = machine.cpu
            let level = RingTint.level(fill: c?.busy)
            return RingGauge(fill: c?.busy, color: prefs.tint(.cpu).color(level: level, accent: theme), glow: glow,
                             value: Shown.percent(c?.busy), sub: nil, caption: "CPU",
                             spoken: c?.busy.map { "\(Shown.percent($0)) busy" } ?? "no reading", big: true)
        case .jobram:
            let j = JobRam(status)
            return RingGauge(fill: j?.fill, color: prefs.tint(.jobram).color(level: RingTint.level(fill: j?.fill), accent: theme),
                             glow: glow, value: j?.value ?? "–", sub: j?.sub, caption: "Job RAM", spoken: j?.spoken ?? "no reading")
        case .network:
            let n = machine.net
            return RingGauge(fill: n?.fill, color: prefs.tint(.network).color(level: RingTint.level(fill: n?.fill), accent: theme),
                             glow: glow, value: n.map { "↓" + Shown.bytes($0.inPerSecond) } ?? "–",
                             sub: n.map { "↑" + Shown.bytes($0.outPerSecond) }, caption: "Network",
                             spoken: n.map { "in \(Shown.rate($0.inPerSecond)), out \(Shown.rate($0.outPerSecond))" } ?? "no reading")
        }
    }

    static func memoryGauge(_ m: MemoryStats?, tint: RingTint, glow: Bool, accent: Accent) -> RingGauge {
        let state = m?.state ?? .calm
        let level = RingTint.level(state)
        return RingGauge(fill: m?.fill, color: tint.color(level: level, accent: accent), glow: glow,
                         value: m.map { Shown.bytes(Double($0.used)) } ?? "–",
                         sub: m.map { "of " + Shown.bytes(Double($0.total)) }, caption: "Memory",
                         spoken: m.map { MemoryNote.spoken($0) } ?? "no reading",
                         note: m.flatMap { MemoryNote.line($0) },
                         noteColor: MemoryNote.color(state))
    }

    @ViewBuilder private func detail(_ r: Ring) -> some View {
        switch r {
        case .memory: MemoryDetail(memory: machine.memory)
        case .cpu: CPUDetail(cpu: machine.cpu, load: status?.load ?? procs?.load ?? [], procs: procs, outside: status?.outsideLine)
        case .network: NetworkDetail(net: machine.net)
        case .jobram: JobRamDetail(status: status)
        }
    }
}

struct RingGauge: View {
    static let diameter: CGFloat = 64
    static let line: CGFloat = 4

    let fill: Double?
    let color: Color
    let glow: Bool
    let value: String
    let sub: String?
    let caption: String
    let spoken: String
    var big = false
    var note: String?
    var noteColor: Color = Look.dim
    @Environment(\.highContrast) private var highContrast

    var body: some View {
        let lit = glow && !highContrast
        VStack(spacing: 6) {
            ZStack {
                if let f = fill { Circle().fill(color.opacity(lit ? 0.04 + 0.10 * f : 0)) }
                Circle().stroke(Look.stroke, lineWidth: Self.line)
                if let f = fill {
                    Circle().trim(from: 0, to: f > 0 ? max(0.002, f) : 0)
                        .stroke(color, style: StrokeStyle(lineWidth: Self.line, lineCap: .round))
                        .rotationEffect(.degrees(-90))
                        .shadow(color: lit ? color.opacity(0.25 + 0.5 * f) : .clear, radius: lit ? 2 + 6 * f : 0)
                }
                VStack(spacing: 0) {
                    Text(value).font(Look.number(big ? 15 : 12, .medium)).foregroundColor(Look.text)
                    if let sub { Text(sub).font(Look.number(note == nil ? 10 : 9)).foregroundColor(Look.dim) }
                    if let note { Text(note).font(Look.number(8.5, .medium)).foregroundColor(noteColor) }
                }
                .lineLimit(1).minimumScaleFactor(0.8)
                .padding(.horizontal, 6)
            }
            .frame(width: Self.diameter, height: Self.diameter)
            Text(caption).font(Look.font(11)).foregroundColor(Look.dim)
        }
        .contentShape(Rectangle())
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(caption)
        .accessibilityValue(spoken)
    }
}

enum MemoryNote {
    static let leftover = "Swap that isn't moving is left over from earlier; it clears on its own or at restart."
    static let moving = "Pages are being written to swap right now."

    static func line(_ m: MemoryStats) -> String? {
        if m.swappingNow { return "swapping" }
        return m.swapUsed > 0 ? "swap " + Shown.bytes(Double(m.swapUsed)) : nil
    }

    static func color(_ s: MemoryState) -> Color {
        switch s {
        case .calm, .leftover: return Look.dim
        case .swapping, .strained: return Look.warn
        case .critical: return Look.alarm
        }
    }

    static func spoken(_ m: MemoryStats) -> String {
        let base = "\(Shown.bytes(Double(m.used))) used, pressure \(m.pressure.words)"
        if m.swappingNow { return base + ", swapping now" }
        return m.swapUsed > 0 ? base + ", \(Shown.bytes(Double(m.swapUsed))) swap not moving" : base
    }
}

struct DetailLine: View {
    let label: String
    let value: String
    var color: Color = Look.text

    var body: some View {
        HStack(spacing: 12) {
            Text(label).foregroundColor(Look.dim)
            Spacer(minLength: 8)
            Text(value).font(Look.number(11)).foregroundColor(color).lineLimit(1).truncationMode(.tail)
                .tip(HouseTips.full(value))
        }
        .font(Look.font(11))
    }
}

struct DetailCard<Content: View>: View {
    let title: String
    @ViewBuilder let content: () -> Content

    var body: some View {
        VStack(alignment: .leading, spacing: 5) {
            Text(title).font(Look.font(12, .medium)).foregroundColor(Look.text).padding(.bottom, 2)
            content()
        }
        .padding(12)
        .frame(width: 236, alignment: .leading)
        .background(Look.panel)
    }
}

struct MemoryDetail: View {
    let memory: MemoryStats?
    @Environment(\.accent) private var theme

    var body: some View {
        DetailCard(title: "Memory") {
            if let m = memory {
                DetailLine(label: "Pressure", value: m.pressure.words, color: RingTint.color(RingTint.level(m.pressure), accent: theme))
                DetailLine(label: "Used", value: "\(b(m.used)) of \(b(m.total))")
                DetailLine(label: "App memory", value: b(m.app))
                DetailLine(label: "Wired", value: b(m.wired))
                DetailLine(label: "Compressed", value: b(m.compressed))
                DetailLine(label: "Cached files", value: b(m.cached))
                DetailLine(label: "Swap used", value: m.swapTotal == 0 ? "none" : "\(b(m.swapUsed)) of \(b(m.swapTotal))")
                if let f = m.flow {
                    DetailLine(label: "Swapping out", value: Shown.rate(f.outPerSecond),
                               color: m.swappingNow ? Look.warn : Look.text)
                    DetailLine(label: "Swapping in", value: Shown.rate(f.inPerSecond))
                } else {
                    DetailLine(label: "Swapping", value: "reading after the next tick")
                }
                if m.swappingNow {
                    Text(MemoryNote.moving).font(Look.font(11)).foregroundColor(Look.warn).fixedSize(horizontal: false, vertical: true)
                } else if m.swapUsed > 0 {
                    Text(MemoryNote.leftover).font(Look.font(11)).foregroundColor(Look.dim).fixedSize(horizontal: false, vertical: true)
                }
            } else {
                Text("No reading. Details in the log.").font(Look.font(11)).foregroundColor(Look.dim)
            }
        }
    }

    private func b(_ v: UInt64) -> String { Shown.bytes(Double(v)) }
}

struct JobRamDetail: View {
    let status: GuardStatus?

    var body: some View {
        DetailCard(title: "Job RAM") {
            if let s = status, let j = JobRam(s) {
                DetailLine(label: "Free for jobs", value: Shown.gb(j.free))
                if let a = s.memAvailGB { DetailLine(label: "Free on the Mac", value: Shown.gb(a)) }
                if let r = j.reserve { DetailLine(label: "Kept for you", value: Shown.gb(r)) }
                DetailLine(label: "Total", value: Shown.gb(j.total))
                let needs = s.running.compactMap(\.memNeedGB)
                let held = needs.reduce(0, +)
                if !s.running.isEmpty, needs.allSatisfy({ Shown.valid($0, .gb) != nil }) { DetailLine(label: "Held for jobs", value: Shown.gb(held)) }
            } else {
                Text("This cpu-guard sends no memory numbers yet.").font(Look.font(11)).foregroundColor(Look.dim)
            }
        }
    }
}

struct CPUDetail: View {
    let cpu: CPULoad?
    let load: [Double]
    let procs: ProcsSnapshot?
    var outside: GuardStatus.OutsideLine?

    var body: some View {
        DetailCard(title: "CPU") {
            if let c = cpu {
                DetailLine(label: "Busy", value: Shown.percent(c.busy))
                DetailLine(label: "User", value: Shown.percent(c.user))
                DetailLine(label: "System", value: Shown.percent(c.system))
                DetailLine(label: "Idle", value: Shown.percent(c.idle))
            } else {
                Text("Reading after the next tick.").font(Look.font(11)).foregroundColor(Look.dim)
            }
            DetailLine(label: "Logical cores", value: "\(ProcessInfo.processInfo.activeProcessorCount)")
            if load.count >= 3 {
                DetailLine(label: "Load 1 · 5 · 15m", value: load.prefix(3).map { Shown.load($0) }.joined(separator: " · "))
            }
            let top = CPUDetail.top(procs)
            let others = CPUDetail.outsideText(outside, shown: top.flatMap(\.programs))
            if !top.isEmpty || others != nil { Rectangle().fill(Look.stroke).frame(height: 1).padding(.vertical, 2) }
            ForEach(top, id: \.name) { DetailLine(label: $0.name, value: Shown.pointsPhrase($0.cpu)) }
            if let others {
                Text(others).font(Look.font(11)).foregroundColor(Look.label).fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    static func outsideText(_ outside: GuardStatus.OutsideLine?, shown: [String] = []) -> String? {
        guard let outside else { return nil }
        let already = Set(shown.map { String($0.prefix(16)) })
        let added = outside.top.filter { !already.contains(String($0.name.prefix(16))) }
        guard !added.isEmpty else { return nil }
        let text = "Outside the line: " + added.map { "\($0.name) \(Shown.cores($0.cores))" }.joined(separator: ", ")
        let unnamed = outside.cores - outside.top.reduce(0) { $0 + $1.cores }
        return unnamed >= outside.cores / 4 ? text + "; the rest is short-lived or system" : text
    }

    static func top(_ p: ProcsSnapshot?) -> [(name: String, cpu: Double, programs: [String])] {
        guard let p else { return [] }
        let all = p.agents.map { (name: $0.name, cpu: $0.cpu, programs: $0.top.map(\.comm)) }
            + p.other.map { (name: $0.comm, cpu: $0.cpu, programs: [$0.comm]) }
        return Array(all.sorted { $0.cpu > $1.cpu }.prefix(4))
    }
}

struct NetworkDetail: View {
    let net: NetRate?

    var body: some View {
        DetailCard(title: "Network") {
            if let n = net {
                DetailLine(label: "Data in", value: Shown.rate(n.inPerSecond))
                DetailLine(label: "Data out", value: Shown.rate(n.outPerSecond))
                DetailLine(label: "Packets in", value: Shown.perSecond(n.inPacketsPerSecond))
                DetailLine(label: "Packets out", value: Shown.perSecond(n.outPacketsPerSecond))
                DetailLine(label: "Links moving data", value: "\(n.interfaces)")
            } else {
                Text("Reading after the next tick.").font(Look.font(11)).foregroundColor(Look.dim)
            }
        }
    }
}

struct HoverCard<Card: View>: ViewModifier {
    static var delayNanoseconds: UInt64 { 120_000_000 }
    let edge: Edge
    @ViewBuilder let card: () -> Card
    @State private var hovering = false
    @State private var shown = false

    func body(content: Content) -> some View {
        content
            .onHover { hovering = $0 }
            .task(id: hovering) {
                if hovering { try? await Task.sleep(nanoseconds: Self.delayNanoseconds) }
                if !Task.isCancelled { shown = hovering }
            }
            .popover(isPresented: $shown, arrowEdge: edge) { card().accentRoot() }
    }
}

extension View {
    func hoverCard<Card: View>(edge: Edge = .bottom, @ViewBuilder _ card: @escaping () -> Card) -> some View {
        modifier(HoverCard(edge: edge, card: card))
    }
}
