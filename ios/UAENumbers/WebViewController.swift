import UIKit
import WebKit
import UserNotifications

/// Shows the shared app page (index.html, the same file the Android app uses) and gives it the
/// same `NativeUI` bridge the Android app has: version, language, theme colours, alerts and sharing.
final class WebViewController: UIViewController, WKNavigationDelegate, WKUIDelegate, WKScriptMessageHandler {
    // The page runs on this made-up https origin so its local storage (favorites, last data) persists, as on Android.
    private static let base = URL(string: "https://uae-numbers.local/")!
    private static var live = NSHashTable<WebViewController>.weakObjects()
    private static var pendingSearch: String?

    private var web: WKWebView!
    private var loaded = false
    private var darkBars = false
    private var tabs: GlassTabs?

    override var preferredStatusBarStyle: UIStatusBarStyle { darkBars ? .lightContent : .darkContent }

    override func viewDidLoad() {
        super.viewDidLoad()
        Self.live.add(self)
        view.backgroundColor = UIColor(named: "LaunchBG")

        let content = WKUserContentController()
        content.addUserScript(WKUserScript(source: Self.bridgeScript(), injectionTime: .atDocumentStart, forMainFrameOnly: true))
        content.add(WeakHandler(self), name: "native")
        let config = WKWebViewConfiguration()
        config.userContentController = content
        config.websiteDataStore = .default()
        config.allowsInlineMediaPlayback = true

        web = WKWebView(frame: .zero, configuration: config)
        web.navigationDelegate = self
        web.uiDelegate = self
        web.isOpaque = false
        web.backgroundColor = .clear
        web.scrollView.backgroundColor = .clear
        web.allowsBackForwardNavigationGestures = false
        web.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(web)
        // The page runs under the status bar and pads the top and bottom itself; the sides stay clear of the camera.
        web.scrollView.contentInsetAdjustmentBehavior = .never
        NSLayoutConstraint.activate([
            web.topAnchor.constraint(equalTo: view.topAnchor),
            web.leadingAnchor.constraint(equalTo: view.safeAreaLayoutGuide.leadingAnchor),
            web.trailingAnchor.constraint(equalTo: view.safeAreaLayoutGuide.trailingAnchor),
            web.bottomAnchor.constraint(equalTo: view.bottomAnchor),
        ])

        if GlassTabs.available {
            let bar = GlassTabs()
            bar.onSelect = { [weak self] id in
                self?.web.evaluateJavaScript("document.querySelector('#tabbar [data-tab=\"\(id)\"]').click()")
            }
            bar.install(in: view)
            tabs = bar
        }

        if let url = Bundle.main.url(forResource: "index", withExtension: "html"),
           let html = try? String(contentsOf: url, encoding: .utf8) {
            web.loadHTMLString(html, baseURL: Self.base)
        } else {
            web.loadHTMLString("<p>Could not open the app page.</p>", baseURL: Self.base)
        }
    }

    // MARK: Bridge

