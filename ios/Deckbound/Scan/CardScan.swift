import Foundation

/// The collector line printed at the bottom of a Riftbound card, e.g. "OGN • 202/298" or "UNL • 116a/219 • EN".
/// Runes and tokens print a code instead of a number/total: "RAD • R01 • EN" is `rad-r01` (alt art `rad-r01a`),
/// and "UNL • T02 • EN" / "RAD • T01b • EN" resolve to `unl-t02` / `dotgg:RAD-T01b`.
/// Foil glare often hides part of the line, so "OGN 259" (no total) and "259/298" (no set) are kept as partial reads.
struct CollectorNumber: Hashable {
    enum Kind: Hashable { case full, rune, token, noTotal, noSet }
    var set: String
    let number: Int
    let suffix: String
    var total: Int?
    var kind = Kind.full

    // OCR reads the bullet as •, ·, ., - or nothing, and sometimes reads 0 as O and 1 as I or l.
    private static let pattern = try! NSRegularExpression(
        pattern: #"\b([A-Z]{3})\s*[•·∙*.,:\-]?\s*([0-9OIl]{3})([a-zA-Z*]?)\s*/\s*([0-9OIl]{2,3})\b"#)
    private static let runePattern = try! NSRegularExpression(
        pattern: #"\b([A-Z]{3})\s*[•·∙*.,:\-]?\s*R([0-9OIl]{2})([a-zA-Z]?)\b"#)
    private static let tokenPattern = try! NSRegularExpression(
        pattern: #"\b([A-Z]{3})\s*[•·∙*.,:\-]?\s*T([0-9OIl]{1,3})([a-zA-Z]?)(?:\s*/\s*[0-9OIl]{1,3})?\b"#)
    private static let noTotalPattern = try! NSRegularExpression(
        pattern: #"\b([A-Z]{3})\s*[•·∙*.,:\-]?\s*([0-9]{3})([a-z*]?)(?![0-9A-Za-z])(?!\s*/\s*[0-9OIl])"#)
    private static let noSetPattern = try! NSRegularExpression(
        pattern: #"(?<![0-9A-Za-z])([0-9]{3})([a-z*]?)\s*/\s*([0-9]{3})\b"#)

    static func find(in text: String) -> [CollectorNumber] {
        let range = NSRange(text.startIndex..., in: text)
        func groups(_ m: NSTextCheckingResult) -> (Int) -> String {
            { i in Range(m.range(at: i), in: text).map { String(text[$0]) } ?? "" }
        }
        let full: [CollectorNumber] = pattern.matches(in: text, range: range).compactMap { m in
            let g = groups(m)
            guard let number = Int(digits(g(2))), let total = Int(digits(g(4))), number > 0 else { return nil }
            return CollectorNumber(set: g(1), number: number, suffix: g(3).lowercased(), total: total)
        }
        let runes: [CollectorNumber] = runePattern.matches(in: text, range: range).compactMap { m in
            let g = groups(m)
            guard let number = Int(digits(g(2))), number > 0 else { return nil }
            return CollectorNumber(set: g(1), number: number, suffix: g(3).lowercased(), total: nil, kind: .rune)
        }
        let tokens: [CollectorNumber] = tokenPattern.matches(in: text, range: range).compactMap { m in
            let g = groups(m)
            guard let number = Int(digits(g(2))), number > 0 else { return nil }
            return CollectorNumber(set: g(1), number: number, suffix: g(3).lowercased(), total: nil, kind: .token)
        }
        guard full.isEmpty, runes.isEmpty, tokens.isEmpty else { return full + runes + tokens }
        let noTotal: [CollectorNumber] = noTotalPattern.matches(in: text, range: range).compactMap { m in
            let g = groups(m)
            guard let number = Int(g(2)), number > 0 else { return nil }
            return CollectorNumber(set: g(1), number: number, suffix: g(3), total: nil, kind: .noTotal)
        }
        let noSet: [CollectorNumber] = noSetPattern.matches(in: text, range: range).compactMap { m in
            let g = groups(m)
            guard let number = Int(g(1)), let total = Int(g(3)), number > 0 else { return nil }
            return CollectorNumber(set: "", number: number, suffix: g(2), total: total, kind: .noSet)
        }
        return noTotal + noSet
    }

    private static func digits(_ s: String) -> String {
        String(s.map { c in c == "O" ? "0" : (c == "I" || c == "l") ? "1" : c })
    }

    /// Catalog ids to try, most specific first: `unl-116a-219` (or `unl-230-star-219` for a "230*" signature),
    /// then the base printing `unl-116-219`. Empty for a partial read.
    var candidateIds: [String] {
        switch kind {
        case .rune:
            let base = "\(set.lowercased())-r\(String(format: "%02d", number))"
            return (suffix.isEmpty ? [] : [base + suffix]) + [base]
        case .token:
            let num = String(format: "%02d", number)
            let base = "\(set.lowercased())-t\(num)"
            let dotgg = "dotgg:\(set.uppercased())-T\(num)"
            return (suffix.isEmpty ? [] : [base + suffix, dotgg + suffix]) + [base, dotgg]
        case .full:
            guard let total else { return [] }
            let head = "\(set.lowercased())-\(String(format: "%03d", number))"
            let tail = "-\(String(format: "%03d", total))"
            let variant = suffix == "*" ? head + "-star" + tail : head + suffix + tail
            return (suffix.isEmpty ? [] : [variant]) + [head + tail]
        case .noTotal, .noSet:
            return []
        }
    }
}

/// Lines that could be a card's name: mixed case like "Noxus Hopeful" or "Jinx, Rebel", or a name line followed by
/// an all-caps champion title ("Poppy" + "PARAGON" → "Poppy, PARAGON"), or a legend's caps name and title. Lone caps lines
/// (keywords, types) are skipped.
private let cardTypeWords: Set<String> = ["LEGEND", "CHAMPION", "SIGNATURE", "UNIT", "SPELL", "GEAR", "RUNE", "BATTLEFIELD", "TOKEN"]

func nameCandidates(_ lines: [String]) -> [String] {
    // "LEGEND • VOLIBEAR" or "LEGEND VOLIBEAR" → "VOLIBEAR": drop the type before the name.
    let clean = lines.map { line in
        let tail = line.split(separator: "•").last.map(String.init) ?? line
        var words = tail.replacingOccurrences(of: "’", with: "'").split(whereSeparator: \.isWhitespace).map(String.init)
        while words.count > 1, cardTypeWords.contains(words[0]) { words.removeFirst() }
        return words.joined(separator: " ")
    }
    func wordy(_ s: String) -> Bool {
        s.count >= 3 && s.count <= 40 && s.allSatisfy { $0.isLetter || " ,'-.".contains($0) }
    }
    func mixed(_ s: String) -> Bool { s.contains(where: \.isLowercase) && s.first?.isUppercase == true }
    var out: [String] = []
    for (i, l) in clean.enumerated() where wordy(l) && mixed(l) {
        out.append(l)
        if i + 1 < clean.count, !l.contains(","), wordy(clean[i + 1]), !clean[i + 1].contains(where: \.isLowercase) {
            out.append("\(l), \(clean[i + 1])")
        }
    }
    // Legends print the champion in caps above a mixed-case title: "KAI'SA" + "Daughter of the Void".
    for i in clean.indices.dropLast() where wordy(clean[i]) && !clean[i].contains(where: \.isLowercase)
        && wordy(clean[i + 1]) && mixed(clean[i + 1]) {
        out.append("\(clean[i]), \(clean[i + 1])")
    }
    // Token cards often print their name in all caps ("TOKEN UNIT" + "RECRUIT" / "SPRITE" / "BIRD").
    if lines.contains(where: { $0.uppercased().contains("TOKEN") }) {
        for l in clean where wordy(l) && !l.contains(where: \.isLowercase) {
            let words = l.split(whereSeparator: \.isWhitespace).map { $0.uppercased() }
            if !words.isEmpty && !words.allSatisfy({ cardTypeWords.contains($0) }) {
                out.append(l)
            }
        }
    }
    var seen = Set<String>()
    return out.filter { seen.insert($0.lowercased()).inserted }.prefix(12).map { $0 }
}

/// Lowercase letters only, so "Kai'Sa", "KAI'SA" and "YASUO Unforgiven" / "Yasuo, Unforgiven" compare equal.
func letters(_ s: String) -> String { String(s.lowercased().filter(\.isLetter)) }

extension Card {
    var scanKey: String { cleanName.lowercased() }
    /// "Yasuo" of "Yasuo, Unforgiven"; the whole name when there's no title.
    var scanHead: String { cleanName.components(separatedBy: ",").first ?? cleanName }
    /// Individual face names with parenthetical disambiguators stripped:
    /// "Recruit (DE)" → ["Recruit"], "Bird // Bomb" → ["Bird", "Bomb"].
    var scanFaceNames: [String] {
        cleanName
            .components(separatedBy: "//")
            .map {
                $0.replacingOccurrences(of: #"\s*\([^)]*\)"#, with: "", options: .regularExpression)
                    .trimmingCharacters(in: .whitespaces)
            }
            .filter { !$0.isEmpty }
    }
    /// Whether the frame text (see `letters`) shows this card's name: the champion and, when there is one, the title,
    /// so "Darius" alone can't vouch for a misread number belonging to another Darius.
    func named(in text: String) -> Bool {
        scanFaceNames.contains { face in
            face.components(separatedBy: ",").allSatisfy { text.contains(letters($0)) }
        }
    }
}

/// Turns the text visible in the camera into card matches, once per card appearance.
///
/// Feed every camera frame's OCR lines to `see(_:)` and call `tick()` a couple of times a second. Each frame names at
/// most one card, and that card has to be named on `confirmFrames` frames in a row before it's added (one more when it
/// replaces a card that was just in view), so one misread frame can't add a different card. A card is added when it
/// shows up, and again only after it has been out of frame for `debounce` seconds, so holding a card still adds it once.
/// Cards are keyed by clean name, so an alternate art read by its name first and its collector line later counts once.
@MainActor
final class ScanMatcher {
    var debounce: TimeInterval = 2
    /// How long a name must stay readable, with no collector line in view, before the name alone is trusted.
    var nameDelay: TimeInterval = 1
    var confirmFrames = 2
    var onMatch: (Card) -> Void = { _ in }

    /// How long to wait before retrying a lookup that failed (network or server error, not a miss).
    var retryDelay: TimeInterval = 2
    /// Returns nil only for a definite not-found; throws for errors worth retrying.
    private let fetch: (String) async throws -> Card?
    private let search: (String) async throws -> [Card]
    /// A set's printed total ("OGN" → 298), to complete a collector line read without it.
    private let setTotal: (String) async throws -> Int?
    private var byNumber: [CollectorNumber: Card?] = [:]
    private var byName: [String: [Card]] = [:]
    private var totals: [String: Int] = [:]
    private var noTotals: Set<String> = []
    private var pending: Set<String> = []
    private var failedAt: [String: Date] = [:]
    private var lines: [String] = []
    private var present: Set<String> = []
    private var lastSeen: [String: Date] = [:]
    private var nameSince: [String: Date] = [:]
    /// When each known card in frame (named, or by name still being confirmed) came into view.
    private var inViewSince: [String: Date] = [:]
    /// The number card last chosen with its full name in view; it carries through frames where only its title is misread.
    private var verified: String?
    private var streakKey: String?
    private var streak = 0

    init(fetch: @escaping (String) async throws -> Card?, search: @escaping (String) async throws -> [Card],
         setTotal: @escaping (String) async throws -> Int? = { _ in nil }) {
        self.fetch = fetch
        self.search = search
        self.setTotal = setTotal
    }

    func see(_ lines: [String], at now: Date = Date()) {
        self.lines = lines
        evaluate(now, frame: true)
    }

    func tick(at now: Date = Date()) { evaluate(now) }

    private func evaluate(_ now: Date, frame: Bool = false) {
        let text = letters(lines.joined(separator: " "))
        // A number card whose name isn't in view is likely a misread collector line, so it ranks below a name match.
        var numbered: [Card] = []
        for n in Set(lines.flatMap { CollectorNumber.find(in: $0) }) {
            guard let n = complete(n) else { continue }
            if let hit = byNumber[n] { if let hit { numbered.append(hit) } } else { resolve(n) }
        }
        let confirmed = numbered.filter { $0.named(in: text) }
        // A frame with the title misread continues the last name-confirmed number card, below any name match.
        let sticky = confirmed.isEmpty ? numbered.filter { $0.id == verified } : []
        // Earliest sighting; a name's confirmation wait is time in view, not time away.
        var seen = Dictionary((confirmed + sticky).map { ($0.scanKey, now) }, uniquingKeysWith: { a, _ in a })

        var named: [(card: Card, name: String)] = []
        let names = confirmed.isEmpty ? nameCandidates(lines) : []
        nameSince = nameSince.filter { names.contains($0.key) }
        for name in names {
            let since = nameSince[name] ?? now
            nameSince[name] = since
            let cached = byName[name.lowercased()]
            let hit = cached.flatMap { match(name, in: $0, text: text, since: since) }
            if let hit { seen[hit.scanKey] = min(seen[hit.scanKey] ?? since, since) }
            guard now.timeIntervalSince(since) >= nameDelay else { continue }
            if let hit { named.append((hit, name)) } else if cached == nil { resolve(name) }
        }
        inViewSince = seen.merging(inViewSince.filter { seen[$0.key] != nil }) { min($0, $1) }

        // One card per frame: the one already in view if it's still named, else the most specific read.
        let byDetail = named.sorted { ($0.name.contains(",") ? 1 : 0, $0.name.count) > ($1.name.contains(",") ? 1 : 0, $1.name.count) }
        // A number card without its name in view is only trusted once no name in frame could still name a card.
        let nameOpen = names.contains { name in byName[name.lowercased()].map { !hits(name, in: $0, text: text).isEmpty } ?? true }
        let unnamed = nameOpen ? [] : numbered.filter { c in !confirmed.contains { $0.id == c.id } && c.id != verified }
        let top = confirmed + byDetail.map(\.card)
        // A held card whose number is still read stays chosen until a name match names another card.
        let chosen = top.first { present.contains($0.scanKey) } ?? top.first
            ?? numbered.first { present.contains($0.scanKey) } ?? sticky.first ?? unnamed.first
        if frame {
            if let c = chosen, confirmed.contains(where: { $0.id == c.id }) {
                verified = c.id
            } else if !numbered.contains(where: { $0.id == verified }) {
                verified = nil
            }
            // By printing, so frames disagreeing on alternate art vs base don't confirm each other.
            streak = chosen?.id == streakKey ? streak + 1 : 1
            streakKey = chosen?.id
        }

        var still = present.filter { $0 == chosen?.scanKey }
        if let card = chosen, !present.contains(card.scanKey), streakKey == card.id,
           streak >= confirmFrames + (justSawOther(than: card.scanKey, now) ? 1 : 0) {
            let key = card.scanKey
            still.insert(key)
            if lastSeen[key].map({ (inViewSince[key] ?? now).timeIntervalSince($0) >= debounce }) ?? true { onMatch(card) }
        }
        for gone in present.subtracting(still) { lastSeen[gone] = now }
        present = still
        for key in present { lastSeen[key] = now }
    }

    private func justSawOther(than key: String, _ now: Date) -> Bool {
        lastSeen.contains { $0.key != key && now.timeIntervalSince($0.value) < 1 }
    }

    /// Search results matching a read name: the exact clean name, or the title alone ("Unforgiven") when the
    /// champion ("Yasuo") is also somewhere in the frame, which covers glare-mangled reads like "YYASUO".
    private func hits(_ name: String, in results: [Card], text: String) -> [Card] {
        let want = letters(name)
        var hits = results.filter { $0.scanFaceNames.contains { letters($0) == want } }
        if hits.isEmpty, !name.contains(",") {
            hits = results.filter {
                $0.cleanName.contains(",") && letters(String($0.cleanName.drop { $0 != "," })) == want
                    && text.contains(letters($0.scanHead))
            }
            guard Set(hits.map(\.scanKey)).count == 1 else { return [] }
        }
        return hits
    }

    /// The card a read name identifies. "Bird" is a face of several tokens, so it only continues the last one added, if it was in
    /// view within `debounce` of the name appearing; otherwise the collector number has to pick the token.
    private func match(_ name: String, in results: [Card], text: String, since: Date) -> Card? {
        var hits = self.hits(name, in: results, text: text)
        if Set(hits.map(\.scanKey)).count > 1 {
            let held = hits.compactMap { c in lastSeen[c.scanKey].map { (key: c.scanKey, at: $0) } }.max { $0.at < $1.at }
            guard let held, since.timeIntervalSince(held.at) < debounce else { return nil }
            hits = hits.filter { $0.scanKey == held.key }
        }
        return hits.first { $0.variant == "base" } ?? hits.first
    }

    /// Fills in the set or total of a partial collector line from the set totals seen so far.
    private func complete(_ n: CollectorNumber) -> CollectorNumber? {
        var n = n
        switch n.kind {
        case .full, .rune, .token: return n
        case .noTotal:
            guard let total = totals[n.set] else {
                if !noTotals.contains(n.set) { resolveTotal(n.set) }
                return nil
            }
            n.total = total
        case .noSet:
            let sets = totals.filter { $0.value == n.total }.map(\.key)
            guard sets.count == 1 else { return nil }
            n.set = sets[0]
        }
        n.kind = .full
        return n
    }

    private func resolve(_ n: CollectorNumber) {
        let key = "#" + n.candidateIds.joined(separator: "|")
        guard canTry(key), pending.insert(key).inserted else { return }
        Task {
            defer { pending.remove(key) }
            do {
                var found: Card?
                for id in n.candidateIds {
                    if let c = try await fetch(id) { found = c; break }
                }
                byNumber[n] = .some(found)
                if found != nil, let total = n.total { totals[n.set] = total }
            } catch {
                failedAt[key] = Date()
                return
            }
            pending.remove(key)
            evaluate(Date())
        }
    }

    private func resolve(_ name: String) {
        let key = name.lowercased()
        guard canTry(key), pending.insert(key).inserted else { return }
        Task {
            defer { pending.remove(key) }
            guard let results = try? await search(name) else {
                failedAt[key] = Date()
                return
            }
            byName[key] = results
            pending.remove(key)
            evaluate(Date())
        }
    }

    private func resolveTotal(_ set: String) {
        let key = "total " + set
        guard canTry(key), pending.insert(key).inserted else { return }
        Task {
            defer { pending.remove(key) }
            do {
                guard let total = try await setTotal(set) else {
                    noTotals.insert(set)
                    return
                }
                totals[set] = totals[set] ?? total
            } catch {
                failedAt[key] = Date()
                return
            }
            pending.remove(key)
            evaluate(Date())
        }
    }

    /// Failed lookups aren't cached as misses; they are retried once `retryDelay` has passed.
    private func canTry(_ key: String) -> Bool {
        guard let failed = failedAt[key] else { return true }
        return Date().timeIntervalSince(failed) >= retryDelay
    }
}
