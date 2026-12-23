import XCTest
@testable import CPUGuard

final class HouseRulesTests: XCTestCase {
    static let appOwned = ["StepRule", "ActivityRing", "AgentsModel", "AgentsView", "CPUGuardApp", "Chips", "Connect", "CustomizePanes", "CustomizeTable", "FitRow",
                           "GuardCLI", "GuardModel", "GuardStatus", "HouseConfig", "JobFacts", "LinkPanes", "LoginItem", "Look",
                           "MachineModel", "MachineStats", "PeerStrip", "PopoverView", "Presets", "Prefs", "Procs", "QuickKeyTable",
                           "Pace", "Rings", "RowDrops", "Shown", "Smoke", "TipTable", "Upkeep", "WhoUses", "WorkRowView", "WorkRows"]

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
        let wide = HouseTips.agentCPU(outside: 12800, inside: 12800, laneCores: 128)
        XCTAssertEqual(HouseTips.problems([wide]), [], wide.body)
        XCTAssertEqual(HouseTips.agentCPU(outside: 740, inside: 380, laneCores: 4).body, "7.4 cores outside the line, 3.8 inside. Lane: 4 cores.")
        XCTAssertEqual(HouseTips.agentCPU(outside: 740, inside: 380, laneCores: nil).body, "7.4 cores outside the line, 3.8 inside.")
    }

    func testCustomizeStartsMinimalWithJsDefaults() throws {
        XCTAssertEqual(CustomizeArea.all.map(\.id), ["display", "rows", "colors", "links", "behaviour", "presets"])
        XCTAssertEqual(CustomizeArea.all.flatMap(\.problems), [])
        let display = try XCTUnwrap(CustomizeArea.all.first { $0.id == "display" })
        XCTAssertEqual(display.fields.filter(\.on).map(\.id), ["memory", "cpu", "network", "jobram", "cores"])
        XCTAssertEqual(display.field("load")?.on, false, "J: load averages off by default")
        let rows = try XCTUnwrap(CustomizeArea.all.first { $0.id == "rows" })
        XCTAssertEqual(rows.field("label")?.on, false, "J: the job's own words off by default")
        XCTAssertEqual(CustomizeArea.all.first { $0.id == "behaviour" }?.field("login")?.on, true, "J: starts at login by default")
    }
}
