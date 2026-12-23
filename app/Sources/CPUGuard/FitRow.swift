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
    static func widths(_ items: [(ideal: CGFloat, floor: CGFloat?)], in available: CGFloat, spacing: CGFloat) -> [CGFloat?] {
        var out = [CGFloat?](repeating: nil, count: items.count)
        var used: CGFloat = 0
        for (i, item) in items.enumerated() where item.ideal > 0 {
            let gap = used > 0 ? spacing : 0
            let room = available - used - gap
            if item.ideal <= room {
                out[i] = item.ideal
                used += gap + item.ideal
            } else {
                if let floor = item.floor, room >= floor { out[i] = room }
                break
            }
        }
        return out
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

    let items: [FitItem]
    @State private var ideals: [String: CGFloat] = [:]

    var body: some View {
        GeometryReader { g in
            let wanted = items.map { item in
                (ideal: min(ideals[item.id] ?? 0, item.cap ?? .greatestFiniteMagnitude), floor: item.floor)
            }
            let shown = Array(zip(items, Fit.widths(wanted, in: g.size.width, spacing: Self.spacing)))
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

    private var measure: some View {
        ZStack {
            ForEach(items) { item in
                item.view.fixedSize().background(GeometryReader { m in
                    Color.clear.preference(key: FitIdeals.self, value: [item.id: m.size.width.rounded(.up)])
                })
            }
        }
        .hidden()
    }
}
