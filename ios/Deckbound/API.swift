import Foundation
import Security

struct APIError: LocalizedError {
    let status: Int
    let message: String
    /// The request may have reached the server, which can still finish and save its work.
    var interrupted = false
    var errorDescription: String? { message }
}

/// Client for deckbound-api (`server/` in this repo). JSON is snake_case on the wire.
@MainActor
final class API {
    static let shared = API()
    static let defaultServer = "https://deckbound.example.com/api"

    private(set) var baseURL = URL(string: defaultServer)!
    private(set) var token: String?
    private(set) var sessionID = UUID()
    var onUnauthorized: (() -> Void)?

    func configure(server: URL, token: String?) {
        self.baseURL = server
        self.token = token
        sessionID = UUID()
    }

    // AI calls send nothing until Claude finishes, so they get a session whose idle limit allows that.
    // Separate sessions keep ordinary calls at 30s whichever of session or request timeout iOS applies.
    private static func session(idle: TimeInterval) -> URLSession {
        let c = URLSessionConfiguration.default
        c.timeoutIntervalForRequest = idle
        c.timeoutIntervalForResource = 200
        #if DEBUG
        if UITestAPI.isEnabled { c.protocolClasses = [UITestAPI.self] }
        #endif
        return URLSession(configuration: c)
    }
    private let quick = API.session(idle: 30)
    private let slow = API.session(idle: 200)
    private let decoder: JSONDecoder = {
        let d = JSONDecoder()
        d.keyDecodingStrategy = .convertFromSnakeCase
        return d
    }()
    private let encoder: JSONEncoder = {
        let e = JSONEncoder()
        e.keyEncodingStrategy = .convertToSnakeCase
        return e
    }()


    func get<T: Decodable>(_ path: String, query: [String: String] = [:]) async throws -> T {
        try await call("GET", path, query: query, body: nil)
    }

    func post<T: Decodable>(_ path: String, _ body: (any Encodable)? = nil, timeout: TimeInterval = 30) async throws -> T {
        try await call("POST", path, body: body, timeout: timeout)
    }

    func put<T: Decodable>(_ path: String, _ body: any Encodable) async throws -> T {
        try await call("PUT", path, body: body)
    }

    func patch<T: Decodable>(_ path: String, _ body: any Encodable) async throws -> T {
        try await call("PATCH", path, body: body)
    }

    func delete(_ path: String, query: [String: String] = [:]) async throws {
        _ = try await raw("DELETE", path, query: query, body: nil, timeout: 30)
    }

    func logout(server: URL, token: String) async {
        var request = URLRequest(url: server.appending(path: "auth/logout"), timeoutInterval: 30)
        request.httpMethod = "POST"
        request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        _ = try? await quick.data(for: request)
    }

    private func call<T: Decodable>(_ method: String, _ path: String, query: [String: String] = [:],
                                    body: (any Encodable)?, timeout: TimeInterval = 30) async throws -> T {
        let data = try await raw(method, path, query: query, body: body, timeout: timeout)
        do {
            return try decoder.decode(T.self, from: data)
        } catch {
            throw APIError(status: 0, message: "The server sent something the app couldn't read (\(path)).")
        }
    }

    private func raw(_ method: String, _ path: String, query: [String: String], body: (any Encodable)?,
                     timeout: TimeInterval) async throws -> Data {
        try Task.checkCancellation()
        let sessionID = self.sessionID
        var comps = URLComponents(url: baseURL.appending(path: path), resolvingAgainstBaseURL: false)!
        if !query.isEmpty { comps.queryItems = query.map { URLQueryItem(name: $0.key, value: $0.value) } }
        var req = URLRequest(url: comps.url!, timeoutInterval: timeout)
        req.httpMethod = method
        req.setValue("application/json", forHTTPHeaderField: "Accept")
        if let token { req.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization") }
        if let body {
            req.setValue("application/json", forHTTPHeaderField: "Content-Type")
            req.httpBody = try encoder.encode(body)
        }
        let data: Data, response: URLResponse
        do {
            (data, response) = try await (timeout > 30 ? slow : quick).data(for: req)
        } catch {
            guard sessionID == self.sessionID else { throw CancellationError() }
            switch (error as? URLError)?.code {
            case .timedOut:
                throw APIError(status: 0, message: "The server took too long to answer; try again.", interrupted: true)
            case .networkConnectionLost:
                throw APIError(status: 0, message: "The connection dropped; try again.", interrupted: true)
            case .cancelled:
                throw CancellationError()
            default:
                throw APIError(status: -1, message: "Can't reach \(baseURL.host() ?? baseURL.absoluteString). Check your connection.")
            }
        }
        try Task.checkCancellation()
        guard sessionID == self.sessionID else { throw CancellationError() }
        guard let http = response as? HTTPURLResponse else { throw APIError(status: 0, message: "No response from the server.") }
        if (200..<300).contains(http.statusCode) { return data }
        let message = Self.detail(data) ?? "Something went wrong (\(http.statusCode))."
        if http.statusCode == 401 && !path.hasPrefix("auth/") { onUnauthorized?() }
        throw APIError(status: http.statusCode, message: message)
    }

    /// FastAPI errors: `{"detail": "..."}`, or a list of validation errors for 422.
    static func detail(_ data: Data) -> String? {
        guard let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { return nil }
        if let s = obj["detail"] as? String { return s }
        if let list = obj["detail"] as? [[String: Any]], let first = list.first, let msg = first["msg"] as? String {
            let field = (first["loc"] as? [Any])?.last.map { "\($0)".replacingOccurrences(of: "_", with: " ") }
            return field.map { "\($0.capitalized): \(msg)" } ?? msg
        }
        return nil
    }
}

/// The session token lives in the Keychain; the server URL in UserDefaults.
enum Keychain {
    private static let service = Bundle.main.bundleIdentifier ?? "com.example.deckbound"

    static func load(_ account: String) -> String? {
        var q = query(account)
        q[kSecReturnData] = kCFBooleanTrue
        q[kSecMatchLimit] = kSecMatchLimitOne
        var item: CFTypeRef?
        guard SecItemCopyMatching(q as CFDictionary, &item) == errSecSuccess, let data = item as? Data else { return nil }
        return String(data: data, encoding: .utf8)
    }

    static func save(_ value: String, account: String) {
        var q = query(account)
        SecItemDelete(q as CFDictionary)
        q[kSecValueData] = Data(value.utf8)
        q[kSecAttrAccessible] = kSecAttrAccessibleAfterFirstUnlock
        SecItemAdd(q as CFDictionary, nil)
    }

    static func delete(_ account: String) {
        SecItemDelete(query(account) as CFDictionary)
    }

    private static func query(_ account: String) -> [CFString: Any] {
        [kSecClass: kSecClassGenericPassword, kSecAttrService: service, kSecAttrAccount: account]
    }
}
