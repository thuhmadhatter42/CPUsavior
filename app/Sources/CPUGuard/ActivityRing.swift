import SwiftUI

enum ActivityState: Equatable {
    case working, needsYou, idle

    var words: String {
        switch self {
        case .working: return "running"
        case .needsYou: return "waiting"
        case .idle: return "idle"
        }
    }
}

enum RingMotion {
    static let turnSeconds = 1.2
    static let echoSeconds = 1.0
    static let echoGrowth = 0.28
    static let echoOpacity = 0.85

    static func turn(at seconds: Double) -> Double {
        let f = (seconds / turnSeconds).truncatingRemainder(dividingBy: 1)
        return f < 0 ? f + 1 : f
    }

    static func echo(at seconds: Double) -> (scale: Double, opacity: Double) {
        var p = (seconds / echoSeconds).truncatingRemainder(dividingBy: 1)
        if p < 0 { p += 1 }
        let e = easeOut(p)
        return (1 + echoGrowth * e, echoOpacity * (1 - e))
    }

    static func easeOut(_ p: Double) -> Double {
        let (x1, y1, x2, y2) = (0.0, 0.0, 0.58, 1.0)
        func bez(_ t: Double, _ a: Double, _ b: Double) -> Double {
            let u = 1 - t
            return 3 * u * u * t * a + 3 * u * t * t * b + t * t * t
        }
        var (lo, hi) = (0.0, 1.0)
        for _ in 0..<40 {
            let mid = (lo + hi) / 2
            if bez(mid, x1, x2) < p { lo = mid } else { hi = mid }
        }
        return bez((lo + hi) / 2, y1, y2)
    }
}

@MainActor
final class RingClock: ObservableObject {
    static let shared = RingClock()
    static let framesPerSecond = 30.0
    @Published var live = false
}

struct ActivityRing: View {
    static let footprint: CGFloat = 7
    static let diameter: CGFloat = 12
    static let line: CGFloat = 2
    static let dot: CGFloat = 5

    let state: ActivityState
    var frozenAt: Double?
    @Environment(\.accent) private var theme
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @ObservedObject private var clock = RingClock.shared

    var body: some View {
        let moves = !reduceMotion && state != .idle && frozenAt == nil && clock.live
        TimelineView(.animation(minimumInterval: 1 / RingClock.framesPerSecond, paused: !moves)) { context in
            Face(state: state, color: theme.color, moves: !reduceMotion,
                 seconds: frozenAt ?? context.date.timeIntervalSinceReferenceDate)
        }
        .frame(width: Self.footprint, height: Self.footprint)
        .accessibilityHidden(true)
    }

    struct Face: View {
        let state: ActivityState
        let color: Color
        let moves: Bool
        let seconds: Double

        private var ink: Color { state == .idle ? Look.faint : color }

        var body: some View {
            ZStack {
                Circle().fill(ink).frame(width: ActivityRing.dot, height: ActivityRing.dot)
                    .accentGlow(HouseGlow.Full.led, active: state == .working)
                switch state {
                case .working: arc
                case .needsYou:
                    ring
                    if moves { echo }
                case .idle: ring
                }
            }
            .frame(width: ActivityRing.diameter, height: ActivityRing.diameter)
        }

        private var ring: some View {
            Circle().strokeBorder(ink, lineWidth: ActivityRing.line)
        }

        private var arc: some View {
            Circle()
                .strokeBorder(AngularGradient(stops: [
                    .init(color: color.opacity(0), location: 0),
                    .init(color: color.opacity(0), location: 0.12),
                    .init(color: color.opacity(0.15), location: 0.45),
                    .init(color: color.opacity(0.55), location: 0.80),
                    .init(color: color, location: 1),
                ], center: .center, startAngle: .degrees(-90), endAngle: .degrees(270)), lineWidth: ActivityRing.line)
                .rotationEffect(.degrees(moves ? RingMotion.turn(at: seconds) * 360 : 0))
        }

        private var echo: some View {
            let e = RingMotion.echo(at: seconds)
            return Circle().strokeBorder(color, lineWidth: ActivityRing.line)
                .scaleEffect(e.scale)
                .opacity(e.opacity)
        }
    }
}
