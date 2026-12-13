import SwiftUI

enum Look {
    static let bar = hex(0x05070A)
    static let bg = hex(0x101114)
    static let panel = hex(0x18181A)
    static let section = hex(0x1B1B1D)
    static let control = hex(0x292B34)
    static let selected = hex(0x22242D)
    static let rowHover = hex(0x14151A)
    static let stroke = hex(0x22242D)
    static let strokeStrong = hex(0x323542)
    static let strokeRow = hex(0x22242D, 0.5)
    static let edge = hex(0x292A34)
    static let text = hex(0xFFFFFF)
    static let label = hex(0xC8C9D1)
    static let dim = hex(0x838598)
    static let faint = hex(0x5A5B68)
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
