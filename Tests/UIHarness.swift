import AppKit
import SwiftUI

extension Application {
    func testInteraction() {
        watch.preview = true
        watch.prefs.enabled = true
        watch.phase = ""
        watch.scale = 1
        compact = FloatingPanel(title: "Leo QA", size: widgetSize, text: false, view: WidgetView(watch: watch))
        compact.setFrameOrigin(NSPoint(x: -30000, y: -30000))
        compact.orderFrontRegardless()
        watch.onRequest = { [weak self] tab, item, focus in
            guard let self else { return }
            self.watch.panelOpen = true
            self.inspector = FloatingPanel(
                title: "Leo panel QA", size: NSSize(width: 466, height: 656), text: true,
                view: Inspector(watch: self.watch, height: 656))
            self.inspector?.setFrameOrigin(NSPoint(x: -29000, y: -29000))
            self.inspector?.orderFrontRegardless()
            self.inspector?.makeKey()
        }
        watch.onClose = { [weak self] in self?.hideInspector() }
        func settle() { RunLoop.current.run(until: Date().addingTimeInterval(0.13)) }
        func tap(_ window: NSWindow, x: CGFloat, y: CGFloat) {
            let point = NSPoint(x: x, y: window.frame.height - y)
            for type: NSEvent.EventType in [.leftMouseDown, .leftMouseUp] {
                let e = NSEvent.mouseEvent(
                    with: type, location: point, modifierFlags: [],
                    timestamp: ProcessInfo.processInfo.systemUptime, windowNumber: window.windowNumber,
                    context: nil, eventNumber: 1, clickCount: 1, pressure: 1)!
                window.sendEvent(e)
            }
            settle()
        }
        func verify(_ ok: Bool, _ label: String) {
            print(ok ? "PASS" : "FAIL", label)
            if !ok { exit(1) }
        }
        settle()
        tap(compact, x: 154, y: 124)
        verify(!watch.prefs.enabled, "Power off")
        tap(compact, x: 154, y: 124)
        verify(watch.prefs.enabled, "Power on")
        tap(compact, x: 114, y: 156)
        verify(watch.section == .machines && watch.panelOpen, "GPU shortcut")
        let panel = inspector!
        tap(panel, x: 97, y: 220)
        verify(watch.selectedMachine != nil, "Select machine")
        tap(panel, x: 65, y: 87)
        verify(watch.section == .status, "Status tab")
        tap(panel, x: 80, y: 190)
        verify(watch.selectedSession != nil, "Open session")
        if let row = watch.selected, row.canSend {
            verify(
                row.threadURL?.absoluteString == "codex://threads/11111111-1111-4111-8111-121212121212",
                "Local chat link")
            verify(
                watch.current?.sessions.filter({ $0.local != true }).allSatisfy({ $0.threadURL == nil }) == true,
                "Remote sessions cannot open local links")
            tap(panel, x: 90, y: 620)
            verify(panel.firstResponder is NSTextView, "Reply field focus")
            (panel.firstResponder as? NSTextView)?.insertText(
                "North gate", replacementRange: NSRange(location: NSNotFound, length: 0))
            settle()
            verify(watch.drafts[row.id] == "North gate" && !watch.contextChanged(row), "Reply bound to session")
            let changed: [String: Any] = [
                "id": row.id, "host": row.host, "tool": row.tool, "title": row.title, "kind": row.kind,
                "state": "question", "summary": "Another question", "intent": row.intent, "token": "next-question",
                "version": "v2", "question": "What is the format?", "updated": row.updated, "writable": true,
                "assessed": true, "alert": true,
            ]
            let later = try! JSONDecoder().decode(Session.self, from: JSONSerialization.data(withJSONObject: changed))
            watch.send(later)
            verify(watch.contextChanged(later) && !watch.waiting, "Reject changed prompt")
            watch.keepDraft(for: later)
            verify(!watch.contextChanged(later) && watch.drafts[row.id] == "North gate", "Owner can recheck draft")
            watch.setDraft("", for: row)
            verify(!watch.contextChanged(row), "Clear pending reply")
        }
        tap(panel, x: 301, y: 87)
        verify(watch.section == .history, "History tab")
        tap(panel, x: 389, y: 87)
        verify(watch.section == .chat, "Chat tab")
        tap(panel, x: 91, y: 620)
        verify(panel.firstResponder is NSTextView, "Input focus")
        (panel.firstResponder as? NSTextView)?.insertText(
            "Read-only input test", replacementRange: NSRange(location: NSNotFound, length: 0))
        settle()
        verify(watch.drafts["leo"] == "Read-only input test", "Input binding")
        tap(panel, x: 398, y: 33)
        verify(watch.section == .settings, "Settings")
        tap(panel, x: 394, y: 195)
        verify(!watch.prefs.enabled, "Settings power off")
        tap(panel, x: 394, y: 195)
        verify(watch.prefs.enabled, "Settings power on")
        tap(panel, x: 435, y: 33)
        verify(!watch.panelOpen, "Close")
        tap(compact, x: 90, y: 66)
        verify(watch.panelOpen && watch.section == .status, "Lion opens status")
        tap(compact, x: 90, y: 66)
        verify(!watch.panelOpen, "Lion collapses")
        tap(compact, x: 155, y: 155)
        verify(watch.panelOpen && watch.section == .chat, "Manual chat shortcut")
        hideInspector()
        watch.activated = false
        watch.prefs.enabled = false
        tap(compact, x: 154, y: 124)
        verify(!watch.prefs.enabled && watch.panelOpen && watch.section == .status, "Power shows privacy on first use")
        tap(inspector!, x: 390, y: 625)
        verify(watch.prefs.enabled, "Explicit first activation")
        hideInspector()
        compact.orderOut(nil)
    }

