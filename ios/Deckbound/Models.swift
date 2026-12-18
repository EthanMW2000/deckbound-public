import Foundation

enum CardGame: String, CaseIterable, Identifiable {
    case riftbound, magic

    var id: String { rawValue }
    var title: String { self == .riftbound ? "Riftbound" : "Magic" }
}

struct Card: Codable, Identifiable, Hashable {
    let id: String
    let game: String
    let name: String
    let cleanName: String
    let type: String
    let supertype: String?
    let rarity: String
    let domains: [String]
    let energy: Int?
    let might: Int?
    let power: Int?
    let text: String
    let setCode: String
    let setName: String
    let num: Int?
    let tags: [String]
    let imgUrl: String
    let variant: String
    let finishes: [String]
    let orientation: String
    let price: Double?
    let priceFoil: Double?
    let priceEtched: Double?
    let extra: PrintingDetails?
    let owned: Int

    struct PrintingDetails: Codable, Hashable { let collectorNumber: String? }

    var imageURL: URL? { URL(string: imgUrl) }
    var collectorNumber: String { extra?.collectorNumber ?? num.map(String.init) ?? "?" }
    var printingLabel: String { "\(setCode.uppercased()) #\(collectorNumber)" }
    func price(for finish: String) -> Double? {
        switch finish {
        case "foil": return priceFoil ?? price
        case "etched": return priceEtched ?? priceFoil ?? price
        default: return price ?? priceFoil ?? priceEtched
        }
    }
    var isChampionUnit: Bool { type == "Unit" && supertype == "Champion" }
    /// Card text with Riot's `:rb_might:`-style symbols spelled out.
    var readableText: String {
        text.replacingOccurrences(of: #":rb_(\w+):"#, with: "[$1]", options: .regularExpression)
            .replacingOccurrences(of: "_", with: " ")
    }
}

struct Person: Codable, Identifiable, Hashable {
    let id: String
    let displayName: String
}

struct Me: Codable {
    let userId: String
    let username: String
    let displayName: String
    var id: String? = nil
    var isAdmin: Bool? = nil
    var workspace: Workspace? = nil
    var capabilities: Capabilities? = nil

    var isHousehold: Bool { (workspace?.kind ?? "household") == "household" }
    var canUseCoach: Bool { capabilities?.aiCoach != false }
}

struct Workspace: Codable {
    let id: String
    let name: String
    let kind: String
    let memberCount: Int
}

struct Capabilities: Codable {
    let aiCoach: Bool
    let catalogSync: Bool
    let manageInvites: Bool
}

struct SessionOut: Codable {
    let token: String
    let user: Me
}

struct Copy: Codable, Identifiable, Hashable {
    let id: String
    let card: Card
    let finish: String
    let ownerId: String?
    let ownerName: String?
    let deckId: String?
    let deckName: String?
    let qty: Int
    let notes: String
    let updatedAt: String
}

enum Zone: String, Codable, CaseIterable {
    case main, rune, battlefield, side

    var title: String {
        switch self {
        case .main: "Main deck"
        case .rune: "Runes"
        case .battlefield: "Battlefields"
        case .side: "Sideboard"
        }
    }

    static func defaultFor(_ card: Card) -> Zone {
        switch card.type {
        case "Rune": .rune
        case "Battlefield": .battlefield
        default: .main
        }
    }
}

/// Spare binder copies another workspace on the server holds.
struct FriendHave: Codable, Hashable {
    let name: String
    let qty: Int
}

struct DeckLine: Codable, Hashable {
    let card: Card
    let zone: Zone
    var qty: Int
    let have: Int
    let sleeved: Int
    /// Copies sleeved in other Owned decks; 0 from servers older than PR #8.
    var reserved = 0
    /// Friends with spare copies, only for cards the deck is short on; empty from older servers.
    var friends: [FriendHave] = []

