import SwiftUI

struct FitItem: Identifiable {
    let id: String
    let floor: CGFloat?
    let cap: CGFloat?
    let view: AnyView

    init<V: View>(_ id: String, floor: CGFloat? = nil, cap: CGFloat? = nil, @ViewBuilder _ view: () -> V) {
        self.id = id
        self.floor = floor
        self.cap = cap
        self.view = AnyView(HStack(spacing: 8) { view() })
    }
}

enum Fit {
    static let readable: CGFloat = 30

    static func widths(_ items: [(ideal: CGFloat, floor: CGFloat?)], in available: CGFloat, spacing: CGFloat) -> [CGFloat?] {
        guard available > 0 else { return [CGFloat?](repeating: nil, count: items.count) }
        let first = items.firstIndex { $0.ideal > 0 }
        func least(_ i: Int) -> CGFloat {
            guard let floor = items[i].floor else { return items[i].ideal }
            return min(floor, items[i].ideal, i == first && available >= readable ? available : floor)
        }
        func room(_ kept: [Int]) -> CGFloat { available - spacing * CGFloat(max(0, kept.count - 1)) }
        var kept = items.indices.filter { items[$0].ideal > 0 }
        while !kept.isEmpty && kept.reduce(0, { $0 + least($1) }) > room(kept) { kept.removeLast() }
        var over = kept.reduce(0) { $0 + items[$1].ideal } - room(kept)
        var out = [CGFloat?](repeating: nil, count: items.count)
        for i in kept.reversed() {
            let cut = max(0, min(over, items[i].ideal - least(i)))
            out[i] = items[i].ideal - cut
            over -= cut
        }
        return out
    }

    static func widths(lead: (ideal: CGFloat, floor: CGFloat), _ items: [(ideal: CGFloat, floor: CGFloat?)], always: Int = 0,
                       keep: Int?, in available: CGFloat, spacing: CGFloat) -> (lead: CGFloat?, items: [CGFloat?]) {
        guard available > 0, lead.ideal > 0 else { return (nil, [CGFloat?](repeating: nil, count: items.count)) }
        var items = items
        let least = min(lead.floor, lead.ideal)
        func taken(_ some: ArraySlice<(ideal: CGFloat, floor: CGFloat?)>) -> CGFloat {
            some.filter { $0.ideal > 0 }.reduce(0) { $0 + min($1.floor ?? $1.ideal, $1.ideal) + spacing }
        }
        let beside = available - taken(items[..<always])
        var width = min(lead.ideal, max(beside, least))
        if let keep, items[keep].ideal > 0 {
            let room = beside - taken(items[always...keep])
            if room >= least { width = min(width, room) } else { items[keep].ideal = 0 }
        }
        return (width, widths(items, in: available - width - spacing, spacing: spacing))
    }
}

private struct FitIdeals: PreferenceKey {
    static let defaultValue: [String: CGFloat] = [:]
    static func reduce(value: inout [String: CGFloat], nextValue: () -> [String: CGFloat]) {
        value.merge(nextValue()) { $1 }
    }
}

struct FitRow: View {
    static let spacing: CGFloat = 8

    var lead: FitItem?
    let items: [FitItem]
    var always = 0
    var keep: String?
    @State private var ideals: [String: CGFloat] = [:]

    var body: some View {
        GeometryReader { g in
            let wanted = items.map { item in
                (ideal: min(ideals[item.id] ?? 0, item.cap ?? .greatestFiniteMagnitude), floor: item.floor)
            }
            let shown = fitted(wanted, in: g.size.width)
            HStack(spacing: Self.spacing) {
                ForEach(shown, id: \.0.id) { item, width in
                    if let width { item.view.frame(width: width, alignment: .leading) }
                }
            }
            .frame(width: g.size.width, height: g.size.height, alignment: .leading)
        }
        .background(measure)
        .onPreferenceChange(FitIdeals.self) { ideals = $0 }
    }

    private func fitted(_ wanted: [(ideal: CGFloat, floor: CGFloat?)], in available: CGFloat) -> [(FitItem, CGFloat?)] {
        guard let lead else { return Array(zip(items, Fit.widths(wanted, in: available, spacing: Self.spacing))) }
        let fit = Fit.widths(lead: (ideals[lead.id] ?? 0, lead.floor ?? 0), wanted, always: always,
                             keep: items.firstIndex { $0.id == keep }, in: available, spacing: Self.spacing)
        return [(lead, fit.lead)] + Array(zip(items, fit.items))
    }

    private var measure: some View {
        ZStack {
            ForEach((lead.map { [$0] } ?? []) + items) { item in
                item.view.fixedSize().background(GeometryReader { m in
                    Color.clear.preference(key: FitIdeals.self, value: [item.id: m.size.width.rounded(.up)])
                })
            }
        }
        .hidden()
    }
}
