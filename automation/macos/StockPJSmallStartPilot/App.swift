import AppKit
import Foundation
import WebKit

private let repository = URL(fileURLWithPath: "/Users/yuki/dev/stock-pj", isDirectory: true)
private let pilotURL = URL(string: "http://127.0.0.1:8765/")!
private let healthURL = URL(string: "http://127.0.0.1:8765/api/health")!

private struct Health: Decodable {
    let service: String
    let status: String
    let orders_sent: Int
    let broker_adapter_calls: Int

    var isPilot: Bool {
        service == "stock-pj-small-start-pilot"
            && status == "ready"
            && orders_sent == 0
            && broker_adapter_calls == 0
    }
}

private enum ProbeResult {
    case ready
    case closed
    case occupied
}

private enum LaunchFailure: LocalizedError {
    case missingRuntime
    case portOccupied
    case serverExited
    case startupTimedOut

    var errorDescription: String? {
        switch self {
        case .missingRuntime:
            return "パイロットのPython実行環境または起動スクリプトが見つかりません。"
        case .portOccupied:
            return "127.0.0.1:8765 は別のサービスが使用しています。相手を停止せず起動を中止しました。"
        case .serverExited:
            return "ローカルサーバーが準備完了前に終了しました。ログを確認してください。"
        case .startupTimedOut:
            return "ローカルサーバーを10秒以内に確認できませんでした。"
        }
    }
}

final class PilotAppDelegate: NSObject, NSApplicationDelegate, WKNavigationDelegate {
    private var window: NSWindow!
    private var statusLabel: NSTextField!
    private var ownedProcess: Process?
    private var logHandle: FileHandle?

    func applicationDidFinishLaunching(_ notification: Notification) {
        createStartingWindow()
        NSApp.activate(ignoringOtherApps: true)
        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            do {
                try self?.prepareServer()
                DispatchQueue.main.async { self?.showPilot() }
            } catch {
                DispatchQueue.main.async { self?.showFailure(error) }
            }
        }
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {
        true
    }

    func applicationWillTerminate(_ notification: Notification) {
        if let process = ownedProcess, process.isRunning {
            process.terminate()
        }
        try? logHandle?.close()
    }

    private func createStartingWindow() {
        window = NSWindow(
            contentRect: NSRect(x: 0, y: 0, width: 1180, height: 780),
            styleMask: [.titled, .closable, .miniaturizable, .resizable],
            backing: .buffered,
            defer: false
        )
        window.title = "ETF 少額パイロット"
        window.collectionBehavior = [.moveToActiveSpace]
        window.center()
        statusLabel = NSTextField(labelWithString: "ローカルパイロットを安全確認しています…")
        statusLabel.alignment = .center
        statusLabel.font = .systemFont(ofSize: 17, weight: .medium)
        statusLabel.frame = NSRect(x: 40, y: 360, width: 1100, height: 40)
        let view = NSView(frame: window.contentView?.bounds ?? .zero)
        view.addSubview(statusLabel)
        window.contentView = view
        window.makeKeyAndOrderFront(nil)
    }

    private func probe() -> ProbeResult {
        let semaphore = DispatchSemaphore(value: 0)
        var result = ProbeResult.closed
        var request = URLRequest(url: healthURL, cachePolicy: .reloadIgnoringLocalCacheData,
            timeoutInterval: 1.0)
        request.httpMethod = "GET"
        let configuration = URLSessionConfiguration.ephemeral
        configuration.timeoutIntervalForRequest = 1.0
        let session = URLSession(configuration: configuration)
        let task = session.dataTask(with: request) { data, response, _ in
            defer { semaphore.signal() }
            guard let http = response as? HTTPURLResponse else { return }
            guard http.statusCode == 200, let data else {
                result = .occupied
                return
            }
            if let health = try? JSONDecoder().decode(Health.self, from: data), health.isPilot {
                result = .ready
            } else {
                result = .occupied
            }
        }
        task.resume()
        _ = semaphore.wait(timeout: .now() + 2.0)
        session.invalidateAndCancel()
        return result
    }

    private func prepareServer() throws {
        switch probe() {
        case .ready:
            return
        case .occupied:
            throw LaunchFailure.portOccupied
        case .closed:
            break
        }

        let python = repository.appendingPathComponent(".venv/bin/python")
        let runner = repository.appendingPathComponent("scripts/run_small_start_pilot_web.py")
        guard FileManager.default.isExecutableFile(atPath: python.path),
              FileManager.default.fileExists(atPath: runner.path) else {
            throw LaunchFailure.missingRuntime
        }

        let logDirectory = repository.appendingPathComponent("data/automation", isDirectory: true)
        try FileManager.default.createDirectory(at: logDirectory,
            withIntermediateDirectories: true)
        let log = logDirectory.appendingPathComponent("small-start-pilot-app.log")
        if !FileManager.default.fileExists(atPath: log.path) {
            FileManager.default.createFile(atPath: log.path, contents: nil,
                attributes: [.posixPermissions: 0o600])
        }
        let handle = try FileHandle(forWritingTo: log)
        try handle.seekToEnd()
        logHandle = handle

        let process = Process()
        process.executableURL = python
        process.arguments = [runner.path, "--no-browser", "--port", "8765",
            "--parent-pid", String(ProcessInfo.processInfo.processIdentifier)]
        process.currentDirectoryURL = repository
        process.standardOutput = handle
        process.standardError = handle
        try process.run()
        ownedProcess = process

        for _ in 0..<50 {
            if !process.isRunning { throw LaunchFailure.serverExited }
            switch probe() {
            case .ready:
                return
            case .occupied:
                process.terminate()
                throw LaunchFailure.portOccupied
            case .closed:
                Thread.sleep(forTimeInterval: 0.2)
            }
        }
        if process.isRunning { process.terminate() }
        throw LaunchFailure.startupTimedOut
    }

    private func showPilot() {
        let configuration = WKWebViewConfiguration()
        configuration.websiteDataStore = .default()
        let webView = WKWebView(frame: window.contentView?.bounds ?? .zero,
            configuration: configuration)
        webView.autoresizingMask = [.width, .height]
        webView.navigationDelegate = self
        window.contentView = webView
        webView.load(URLRequest(url: pilotURL, cachePolicy: .reloadIgnoringLocalCacheData))
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    private func showFailure(_ error: Error) {
        statusLabel.stringValue = error.localizedDescription
        statusLabel.textColor = .systemRed
        statusLabel.maximumNumberOfLines = 3
    }

    func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url = navigationAction.request.url else {
            decisionHandler(.cancel)
            return
        }
        let allowed = url.scheme == "http" && url.host == "127.0.0.1" && url.port == 8765
        decisionHandler(allowed ? .allow : .cancel)
    }

    func applicationShouldHandleReopen(_ sender: NSApplication,
                                       hasVisibleWindows flag: Bool) -> Bool {
        window.makeKeyAndOrderFront(nil)
        sender.activate(ignoringOtherApps: true)
        return true
    }

    func applicationSupportsSecureRestorableState(_ app: NSApplication) -> Bool {
        true
    }
}

let application = NSApplication.shared
let delegate = PilotAppDelegate()
application.delegate = delegate
application.setActivationPolicy(.regular)
application.run()
