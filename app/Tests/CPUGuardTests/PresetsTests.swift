import XCTest
@testable import CPUGuard

@MainActor
final class PresetsTests: XCTestCase {
    private var suite: String!
    private var defaults: UserDefaults!

    override func setUp() async throws {
        suite = "PresetsTests.\(UUID().uuidString)"
        defaults = UserDefaults(suiteName: suite)
    }

    override func tearDown() async throws { defaults.removePersistentDomain(forName: suite) }

    private func center() -> CustomizeCenter {
        CustomizeCenter(areas: CustomizeArea.all, backend: LocalCustomizeBackend(defaults: defaults))
    }

    func testANamedPresetBringsBackEveryAreaTheAccentRingsAndRefresh() async throws {
        let c = center()
        let accent = AccentSettings(defaults: defaults)
        let prefs = AppPrefs(defaults: defaults)
        let presets = NamedPresets(defaults: defaults)
        let display = try XCTUnwrap(c.store("display"))
        let rows = try XCTUnwrap(c.store("rows"))

        await display.set("load", true)
        await rows.set("label", true)
        await rows.move("time", before: "cpu")
        accent.set(.amber)
        prefs.setTint(.cpu, .white)
        prefs.setRefresh(5)
        XCTAssertTrue(presets.save("  Studio  ", center: c, accent: accent, prefs: prefs))
        XCTAssertEqual(presets.names, ["Studio"])

        await display.reset()
        await rows.reset()
        accent.reset()
        prefs.setTint(.cpu, .pressure)
        prefs.setRefresh(1)
        XCTAssertFalse(display.shows("load"))

        await presets.load("Studio", center: c, accent: accent, prefs: prefs)
        XCTAssertTrue(display.shows("load"))
        XCTAssertTrue(rows.shows("label"))
        XCTAssertEqual(rows.order.filter { ["use", "time", "cpu"].contains($0) }, ["use", "time", "cpu"])
        XCTAssertEqual(accent.picked, .amber)
        XCTAssertEqual(prefs.tint(.cpu), .white)
        XCTAssertEqual(prefs.refreshSeconds, 5)

        let next = NamedPresets(defaults: defaults)
        XCTAssertEqual(next.saved["Studio"], presets.saved["Studio"], "kept across launches")
        next.delete("Studio")
        XCTAssertTrue(NamedPresets(defaults: defaults).names.isEmpty)
    }

    func testBadNamesAndMissingPresetsAreRefusedOutLoud() async {
        let presets = NamedPresets(defaults: defaults)
        XCTAssertFalse(presets.save("   ", center: center(), accent: AccentSettings(defaults: defaults), prefs: AppPrefs(defaults: defaults)))
        XCTAssertNotNil(presets.problem)
        XCTAssertFalse(presets.save(String(repeating: "x", count: 25), center: center(), accent: AccentSettings(defaults: defaults),
                                    prefs: AppPrefs(defaults: defaults)))
        await presets.load("nope", center: center(), accent: AccentSettings(defaults: defaults), prefs: AppPrefs(defaults: defaults))
        XCTAssertEqual(presets.problem, "No preset called nope.")
    }

    func testUnreadableSavedPresetsSaySoAndStartEmpty() {
        defaults.set(Data("not json".utf8), forKey: NamedPresets.key)
        let p = NamedPresets(defaults: defaults)
        XCTAssertTrue(p.names.isEmpty)
        XCTAssertNotNil(p.problem)
    }

    func testPrefsDefaultsAndRefusals() {
        let p = AppPrefs(defaults: defaults)
        XCTAssertEqual(p.refreshSeconds, House.pollSeconds)
        XCTAssertEqual(p.tint(.memory), .pressure)
        XCTAssertEqual(p.tint(.network), .accent)
        p.setRefresh(3)
        XCTAssertEqual(p.refreshSeconds, House.pollSeconds, "only 1, 2 or 5 s")
        defaults.set("fast", forKey: AppPrefs.refreshKey)
        defaults.set("plaid", forKey: AppPrefs.tintKey(.cpu))
        let q = AppPrefs(defaults: defaults)
        XCTAssertEqual(q.refreshSeconds, House.pollSeconds)
        XCTAssertEqual(q.tint(.cpu), .pressure)
    }

    func testPresetChipsSwitchEveryArea() async throws {
        let c = center()
        for s in c.stores { await s.choosePreset("p2") }
        XCTAssertEqual(Set(c.stores.map(\.entry.active)), ["p2"])
    }
}
