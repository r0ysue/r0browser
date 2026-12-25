// R0Browser manager window host for macOS.
//
// The Windows build opens its management interface in a standalone window of
// the system browser (Chromium in application mode). macOS ships no such
// mode for the browsers it does have, so this small host renders the same
// page in a WKWebView - the engine behind Safari - inside its own window.
//
// Usage:
//   r0browser-ui-host [--server-root <dir>] [--server-port <port>]
//                     [--server-python <path>] [--snapshot <png>] [url]
//
// With --server-root the host also owns the local service: it starts the
// bundled backend when nothing answers on the port, shows a short loading
// page until the service is ready and closes again when the service goes
// away (the interface asks the manager to shut down when the user exits).

import Cocoa
import WebKit

private let defaultPort = 19740

/// The architecture this host was compiled for.
private let hostArchitecture: String = {
    #if arch(arm64)
    return "arm64"
    #elseif arch(x86_64)
    return "x86_64"
    #else
    return "unknown"
    #endif
}()

final class HostController: NSObject, NSApplicationDelegate, WKNavigationDelegate {
    private var window: NSWindow!
    private var webView: WKWebView!
    private var snapshotPath: String?
    private var serverRoot: String?
    private var serverPython: String?
    private var serverPort = defaultPort
    private var serverProcess: Process?
    private var monitorTimer: Timer?
    private var unreachableChecks = 0
    private var quitting = false
    private var windowHidden = false
    // A tick of the monitor is still waiting for the service. The next tick
    // waits for it, so a busy service cannot pile up requests.
    private var monitorBusy = false

    // MARK: - Launch

    func applicationDidFinishLaunching(_ notification: Notification) {
        var target = ""
        var arguments = CommandLine.arguments.dropFirst()
        while let argument = arguments.first {
            arguments = arguments.dropFirst()
            switch argument {
            case "--snapshot":
                snapshotPath = arguments.first
                arguments = arguments.dropFirst()
            case "--server-root":
                serverRoot = arguments.first
                arguments = arguments.dropFirst()
            case "--server-python":
                serverPython = arguments.first
                arguments = arguments.dropFirst()
            case "--server-port":
                serverPort = arguments.first.flatMap(Int.init) ?? defaultPort
                arguments = arguments.dropFirst()
            default:
                if target.isEmpty {
                    target = argument
                }
            }
        }
        let value = target.isEmpty ? "http://127.0.0.1:\(serverPort)/" : target
        guard let url = URL(string: value) else {
            FileHandle.standardError.write("invalid url: \(value)\n".data(using: .utf8)!)
            exit(1)
        }

        // An application bundle carries the management service with it.
        if serverRoot == nil, let resources = Bundle.main.resourceURL {
            let bundled = resources.appendingPathComponent("agent")
            let script = bundled.appendingPathComponent("manager/server.py")
            if FileManager.default.fileExists(atPath: script.path) {
                serverRoot = bundled.path
            }
        }

        let configuration = WKWebViewConfiguration()
        configuration.websiteDataStore = .default()
        configuration.suppressesIncrementalRendering = false

        let frame = NSRect(x: 0, y: 0, width: 1440, height: 960)
        webView = WKWebView(frame: frame, configuration: configuration)
        webView.navigationDelegate = self

        window = NSWindow(
            contentRect: frame,
            styleMask: [.titled, .closable, .miniaturizable, .resizable],
            backing: .buffered,
            defer: false
        )
        window.title = "R0Browser"
        window.contentView = webView
        window.setFrameAutosaveName("r0browser-manager-window")
        window.center()
        window.makeKeyAndOrderFront(nil)

        installMainMenu()
        NSApp.setActivationPolicy(.regular)
        NSApp.activate(ignoringOtherApps: true)

        if serverRoot != nil {
            showLoadingPage()
            startServiceThenLoad(url)
        } else {
            webView.load(URLRequest(url: url))
        }
    }

    // MARK: - Menu bar

