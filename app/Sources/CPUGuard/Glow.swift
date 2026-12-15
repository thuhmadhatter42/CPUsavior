import SwiftUI

enum HouseGlow {
    static let opacityScale: Double = 0.12
    static let radiusScale: CGFloat = 0.06

    struct Layer: Equatable {
        var radius: CGFloat
        var opacity: Double
    }

    enum Full {
        static let litText: [Layer] = [Layer(radius: 3, opacity: 0.6), Layer(radius: 8, opacity: 0.4)]
        static let led: [Layer] = [Layer(radius: 1.5, opacity: 0.6)]
        static let litButton: [Layer] = [Layer(radius: 5.5, opacity: 0.6)]
        static let litChip: [Layer] = [Layer(radius: 2.5, opacity: 0.6)]
    }

    static func scaled(_ full: Layer) -> Layer {
        Layer(radius: full.radius * radiusScale, opacity: full.opacity * opacityScale)
    }
}

extension View {
    func accentGlow(_ full: [HouseGlow.Layer] = HouseGlow.Full.litChip, active: Bool = true, color: Color? = nil) -> some View {
        modifier(AccentGlow(full: full, active: active, color: color))
    }

    func accentGlow(radius: CGFloat, opacity: Double, active: Bool = true, color: Color? = nil) -> some View {
        modifier(AccentGlow(full: [HouseGlow.Layer(radius: radius, opacity: opacity)], active: active, color: color))
    }
}

private struct AccentGlow: ViewModifier {
    let full: [HouseGlow.Layer]
    let active: Bool
    let color: Color?
    @Environment(\.accent) private var theme
    @Environment(\.highContrast) private var highContrast

    func body(content: Content) -> some View {
        let on = active && !highContrast
        let base = color ?? theme.color
        let a = full.indices.contains(0) ? HouseGlow.scaled(full[0]) : HouseGlow.Layer(radius: 0, opacity: 0)
        let b = full.indices.contains(1) ? HouseGlow.scaled(full[1]) : HouseGlow.Layer(radius: 0, opacity: 0)
        return content
            .shadow(color: on ? base.opacity(a.opacity) : .clear, radius: on ? a.radius : 0)
            .shadow(color: on ? base.opacity(b.opacity) : .clear, radius: on ? b.radius : 0)
    }
}

struct AccentButtonStyle: ButtonStyle {
    @Environment(\.accent) private var theme
    @Environment(\.isEnabled) private var enabled

    func makeBody(configuration: Configuration) -> some View {
        let shape = RoundedRectangle(cornerRadius: 6, style: .continuous)
        return configuration.label
            .lineLimit(1).fixedSize()
            .font(.body.weight(.semibold))
            .foregroundColor(theme.ink.color)
            .padding(.horizontal, 12).padding(.vertical, 4)
            .background(shape.fill(theme.color))
            .overlay(shape.fill(theme.ink.color.opacity(configuration.isPressed ? 0.18 : 0)))
            .overlay(shape.strokeBorder(theme.ink.color.opacity(0.12), lineWidth: 1))
            .contentShape(shape)
            .accentGlow(HouseGlow.Full.litButton, active: enabled)
            .opacity(enabled ? 1 : 0.4)
    }
}

struct CrispButtonStyle: ButtonStyle {
    @Environment(\.accent) private var theme
    @Environment(\.isEnabled) private var enabled

    func makeBody(configuration: Configuration) -> some View {
        let shape = RoundedRectangle(cornerRadius: 6, style: .continuous)
        return configuration.label
            .lineLimit(1).fixedSize()
            .foregroundColor(theme.color)
            .padding(.horizontal, 10).padding(.vertical, 4)
            .background(shape.fill(theme.color.opacity(configuration.isPressed ? 0.22 : 0.08)))
            .overlay(shape.strokeBorder(theme.color.opacity(0.85), lineWidth: 1))
            .contentShape(shape)
            .accentGlow(HouseGlow.Full.litChip, active: enabled)
            .opacity(enabled ? 1 : 0.4)
    }
}

extension ButtonStyle where Self == AccentButtonStyle {
    static var accent: AccentButtonStyle { AccentButtonStyle() }
}

extension ButtonStyle where Self == CrispButtonStyle {
    static var crisp: CrispButtonStyle { CrispButtonStyle() }
}
