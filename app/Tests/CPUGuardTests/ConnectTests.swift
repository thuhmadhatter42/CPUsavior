import AppKit
import Combine
import SwiftUI
import XCTest
@testable import CPUGuard

/// Everything runs in a temp folder: a fake "Claude Code" folder, a fake home, a fake trash. The repo's REAL
/// install.sh / uninstall.sh are the kit (that is what the build copies into the app), never the live ~/.claude.
final class ConnectTests: XCTestCase {
    private var tmp: URL!
    private var claude: URL!
    private var kit: URL!                  // a fake kit: only a VERSION file (for the state tests)
    private var env: [String: String] = [:]

    /// The repo root, from this file: <repo>/app/Tests/CPUGuardTests/ConnectTests.swift
    private var repo: URL { URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
        .deletingLastPathComponent().deletingLastPathComponent() }

    override func setUpWithError() throws {
        let fm = FileManager.default
        tmp = fm.temporaryDirectory.appendingPathComponent("ConnectTests-\(UUID().uuidString)")
        claude = tmp.appendingPathComponent("home/.claude")
        kit = tmp.appendingPathComponent("kit")
        try fm.createDirectory(at: kit, withIntermediateDirectories: true)
        try "0.1.2\n".write(to: kit.appendingPathComponent("VERSION"), atomically: true, encoding: .utf8)
        let trash = tmp.appendingPathComponent("trash"), fake = tmp.appendingPathComponent("fake-trash")
        try fm.createDirectory(at: trash, withIntermediateDirectories: true)
        try "#!/bin/sh\nfor p in \"$@\"; do mv \"$p\" \"\(trash.path)/$(basename \"$p\").$$\"; done\n".write(to: fake, atomically: true, encoding: .utf8)
        try fm.setAttributes([.posixPermissions: 0o755], ofItemAtPath: fake.path)
        env = ProcessInfo.processInfo.environment
        env["HOME"] = tmp.appendingPathComponent("home").path
        env["CPU_GUARD_CLAUDE_DIR"] = claude.path
        env["CPU_GUARD_SETTINGS"] = claude.appendingPathComponent("settings.json").path
        env["CPU_GUARD_HOME"] = tmp.appendingPathComponent("guard-home").path
        env["CPU_GUARD_TRASH"] = fake.path
        XCTAssertTrue(claude.path.hasPrefix(fm.temporaryDirectory.path), "never the live ~/.claude")
    }

    override func tearDown() { try? FileManager.default.removeItem(at: tmp) }

    private func paths(kit k: URL? = nil) -> ConnectPaths { ConnectPaths(claudeDir: claude, kit: k ?? kit) }

    private func installFakeCLI(printing text: String, exit code: Int = 0) throws {
        let dir = claude.appendingPathComponent("scripts")
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        let f = dir.appendingPathComponent("cpu-guard")
        try "#!/bin/sh\necho '\(text)'\nexit \(code)\n".write(to: f, atomically: true, encoding: .utf8)
        try FileManager.default.setAttributes([.posixPermissions: 0o755], ofItemAtPath: f.path)
    }

    // MARK: version compare

    func testDottedVersionsCompareAsNumbers() {
        XCTAssertEqual(DottedVersion.compare("0.1.10", "0.1.2"), .orderedDescending, "10 is more than 2, not a text compare")
        XCTAssertEqual(DottedVersion.compare("0.1.1", "0.1.2"), .orderedAscending)
        XCTAssertEqual(DottedVersion.compare("0.1.2", "0.1.2"), .orderedSame)
        XCTAssertEqual(DottedVersion.compare("0.1", "0.1.0"), .orderedSame, "a missing part is 0")
        XCTAssertEqual(DottedVersion.compare("1.0.0", "0.9.9"), .orderedDescending)
        XCTAssertEqual(DottedVersion.compare("cpu-guard 0.1.2 (fake)", "0.1.2"), .orderedSame, "the first number in the text")
        XCTAssertNil(DottedVersion.compare("none", "0.1.2"))
        XCTAssertNil(DottedVersion.parse(""))
    }

