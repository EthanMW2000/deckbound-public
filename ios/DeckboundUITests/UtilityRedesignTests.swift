import XCTest

@MainActor
final class UtilityRedesignTests: XCTestCase {
    func testCollectionThreeColumnGridFillsFullWidthWithUniformSpacing() {
        let app = launch("-utility-grid")

        // Verify List view defaults: Scan button, filters, inline steppers, and List/Grid toggle
        XCTAssertTrue(app.buttons["collection-scan-button"].waitForExistence(timeout: 5))
        XCTAssertTrue(app.buttons["collection-game-filter"].exists)
        XCTAssertTrue(app.buttons["collection-color-filter"].exists)
        XCTAssertTrue(app.buttons["collection-owner-filter"].exists)
        XCTAssertTrue(app.buttons["collection-finish-filter"].exists)
        XCTAssertTrue(app.buttons["Add one Jinx, Loose Cannon"].exists)
        XCTAssertTrue(app.buttons["Remove one Jinx, Loose Cannon"].exists)
        attach("utility-collection-list", from: app)

        // Switch to 3-column Grid view
        app.buttons["collection-density-grid"].tap()
        let t1 = app.buttons["collection-grid-tile-u1"]
        let t2 = app.buttons["collection-grid-tile-u2"]
        let t3 = app.buttons["collection-grid-tile-u3"]
        XCTAssertTrue(t1.waitForExistence(timeout: 5))
        XCTAssertTrue(t2.exists)
        XCTAssertTrue(t3.exists)

        // All 3 tiles sit on the same row
        XCTAssertEqual(t1.frame.minY, t2.frame.minY, accuracy: 1)
        XCTAssertEqual(t2.frame.minY, t3.frame.minY, accuracy: 1)

        // Equal-width flexible columns filling the full horizontal width cleanly
        XCTAssertEqual(t1.frame.width, t2.frame.width, accuracy: 1)
        XCTAssertEqual(t2.frame.width, t3.frame.width, accuracy: 1)
        XCTAssertEqual(t1.frame.minX, 14, accuracy: 2)
        XCTAssertEqual(app.frame.maxX - t3.frame.maxX, 14, accuracy: 2)

        // Tight uniform spacing (~8pt) between columns
        let gap1 = t2.frame.minX - t1.frame.maxX
        let gap2 = t3.frame.minX - t2.frame.maxX
        XCTAssertEqual(gap1, 8, accuracy: 2)
        XCTAssertEqual(gap2, 8, accuracy: 2)
        attach("utility-collection-grid", from: app)

        // Filter by Finish -> Foil shows only Ahri
        app.buttons["collection-finish-filter"].tap()
        app.buttons["Foil"].tap()
        XCTAssertTrue(t2.waitForExistence(timeout: 5))
        XCTAssertTrue(t1.waitForNonExistence(timeout: 5))
    }

    func testUtilityNavigationCoversAllFourTabs() {
        let app = launch("-utility-grid")
        XCTAssertEqual(app.tabBars.buttons.count, 5)
        XCTAssertTrue(app.tabBars.buttons["Collection"].exists)
        XCTAssertTrue(app.tabBars.buttons["Cards"].exists)
        XCTAssertTrue(app.tabBars.buttons["Decks"].exists)
        XCTAssertTrue(app.tabBars.buttons["Tracker"].exists)
        XCTAssertTrue(app.tabBars.buttons["Household"].exists)

        // Card detail screen
        app.tabBars.buttons["Cards"].tap()
        let card = app.staticTexts["Fixture card"].firstMatch
        XCTAssertTrue(card.waitForExistence(timeout: 5))
        card.tap()
        XCTAssertTrue(app.buttons["Add copies"].waitForExistence(timeout: 5))
        XCTAssertTrue(app.staticTexts["PRINTINGS"].exists || app.staticTexts["Printings"].exists)
        XCTAssertTrue(app.staticTexts["OWNERS"].exists || app.staticTexts["Owners"].exists)
        attach("utility-card-detail", from: app)
        app.buttons["Done"].tap()

        // Deck detail screen with custom back glyph
        app.tabBars.buttons["Decks"].tap()
        let deck = app.staticTexts["Fixture deck"].firstMatch
        XCTAssertTrue(deck.waitForExistence(timeout: 5))
        deck.tap()
        XCTAssertTrue(app.staticTexts["Main"].waitForExistence(timeout: 5))
        XCTAssertTrue(app.staticTexts["Runes"].exists)
        XCTAssertTrue(app.staticTexts["Battlefields"].exists)
        XCTAssertTrue(app.buttons["custom-back-button"].exists)
        attach("utility-deck-detail", from: app)
        app.buttons["custom-back-button"].tap()

        // Household screen + Show other owners hides Sam from summary strip
        app.tabBars.buttons["Household"].tap()
        XCTAssertTrue(app.staticTexts["Default game"].waitForExistence(timeout: 5))
        XCTAssertTrue(app.staticTexts["Default view"].exists)
        let showOtherSwitch = app.switches["Show other owners"]
        XCTAssertTrue(showOtherSwitch.exists)
        attach("utility-household", from: app)

        showOtherSwitch.tap()
        app.tabBars.buttons["Collection"].tap()
        let summaryStrip = app.otherElements["collection-summary-strip"]
        XCTAssertTrue(summaryStrip.waitForExistence(timeout: 5))
        XCTAssertFalse(app.staticTexts["Sam"].exists)
        XCTAssertFalse(app.buttons["collection-owner-filter"].exists)
        attach("utility-show-other-owners-off", from: app)

        // Restore toggle for cleanliness
        app.tabBars.buttons["Household"].tap()
        showOtherSwitch.tap()
    }

