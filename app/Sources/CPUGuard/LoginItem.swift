import Foundation
import Security
import ServiceManagement

enum LoginAction: Equatable {
    case none
    case register
    case reregister
    case unregister
    case userTurnedOff
    case leaveAlone
}

enum LoginPlan {
    static let home = "/Applications/CPU Savior.app"

    enum Recorded { case none, thisCopy, otherCopy }

    struct Rule { let wanted: Bool; let registered: Bool; let recorded: Recorded; let action: LoginAction }

    static let rules: [Rule] = [
        Rule(wanted: true, registered: true, recorded: .none, action: .reregister),
        Rule(wanted: true, registered: true, recorded: .thisCopy, action: .none),
        Rule(wanted: true, registered: true, recorded: .otherCopy, action: .reregister),
        Rule(wanted: true, registered: false, recorded: .none, action: .register),
        Rule(wanted: true, registered: false, recorded: .thisCopy, action: .userTurnedOff),
        Rule(wanted: true, registered: false, recorded: .otherCopy, action: .register),
        Rule(wanted: false, registered: true, recorded: .none, action: .unregister),
        Rule(wanted: false, registered: true, recorded: .thisCopy, action: .unregister),
        Rule(wanted: false, registered: true, recorded: .otherCopy, action: .unregister),
        Rule(wanted: false, registered: false, recorded: .none, action: .none),
        Rule(wanted: false, registered: false, recorded: .thisCopy, action: .none),
        Rule(wanted: false, registered: false, recorded: .otherCopy, action: .none),
    ]

    static func decide(wanted: Bool, runningPath: String, registered: Bool, registeredPath: String?, rules: [Rule] = LoginPlan.rules, log: AppLog = .shared,
                       onGap: (String) -> Void = { assertionFailure($0) }) -> LoginAction {
        guard runningPath == home else { return .leaveAlone }
        let recorded: Recorded = registeredPath == nil ? .none : (registeredPath == runningPath ? .thisCopy : .otherCopy)
        guard let rule = rules.first(where: { $0.wanted == wanted && $0.registered == registered && $0.recorded == recorded }) else {
            log.error("login", "no plan for wanted \(wanted), registered \(registered), recorded \(recorded); leaving start at login alone")
            onGap("LoginPlan.rules has no row for wanted \(wanted), registered \(registered), recorded \(recorded)")
            return .leaveAlone
        }
        return rule.action
    }
}

struct LoginSystem {
    var registered: () -> Bool
    var register: () throws -> Void
    var unregister: () throws -> Void
    var status: () -> String
}

@MainActor
enum LoginItem {
    private static let pathKey = "loginItemRegisteredPath"
    private static let signerKey = "loginItemRegisteredSigner"

    nonisolated static var currentSigner: String {
        var code: SecCode?
        var file: SecStaticCode?
        var info: CFDictionary?
        var status = SecCodeCopySelf([], &code)
        if status == errSecSuccess, let code { status = SecCodeCopyStaticCode(code, [], &file) }
        if status == errSecSuccess, let file { status = SecCodeCopySigningInformation(file, SecCSFlags(rawValue: kSecCSSigningInformation), &info) }
        guard status == errSecSuccess, let info = info as? [String: Any] else {
            AppLog.shared.error("login", "could not read this copy's signature (OSStatus \(status)); start at login treats it as unsigned")
            return ""
        }
        return info[kSecCodeInfoTeamIdentifier as String] as? String ?? ""
    }

    nonisolated static var live: LoginSystem? {
        guard #available(macOS 13, *) else { return nil }
        let service = SMAppService.mainApp
        return LoginSystem(
            registered: { service.status == .enabled || service.status == .requiresApproval },
            register: { try service.register() },
            unregister: { try service.unregister() },
            status: { words(service.status) })
    }

    static func sync(wanted: Bool, runningPath: String = Bundle.main.bundlePath, defaults: UserDefaults = .standard,
                     system: LoginSystem? = live, signer: String = currentSigner, log: AppLog = .shared, onUserOff: () -> Void) {
        guard let system else {
            if wanted { log.warn("login", "start at login needs macOS 13 or later; this Mac runs \(ProcessInfo.processInfo.operatingSystemVersionString)") }
            return
        }
        let recorded = defaults.string(forKey: pathKey)
        let resigned = recorded != nil && (defaults.string(forKey: signerKey) ?? "") != signer
        if resigned { log.info("login", "start at login was recorded under another signature; macOS may have dropped it, so that is not read as switched off") }
        let action = LoginPlan.decide(wanted: wanted, runningPath: runningPath, registered: system.registered(),
                                      registeredPath: resigned ? recorded.map { "\($0) (other signature)" } : recorded)
        switch action {
        case .none:
            return
        case .leaveAlone:
            log.info("login", "start at login left alone: running from \(runningPath), only \(LoginPlan.home) owns it")
        case .register:
            if let recorded { log.info("login", "start at login was recorded for another copy or signature (\(recorded)) and is not in the system's list; registering \(runningPath)") }
            apply(system, "on", defaults: defaults, path: runningPath, signer: signer, log: log) { try system.register() }
        case .unregister:
            apply(system, "off", defaults: defaults, path: nil, signer: signer, log: log) { try system.unregister() }
        case .userTurnedOff:
            defaults.removeObject(forKey: pathKey)
            defaults.removeObject(forKey: signerKey)
            log.info("login", "start at login was switched off in System Settings, Login Items; Customize now says off too")
            onUserOff()
        case .reregister:
            log.info("login", "start at login was registered for another copy or signature (\(recorded ?? "unknown")); registering \(runningPath) again")
            apply(system, "on", defaults: defaults, path: runningPath, signer: signer, log: log) {
                do { try system.unregister() } catch { log.warn("login", "removing the old copy's start at login failed: \(error.localizedDescription); registering this copy anyway") }
                try system.register()
            }
        }
    }

    private static func apply(_ system: LoginSystem, _ word: String, defaults: UserDefaults, path: String?, signer: String, log: AppLog, _ change: () throws -> Void) {
        do {
            try change()
            if let path {
                defaults.set(path, forKey: pathKey)
                defaults.set(signer, forKey: signerKey)
            } else {
                defaults.removeObject(forKey: pathKey)
                defaults.removeObject(forKey: signerKey)
            }
            log.info("login", "start at login \(word): status \(system.status())")
        } catch {
            log.error("login", "start at login \(word) failed: \(error.localizedDescription)")
        }
    }

    static var state: String {
        guard let live else { return "needs macOS 13" }
        return live.status()
    }

    @available(macOS 13, *)
    nonisolated private static func words(_ s: SMAppService.Status) -> String {
        switch s {
        case .enabled: return "on"
        case .notRegistered: return "off"
        case .requiresApproval: return "waiting for approval in System Settings, Login Items"
        case .notFound: return "not found"
        @unknown default: return "unknown (\(s.rawValue))"
        }
    }
}
