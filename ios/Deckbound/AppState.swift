import Foundation
import Observation

@Observable
final class AppState {
    var user: Me?
    var restoring = true
    var server: String

    init() {
        let url = UserDefaults.standard.string(forKey: "server").flatMap(Self.serverURL)
        server = url?.absoluteString ?? ""
        API.shared.baseURL = url
        API.shared.token = url == nil ? nil : Keychain.load("token")
        if url == nil { Keychain.delete("token") }
        API.shared.onUnauthorized = { [weak self] in
            Task { @MainActor in self?.forget() }
        }
    }

    @MainActor
    func restore() async {
        defer { restoring = false }
        guard API.shared.baseURL != nil, API.shared.token != nil else { return }
        do {
            user = try await API.shared.get("me")
        } catch let e as APIError where e.status == 401 {
            forget()
        } catch {
            // Offline: stay signed in with no user details until the next launch.
            user = Me(userId: "", username: "", displayName: "")
        }
    }

    /// Points the client at a server before signing in; returns false if it isn't a usable URL.
    func setServer(_ raw: String) -> Bool {
        guard let url = Self.serverURL(raw) else { return false }
        server = url.absoluteString
        UserDefaults.standard.set(url.absoluteString, forKey: "server")
        API.shared.baseURL = url
        return true
    }

    private static func serverURL(_ raw: String) -> URL? {
        var s = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !s.isEmpty else { return nil }
        if !s.contains("://") { s = "https://" + s }
        guard var components = URLComponents(string: s),
              components.scheme?.lowercased() == "https",
              let host = components.host, !host.isEmpty,
              components.user == nil, components.password == nil,
              components.query == nil, components.fragment == nil else { return nil }
        while components.percentEncodedPath.hasSuffix("/") { components.percentEncodedPath.removeLast() }
        return components.url
    }

    @MainActor
    func signedIn(_ s: SessionOut) {
        Keychain.save(s.token, account: "token")
        API.shared.token = s.token
        user = s.user
    }

    @MainActor
    func signOut() async {
        try? await API.shared.postNoContent("auth/logout")
        forget()
    }

    @MainActor
    func forget() {
        Keychain.delete("token")
        API.shared.token = nil
        user = nil
    }
}

/// People and decks, shared by every tab (pickers for "who owns it" and "which deck").
@Observable
final class Household {
    var people: [Person] = []
    var decks: [DeckSummary] = []

    func name(_ id: String?) -> String { people.first { $0.id == id }?.displayName ?? "" }

    @MainActor
    func refresh() async {
        if let p: [Person] = try? await API.shared.get("people") { people = p }
        if let d: [DeckSummary] = try? await API.shared.get("decks") { decks = d }
    }
}
