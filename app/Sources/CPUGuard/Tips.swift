import SwiftUI

struct HouseTip: Equatable, Identifiable {
    let title: String
    let body: String
    var id: String { title }

    static let maxBody = 60

    init(_ title: String, _ body: String) { self.title = title; self.body = body }
}

enum HouseTips {
    static let banned = ["please", "you can", "allows you to", "lets you", "simply", "easily", "in order to", "this will"]

    static func problems(_ tips: [HouseTip]) -> [String] {
        var out: [String] = []
        var seen = Set<String>()
        for t in tips {
            let body = t.body.trimmingCharacters(in: .whitespaces)
            if t.title.isEmpty || body.isEmpty { out.append("empty: \(t.title)") }
            if t.body.count > HouseTip.maxBody { out.append("too long (\(t.body.count)): \(t.title)") }
            let lower = " " + String(t.body.lowercased().map { $0.isLetter || $0.isNumber ? $0 : " " }) + " "
            for word in banned where lower.contains(" " + word + " ") {
                out.append("uses \"\(word)\": \(t.title)")
            }
            if !seen.insert(t.id).inserted { out.append("title used twice: \(t.title)") }
        }
        return out
    }

    static func checkAtLaunch(_ tips: [HouseTip] = HouseTips.all) {
        for p in problems(tips) { AppLog.shared.error("tips", p) }
    }
}

extension View {
    func tip(_ t: HouseTip) -> some View {
        help(t.body).accessibilityHint(Text(t.body))
    }
}
