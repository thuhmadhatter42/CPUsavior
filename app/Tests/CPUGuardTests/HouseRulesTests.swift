import XCTest
@testable import CPUGuard

/// The house kit's retrofit rules, held on the app's OWN files (the kit's module copies have their own tests):
/// no literal amber or other literal colour outside Look.swift, every tip through the tip table, every chord through
/// Quick Keys, no timed nudges, every pill is Look.pill, and the Customize table keeps today's view.
final class HouseRulesTests: XCTestCase {
    static let appOwned = ["AgentsModel", "AgentsView", "CPUGuardApp", "Connect", "CustomizeTable", "GuardCLI", "GuardModel",
                           "GuardStatus", "HouseConfig", "IdleLanes", "Look", "PopoverView", "Procs",
                           "QuickKeyTable", "Smoke", "TipTable"]

    private func source(_ name: String) throws -> String {
        let url = GuardTests.fakeDir.deletingLastPathComponent().deletingLastPathComponent()
            .appendingPathComponent("Sources/CPUGuard/\(name).swift")
        return try String(contentsOf: url, encoding: .utf8)
    }

    func testEveryAppFileIsListed() throws {
        let dir = GuardTests.fakeDir.deletingLastPathComponent().deletingLastPathComponent().appendingPathComponent("Sources/CPUGuard")
        let files = try FileManager.default.contentsOfDirectory(atPath: dir.path).filter { $0.hasSuffix(".swift") }
            .map { String($0.dropLast(6)) }
        let kit = ["About", "Accent", "AppLog", "Customize", "Glow", "HelpMenu", "QuickKeys", "QuickKeysView", "Report", "Tips",
                   "Uninstall", "Updater"]
        XCTAssertEqual(Set(files).subtracting(kit), Set(Self.appOwned), "a new app file: add it to appOwned")
    }

    func testNoLiteralColoursNoLooseTipsNoLiteralChordsNoTimedNudgesNoBareCapsules() throws {
        let rules: [(String, String)] = [
            (#"\.(orange|yellow|green|red|blue|purple|pink)\b"#, "a literal colour (the accent, or Look.alarm)"),
            (#"Color\((white|red):"#, "a literal colour (theme.ink for text on the accent)"),
            (#"\.help\("#, "a loose .help (a tip from TipTable.swift)"),
            (#"\.accessibilityHint\("#, "a loose hint (.tip() sets it)"),
            (#"keyEquivalent: "[^"]"#, "a literal chord (a Quick Keys row)"),
            (#"asyncAfter"#, "a timed nudge"),
            (#"\bCapsule\("#, "a bare Capsule (Look.pill: the continuous one strokes a bar at each end)"),
        ]
        for name in Self.appOwned where name != "Look" {
            let text = try source(name)
            for (pattern, what) in rules {
                let re = try NSRegularExpression(pattern: pattern)
                for m in re.matches(in: text, range: NSRange(text.startIndex..., in: text)) {
                    let line = text[..<Range(m.range, in: text)!.lowerBound].filter { $0 == "\n" }.count + 1
                    XCTFail("\(name).swift:\(line): \(what)")
                }
            }
        }
    }

    func testTipsKeepBoardTalk() {
        XCTAssertEqual(HouseTips.problems(HouseTips.all), [])
        // the per-row CPU tip at the widest numbers a Mac gives (128 cores)
        let wide = HouseTips.agentCPU(outside: 12800, inside: 12800, laneCores: 128)
        XCTAssertEqual(HouseTips.problems([wide]), [], wide.body)
        XCTAssertEqual(HouseTips.agentCPU(outside: 740, inside: 380, laneCores: 4).body, "7.4 cores outside the line, 3.8 inside. Lane: 4 cores.")
        XCTAssertEqual(HouseTips.agentCPU(outside: 740, inside: 380, laneCores: nil).body, "7.4 cores outside the line, 3.8 inside.")
    }

    /// SOP retrofit 5a: today's view stays. Every part of the popover it shows today starts on; Agents can be hidden.
    func testThePopoverAreaKeepsTodaysView() throws {
        let p = try XCTUnwrap(CustomizeArea.all.first { $0.id == "popover" })
        XCTAssertEqual(p.fields.map(\.id), ["load", "bar", "pool", "running", "line", "agents", "other", "lanes"])
        XCTAssertTrue(p.fields.allSatisfy(\.on))
        XCTAssertEqual(p.field("other")?.needs, "agents")
        XCTAssertEqual(CustomizeArea.all.flatMap(\.problems), [])
    }
}
