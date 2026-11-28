import AppKit
import ApplicationServices
import Foundation

struct Input: Decodable { let title: String; let url: String }
struct Output: Encodable { let links: [String] }
struct SearchFailure: LocalizedError {
    let message: String
    var errorDescription: String? { message }
}

func attribute(_ element: AXUIElement, _ key: String) -> CFTypeRef? {
    var value: CFTypeRef?
    let status = AXUIElementCopyAttributeValue(element, key as CFString, &value)
    return status == .success ? value : nil
}

let diagnosticMode = ProcessInfo.processInfo.environment["NEWS_RELAY_DIAGNOSTICS"] == "1"

func trace(_ message: String) {
    if diagnosticMode { FileHandle.standardError.write(Data((message + "\n").utf8)) }
}

func axElement(_ value: CFTypeRef?) -> AXUIElement? {
    guard let value, CFGetTypeID(value) == AXUIElementGetTypeID() else { return nil }
    return unsafeBitCast(value, to: AXUIElement.self)
}

func text(_ element: AXUIElement, _ keys: [String]) -> String {
    keys.compactMap { attribute(element, $0) as? String }.joined(separator: " ")
}

func children(_ element: AXUIElement) -> [AXUIElement] {
    attribute(element, "AXChildren") as? [AXUIElement] ?? []
}

func elements(_ root: AXUIElement, limit: Int = 1600) -> [AXUIElement] {
    var stack = [root]
    var items = [AXUIElement]()
    while let next = stack.popLast(), items.count < limit {
        items.append(next)
        stack.append(contentsOf: children(next).reversed())
    }
    return items
}

func waitFor<T>(_ seconds: TimeInterval, _ probe: () -> T?) -> T? {
    let deadline = ProcessInfo.processInfo.systemUptime + seconds
    repeat {
        if let value = probe() { return value }
        Thread.sleep(forTimeInterval: 0.15)
    } while ProcessInfo.processInfo.systemUptime < deadline
    return nil
}

func words(_ string: String) -> Set<String> {
    let ignore: Set<String> = ["the", "and", "for", "with", "from", "this", "that", "has", "have", "will", "into"]
    return Set(string.lowercased().components(separatedBy: CharacterSet.alphanumerics.inverted)
        .filter { $0.count >= 3 && !ignore.contains($0) })
}

func label(_ item: AXUIElement) -> String {
    text(item, ["AXTitle", "AXDescription", "AXValue", "AXHelp"])
        .trimmingCharacters(in: .whitespacesAndNewlines)
}

