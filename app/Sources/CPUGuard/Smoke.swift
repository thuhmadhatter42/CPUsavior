import Foundation

/// `CPU Savior --smoke-test <file>`: the BUILT app checks itself with no window. It proves the things only a
/// real bundle can: the bundled files are found, the version came from VERSION, the bundled uninstaller reads
/// its manifest. Writes OK (or FAIL) and one line per check into <file>; exit code 0 / 1.
enum Smoke {
    @MainActor static func run(output: URL) -> Int32 {
        var lines: [String] = [], failed = 0
        func check(_ name: String, _ ok: Bool, _ detail: String) {
            lines.append("\(ok ? "ok  " : "FAIL") \(name): \(detail)")
            if !ok { failed += 1; AppLog.shared.error("smoke", "\(name): \(detail)") }
        }
        AppLog.shared.launchLine()
        check("config", House.unfilled.isEmpty, House.unfilled.isEmpty ? House.bundleID : "unfilled \(House.unfilled)")
        check("version", House.version != "0.0.0", House.version)
        check("log written", FileManager.default.fileExists(atPath: AppLog.shared.fileURL.path), AppLog.shared.fileURL.path)
        for r in HouseDoctor.run(HouseDoctor.standardChecks()) where r.name != "Location" && r.name != "Report" {
            check("doctor \(r.name)", r.result.state != .fail, r.result.detail)
        }
        // the app's own Doctor lines (Help > Run Doctor shows these too), against the CLI the app is pointed at
        for r in HouseDoctor.run(StatusController.doctorChecks()) {
            check("doctor \(r.name)", r.result.state != .fail, r.result.detail)
        }
        let qk = QuickKeys.problems(QuickKeys.appRows + QuickKeys.standardRows)
        check("quick keys table", qk.isEmpty, qk.isEmpty ? "\(QuickKeys.appRows.count + QuickKeys.standardRows.count) rows" : qk.joined(separator: "; "))
        let tips = HouseTips.problems(HouseTips.all)
        check("tips", tips.isEmpty, tips.isEmpty ? "\(HouseTips.all.count) tips" : tips.joined(separator: "; "))
        // the guard, through the CLI the app is pointed at (the build runs this against the fake CLI)
        if ProcessInfo.processInfo.environment[House.cliEnv] != nil {
            switch GuardCLI().status() {
            case let .success(s): check("cli status", s.pool > 0, "pool \(s.pool), \(s.lanes.count) lanes, \(s.running.count) running, \(s.queue.count) waiting")
            case let .failure(e): check("cli status", false, e.description)
            }
            switch GuardCLI().procs() {
            case let .success(p): check("cli procs", !p.agents.isEmpty, "\(p.agents.count) agents, \(p.other.count) other")
            case let .failure(e): check("cli procs", false, e.description)
            }
        }
        // the bundled uninstaller, asked two questions that move nothing
        if let s = HouseUninstall.scriptURL, let m = HouseUninstall.manifestURL {
            let args = HouseUninstall.arguments(keepSettings: true, manifest: m)
            let (rc, out) = HouseUninstall.runPlain(script: s, args: args + ["--dry-run"])
            check("uninstall dry run", rc == 0 && out.contains("DONE") && out.contains("\(House.appName).app"), "rc=\(rc), \(out.split(separator: "\n").count) lines")
            let (admin, why) = HouseUninstall.needsAdmin(script: s, args: args)
            check("uninstall needs-admin answers", admin != nil, admin.map { $0 ? "yes" : "no" } ?? why)
        } else {
            check("uninstall bundled", false, "uninstall.sh or uninstall.manifest missing")
        }
        // the Claude Code kit, bundled (what Connect runs)
        let kit = ConnectPaths.current()
        let kitFiles = ["install.sh", "uninstall.sh", "VERSION", "bin/cpu-guard", "lib/houselog.py", "hooks/cpu-guard-door", "hooks/cpu-guard-door.py"]
        let missing = kitFiles.filter { f in kit.kit.map { !FileManager.default.fileExists(atPath: $0.appendingPathComponent(f).path) } ?? true }
        check("claude-connect kit", missing.isEmpty, missing.isEmpty ? "version \(kit.bundledVersion ?? "?")" : "missing \(missing)")
        check("kit version = app version", kit.bundledVersion == House.version, "\(kit.bundledVersion ?? "none") vs \(House.version)")
        // a report folder, in a temp folder (never the Desktop from a smoke test)
        let tmp = FileManager.default.temporaryDirectory.appendingPathComponent("cpu-guard-smoke-\(UUID().uuidString)")
        let (logs, sizes) = HouseReport.currentLogs()
        let (folder, problems) = HouseReport.writeFolder(body: HouseReport.body(text: "smoke"), logs: HouseReport.logSelection(logs, sizes: sizes).chosen, parent: tmp)
        check("report folder", folder != nil && problems.isEmpty, folder?.lastPathComponent ?? problems.joined(separator: "; "))
        try? FileManager.default.removeItem(at: tmp)

        let text = ([failed == 0 ? "OK" : "FAIL", "\(House.appName) \(House.version)"] + lines).joined(separator: "\n") + "\n"
        do { try text.write(to: output, atomically: true, encoding: .utf8) }
        catch { AppLog.shared.error("smoke", "could not write \(output.path): \(error.localizedDescription)"); return 1 }
        return failed == 0 ? 0 : 1
    }
}
