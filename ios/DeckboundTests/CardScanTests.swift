import XCTest
@testable import Deckbound

final class CardScanTests: XCTestCase {
    private let decoder: JSONDecoder = {
        let d = JSONDecoder()
        d.keyDecodingStrategy = .convertFromSnakeCase
        return d
    }()

    private func makeCard(id: String, name: String, supertype: String? = "Token", type: String = "Unit") throws -> Card {
        let json = """
        {"id":"\(id)","game":"riftbound","name":"\(name)","clean_name":"\(name)",
         "type":"\(type)","supertype":\(supertype.map { "\"\($0)\"" } ?? "null"),
         "rarity":"Common","domains":[],"text":"","set_code":"UNL","set_name":"Unleashed",
         "tags":[],"img_url":"","variant":"base","finishes":["normal"],"orientation":"portrait","owned":0}
        """
        return try decoder.decode(Card.self, from: Data(json.utf8))
    }

    func testTokenCollectorNumbersResolveStandardAndDotggIds() {
        let unl = CollectorNumber.find(in: "UNL • T02 • EN")
        XCTAssertEqual(unl.count, 1)
        XCTAssertEqual(unl[0].kind, .token)
        XCTAssertEqual(unl[0].candidateIds, ["unl-t02", "dotgg:UNL-T02"])

        let rad = CollectorNumber.find(in: "RAD • T01b • EN")
        XCTAssertEqual(rad.count, 1)
        XCTAssertEqual(rad[0].candidateIds, ["rad-t01b", "dotgg:RAD-T01b", "rad-t01", "dotgg:RAD-T01"])

        let withTotal = CollectorNumber.find(in: "VEN • T04/008")
        XCTAssertEqual(withTotal.count, 1)
        XCTAssertEqual(withTotal[0].candidateIds, ["ven-t04", "dotgg:VEN-T04"])
    }

    func testTokenFaceNamesConfirmParentheticalAndDoubleFacedTokens() throws {
        let recruit = try makeCard(id: "ogn-271-298", name: "Recruit (DE)")
        XCTAssertEqual(recruit.scanFaceNames, ["Recruit"])
        XCTAssertTrue(recruit.named(in: letters("TOKEN UNIT RECRUIT OGN 271/298")))

        let dual = try makeCard(id: "dotgg:RAD-T01", name: "Bird // Bomb")
        XCTAssertEqual(dual.scanFaceNames, ["Bird", "Bomb"])
        XCTAssertTrue(dual.named(in: letters("TOKEN UNIT Bird RAD T01")))
        XCTAssertTrue(dual.named(in: letters("TOKEN GEAR Bomb RAD T01")))
        XCTAssertFalse(dual.named(in: letters("TOKEN UNIT Sprite RAD T01")))

        let champ = try makeCard(id: "ogn-259-298", name: "Yasuo, Unforgiven", supertype: "Champion")
        XCTAssertTrue(champ.named(in: letters("Yasuo Unforgiven")))
        XCTAssertFalse(champ.named(in: letters("Yasuo")))
    }

    func testNameCandidatesAcceptAllCapsNamesInTokenFramesOnly() {
        let tokenNames = nameCandidates(["TOKEN UNIT", "RECRUIT", "1"])
        XCTAssertTrue(tokenNames.contains("RECRUIT"))
        XCTAssertFalse(tokenNames.contains("UNIT"))
        XCTAssertFalse(tokenNames.contains("TOKEN"))

        let normalNames = nameCandidates(["UNIT", "TANK", "Noxus Hopeful"])
        XCTAssertTrue(normalNames.contains("Noxus Hopeful"))
        XCTAssertFalse(normalNames.contains("TANK"))
    }

    @MainActor
    func testSharedTokenFaceWaitsForCollectorNumber() async throws {
        let buff = try makeCard(id: "unl-t02", name: "Bird // Buff")
        let gold = try makeCard(id: "unl-t02g", name: "Bird // Gold")
        var added: [String] = []
        let matcher = ScanMatcher(fetch: { id in [buff, gold].first { $0.id == id } }, search: { _ in [buff, gold] })
        matcher.onMatch = { added.append($0.id) }
        let start = Date()
        func show(_ lines: [String], from: Double, to: Double) async throws {
            for t in stride(from: from, through: to, by: 0.5) {
                matcher.see(lines, at: start.addingTimeInterval(t))
                try await Task.sleep(nanoseconds: 20_000_000)
            }
        }

        try await show(["TOKEN UNIT", "Bird"], from: 0, to: 4)
        XCTAssertEqual(added, [])
        try await show(["TOKEN UNIT", "Bird", "UNL • T02g • EN"], from: 4.5, to: 6)
        XCTAssertEqual(added, ["unl-t02g"])
        // The number turning unreadable neither swaps the token nor counts it again.
        try await show(["TOKEN UNIT", "Bird"], from: 6.5, to: 12)
        try await show(["TOKEN UNIT", "Bird", "UNL • T02g • EN"], from: 12.5, to: 14)
        XCTAssertEqual(added, ["unl-t02g"])
        // Long after it left, one misread number can't bring it back for another Bird token.
        try await show(["TOKEN UNIT", "Bird", "UNL • T02 • EN"], from: 30, to: 32)
        XCTAssertEqual(added, ["unl-t02g", "unl-t02"])
        try await show([], from: 32.5, to: 40)
        try await show(["TOKEN UNIT", "Bird", "UNL • T02g • EN"], from: 40.5, to: 40.5)
        try await show(["TOKEN UNIT", "Bird"], from: 41, to: 46)
        XCTAssertEqual(added, ["unl-t02g", "unl-t02"])
    }

    @MainActor
    func testHeldTokenCountsOnceWhenNameIsLookedUpAfterNumberIsLost() async throws {
        let buff = try makeCard(id: "unl-t02", name: "Bird // Buff")
        let gold = try makeCard(id: "unl-t02g", name: "Bird // Gold")
        var added: [String] = []
        let matcher = ScanMatcher(fetch: { $0 == gold.id ? gold : nil }, search: { _ in [buff, gold] })
        matcher.onMatch = { added.append($0.id) }
        let start = Date()
        for t in stride(from: 0.0, through: 14, by: 0.5) {
            let number = t < 2 || t > 12 ? ["UNL • T02g • EN"] : []
            // The name also drops out for a frame.
            matcher.see(t == 6 ? [] : ["TOKEN UNIT", "Bird"] + number, at: start.addingTimeInterval(t))
            try await Task.sleep(nanoseconds: 20_000_000)
        }
        XCTAssertEqual(added, ["unl-t02g"])
    }

    @MainActor
    func testSecondOfTwoSharedFaceTokensCountsOnceWhenItsNumberIsLost() async throws {
        let buff = try makeCard(id: "unl-t02", name: "Bird // Buff")
        let gold = try makeCard(id: "unl-t02g", name: "Bird // Gold")
        var added: [String] = []
        let matcher = ScanMatcher(fetch: { id in [buff, gold].first { $0.id == id } }, search: { _ in [buff, gold] })
        matcher.onMatch = { added.append($0.id) }
        let start = Date()
        for t in stride(from: 0.0, through: 14, by: 0.25) {
            let number = t < 2 ? ["UNL • T02 • EN"] : t < 3 || t > 12 ? ["UNL • T02g • EN"] : []
            matcher.see(["TOKEN UNIT", "Bird"] + number, at: start.addingTimeInterval(t))
            try await Task.sleep(nanoseconds: 20_000_000)
        }
        XCTAssertEqual(added, ["unl-t02", "unl-t02g"])
    }
}
