import SwiftUI

struct StateChip: View {
    enum Tone { case quiet, accent, warn, alarm }

    let text: String
    var symbol: String?
    var tone: Tone = .quiet
    @Environment(\.accent) private var theme

    private var ink: Color {
        switch tone {
        case .quiet: return Look.label
        case .accent: return theme.color
        case .warn: return Look.warn
        case .alarm: return Look.alarm
        }
    }

    var body: some View {
        HStack(spacing: 3) {
            if let symbol { Image(systemName: symbol).font(.system(size: 8, weight: .semibold)) }
            Text(text).font(Look.font(10, .medium)).lineLimit(1).truncationMode(.tail)
        }
        .foregroundColor(ink)
        .padding(.horizontal, 6).frame(height: 16)
        .background(Look.pill.fill(ink.opacity(tone == .quiet ? 0.0 : 0.14)))
        .overlay(Look.pill.strokeBorder(ink.opacity(tone == .quiet ? 0.35 : 0.6), lineWidth: 0.75))
        .accessibilityElement(children: .combine)
    }
}

struct UseFact: View {
    let job: GuardStatus.RunningJob
    var withRam: Bool

    var body: some View {
        if let text = JobText.useLine(job, withRam: withRam) {
            Text(text).font(Look.number(11)).foregroundColor(withRam && JobText.isGuess(job) ? Look.faint : Look.dim)
                .lineLimit(1).truncationMode(.tail)
                .tip(HouseTips.jobUse(JobText.useWords(job, withRam: withRam)))
                .layoutPriority(-1)
        }
    }
}

struct MacFact: View {
    let job: GuardStatus.RunningJob
    let status: GuardStatus?

    var body: some View {
        if job.remote == nil, let chip = JobText.chip(for: job, status: status) {
            StateChip(text: chip.text, symbol: "desktopcomputer", tone: .quiet).tip(HouseTips.mac("Runs on \(chip.text)."))
        }
    }
}

struct JobChip: View {
    enum Kind: String, CaseIterable { case remote, polling, idle, beside }

    let kind: Kind
    let job: GuardStatus.RunningJob
    let status: GuardStatus?
    let now: Date

    var body: some View {
        if kind == .remote, let r = job.remote, let chip = JobText.chip(for: job, status: status) {
            StateChip(text: JobText.remoteChip(r), symbol: "arrow.up.right", tone: .accent)
                .tip(HouseTips.mac("Runs on \(chip.text): \(JobText.phase(r))" + (JobText.timing(r).map { ", \($0)" } ?? "") + "."))
                .layoutPriority(2)
        }
        if kind == .idle, let text = JobText.idleChip(job, now: now), let words = JobText.idleWords(job, now: now) {
            StateChip(text: text, symbol: "moon.zzz", tone: .quiet).tip(HouseTips.idle(words)).layoutPriority(2)
        }
        if kind == .beside && JobText.besideTheLine(job) {
            StateChip(text: "beside the line", symbol: "arrow.triangle.merge", tone: .quiet).tip(HouseTips.besideLine).layoutPriority(2)
        }
        if kind == .polling, let k = JobText.keeperChip(job) {
            StateChip(text: k, symbol: "exclamationmark.triangle.fill", tone: .alarm).fixedSize()
                .tip(HouseTips.keeperPolling(JobText.keeperWords(job))).layoutPriority(2)
        }
    }
}

struct MemStepper: View {
    let value: Double?
    let total: Double?
    let set: (Double?) -> Void
    @Environment(\.accent) private var theme

    var body: some View {
        let up = MemSteps.next(from: value, total: total)
        let canUp = up != nil
        let canDown = value != nil
        let display = MemSteps.display(value, total: total)
        if display.outside { StepRule.note("ram", display.text, limit: display.limit) }
        return HStack(spacing: 0) {
            step("minus", can: canDown, name: "Less RAM") { set(MemSteps.previous(from: value, total: total)) }
            Text(display.text).font(Look.number(11, .medium)).foregroundColor(display.outside ? Look.warn : (value == nil ? Look.dim : Look.text))
                .fixedSize().frame(minWidth: 30)
            step("plus", can: canUp, name: "More RAM") { set(up) }
        }
        .frame(height: 22)
        .background(RoundedRectangle(cornerRadius: 5).fill(Look.control))
        .overlay(RoundedRectangle(cornerRadius: 5).strokeBorder(Look.strokeStrong))
        .fixedSize()
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("RAM per job")
        .accessibilityValue(display.text)
        .accessibilityAdjustableAction { dir in
            switch dir {
            case .increment: if canUp { set(up) }
            case .decrement: if canDown { set(MemSteps.previous(from: value, total: total)) }
            @unknown default: break
            }
        }
    }

    private func step(_ symbol: String, can: Bool, name: String, _ action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Image(systemName: symbol).font(.system(size: 8, weight: .bold)).frame(width: 18, height: 22).contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .foregroundColor(can ? theme.color : Look.faint)
        .disabled(!can)
        .accessibilityLabel(name)
    }
}
