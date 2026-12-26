// A floating WKWebView panel over the Herdr window, with a small bridge shaped like agterm's
// page bridge: `window.agterm.request('session.overlay.submit' | 'session.overlay.close', …)`.
// Built and launched by ../herdr-html; macOS only. The panel follows the Herdr window on screen.
import AppKit
import WebKit
import CoreGraphics
import Foundation

struct Options {
    var html = ""
    var javascript = false
    var width: CGFloat?
    var height: CGFloat?
    var sizePercent: CGFloat = 95
    var resultPath = ""
    var readyPath = ""
    var pidPath = ""
    var themeCSSPath = ""
    var background = "#1e1e2e"
    var title = ""
    var hostApp = "Herdr"
}

func parseOptions() -> Options {
    var o = Options()
    let args = Array(CommandLine.arguments.dropFirst())
    var i = 0
    func next() -> String {
        i += 1
        guard i < args.count else { return "" }
        return args[i]
    }
    while i < args.count {
        let arg = args[i]
        switch arg {
        case "--html": o.html = next()
        case "--js": o.javascript = true
        case "--width": if let v = Double(next()) { o.width = CGFloat(v) }
        case "--height": if let v = Double(next()) { o.height = CGFloat(v) }
        case "--size-percent": if let v = Double(next()) { o.sizePercent = CGFloat(v) }
        case "--result": o.resultPath = next()
        case "--ready": o.readyPath = next()
        case "--pid": o.pidPath = next()
        case "--theme-css": o.themeCSSPath = next()
        case "--background": o.background = next()
        case "--title": o.title = next()
        case "--host": o.hostApp = next()
        default: break
        }
        i += 1
    }
    return o
}

func atomicWrite(_ text: String, to path: String) {
    guard !path.isEmpty else { return }
    let url = URL(fileURLWithPath: path)
    try? FileManager.default.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
    let tmp = url.appendingPathExtension("tmp-\(ProcessInfo.processInfo.processIdentifier)")
    do {
        try text.write(to: tmp, atomically: true, encoding: .utf8)
        if FileManager.default.fileExists(atPath: url.path) {
            try FileManager.default.removeItem(at: url)
        }
        try FileManager.default.moveItem(at: tmp, to: url)
    } catch {
        try? text.write(to: url, atomically: true, encoding: .utf8)
    }
}

func jsonLiteral(_ value: Any) -> String {
    if let data = try? JSONSerialization.data(withJSONObject: [value], options: []),
       let text = String(data: data, encoding: .utf8), text.count >= 2 {
        return String(text.dropFirst().dropLast())
    }
    return "null"
}

extension NSColor {
    convenience init?(herdrHex value: String) {
        var hex = value.trimmingCharacters(in: .whitespacesAndNewlines)
        if hex.hasPrefix("#") { hex.removeFirst() }
        guard hex.count == 6 || hex.count == 8, let n = UInt64(hex, radix: 16), hex.count == 6 || hex.count == 8 else {
            return nil
        }
        let r, g, b, a: CGFloat
        if hex.count == 6 {
            r = CGFloat((n >> 16) & 0xff) / 255
            g = CGFloat((n >> 8) & 0xff) / 255
            b = CGFloat(n & 0xff) / 255
            a = 1
        } else {
            r = CGFloat((n >> 24) & 0xff) / 255
            g = CGFloat((n >> 16) & 0xff) / 255
            b = CGFloat((n >> 8) & 0xff) / 255
            a = CGFloat(n & 0xff) / 255
        }
        self.init(srgbRed: r, green: g, blue: b, alpha: a)
    }
}

final class OverlayPanel: NSPanel {
    override var canBecomeKey: Bool { true }
    override var canBecomeMain: Bool { true }
}

final class BridgeHandler: NSObject, WKScriptMessageHandlerWithReply {
    weak var controller: OverlayController?
    func userContentController(_ userContentController: WKUserContentController,
                               didReceive message: WKScriptMessage,
                               replyHandler: @escaping (Any?, String?) -> Void) {
        guard let controller = controller else {
            replyHandler(nil, "page closed")
            return
        }
        controller.handleBridge(message.body, reply: replyHandler)
    }
}