    // MARK: the card's three states (plus no Claude Code)

    func testNoClaudeFolderMeansClaudeIsNotInstalled() {
        XCTAssertEqual(ConnectProbe.state(paths: paths()), .claudeMissing)
        XCTAssertFalse(ConnectState.claudeMissing.canConnect, "the button is disabled")
        XCTAssertTrue(ConnectState.claudeMissing.needsCard)
    }

    func testMissingCommandOffersConnect() throws {
        try FileManager.default.createDirectory(at: claude, withIntermediateDirectories: true)
        let s = ConnectProbe.state(paths: paths())
        XCTAssertEqual(s, .notConnected)
        XCTAssertTrue(s.canConnect); XCTAssertTrue(s.needsCard)
    }

    func testOlderCommandOffersUpdate() throws {
        try FileManager.default.createDirectory(at: claude, withIntermediateDirectories: true)
        try installFakeCLI(printing: "0.1.1")
        let s = ConnectProbe.state(paths: paths())
        XCTAssertEqual(s, .older(installed: "0.1.1", bundled: "0.1.2"))
        XCTAssertTrue(s.needsCard)
    }

    func testAnUnreadableVersionCountsAsOlder() throws {
        try FileManager.default.createDirectory(at: claude, withIntermediateDirectories: true)
        try installFakeCLI(printing: "boom", exit: 1)
        XCTAssertEqual(ConnectProbe.state(paths: paths()), .older(installed: nil, bundled: "0.1.2"))
    }

    func testCurrentOrNewerCommandShowsNoCard() throws {
        try FileManager.default.createDirectory(at: claude, withIntermediateDirectories: true)
        for v in ["0.1.2", "0.1.3", "0.1.10", "1.0.0"] {
            try installFakeCLI(printing: v)
            let s = ConnectProbe.state(paths: paths())
            XCTAssertEqual(s, .current(v), v)
            XCTAssertFalse(s.needsCard, "installed \(v) >= bundled 0.1.2: no card")
        }
    }

    func testTheCardTextForEachState() {
        XCTAssertEqual(ConnectCard.title(.claudeMissing), "Claude Code isn't installed")
        XCTAssertEqual(ConnectCard.title(.notConnected), "Connect to Claude Code")
        XCTAssertTrue(ConnectCard.title(.older(installed: "0.1.1", bundled: "0.1.2")).hasPrefix("Connect to Claude Code"))
        XCTAssertTrue(ConnectCard.body(.older(installed: "0.1.1", bundled: "0.1.2")).contains("0.1.1"))
        XCTAssertTrue(ConnectCard.body(.older(installed: "0.1.1", bundled: "0.1.2")).contains("0.1.2"))
        XCTAssertTrue(ConnectCard.body(.claudeMissing).contains(House.appName))
        XCTAssertEqual(ConnectCard.body(.current("0.1.2")), "")
    }

    @MainActor
    func testTheCardRendersInEveryState() {
        for s in [ConnectState.claudeMissing, .notConnected, .older(installed: "0.1.1", bundled: "0.1.2")] {
            let host = NSHostingView(rootView: ConnectCard(model: ConnectModel(state: s)).frame(width: 388).accentRoot())
            host.layoutSubtreeIfNeeded()
            XCTAssertGreaterThan(host.fittingSize.height, 40, "\(s)")
        }
        let quiet = NSHostingView(rootView: ConnectCard(model: ConnectModel(state: .current("0.1.2"))).frame(width: 388))
        quiet.layoutSubtreeIfNeeded()
        XCTAssertLessThan(quiet.fittingSize.height, 2, "current: no card")
    }