    private static func bridgeScript() -> String {
        let version = Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? ""
        let link = Bundle.main.object(forInfoDictionaryKey: "AppStoreLink") as? String ?? ""
        // Screenshot runs pass -previewLang en|ar (and -previewTheme light|dark) to skip the first-launch language screen.
        var preview = ""
        for (arg, key) in [("previewLang", "lang"), ("previewTheme", "theme")] {
            if let v = UserDefaults.standard.string(forKey: arg) {
                preview += "try{localStorage.setItem('\(key)',JSON.stringify(\(jsString(v))))}catch(e){}"
            }
        }
        if let v = UserDefaults.standard.string(forKey: "previewSection") {
            preview += "try{localStorage.setItem('sec',JSON.stringify(\(jsString(v == "plates" ? "pl" : "num"))))}catch(e){}"
        }
        if let id = UserDefaults.standard.string(forKey: "previewClick") {
            preview += "addEventListener('load',()=>setTimeout(()=>{const b=document.getElementById(\(jsString(id)));b&&b.click()},4000));"
        }
        if let y = UserDefaults.standard.string(forKey: "previewScroll").flatMap(Int.init) {
            preview += "addEventListener('load',()=>setTimeout(()=>scrollTo(0,\(y)),6000));"
        }
        // -previewSignIn YES shows the sign-in page in screenshots, also before Firebase is set up.
        let showSignIn = UserDefaults.standard.bool(forKey: "previewSignIn")
        if showSignIn { preview += "try{localStorage.setItem('siDue','true')}catch(e){}" }
        return """
        (function(){
          \(preview)
          const post=(op,args)=>{try{webkit.messageHandlers.native.postMessage({op,args})}catch(e){}};
          window.__canNotify=false;
          window.__nativeTabs=\(GlassTabs.available);
          window.__signIn=\(Accounts.enabled || showSignIn);
          window.__appLink=\(jsString(link));
          window.NativeUI={
            version:()=>\(jsString(version)),
            setLang:l=>post('setLang',[l]),
            saveAlerts:j=>post('saveAlerts',[j]),
            askNotify:()=>post('askNotify',[]),
            canNotify:()=>window.__canNotify,
            shareImage:(b64,text,name)=>post('shareImage',[b64,text,name]),
            setBars:(css,dark)=>post('setBars',[css,!!dark]),
            setTabs:j=>post('setTabs',[j]),
            authState:()=>post('authState',[]),
            signIn:p=>post('signIn',[p]),
            signOut:()=>post('signOut',[]),
            reauth:()=>post('reauth',[]),
            deleteUser:()=>post('deleteUser',[]),
            getToken:id=>post('getToken',[id])
          };
        })();
        """
    }

