import AppKit
import SwiftUI

struct LionHandle: NSViewRepresentable {
    let click: () -> Void
    let menu: () -> Void
    final class Handle: NSView {
        var click: () -> Void = {}
        var settings: () -> Void = {}
        var start: NSEvent?
        override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
        override func mouseDown(with event: NSEvent) { start = event }
        override func mouseDragged(with event: NSEvent) {
            if let start, let window {
                let a = start.locationInWindow
                let b = event.locationInWindow
                if hypot(a.x - b.x, a.y - b.y) > 2 {
                    self.start = nil
                    window.performDrag(with: start)
                    NSCursor.arrow.set()
                }
            }
        }
        override func mouseUp(with event: NSEvent) {
            if start != nil { click() }
            start = nil
        }
        override func rightMouseDown(with event: NSEvent) { settings() }
        override func resetCursorRects() { addCursorRect(bounds, cursor: .openHand) }
        override func accessibilityPerformPress() -> Bool {
            click()
            return true
        }
    }
    func makeNSView(context: Context) -> Handle {
        let h = Handle()
        h.setAccessibilityElement(true)
        h.setAccessibilityRole(.button)
        h.setAccessibilityLabel("Leo. Click to open status or drag to move.")
        h.toolTip = "Open status · Drag to move · Right-click for settings"
        return h
    }
    func updateNSView(_ view: Handle, context: Context) {
        view.click = click
        view.settings = menu
    }
}

struct WidgetView: View {
    @ObservedObject var watch: Watch
    @Environment(\.accessibilityReduceMotion) private var reduce
    var light: Color {
        if !watch.prefs.enabled { return Color(0xB3C3C8) }
        if watch.isBusy { return .mint }
        return watch.alerts.isEmpty && watch.warning == nil && watch.status != "Retrying" ? .mint : .orange
    }
    var body: some View {
        ZStack(alignment: .bottom) {
            VStack(spacing: 0) {
                ZStack(alignment: .bottomTrailing) {
                    Lion(pose: watch.pose, size: 104)
                        .shadow(color: .black.opacity(0.24), radius: 3, y: 3)
                        .animation(reduce ? nil : .easeOut(duration: 0.2), value: watch.pose)
                        .overlay(
                            LionHandle(
                                click: {
                                    if watch.panelOpen { watch.close() } else { watch.show(.status) }
                                }, menu: { watch.show(.settings) }))
                    if let first = watch.alerts.first {
                        Button {
                            watch.show(.status, first.id, focus: first.writable)
                        } label: {
                            Text("\(watch.alerts.count)").font(.leo(13, .heavy)).foregroundStyle(Color.night)
                                .frame(width: 24, height: 24)
                                .background(Circle().fill(Color.orange))
                                .overlay(Circle().stroke(Color.night, lineWidth: 2))
                        }
                        .buttonStyle(.plain).offset(x: 3, y: -5)
                        .accessibilityLabel("\(watch.alerts.count) messages for you")
                    }
                }
                .offset(y: 4)
                VStack(spacing: 0) {
                    HStack(spacing: 5) {
                        Circle().fill(light).frame(width: 7, height: 7)
                            .shadow(color: light.opacity(0.45), radius: 3)
                        Text(watch.status).font(.leo(12.5, .bold)).foregroundStyle(Color.white)
                            .lineLimit(1).minimumScaleFactor(0.8)
                        Spacer(minLength: 1)
                        TimelineView(.periodic(from: .now, by: 1)) { tick in
                            Text(age(watch.current?.checked, at: tick.date))
                                .font(.leo(11.5, .semibold)).monospacedDigit()
                                .foregroundStyle(Color(0xC8D8D9)).lineLimit(1)
                                .help(
                                    watch.current.map { "Last check · " + dateLabel($0.checked, full: true) }
                                        ?? "No checks yet")
                        }
                        IconButton(
                            icon: "power", label: watch.prefs.enabled ? "Turn Leo off" : "Turn Leo on",
                            tint: watch.prefs.enabled ? .mint : .white, size: 24, active: true
                        ) {
                            watch.option("enabled", !watch.prefs.enabled)
                        }.disabled(!watch.ready)
                    }.padding(.leading, 12).padding(.trailing, 6).frame(height: 32)
                    Rectangle().fill(Color.white.opacity(0.13)).frame(height: 1).padding(.horizontal, 9)
                    HStack(spacing: 0) {
                        compactAction("list.bullet", "Status") { watch.show(.status) }
                        compactAction("cpu", "GPUs") { watch.show(.machines) }
                        IconButton(icon: "bubble.left", label: "Talk to Leo", tint: .white, size: 27) {
                            watch.show(.chat, focus: true)
                        }
                    }.frame(height: 29).padding(.horizontal, 5).padding(.bottom, 2)
                }
                .frame(width: 166)
                .background(
                    RoundedRectangle(cornerRadius: 18, style: .continuous)
                        .fill(
                            LinearGradient(colors: [.pond, .night], startPoint: .topLeading, endPoint: .bottomTrailing))
                )
                .overlay(RoundedRectangle(cornerRadius: 18, style: .continuous).strokeBorder(.white.opacity(0.16)))
                .shadow(color: .black.opacity(0.22), radius: 5, y: 3)
            }.padding(.bottom, 9)
        }
        .frame(width: 184, height: 185)
        .scaleEffect(watch.scale)
        .frame(width: 184 * watch.scale, height: 185 * watch.scale)
    }
    func compactAction(_ symbol: String, _ name: String, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            HStack(spacing: 4) {
                Image(systemName: symbol).font(.system(size: 11.5, weight: .medium))
                Text(name).font(.leo(12, .semibold))
            }.frame(maxWidth: .infinity, minHeight: 26).contentShape(Rectangle())
                .foregroundStyle(Color.white)
        }.buttonStyle(.plain).help(name == "GPUs" ? "Machines, GPUs and leases" : "Session status")
    }
}

