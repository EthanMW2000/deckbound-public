import SwiftUI
import UIKit

@main
struct DeckboundApp: App {
    @UIApplicationDelegateAdaptor(OrientationDelegate.self) private var orientationDelegate
    @State private var state = AppState()

    init() {
        #if DEBUG
        if UITestAPI.isEnabled {
            UserDefaults.standard.set(true, forKey: "showOtherOwners")
        }
        #endif
        UIScrollView.appearance().keyboardDismissMode = .interactive
        let tabAppearance = UITabBarAppearance()
        tabAppearance.configureWithOpaqueBackground()
        tabAppearance.backgroundColor = UIColor(red: 0x1c / 255.0, green: 0x21 / 255.0, blue: 0x1e / 255.0, alpha: 0.96)
        tabAppearance.shadowColor = UIColor(red: 0xa9 / 255.0, green: 0xb5 / 255.0, blue: 0xa5 / 255.0, alpha: 0.18)
        let normalColor = UIColor(red: 0xc1 / 255.0, green: 0xbd / 255.0, blue: 0xb0 / 255.0, alpha: 1.0)
        let selectedColor = UIColor(red: 0xf2 / 255.0, green: 0xba / 255.0, blue: 0x96 / 255.0, alpha: 1.0)
        tabAppearance.stackedLayoutAppearance.normal.iconColor = normalColor
        tabAppearance.stackedLayoutAppearance.normal.titleTextAttributes = [.foregroundColor: normalColor]
        tabAppearance.stackedLayoutAppearance.selected.iconColor = selectedColor
        tabAppearance.stackedLayoutAppearance.selected.titleTextAttributes = [.foregroundColor: selectedColor]
        UITabBar.appearance().standardAppearance = tabAppearance
        UITabBar.appearance().scrollEdgeAppearance = tabAppearance
    }

    var body: some Scene {
        WindowGroup {
            Group {
                if state.restoring {
                    ProgressView()
                        .frame(maxWidth: .infinity, maxHeight: .infinity)
                        .background(Backdrop())
                } else if state.user == nil {
                    LoginView()
                } else {
                    TabView {
                        NavigationStack { CollectionView() }
                            .tabItem { Label("Collection", image: DeckIcon.binder.assetName) }
                        NavigationStack { CardsView() }
                            .tabItem { Label("Cards", image: DeckIcon.cards.assetName) }
                        NavigationStack { DecksView() }
                            .tabItem { Label("Decks", image: DeckIcon.decks.assetName) }
                        NavigationStack { TrackerHubView() }
                            .tabItem { Label("Tracker", image: DeckIcon.battlefields.assetName) }
                        NavigationStack { ProfileView() }
                            .tabItem { Label(state.isHousehold ? "Household" : "Account", image: DeckIcon.household.assetName) }
                    }
                    .id(state.household.sessionID)
                    .toolbarBackground(Theme.barBg.opacity(0.96), for: .tabBar)
                    .task(id: state.household.sessionID) { await state.household.refresh() }
                }
            }
            .environment(state)
            .environment(state.household)
            .preferredColorScheme(.dark)
            .tint(Theme.accent)
            .foregroundStyle(Theme.text)
            .dismissKeyboardOnInteract()
            .task { await state.restore() }
        }
    }
}
