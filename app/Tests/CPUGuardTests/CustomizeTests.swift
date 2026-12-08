import Foundation
import XCTest
@testable import CPUGuard   // CHANGE: the app's module name

/// A store that keeps choices in memory and can be told to fail: the seam the tests drive.
private final class FakeBackend: CustomizeBackend, @unchecked Sendable {
    var saved: [String: CustomizeEntry] = [:]
    var failSave: String?
    var failLoad: String?
    var calls: [String] = []

    func load(_ view: String) async throws -> CustomizeEntry {
        calls.append("load \(view)")
        if let failLoad { throw CustomizeError.server(failLoad) }
        return saved[view] ?? CustomizeEntry()
    }

    func save(_ view: String, _ change: CustomizeChange) async throws -> CustomizeEntry {
        calls.append("save \(view) \(change.words)")
        if let failSave { throw CustomizeError.server(failSave) }
        let e = try (saved[view] ?? CustomizeEntry()).applying(change)
        saved[view] = e
        return e
    }
}

@MainActor
final class CustomizeTests: XCTestCase {
    private let area = CustomizeArea(id: "rows", title: "Rows", noun: "row", fields: [
        CustomizeField(id: "name", label: "Name", hint: "The row's name.", on: true),
        CustomizeField(id: "time", label: "Time", hint: "When it last changed.", movable: true),
        CustomizeField(id: "who", label: "Who", hint: "Who owns it.", movable: true),
        CustomizeField(id: "size", label: "Size", hint: "How big it is.", movable: true),
        CustomizeField(id: "sizebar", label: "Size bar", hint: "The size as a bar.", needs: "size"),
    ])

    // MARK: the table

    func testTheAppsTableHasNoProblems() {
        XCTAssertFalse(CustomizeArea.all.isEmpty, "CustomizeTable.swift lists no areas")
        for a in CustomizeArea.all { XCTAssertEqual(a.problems, [], a.id) }
        XCTAssertEqual(Set(CustomizeArea.all.map(\.id)).count, CustomizeArea.all.count, "two areas share an id")
    }

    func testTheTableCheckFindsMistakes() {
        let bad = CustomizeArea(id: "Bad Area", title: "x", fields: [
            CustomizeField(id: "a", label: "A", hint: "no full stop"),
            CustomizeField(id: "a", label: "", hint: "Twice."),
            CustomizeField(id: "b", label: "B", hint: "Needs a ghost.", needs: "ghost"),
        ])
        let p = bad.problems.joined(separator: "\n")
        for want in ["area id", "full stop", "used twice", "no label", "needs 'ghost'"] { XCTAssertTrue(p.contains(want), "\(want) in \(p)") }
    }

    // MARK: the entry (the same rules as house_prefs.py and customize.js)

    func testOnlyTouchedSwitchesAreKeptAndOffStaysExplicit() throws {
        let e = try CustomizeEntry().applying(.fields(["time": true])).applying(.fields(["time": false, "who": true]))
        XCTAssertEqual(e.fields, ["time": false, "who": true])
    }

    func testPresetsStartBareAndKeepTheirOwn() throws {
        var e = try CustomizeEntry().applying(.fields(["time": true])).applying(.preset("p2"))
        XCTAssertEqual(e.active, "p2")
        XCTAssertEqual(e.fields, [:], "a new preset starts bare")
        e = try e.applying(.fields(["who": true])).applying(.preset("p1"))
        XCTAssertEqual(e.fields, ["time": true])
        e = try e.applying(.reset)
        XCTAssertEqual(e.fields, [:])
        XCTAssertEqual(e.saved["p2"]?.fields, ["who": true], "reset clears only the lit preset")
    }

    func testRefusals() {
        XCTAssertThrowsError(try CustomizeEntry().applying(.preset("p9")))
        XCTAssertThrowsError(try CustomizeEntry().applying(.order(["a", "a"])))
        XCTAssertThrowsError(try CustomizeEntry().applying(.fields(["Bad Name": true])))
        let many = Dictionary(uniqueKeysWithValues: (0...CustomizeEntry.maxFields).map { ("f\($0)", true) })
        XCTAssertThrowsError(try CustomizeEntry().applying(.fields(many)))
    }

    func testDecodeTakesTheServerAnswerAndDropsJunk() throws {
        let json = #"{"ok":true,"view":"rows","active":"p2","presets":{"p1":{"fields":{"time":true},"order":[]},"p2":{"fields":{"who":false,"Bad":true,"x":"yes"},"order":["who","who","time"]}},"fields":{"who":false},"order":["who","time"]}"#
        let o = try XCTUnwrap(try JSONSerialization.jsonObject(with: Data(json.utf8)) as? [String: Any])
        let e = CustomizeEntry.decode(o)
        XCTAssertEqual(e.active, "p2")
        XCTAssertEqual(e.fields, ["who": false])
        XCTAssertEqual(e.order, ["who", "time"])
        XCTAssertEqual(e.saved["p1"]?.fields, ["time": true])
        XCTAssertEqual(CustomizeEntry.decode(e.object), e, "round trip")
        XCTAssertEqual(CustomizeEntry.decode(["active": "p1", "fields": ["time": true]]).fields, ["time": true], "a flat answer")
    }

    // MARK: the store on screen

    func testStartsBareThenEveryChangeShowsAndIsSaved() async {
        let b = FakeBackend()
        let s = CustomizeStore(area: area, backend: b)
        await s.refresh()
        XCTAssertEqual(area.fields.map { s.shows($0.id) }, [true, false, false, false, false], "bare: the name only")
        XCTAssertFalse(s.differsFromDefault)
        await s.set("size", true)
        XCTAssertTrue(s.shows("size"))
        XCTAssertEqual(b.saved["rows"]?.fields, ["size": true])
        XCTAssertTrue(s.differsFromDefault, "the dot")
        await s.toggle("sizebar")
        XCTAssertTrue(s.shows("sizebar"))
        await s.set("size", false)
        XCTAssertFalse(s.shows("sizebar"), "a field that needs another is off while that one is off")
        await s.reset()
        XCTAssertFalse(s.differsFromDefault)
        XCTAssertEqual(b.calls.first, "load rows")
    }

