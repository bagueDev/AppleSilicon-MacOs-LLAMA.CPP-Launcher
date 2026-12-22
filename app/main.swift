// Mac-Fenster für den bagueDev Community Launcher.
// Startet den Launcher (eine Python-Datei) als Unterprozess, zeigt seine Oberfläche in einer
// WebView und sorgt dafür, dass beim Schließen wirklich alles beendet wird.
import AppKit
import WebKit

let fm = FileManager.default
let resources = Bundle.main.resourceURL!
// BAGUEDEV_DATA_DIR lässt sich zum Testen von außen setzen
let dataDir = ProcessInfo.processInfo.environment["BAGUEDEV_DATA_DIR"].map { URL(fileURLWithPath: $0) }
    ?? fm.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
        .appendingPathComponent("bagueDev Launcher")
let logURL = dataDir.appendingPathComponent("launcher.log")

/// Freien Port wählen: 9999, falls frei (gleiche Adresse = gemerkte Einstellungen), sonst irgendeinen.
func freePort() -> UInt16 {
    for wanted: UInt16 in [9999, 0] {
        let fd = socket(AF_INET, SOCK_STREAM, 0)
        defer { close(fd) }
        var yes: Int32 = 1
        setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &yes, socklen_t(MemoryLayout<Int32>.size))
        var addr = sockaddr_in()
        addr.sin_family = sa_family_t(AF_INET)
        addr.sin_port = wanted.bigEndian
        addr.sin_addr.s_addr = inet_addr("127.0.0.1")
        var len = socklen_t(MemoryLayout<sockaddr_in>.size)
        let ok = withUnsafeMutablePointer(to: &addr) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { p in
                bind(fd, p, len) == 0 && getsockname(fd, p, &len) == 0
            }
        }
        if ok { return UInt16(bigEndian: addr.sin_port) }
    }
    return 9999
}

struct Busy: Decodable { let server: Bool; let model: String; let rpc: Bool }

