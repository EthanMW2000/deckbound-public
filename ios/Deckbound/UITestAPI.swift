#if DEBUG
import Foundation

final class UITestAPI: URLProtocol, @unchecked Sendable {
    static var isEnabled: Bool { ProcessInfo.processInfo.arguments.contains("-ui-testing") }
    private static var personal: Bool { ProcessInfo.processInfo.arguments.contains("-personal-workspace") }
    private static var soloHousehold: Bool { ProcessInfo.processInfo.arguments.contains("-solo-household") }
    private static var solo: Bool { personal || soloHousehold }
    private static var admin: Bool { ProcessInfo.processInfo.arguments.contains("-admin-invites") }
    private static var partner: Bool { ProcessInfo.processInfo.arguments.contains("-partner-invites") }
    private static var magicGrid: Bool { ProcessInfo.processInfo.arguments.contains("-magic-grid") }
    private static var utilityGrid: Bool { ProcessInfo.processInfo.arguments.contains("-utility-grid") }
    private static let gridDeckName = "Fixture Magic Commander Deck"
    private static let lock = NSLock()
    private static var magicCopies: [String: Bool] = [:]
    private static var coachApplied = false
    private static var utilityBinderSpill = 0
    private static var fixtureOwned = 2
    private static let revision = String(repeating: "a", count: 64)

    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }

    override func startLoading() {
        guard let url = request.url else { return }
        let (status, body) = Self.response(for: request, url: url)
        let response = HTTPURLResponse(url: url, statusCode: status, httpVersion: nil,
                                       headerFields: ["Content-Type": "application/json"])!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: Data(body.utf8))
        client?.urlProtocolDidFinishLoading(self)
    }

    override func stopLoading() {}

    private static func response(for request: URLRequest, url: URL) -> (Int, String) {
        lock.lock()
        defer { lock.unlock() }
        let query = URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems ?? []
        let magic = query.contains(URLQueryItem(name: "game", value: "magic"))
        let body = requestBody(request).flatMap { try? JSONSerialization.jsonObject(with: $0) as? [String: Any] }
        switch (request.httpMethod, url.path) {
        case ("GET", "/api/me"):
            let members = solo ? 1 : 2
            let kind = personal ? "personal" : "household"
            return (200, """
            {"id":"alex","user_id":"alex","username":"alex","display_name":"Alex","is_admin":\(admin),
             "workspace":{"id":"w","name":"Fixture workspace","kind":"\(kind)","member_count":\(members)},
             "capabilities":{"ai_coach":\(!personal),"catalog_sync":\(admin),"manage_invites":\(admin || partner || personal)}}
            """)
        case ("POST", "/api/admin/invites") where admin && body?["workspace_kind"] as? String == "new_household":
            return (201, #"{"code":"fixture-separate-household-code"}"#)
        case ("POST", "/api/workspace/invites") where (partner || personal) && body?["workspace_kind"] == nil:
            return (201, personal ? #"{"code":"fixture-solo-partner-code"}"# : #"{"code":"fixture-partner-code"}"#)
        case ("GET", "/api/people"):
            let alex = #"{"id":"alex","display_name":"Alex"}"#
            let sam = #"{"id":"sam","display_name":"Sam"}"#
            return (200, "[\(alex)\(solo ? "" : ",\(sam)")]")
        case ("GET", "/api/collection/summary"):
            if magic && magicGrid {
                return (200, #"[{"owner_id":"alex","owner_name":"QA Admin","cards":2,"unique":2,"value":0}]"#)
            }
            if magic { return (200, "[]") }
            let second = solo ? "Unassigned" : "Sam"
            let secondID = solo ? "null" : #""sam""#
            return (200, """
            [{"owner_id":"alex","owner_name":"Alex","cards":2,"unique":1,"value":4.0},
             {"owner_id":\(secondID),"owner_name":"\(second)","cards":1,"unique":1,"value":2.0}]
            """)
        case ("GET", "/api/copies"):
            if utilityGrid && !magic {
                var rows = [
                    """
                    {"id":"u1","card":\(utilityCard(id: "u1", name: "Jinx, Loose Cannon", domains: #"["Fury","Chaos"]"#, num: 1)),
                     "finish":"normal","owner_id":"alex","owner_name":"Alex","deck_id":"deck","deck_name":"Fixture deck","qty":2,"notes":"","updated_at":""}
                    """,
                    """
                    {"id":"u2","card":\(utilityCard(id: "u2", name: "Ahri, Nine-Tailed", domains: #"["Calm","Mind"]"#, num: 2)),
                     "finish":"foil","owner_id":"sam","owner_name":"Sam","qty":1,"notes":"","updated_at":""}
                    """,
                    """
                    {"id":"u3","card":\(utilityCard(id: "u3", name: "Darius, Hand of Noxus", domains: #"["Body","Order"]"#, num: 3)),
                     "finish":"normal","owner_id":"alex","owner_name":"Alex","qty":3,"notes":"","updated_at":""}
                    """
                ]
                if utilityBinderSpill > 0 {
                    rows.append("""
                    {"id":"u1-binder","card":\(utilityCard(id: "u1", name: "Jinx, Loose Cannon", domains: #"["Fury","Chaos"]"#, num: 1)),
                     "finish":"normal","qty":\(utilityBinderSpill),"notes":"","updated_at":""}
                    """)
                }
                return (200, "[\(rows.joined(separator: ","))]")
            }
            if magic && magicGrid {
                let etched = """
                {"id":"etched","card":\(gridCard("Sol Ring")),"finish":"etched","owner_id":"alex",
                 "owner_name":"QA Admin","deck_id":"magic-deck","deck_name":"\(gridDeckName)","qty":1,"notes":"","updated_at":""}
                """
                if query.contains(URLQueryItem(name: "deck_id", value: "magic-deck")) { return (200, "[\(etched)]") }
                return (200, """
                [{"id":"normal","card":\(gridCard("Arcane Signet")),"finish":"normal","owner_id":"alex",
                  "owner_name":"QA Admin","qty":1,"notes":"","updated_at":""},\(etched)]
                """)
            }
            if magic { return (200, "[\(magicCopies.keys.sorted().map(magicCopy).joined(separator: ","))]") }
            if soloHousehold,
               URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems?.contains(URLQueryItem(name: "owner_id", value: "none")) == true {
                return (200, """
                [{"id":"unassigned","card":\(unassignedCard),"finish":"normal","qty":1,"notes":"","updated_at":""}]
                """)
            }
            return (200, """
            [{"id":"copy","card":\(card),"finish":"normal","owner_id":"alex","owner_name":"Alex",
              "qty":2,"notes":"","updated_at":""}]
            """)
        case ("POST", "/api/copies/unassigned/move"):
            guard body?["deck_id"] as? String == "deck", body?["to_binder"] as? Bool == false else {
                return (400, #"{"detail":"Expected a move to the Owned deck."}"#)
            }
            return (200, """
            {"id":"unassigned","card":\(unassignedCard),"finish":"normal","owner_id":"alex","owner_name":"Alex",
             "deck_id":"deck","deck_name":"Fixture deck","qty":1,"notes":"","updated_at":""}
            """)
        case ("POST", "/api/copies"):
            guard body?["card_id"] as? String == "magic-card",
                  let finish = body?["finish"] as? String, ["normal", "foil", "etched"].contains(finish) else {
                return (400, #"{"detail":"Expected a Magic printing and its finish."}"#)
            }
            magicCopies[finish] = false
            return (201, magicCopy(finish))
        case ("POST", "/api/copies/etched/move") where magicCopies["etched"] == false:
            guard body?["deck_id"] as? String == "magic-deck", body?["to_binder"] as? Bool == false else {
                return (400, #"{"detail":"Expected a move to the Magic deck."}"#)
            }
            magicCopies["etched"] = true
            return (200, magicCopy("etched"))
        case ("DELETE", "/api/copies/etched") where magicCopies["etched"] == true:
            magicCopies["etched"] = nil
            return (204, "")
        case ("PATCH", "/api/copies/u1") where utilityGrid:
            utilityBinderSpill += 1
            return (200, """
            {"id":"u1","card":\(utilityCard(id: "u1", name: "Jinx, Loose Cannon", domains: #"["Fury","Chaos"]"#, num: 1)),
             "finish":"normal","owner_id":"alex","owner_name":"Alex","deck_id":"deck","deck_name":"Fixture deck","qty":2,"notes":"","updated_at":""}
            """)
        case ("PATCH", "/api/copies/u1-binder") where utilityGrid:
            utilityBinderSpill += 1
            return (200, """
            {"id":"u1-binder","card":\(utilityCard(id: "u1", name: "Jinx, Loose Cannon", domains: #"["Fury","Chaos"]"#, num: 1)),
             "finish":"normal","qty":\(utilityBinderSpill),"notes":"","updated_at":""}
            """)
        case ("GET", "/api/cards"):
            if utilityGrid && !magic {
                let u1 = utilityCard(id: "u1", name: "Jinx, Loose Cannon", domains: #"["Fury","Chaos"]"#, num: 1)
                let u1Alt = utilityCard(id: "u1-alt", name: "Jinx, Loose Cannon", domains: #"["Fury","Chaos"]"#, num: 11)
                return (200, "[\(card),\(u1),\(u1Alt)]")
            }
            return (200, "[\(magic ? magicCard : ownedFixtureCard)]")
        case ("POST", "/api/cards/card/adjust"):
            guard let delta = body?["delta"] as? Int, delta == 1 || delta == -1 else {
                return (422, #"{"detail":"delta must be 1 or -1."}"#)
            }
            guard fixtureOwned + delta >= 0 else {
                return (409, #"{"detail":"No copies of Fixture card to remove."}"#)
            }
            fixtureOwned += delta
            return (200, ownedFixtureCard)
        case ("GET", "/api/decks"):
            if magic {
                let name = magicGrid ? gridDeckName : "Fixture Magic deck"
                return (200, """
                [{"id":"magic-deck","game":"magic","name":"\(name)","owner_id":"alex","status":"built","count":0,"legal":null,"missing":0,"updated_at":""}]
                """)
            }
            if ProcessInfo.processInfo.arguments.contains("-deck-badges") {
                let summaries = badgeDecks.map { deck, fields in
                    """
                    {\(fields),"count":0,"legal":false,"missing":\(deck == "short" ? 1 : 0),"updated_at":""}
                    """
                }
                return (200, "[\(summaries.joined(separator: ","))]")
            }
            return (200, """
            [{"id":"deck","game":"riftbound","name":"Fixture deck","owner_id":"alex","owner_name":"Alex",
              "status":"built","count":0,"legal":false,"missing":0,"updated_at":""}]
            """)
        case ("GET", "/api/decks/deck"):
            return (200, coachDeck)
        case ("POST", "/api/decks/deck/coach"):
            return (200, #"""
            {"reply":"## Refine the list\n\n- **Add** a fixture card.\n- Keep the rest.",
             "revision":"\#(revision)","changes":[
                {"op":"add","add":{"card_id":"card","name":"Fixture card","zone":"side","qty":1},"remove":null},
                {"op":"swap","remove":{"card_id":"card","name":"Fixture card","zone":"side","qty":1},
                 "add":{"card_id":"card","name":"Fixture card","zone":"main","qty":1}}]}
            """#)
        case ("POST", "/api/decks/deck/coach/apply"):
            guard body?["revision"] as? String == revision,
                  let changes = body?["changes"] as? [[String: Any]], changes.count == 2,
                  changes[0]["op"] as? String == "add", changes[1]["op"] as? String == "swap",
                  isCoachLine(changes[0]["add"], zone: "side"),
                  isCoachLine(changes[1]["remove"], zone: "side"),
                  isCoachLine(changes[1]["add"], zone: "main") else {
                return (422, #"{"detail":"Expected both proposed changes in order, with the revision and without display fields."}"#)
            }
            coachApplied = true
            return (200, #"{"deck":\#(coachDeck),"revision":"\#(String(repeating: "b", count: 64))"}"#)
        case ("DELETE", "/api/decks/deck"):
            return (409, #"{"detail":"This deck could not be deleted."}"#)
        case ("GET", let path) where ProcessInfo.processInfo.arguments.contains("-deck-badges"):
            if let (deck, fields) = badgeDecks.first(where: { path == "/api/decks/\($0.0)" }) {
                return (200, """
                {\(fields),"notes":"","cards":[],"problems":[],"missing":\(deck == "short" ? 1 : 0),"updated_at":""}
                """)
            }
            return (404, #"{"detail":"No test fixture for this request."}"#)
        default:
            return (404, #"{"detail":"No test fixture for this request."}"#)
        }
    }

    private static let badgeDecks = [
        ("ready", #""id":"ready","game":"riftbound","name":"Ready deck","owner_id":"alex","owner_name":"Alex","status":"built","collection_verified":true"#),
        ("short", #""id":"short","game":"riftbound","name":"Short deck","owner_id":"alex","owner_name":"Alex","status":"built","collection_verified":false"#),
        ("theory", #""id":"theory","game":"riftbound","name":"Theory deck","owner_id":"alex","owner_name":"Alex","status":"idea","collection_verified":false"#),
        ("legacy", #""id":"legacy","game":"riftbound","name":"Legacy deck","owner_id":"alex","owner_name":"Alex","status":"built""#)
    ]

    private static func requestBody(_ request: URLRequest) -> Data? {
        if let data = request.httpBody { return data }
        guard let stream = request.httpBodyStream else { return nil }
        stream.open()
        defer { stream.close() }
        var data = Data()
        var buffer = [UInt8](repeating: 0, count: 1024)
        while stream.hasBytesAvailable {
            let count = stream.read(&buffer, maxLength: buffer.count)
            guard count > 0 else { break }
            data.append(contentsOf: buffer.prefix(count))
        }
        return data
    }

    private static let unassignedCard = card.replacingOccurrences(of: "Fixture card", with: "Unassigned fixture card")

    private static func isCoachLine(_ value: Any?, zone: String) -> Bool {
        guard let line = value as? [String: Any], line.count == 3 else { return false }
        return line["card_id"] as? String == "card" && line["zone"] as? String == zone && line["qty"] as? Int == 1
    }

    private static var coachDeck: String {
        let lines = coachApplied ? #"{"card":\#(card),"zone":"main","qty":1,"have":2,"sleeved":0}"# : ""
        return """
        {"id":"deck","game":"riftbound","name":"Fixture deck","owner_id":"alex","owner_name":"Alex",
         "notes":"","cards":[\(lines)],"problems":[],"missing":0,"updated_at":""}
        """
    }

    private static func magicCopy(_ finish: String) -> String {
        let location = magicCopies[finish] == true ? #","deck_id":"magic-deck","deck_name":"Fixture Magic deck""# : ""
        return """
        {"id":"\(finish)","card":\(magicCard),"finish":"\(finish)","owner_id":"alex","owner_name":"Alex",
         "qty":1,"notes":"","updated_at":""\(location)}
        """
    }

    private static let magicCard = """
    {"id":"magic-card","game":"magic","name":"Fixture Magic printing","clean_name":"Fixture Magic printing","type":"Creature",
     "rarity":"Rare","domains":[],"text":"","set_code":"TST","set_name":"Testing","tags":[],
     "img_url":"","variant":"normal","finishes":["normal","foil","etched"],"orientation":"portrait","owned":0,
     "extra":{"collector_number":"42a"}}
    """

    private static func gridCard(_ name: String) -> String {
        magicCard.replacingOccurrences(of: "Fixture Magic printing", with: name)
    }

    private static func utilityCard(id: String, name: String, domains: String, num: Int = 1) -> String {
        """
        {"id":"\(id)","game":"riftbound","name":"\(name)","clean_name":"\(name)","type":"Unit",
         "rarity":"Rare","domains":\(domains),"text":"Test card.","set_code":"OGN","set_name":"Origins","num":\(num),"tags":[],
         "img_url":"","variant":"normal","finishes":["normal","foil"],"orientation":"portrait","owned":1}
        """
    }

    private static var ownedFixtureCard: String {
        card.replacingOccurrences(of: #""owned":2"#, with: #""owned":\#(fixtureOwned)"#)
    }

    private static let card = """
    {"id":"card","game":"riftbound","name":"Fixture card","clean_name":"Fixture card","type":"Unit",
     "rarity":"Common","domains":[],"text":"","set_code":"TST","set_name":"Testing","tags":[],
     "img_url":"","variant":"normal","finishes":["normal"],"orientation":"portrait","owned":2}
    """
}
#endif