struct Composer: View {
    @ObservedObject var watch: Watch
    var target: Session?
    var compact = false
    @FocusState private var focused: Bool
    var key: String { target?.id ?? "leo" }
    var text: Binding<String> {
        Binding(get: { watch.drafts[key] ?? "" }, set: { watch.setDraft($0, for: target) })
    }
    var placeholder: String {
        if !watch.prefs.enabled { return "Turn on Leo to reply" }
        if target?.pasteOnly == true { return "Paste a draft into this shell…" }
        if target == nil { return "Ask Leo or delegate a task…" }
        return "Reply to \(target?.appName ?? "session")…"
    }
    var enabled: Bool { watch.prefs.enabled && (target?.canSend ?? true) }
    var changed: Bool { watch.contextChanged(target) }
    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            if let target, !compact {
                HStack(spacing: 6) {
                    Image(systemName: target.pasteOnly == true ? "doc.on.clipboard" : "arrowshape.turn.up.left.fill")
                    Text(target.pasteOnly == true ? "Paste only · You press Return in tmux" : "To " + target.title)
                        .lineLimit(1)
                    Spacer()
                }.font(.leo(12, .semibold)).foregroundStyle(Color.secondaryInk)
            }
            if changed, let target {
                HStack(spacing: 6) {
                    Label("Session changed", systemImage: "exclamationmark.triangle")
                        .font(.leo(12, .bold)).foregroundStyle(Color.amber)
                    Spacer()
                    if compact {
                        Button("Review") { watch.show(.status, target.id) }.buttonStyle(ActionStyle(small: true))
                    } else {
                        Button("Keep draft") { watch.keepDraft(for: target) }.buttonStyle(ActionStyle(small: true))
                        Button("Clear") { watch.setDraft("", for: target) }.buttonStyle(
                            ActionStyle(tint: .secondaryInk, small: true))
                    }
                }
            }
            HStack(alignment: .bottom, spacing: 6) {
                TextField(placeholder, text: text, axis: .vertical)
                    .font(.system(size: 14)).lineLimit(1...(compact ? 2 : 5)).textFieldStyle(.plain)
                    .foregroundStyle(Color.ink)
                    .padding(.vertical, 8)
                    .focused($focused)
                    .disabled(!enabled)
                    .onSubmit { if enabled { watch.send(target) } }
                    .accessibilityLabel(placeholder)
                Button {
                    watch.send(target)
                } label: {
                    Image(
                        systemName: watch.waiting
                            ? "ellipsis" : target?.pasteOnly == true ? "doc.on.clipboard" : "arrow.up"
                    )
                    .font(.system(size: 15, weight: .bold)).foregroundStyle(.white)
                    .frame(width: 30, height: 30)
                    .background(Circle().fill(Color.greenInk))
                }.buttonStyle(.plain).padding(.bottom, 2)
                    .disabled(
                        !enabled || changed || watch.waiting
                            || text.wrappedValue.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
                    )
                    .accessibilityLabel(target?.pasteOnly == true ? "Paste draft" : "Send")
                    .help(target?.pasteOnly == true ? "Paste without Return" : "Send message")
                    .keyboardShortcut(.return, modifiers: [.command])
            }
            .padding(.leading, 12).padding(.trailing, 7).padding(.vertical, 5)
            .background(RoundedRectangle(cornerRadius: 15).fill(.white))
            .overlay(
                RoundedRectangle(cornerRadius: 15).strokeBorder(
                    focused ? Color.greenInk : Color.hairline,
                    lineWidth: focused ? 1.5 : 1)
            )
            .onChange(of: watch.timerFocus) { _, _ in if enabled && !compact { focused = true } }
        }
    }
}

struct QuestionBanner: View {
    @ObservedObject var watch: Watch
    var body: some View {
        if let row = watch.prompt {
            VStack(alignment: .leading, spacing: 9) {
                HStack(spacing: 7) {
                    Image(systemName: row.glyph).foregroundStyle(row.tint)
                    Text(row.title).font(.leo(14, .bold)).lineLimit(1)
                    Spacer(minLength: 0)
                    IconButton(icon: "xmark", label: "Hide question", size: 22) { watch.dismissNotice() }
                }
                Text(row.question ?? row.summary).font(.system(size: 13.5)).lineSpacing(1.5)
                    .lineLimit(3).fixedSize(horizontal: false, vertical: true)
                    .onTapGesture { watch.show(.status, row.id) }
                if let warning = watch.warning {
                    Text(warning).font(.leo(12)).foregroundStyle(Color.coral).lineLimit(2)
                }
                if row.writable { Composer(watch: watch, target: row, compact: true) }
                HStack {
                    if row.threadURL != nil && !row.writable {
                        Button("Open in Codex") { watch.openThread(row) }
                            .buttonStyle(ActionStyle(filled: true, small: true))
                    } else {
                        Button("View session") { watch.show(.status, row.id, focus: row.writable) }
                            .buttonStyle(ActionStyle(small: true))
                    }
                    Spacer()
                    Button("Dismiss") { watch.choice(row, "dismissed") }
                        .buttonStyle(.plain).font(.leo(12, .semibold)).foregroundStyle(Color.secondaryInk)
                }
            }.padding(15).frame(width: 336).inspectorSurface()
        }
    }
}