    /// Build the menu bar of the manager window.
    ///
    /// The host is a plain Cocoa application built without a storyboard, so
    /// the menu bar has to be built here. Without it macOS shows an empty
    /// application menu: there is no Quit item, Cmd+Q does nothing, and
    /// because the page has no Edit menu, copy, paste and select all never
    /// reach the web view.
    private func installMainMenu() {
        let mainMenu = NSMenu()

        // The application menu has to be the first item of the main menu,
        // that is how macOS recognises it.
        let applicationItem = NSMenuItem()
        mainMenu.addItem(applicationItem)
        let applicationMenu = NSMenu(title: "R0Browser")
        applicationMenu.addItem(
            withTitle: "关于 R0Browser",
            action: #selector(NSApplication.orderFrontStandardAboutPanel(_:)),
            keyEquivalent: ""
        )
        applicationMenu.addItem(.separator())
        applicationMenu.addItem(
            withTitle: "隐藏 R0Browser",
            action: #selector(NSApplication.hide(_:)),
            keyEquivalent: "h"
        )
        let hideOthers = NSMenuItem(
            title: "隐藏其他",
            action: #selector(NSApplication.hideOtherApplications(_:)),
            keyEquivalent: "h"
        )
        hideOthers.keyEquivalentModifierMask = [.command, .option]
        applicationMenu.addItem(hideOthers)
        applicationMenu.addItem(
            withTitle: "显示全部",
            action: #selector(NSApplication.unhideAllApplications(_:)),
            keyEquivalent: ""
        )
        applicationMenu.addItem(.separator())
        let quit = NSMenuItem(
            title: "退出 R0Browser",
            action: #selector(quitApplication(_:)),
            keyEquivalent: "q"
        )
        quit.target = self
        applicationMenu.addItem(quit)
        applicationItem.submenu = applicationMenu

        // The Edit menu gives the page the standard editing shortcuts. The
        // web view handles them itself, the menu only has to make sure the
        // shortcuts reach it at all.
        let editItem = NSMenuItem()
        mainMenu.addItem(editItem)
        let editMenu = NSMenu(title: "编辑")
        editMenu.addItem(withTitle: "撤销", action: Selector(("undo:")), keyEquivalent: "z")
        let redo = NSMenuItem(title: "重做", action: Selector(("redo:")), keyEquivalent: "z")
        redo.keyEquivalentModifierMask = [.command, .shift]
        editMenu.addItem(redo)
        editMenu.addItem(.separator())
        editMenu.addItem(withTitle: "剪切", action: #selector(NSText.cut(_:)), keyEquivalent: "x")
        editMenu.addItem(withTitle: "拷贝", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        editMenu.addItem(withTitle: "粘贴", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        editMenu.addItem(withTitle: "全选", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
        editItem.submenu = editMenu

        // The window menu carries the shortcuts of the window itself. macOS
        // needs it to know which menu belongs to the windows.
        let windowItem = NSMenuItem()
        mainMenu.addItem(windowItem)
        let windowMenu = NSMenu(title: "窗口")
        windowMenu.addItem(
            withTitle: "最小化",
            action: #selector(NSWindow.performMiniaturize(_:)),
            keyEquivalent: "m"
        )
        windowMenu.addItem(
            withTitle: "缩放",
            action: #selector(NSWindow.performZoom(_:)),
            keyEquivalent: ""
        )
        windowMenu.addItem(.separator())
        windowMenu.addItem(
            withTitle: "前置全部窗口",
            action: #selector(NSApplication.arrangeInFront(_:)),
            keyEquivalent: ""
        )
        windowMenu.addItem(.separator())
        windowMenu.addItem(
            withTitle: "关闭",
            action: #selector(NSWindow.performClose(_:)),
            keyEquivalent: "w"
        )
        windowItem.submenu = windowMenu
        NSApp.windowsMenu = windowMenu

        NSApp.mainMenu = mainMenu
    }

    // MARK: - Quit

    /// What the service answered when it was asked to stop.
    private enum ServiceStop {
        /// The service is stopping and will be gone by itself.
        case stopped
        /// There is no service to stop.
        case gone
        /// The service refused, the message tells why.
        case refused(String)
    }

    /// Quit the manager.
    ///
    /// The service is asked to stop the same way the button in the interface
    /// asks it: it refuses while a browser environment is still running, so a
    /// browser is never left behind without the manager that owns it.
    @objc private func quitApplication(_ sender: Any?) {
        guard !quitting else { return }
        quitting = true
        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            let result = self?.stopService() ?? .gone
            DispatchQueue.main.async {
                guard let self = self else { return }
                switch result {
                case .stopped:
                    // The service stops itself, so the window can go right
                    // after it and does not have to kill it.
                    DispatchQueue.main.asyncAfter(deadline: .now() + 1.0) {
                        NSApp.terminate(nil)
                    }
                case .gone:
                    NSApp.terminate(nil)
                case .refused(let message):
                    self.quitting = false
                    self.presentShutdownRefusal(message)
                }
            }
        }
    }

    /// Ask the service to stop and report what it answered.
    private func stopService() -> ServiceStop {
        guard let base = URL(string: "http://127.0.0.1:\(serverPort)") else { return .gone }
        guard let token = localToken(base: base) else {
            // Without the local token the service cannot be asked politely.
            // When it does not answer at all there is nothing left to stop.
            return serviceReachable() ? .refused("无法读取本机令牌，请从管理器界面里退出") : .gone
        }
        var request = URLRequest(url: base.appendingPathComponent("api/manager/shutdown"))
        request.httpMethod = "POST"
        request.timeoutInterval = 10
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.setValue(token, forHTTPHeaderField: "r0-api-key")
        request.httpBody = Data("{}".utf8)
        guard let (status, data) = send(request) else {
            return serviceReachable() ? .refused("管理器后台没有响应，请稍后再试") : .gone
        }
        if status == 200 || status == 202 { return .stopped }
        var message = "退出管理器失败"
        if let parsed = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
           let error = parsed["error"] as? String, !error.isEmpty {
            message = error
        }
        return .refused(message)
    }

    /// Read the local token the service wants for a shutdown.
    private func localToken(base: URL) -> String? {
        var request = URLRequest(url: base.appendingPathComponent("api/manager/control"))
        request.timeoutInterval = 5
        guard let (status, data) = send(request), status == 200 else { return nil }
        guard let parsed = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else {
            return nil
        }
        guard let token = parsed["token"] as? String, !token.isEmpty else { return nil }
        return token
    }

    /// Send a request and wait for the answer.
    ///
    /// The request leaves from a background queue, so the window stays
    /// responsive while the service is being asked.
    private func send(_ request: URLRequest) -> (Int, Data)? {
        let semaphore = DispatchSemaphore(value: 0)
        var status = 0
        var payload: Data?
        URLSession.shared.dataTask(with: request) { data, response, _ in
            status = (response as? HTTPURLResponse)?.statusCode ?? 0
            payload = data
            semaphore.signal()
        }.resume()
        let budget = Double(Int(request.timeoutInterval) + 2)
        if semaphore.wait(timeout: .now() + budget) == .timedOut { return nil }
        guard status > 0 else { return nil }
        return (status, payload ?? Data())
    }

    /// Tell the user why the manager stays open.
    ///
    /// The window can still be closed on its own, which leaves the service
    /// running in the background: the next start of the application finds it
    /// and opens the same manager again.
    private func presentShutdownRefusal(_ message: String) {
        let alert = NSAlert()
        alert.messageText = "无法退出 R0Browser"
        alert.informativeText = message
        alert.alertStyle = .warning
        alert.addButton(withTitle: "好")
        alert.addButton(withTitle: "仅退出窗口")
        NSApp.activate(ignoringOtherApps: true)
        if alert.runModal() == .alertSecondButtonReturn {
            NSApp.terminate(nil)
        }
    }

    // MARK: - Local service

    /// Bring the local service up and show the manager once it answers.
    private func startServiceThenLoad(_ url: URL) {
        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            guard let self = self else { return }
            if !self.serviceReachable() {
                self.startService()
                let deadline = Date().addingTimeInterval(30)
                while Date() < deadline {
                    if self.serviceReachable() { break }
                    Thread.sleep(forTimeInterval: 0.4)
                }
            }
            let ready = self.serviceReachable()
            DispatchQueue.main.async {
                if ready {
                    self.webView.load(URLRequest(url: url))
                    self.startMonitor()
                } else {
                    self.showErrorPage()
                }
            }
        }
    }

    private func serviceReachable() -> Bool {
        var request = URLRequest(url: URL(string: "http://127.0.0.1:\(serverPort)/api/state")!)
        request.timeoutInterval = 1.5
        let semaphore = DispatchSemaphore(value: 0)
        var ok = false
        URLSession.shared.dataTask(with: request) { _, response, error in
            ok = error == nil && (response as? HTTPURLResponse)?.statusCode == 200
            semaphore.signal()
        }.resume()
        _ = semaphore.wait(timeout: .now() + 3)
        return ok
    }

    private func startService() {
        guard let root = serverRoot else { return }
        let managerDirectory = URL(fileURLWithPath: root).appendingPathComponent("manager")
        let serverScript = managerDirectory.appendingPathComponent("server.py")
        guard FileManager.default.fileExists(atPath: serverScript.path) else {
            FileHandle.standardError.write("missing server.py in \(root)\n".data(using: .utf8)!)
            return
        }
        let interpreter = resolvePython(root: root)
        let process = Process()
        process.executableURL = URL(fileURLWithPath: interpreter)
        // The -B keeps the interpreter from writing a bytecode cache next to
        // the script it runs. The cache of the imported modules goes to the
        // cache directory of the user (see PYTHONPYCACHEPREFIX below), but the
        // script that starts the service is the main program of the
        // interpreter, and a main program is cached next to itself. That file
        // would sit inside the signed bundle and break the signature.
        process.arguments = ["-B", serverScript.path, "--port", String(serverPort)]
        process.currentDirectoryURL = URL(fileURLWithPath: root)
        // The interpreter lives inside the signed bundle. A Python that writes
        // its bytecode cache next to its modules would change files inside the
        // bundle and break the signature, so the cache goes to the cache
        // directory of the user instead.
        var environment = ProcessInfo.processInfo.environment
        environment["PYTHONPYCACHEPREFIX"] = bytecodeCacheDirectory().path
        // The bundle is a release build, so the service behaves like the
        // installed Windows client and talks to the production service only.
        environment["R0B_PACKAGED"] = "1"
        process.environment = environment
        let logDirectory = dataDirectory().appendingPathComponent("logs")
        try? FileManager.default.createDirectory(at: logDirectory, withIntermediateDirectories: true)
        let log = logDirectory.appendingPathComponent("service.log")
        if !FileManager.default.fileExists(atPath: log.path) {
            FileManager.default.createFile(atPath: log.path, contents: nil)
        }
        if let handle = try? FileHandle(forWritingTo: log) {
            handle.seekToEndOfFile()
            // Record the interpreter, so the log shows which runtime the
            // service was started with.
            handle.write(
                "r0browser: service interpreter \(interpreter)\n".data(using: .utf8)!
            )
            process.standardOutput = handle
            process.standardError = handle
        }
        FileHandle.standardError.write(
            "r0browser: service interpreter \(interpreter)\n".data(using: .utf8)!
        )
        do {
            try process.run()
            serverProcess = process
        } catch {
            FileHandle.standardError.write("cannot start service: \(error)\n".data(using: .utf8)!)
        }
    }

    /// Pick the interpreter that runs the bundled backend.
    ///
    /// The application bundle carries its own CPython, so a machine without any
    /// system Python still starts the manager. The bundled runtime comes first,
    /// then a development virtual environment and finally the interpreters of
    /// the machine.
    private func resolvePython(root: String) -> String {
        var candidates: [String] = []
        if let explicit = serverPython {
            candidates.append(explicit)
        }
        if let resources = Bundle.main.resourceURL {
            let runtime = resources.appendingPathComponent("runtime/python/bin/python3").path
            // The bundle carries the runtime of its own architecture. A bundle
            // that was built for the other Mac must not start it.
            if FileManager.default.isExecutableFile(atPath: runtime),
               bundledRuntimeArchitecture(resources) == hostArchitecture {
                candidates.append(runtime)
            }
        }
        candidates.append(contentsOf: [
            "\(root)/.venv311/bin/python",
            "\(root)/.venv/bin/python",
            "/usr/local/bin/python3",
            "/opt/homebrew/bin/python3",
            "/usr/bin/python3",
        ])
        for candidate in candidates where FileManager.default.isExecutableFile(atPath: candidate) {
            return candidate
        }
        return "/usr/bin/python3"
    }

    /// The directory that holds the bytecode cache of the bundled interpreter.
    private func bytecodeCacheDirectory() -> URL {
        FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent("Library/Caches/r0browser/pycache")
    }

    /// Read the architecture the bundled runtime was built for.
    private func bundledRuntimeArchitecture(_ resources: URL) -> String? {
        let manifest = resources.appendingPathComponent("runtime/runtime.json")
        guard let data = try? Data(contentsOf: manifest),
              let parsed = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let arch = parsed["arch"] as? String else {
            return nil
        }
        return arch
    }

    private func dataDirectory() -> URL {
        let base = FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent("Library/Application Support")
        return base.appendingPathComponent("r0browser")
    }

    /// Watch the service so the window follows the manager it belongs to.
    ///
    /// The service is asked once per tick: the answer of the window route
    /// says both that the service is there and whether the window has to
    /// step aside. The service can be busy for a while — opening an
    /// environment writes to the database and waits for the network — so a
    /// request that times out is not the same as a service that is gone. The
    /// window is only closed after the service has been unreachable for a
    /// long while, and a tick that is still running is not repeated.
    private func startMonitor() {
        monitorTimer = Timer.scheduledTimer(withTimeInterval: 2, repeats: true) { [weak self] _ in
            guard let self = self else { return }
            guard !self.monitorBusy else { return }
            self.monitorBusy = true
            DispatchQueue.global(qos: .utility).async {
                let answer = self.managerWindowState()
                DispatchQueue.main.async {
                    self.monitorBusy = false
                    if let hidden = answer {
                        self.unreachableChecks = 0
                        self.applyWindowVisibility(hidden)
                        return
                    }
                    self.unreachableChecks += 1
                    // The service gets a long grace period: a busy service
                    // must not take the window of the manager down with it.
                    if self.unreachableChecks >= 20 {
                        self.monitorTimer?.invalidate()
                        NSApp.terminate(nil)
                    }
                }
            }
        }
    }

    /// Ask the service whether the window of the manager has to step aside.
    ///
    /// On Windows the service closes the window of the manager itself, but on
    /// macOS that window is the window of this application, so it cannot be
    /// closed without ending the application. The service only says that the
    /// window has to step aside and the window host hides itself.
    ///
    /// The answer is nil when the service did not answer in time. That is not
    /// the same as "the window may be shown": the window keeps whatever the
    /// service said last.
    private func managerWindowState() -> Bool? {
        guard let url = URL(string: "http://127.0.0.1:\(serverPort)/api/ui-window") else {
            return nil
        }
        var request = URLRequest(url: url)
        request.timeoutInterval = 5
        guard let (status, data) = send(request), status == 200 else { return nil }
        guard let parsed = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else {
            return nil
        }
        return (parsed["hidden"] as? Bool) == true
    }

    /// Hide the window while an environment runs and bring it back after.
    ///
    /// The window is only touched when the answer of the service changes, so
    /// a window the user moved or minimized keeps the place it has.
    private func applyWindowVisibility(_ hidden: Bool) {
        guard hidden != windowHidden else { return }
        windowHidden = hidden
        if hidden {
            // The application steps aside, so the browser of the environment
            // is the only thing in front of the user. The window itself is
            // not closed: ordering the last window out ends the application,
            // because macOS reads that as the user closing it.
            NSApp.hide(nil)
        } else {
            NSApp.unhide(nil)
            window.makeKeyAndOrderFront(nil)
            NSApp.activate(ignoringOtherApps: true)
        }
    }

    // MARK: - Pages

    private func showLoadingPage() {
        webView.loadHTMLString(loadingPage(), baseURL: nil)
    }

    private func showErrorPage() {
        webView.loadHTMLString(errorPage(), baseURL: nil)
    }

    private func loadingPage() -> String {
        """
        <!doctype html>
        <html lang="zh-CN"><head><meta charset="utf-8">
        <style>
          html,body{height:100%;margin:0}
          body{display:flex;align-items:center;justify-content:center;flex-direction:column;gap:18px;
               background:#fff6fa;color:#462c3b;
               font-family:-apple-system,"PingFang SC","Helvetica Neue",sans-serif}
          .mark{width:64px;height:64px;border-radius:20px;background:#fbd9e8;border:1px solid rgba(174,93,129,.22);
                display:flex;align-items:center;justify-content:center;font-size:26px;font-weight:700;letter-spacing:.5px}
          .title{font-size:17px;font-weight:600}
          .hint{font-size:13px;color:#8a6f7c}
          .bar{width:180px;height:4px;border-radius:2px;background:#f3dce7;overflow:hidden}
          .bar span{display:block;width:40%;height:100%;background:#e08bb0;border-radius:2px;
                    animation:slide 1.1s ease-in-out infinite}
          @keyframes slide{0%{transform:translateX(-100%)}100%{transform:translateX(250%)}}
        </style></head>
        <body>
          <div class="mark">R0</div>
          <div class="title">正在启动 R0Browser 本地服务</div>
          <div class="bar"><span></span></div>
          <div class="hint">启动完成后会自动打开管理器界面</div>
        </body></html>
        """
    }

    private func errorPage() -> String {
        """
        <!doctype html>
        <html lang="zh-CN"><head><meta charset="utf-8">
        <style>
          html,body{height:100%;margin:0}
          body{display:flex;align-items:center;justify-content:center;flex-direction:column;gap:16px;
               background:#fff6fa;color:#462c3b;
               font-family:-apple-system,"PingFang SC","Helvetica Neue",sans-serif}
          .mark{width:64px;height:64px;border-radius:20px;background:#fbd9e8;border:1px solid rgba(174,93,129,.22);
                display:flex;align-items:center;justify-content:center;font-size:26px;font-weight:700}
          .title{font-size:17px;font-weight:600}
          .hint{font-size:13px;color:#8a6f7c}
        </style></head>
        <body>
          <div class="mark">R0</div>
          <div class="title">本地服务启动失败</div>
          <div class="hint">请在终端运行 start-manager.sh 查看详细日志</div>
        </body></html>
        """
    }

    // MARK: - Navigation

    func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        // The manager only ever talks to its own loopback service.
        decisionHandler(.allow)
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        guard let path = snapshotPath else { return }
        // Wait until the bundled fonts are ready, so the snapshot shows the
        // interface exactly as a user sees it.
        webView.evaluateJavaScript("document.fonts.ready.then(() => true)") { _, _ in
            DispatchQueue.main.asyncAfter(deadline: .now() + 1.5) {
                webView.takeSnapshot(with: nil) { image, _ in
                    if let image = image,
                       let tiff = image.tiffRepresentation,
                       let rep = NSBitmapImageRep(data: tiff),
                       let png = rep.representation(using: .png, properties: [:]) {
                        try? png.write(to: URL(fileURLWithPath: path))
                    }
                    exit(0)
                }
            }
        }
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {
        true
    }

    /// Bring the window back when the icon in the dock is clicked.
    ///
    /// The application steps aside while an environment runs, so the icon in
    /// the dock is the way back to the manager while it is away.
    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        NSApp.unhide(nil)
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        return true
    }

    func applicationWillTerminate(_ notification: Notification) {
        monitorTimer?.invalidate()
        if let process = serverProcess, process.isRunning {
            process.terminate()
        }
    }
}

let application = NSApplication.shared
let controller = HostController()
application.delegate = controller
application.run()
