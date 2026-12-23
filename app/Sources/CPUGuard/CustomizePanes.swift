import SwiftUI

enum CustomizePanes {
    @MainActor static func preview(for store: CustomizeStore, model: GuardModel) -> AnyView? {
        let c = CustomizeCenter.shared
        switch store.id {
        case "display", "colors":
            guard let display = c.store("display"), let colors = c.store("colors") else { return nil }
            return AnyView(RingsStrip(machine: .shared, display: display, colors: colors, prefs: .shared, status: model.status,
                                      procs: AgentsModel.shared.snapshot).background(Look.bg))
        case "rows":
            guard let colors = c.store("colors") else { return nil }
            let row = WorkRows.build(status: model.status, agents: AgentsModel.shared.agents).rows.first ?? sampleRow
            return AnyView(WorkRowView(row: row, model: model, agents: .shared, store: store, colors: colors).disabled(true).background(Look.bg))
        default:
            return nil
        }
    }

    @MainActor static func extra(for store: CustomizeStore, model: GuardModel) -> AnyView? {
        switch store.id {
        case "colors": return AnyView(ColorsPane())
        case "behaviour": return AnyView(BehaviourPane(model: model))
        case "links": return AnyView(LinkedMacsPane(model: model))
        case "presets": return AnyView(PresetsPane())
        default: return nil
        }
    }

    static let sampleRow = WorkRow(lane: "Jtools", running: [try? JSONDecoder().decode(GuardStatus.RunningJob.self, from: Data(
        #"{"ticket":"t-1","lane":"Jtools","who":"54a32719","label":"waf build","cores":4,"pids":[12345],"since":"2026-12-08T15:01:02-08:00"}"#.utf8))].compactMap { $0 },
        agents: [ProcsSnapshot.Agent(claudePid: 31515, folder: "~/dev/Jtools/Jtools", lane: "Jtools", cpu: 395, rssMB: 1800, procs: 12,
                                     gatedCPU: 380, ungatedCPU: 15)])
}

struct PaneCaption: View {
    let text: String
    var body: some View { Text(text).font(Look.font(11, .medium)).foregroundColor(Look.dim) }
}

struct ColorsPane: View {
    @ObservedObject private var prefs = AppPrefs.shared
    @Environment(\.accent) private var theme

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            PaneCaption(text: "Accent")
            AccentPickerRow().tip(HouseTips.accent)
            PaneCaption(text: "Ring colours")
            ForEach(Ring.allCases) { r in
                HStack(spacing: 8) {
                    Text(r.title).font(Look.font(12)).foregroundColor(Look.label).frame(width: 70, alignment: .leading)
                    ForEach(RingTint.allCases) { t in
                        let on = prefs.tint(r) == t
                        Button { prefs.setTint(r, t) } label: {
                            Text(t.title).font(Look.font(11))
                                .foregroundColor(on ? Look.text : Look.dim)
                                .padding(.horizontal, 8).frame(height: 22)
                                .background(Look.pill.fill(on ? theme.color(0.16) : Look.control))
                                .overlay(Look.pill.strokeBorder(on ? theme.color(0.8) : Look.strokeStrong))
                                .contentShape(Look.pill)
                        }
                        .buttonStyle(.plain)
                        .accessibilityLabel("\(r.title) ring \(t.title)")
                        .accessibilityAddTraits(on ? .isSelected : [])
                    }
                }
            }
        }
    }
}

struct BehaviourPane: View {
    @ObservedObject var model: GuardModel
    @ObservedObject private var prefs = AppPrefs.shared
    @Environment(\.accent) private var theme

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            PaneCaption(text: "Refresh every")
            HStack(spacing: 6) {
                ForEach(AppPrefs.refreshChoices, id: \.self) { s in
                    let on = prefs.refreshSeconds == s
                    Button { prefs.setRefresh(s) } label: {
                        Text("\(Shown.count(s)) s").font(Look.number(11, .medium))
                            .foregroundColor(on ? Look.text : Look.dim)
                            .frame(width: 44, height: 22)
                            .background(Look.pill.fill(on ? theme.color(0.16) : Look.control))
                            .overlay(Look.pill.strokeBorder(on ? theme.color(0.8) : Look.strokeStrong))
                            .contentShape(Look.pill)
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel("Refresh every \(Shown.count(s)) seconds")
                    .accessibilityAddTraits(on ? .isSelected : [])
                }
            }
            Text("Start at login is \(LoginItem.state).").font(Look.font(11)).foregroundColor(Look.dim)
            EngineSection(model: model).padding(.top, 6)
        }
    }
}

struct PresetsPane: View {
    @ObservedObject private var presets = NamedPresets.shared
    @State private var name = ""

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            PaneCaption(text: "Named presets: every area, the accent, ring colours and refresh")
            HStack(spacing: 6) {
                TextField("Name", text: $name).textFieldStyle(.roundedBorder).frame(width: 180)
                Button("Save") {
                    if presets.save(name, center: .shared, accent: .shared, prefs: .shared) { name = "" }
                }
                .buttonStyle(.crisp)
                .disabled(NamedPresets.clean(name) == nil)
            }
            ForEach(presets.names, id: \.self) { n in
                HStack(spacing: 8) {
                    Text(n).font(Look.font(12)).foregroundColor(Look.label).lineLimit(1)
                    Spacer(minLength: 8)
                    Button("Load") { Task { await presets.load(n, center: .shared, accent: .shared, prefs: .shared) } }.buttonStyle(.crisp)
                    Button { presets.delete(n) } label: { Image(systemName: "trash") }.buttonStyle(.crisp)
                        .accessibilityLabel("Delete \(n)")
                }
            }
            if presets.names.isEmpty { Text("None saved yet.").font(Look.font(11)).foregroundColor(Look.dim) }
            if let p = presets.problem { Text(p).font(Look.font(11)).foregroundColor(Look.alarm) }
        }
    }
}
