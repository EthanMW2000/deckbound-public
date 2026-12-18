import XCTest

@MainActor
final class FriendsAccessTests: XCTestCase {
    func testPersonalWorkspaceHidesOwnerControlsAndCoach() {
        checkWorkspace(personal: true)
    }

    func testHouseholdWorkspaceKeepsOwnerControlsAndCoach() {
        checkWorkspace(personal: false)
    }

    func testSoloHouseholdCanMoveAnUnassignedCopyIntoAnOwnedDeck() {
        let app = launch(personal: false, soloHousehold: true)
        XCTAssertTrue(app.staticTexts["Collection"].waitForExistence(timeout: 5))
        XCTAssertFalse(app.staticTexts["My collection"].exists)
        XCTAssertTrue(app.staticTexts["Together"].waitForExistence(timeout: 5))

        let ownerFilter = control("collection-owner-filter", in: app)
        ownerFilter.tap()
        app.buttons["Unassigned"].tap()
        let copy = app.staticTexts["Unassigned fixture card"].firstMatch
        XCTAssertTrue(copy.waitForExistence(timeout: 5))
        if !copy.isHittable { app.scrollViews.firstMatch.swipeUp() }
        copy.tap()

        let deckPicker = control("move-deck-picker", in: app)
        XCTAssertTrue(deckPicker.waitForExistence(timeout: 5))
        deckPicker.tap()
        app.buttons["Fixture deck"].tap()
        let close = app.buttons["Close"]
        app.buttons["Move"].tap()
        XCTAssertTrue(close.waitForNonExistence(timeout: 5))

        openDeck(in: app, personal: false)
        XCTAssertTrue(control("deck-owner-picker", in: app).exists)
    }

    func testDeleteFailureSurfacesServerErrorAndKeepsDeckOpen() {
        let app = launch(personal: true)
        openDeck(in: app, personal: true)
        let delete = app.buttons["Delete deck"]
        XCTAssertTrue(delete.waitForExistence(timeout: 5))
        if !delete.isHittable { app.scrollViews.firstMatch.swipeUp() }
        delete.tap()
        app.buttons["Delete"].tap()

        let alert = app.alerts.firstMatch
        XCTAssertTrue(alert.waitForExistence(timeout: 5))
        XCTAssertTrue(alert.staticTexts["Couldn’t delete deck"].exists)
        XCTAssertTrue(alert.staticTexts["This deck could not be deleted."].exists)
        alert.buttons["OK"].tap()
        XCTAssertTrue(app.navigationBars["Fixture deck"].exists)
    }

    private func checkWorkspace(personal: Bool) {
        let app = launch(personal: personal)
        XCTAssertTrue(app.staticTexts[personal ? "My collection" : "Collection"].waitForExistence(timeout: 5))
        XCTAssertTrue(app.staticTexts[personal ? "$6.00" : "Together"].waitForExistence(timeout: 5))
        XCTAssertEqual(app.staticTexts["Together"].exists, !personal)
        XCTAssertEqual(control("collection-owner-filter", in: app).exists, !personal)

        let copy = app.staticTexts["Fixture card"].firstMatch
        XCTAssertTrue(copy.waitForExistence(timeout: 5))
        if !copy.isHittable { app.scrollViews.firstMatch.swipeUp() }
        copy.tap()
        XCTAssertTrue(app.buttons["Close"].waitForExistence(timeout: 5))
        XCTAssertFalse(control("move-owner-picker", in: app).exists)
        app.buttons["Close"].tap()

        app.tabBars.buttons["Cards"].tap()
        let catalogCard = app.staticTexts["Fixture card"].firstMatch
        XCTAssertTrue(catalogCard.waitForExistence(timeout: 5))
        catalogCard.tap()
        XCTAssertTrue(app.buttons["Done"].waitForExistence(timeout: 5))
        XCTAssertFalse(control("add-owner-picker", in: app).exists)
        app.buttons["Done"].tap()

        openDeck(in: app, personal: personal)
        XCTAssertEqual(control("deck-owner-picker", in: app).exists, !personal)
        XCTAssertEqual(app.buttons["Deck coach"].exists, !personal)
    }

    private func launch(personal: Bool, soloHousehold: Bool = false) -> XCUIApplication {
        continueAfterFailure = false
        let app = XCUIApplication()
        app.launchArguments = ["-ui-testing"] + (personal ? ["-personal-workspace"] : [])
        if soloHousehold { app.launchArguments.append("-solo-household") }
        app.launch()
        return app
    }

    private func openDeck(in app: XCUIApplication, personal: Bool) {
        app.tabBars.buttons["Decks"].tap()
        XCTAssertTrue(app.staticTexts[personal ? "My decks" : "Decks"].waitForExistence(timeout: 5))
        let deck = app.staticTexts["Fixture deck"].firstMatch
        XCTAssertTrue(deck.waitForExistence(timeout: 5))
        deck.tap()
        XCTAssertTrue(app.navigationBars["Fixture deck"].waitForExistence(timeout: 5))
        XCTAssertTrue(app.buttons.matching(identifier: "Add cards").firstMatch.waitForExistence(timeout: 5))
    }

    private func control(_ identifier: String, in app: XCUIApplication) -> XCUIElement {
        app.descendants(matching: .any).matching(identifier: identifier).firstMatch
    }
}
