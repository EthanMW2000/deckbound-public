import Foundation
import Observation

@MainActor @Observable
final class AppState {
    private(set) var user: Me?
    private(set) var restoring = true
    private(set) var server: String
    private(set) var household: Household
    var isHousehold: Bool { user?.isHousehold ?? true }

    init() {
        var server = UserDefaults.standard.string(forKey: "server") ?? ""
        let token: String?
        #if DEBUG
        if UITestAPI.isEnabled {
            server = "https://deckbound.invalid/api"
            token = "ui-test-token"
        } else {
            token = Keychain.load("token")
        }
        #else
        token = Keychain.load("token")
        #endif
        self.server = server
        API.shared.configure(server: URL(string: server) ?? URL(string: API.defaultServer)!, token: token)
        household = Household(sessionID: API.shared.sessionID)
        API.shared.onUnauthorized = { [weak self] in self?.forget() }
    }

    func restore() async {
        defer { restoring = false }
        guard API.shared.token != nil else { return }
        let sessionID = household.sessionID
        do {
            let me: Me = try await API.shared.get("me")
            guard household.sessionID == sessionID else { return }
            user = me
        } catch is CancellationError {
        } catch {
            guard household.sessionID == sessionID else { return }
            // Offline: stay signed in with no user details until the next launch.
            user = Me(userId: "", username: "", displayName: "")
        }
    }

    /// Points the client at a server before signing in; returns false if it isn't a usable URL.
    func setServer(_ raw: String) -> Bool {
        var s = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        while s.hasSuffix("/") { s.removeLast() }
        if !s.contains("://") { s = "https://" + s }
        guard let url = URL(string: s), url.host() != nil, ["http", "https"].contains(url.scheme ?? "") else { return false }
        if url != API.shared.baseURL { forget(server: url) }
        server = s
        UserDefaults.standard.set(s, forKey: "server")
        return true
    }

    func signedIn(_ s: SessionOut) {
        Keychain.save(s.token, account: "token")
        resetHousehold(server: API.shared.baseURL, token: s.token)
        user = s.user
    }

    func signOut() async {
        let server = API.shared.baseURL
        let token = API.shared.token
        forget()
        if let token { await API.shared.logout(server: server, token: token) }
    }

    private func forget(server: URL? = nil) {
        Keychain.delete("token")
        resetHousehold(server: server ?? API.shared.baseURL, token: nil)
        user = nil
    }

    private func resetHousehold(server: URL, token: String?) {
        household.clear()
        API.shared.configure(server: server, token: token)
        household = Household(sessionID: API.shared.sessionID)
    }
}

/// People and decks, shared by every tab (pickers for "who owns it" and "which deck").
@Observable
final class Household {
    let sessionID: UUID
    private(set) var people: [Person] = []
    private(set) var decks: [DeckSummary] = []
    private var magicDecks: [DeckSummary] = []

    init(sessionID: UUID) { self.sessionID = sessionID }

    func clear() {
        people = []
        decks = []
        magicDecks = []
    }

    func name(_ id: String?) -> String { people.first { $0.id == id }?.displayName ?? "" }

    func decks(for game: String) -> [DeckSummary] { game == CardGame.magic.rawValue ? magicDecks : decks }

    @MainActor
    func refresh() async {
        guard isCurrent, API.shared.token != nil else { return }
        let p: [Person]? = try? await API.shared.get("people")
        guard isCurrent, !Task.isCancelled else { return }
        if let p { people = p }
        let d: [DeckSummary]? = try? await API.shared.get("decks")
        guard isCurrent, !Task.isCancelled else { return }
        if let d { decks = d }
        let magic: [DeckSummary]? = try? await API.shared.get("decks", query: ["game": CardGame.magic.rawValue])
        guard isCurrent, !Task.isCancelled else { return }
        if let magic { magicDecks = magic }
    }

    @MainActor
    var isCurrent: Bool { sessionID == API.shared.sessionID }
}
