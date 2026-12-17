import XCTest

@MainActor
final class PhaseFourTests: XCTestCase {
    func testMagicFinishesCanBeAddedMovedAndRemoved() {
        let app = launch("-personal-workspace")
        app.tabBars.buttons["Cards"].tap()
        app.buttons["Magic"].tap()
        tap(app.staticTexts["Fixture Magic printing"].firstMatch, scrolling: app.scrollViews.firstMatch)
        XCTAssertTrue(app.staticTexts.containing(
            NSPredicate(format: "label BEGINSWITH %@", "Testing #42a")).firstMatch.exists)

        let finishPicker = app.descendants(matching: .any).matching(identifier: "add-finish-picker").firstMatch
        let add = app.buttons["Add copies"]
        tap(add, scrolling: app)
        for finish in ["Foil", "Etched"] {
            tap(finishPicker, scrolling: app)
            app.buttons[finish].tap()
            tap(add, scrolling: app)
        }
        app.buttons["Done"].tap()
        app.tabBars.buttons["Collection"].tap()
        app.buttons["collection-game-filter"].tap()
        app.buttons["Magic"].tap()
        XCTAssertTrue(app.staticTexts.containing(NSPredicate(format: "label CONTAINS %@", "Normal")).firstMatch.waitForExistence(timeout: 5))
        XCTAssertTrue(app.staticTexts.containing(NSPredicate(format: "label CONTAINS %@", "Foil")).firstMatch.exists)
        tap(app.staticTexts.containing(NSPredicate(format: "label CONTAINS %@", "Etched")).firstMatch, scrolling: app.scrollViews.firstMatch)

        let deckPicker = app.descendants(matching: .any).matching(identifier: "move-deck-picker").firstMatch
        tap(deckPicker, scrolling: app)
        XCTAssertFalse(app.buttons["Fixture deck"].exists)
        app.buttons["Fixture Magic deck"].tap()
        tap(app.buttons["Move"], scrolling: app)
        XCTAssertTrue(app.buttons["Close"].waitForNonExistence(timeout: 5))
        tap(app.staticTexts.containing(NSPredicate(format: "label CONTAINS %@", "Etched")).firstMatch, scrolling: app.scrollViews.firstMatch)
        XCTAssertTrue(app.staticTexts["in Fixture Magic deck"].waitForExistence(timeout: 5))
        tap(app.buttons["Remove 1 from collection"], scrolling: app)
        XCTAssertTrue(app.buttons["Close"].waitForNonExistence(timeout: 5))
        XCTAssertTrue(app.staticTexts.containing(NSPredicate(format: "label CONTAINS %@", "Etched")).firstMatch.waitForNonExistence(timeout: 5))
    }

    func testMagicCollectionPillsStayInsideFilteredAndUnfilteredTiles() throws {
        let app = launch("-magic-grid")
        app.buttons["collection-game-filter"].tap()
        app.buttons["Magic"].tap()
        app.buttons["collection-density-grid"].tap()
        let deckName = "Fixture Magic Commander Deck"
        let deckPill = app.staticTexts[deckName].firstMatch
        let signet = app.staticTexts["Arcane Signet"].firstMatch
        let ring = app.staticTexts["Sol Ring"].firstMatch
        XCTAssertTrue(deckPill.waitForExistence(timeout: 5))
        XCTAssertTrue(signet.exists)
        XCTAssertTrue(ring.exists)
        XCTAssertLessThanOrEqual(deckPill.frame.maxX, app.frame.maxX - 12)
        XCTAssertGreaterThanOrEqual(ring.frame.minX, signet.frame.maxX)
        captureGrid("magic-grid-unfiltered", in: app)

        app.buttons["collection-location-filter"].tap()
        app.buttons[deckName].tap()
        XCTAssertTrue(signet.waitForNonExistence(timeout: 5))
        let filteredRing = app.staticTexts["Sol Ring"].firstMatch
        XCTAssertTrue(filteredRing.exists)
        XCTAssertGreaterThanOrEqual(filteredRing.frame.minX, app.frame.minX + 12)
        XCTAssertLessThanOrEqual(filteredRing.frame.maxX, app.frame.midX)
        captureGrid("magic-grid-deck-filtered", in: app)
    }

    func testAdminCanStartASeparateHousehold() {
        let app = launch("-admin-invites")
        app.tabBars.buttons["Household"].tap()
        app.buttons["Start a separate household"].tap()
        app.buttons["Create invite"].tap()
        assertInviteCode("fixture-separate-household-code", in: app)
    }

    func testHouseholdMemberCanInviteTheirPartner() {
        let app = launch("-partner-invites")
        app.tabBars.buttons["Household"].tap()
        XCTAssertFalse(app.buttons["Start a separate household"].exists)
        app.buttons["Invite a partner"].tap()
        app.buttons["Create invite"].tap()
        assertInviteCode("fixture-partner-code", in: app)
    }