    func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage) {
        guard let body = message.body as? [String: Any], let op = body["op"] as? String else { return }
        let args = body["args"] as? [Any] ?? []
        switch op {
        case "setLang":
            if let l = args.first as? String { Alerts.lang = l }
        case "saveAlerts":
            if let j = args.first as? String { Alerts.saveRules(j) }
        case "askNotify":
            UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound, .badge]) { _, _ in
                DispatchQueue.main.async { self.syncNotifyState() }
            }
        case "shareImage":
            if args.count >= 3, let b64 = args[0] as? String, let text = args[1] as? String { share(b64: b64, text: text) }
        case "setBars":
            if args.count >= 2, let css = args[0] as? String { setBars(css: css, dark: args[1] as? Bool ?? false) }
        case "setTabs":
            if let j = args.first as? String, let state = try? JSONDecoder().decode(GlassTabs.State.self, from: Data(j.utf8)) {
                tabs?.apply(state)
            }
        case "authState":
            sendAuth(Accounts.shared.state())
        case "signIn":
            guard let provider = args.first as? String else { return }
            Task { sendAuth(await Accounts.shared.signIn(provider, from: self), everywhere: true) }
        case "signOut":
            Accounts.shared.signOut()
            sendAuth(["user": NSNull()], everywhere: true)
        case "reauth":
            Task { sendAuth(await Accounts.shared.reauth(from: self)) }
        case "deleteUser":
            Task { sendAuth(await Accounts.shared.deleteUser(), everywhere: true) }
        case "getToken":
            guard let id = args.first as? Int else { return }
            Task {
                let (token, gone) = await Accounts.shared.token()
                _ = try? await web.evaluateJavaScript("window.__token(\(id),\(token.map(Self.jsString) ?? "null"));0")
                if gone { sendAuth(["user": NSNull()], everywhere: true) }
            }
        default:
            break
        }
    }

    /// Answers the page. Sign-in, sign-out and deletion also reach the app's other windows; errors stay in this one.
    private func sendAuth(_ message: [String: Any], everywhere: Bool = false) {
        guard let data = try? JSONSerialization.data(withJSONObject: message), let json = String(data: data, encoding: .utf8) else { return }
        let targets = everywhere && message["error"] == nil ? Self.live.allObjects : [self]
        for c in targets { c.web.evaluateJavaScript("window.__auth&&window.__auth(\(json));0") }
    }

    private func setBars(css: String, dark: Bool) {
        let p = css.components(separatedBy: CharacterSet(charactersIn: "0123456789").inverted).filter { !$0.isEmpty }.compactMap { Double($0) }
        let c = p.count >= 3 ? UIColor(red: p[0] / 255, green: p[1] / 255, blue: p[2] / 255, alpha: 1) : (dark ? .black : .white)
        view.backgroundColor = c
        darkBars = dark
        tabs?.overrideUserInterfaceStyle = dark ? .dark : .light
        setNeedsStatusBarAppearanceUpdate()
    }

    private func share(b64: String, text: String) {
        var items: [Any] = []
        if let data = Data(base64Encoded: b64, options: .ignoreUnknownCharacters), let img = UIImage(data: data) { items.append(img) }
        if !text.isEmpty { items.append(text) }
        let vc = UIActivityViewController(activityItems: items, applicationActivities: nil)
        if let pop = vc.popoverPresentationController {
            pop.sourceView = view
            pop.sourceRect = CGRect(x: view.bounds.midX, y: view.bounds.midY, width: 1, height: 1)
            pop.permittedArrowDirections = []
        }
        present(vc, animated: true)
    }

    /// Tells the page whether notifications are allowed, then redraws the alerts sheet.
    private func syncNotifyState() {
        UNUserNotificationCenter.current().getNotificationSettings { s in
            let ok = s.authorizationStatus == .authorized || s.authorizationStatus == .provisional || s.authorizationStatus == .ephemeral
            DispatchQueue.main.async {
                self.web.evaluateJavaScript("window.__canNotify=\(ok);window.renderAlerts&&renderAlerts()")
            }
        }
    }

    // MARK: App events

    func appCameBack() {
        guard loaded else { return }
        web.evaluateJavaScript("window.refresh&&window.refresh(true)")
        syncNotifyState()
    }

    static func openSearch(_ q: String) {
        pendingSearch = q
        for c in live.allObjects where c.loaded { c.runPendingSearch(); break }
    }

    private func runPendingSearch() {
        guard let q = Self.pendingSearch else { return }
        Self.pendingSearch = nil
        web.evaluateJavaScript("window.openSearch&&window.openSearch(\(Self.jsString(q)))")
    }

    // MARK: Navigation

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        loaded = true
        syncNotifyState()
        runPendingSearch()
    }

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url = action.request.url else { return decisionHandler(.cancel) }
        if url.host == Self.base.host || url.scheme == "about" || url.scheme == "data" || url.scheme == "blob" || action.targetFrame?.isMainFrame == false {
            return decisionHandler(.allow)
        }
        // WhatsApp, Instagram and other links open in their own apps or Safari.
        UIApplication.shared.open(url)
        decisionHandler(.cancel)
    }

    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration, for action: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        if let url = action.request.url { UIApplication.shared.open(url) }
        return nil
    }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        webView.reload()
    }

    private static func jsString(_ s: String) -> String {
        let data = (try? JSONSerialization.data(withJSONObject: [s])) ?? Data("[\"\"]".utf8)
        let arr = String(data: data, encoding: .utf8) ?? "[\"\"]"
        return String(arr.dropFirst().dropLast())
    }
}

/// Avoids a retain cycle between the web view's content controller and the view controller.
private final class WeakHandler: NSObject, WKScriptMessageHandler {
    weak var target: WKScriptMessageHandler?
    init(_ target: WKScriptMessageHandler) { self.target = target }
    func userContentController(_ c: WKUserContentController, didReceive m: WKScriptMessage) {
        target?.userContentController(c, didReceive: m)
    }
}
