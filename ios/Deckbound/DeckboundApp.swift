import SwiftUI

@main
struct DeckboundApp: App {
    @State private var state = AppState()
    @State private var household = Household()

    var body: some Scene {
        WindowGroup {
            Group {
                if state.restoring {
                    ProgressView()
                } else if state.user == nil {
                    LoginView()
                } else {
                    TabView {
                        NavigationStack { CollectionView() }
                            .tabItem { Label("Collection", systemImage: "square.stack.3d.up") }
                        NavigationStack { CardsView() }
                            .tabItem { Label("Cards", systemImage: "square.grid.2x2") }
                        NavigationStack { DecksView() }
                            .tabItem { Label("Decks", systemImage: "square.3.layers.3d") }
                        NavigationStack { ActivityView() }
                            .tabItem { Label("Activity", systemImage: "waveform.path.ecg") }
                        NavigationStack { ProfileView() }
                            .tabItem { Label("Me", systemImage: "person.crop.circle") }
                    }
                    .toolbarBackground(Color(hex: 0x0c0e16).opacity(0.88), for: .tabBar)
                    .task { await household.refresh() }
                }
            }
            .environment(state)
            .environment(household)
            .preferredColorScheme(.dark)
            .tint(Theme.accent)
            .foregroundStyle(Theme.text)
            .task { await state.restore() }
        }
    }
}
