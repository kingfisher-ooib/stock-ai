import AppKit
import Foundation
import WebKit

private let repository = URL(fileURLWithPath: "/Users/yuki/dev/stock-pj", isDirectory: true)
private let dashboardURL = URL(string: "http://127.0.0.1:8766/")!
private let healthURL = URL(string: "http://127.0.0.1:8766/api/health")!
// This is a read-only, fail-closed diagnostic input.  It cannot enable market
// observation: the Python side rejects any preflight with an authorized run.
private let marketPreflight = "data/results/market-research-preflight-2026-12-02-v2.json"

private struct Health: Decodable {
    let service: String
    let status: String
    let mode: String
    let market_observation: String
    let orders_sent: Int
    let broker_adapter_calls: Int

    var isAfterClosePaperDashboard: Bool {
        service == "stock-pj-after-close-paper"
            && status == "ready"
            && mode == "SYNTHETIC_REHEARSAL"
            && market_observation == "BLOCKED"
            && orders_sent == 0
            && broker_adapter_calls == 0
    }
}

private enum ProbeResult { case ready, closed, occupied }

private enum LaunchFailure: LocalizedError {
    case missingRuntime, portOccupied, serverExited, startupTimedOut
    var errorDescription: String? {
        switch self {
        case .missingRuntime: return "ダッシュボードのPython実行環境または起動スクリプトが見つかりません。"
        case .portOccupied: return "127.0.0.1:8766 は別のサービスが使用しています。相手を停止せず起動を中止しました。"
        case .serverExited: return "ローカルダッシュボードが準備完了前に終了しました。ログを確認してください。"
        case .startupTimedOut: return "ローカルダッシュボードを10秒以内に確認できませんでした。"
        }
    }
}

final class AfterClosePaperAppDelegate: NSObject, NSApplicationDelegate, WKNavigationDelegate {
    private var window: NSWindow!
    private var statusLabel: NSTextField!
    private var ownedProcess: Process?
    private var logHandle: FileHandle?

    func applicationDidFinishLaunching(_ notification: Notification) {
        installApplicationMenu()
        createStartingWindow()
        NSApp.activate(ignoringOtherApps: true)
        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            do { try self?.prepareServer(); DispatchQueue.main.async { self?.showDashboard() } }
            catch { DispatchQueue.main.async { self?.showFailure(error) } }
        }
    }
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }
    func applicationWillTerminate(_ notification: Notification) {
        if let process = ownedProcess, process.isRunning { process.terminate() }
        try? logHandle?.close()
    }
    private func installApplicationMenu() {
        let mainMenu = NSMenu()
        let appMenuItem = NSMenuItem()
        mainMenu.addItem(appMenuItem)
        let appMenu = NSMenu()
        let quit = NSMenuItem(title: "After-close Paper Ledger を終了", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        quit.keyEquivalentModifierMask = [.command]
        appMenu.addItem(quit)
        appMenuItem.submenu = appMenu
        NSApp.mainMenu = mainMenu
    }
    private func createStartingWindow() {
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1040, height: 760),
            styleMask: [.titled, .closable, .miniaturizable, .resizable], backing: .buffered, defer: false)
        window.title = "After-close Paper Ledger（引け後仮想台帳）"; window.collectionBehavior = [.moveToActiveSpace]; window.center()
        statusLabel = NSTextField(labelWithString: "ローカル研究ダッシュボードを安全確認しています…")
        statusLabel.alignment = .center; statusLabel.font = .systemFont(ofSize: 17, weight: .medium)
        statusLabel.frame = NSRect(x: 30, y: 350, width: 980, height: 40)
        let view = NSView(frame: window.contentView?.bounds ?? .zero); view.addSubview(statusLabel)
        window.contentView = view; window.makeKeyAndOrderFront(nil)
    }
    private func probe() -> ProbeResult {
        let semaphore = DispatchSemaphore(value: 0); var result = ProbeResult.closed
        var request = URLRequest(url: healthURL, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 1)
        request.httpMethod = "GET"
        let session = URLSession(configuration: .ephemeral)
        session.dataTask(with: request) { data, response, error in
            defer { semaphore.signal() }
            // A connection error means nothing owns the port, so this app may
            // safely start its own server.  Only an actual nonmatching HTTP
            // service is treated as an occupied port.
            guard error == nil, let http = response as? HTTPURLResponse else { result = .closed; return }
            guard http.statusCode == 200, let data else { result = .occupied; return }
            result = ((try? JSONDecoder().decode(Health.self, from: data))?.isAfterClosePaperDashboard == true) ? .ready : .occupied
        }.resume()
        _ = semaphore.wait(timeout: .now() + 2); session.invalidateAndCancel(); return result
    }
    private func prepareServer() throws {
        switch probe() { case .ready: return; case .occupied: throw LaunchFailure.portOccupied; case .closed: break }
        let python = repository.appendingPathComponent(".venv/bin/python")
        let runner = repository.appendingPathComponent("scripts/run_after_close_paper_web.py")
        guard FileManager.default.isExecutableFile(atPath: python.path), FileManager.default.fileExists(atPath: runner.path) else { throw LaunchFailure.missingRuntime }
        let logDirectory = repository.appendingPathComponent("data/automation", isDirectory: true)
        try FileManager.default.createDirectory(at: logDirectory, withIntermediateDirectories: true)
        let log = logDirectory.appendingPathComponent("after-close-paper-app.log")
        if !FileManager.default.fileExists(atPath: log.path) { FileManager.default.createFile(atPath: log.path, contents: nil, attributes: [.posixPermissions: 0o600]) }
        let handle = try FileHandle(forWritingTo: log); try handle.seekToEnd(); logHandle = handle
        let process = Process(); process.executableURL = python
        process.arguments = [
            runner.path, "--no-browser", "--port", "8766", "--parent-pid",
            String(ProcessInfo.processInfo.processIdentifier), "--market-preflight",
            repository.appendingPathComponent(marketPreflight).path,
        ]
        process.currentDirectoryURL = repository; process.standardOutput = handle; process.standardError = handle
        try process.run(); ownedProcess = process
        for _ in 0..<50 {
            if !process.isRunning { throw LaunchFailure.serverExited }
            switch probe() { case .ready: return; case .occupied: process.terminate(); throw LaunchFailure.portOccupied; case .closed: Thread.sleep(forTimeInterval: 0.2) }
        }
        if process.isRunning { process.terminate() }; throw LaunchFailure.startupTimedOut
    }
    private func showDashboard() {
        let view = WKWebView(frame: window.contentView?.bounds ?? .zero, configuration: WKWebViewConfiguration())
        view.autoresizingMask = [.width, .height]; view.navigationDelegate = self; window.contentView = view
        view.load(URLRequest(url: dashboardURL, cachePolicy: .reloadIgnoringLocalCacheData)); window.makeKeyAndOrderFront(nil)
    }
    private func showFailure(_ error: Error) { statusLabel.stringValue = error.localizedDescription; statusLabel.textColor = .systemRed; statusLabel.maximumNumberOfLines = 3 }
    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url = action.request.url else { decisionHandler(.cancel); return }
        decisionHandler(url.scheme == "http" && url.host == "127.0.0.1" && url.port == 8766 ? .allow : .cancel)
    }
    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool { window.makeKeyAndOrderFront(nil); sender.activate(ignoringOtherApps: true); return true }
}

let application = NSApplication.shared
let delegate = AfterClosePaperAppDelegate()
application.delegate = delegate
application.setActivationPolicy(.regular)
application.run()
