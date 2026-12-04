import Foundation
import BackgroundTasks
import UserNotifications

/// Background check for saved alerts, like the Android AlertJob: iOS wakes the app every few hours
/// (its own schedule), the app downloads the public number list and notifies about new matches.
enum Alerts {
    static let taskId = "com.dunestudio.uaenumbers.alerts"
    static let searchKey = "alert_search"
    private static let dataURL = "https://raw.githubusercontent.com/UAEmirates/uae-numbers-app/main/data/numbers.json"
    private static let d = UserDefaults.standard

    static var lang: String {
        get { d.string(forKey: "lang") ?? (Locale.preferredLanguages.first?.hasPrefix("ar") == true ? "ar" : "en") }
        set { d.set(newValue, forKey: "lang") }
    }

    /// Rules come from the page as [{id, q, re, max, label, seed:[keys]}]. New rules start with their seed as already seen.
    static func saveRules(_ json: String) {
        guard let rules = (try? JSONSerialization.jsonObject(with: Data(json.utf8))) as? [[String: Any]] else { return }
        var seen = d.dictionary(forKey: "seen") as? [String: [String]] ?? [:]
        var kept: [[String: Any]] = []
        var ids = Set<String>()
        for var r in rules {
            guard let id = r["id"] as? String else { continue }
            ids.insert(id)
            if seen[id] == nil { seen[id] = r["seed"] as? [String] ?? [] }
            r.removeValue(forKey: "seed")
            kept.append(r)
        }
        seen = seen.filter { ids.contains($0.key) }
        d.set(seen, forKey: "seen")
        if let data = try? JSONSerialization.data(withJSONObject: kept) { d.set(data, forKey: "rules") }
        schedule()
    }

    private static var rules: [[String: Any]] {
        guard let data = d.data(forKey: "rules") else { return [] }
        return (try? JSONSerialization.jsonObject(with: data)) as? [[String: Any]] ?? []
    }

    static func register() {
        BGTaskScheduler.shared.register(forTaskWithIdentifier: taskId, using: nil) { task in
            schedule()
            let work = Task {
                await check()
                task.setTaskCompleted(success: true)
            }
            task.expirationHandler = { work.cancel() }
        }
    }

    static func schedule() {
        if rules.isEmpty {
            BGTaskScheduler.shared.cancel(taskRequestWithIdentifier: taskId)
            return
        }
        let req = BGAppRefreshTaskRequest(identifier: taskId)
        req.earliestBeginDate = Date(timeIntervalSinceNow: 3 * 60 * 60)
        try? BGTaskScheduler.shared.submit(req)
    }

    static func check() async {
        let rules = self.rules
        if rules.isEmpty { return }
        var comps = URLComponents(string: dataURL)!
        comps.queryItems = [URLQueryItem(name: "t", value: String(Int(Date().timeIntervalSince1970)))]
        var req = URLRequest(url: comps.url!, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 30)
        req.httpMethod = "GET"
        guard let (data, _) = try? await URLSession.shared.data(for: req),
              let obj = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
              let rows = obj["rows"] as? [[String: Any]] else { return }

        let ar = lang == "ar"
        let nf = NumberFormatter()
        nf.numberStyle = .decimal
        nf.locale = Locale(identifier: "en_US")
        var seen = d.dictionary(forKey: "seen") as? [String: [String]] ?? [:]

        for r in rules {
            guard let id = r["id"] as? String else { continue }
            let pattern = r["re"] as? String ?? ""
            let re = pattern.isEmpty ? nil : try? NSRegularExpression(pattern: pattern)
            if !pattern.isEmpty && re == nil { continue }
            let max = (r["max"] as? NSNumber)?.doubleValue ?? 0
            var known = Set(seen[id] ?? [])
            var hits: [[String: Any]] = []
            for row in rows {
                guard (row["status"] as? String) == "Available" else { continue }
                let price = (row["price"] as? NSNumber)?.doubleValue
                if max > 0 && (price == nil || price! > max) { continue }
                let number = row["number"] as? String ?? ""
                let digits = number.lowercased().filter { $0.isNumber || $0 == "x" }
                if let re, re.firstMatch(in: digits, range: NSRange(digits.startIndex..., in: digits)) == nil { continue }
                let key = (row["seller"] as? String ?? "") + "|" + number
                if known.insert(key).inserted { hits.append(row) }
            }
            if hits.isEmpty { continue }
            seen[id] = Array(known)

            let first = hits[0]
            let number = first["number"] as? String ?? ""
            let priceText: String
            if let p = first["price"] as? NSNumber {
                priceText = (nf.string(from: p) ?? "\(p)") + (ar ? " درهم" : " AED")
            } else {
                priceText = ar ? "السعر عند الطلب" : "Ask price"
            }
            let label = (r["label"] as? String).flatMap { $0.isEmpty ? nil : $0 } ?? (r["q"] as? String ?? "")
            let content = UNMutableNotificationContent()
            content.title = hits.count == 1
                ? (ar ? "رقم جديد: " : "New number: ") + number
                : (ar ? "\(hits.count) أرقام جديدة تطابق " : "\(hits.count) new numbers match ") + label
            content.body = number + " · " + priceText + " · " + (first["seller"] as? String ?? "")
            content.sound = .default
            content.userInfo = [searchKey: r["q"] as? String ?? ""]
            try? await UNUserNotificationCenter.current().add(UNNotificationRequest(identifier: "alert-" + id, content: content, trigger: nil))
        }
        d.set(seen, forKey: "seen")
    }
}
