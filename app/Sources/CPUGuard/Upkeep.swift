import Foundation

@MainActor
final class UpkeepModel: ObservableObject {
    static let shared = UpkeepModel(guardModel: GuardModel.shared)

    nonisolated static let meterSeconds: TimeInterval = 10
    nonisolated static let linkSeconds: TimeInterval = 15

    enum Chore: String, CaseIterable {
        case meter, link

        var command: GuardCommand { self == .meter ? .meterTick : .linkRefresh }
        var every: TimeInterval { self == .meter ? UpkeepModel.meterSeconds : UpkeepModel.linkSeconds }
        var answersJSON: Bool { self == .meter }
    }

    private let cli: GuardCLI
    private let log: AppLog
    private weak var guardModel: GuardModel?
    private let queue = DispatchQueue(label: "cpu-guard.upkeep")
    private var timer: Timer?
    private var last: [Chore: Date] = [:]
    private var running = Set<Chore>()
    @Published private(set) var failing: [Chore: String] = [:]
    private var nextTry: [Chore: Date] = [:]

    init(cli: GuardCLI = GuardCLI(), guardModel: GuardModel?, log: AppLog = .shared) {
        self.cli = cli
        self.log = log
        self.guardModel = guardModel
    }

    nonisolated static func due(_ chore: Chore, last: Date?, now: Date, hasLinks: Bool, nextTry: Date?) -> Bool {
        if chore == .link && !hasLinks { return false }
        if let nextTry, now < nextTry { return false }
        guard let last else { return true }
        return now.timeIntervalSince(last) >= chore.every
    }

    nonisolated static func reportedError(_ stdout: Data) -> String? {
        guard let o = try? JSONSerialization.jsonObject(with: stdout) as? [String: Any], let e = o["error"] else { return nil }
        let text = (e as? String) ?? "\(e)"
        return text.isEmpty ? "unspecified error" : text
    }

    func start() {
        log.info("upkeep", "meter tick every \(Whole.clamped(Self.meterSeconds)) s, link refresh every \(Whole.clamped(Self.linkSeconds)) s while a Mac is linked")
        let t = Timer(timeInterval: 1, repeats: true) { [weak self] _ in MainActor.assumeIsolated { self?.step() } }
        RunLoop.main.add(t, forMode: .common)
        timer = t
    }

    func stop() { timer?.invalidate(); timer = nil }

    func step(now: Date = Date()) {
        let hasLinks = !(guardModel?.status?.peers.isEmpty ?? true)
        for c in Chore.allCases where !running.contains(c)
            && Self.due(c, last: last[c], now: now, hasLinks: hasLinks, nextTry: nextTry[c]) {
            run(c, now: now)
        }
    }

    private func run(_ c: Chore, now: Date) {
        running.insert(c)
        last[c] = now
        let cli = self.cli, cmd = c.command
        queue.async {
            let r = cli.run(cmd)
            DispatchQueue.main.async { MainActor.assumeIsolated { self.took(c, r, cli.display(cmd)) } }
        }
    }

    func took(_ c: Chore, _ r: Result<CLIResult, CLIError>, _ shown: String) {
        running.remove(c)
        var outcome = r
        if case let .success(res) = r, c.answersJSON, let why = Self.reportedError(res.stdout) {
            outcome = .failure(.reported(shown, why))
        }
        switch outcome {
        case .success:
            if failing[c] != nil { log.info("upkeep", "\(shown) works again") }
            failing[c] = nil
            nextTry[c] = nil
        case let .failure(e):
            if failing[c] != e.description { log.error("upkeep", e.description) }
            failing[c] = e.description
            nextTry[c] = Date().addingTimeInterval(e.isUnknownCommand ? 60 : c.every)
        }
    }

    var problemLine: String? {
        failing.isEmpty ? nil : "Background upkeep is failing (\(failing.keys.map(\.rawValue).sorted().joined(separator: ", "))): see Help › Show Log."
    }

    var summary: [String] { failing.sorted { $0.key.rawValue < $1.key.rawValue }.map { "Last \($0.key.rawValue) error: \($0.value)" } }
}
