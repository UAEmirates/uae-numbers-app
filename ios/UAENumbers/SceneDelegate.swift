import UIKit
import GoogleSignIn

/// One window per scene. iPhone Duo can show the app in two windows or beside another app, so every scene gets its own page.
final class SceneDelegate: UIResponder, UIWindowSceneDelegate {
    var window: UIWindow?

    func scene(_ scene: UIScene, willConnectTo session: UISceneSession, options connectionOptions: UIScene.ConnectionOptions) {
        guard let windowScene = scene as? UIWindowScene else { return }
        let window = UIWindow(windowScene: windowScene)
        window.rootViewController = WebViewController()
        window.makeKeyAndVisible()
        self.window = window
    }

    // Google's sign-in page returns to the app through a link.
    func scene(_ scene: UIScene, openURLContexts URLContexts: Set<UIOpenURLContext>) {
        for c in URLContexts where Accounts.enabled { _ = GIDSignIn.sharedInstance.handle(c.url) }
    }

    func sceneWillEnterForeground(_ scene: UIScene) {
        (window?.rootViewController as? WebViewController)?.appCameBack()
    }

    func sceneDidEnterBackground(_ scene: UIScene) {
        Alerts.schedule()
    }
}