    @MainActor
    func testTheModelReadsTheStateOffTheMainThread() throws {
        try FileManager.default.createDirectory(at: claude, withIntermediateDirectories: true)
        try installFakeCLI(printing: "0.1.1")
        let m = ConnectModel(paths: { self.paths() })
        let got = expectation(description: "state read")
        let bag = m.$state.sink { if $0 == .older(installed: "0.1.1", bundled: "0.1.2") { got.fulfill() } }
        m.refresh()
        wait(for: [got], timeout: 10)
        bag.cancel()
    }

    // MARK: the scripts, for real, against the temp Claude folder

    private func log() -> AppLog { AppLog(directory: tmp.appendingPathComponent("logs")) }

    func testConnectRunsTheRealInstallerThenDisconnectRemovesIt() throws {
        let fm = FileManager.default
        try fm.createDirectory(at: claude, withIntermediateDirectories: true)
        try "{}\n".write(to: claude.appendingPathComponent("settings.json"), atomically: true, encoding: .utf8)
        let p = paths(kit: repo)
        let bundled = try XCTUnwrap(p.bundledVersion)
        XCTAssertEqual(ConnectProbe.state(paths: p), .notConnected)

        let l = log()
        let o = ConnectRunner.run(.connect, paths: p, env: env, log: l)
        XCTAssertTrue(o.ok, o.detail)
        XCTAssertTrue(o.message.hasPrefix("Connected"))
        XCTAssertTrue(fm.isExecutableFile(atPath: p.installedCLI.path))
        XCTAssertEqual(ConnectProbe.state(paths: p, installed: { ConnectProbe.installedVersion(of: $0, env: self.env) }), .current(bundled),
                       "the installed command reports the repo VERSION")
        let settings = try String(contentsOf: claude.appendingPathComponent("settings.json"), encoding: .utf8)
        XCTAssertTrue(settings.contains("cpu-guard-door"))
        XCTAssertFalse(fm.fileExists(atPath: NSHomeDirectory() + "/.cpu-guard-test-marker"))
        let text = try String(contentsOf: l.fileURL, encoding: .utf8)
        XCTAssertTrue(text.contains("connect: running /bin/sh"), text)
        XCTAssertTrue(text.contains("connect: exit 0"), text)
        XCTAssertTrue(text.contains("connect stdout:"), text)

        let d = ConnectRunner.run(.disconnect, paths: p, env: env, log: l)
        XCTAssertTrue(d.ok, d.detail)
        XCTAssertFalse(fm.fileExists(atPath: p.installedCLI.path))
        XCTAssertFalse(try String(contentsOf: claude.appendingPathComponent("settings.json"), encoding: .utf8).contains("cpu-guard-door"))
        XCTAssertTrue(fm.fileExists(atPath: tmp.appendingPathComponent("guard-home").path), "~/.cpu-guard is kept")
        XCTAssertEqual(ConnectProbe.state(paths: p), .notConnected)
    }

    func testAFailedRunIsShownAndLoggedWithItsStderr() throws {
        try FileManager.default.createDirectory(at: claude, withIntermediateDirectories: true)
        try "{not json".write(to: claude.appendingPathComponent("settings.json"), atomically: true, encoding: .utf8)
        let l = log()
        let o = ConnectRunner.run(.connect, paths: paths(kit: repo), env: env, log: l)
        XCTAssertFalse(o.ok)
        XCTAssertTrue(o.message.contains("exit 1"), o.message)
        XCTAssertTrue(o.message.contains("not valid JSON"), o.message)
        let text = try String(contentsOf: l.fileURL, encoding: .utf8)
        XCTAssertTrue(text.contains("ERROR [connect] connect stderr:"), text)
        XCTAssertTrue(text.contains("connect: exit 1"), text)
    }

    /// An installed command that will not say its version is an error in the log, with what it printed.
    func testAnUnreadableVersionIsLogged() throws {
        try installFakeCLI(printing: "cpu-guard: broken", exit: 3)
        let l = log()
        XCTAssertNil(ConnectProbe.installedVersion(of: paths().installedCLI, env: env, log: l))
        let text = try String(contentsOf: l.fileURL, encoding: .utf8)
        XCTAssertTrue(text.contains("ERROR [connect]") && text.contains("--version exited 3 with no version: cpu-guard: broken"), text)
    }