    init(card: Card, zone: Zone, qty: Int, have: Int, sleeved: Int, reserved: Int = 0, friends: [FriendHave] = []) {
        self.card = card; self.zone = zone; self.qty = qty; self.have = have; self.sleeved = sleeved; self.reserved = reserved
        self.friends = friends
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        card = try c.decode(Card.self, forKey: .card)
        zone = try c.decode(Zone.self, forKey: .zone)
        qty = try c.decode(Int.self, forKey: .qty)
        have = try c.decode(Int.self, forKey: .have)
        sleeved = try c.decode(Int.self, forKey: .sleeved)
        reserved = try c.decodeIfPresent(Int.self, forKey: .reserved) ?? 0
        friends = try c.decodeIfPresent([FriendHave].self, forKey: .friends) ?? []
    }
}

/// Owned decks are collection-enforced and hold their sleeved copies; Theory decks are honor-system lists.
enum DeckStatus: String, Codable, CaseIterable {
    case built, idea
    var title: String { self == .built ? "Owned" : "Theory" }
}

struct Problem: Codable, Hashable {
    let message: String
    let cardId: String?
}

struct Deck: Codable, Identifiable {
    let id: String
    let game: String
    var name: String
    var ownerId: String?
    let ownerName: String?
    var legend: Card?
    var champion: Card?
    var notes: String
    /// nil from servers older than PR #8.
    var status: DeckStatus?
    /// Live collection check for Owned decks; nil from servers before owned/theory decks.
    let collectionVerified: Bool?
    var cards: [DeckLine]
    let problems: [Problem]
    let missing: Int
    /// Server-priced, foil-only printings included; nil from servers older than PR #5.
    let value: Double?
    let updatedAt: String
}

struct DeckSummary: Codable, Identifiable, Hashable {
    let id: String
    let game: String
    let name: String
    let ownerId: String?
    let ownerName: String?
    let legend: Card?
    let status: DeckStatus?
    let collectionVerified: Bool?
    let legal: Bool?
    let count: Int
    let missing: Int
    let updatedAt: String
}

struct Summary: Codable, Identifiable {
    let ownerId: String?
    let ownerName: String
    let cards: Int
    let unique: Int
    let value: Double
    var id: String { ownerId ?? "unassigned" }
}

struct Activity: Codable, Hashable {
    let at: String
    let who: String
    let message: String
}

struct Turn: Codable, Hashable {
    let role: String
    let content: String
}

// Request bodies

struct LoginIn: Encodable { let username: String; let password: String }
struct SignupIn: Encodable { let username: String; let displayName: String; let password: String; let signupCode: String }
struct InviteIn: Encodable { let label: String; let workspaceKind: String? }
struct InviteCreated: Decodable { let code: String }
struct CopyIn: Encodable { let cardId: String; let finish: String; let deckId: String?; let qty: Int; var unassigned = true }
struct MoveIn: Encodable { let qty: Int; let deckId: String?; let toBinder: Bool }
struct DeckEntry: Encodable { let cardId: String; let zone: Zone; let qty: Int }
/// A nil `ownerId` is sent as `owner_id: null` (an unassigned deck), not left out.
/// `status` is sent only when it changes; left out, the server keeps it.
struct DeckIn: Encodable {
    let name: String
    let ownerId: String?
    let legendId: String?
    let championId: String?
    let notes: String
    let cards: [DeckEntry]
    var status: DeckStatus?

    init(_ d: Deck, status: DeckStatus? = nil) {
        name = d.name; ownerId = d.ownerId; legendId = d.legend?.id; championId = d.champion?.id; notes = d.notes
        cards = d.cards.map { DeckEntry(cardId: $0.card.id, zone: $0.zone, qty: $0.qty) }
        self.status = status
    }

    private enum CodingKeys: String, CodingKey { case name, ownerId, legendId, championId, notes, cards, status }

    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encode(name, forKey: .name)
        try c.encode(ownerId, forKey: .ownerId)
        try c.encode(legendId, forKey: .legendId)
        try c.encode(championId, forKey: .championId)
        try c.encode(notes, forKey: .notes)
        try c.encode(cards, forKey: .cards)
        try c.encodeIfPresent(status, forKey: .status)
    }
}
struct NewDeck: Encodable { let name: String }

