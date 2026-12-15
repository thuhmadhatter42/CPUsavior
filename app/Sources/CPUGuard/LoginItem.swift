import Foundation
import ServiceManagement

enum LoginAction: Equatable {
    case none
    case register
    case reregister
    case unregister
    case leaveAlone
}

enum LoginPlan {
    static let home = "/Applications/CPU Savior.app"

    static func decide(wanted: Bool, runningPath: String, registered: Bool, registeredPath: String?) -> LoginAction {
        guard runningPath == home else { return .leaveAlone }
        switch (wanted, registered) {
        case (true, false): return .register
        case (true, true): return registeredPath == runningPath ? .none : .reregister
        case (false, true): return .unregister
        case (false, false): return .none
        }
    }
}

@MainActor
enum LoginItem {
    private static let pathKey = "loginItemRegisteredPath"

    static func sync(wanted: Bool, runningPath: String = Bundle.main.bundlePath, defaults: UserDefaults = .standard) {
        guard #available(macOS 13, *) else {
            if wanted { AppLog.shared.warn("login", "start at login needs macOS 13 or later; this Mac runs \(ProcessInfo.processInfo.operatingSystemVersionString)") }
            return
        }
        let service = SMAppService.mainApp
        let registered = service.status == .enabled || service.status == .requiresApproval
        let action = LoginPlan.decide(wanted: wanted, runningPath: runningPath, registered: registered, registeredPath: defaults.string(forKey: pathKey))
        switch action {
        case .none:
            return
        case .leaveAlone:
            AppLog.shared.info("login", "start at login left alone: running from \(runningPath), only \(LoginPlan.home) owns it")
        case .register:
            apply(service, "on", defaults: defaults, path: runningPath) { try service.register() }
        case .unregister:
            apply(service, "off", defaults: defaults, path: nil) { try service.unregister() }
        case .reregister:
            AppLog.shared.info("login", "start at login was registered for another copy (\(defaults.string(forKey: pathKey) ?? "unknown")); moving it to \(runningPath)")
            apply(service, "on", defaults: defaults, path: runningPath) {
                do { try service.unregister() } catch { AppLog.shared.warn("login", "removing the old copy's start at login failed: \(error.localizedDescription); registering this copy anyway") }
                try service.register()
            }
        }
    }

    @available(macOS 13, *)
    private static func apply(_ service: SMAppService, _ word: String, defaults: UserDefaults, path: String?, _ change: () throws -> Void) {
        do {
            try change()
            if let path { defaults.set(path, forKey: pathKey) } else { defaults.removeObject(forKey: pathKey) }
            AppLog.shared.info("login", "start at login \(word): status \(words(service.status))")
        } catch {
            AppLog.shared.error("login", "start at login \(word) failed: \(error.localizedDescription)")
        }
    }

    static var state: String {
        guard #available(macOS 13, *) else { return "needs macOS 13" }
        return words(SMAppService.mainApp.status)
    }

    @available(macOS 13, *)
    private static func words(_ s: SMAppService.Status) -> String {
        switch s {
        case .enabled: return "on"
        case .notRegistered: return "off"
        case .requiresApproval: return "waiting for approval in System Settings, Login Items"
        case .notFound: return "not found"
        @unknown default: return "unknown (\(s.rawValue))"
        }
    }
}
