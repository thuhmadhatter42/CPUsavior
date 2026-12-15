import SwiftUI

struct CapBar: View {
    let used: Double
    let cap: Double
    @Environment(\.accent) private var theme

    static func tone(used: Double, cap: Double) -> Int { used > cap ? 2 : used >= cap * 0.9 ? 1 : 0 }

    var body: some View {
        let t = Self.tone(used: used, cap: cap)
        let f: Double? = cap > 0 ? (Shown.fraction(used / cap) ?? (t == 2 && Shown.valid(used, .cores) != nil && Shown.valid(cap, .cores) != nil ? 1 : nil)) : nil
        GeometryReader { g in
            ZStack(alignment: .leading) {
                RoundedRectangle(cornerRadius: 1.5).fill(Look.selected)
                if let f {
                    RoundedRectangle(cornerRadius: 1.5).fill(t == 2 ? Look.alarm : t == 1 ? Look.warn : theme.color)
                        .frame(width: max(2, g.size.width * f))
                }
            }
        }
        .frame(width: 44, height: 6)
        .accessibilityHidden(true)
    }
}

struct PeerLine: View {
    let peer: GuardStatus.Peer
    let capPct: Int?

    var body: some View {
        HStack(spacing: 8) {
            Circle().fill(peer.usable ? Look.label : Look.faint).frame(width: 6, height: 6)
            Text(MacNames.peer(peer.name) + (peer.arch.isEmpty ? "" : " " + peer.arch))
                .font(Look.font(11)).foregroundColor(peer.usable ? Look.label : Look.faint).lineLimit(1).truncationMode(.tail)
            Spacer(minLength: 4)
            if peer.usable, let cap = peer.capCores, let used = peer.usedCores { CapBar(used: used, cap: cap) }
            Text(summary).font(Look.number(11)).foregroundColor(JobText.overCap(peer) ? Look.alarm : Look.dim)
                .lineLimit(1).truncationMode(.tail)
        }
        .frame(height: 18)
        .opacity(peer.usable ? 1 : 0.7)
        .tip(HouseTips.peer(words))
        .accessibilityElement(children: .combine)
    }

    private var summary: String {
        guard peer.usable else { return JobText.peerLine(peer) }
        return JobText.capLine(peer, capPct: capPct) ?? JobText.peerLine(peer)
    }

    private var words: String {
        var s = "\(MacNames.peer(peer.name)): " + (peer.usable ? JobText.peerLine(peer) : JobText.peerLine(peer) + ", not used")
        if let c = JobText.capLine(peer, capPct: capPct), peer.usable { s += ". Use against the cap: " + c }
        if !peer.swift.isEmpty { s += ". Swift \(peer.swift)" }
        return s + "."
    }
}

struct PeerStrip: View {
    let status: GuardStatus?
    @ObservedObject var links: CustomizeStore

    var body: some View {
        if let s = status, !s.peers.isEmpty, links.shows("strip") {
            VStack(alignment: .leading, spacing: 0) {
                ForEach(s.peers) { PeerLine(peer: $0, capPct: s.link?.capPct) }
                if links.shows("temp"), let line = JobText.cleanupLine(s) {
                    Text(line).font(Look.font(11)).foregroundColor(Look.warn).lineLimit(1).truncationMode(.tail)
                        .tip(HouseTips.full(line)).frame(height: 18)
                }
            }
        }
    }
}