func appleLink(_ value: String?) -> String? {
    guard let value, let url = URL(string: value.trimmingCharacters(in: .whitespacesAndNewlines)),
          ((url.scheme == "https" && url.host == "apple.news") ||
              (["applenews", "applenewss"].contains(url.scheme ?? "") && (url.host ?? "").isEmpty)),
          url.path.range(of: #"^/A[A-Za-z0-9_-]{21}[AQgw]$"#, options: .regularExpression) != nil else { return nil }
    return "https://apple.news" + url.path
}

final class NewsSearch {
    let app: NSRunningApplication
    let ui: AXUIElement
    let pasteboard = NSPasteboard.general
    let previousApp = NSWorkspace.shared.frontmostApplication
    var lastClipboardWrite: Int?
    lazy var originalClipboard = (pasteboard.pasteboardItems ?? []).map { item in
        Dictionary(uniqueKeysWithValues: item.types.compactMap { type in
            item.data(forType: type).map { (type, $0) }
        })
    }

    init() throws {
        guard AXIsProcessTrusted() else {
            throw SearchFailure(message: "Allow Terminal or news_search in System Settings → Privacy & Security → Accessibility.")
        }
        let open = Process()
        open.executableURL = URL(fileURLWithPath: "/usr/bin/open")
        open.arguments = ["-b", "com.apple.news"]
        try open.run()
        open.waitUntilExit()
        guard open.terminationStatus == 0,
              let app = waitFor(4, { NSRunningApplication.runningApplications(withBundleIdentifier: "com.apple.news").first }) else {
            throw SearchFailure(message: "Open Apple News on this Mac and finish its initial setup.")
        }
        self.app = app
        self.ui = AXUIElementCreateApplication(app.processIdentifier)
        AXUIElementSetMessagingTimeout(ui, 0.8)
    }

    func restore() {
        if lastClipboardWrite == pasteboard.changeCount {
            let items = originalClipboard.map { values -> NSPasteboardItem in
                let item = NSPasteboardItem()
                for (type, value) in values { item.setData(value, forType: type) }
                return item
            }
            pasteboard.clearContents()
            if !items.isEmpty { pasteboard.writeObjects(items) }
        }
        if isFrontmost() { previousApp?.activate(options: [.activateIgnoringOtherApps]) }
    }

    func isFrontmost() -> Bool {
        NSWorkspace.shared.frontmostApplication?.processIdentifier == app.processIdentifier
    }

    func key(_ code: CGKeyCode, _ flags: CGEventFlags = []) throws {
        guard isFrontmost() else { throw SearchFailure(message: "News lost focus during the search.") }
        for down in [true, false] {
            let event = CGEvent(keyboardEventSource: nil, virtualKey: code, keyDown: down)
            event?.flags = flags
            event?.post(tap: .cghidEventTap)
        }
    }

    func window() -> AXUIElement? {
        axElement(attribute(ui, "AXFocusedWindow")) ??
            (attribute(ui, "AXWindows") as? [AXUIElement])?.first
    }

    func isSearchField(_ element: AXUIElement) -> Bool {
        let role = text(element, ["AXRole"])
        return role == "AXSearchField" || text(element, ["AXSubrole"]) == "AXSearchField" ||
            (role == "AXTextField" && text(element, ["AXDescription", "AXTitle", "AXPlaceholderValue", "AXIdentifier"])
                .localizedCaseInsensitiveContains("search"))
    }

    func searchField() -> AXUIElement? {
        if let focused = axElement(attribute(ui, "AXFocusedUIElement")), isSearchField(focused) {
            return focused
        }
        guard let window = window() else { return nil }
        return elements(window, limit: 450).first(where: isSearchField)
    }

    func sidebarSearch() -> AXUIElement? {
        guard let window = window() else { return nil }
        return elements(window, limit: 450).first { item in
            let role = text(item, ["AXRole"])
            let names = ["AXTitle", "AXDescription", "AXValue"].map {
                text(item, [$0]).trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
            }
            return ["AXButton", "AXCell", "AXRow", "AXStaticText", "AXLink"].contains(role) &&
                names.contains("search")
        }
    }

    func focused(_ field: AXUIElement) -> AXUIElement? {
        guard let active = axElement(attribute(ui, "AXFocusedUIElement")) else { return nil }
        if CFEqual(active, field) || isSearchField(active) { return active }
        return nil
    }

    func search(_ query: String) throws {
        app.activate(options: [.activateIgnoringOtherApps])
        guard waitFor(2, { self.isFrontmost() ? true : nil }) != nil else {
            throw SearchFailure(message: "Could not bring News to the front.")
        }
        guard waitFor(2, window) != nil else {
            throw SearchFailure(message: "News has no accessible window. Open a News window and try again.")
        }
        if searchField() == nil {
            guard let control = sidebarSearch(), press(control) else {
                throw SearchFailure(message: "Could not find Search in News. Choose View → Show Sidebar, then click Search at the top of the sidebar once.")
            }
            trace("Opened News sidebar Search.")
        }
        guard let field = waitFor(2.5, searchField) else {
            throw SearchFailure(message: "News opened Search but did not expose its text field.")
        }
        AXUIElementSetAttributeValue(field, "AXFocused" as CFString, kCFBooleanTrue)
        var active = waitFor(0.45) { self.focused(field) }
        if active == nil, click(field) { active = waitFor(1) { self.focused(field) } }
        guard let active else {
            throw SearchFailure(message: "News’s search field did not get keyboard focus. Click the Search text field in News and retry.")
        }
        trace("Verified focus on News search field.")
        _ = originalClipboard
        pasteboard.clearContents()
        pasteboard.setString(query, forType: .string)
        lastClipboardWrite = pasteboard.changeCount
        try key(0, .maskCommand)
        Thread.sleep(forTimeInterval: 0.08)
        guard focused(active) != nil else {
            throw SearchFailure(message: "News moved focus away from the search field.")
        }
        try key(9, .maskCommand)
        guard waitFor(1.2, {
            self.focused(active).flatMap { element in
                text(element, ["AXValue"]).trimmingCharacters(in: .whitespacesAndNewlines) == query ? true : nil
            }
        }) != nil else {
            throw SearchFailure(message: "The headline did not reach the News search field.")
        }
        trace("Confirmed headline in the search field. Waiting for live results.")
    }

    func press(_ element: AXUIElement) -> Bool {
        guard isFrontmost() else { return false }
        if AXUIElementPerformAction(element, "AXPress" as CFString) == .success { return true }
        return click(element)
    }

    func click(_ element: AXUIElement, secondary: Bool = false) -> Bool {
        guard isFrontmost() else { return false }
        guard let pos = attribute(element, "AXPosition"), CFGetTypeID(pos) == AXValueGetTypeID(),
              let size = attribute(element, "AXSize"), CFGetTypeID(size) == AXValueGetTypeID() else { return false }
        var point = CGPoint.zero
        var bounds = CGSize.zero
        guard AXValueGetValue(unsafeBitCast(pos, to: AXValue.self), .cgPoint, &point),
              AXValueGetValue(unsafeBitCast(size, to: AXValue.self), .cgSize, &bounds),
              bounds.width > 0, bounds.height > 0 else { return false }
        point.x += bounds.width / 2
        point.y += bounds.height / 2
        let events: [CGEventType] = secondary ? [.rightMouseDown, .rightMouseUp] : [.leftMouseDown, .leftMouseUp]
        for eventType in events {
            CGEvent(mouseEventSource: nil, mouseType: eventType, mouseCursorPosition: point,
                    mouseButton: secondary ? .right : .left)?.post(tap: .cghidEventTap)
        }
        return true
    }

    func resultLink(_ element: AXUIElement) -> String? {
        for item in elements(element, limit: 12) {
            for key in ["AXURL", "AXValue"] {
                let value = attribute(item, key)
                let url = (value as? URL)?.absoluteString ?? (value as? String)
                if let link = appleLink(url) { return link }
            }
        }
        return nil
    }

    func contextMenus(for result: AXUIElement) -> [AXUIElement] {
        var roots = [result, ui]
        if let window = window() { roots.append(window) }
        var active = axElement(attribute(ui, "AXFocusedUIElement"))
        for _ in 0..<5 {
            guard let item = active else { break }
            if text(item, ["AXRole"]) == "AXMenu" { roots.append(item); break }
            active = axElement(attribute(item, "AXParent"))
        }
        var menus = [AXUIElement]()
        for root in roots {
            if text(root, ["AXRole"]) == "AXMenu" { menus.append(root) }
            if let shown = axElement(attribute(root, "AXShownMenuUIElement")) { menus.append(shown) }
            menus.append(contentsOf: children(root).filter { text($0, ["AXRole"]) == "AXMenu" })
        }
        return menus
    }

    func copyMenuItem(in root: AXUIElement, limit: Int) -> AXUIElement? {
        elements(root, limit: limit).first {
            text($0, ["AXRole"]) == "AXMenuItem" &&
                ["copy link", "copy story link"].contains(text($0, ["AXTitle"]).lowercased())
        }
    }

    func copiedLink(after previousCount: Int, seconds: TimeInterval = 1.4) -> String? {
        waitFor(seconds) {
            guard self.pasteboard.changeCount != previousCount else { return nil }
            self.lastClipboardWrite = self.pasteboard.changeCount
            return appleLink(self.pasteboard.string(forType: .string))
        }
    }

    func copyFromResult(_ result: AXUIElement) throws -> String? {
        guard click(result, secondary: true) else {
            trace("The result has no accessible position for opening its shortcut menu.")
            return nil
        }
        let command = waitFor(1.0) {
            self.contextMenus(for: result).lazy.compactMap { self.copyMenuItem(in: $0, limit: 55) }.first
        }
        guard let command, (attribute(command, "AXEnabled") as? Bool) != false else {
            if !contextMenus(for: result).isEmpty { try key(53) }
            trace("The result’s shortcut menu did not expose an enabled Copy Link item.")
            return nil
        }
        trace("Found Copy Link in the search result’s shortcut menu.")
        let before = pasteboard.changeCount
        if AXUIElementPerformAction(command, "AXPress" as CFString) != .success && !click(command) {
            trace("Could not invoke Copy Link on the search result.")
            return nil
        }
        let link = copiedLink(after: before)
        trace(link == nil ? "The search result did not copy an Apple News article URL." : "Copied an Apple News link from the search result.")
        return link
    }

    func ranked(_ title: String) -> [(element: AXUIElement, name: String, score: Int)] {
        guard let window = window() else { return [] }
        let wanted = words(title)
        let clickable: Set<String> = ["AXLink", "AXButton", "AXRow", "AXCell", "AXStaticText"]
        return elements(window).compactMap { element -> (AXUIElement, String, Int)? in
            let role = text(element, ["AXRole"])
            let name = label(element)
            guard clickable.contains(role), name.count >= 12, name.count <= 240 else { return nil }
            let shared = words(name).intersection(wanted).count
            guard shared >= 2 || (wanted.count == 1 && shared == 1) else { return nil }
            let bonus = role == "AXLink" || role == "AXButton" ? 4 : 0
            return (element, name, shared * 3 + bonus)
        }.sorted { $0.2 > $1.2 }
    }

    func copyLinkItem() -> AXUIElement? {
        guard let bar = axElement(attribute(ui, "AXMenuBar")) else { return nil }
        return copyMenuItem(in: bar, limit: 550)
    }

    func copyLink() throws -> String? {
        let before = pasteboard.changeCount
        if copyLinkItem() != nil {
            guard let ready = waitFor(1.5, {
                self.copyLinkItem().flatMap { (attribute($0, "AXEnabled") as? Bool) == true ? $0 : nil }
            }) else {
                trace("Copy Link is disabled after opening the candidate.")
                return nil
            }
            if AXUIElementPerformAction(ready, "AXPress" as CFString) != .success {
                trace("Copy Link is enabled. Trying News’s documented Copy Link shortcut.")
                try key(8, [.maskAlternate, .maskCommand])
            }
        } else {
            trace("Copy Link menu is unavailable to Accessibility. Trying News’s documented Copy Link shortcut.")
            try key(8, [.maskAlternate, .maskCommand])
        }
        let link = copiedLink(after: before, seconds: 2)
        trace(link == nil ? "Copy Link produced no Apple News article URL." : "Copied an Apple News candidate link.")
        return link
    }

    func links(_ title: String) throws -> [String] {
        var links = [String]()
        var tried = Set<String>()
        let short = title.split(separator: " ").prefix(7).joined(separator: " ")
        let queries = short == title ? [title] : [title, short]
        let deadline = ProcessInfo.processInfo.systemUptime + 14
        for query in queries {
            for _ in 0..<2 {
                if ProcessInfo.processInfo.systemUptime >= deadline { return links }
                try search(query)
                Thread.sleep(forTimeInterval: 1.1)
                guard let result = waitFor(1.7, {
                    self.ranked(title).first { !tried.contains($0.name) }
                }) else {
                    trace("No new matching result was exposed by News.")
                    break
                }
                tried.insert(result.name)
                trace("Trying a candidate from the search results (score \(result.score)).")
                if let link = resultLink(result.element) {
                    trace("Found an Apple News URL on the search result.")
                    if !links.contains(link) { links.append(link) }
                    continue
                }
                if let link = try copyFromResult(result.element) {
                    if !links.contains(link) { links.append(link) }
                    continue
                }
                trace("Trying to open the story to copy its link.")
                guard press(result.element) else {
                    trace("The candidate could not be opened.")
                    continue
                }
                Thread.sleep(forTimeInterval: 0.9)
                if let link = try copyLink(), !links.contains(link) { links.append(link) }
            }
        }
        trace("Search collected \(links.count) candidate link(s).")
        return links
    }
}

do {
    let input = try JSONDecoder().decode(Input.self, from: FileHandle.standardInput.readDataToEndOfFile())
    let search = try NewsSearch()
    let output: Output
    do {
        defer { search.restore() }
        output = Output(links: try search.links(input.title))
    }
    let encoded = try JSONEncoder().encode(output)
    FileHandle.standardOutput.write(encoded)
} catch {
    FileHandle.standardError.write(Data((error.localizedDescription + "\n").utf8))
    exit(1)
}
