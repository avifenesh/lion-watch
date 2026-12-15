import AppKit
import SwiftUI

final class FloatingPanel: NSPanel {
    private let acceptsText: Bool
    var closeAction: (() -> Void)?
    override var canBecomeKey: Bool { acceptsText }
    override var canBecomeMain: Bool { false }
    override func cancelOperation(_ sender: Any?) { closeAction?() }
    init<V: View>(title: String, size: NSSize, text: Bool, view: V) {
        acceptsText = text
        super.init(
            contentRect: .init(origin: .zero, size: size),
            styleMask: [.borderless, .nonactivatingPanel],
            backing: .buffered, defer: false)
        self.title = title
        isOpaque = false
        backgroundColor = .clear
        isReleasedWhenClosed = false
        hidesOnDeactivate = false
        isFloatingPanel = true
        level = .statusBar
        hasShadow = text
        becomesKeyOnlyIfNeeded = !text
        isMovableByWindowBackground = false
        collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .stationary, .ignoresCycle]
        animationBehavior = .none
        ignoresMouseEvents = false
        let host = NSHostingView(rootView: view)
        host.sizingOptions = []
        host.frame = NSRect(origin: .zero, size: size)
        contentView = host
    }
}

func bounded(_ point: NSPoint, size: NSSize, within area: NSRect) -> NSPoint {
    NSPoint(
        x: min(max(point.x, area.minX), max(area.minX, area.maxX - size.width)),
        y: min(max(point.y, area.minY), max(area.minY, area.maxY - size.height)))
}

func adjacent(_ anchor: NSRect, size: NSSize, area: NSRect) -> NSPoint {
    let toLeft = anchor.minX - area.minX > area.maxX - anchor.maxX
    let x = toLeft ? anchor.minX - size.width : anchor.maxX
    let y = anchor.midY < area.midY ? anchor.minY + 8 : anchor.maxY - size.height - 8
    return bounded(NSPoint(x: x, y: y), size: size, within: area.insetBy(dx: 8, dy: 8))
}