    func runGallery() {
        DispatchQueue.main.async { [self] in
            do {
                let args = CommandLine.arguments
                guard args.count >= 4 else { exit(64) }
                let path = URL(fileURLWithPath: args[2])
                let out = URL(fileURLWithPath: args[3], isDirectory: true)
                try FileManager.default.createDirectory(at: out, withIntermediateDirectories: true)
                let raw = try String(contentsOf: path, encoding: .utf8)
                watch.preview = true
                for line in raw.split(separator: "\n") {
                    let event = try JSONDecoder().decode(Event.self, from: Data(line.utf8))
                    watch.update(event)
                }
                guard let state = watch.current else { fatalError("Missing snapshot") }
                if args.contains("--ui-test") {
                    testInteraction()
                    exit(0)
                }
                precondition(Artwork.poses.count == 4)
                precondition(!state.sessions.isEmpty && !state.machines.isEmpty)
                for x in [0.0, 500.0, 2600.0, 4900.0] {
                    let area = NSRect(x: 0, y: 20, width: 5120, height: 1390)
                    let size = NSSize(width: 466, height: 656)
                    let anchor = NSRect(x: x, y: 40, width: 184, height: 185)
                    let next = adjacent(anchor, size: size, area: area)
                    let rect = NSRect(origin: next, size: size)
                    precondition(area.contains(rect) && !rect.intersects(anchor))
                }
                func render<V: View>(_ name: String, _ view: V, _ size: NSSize) throws {
                    let panel = FloatingPanel(
                        title: "Leo test", size: size, text: true, view: view.environment(\.displayScale, 2))
                    precondition(panel.level == .statusBar && panel.collectionBehavior.contains(.canJoinAllSpaces))
                    precondition(!panel.hidesOnDeactivate && panel.collectionBehavior.contains(.fullScreenAuxiliary))
                    panel.setFrameOrigin(NSPoint(x: -30000, y: -30000))
                    panel.orderFrontRegardless()
                    guard let host = panel.contentView else { fatalError() }
                    host.layoutSubtreeIfNeeded()
                    func scaleLayer(_ layer: CALayer?) {
                        guard let layer else { return }
                        // Draw text at Retina resolution. Image layers already hold their original pixels.
                        if layer.contents == nil || String(describing: type(of: layer)).hasSuffix("DrawingLayer") {
                            layer.contentsScale = 2 * max(1, self.watch.scale)
                            layer.setNeedsDisplay()
                        }
                        for child in layer.sublayers ?? [] { scaleLayer(child) }
                    }
                    scaleLayer(host.layer)
                    RunLoop.current.run(until: Date().addingTimeInterval(0.13))
                    host.displayIfNeeded()
                    scaleLayer(host.layer)
                    CATransaction.flush()
                    let rect = host.bounds
                    let rep = NSBitmapImageRep(
                        bitmapDataPlanes: nil, pixelsWide: Int(rect.width * 2), pixelsHigh: Int(rect.height * 2),
                        bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
                        colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
                    rep.size = rect.size
                    host.cacheDisplay(in: rect, to: rep)
                    guard let buf = rep.representation(using: .png, properties: [:]) else { fatalError() }
                    try buf.write(to: out.appendingPathComponent(name + ".png"))
                    print(name, Int(rect.width), Int(rect.height), "bytes", buf.count)
                    panel.orderOut(nil)
                }
                let dims = NSSize(width: 466, height: 656)
                func inspector(_ name: String) throws {
                    try render(name, Inspector(watch: watch, height: 656), dims)
                }
                watch.activated = true
                watch.prefs.enabled = true
                watch.phase = ""
                watch.scale = 1.2
                watch.noticeTarget = state.alerts.first?.id
                try render("leo", Showcase(watch: watch), NSSize(width: 840, height: 388))
                watch.scale = 1
                try render("widget", WidgetView(watch: watch), widgetSize)
                watch.phase = "Sampling"
                try render("checking", WidgetView(watch: watch), widgetSize)
                watch.phase = ""
                watch.prefs.enabled = false
                try render("off", WidgetView(watch: watch), widgetSize)
                watch.prefs.enabled = true
                watch.navigate(.status)
                try inspector("sessions")
                if let row = state.alerts.first {
                    watch.noticeTarget = row.id
                    try render("banner", QuestionBanner(watch: watch), NSSize(width: 336, height: 250))
                }
                if let row = state.sessions.first(where: { $0.kind == "codex" && $0.writable }) {
                    watch.navigate(.status, row.id)
                    try inspector("session")
                }
                watch.navigate(.machines)
                try inspector("machines")
                for h in state.machines.map(\.host) {
                    watch.selectedMachine = h
                    try inspector("machine-" + h)
                }
                watch.navigate(.history)
                try inspector("history")
                watch.deliveryLog = true
                try inspector("decisions")
                watch.deliveryLog = false
                watch.navigate(.chat)
                try inspector("chat")
                watch.navigate(.settings)
                try inspector("settings")
                watch.navigate(.status)
                watch.current = nil
                watch.prefs.enabled = false
                watch.activated = false
                try inspector("welcome")
                print("Verified window level, placement, sprites, snapshot decoding and views.")
                exit(0)
            } catch {
                print("Could not render views: \(error)")
                exit(1)
            }
        }
    }
}
