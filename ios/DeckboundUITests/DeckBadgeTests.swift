import XCTest

@MainActor
final class DeckBadgeTests: XCTestCase {
    func testDeckListAndDetailShowCollectionVerification() {
        continueAfterFailure = false
        let app = XCUIApplication()
        app.launchArguments = ["-ui-testing", "-deck-badges"]
        app.launch()
        app.tabBars.buttons["Decks"].tap()

        XCTAssertTrue(app.staticTexts["Verified"].waitForExistence(timeout: 5))
        XCTAssertTrue(app.staticTexts["Unverified"].exists)
        XCTAssertTrue(app.staticTexts["Theory"].exists)
        saveScreenshot("deck-list", in: app)

        openDeck("Ready deck", in: app)
        XCTAssertTrue(app.staticTexts["Collection verified"].exists)
        XCTAssertTrue(app.staticTexts.containing(NSPredicate(format: "label BEGINSWITH %@", "Owned:")).firstMatch.exists)
        saveScreenshot("owned-detail", in: app)
        app.navigationBars.buttons.firstMatch.tap()

        openDeck("Short deck", in: app)
        XCTAssertTrue(app.staticTexts["Not verified"].exists)
        app.navigationBars.buttons.firstMatch.tap()

        openDeck("Theory deck", in: app)
        XCTAssertTrue(app.staticTexts.containing(NSPredicate(format: "label BEGINSWITH %@", "Theory:")).firstMatch.exists)
        assertNoVerification(in: app)
        saveScreenshot("theory-detail", in: app)
        app.navigationBars.buttons.firstMatch.tap()

        openDeck("Legacy deck", in: app)
        assertNoVerification(in: app)
    }

    private func openDeck(_ name: String, in app: XCUIApplication) {
        let title = app.staticTexts[name].firstMatch
        XCTAssertTrue(title.waitForExistence(timeout: 5))
        if !title.isHittable { app.scrollViews.firstMatch.swipeUp() }
        title.tap()
        XCTAssertTrue(app.navigationBars[name].waitForExistence(timeout: 5))
    }

    private func assertNoVerification(in app: XCUIApplication) {
        XCTAssertFalse(app.staticTexts["Collection verified"].exists)
        XCTAssertFalse(app.staticTexts["Not verified"].exists)
    }

    private func saveScreenshot(_ name: String, in app: XCUIApplication) {
        let attachment = XCTAttachment(screenshot: app.screenshot())
        attachment.name = name
        attachment.lifetime = .keepAlways
        add(attachment)
    }
}
