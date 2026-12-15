import SwiftUI

struct ChoiceRow<T: Hashable & Identifiable>: View {
    let choices: [T]
    let current: T
    let title: (T) -> String
    let label: String
    let set: (T) -> Void
    @Environment(\.accent) private var theme

    var body: some View {
        HStack(spacing: 4) {
            ForEach(choices) { c in
                let on = c == current
                Button { set(c) } label: {
                    Text(title(c)).font(Look.font(11))
                        .foregroundColor(on ? Look.text : Look.dim)
                        .padding(.horizontal, 8).frame(height: 22)
                        .background(Look.pill.fill(on ? theme.color(0.16) : Look.control))
                        .overlay(Look.pill.strokeBorder(on ? theme.color(0.8) : Look.strokeStrong))
                        .contentShape(Look.pill)
                }
                .buttonStyle(.plain)
                .accessibilityLabel("\(label) \(title(c))")
                .accessibilityAddTraits(on ? .isSelected : [])
            }
        }
    }
}

struct SwitchRow: View {
    let title: String
    let hint: String
    let on: Bool
    let tip: HouseTip
    let set: (Bool) -> Void
    @Environment(\.accent) private var theme

    var body: some View {
        HStack(spacing: 10) {
            VStack(alignment: .leading, spacing: 1) {
                Text(title).font(.system(size: 13)).foregroundColor(.primary)
                Text(hint).font(.system(size: 11)).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
            }
            Spacer(minLength: 8)
            Toggle("", isOn: Binding(get: { on }, set: set)).toggleStyle(.switch).labelsHidden().tint(theme.color)
                .tip(tip)
                .accessibilityLabel(title)
        }
    }
}

struct LinkedMacsPane: View {
    @ObservedObject var model: GuardModel
    @State private var name = ""
    @State private var host = ""
    @State private var unlinking: String?

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            PaneCaption(text: "Sofia")
            SwitchRow(title: "Send jobs to Sofia", hint: "Off keeps every job on this Mac.", on: model.linkOn, tip: HouseTips.linkSwitch) {
                model.setLink(on: $0)
            }
            SwitchRow(title: "Default for new jobs", hint: "What a job with no choice of its own does.", on: model.linkDefault,
                      tip: HouseTips.linkDefault) { model.setLinkDefault(on: $0) }
            HStack(spacing: 8) {
                Text("Cap").font(Look.font(12)).foregroundColor(Look.label)
                CoreStepper(value: model.capPct, range: GuardStatus.Link.capRange, unit: "%", step: 5) { model.setCap($0) }.tip(HouseTips.linkCap)
                Text("of her cores and RAM, never crossed.").font(Look.font(11)).foregroundColor(Look.dim)
            }
            if let note = model.linkNote { Text(note).font(Look.font(11)).foregroundColor(Look.dim).lineLimit(2) }
            PaneCaption(text: "Linked Macs")
            if (model.status?.peers ?? []).isEmpty { Text("None linked yet.").font(Look.font(11)).foregroundColor(Look.dim) }
            ForEach(model.status?.peers ?? []) { p in peer(p) }
            HStack(spacing: 6) {
                TextField("Name", text: $name).textFieldStyle(.roundedBorder).frame(width: 90)
                TextField("Tailscale host", text: $host).textFieldStyle(.roundedBorder).frame(width: 150)
                Button("Link") { model.linkAdd(name: clean(name), host: clean(host)); name = ""; host = "" }
                    .buttonStyle(.crisp).disabled(clean(name).isEmpty || clean(host).isEmpty).tip(HouseTips.linkAddHint)
            }
            PaneCaption(text: "Per lane")
            ForEach(model.status?.lanes ?? []) { l in
                HStack(spacing: 8) {
                    Text(l.name).font(Look.font(12)).foregroundColor(Look.label).lineLimit(1).truncationMode(.middle)
                        .frame(width: 130, alignment: .leading)
                    ChoiceRow(choices: GuardStatus.SofiaChoice.allCases, current: model.sofia(named: l.name), title: \.title,
                              label: "\(l.name) Sofia") { model.setSofia(l.name, $0) }
                        .tip(HouseTips.laneSofia)
                }
            }
        }
        .confirmationDialog("Unlink \(MacNames.peer(unlinking ?? "this Mac"))?", isPresented: Binding(get: { unlinking != nil }, set: { if !$0 { unlinking = nil } }),
                            titleVisibility: .visible, presenting: unlinking) { name in
            Button("Unlink \(MacNames.peer(name))", role: .destructive) { model.linkRemove(name) }
            Button("Keep it linked", role: .cancel) {}
        } message: { name in
            Text("Jobs will stop going to \(MacNames.peer(name)). You can link it again later.")
        }
    }

    private func clean(_ s: String) -> String { s.trimmingCharacters(in: .whitespaces) }

    private func peer(_ p: GuardStatus.Peer) -> some View {
        HStack(spacing: 8) {
            Circle().fill(p.usable ? Look.label : Look.faint).frame(width: 6, height: 6)
            Text(MacNames.peer(p.name) + (p.arch.isEmpty ? "" : " " + p.arch)).font(Look.font(12)).foregroundColor(Look.label)
            Text(JobText.capLine(p, capPct: model.status?.link?.capPct) ?? JobText.peerLine(p))
                .font(Look.font(11)).foregroundColor(JobText.overCap(p) ? Look.alarm : Look.dim).lineLimit(1).truncationMode(.tail)
            Spacer(minLength: 4)
            Button("Check") { model.linkCheck(p.name) }.buttonStyle(.crisp).tip(HouseTips.linkCheck)
            Button { unlinking = p.name } label: { Image(systemName: "trash") }.buttonStyle(.crisp).tip(HouseTips.linkRemove)
                .accessibilityLabel("Unlink \(p.name)")
        }
    }
}

