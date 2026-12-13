import Foundation
import ServiceManagement

@MainActor
enum LoginItem {
    static func sync(wanted: Bool) {
        guard #available(macOS 13, *) else {
            if wanted { AppLog.shared.warn("login", "start at login needs macOS 13 or later; this Mac runs \(ProcessInfo.processInfo.operatingSystemVersionString)") }
            return
        }
        let service = SMAppService.mainApp
        let on = service.status == .enabled || service.status == .requiresApproval
        guard wanted != on else { return }
        do {
            if wanted { try service.register() } else { try service.unregister() }
            AppLog.shared.info("login", "start at login \(wanted ? "on" : "off"): status \(words(service.status))")
        } catch {
            AppLog.shared.error("login", "start at login \(wanted ? "on" : "off") failed: \(error.localizedDescription)")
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