final class OverlayController: NSObject, NSApplicationDelegate, WKNavigationDelegate, WKUIDelegate, NSWindowDelegate {
    let options: Options
    var panel: OverlayPanel!
    var webView: WKWebView!
    let bridge = BridgeHandler()
    var outcomeWritten = false
    var readyWritten = false
    var closing = false
    var explicitWidth: CGFloat?
    var explicitHeight: CGFloat?
    var sizePercent: CGFloat
    var timer: Timer?
    var keyMonitor: Any?

    init(options: Options) {
        self.options = options
        self.explicitWidth = options.width
        self.explicitHeight = options.height
        self.sizePercent = max(1, min(100, options.sizePercent))
        super.init()
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.setActivationPolicy(.accessory)
        if !options.pidPath.isEmpty {
            atomicWrite(String(ProcessInfo.processInfo.processIdentifier), to: options.pidPath)
        }
        buildWindow()
        loadPage()
        keyMonitor = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { [weak self] event in
            if event.modifierFlags.contains(.command),
               event.charactersIgnoringModifiers?.lowercased() == "w" {
                self?.finish(outcome: "dismissed", value: "")
                return nil
            }
            return event
        }
        let t = Timer(timeInterval: 0.2, repeats: true) { [weak self] _ in self?.syncWindow() }
        RunLoop.main.add(t, forMode: .common)
        timer = t
        NSApp.activate(ignoringOtherApps: true)
        panel.makeKeyAndOrderFront(nil)
        syncWindow()
    }

