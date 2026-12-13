import SwiftUI

enum Look {
    static let bar = hex(0x000000)
    static let bg = Accent.base.color
    static let panel = hex(0x0D0D0F)
    static let section = hex(0x121214)
    static let control = hex(0x1E1E21)
    static let selected = hex(0x1A1A1D)
    static let rowHover = hex(0x0A0A0C)
    static let stroke = hex(0x26262A)
    static let strokeStrong = hex(0x3A3A40)
    static let strokeRow = hex(0x26262A, 0.5)
    static let edge = hex(0x2C2C31)
    static let text = hex(0xFFFFFF)
    static let label = hex(0xC9C9CE)
    static let dim = hex(0x87878E)
    static let faint = hex(0x5E5E65)
    static let up = hex(0x2BE4AF)
    static let warn = hex(0xFED503)
    static let alarm = hex(0xEB397A)
    static let sky = hex(0x5AA9FF)
    static let violet = hex(0xAA82FF)

    static let pill = Capsule(style: .circular)

    static func font(_ size: CGFloat = 12, _ weight: Font.Weight = .regular) -> Font { .system(size: size, weight: weight) }
    static func number(_ size: CGFloat = 11, _ weight: Font.Weight = .regular) -> Font { .system(size: size, weight: weight).monospacedDigit() }

    static func hex(_ v: UInt32, _ opacity: Double = 1) -> Color {
        Color(.sRGB, red: Double((v >> 16) & 0xFF) / 255, green: Double((v >> 8) & 0xFF) / 255, blue: Double(v & 0xFF) / 255, opacity: opacity)
    }
}
