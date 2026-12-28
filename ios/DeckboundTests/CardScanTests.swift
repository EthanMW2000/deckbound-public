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
}