    func applicationWillTerminate(_ notification: Notification) {
        if !outcomeWritten {
            outcomeWritten = true
            writeOutcome("dismissed", value: "")
        }
        if let monitor = keyMonitor {
            NSEvent.removeMonitor(monitor)
            keyMonitor = nil
        }
        timer?.invalidate()
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { false }

    func buildWindow() {
        let initial = desiredFrame(in: targetBounds())
        panel = OverlayPanel(contentRect: initial, styleMask: [.borderless], backing: .buffered, defer: false)
        panel.isOpaque = false
        panel.backgroundColor = .clear
        panel.hasShadow = true
        panel.level = .floating
        panel.hidesOnDeactivate = false
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
        panel.isReleasedWhenClosed = false
        panel.delegate = self
        if !options.title.isEmpty { panel.title = options.title }
        let root = NSView(frame: CGRect(origin: .zero, size: initial.size))
        root.wantsLayer = true
        root.layer?.backgroundColor = (NSColor(herdrHex: options.background) ?? NSColor(calibratedWhite: 0.12, alpha: 1)).cgColor
        root.layer?.cornerRadius = 11
        root.layer?.masksToBounds = true
        panel.contentView = root

        let config = WKWebViewConfiguration()
        config.defaultWebpagePreferences.allowsContentJavaScript = options.javascript
        let controller = config.userContentController

        var themeCSS = ""
        if !options.themeCSSPath.isEmpty {
            themeCSS = (try? String(contentsOfFile: options.themeCSSPath, encoding: .utf8)) ?? ""
        }
        let themeScript = """
        (() => {
          const css = \(jsonLiteral(themeCSS));
          const add = () => {
            const style = document.createElement('style');
            style.id = 'herdr-theme';
            style.textContent = css;
            const root = document.documentElement || document.head || document;
            root.prepend(style);
          };
          if (document.documentElement) add(); else document.addEventListener('readystatechange', add, {once: true});
        })();
        """
        controller.addUserScript(WKUserScript(source: themeScript, injectionTime: .atDocumentStart,
                                              forMainFrameOnly: true))

        let helperScript = """
        (() => {
          const handler = window.webkit.messageHandlers.agterm;
          const request = (cmd, {target, args} = {}) => {
            const body = {cmd};
            if (target !== undefined) body.target = target;
            if (args !== undefined) body.args = args;
            return handler.postMessage(body);
          };
          Object.defineProperty(window, 'agterm', {value: Object.freeze({request}), enumerable: false});
          window.addEventListener('keydown', (event) => {
            if (event.key === 'Escape' && !event.defaultPrevented) {
              event.preventDefault();
              request('session.overlay.close', {});
            }
          }, false);
        })();
        """
        bridge.controller = self
        controller.addScriptMessageHandler(bridge, contentWorld: .page, name: "agterm")
        controller.addUserScript(WKUserScript(source: helperScript,
                                              injectionTime: .atDocumentStart, forMainFrameOnly: true))

        webView = WKWebView(frame: root.bounds, configuration: config)
        webView.autoresizingMask = [.width, .height]
        webView.navigationDelegate = self
        webView.uiDelegate = self
        root.addSubview(webView)
    }

    func loadPage() {
        let url = URL(fileURLWithPath: options.html)
        webView.loadFileURL(url, allowingReadAccessTo: url.deletingLastPathComponent())
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        if !readyWritten {
            readyWritten = true
            atomicWrite("ok", to: options.readyPath)
        }
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        loadFailed(error)
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        loadFailed(error)
    }

    func loadFailed(_ error: Error) {
        if !readyWritten {
            readyWritten = true
            atomicWrite("error: \(error.localizedDescription)", to: options.readyPath)
        }
        finish(outcome: "dismissed", value: "")
    }

    func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        if navigationAction.navigationType == .linkActivated, let url = navigationAction.request.url {
            if url.scheme == "http" || url.scheme == "https" {
                NSWorkspace.shared.open(url)
            }
            decisionHandler(.cancel)
            return
        }
        decisionHandler(.allow)
    }

    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
                 for navigationAction: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        if let url = navigationAction.request.url, url.scheme == "http" || url.scheme == "https" {
            NSWorkspace.shared.open(url)
        }
        return nil
    }

    func writeOutcome(_ outcome: String, value: Any) {
        var payload: Any = value
        if !JSONSerialization.isValidJSONObject(["v": value]) { payload = String(describing: value) }
        let obj: [String: Any] = ["outcome": outcome, "value": payload]
        if let data = try? JSONSerialization.data(withJSONObject: obj, options: []),
           let text = String(data: data, encoding: .utf8) {
            atomicWrite(text, to: options.resultPath)
        }
    }

    func finish(outcome: String, value: Any) {
        if !outcomeWritten {
            outcomeWritten = true
            writeOutcome(outcome, value: value)
        }
        if closing { return }
        closing = true
        DispatchQueue.main.async { [weak self] in
            if let self = self {
                if let host = NSWorkspace.shared.runningApplications.first(where: {
                    ($0.localizedName ?? "").lowercased().contains(self.options.hostApp.lowercased())
                }) {
                    host.activate(options: [.activateIgnoringOtherApps])
                }
                self.panel?.orderOut(nil)
                self.timer?.invalidate()
            }
            NSApp.terminate(nil)
        }
    }

    func handleBridge(_ body: Any, reply: @escaping (Any?, String?) -> Void) {
        guard let dict = body as? [String: Any], let cmd = dict["cmd"] as? String else {
            reply(nil, "invalid request")
            return
        }
        let args = dict["args"] as? [String: Any] ?? [:]
        switch cmd {
        case "session.overlay.submit":
            finish(outcome: "submitted", value: args["value"] ?? "")
            reply([String: Any](), nil)
        case "session.overlay.close":
            finish(outcome: "dismissed", value: "")
            reply([String: Any](), nil)
        case "session.overlay.resize":
            if let w = args["width"] as? Double { explicitWidth = CGFloat(w) }
            if let h = args["height"] as? Double { explicitHeight = CGFloat(h) }
            if let p = args["sizePercent"] as? Double { sizePercent = max(1, min(100, CGFloat(p))) }
            if let p = args["size_percent"] as? Double { sizePercent = max(1, min(100, CGFloat(p))) }
            syncWindow()
            reply([String: Any](), nil)
        case "notify":
            reply([String: Any](), nil)
        default:
            reply(nil, "command not available: \(cmd)")
        }
    }

    func windowWillClose(_ notification: Notification) {
        finish(outcome: "dismissed", value: "")
    }

    func targetBounds() -> CGRect {
        if let cg = herdrWindowBounds() {
            return appKitRect(fromCG: cg)
        }
        if let screen = NSScreen.main {
            return screen.visibleFrame
        }
        return CGRect(x: 100, y: 100, width: 1100, height: 800)
    }

    func herdrWindowBounds() -> CGRect? {
        let list = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID)
            as? [[String: Any]] ?? []
        let wanted = options.hostApp.lowercased()
        let ownPid = ProcessInfo.processInfo.processIdentifier
        var best: (CGRect, Int)?
        for w in list {
            if let pid = w[kCGWindowOwnerPID as String] as? Int32, pid == ownPid { continue }
            guard let owner = w[kCGWindowOwnerName as String] as? String,
                  owner.lowercased().contains(wanted) else { continue }
            let layer = w[kCGWindowLayer as String] as? Int ?? 0
            guard layer == 0 else { continue }
            guard let dict = w[kCGWindowBounds as String] as? [String: Any],
                  let x = dict["X"] as? CGFloat, let y = dict["Y"] as? CGFloat,
                  let width = dict["Width"] as? CGFloat, let height = dict["Height"] as? CGFloat,
                  width > 200, height > 150 else { continue }
            let area = Int(width * height)
            if best == nil || area > best!.1 { best = (CGRect(x: x, y: y, width: width, height: height), area) }
        }
        return best?.0
    }

    func appKitRect(fromCG r: CGRect) -> CGRect {
        let primaryHeight = NSScreen.screens.first?.frame.height ?? NSScreen.main?.frame.height ?? 0
        return CGRect(x: r.origin.x, y: primaryHeight - r.origin.y - r.height, width: r.width, height: r.height)
    }

    func desiredFrame(in host: CGRect) -> CGRect {
        let centered: (CGFloat, CGFloat) -> CGRect = { w, h in
            let fw = max(240, min(w, host.width * 0.96))
            let fh = max(160, min(h, host.height * 0.96))
            return CGRect(x: host.midX - fw / 2, y: host.midY - fh / 2, width: fw, height: fh)
        }
        if let w = explicitWidth, let h = explicitHeight { return centered(w, h) }
        let pct = sizePercent / 100
        if let w = explicitWidth { return centered(w, host.height * pct) }
        if let h = explicitHeight { return centered(host.width * pct, h) }
        return centered(host.width * pct, host.height * pct)
    }

    func intersectsAnyScreen(_ rect: CGRect) -> Bool {
        for screen in NSScreen.screens {
            let inter = rect.intersection(screen.frame)
            if !inter.isNull && inter.width > 40 && inter.height > 40 { return true }
        }
        return false
    }

    func syncWindow() {
        if closing || panel == nil { return }
        // AeroSpace and Spaces park windows of hidden workspaces fully off-screen. Show the
        // panel only while the Herdr window itself is on a screen; never key off which app is frontmost,
        // because the helper's own activation would hide the page right after it opens.
        guard let cg = herdrWindowBounds() else {
            if panel.isVisible { panel.orderOut(nil) }
            return
        }
        let host = appKitRect(fromCG: cg)
        guard intersectsAnyScreen(host) else {
            if panel.isVisible { panel.orderOut(nil) }
            return
        }
        let want = desiredFrame(in: host)
        if abs(panel.frame.origin.x - want.origin.x) > 0.5
            || abs(panel.frame.origin.y - want.origin.y) > 0.5
            || abs(panel.frame.width - want.width) > 0.5
            || abs(panel.frame.height - want.height) > 0.5 {
            panel.setFrame(want, display: true)
        }
        // AeroSpace can move a panel of an inactive accessory app off-screen; order it front on
        // every tick while the Herdr window is on screen, not only when isVisible was false.
        panel.orderFrontRegardless()
        if NSApp.isActive && !panel.isKeyWindow { panel.makeKey() }
    }
}

let options = parseOptions()
if options.html.isEmpty {
    FileHandle.standardError.write(Data("HtmlOverlay: --html is required\n".utf8))
    exit(2)
}
let app = NSApplication.shared
let controller = OverlayController(options: options)
app.delegate = controller
app.run()
