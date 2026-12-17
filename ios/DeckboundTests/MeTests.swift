import XCTest
@testable import Deckbound

final class MeTests: XCTestCase {
    private let decoder: JSONDecoder = {
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        return decoder
    }()

    func testLegacyMePreservesUserIDAndHouseholdDefaults() throws {
        let json = #"{"user_id":"u1","username":"alex","display_name":"Alex"}"#
        let me = try decoder.decode(Me.self, from: Data(json.utf8))

        XCTAssertEqual(me.userId, "u1")
        XCTAssertEqual(me.displayName, "Alex")
        XCTAssertNil(me.workspace)
        XCTAssertNil(me.capabilities)
        XCTAssertTrue(me.isHousehold)
        XCTAssertTrue(me.canUseCoach)
    }

    func testFriendsAccessPayloadDecodesInMeAndAuthResponses() throws {
        let json = """
        {"id":"u1","user_id":"u1","username":"alex","display_name":"Alex","is_admin":false,
         "workspace":{"id":"w1","name":"Alex","kind":"personal","member_count":1},
         "capabilities":{"ai_coach":false,"catalog_sync":false,"manage_invites":false}}
        """
        let me = try decoder.decode(Me.self, from: Data(json.utf8))
        let response = try decoder.decode(SessionOut.self, from: Data("""
        {"token":"fixture","user":\(json)}
        """.utf8))

        for user in [me, response.user] {
            XCTAssertEqual(user.id, user.userId)
            XCTAssertEqual(user.isAdmin, false)
            XCTAssertEqual(user.workspace?.id, "w1")
            XCTAssertEqual(user.workspace?.name, "Alex")
            XCTAssertEqual(user.workspace?.kind, "personal")
            XCTAssertEqual(user.workspace?.memberCount, 1)
            XCTAssertEqual(user.capabilities?.aiCoach, false)
            XCTAssertEqual(user.capabilities?.catalogSync, false)
            XCTAssertEqual(user.capabilities?.manageInvites, false)
            XCTAssertFalse(user.isHousehold)
            XCTAssertFalse(user.canUseCoach)
        }
    }

    func testSoloHouseholdKeepsHouseholdBehavior() throws {
        let json = """
        {"user_id":"u1","username":"alex","display_name":"Alex",
         "workspace":{"id":"w1","name":"Alex","kind":"household","member_count":1}}
        """
        let me = try decoder.decode(Me.self, from: Data(json.utf8))

        XCTAssertEqual(me.workspace?.memberCount, 1)
        XCTAssertTrue(me.isHousehold)
    }
}