    func testAMissingKitIsAnErrorNotASilentNothing() throws {
        let l = log()
        let o = ConnectRunner.run(.connect, paths: ConnectPaths(claudeDir: claude, kit: nil), env: env, log: l)
        XCTAssertFalse(o.ok)
        XCTAssertTrue(try String(contentsOf: l.fileURL, encoding: .utf8).contains("ERROR [connect]"))
    }

    // MARK: the rename

    func testTheNameIsCPUSaviorEverywhereAPersonSees() throws {
        XCTAssertEqual(House.appName, "CPU Savior")
        XCTAssertEqual(House.bundleID, "com.jshriver.cpusavior")
        XCTAssertEqual(AppLog().stem, "cpu-savior")
        let res = repo.appendingPathComponent("app/Resources")
        for n in try FileManager.default.contentsOfDirectory(atPath: res.path) where ["html", "txt", "manifest"].contains((n as NSString).pathExtension) {
            let s = try String(contentsOf: res.appendingPathComponent(n), encoding: .utf8)
                .replacingOccurrences(of: "(it was CPU Guard)", with: "")   // What's New names the old name once, on purpose
            XCTAssertFalse(s.contains("CPU Guard"), "\(n) still says CPU Guard")
            XCTAssertFalse(s.contains("com.jshriver.cpuguard"), "\(n) still has the old bundle id")
        }
    }
}

final class LegacyDefaultsTests: XCTestCase {
    func testOldSettingsAreCopiedOnceAndNeverOverwrite() {
        let id = "com.test.legacy.\(UUID().uuidString)"
        let legacy = UserDefaults.standard
        legacy.setPersistentDomain(["accent": "amber", "cliPath": "/x/cpu-guard", "kept": "old"], forName: id)
        defer { legacy.removePersistentDomain(forName: id) }
        let suite = "com.test.new.\(UUID().uuidString)"
        let new = UserDefaults(suiteName: suite)!
        defer { new.removePersistentDomain(forName: suite) }
        new.set("new", forKey: "kept")
        let log = AppLog(directory: FileManager.default.temporaryDirectory.appendingPathComponent("LegacyTests-\(UUID().uuidString)"))

        let copied = LegacyDefaults.migrateOnce(from: id, into: new, legacy: legacy, log: log)
        XCTAssertEqual(copied, ["accent", "cliPath"])
        XCTAssertEqual(new.string(forKey: "accent"), "amber")
        XCTAssertEqual(new.string(forKey: "kept"), "new", "a key the new app already has is never overwritten")
        XCTAssertTrue(new.bool(forKey: LegacyDefaults.doneKey))
        XCTAssertEqual(legacy.persistentDomain(forName: id)?["accent"] as? String, "amber", "the old domain is only read")

        new.set("blue", forKey: "accent")
        XCTAssertEqual(LegacyDefaults.migrateOnce(from: id, into: new, legacy: legacy, log: log), [], "second launch: nothing")
        XCTAssertEqual(new.string(forKey: "accent"), "blue")
        let text = (try? String(contentsOf: log.fileURL, encoding: .utf8)) ?? ""
        XCTAssertTrue(text.contains("copied 2 setting(s) from \(id)"), text)
    }

    func testNothingToCopyStillMarksItDone() {
        let id = "com.test.empty.\(UUID().uuidString)"
        let suite = "com.test.new.\(UUID().uuidString)"
        let new = UserDefaults(suiteName: suite)!
        defer { new.removePersistentDomain(forName: suite) }
        let log = AppLog(directory: FileManager.default.temporaryDirectory.appendingPathComponent("LegacyTests-\(UUID().uuidString)"))
        XCTAssertEqual(LegacyDefaults.migrateOnce(from: id, into: new, legacy: .standard, log: log), [])
        XCTAssertTrue(new.bool(forKey: LegacyDefaults.doneKey))
    }
}
