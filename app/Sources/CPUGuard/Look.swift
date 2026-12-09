import SwiftUI

// THE APP'S ONE COLOUR BESIDES THE ACCENT (house kit: never a literal amber; what is lit or active is the accent,
// Accent.swift). What is wrong right now (an agent over its line, cores over the pool, a read or a change that
// failed) is red, as the kit's own Doctor draws a FAIL, so it never reads as "running" whatever accent J picks.
enum Look {
    static let alarm = Color.red

    /// The app's ONE pill shape (Auto, HOT, a process kind). Circular ends, never the bare `Capsule()`: on the current SDK
    /// that is the continuous-corner capsule, and STROKING it draws a straight bar about half the pill's height at each
    /// end, outside the curve, so a bordered pill looks cut off (2026-12-08, the POOL row's Auto). Fill is unaffected;
    /// the circular capsule strokes clean. HouseRulesTests keeps `Capsule(` out of every other app file.
    static let pill = Capsule(style: .circular)
}
