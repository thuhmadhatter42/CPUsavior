import Combine
import Foundation
import Sparkle
import SwiftUI

final class AppUpdater: ObservableObject {
    @Published private(set) var canCheck = false
    private let controller: SPUStandardUpdaterController?

    init(bundle: Bundle = .main) {
        guard AppUpdater.isUpdatable(bundle: bundle) else {
            controller = nil
            AppLog.shared.info("update", "no updater: not a bundled app with SUFeedURL")
            return
        }
        let c = SPUStandardUpdaterController(startingUpdater: true, updaterDelegate: nil, userDriverDelegate: nil)
        controller = c
        c.updater.publisher(for: \.canCheckForUpdates).receive(on: DispatchQueue.main).assign(to: &$canCheck)
        AppLog.shared.info("update", "Sparkle, feed \(c.updater.feedURL?.absoluteString ?? "none"), automatic checks \(c.updater.automaticallyChecksForUpdates ? "on" : "off")")
    }

    static func isUpdatable(bundle: Bundle) -> Bool {
        bundle.bundleURL.pathExtension == "app" && bundle.object(forInfoDictionaryKey: "SUFeedURL") is String
    }

    private var checkedAtLaunch = false

    func checkInBackgroundAtLaunch() {
        guard !checkedAtLaunch else { return }
        checkedAtLaunch = true
        guard let c = controller else {
            AppLog.shared.info("update", "launch check skipped (no updater)")
            return
        }
        AppLog.shared.info("update", "launch check (Sparkle, in the background)")
        c.updater.checkForUpdatesInBackground()
    }

    func checkForUpdates() {
        DispatchQueue.main.async {
            guard let c = self.controller, c.updater.canCheckForUpdates else {
                AppLog.shared.warn("update", "Check for Updates pressed but the updater cannot check right now")
                return
            }
            AppLog.shared.info("update", "user asked to check for updates")
            c.checkForUpdates(nil)
        }
    }
}

struct CheckForUpdatesButton: View {
    @ObservedObject var updater: AppUpdater
    var body: some View {
        Button("Check for Updates…") { updater.checkForUpdates() }
            .disabled(!updater.canCheck)
    }
}

struct UpdateCommands: Commands {
    @ObservedObject var updater: AppUpdater
    var body: some Commands {
        CommandGroup(after: .appInfo) { CheckForUpdatesButton(updater: updater) }
    }
}