    func testSleevedStepperGroupsCleanlyAndCollectionTapOpensCardDetailWithAllPrintings() {
        let app = launch("-utility-grid")
        let countLabel = app.staticTexts["collection-printings-count"]
        XCTAssertTrue(countLabel.waitForExistence(timeout: 5))
        XCTAssertEqual(countLabel.label, "3 printings")

        // Tap + on sleeved Jinx row (server spills 3rd copy to binder):
        // printing count stays at "3 printings" and the row increments cleanly to 3 (no separate Unassigned row).
        app.buttons["Add one Jinx, Loose Cannon"].tap()
        XCTAssertTrue(app.staticTexts["3"].waitForExistence(timeout: 5))
        XCTAssertEqual(countLabel.label, "3 printings")
        XCTAssertFalse(app.staticTexts["Unassigned · Normal"].exists)
        attach("utility-sleeved-stepper-grouped", from: app)

        // Tapping Jinx in Collection opens Card Detail (with Printings showing #1 Current and #11, Owners, and Move & manage)
        app.buttons["collection-list-row-u1"].tap()
        XCTAssertTrue(app.buttons["add-copies-button"].waitForExistence(timeout: 5))
        XCTAssertTrue(app.buttons["printing-row-u1"].waitForExistence(timeout: 5))
        XCTAssertTrue(app.buttons["printing-row-u1-alt"].waitForExistence(timeout: 5))
        XCTAssertTrue(app.staticTexts["Current"].exists)
        XCTAssertTrue(app.buttons["Move"].exists)
        attach("utility-collection-card-detail-printings", from: app)
        app.buttons["Close"].tap()
    }

    func testCardsGridPlusMinusChangesCollectionWithoutOpeningCard() {
        let app = launch()
        app.tabBars.buttons["Cards"].tap()
        let add = app.buttons["card-add-card"]
        let remove = app.buttons["card-remove-card"]
        XCTAssertTrue(add.waitForExistence(timeout: 5))
        XCTAssertEqual(add.label, "Add one Fixture card")
        XCTAssertEqual(remove.label, "Remove one Fixture card")
        XCTAssertEqual(app.staticTexts["card-owned-card"].label, "2 owned")

        add.tap()
        XCTAssertTrue(app.staticTexts["3 owned"].waitForExistence(timeout: 5))
        XCTAssertFalse(app.buttons["Add copies"].exists, "+ must not open the card")
        attach("cards-grid-quick-add", from: app)

        for _ in 0..<3 { remove.tap() }
        let removed = expectation(for: NSPredicate(format: "exists == false"), evaluatedWith: remove)
        wait(for: [removed], timeout: 5)
        XCTAssertFalse(app.staticTexts["card-owned-card"].exists)
        XCTAssertTrue(add.exists, "+ stays available at zero")
        XCTAssertFalse(app.buttons["Add copies"].exists, "- must not open the card")
        attach("cards-grid-quick-remove-to-zero", from: app)

        app.buttons["card-tile-card"].tap()
        XCTAssertTrue(app.buttons["Add copies"].waitForExistence(timeout: 5))
        app.buttons["Done"].tap()
    }

    private func launch(_ arguments: String...) -> XCUIApplication {
        continueAfterFailure = false
        let app = XCUIApplication()
        app.launchArguments = ["-ui-testing"] + arguments
        app.launch()
        return app
    }

    private func attach(_ name: String, from app: XCUIApplication) {
        let attachment = XCTAttachment(screenshot: app.screenshot())
        attachment.name = name
        attachment.lifetime = .keepAlways
        add(attachment)
    }
}