    func testSoloUserSeesAccountTabAndCanInviteAPartner() {
        let app = launch("-personal-workspace")
        XCTAssertFalse(app.tabBars.buttons["Household"].exists)
        app.tabBars.buttons["Account"].tap()
        XCTAssertTrue(app.staticTexts["Default game"].waitForExistence(timeout: 5))
        XCTAssertFalse(app.staticTexts["Members"].exists)
        XCTAssertFalse(app.staticTexts["Members".uppercased()].exists)
        XCTAssertFalse(app.buttons["Start a separate household"].exists)
        app.buttons["Invite a partner"].tap()
        app.buttons["Create invite"].tap()
        assertInviteCode("fixture-solo-partner-code", in: app)
    }

    func testAboutShowsUnofficialFanAppDisclaimer() {
        let app = launch()
        app.tabBars.buttons["Household"].tap()
        app.buttons["About"].tap()
        XCTAssertTrue(app.staticTexts["Unofficial fan app, not affiliated with Wizards of the Coast or Riot Games."]
            .waitForExistence(timeout: 5))
    }

    func testCoachRendersMarkdownAndOnlyAppliesChangesWhenTapped() {
        let app = launch()
        app.tabBars.buttons["Decks"].tap()
        tap(app.staticTexts["Fixture deck"].firstMatch, scrolling: app.scrollViews.firstMatch)
        let coach = app.buttons["Deck coach"]
        let question = app.buttons["What are this deck's weaknesses?"]
        let proposal = app.staticTexts["Proposed deck changes"]
        let card = app.staticTexts["Fixture card"].firstMatch

        tap(coach, scrolling: app.scrollViews.firstMatch)
        question.tap()
        XCTAssertTrue(app.staticTexts["Refine the list"].waitForExistence(timeout: 5))
        XCTAssertTrue(app.staticTexts["Add a fixture card."].exists)
        XCTAssertTrue(proposal.exists)
        app.navigationBars.buttons["Done"].tap()
        XCTAssertFalse(card.exists)
        app.navigationBars["Fixture deck"].buttons.firstMatch.tap()
        tap(app.staticTexts["Fixture deck"].firstMatch, scrolling: app.scrollViews.firstMatch)
        XCTAssertTrue(app.staticTexts["Empty"].waitForExistence(timeout: 5))
        XCTAssertFalse(card.exists)

        tap(coach, scrolling: app.scrollViews.firstMatch)
        question.tap()
        let apply = app.buttons["Apply all"]
        XCTAssertTrue(apply.waitForExistence(timeout: 5))
        XCTAssertTrue(app.staticTexts["−1 × Fixture card · Sideboard"].exists)
        XCTAssertEqual(app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", "Apply")).count, 1)
        tap(apply, scrolling: app.scrollViews.firstMatch)
        XCTAssertTrue(app.staticTexts["Applied"].waitForExistence(timeout: 5))
        app.navigationBars.buttons["Done"].tap()
        XCTAssertTrue(card.waitForExistence(timeout: 5))
    }

    func testCoachKeepsConversationWhileEditingDeck() {
        let app = launch()
        app.tabBars.buttons["Decks"].tap()
        tap(app.staticTexts["Fixture deck"].firstMatch, scrolling: app.scrollViews.firstMatch)
        let coach = app.buttons["Deck coach"]
        let question = app.buttons["What are this deck's weaknesses?"]

        tap(coach, scrolling: app.scrollViews.firstMatch)
        question.tap()
        XCTAssertTrue(app.staticTexts["Refine the list"].waitForExistence(timeout: 5))
        app.navigationBars.buttons["Done"].tap()

        // Reopening coach on the same deck keeps the conversation
        tap(coach, scrolling: app.scrollViews.firstMatch)
        XCTAssertTrue(app.staticTexts["Refine the list"].waitForExistence(timeout: 5))
        app.navigationBars.buttons["New chat"].tap()
        XCTAssertTrue(question.waitForExistence(timeout: 5))
    }

    private func launch(_ arguments: String...) -> XCUIApplication {
        continueAfterFailure = false
        let app = XCUIApplication()
        app.launchArguments = ["-ui-testing"] + arguments
        app.launch()
        return app
    }

    private func tap(_ element: XCUIElement, scrolling container: XCUIElement) {
        XCTAssertTrue(element.waitForExistence(timeout: 5))
        if !element.isHittable { container.swipeUp() }
        element.tap()
    }

    private func captureGrid(_ name: String, in app: XCUIApplication) {
        let attachment = XCTAttachment(screenshot: app.screenshot())
        attachment.name = name
        attachment.lifetime = .keepAlways
        add(attachment)
    }

    private func assertInviteCode(_ expected: String, in app: XCUIApplication) {
        let code = app.staticTexts["household-invite-code"]
        XCTAssertTrue(code.waitForExistence(timeout: 5))
        XCTAssertEqual(code.label, expected)
        XCTAssertTrue(app.buttons["Share code"].exists)
    }
}
