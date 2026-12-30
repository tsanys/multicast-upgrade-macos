import SwiftUI

@main
struct MulticastUpgradeApp: App {
    @StateObject private var model = AppModel()
    @Environment(\.scenePhase) private var scenePhase

    var body: some Scene {
        WindowGroup {
            ContentView(model: model)
                .task {
                    model.start()
                }
                .onChange(of: scenePhase) { _, phase in
                    if phase == .active {
                        model.appDidBecomeActive()
                    }
                }
        }
        .windowStyle(.hiddenTitleBar)
        .windowResizability(.contentMinSize)
        .defaultSize(width: 1240, height: 920)
        .commands {
            CommandGroup(replacing: .newItem) { }
            CommandGroup(replacing: .appInfo) {
                Button("About Multicast Upgrade Tool") {
                    model.showAbout = true
                }
            }
            CommandMenu("Tools") {
                Button("Refresh Interfaces") {
                    model.refreshInterfaces(showLog: true)
                }
                .keyboardShortcut("r", modifiers: [.command, .shift])
                .disabled(!model.canRefreshInterfaces || !model.backendReady)
                Divider()
                Button("Start Gala Sender") {
                    model.section = .gala
                    model.startGala()
                }
                .keyboardShortcut("g", modifiers: [.command, .shift])
                .disabled(model.galaRunning || !model.backendReady)
                Button("Stop Gala Sender") {
                    model.stopGala()
                }
                .keyboardShortcut(".", modifiers: [.command, .shift])
                .disabled(!model.galaRunning)
            }
        }
    }
}