final class AppDelegate: NSObject, NSApplicationDelegate, NSWindowDelegate, WKNavigationDelegate,
                         WKUIDelegate, WKScriptMessageHandler, WKDownloadDelegate {
    let port = freePort()
    var base: URL { URL(string: "http://localhost:\(port)/")! }
    var window: NSWindow!
    var web: WKWebView!
    let launcher = Process()
    var activity: NSObjectProtocol?
    var quitting = false

    func applicationDidFinishLaunching(_ note: Notification) {
        buildMenu()
        let config = WKWebViewConfiguration()
        config.userContentController.add(self, name: "pickFolder")
        web = WKWebView(frame: .zero, configuration: config)
        web.navigationDelegate = self
        web.uiDelegate = self
        web.underPageBackgroundColor = NSColor(red: 0.04, green: 0.04, blue: 0.06, alpha: 1)

        let screen = NSScreen.main?.visibleFrame.size ?? NSSize(width: 1280, height: 900)
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: min(1280, screen.width), height: min(900, screen.height - 30)),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable],
                          backing: .buffered, defer: false)
        let version = Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String ?? ""
        window.title = version.isEmpty ? "bagueDev Community Launcher" : "bagueDev Community Launcher \(version)"
        window.appearance = NSAppearance(named: .darkAqua)
        window.contentView = web
        window.minSize = NSSize(width: min(1150, screen.width), height: 600)   // Chat mit Seitenleiste
        window.delegate = self
        window.center()
        window.setFrameAutosaveName("main")
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)

        startLauncher()
        waitForLauncher(tries: 200)
        Timer.scheduledTimer(withTimeInterval: 5, repeats: true) { [weak self] _ in self?.updateSleepLock() }
    }

    // MARK: Launcher-Prozess

    func startLauncher() {
        try? fm.createDirectory(at: dataDir, withIntermediateDirectories: true)
        fm.createFile(atPath: logURL.path, contents: nil)
        launcher.executableURL = resources.appendingPathComponent("python/bin/python3")
        // -B: keine .pyc ins App-Bündel schreiben (würde die Signatur brechen)
        launcher.arguments = ["-B", "-s", "-u", resources.appendingPathComponent("launcher/bagueDEV_Launcher.py").path]
        var env = ProcessInfo.processInfo.environment
        env["BAGUEDEV_APP"] = "1"
        env["BAGUEDEV_DATA_DIR"] = dataDir.path
        env["BAGUEDEV_PORT"] = String(port)
        env["BAGUEDEV_PARENT_PID"] = String(ProcessInfo.processInfo.processIdentifier)
        env["BAGUEDEV_BUNDLED_LLAMA"] = resources.appendingPathComponent("llama/llama-server").path
        env["PYTHONUTF8"] = "1"
        launcher.environment = env
        if let log = try? FileHandle(forWritingTo: logURL) {
            launcher.standardOutput = log
            launcher.standardError = log
        }
        launcher.terminationHandler = { [weak self] _ in
            DispatchQueue.main.async {
                guard let self = self, !self.quitting else { return }
                self.fail("Der Launcher wurde unerwartet beendet.")
            }
        }
        do { try launcher.run() } catch { fail("Der Launcher konnte nicht gestartet werden: \(error.localizedDescription)") }
    }

    func waitForLauncher(tries: Int) {
        URLSession.shared.dataTask(with: base.appendingPathComponent("api/app/busy")) { _, response, _ in
            DispatchQueue.main.async {
                if (response as? HTTPURLResponse)?.statusCode == 200 {
                    self.web.load(URLRequest(url: self.base))
                } else if tries > 0 {
                    DispatchQueue.main.asyncAfter(deadline: .now() + 0.3) { self.waitForLauncher(tries: tries - 1) }
                } else {
                    self.fail("Der Launcher antwortet nicht.")
                }
            }
        }.resume()
    }

    func fail(_ text: String) {
        let alert = NSAlert()
        alert.messageText = text
        alert.informativeText = "Einzelheiten stehen in:\n\(logURL.path)"
        alert.addButton(withTitle: "Beenden")
        alert.runModal()
        quitting = true
        stopLauncher()
        exit(1)
    }

    func fetchBusy(_ done: @escaping (Busy?) -> Void) {
        var request = URLRequest(url: base.appendingPathComponent("api/app/busy"))
        request.timeoutInterval = 3
        URLSession.shared.dataTask(with: request) { data, _, _ in
            let busy = data.flatMap { try? JSONDecoder().decode(Busy.self, from: $0) }
            DispatchQueue.main.async { done(busy) }
        }.resume()
    }

    // MARK: Ruhezustand verhindern, solange Modell oder RPC-Helfer laufen

    func updateSleepLock() {
        fetchBusy { busy in
            guard let busy = busy else { return }
            if busy.server || busy.rpc {
                if self.activity == nil {
                    self.activity = ProcessInfo.processInfo.beginActivity(
                        options: [.userInitiated, .idleSystemSleepDisabled],
                        reason: "llama.cpp aktiv")
                }
            } else if let activity = self.activity {
                ProcessInfo.processInfo.endActivity(activity)
                self.activity = nil
            }
        }
    }

    // MARK: Beenden

    func windowShouldClose(_ sender: NSWindow) -> Bool {
        NSApp.terminate(nil)
        return false
    }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        if quitting || !launcher.isRunning { return .terminateNow }
        quitting = true
        fetchBusy { busy in
            var what: [String] = []
            if let busy = busy {
                if busy.server { what.append("Das Modell \(busy.model.isEmpty ? "" : "„\(busy.model)“ ")wird gestoppt.") }
                if busy.rpc { what.append("Der RPC-Helfer wird gestoppt, ein Hauptrechner verliert die Verbindung.") }
            } else {
                what.append("Der Launcher antwortet gerade nicht. Laufende Modelle werden gestoppt.")
            }
            if !what.isEmpty {
                let alert = NSAlert()
                alert.messageText = "Launcher beenden?"
                alert.informativeText = what.joined(separator: "\n")
                alert.addButton(withTitle: "Beenden")
                alert.addButton(withTitle: "Abbrechen")
                if alert.runModal() != .alertFirstButtonReturn {
                    self.quitting = false
                    NSApp.reply(toApplicationShouldTerminate: false)
                    return
                }
            }
            self.window.orderOut(nil)
            DispatchQueue.global().async {
                self.stopLauncher()
                DispatchQueue.main.async { NSApp.reply(toApplicationShouldTerminate: true) }
            }
        }
        return .terminateLater
    }

    /// SIGTERM: der Launcher stoppt llama-server und RPC-Helfer selbst. Hängt er, hart beenden.
    func stopLauncher() {
        guard launcher.isRunning else { return }
        launcher.terminate()
        for _ in 0..<150 where launcher.isRunning { usleep(100_000) }
        if launcher.isRunning {
            let pkill = Process()
            pkill.executableURL = URL(fileURLWithPath: "/usr/bin/pkill")
            pkill.arguments = ["-KILL", "-P", String(launcher.processIdentifier)]
            try? pkill.run()
            pkill.waitUntilExit()
            kill(launcher.processIdentifier, SIGKILL)
        }
    }

    // MARK: Ordner-Dialog, Links, Meldungen, Export

    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
        guard message.name == "pickFolder", message.frameInfo.request.url?.host == "localhost" else { return }
        let panel = NSOpenPanel()
        panel.canChooseDirectories = true
        panel.canChooseFiles = false
        panel.prompt = "Ordner übernehmen"
        panel.beginSheetModal(for: window) { result in
            guard result == .OK, let path = panel.url?.path,
                  let json = try? JSONSerialization.data(withJSONObject: [path]),
                  let array = String(data: json, encoding: .utf8) else { return }
            self.web.evaluateJavaScript("nativeFolderPicked(\(array)[0])")
        }
    }

    func isOwnPage(_ url: URL) -> Bool { url.host == "localhost" && url.port == Int(port) }

    // window.open und target="_blank": eigene Seiten (Chat) hier, alles andere im Browser
    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
                 for action: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        if let url = action.request.url {
            if isOwnPage(url) { webView.load(action.request) } else { NSWorkspace.shared.open(url) }
        }
        return nil
    }

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        if action.shouldPerformDownload { return decisionHandler(.download) }
        if let url = action.request.url, ["http", "https"].contains(url.scheme ?? ""), !isOwnPage(url) {
            NSWorkspace.shared.open(url)
            return decisionHandler(.cancel)
        }
        decisionHandler(.allow)
    }

    func webView(_ webView: WKWebView, navigationAction: WKNavigationAction, didBecome download: WKDownload) {
        download.delegate = self
    }

    func download(_ download: WKDownload, decideDestinationUsing response: URLResponse,
                  suggestedFilename: String, completionHandler: @escaping (URL?) -> Void) {
        let panel = NSSavePanel()
        panel.nameFieldStringValue = suggestedFilename
        panel.beginSheetModal(for: window) { result in
            guard result == .OK, let url = panel.url else { return completionHandler(nil) }
            try? fm.removeItem(at: url)   // Überschreiben hat der Dialog schon bestätigt
            completionHandler(url)
        }
    }

    func webView(_ webView: WKWebView, runJavaScriptAlertPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping () -> Void) {
        let alert = NSAlert()
        alert.messageText = message
        alert.beginSheetModal(for: window) { _ in completionHandler() }
    }

    func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (Bool) -> Void) {
        let alert = NSAlert()
        alert.messageText = message
        alert.addButton(withTitle: "OK")
        alert.addButton(withTitle: "Abbrechen")
        alert.beginSheetModal(for: window) { completionHandler($0 == .alertFirstButtonReturn) }
    }

    // MARK: Menü (ohne Bearbeiten-Menü gäbe es kein Cmd+C / Cmd+V)

    func buildMenu() {
        let main = NSMenu()
        func submenu(_ title: String) -> NSMenu {
            let item = NSMenuItem()
            let menu = NSMenu(title: title)
            item.submenu = menu
            main.addItem(item)
            return menu
        }
        let app = submenu("bagueDev Launcher")
        app.addItem(withTitle: "Über bagueDev Launcher", action: #selector(NSApplication.orderFrontStandardAboutPanel(_:)), keyEquivalent: "")
        app.addItem(.separator())
        app.addItem(withTitle: "llama.cpp-Builds-Ordner öffnen", action: #selector(openBuilds), keyEquivalent: "").target = self
        app.addItem(withTitle: "Einstellungen und Log öffnen", action: #selector(openData), keyEquivalent: "").target = self
        app.addItem(.separator())
        app.addItem(withTitle: "bagueDev Launcher beenden", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")

        let edit = submenu("Bearbeiten")
        edit.addItem(withTitle: "Widerrufen", action: Selector(("undo:")), keyEquivalent: "z")
        edit.addItem(withTitle: "Ausschneiden", action: #selector(NSText.cut(_:)), keyEquivalent: "x")
        edit.addItem(withTitle: "Kopieren", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        edit.addItem(withTitle: "Einsetzen", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        edit.addItem(withTitle: "Alles auswählen", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")

        let view = submenu("Darstellung")
        view.addItem(withTitle: "Launcher", action: #selector(goHome), keyEquivalent: "1").target = self
        view.addItem(withTitle: "Neu laden", action: #selector(reload), keyEquivalent: "r").target = self

        let win = submenu("Fenster")
        win.addItem(withTitle: "Im Dock ablegen", action: #selector(NSWindow.performMiniaturize(_:)), keyEquivalent: "m")
        win.addItem(withTitle: "Schließen", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
        NSApp.mainMenu = main
    }

    @objc func openBuilds() { NSWorkspace.shared.open(dataDir.appendingPathComponent("builds")) }
    @objc func openData() { NSWorkspace.shared.open(dataDir) }
    @objc func goHome() { web.load(URLRequest(url: base)) }
    @objc func reload() { web.reload() }
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.setActivationPolicy(.regular)
app.run()
