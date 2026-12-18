import SwiftUI
import UIKit

/// Controls dynamic portrait/landscape orientation locking so the main Deckbound tabs stay
/// portrait on iPhone while the full-screen Tabletop Tracker runs in landscape.
final class OrientationDelegate: NSObject, UIApplicationDelegate {
    static var orientationLock: UIInterfaceOrientationMask = .portrait

    func application(
        _ application: UIApplication,
        supportedInterfaceOrientationsFor window: UIWindow?
    ) -> UIInterfaceOrientationMask {
        Self.orientationLock
    }

    @MainActor
    static func set(_ mask: UIInterfaceOrientationMask, rotateTo preferred: UIInterfaceOrientationMask? = nil) {
        orientationLock = mask
        guard let scene = UIApplication.shared.connectedScenes.first as? UIWindowScene else { return }
        scene.windows.first?.rootViewController?.setNeedsUpdateOfSupportedInterfaceOrientations()
        let target = preferred ?? mask
        scene.requestGeometryUpdate(.iOS(interfaceOrientations: target)) { _ in }
    }
}