struct EngineSection: View {
    @ObservedObject var model: GuardModel
    @ObservedObject private var prefs = AppPrefs.shared

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            PaneCaption(text: "Backfill")
            ChoiceRow(choices: GuardStatus.BackfillMode.allCases, current: model.backfill, title: \.title, label: "Backfill") {
                model.setBackfill($0)
            }
            .tip(HouseTips.backfillMode)
            Text(model.backfill.risk).font(Look.font(11)).foregroundColor(Look.dim).fixedSize(horizontal: false, vertical: true)
            PaneCaption(text: "Lower hot agent processes")
            SwitchRow(title: "Lower them", hint: "Nice +10 for agent processes that skip the line. Never stopped, never your apps.",
                      on: model.reniceOn, tip: HouseTips.renice) { model.setRenice(on: $0, cores: prefs.reniceCores, after: prefs.reniceAfter) }
            HStack(spacing: 8) {
                Text("At").font(Look.font(11)).foregroundColor(Look.dim)
                ChoiceRow(choices: AppPrefs.reniceCoresChoices.map(Pick.init), current: Pick(prefs.reniceCores),
                          title: { $0.value == 1 ? "1 core" : Shown.plain($0.value, .cores) + " cores" }, label: "Lower at") {
                    prefs.setReniceCores($0.value)
                    if model.reniceOn { model.setRenice(on: true, cores: prefs.reniceCores, after: prefs.reniceAfter) }
                }
            }
            HStack(spacing: 8) {
                Text("For").font(Look.font(11)).foregroundColor(Look.dim)
                ChoiceRow(choices: AppPrefs.reniceAfterChoices.map { Pick(Double($0)) }, current: Pick(Double(prefs.reniceAfter)),
                          title: { "\(Shown.count($0.value)) s" }, label: "Lower after") {
                    guard let after = Shown.valid($0.value, .count).map({ Int($0) }) else { return }
                    prefs.setReniceAfter(after)
                    if model.reniceOn { model.setRenice(on: true, cores: prefs.reniceCores, after: prefs.reniceAfter) }
                }
            }
            Text("A process is lowered when it holds this many cores for this long. Lowering cannot be undone for that process."
                 + (model.status?.renicedToday.map { " Lowered today: \($0)." } ?? ""))
                .font(Look.font(11)).foregroundColor(Look.dim).fixedSize(horizontal: false, vertical: true)
        }
    }
}

struct Pick: Hashable, Identifiable {
    let value: Double
    var id: Double { value }
    init(_ v: Double) { value = v }
}