final class Application: NSObject, NSApplicationDelegate, NSWindowDelegate, NSMenuDelegate {
    let watch = Watch()
    var compact: FloatingPanel!
    var inspector: FloatingPanel?
    var notification: FloatingPanel?
    var statusItem: NSStatusItem!
    var menu = NSMenu()
    var expiration: DispatchWorkItem?
    var saveWork: DispatchWorkItem?
    var menuPower = NSMenuItem()
    var menuRefresh = NSMenuItem()
    var previousMode = ""
    var launchSession: String?
    var currentHeight: CGFloat = 0
    var screen: NSScreen? { compact?.screen ?? NSScreen.main ?? NSScreen.screens.first }
    var widgetSize: NSSize { NSSize(width: 184 * watch.scale, height: 185 * watch.scale) }
    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.setActivationPolicy(.accessory)
        #if QA
            if CommandLine.arguments.contains("--render") || CommandLine.arguments.contains("--ui-test") {
                runGallery()
                return
            }
        #endif
        menuBar()
        compact = FloatingPanel(title: "Leo", size: widgetSize, text: false, view: WidgetView(watch: watch))
        let lastPoint = UserDefaults.standard.string(forKey: "position").map(NSPointFromString)
        let lastRect = lastPoint.map { NSRect(origin: $0, size: widgetSize) }
        let savedScreen = NSScreen.screens.first { sc in
            lastRect.map { sc.visibleFrame.intersects($0) } ?? false
        }
        if let display = savedScreen ?? NSScreen.main ?? NSScreen.screens.first {
            let area = display.visibleFrame
            let initial = NSPoint(x: area.maxX - widgetSize.width - 22, y: area.minY + 28)
            let point = (savedScreen != nil ? lastPoint : nil) ?? initial
            compact.setFrameOrigin(bounded(point, size: widgetSize, within: area))
        }
        compact.delegate = self
        compact.orderFrontRegardless()
        watch.onRequest = { [weak self] _, _, focus in self?.openInspector(focus: focus) }
        watch.onClose = { [weak self] in self?.hideInspector() }
        watch.onNotice = { [weak self] item in self?.showBanner(item) }
        if let i = CommandLine.arguments.firstIndex(of: "--session"), i + 1 < CommandLine.arguments.count {
            launchSession = CommandLine.arguments[i + 1]
        }
        watch.onRefresh = { [weak self] in
            guard let self else { return }
            self.updateMenu()
            if let target = self.launchSession, let snapshot = self.watch.current {
                self.launchSession = nil
                if snapshot.sessions.contains(where: { $0.id == target }) {
                    self.watch.navigate(.status, target)
                    self.openInspector(focus: false, makeKey: false)
                }
            }
        }
        watch.onScale = { [weak self] in self?.resize() }
        NSWorkspace.shared.notificationCenter.addObserver(
            self, selector: #selector(wake),
            name: NSWorkspace.didWakeNotification, object: nil)
        NotificationCenter.default.addObserver(
            self, selector: #selector(screensChanged),
            name: NSApplication.didChangeScreenParametersNotification, object: nil)
        watch.start()
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        compact?.orderFrontRegardless()
        watch.show(.status)
        return true
    }
    func applicationWillTerminate(_ notification: Notification) {
        if let compact {
            UserDefaults.standard.set(NSStringFromPoint(compact.frame.origin), forKey: "position")
        }
        watch.bridge.stop()
    }

    @objc func wake() {
        guard watch.prefs.enabled else { return }
        if Int(Date().timeIntervalSince1970) - (watch.current?.checked ?? 0) >= watch.prefs.interval {
            watch.refresh()
        }
    }
    @objc func screensChanged() {
        guard let compact, let screen else { return }
        compact.setFrameOrigin(bounded(compact.frame.origin, size: widgetSize, within: screen.visibleFrame))
        reposition()
    }
    func resize() {
        if let screen {
            let area = screen.visibleFrame
            let next = NSPoint(x: compact.frame.midX - widgetSize.width / 2, y: compact.frame.minY)
            compact.setFrame(
                NSRect(origin: bounded(next, size: widgetSize, within: area), size: widgetSize), display: true)
            reposition()
        }
    }
    func windowDidMove(_ notification: Notification) {
        guard let window = notification.object as? NSWindow, window == compact else { return }
        reposition()
        saveWork?.cancel()
        let work = DispatchWorkItem { [weak self] in
            guard let self, let screen = self.screen else { return }
            let frame = self.compact.frame
            let adjusted = bounded(frame.origin, size: frame.size, within: screen.visibleFrame)
            if frame.origin != adjusted && NSEvent.pressedMouseButtons == 0 { self.compact.setFrameOrigin(adjusted) }
            UserDefaults.standard.set(NSStringFromPoint(adjusted), forKey: "position")
        }
        saveWork = work
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.3, execute: work)
    }

    func reposition() {
        guard let compact, let area = screen?.visibleFrame else { return }
        for p in [inspector, notification].compactMap({ $0 }) {
            p.setFrameOrigin(adjacent(compact.frame, size: p.frame.size, area: area))
        }
    }

    func openInspector(focus: Bool, makeKey: Bool = true) {
        guard let screen else { return }
        let height = min(656, screen.visibleFrame.height - 22)
        if inspector == nil || height != currentHeight {
            inspector?.orderOut(nil)
            currentHeight = height
            inspector = FloatingPanel(
                title: "Leo · Session monitor", size: NSSize(width: 466, height: height),
                text: true, view: Inspector(watch: watch, height: height))
            inspector?.closeAction = { [weak self] in self?.hideInspector() }
        }
        reposition()
        watch.panelOpen = true
        inspector?.orderFrontRegardless()
        if makeKey { inspector?.makeKey() }
        if focus {
            DispatchQueue.main.asyncAfter(deadline: .now() + .milliseconds(90)) { [weak self] in
                self?.watch.timerFocus = UUID()
            }
        }
    }

    func hideInspector() {
        inspector?.orderOut(nil)
        watch.panelOpen = false
        watch.detail = ""
        watch.past = nil
    }
    func showBanner(_ item: Session?) {
        expiration?.cancel()
        notification?.orderOut(nil)
        notification = nil
        guard let item, !watch.panelOpen, watch.prefs.enabled else { return }
        let banner = FloatingPanel(
            title: "Leo · Question", size: NSSize(width: 336, height: 250),
            text: true, view: QuestionBanner(watch: watch))
        banner.closeAction = { [weak self] in self?.watch.dismissNotice() }
        notification = banner
        reposition()
        banner.orderFrontRegardless()
        // Never take focus on arrival. A draft or focused text field keeps it open.
        let dismiss = DispatchWorkItem { [weak self] in
            guard let self, self.notification?.isKeyWindow != true,
                self.watch.drafts[item.id, default: ""].isEmpty
            else { return }
            self.watch.dismissNotice()
        }
        expiration = dismiss
        DispatchQueue.main.asyncAfter(deadline: .now() + 40, execute: dismiss)
    }

    func menuBar() {
        statusItem = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        if let b = statusItem.button {
            b.image = NSImage(systemSymbolName: "pawprint.fill", accessibilityDescription: "Leo")
            b.image?.isTemplate = true
            b.toolTip = "Leo"
            b.imagePosition = .imageLeading
        }
        menu.delegate = self
        for (label, tab, key) in [
            ("Session status", SectionTab.status, "1"), ("Machines and GPUs", .machines, "2"),
            ("Saved checks", .history, "3"), ("Ask Leo…", .chat, "4"), ("Settings…", .settings, ","),
        ] {
            let item = menu.addItem(withTitle: label, action: #selector(showFromMenu(_:)), keyEquivalent: key)
            item.representedObject = tab.rawValue
            item.target = self
        }
        menu.addItem(.separator())
        menuRefresh = menu.addItem(withTitle: "Check now", action: #selector(checkNow), keyEquivalent: "r")
        menuRefresh.target = self
        menuPower = menu.addItem(withTitle: "Turn off", action: #selector(togglePower), keyEquivalent: "")
        menuPower.target = self
        let bring = menu.addItem(withTitle: "Bring Leo here", action: #selector(relocate), keyEquivalent: "")
        bring.target = self
        menu.addItem(.separator())
        let quit = menu.addItem(
            withTitle: "Quit Leo", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        quit.target = NSApp
        statusItem.menu = menu
        menu.autoenablesItems = false
        updateMenu()
    }
    func menuWillOpen(_ menu: NSMenu) { updateMenu() }
    func updateMenu() {
        guard let b = statusItem?.button else { return }
        menuPower.title = watch.prefs.enabled ? "Turn Leo off" : "Turn Leo on"
        menuRefresh.isEnabled = watch.prefs.enabled && watch.ready && !watch.isBusy
        menuPower.isEnabled = watch.ready
        b.title = watch.alerts.isEmpty ? "" : " \(watch.alerts.count)"
        b.toolTip = "Leo · " + watch.status + (watch.current.map { " · " + dateLabel($0.checked) } ?? "")
        let icon = watch.prefs.enabled ? "pawprint.fill" : "pawprint"
        if icon != previousMode {
            previousMode = icon
            b.image = NSImage(systemSymbolName: icon, accessibilityDescription: "Leo")
            b.image?.isTemplate = true
        }
    }
    @objc func showFromMenu(_ sender: NSMenuItem) {
        guard let name = sender.representedObject as? String, let tab = SectionTab(rawValue: name) else { return }
        watch.show(tab, focus: tab == .chat)
    }
    @objc func checkNow() { watch.refresh() }
    @objc func togglePower() { watch.option("enabled", !watch.prefs.enabled) }
    @objc func relocate() {
        let cursor = NSEvent.mouseLocation
        let display = NSScreen.screens.first { $0.frame.contains(cursor) } ?? screen
        if let area = display?.visibleFrame {
            compact.setFrameOrigin(NSPoint(x: area.maxX - widgetSize.width - 24, y: area.minY + 32))
            compact.orderFrontRegardless()
        }
    }
}

@main
struct LeoMain {
    static func main() {
        let app = NSApplication.shared
        let delegate = Application()
        app.delegate = delegate
        withExtendedLifetime(delegate) { app.run() }
    }
}