struct GuideDomain: Decodable {
    let name: String
    let style: String
    let examples: [Card]
}

struct Guide: Decodable {
    let basics: [String]
    let deckRules: [String]
    let domains: [GuideDomain]
    let keywords: [String: String]
    let rulesUrl: String
}

enum AutoStyle: String, Encodable, CaseIterable, Identifiable {
    case balanced, aggressive, defensive, spells, big
    var id: String { rawValue }
    var label: String { self == .big ? "Big units" : rawValue.capitalized }
    var hint: String {
        switch self {
        case .balanced: "A bit of everything"
        case .aggressive: "Cheap units, attack early"
        case .defensive: "Removal and blockers"
        case .spells: "Card draw and tricks"
        case .big: "High Might, overpower"
        }
    }
}

struct AutoBuildIn: Encodable { let legendId: String; let style: AutoStyle }
struct CoachIn: Encodable { let message: String; let history: [Turn] }
struct CoachOut: Decodable {
    let reply: String
    let revision: String?
    let changes: [CoachChange]?
}

struct CoachChange: Codable {
    enum Operation: String, Codable { case add, remove, swap }

    struct Line: Codable {
        let cardId: String
        let zone: Zone
        let qty: Int
        let name: String

        func encode(to encoder: Encoder) throws {
            var c = encoder.container(keyedBy: CodingKeys.self)
            try c.encode(cardId, forKey: .cardId)
            try c.encode(zone, forKey: .zone)
            try c.encode(qty, forKey: .qty)
        }
    }

    let op: Operation
    let add: Line?
    let remove: Line?
}

struct CoachApplyIn: Encodable { let revision: String; let changes: [CoachChange] }
struct CoachApplyOut: Decodable { let deck: Deck }

func money(_ v: Double?) -> String { v.map { String(format: "$%.2f", $0) } ?? "—" }

struct Pick: Codable, Hashable {
    let card: Card
    let score: Double
    let reasons: [String]
    let have: Int
    let inDeck: Int
    /// nil from servers before owned/theory deck suggestions.
    let canAdd: Bool?
    let playRate: Double?
}

struct DeckStats: Codable, Hashable {
    let types: [String: Int]
    let curve: [Int]
    let avgEnergy: Double?
    let interaction: Int
    let draw: Int
    let fast: Int
    let powerNeed: [String: Int]
    let runes: [String: Int]
    let warnings: [String]
}

struct Suggestions: Codable {
    let stats: DeckStats
    let picks: [Pick]
    let staples: [Pick]
    let tournamentDecks: Int?
}

struct MatchPlayer: Codable, Identifiable, Hashable {
    var seat: Int
    var name: String
    var userId: String? = nil
    var deckId: String? = nil
    var deckName: String? = nil
    var legendCardId: String? = nil
    var legendName: String? = nil
    var legendImgUrl: String? = nil
    var domains: [String] = []
    var score: Int = 0
    var secondaryScore: Int = 0
    var isWinner: Bool = false

    var id: Int { seat }
    var legendImageURL: URL? { legendImgUrl.flatMap(URL.init(string:)) }
}

struct CreateMatchRequest: Encodable {
    let game: String
    let format: String
    let targetScore: Int
    let durationSeconds: Int
    let firstPlayerSeat: Int?
    let winnerSeat: Int?
    let notes: String
    let players: [MatchPlayer]
}

struct TabletopMatch: Codable, Identifiable, Hashable {
    let id: String
    let game: String
    let format: String
    let targetScore: Int
    let durationSeconds: Int
    let firstPlayerSeat: Int?
    let winnerSeat: Int?
    let winnerName: String
    let notes: String
    let players: [MatchPlayer]
    let playedAt: String
}
