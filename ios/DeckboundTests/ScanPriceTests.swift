import XCTest
@testable import Deckbound

@MainActor
final class ScanPriceTests: XCTestCase {
    func testPriceSummaryShowsNonFoilAndFoil() {
        let item = ScanModel.Added(
            copyId: "c1",
            name: "Ahri",
            qty: 1,
            price: 4.5,
            priceFoil: 24.0,
            priceEtched: nil
        )
        XCTAssertEqual(item.priceSummary, "Non-foil $4.50 · Foil $24.00")
    }

    func testPriceSummaryHandlesMissingPricesAndEtched() {
        let foilOnly = ScanModel.Added(
            copyId: "c2",
            name: "Overnumbered Promo",
            qty: 1,
            price: nil,
            priceFoil: 85.0,
            priceEtched: nil
        )
        XCTAssertEqual(foilOnly.priceSummary, "Non-foil — · Foil $85.00")

        let unpriced = ScanModel.Added(
            copyId: "c3",
            name: "Token",
            qty: 2,
            price: nil,
            priceFoil: nil,
            priceEtched: nil
        )
        XCTAssertEqual(unpriced.priceSummary, "Non-foil — · Foil —")

        let etched = ScanModel.Added(
            copyId: "c4",
            name: "Commander",
            qty: 1,
            price: 1.25,
            priceFoil: 3.5,
            priceEtched: 12.0
        )
        XCTAssertEqual(etched.priceSummary, "Non-foil $1.25 · Foil $3.50 · Etched $12.00")
    }
}