    func testOrderMovesAndNudges() async {
        let s = CustomizeStore(area: area, backend: FakeBackend())
        XCTAssertEqual(s.order, ["time", "who", "size"], "table order until the user moves one")
        await s.move("size", before: "time")
        XCTAssertEqual(s.order, ["size", "time", "who"])
        await s.nudge("size", by: 1)
        XCTAssertEqual(s.order, ["time", "size", "who"])
        await s.nudge("time", by: -1)
        XCTAssertEqual(s.order, ["time", "size", "who"], "nothing left of the first")
        await s.move("name", before: nil)
        XCTAssertEqual(s.order, ["time", "size", "who"], "a fixed field never moves")
        XCTAssertTrue(s.differsFromDefault)
    }

    func testPresetsOnScreen() async {
        let s = CustomizeStore(area: area, backend: FakeBackend())
        await s.set("who", true)
        await s.choosePreset("p3")
        XCTAssertFalse(s.shows("who"), "preset 3 starts bare")
        XCTAssertTrue(s.differsFromDefault, "another preset lit counts as changed")
        await s.choosePreset("p1")
        XCTAssertTrue(s.shows("who"))
    }

    func testAFailedSavePutsItBackAndSaysSo() async {
        let b = FakeBackend()
        let s = CustomizeStore(area: area, backend: b)
        await s.refresh()
        b.failSave = "disk full"
        await s.set("time", true)
        XCTAssertFalse(s.shows("time"), "the switch went back")
        XCTAssertEqual(s.problem, "Not saved: disk full")
        b.failSave = nil
        await s.set("time", true)
        XCTAssertNil(s.problem)
        XCTAssertTrue(s.shows("time"))
    }

    func testAFailedReadShowsTheLastAnswerElseTheDefaults() async {
        let b = FakeBackend()
        let s = CustomizeStore(area: area, backend: b)
        b.failLoad = "offline"
        await s.refresh()
        XCTAssertEqual(s.entry, CustomizeEntry())
        XCTAssertTrue(s.problem?.contains("did not load (offline). Showing the defaults.") ?? false, s.problem ?? "nil")
        b.failLoad = nil
        await s.set("who", true)
        b.failLoad = "offline"
        await s.refresh()
        XCTAssertTrue(s.shows("who"), "the last answer stays")
    }

    // MARK: the two stores

    func testLocalStoreRoundTrip() async throws {
        let suite = "house.customize.tests.\(UUID().uuidString)"
        let d = try XCTUnwrap(UserDefaults(suiteName: suite))
        defer { d.removePersistentDomain(forName: suite) }
        let b = LocalCustomizeBackend(defaults: d)
        let first = try await b.load("rows")
        XCTAssertEqual(first, CustomizeEntry(), "nothing stored until touched")
        XCTAssertNil(d.data(forKey: LocalCustomizeBackend.key("rows")))
        _ = try await b.save("rows", .fields(["time": false]))
        _ = try await b.save("rows", .preset("p2"))
        let e = try await LocalCustomizeBackend(defaults: d).load("rows")
        XCTAssertEqual(e.active, "p2")
        XCTAssertEqual(e.saved["p1"]?.fields, ["time": false])
        d.set(Data("{broken".utf8), forKey: LocalCustomizeBackend.key("rows"))
        do { _ = try await b.load("rows"); XCTFail("an unreadable store must throw (the store logs it)") } catch {}
    }

    func testServerStoreSpeaksThePrefsContract() async throws {
        let seen = Seen()
        let b = ServerCustomizeBackend(base: URL(string: "https://example.test/api/prefs")!,
                                       headers: { ["Authorization": "Bearer t"] },
                                       send: { r in
                                           await seen.add(r)
                                           let body = #"{"ok":true,"view":"rows","active":"p1","presets":{"p1":{"fields":{"who":true},"order":[]}}}"#
                                           return (Data(body.utf8), HTTPURLResponse(url: r.url!, statusCode: 200, httpVersion: nil, headerFields: nil)!)
                                       })
        let e = try await b.save("rows", .fields(["who": true]))
        XCTAssertEqual(e.fields, ["who": true])
        let sent = await seen.all
        let r = try XCTUnwrap(sent.first)
        XCTAssertEqual(r.url?.absoluteString, "https://example.test/api/prefs/rows")
        XCTAssertEqual(r.httpMethod, "POST")
        XCTAssertEqual(r.value(forHTTPHeaderField: "Authorization"), "Bearer t")
        XCTAssertEqual(String(data: r.httpBody ?? Data(), encoding: .utf8), #"{"fields":{"who":true}}"#)

        let refusing = ServerCustomizeBackend(base: URL(string: "https://example.test/api/prefs")!, send: { r in
            (Data(#"{"ok":false,"error":"A preset is p1, p2 or p3."}"#.utf8), HTTPURLResponse(url: r.url!, statusCode: 400, httpVersion: nil, headerFields: nil)!)
        })
        do { _ = try await refusing.load("rows"); XCTFail("a 400 must throw") } catch {
            XCTAssertEqual("\(error)", "A preset is p1, p2 or p3.", "the server's own words reach the sheet")
        }
    }
}

private actor Seen {
    var all: [URLRequest] = []
    func add(_ r: URLRequest) { all.append(r) }
}
