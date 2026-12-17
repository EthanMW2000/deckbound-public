import SwiftUI

/// The 18 hand-drawn Deckbound icons from `14-ios-icons.png`, shipped as template SVG assets.
enum DeckIcon: String, CaseIterable {
    case binder
    case cards
    case decks
    case activity
    case household
    case scan
    case filter
    case add
    case remove
    case back
    case invite
    case magic
    case riftbound
    case main
    case runes
    case battlefields
    case owned
    case coach

    var assetName: String { "icon-\(rawValue)" }

    func image(size: CGFloat = 18) -> some View {
        Image(assetName)
            .renderingMode(.template)
            .resizable()
            .aspectRatio(contentMode: .fit)
            .frame(width: size, height: size)
    }
}

struct DeckLabel: View {
    let title: String
    let icon: DeckIcon
    var iconSize: CGFloat = 16
    var spacing: CGFloat = 6

    var body: some View {
        HStack(spacing: spacing) {
            icon.image(size: iconSize)
            Text(title)
        }
    }
}
