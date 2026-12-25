import UIKit
import AuthenticationServices
import CryptoKit
import FirebaseCore
import FirebaseAuth
import GoogleSignIn

/// Sign-in with Google or Apple through Firebase Auth. The page keeps favorites and settings in the
/// person's own Firestore document; this class only signs people in and out and hands the page a token.
@MainActor
final class Accounts: NSObject {
    static let shared = Accounts()
    /// False until GoogleService-Info.plist is in the app; the page then hides everything about accounts.
    private(set) static var enabled = false

    private static let providerKey = "account.provider"
    private var appleContinuation: CheckedContinuation<ASAuthorizationAppleIDCredential, Error>?
    private var appleCode: String?
    private weak var window: UIWindow?

    static func configure() {
        guard Bundle.main.path(forResource: "GoogleService-Info", ofType: "plist") != nil else { return }
        FirebaseApp.configure()
        enabled = FirebaseApp.app()?.options.clientID != nil
        // The keychain outlives the app. After a reinstall people start as guests instead of being signed in silently.
        let d = UserDefaults.standard
        if !d.bool(forKey: "account.launched") {
            try? Auth.auth().signOut()
            d.set(true, forKey: "account.launched")
        }
    }

    // MARK: What the page asks for. Each call returns the message for window.__auth.

    func state() -> [String: Any] {
        ["init": true, "user": Self.enabled ? (userInfo() ?? NSNull()) : NSNull()]
    }

    func signIn(_ provider: String, from vc: UIViewController) async -> [String: Any] {
        guard Self.enabled else { return ["error": "other"] }
        do {
            let (credential, name) = try await credential(provider, from: vc)
            _ = try await Auth.auth().signIn(with: credential)
            UserDefaults.standard.set(provider, forKey: Self.providerKey)
            var info = userInfo() ?? [:]
            // Apple gives the name only the first time, and Firebase may not have it on the user yet.
            if (info["name"] as? String ?? "").isEmpty, let name { info["name"] = name }
            return ["user": info]
        } catch {
            return ["error": Self.reason(error)]
        }
    }

    func signOut() {
        guard Self.enabled else { return }
        GIDSignIn.sharedInstance.signOut()
        try? Auth.auth().signOut()
    }

    /// Deleting an account needs a fresh sign-in. For Apple it also gives the code used to revoke access.
    func reauth(from vc: UIViewController) async -> [String: Any] {
        guard Self.enabled, let user = Auth.auth().currentUser else { return ["error": "other"] }
        do {
            let (credential, _) = try await credential(currentProvider(user), from: vc)
            _ = try await user.reauthenticate(with: credential)
            return ["reauthed": true]
        } catch {
            return ["error": Self.reason(error)]
        }
    }

    func deleteUser() async -> [String: Any] {
        guard Self.enabled, let user = Auth.auth().currentUser else { return ["error": "other"] }
        do {
            if let code = appleCode { try? await Auth.auth().revokeToken(withAuthorizationCode: code) }
            appleCode = nil
            if currentProvider(user) == "google" { try? await GIDSignIn.sharedInstance.disconnect() }
            try await user.delete()
            return ["deleted": true]
        } catch {
            return ["error": Self.reason(error)]
        }
    }

    /// `gone` is true when the account no longer exists, for example deleted from another device.
    func token() async -> (token: String?, gone: Bool) {
        guard Self.enabled, let user = Auth.auth().currentUser else { return (nil, true) }
        do {
            return (try await user.getIDToken(), false)
        } catch {
            let dead: [AuthErrorCode] = [.userNotFound, .userDisabled, .userTokenExpired, .invalidUserToken]
            let gone = dead.contains { $0.rawValue == (error as NSError).code } && (error as NSError).domain == AuthErrorDomain
            if gone { signOut() }
            return (nil, gone)
        }
    }

    // MARK: Details

    private func currentProvider(_ user: User) -> String {
        if let p = UserDefaults.standard.string(forKey: Self.providerKey) { return p }
        return user.providerData.contains { $0.providerID == "apple.com" } ? "apple" : "google"
    }

