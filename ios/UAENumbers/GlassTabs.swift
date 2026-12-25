import UIKit

/// The floating bottom tab bar in Apple's Liquid Glass (iOS 26 and newer). The page owns the tabs: it sends their
/// labels, selection and badges, and a tap here presses the page's own (hidden) tab button.
/// Older systems keep the page's tab bar.
final class GlassTabs: UIView {
    struct State: Decodable {
        struct Tab: Decodable { let id, label, badge: String; let on, dot: Bool }
        let rtl, show: Bool
        let tabs: [Tab]
    }

    static var available: Bool {
        if #available(iOS 26.0, *) { return true }
        return false
    }

    private static let height: CGFloat = 66
    private static let symbols: [String: (String, String)] = [
        "home": ("list.bullet.rectangle.portrait", "list.bullet.rectangle.portrait.fill"),
        "fav": ("star", "star.fill"),
        "val": ("tag", "tag.fill"),
        "al": ("bell", "bell.fill"),
        "set": ("gearshape", "gearshape.fill"),
    ]

    var onSelect: ((String) -> Void)?
    private let glass = UIVisualEffectView()
    private let highlight = UIView()
    private let stack = UIStackView()
    private var items: [Item] = []

    init() {
        super.init(frame: .zero)
        translatesAutoresizingMaskIntoConstraints = false
        alpha = 0
        isUserInteractionEnabled = false
        if #available(iOS 26.0, *) {
            let effect = UIGlassEffect(style: .regular)
            effect.isInteractive = true
            glass.effect = effect
            glass.cornerConfiguration = .capsule()
        }
        glass.frame = bounds
        glass.autoresizingMask = [.flexibleWidth, .flexibleHeight]
        addSubview(glass)
        highlight.backgroundColor = UIColor { t in
            t.userInterfaceStyle == .dark ? UIColor(white: 1, alpha: 0.16) : UIColor(red: 120 / 255, green: 108 / 255, blue: 86 / 255, alpha: 0.18)
        }
        glass.contentView.addSubview(highlight)
        stack.distribution = .fillEqually
        glass.contentView.addSubview(stack)
    }

    required init?(coder: NSCoder) { fatalError("init(coder:) is not used") }

    /// Same place and size as the page's own bar: 16 pt from the sides, at most 460 pt wide, floating above the home indicator.
    func install(in parent: UIView) {
        parent.addSubview(self)
        let guide = parent.safeAreaLayoutGuide
        let wide = widthAnchor.constraint(equalTo: guide.widthAnchor, constant: -32)
        wide.priority = .defaultHigh
        let low = bottomAnchor.constraint(equalTo: guide.bottomAnchor, constant: 12)
        low.priority = .defaultHigh
        NSLayoutConstraint.activate([
            heightAnchor.constraint(equalToConstant: Self.height),
            centerXAnchor.constraint(equalTo: guide.centerXAnchor),
            widthAnchor.constraint(lessThanOrEqualToConstant: 460),
            wide, low,
            bottomAnchor.constraint(lessThanOrEqualTo: parent.bottomAnchor, constant: -12),
        ])
    }

    func apply(_ s: State) {
        let first = items.isEmpty
        if items.map(\.id) != s.tabs.map(\.id) {
            items.forEach { $0.removeFromSuperview() }
            items = s.tabs.map { t in
                let item = Item(id: t.id)
                item.addAction(UIAction { [weak self] _ in self?.onSelect?(t.id) }, for: .touchUpInside)
                stack.addArrangedSubview(item)
                return item
            }
        }
        stack.semanticContentAttribute = s.rtl ? .forceRightToLeft : .forceLeftToRight
        for (item, t) in zip(items, s.tabs) {
            let pair = Self.symbols[t.id] ?? ("circle", "circle.fill")
            item.update(label: t.label, symbol: t.on ? pair.1 : pair.0, on: t.on, badge: t.badge, dot: t.dot)
        }
        isUserInteractionEnabled = s.show
        accessibilityElementsHidden = !s.show
        setNeedsLayout()
        UIView.animate(withDuration: first ? 0 : 0.25, delay: 0, options: [.beginFromCurrentState, .allowUserInteraction]) {
            self.alpha = s.show ? 1 : 0
            self.layoutIfNeeded()
        }
    }

    override func layoutSubviews() {
        super.layoutSubviews()
        stack.frame = bounds.insetBy(dx: 4, dy: 4)
        stack.layoutIfNeeded()
        if let on = items.first(where: { $0.isSelected }) {
            highlight.frame = stack.convert(on.frame, to: glass.contentView)
            highlight.layer.cornerRadius = highlight.bounds.height / 2
        }
    }

    /// One tab: symbol, label, and a count or dot at the symbol's corner.
    private final class Item: UIControl {
        let id: String
        private let icon = UIImageView()
        private let title = UILabel()
        private let badge = UILabel()
        private let dot = UIView()

        init(id: String) {
            self.id = id
            super.init(frame: .zero)
            isAccessibilityElement = true
            icon.contentMode = .center
            icon.tintColor = .label
            title.font = .systemFont(ofSize: 11, weight: .semibold)
            title.textAlignment = .center
            title.textColor = .label
            title.adjustsFontSizeToFitWidth = true
            title.minimumScaleFactor = 0.8
            badge.font = .systemFont(ofSize: 10, weight: .bold)
            badge.textAlignment = .center
            badge.textColor = .systemBackground
            badge.backgroundColor = .label
            badge.layer.cornerRadius = 9
            badge.clipsToBounds = true
            dot.backgroundColor = UIColor(red: 154 / 255, green: 139 / 255, blue: 116 / 255, alpha: 1)
            dot.layer.cornerRadius = 4
            [icon, title, badge, dot].forEach { $0.isUserInteractionEnabled = false; addSubview($0) }
        }

        required init?(coder: NSCoder) { fatalError("init(coder:) is not used") }

        func update(label: String, symbol: String, on: Bool, badge count: String, dot hasDot: Bool) {
            isSelected = on
            icon.image = UIImage(systemName: symbol, withConfiguration: UIImage.SymbolConfiguration(pointSize: 19, weight: .medium))
            title.text = label
            badge.text = count
            badge.isHidden = count.isEmpty
            dot.isHidden = !hasDot
            accessibilityLabel = label
            accessibilityValue = count.isEmpty ? nil : count
            accessibilityTraits = on ? [.button, .selected] : .button
            setNeedsLayout()
        }

        override func layoutSubviews() {
            super.layoutSubviews()
            icon.frame = CGRect(x: 0, y: 6, width: bounds.width, height: 27)
            title.frame = CGRect(x: 4, y: 35, width: bounds.width - 8, height: 16)
            let side: CGFloat = effectiveUserInterfaceLayoutDirection == .rightToLeft ? -1 : 1
            let w = max(18, badge.intrinsicContentSize.width + 10)
            badge.frame = CGRect(x: bounds.midX + side * 16 - w / 2, y: 3, width: w, height: 18)
            dot.frame = CGRect(x: bounds.midX + side * 12 - 4, y: 6, width: 8, height: 8)
        }
    }
}
