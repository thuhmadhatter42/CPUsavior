import XCTest
@testable import CPUGuard

/// The fake CLI's samples and the engine's own samples against the frozen schemas (docs/*-schema.json): every
/// required key present, every enum value allowed. The fake is what every other test reads, so it may not drift from
/// the contract the real CLI keeps.
final class SchemaTests: XCTestCase {
    static var docs: URL {
        GuardTests.fakeDir.deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
            .appendingPathComponent("docs")
    }

    private func json(_ url: URL) throws -> Any { try JSONSerialization.jsonObject(with: Data(contentsOf: url), options: [.fragmentsAllowed]) }

    /// The schema subset these documents use: object required + properties, array items, enum.
    private func problems(_ value: Any, _ schema: [String: Any], _ path: String = "$") -> [String] {
        var out: [String] = []
        if let allowed = schema["enum"] as? [Any] {
            let ok = allowed.contains { a in
                (a is NSNull && value is NSNull) || ((a as? String).map { $0 == value as? String } ?? false)
                    || ((a as? Int).map { $0 == value as? Int } ?? false)
            }
            if !ok { out.append("\(path): \(value) is not one of \(allowed)") }
        }
        if let obj = value as? [String: Any] {
            for k in schema["required"] as? [String] ?? [] where obj[k] == nil { out.append("\(path): missing \(k)") }
            for (k, sub) in schema["properties"] as? [String: [String: Any]] ?? [:] {
                if let v = obj[k] { out += problems(v, sub, "\(path).\(k)") }
            }
        }
        if let arr = value as? [Any], let items = schema["items"] as? [String: Any] {
            for (i, v) in arr.enumerated() { out += problems(v, items, "\(path)[\(i)]") }
        }
        return out
    }

    /// The full shape: every key a document sends is documented, and every documented key is sent (what the engine's
    /// own test holds its status output to). For the samples, which stand in for what today's CLI prints.
    private func shapeProblems(_ value: Any, _ schema: [String: Any], _ path: String = "$") -> [String] {
        var out: [String] = []
        if let obj = value as? [String: Any], let props = schema["properties"] as? [String: [String: Any]] {
            for k in obj.keys.sorted() where props[k] == nil { out.append("\(path): \(k) is not in the schema") }
            for k in props.keys.sorted() where obj[k] == nil { out.append("\(path): \(k) is not sent") }
            for (k, sub) in props { if let v = obj[k] { out += shapeProblems(v, sub, "\(path).\(k)") } }
        }
        if let arr = value as? [Any], let items = schema["items"] as? [String: Any] {
            for (i, v) in arr.enumerated() { out += shapeProblems(v, items, "\(path)[\(i)]") }
        }
        return out
    }

    private func check(_ sample: URL, against schemaName: String) throws {
        let schema = try XCTUnwrap(try json(Self.docs.appendingPathComponent(schemaName)) as? [String: Any])
        XCTAssertEqual(problems(try json(sample), schema), [], sample.lastPathComponent)
    }

    func testTheCheckerCatchesAMissingKey() throws {
        let schema = try XCTUnwrap(try json(Self.docs.appendingPathComponent("procs-schema.json")) as? [String: Any])
        let bad: [String: Any] = ["at": "t", "logical_cpus": 1, "load": [0, 0, 0], "other": [],
                                  "agents": [["claude_pid": 1, "top": [["comm": "x", "kind": "nope"]]]]]
        let found = problems(bad, schema)
        XCTAssertTrue(found.contains("$.agents[0].top[0]: missing pid"), "\(found)")
        XCTAssertTrue(found.contains { $0.hasPrefix("$.agents[0].top[0].kind: nope is not one of") }, "\(found)")
    }

    func testProcsSamplesKeepTheContract() throws {
        try check(GuardTests.fakeDir.appendingPathComponent("procs-sample.json"), against: "procs-schema.json")
        try check(Self.docs.appendingPathComponent("procs-sample.json"), against: "procs-schema.json")
    }

    func testStatusSamplesKeepTheContract() throws {
        let schema = try XCTUnwrap(try json(Self.docs.appendingPathComponent("status-schema.json")) as? [String: Any])
        let samples = ["status-sample.json", "status-idle-sample.json", "status-load-sample.json"].map { GuardTests.fakeDir.appendingPathComponent($0) }
            + [Self.docs.appendingPathComponent("status-sample.json")]
        for url in samples {
            try check(url, against: "status-schema.json")
            XCTAssertEqual(shapeProblems(try json(url), schema), [], "\(url.lastPathComponent): not the shape today's CLI sends")
        }
    }

    func testTheShapeCheckCatchesAnUndocumentedAndAnUnsentKey() throws {
        let schema = try XCTUnwrap(try json(Self.docs.appendingPathComponent("status-schema.json")) as? [String: Any])
        var doc = try XCTUnwrap(try json(GuardTests.fakeDir.appendingPathComponent("status-sample.json")) as? [String: Any])
        doc["default_cores"] = nil
        doc["made_up"] = 1
        XCTAssertEqual(shapeProblems(doc, schema), ["$: made_up is not in the schema", "$: default_cores is not sent"])
    }

    /// What the fake answers after a rule is added still keeps the contract (gate_rule custom:r-<n>, kind custom).
    func testTheFakesProcsAnswerKeepsTheContract() throws {
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent("fake-cpu-guard-\(UUID().uuidString)")
        setenv("FAKE_CPU_GUARD_DIR", dir.path, 1)
        defer { unsetenv("FAKE_CPU_GUARD_DIR"); try? FileManager.default.removeItem(at: dir) }
        let cli = GuardCLI(path: GuardTests.fakeDir.appendingPathComponent("cpu-guard").path)
        guard case .success = cli.run(.ruleAdd(comm: "Google Chrome", label: "t")) else { return XCTFail("rule add") }
        guard case let .success(r) = cli.run(.procs) else { return XCTFail("procs") }
        let schema = try XCTUnwrap(try json(Self.docs.appendingPathComponent("procs-schema.json")) as? [String: Any])
        XCTAssertEqual(problems(try JSONSerialization.jsonObject(with: r.stdout), schema), [])
    }
}