    private func userInfo() -> [String: Any]? {
        guard let u = Auth.auth().currentUser, let project = FirebaseApp.app()?.options.projectID else { return nil }
        var info: [String: Any] = ["uid": u.uid, "provider": currentProvider(u), "project": project]
        if let n = u.displayName, !n.isEmpty { info["name"] = n }
        if let e = u.email, !e.isEmpty { info["email"] = e }
        return info
    }

    private func credential(_ provider: String, from vc: UIViewController) async throws -> (AuthCredential, String?) {
        if provider == "apple" {
            window = vc.view.window
            let nonce = Self.nonce()
            let apple = try await appleSignIn(nonce: nonce)
            guard let data = apple.identityToken, let idToken = String(data: data, encoding: .utf8) else { throw URLError(.badServerResponse) }
            appleCode = apple.authorizationCode.flatMap { String(data: $0, encoding: .utf8) }
            let name = apple.fullName.map { PersonNameComponentsFormatter().string(from: $0) }
            return (OAuthProvider.appleCredential(withIDToken: idToken, rawNonce: nonce, fullName: apple.fullName), name.flatMap { $0.isEmpty ? nil : $0 })
        }
        guard let clientID = FirebaseApp.app()?.options.clientID else { throw URLError(.badURL) }
        GIDSignIn.sharedInstance.configuration = GIDConfiguration(clientID: clientID)
        let result = try await GIDSignIn.sharedInstance.signIn(withPresenting: vc)
        guard let idToken = result.user.idToken?.tokenString else { throw URLError(.badServerResponse) }
        appleCode = nil
        return (GoogleAuthProvider.credential(withIDToken: idToken, accessToken: result.user.accessToken.tokenString), nil)
    }

    private func appleSignIn(nonce: String) async throws -> ASAuthorizationAppleIDCredential {
        let request = ASAuthorizationAppleIDProvider().createRequest()
        request.requestedScopes = [.fullName, .email]
        request.nonce = SHA256.hash(data: Data(nonce.utf8)).map { String(format: "%02x", $0) }.joined()
        let controller = ASAuthorizationController(authorizationRequests: [request])
        controller.delegate = self
        controller.presentationContextProvider = self
        return try await withCheckedThrowingContinuation { c in
            appleContinuation?.resume(throwing: CancellationError())
            appleContinuation = c
            controller.performRequests()
        }
    }

    private static func nonce() -> String {
        let chars = Array("0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz-._")
        var rng = SystemRandomNumberGenerator()
        return String((0..<32).map { _ in chars.randomElement(using: &rng)! })
    }

    private static func reason(_ error: Error) -> String {
        let e = error as NSError
        if error is CancellationError { return "cancel" }
        if e.domain == kGIDSignInErrorDomain, e.code == GIDSignInError.canceled.rawValue { return "cancel" }
        if e.domain == ASAuthorizationError.errorDomain, e.code == ASAuthorizationError.canceled.rawValue { return "cancel" }
        if e.domain == NSURLErrorDomain, e.code != URLError.badServerResponse.rawValue, e.code != URLError.badURL.rawValue { return "net" }
        if e.domain == AuthErrorDomain {
            if e.code == AuthErrorCode.networkError.rawValue { return "net" }
            if e.code == AuthErrorCode.accountExistsWithDifferentCredential.rawValue { return "exists" }
        }
        return "other"
    }
}

extension Accounts: ASAuthorizationControllerDelegate, ASAuthorizationControllerPresentationContextProviding {
    func presentationAnchor(for controller: ASAuthorizationController) -> ASPresentationAnchor {
        window ?? ASPresentationAnchor()
    }

    func authorizationController(controller: ASAuthorizationController, didCompleteWithAuthorization authorization: ASAuthorization) {
        let c = appleContinuation
        appleContinuation = nil
        if let credential = authorization.credential as? ASAuthorizationAppleIDCredential {
            c?.resume(returning: credential)
        } else {
            c?.resume(throwing: URLError(.badServerResponse))
        }
    }

    func authorizationController(controller: ASAuthorizationController, didCompleteWithError error: Error) {
        appleContinuation?.resume(throwing: error)
        appleContinuation = nil
    }
}
