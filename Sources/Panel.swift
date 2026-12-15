import AppKit
import SwiftUI

struct Inspector: View {
    @ObservedObject var watch: Watch
    var height: CGFloat = 640
    var body: some View {
        VStack(spacing: 0) {
            topBar
            if let past = watch.past {
                HStack {
                    Image(systemName: "clock.arrow.circlepath")
                    Text(dateLabel(past.checked, full: true)).font(.leo(12, .semibold))
                    Spacer()
                    Button("Back to live") {
                        watch.past = nil
                        watch.navigate(.status)
                    }
                    .buttonStyle(ActionStyle(small: true))
                }.foregroundStyle(Color.greenInk).padding(.horizontal, 18).padding(.vertical, 7)
                    .background(Color.greenInk.opacity(0.055))
            }
            if watch.section != .settings {
                HStack(spacing: 0) {
                    ForEach(
                        watch.reviewingPast ? [SectionTab.status, .machines] : [.status, .machines, .history, .chat]
                    ) { tab in
                        tabButton(tab)
                    }
                }.padding(.horizontal, 14).background(Color.paper).frame(height: 40)
                Rule()
            }
            if let message = watch.warning ?? watch.flash {
                HStack(alignment: .center, spacing: 7) {
                    Image(systemName: watch.warning == nil ? "checkmark.circle.fill" : "exclamationmark.triangle.fill")
                    Text(message).font(.leo(12.5, .medium)).lineLimit(3)
                    Spacer()
                    IconButton(icon: "xmark", label: "Dismiss", size: 22) {
                        watch.warning = nil
                        watch.flash = nil
                    }
                }.padding(.horizontal, 18).padding(.vertical, 8)
                    .foregroundStyle(watch.warning == nil ? Color.greenInk : .coral)
                    .background((watch.warning == nil ? Color.greenInk : .coral).opacity(0.06))
            }
            content.frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        }
        .frame(width: 466, height: height, alignment: .top)
        .inspectorSurface()
        .onExitCommand {
            if watch.selected != nil || watch.machine != nil {
                watch.navigate(watch.section)
            } else if watch.section == .settings {
                watch.navigate(.status)
            } else if watch.past != nil {
                watch.past = nil
                watch.navigate(.history)
            } else {
                watch.close()
            }
        }
    }

    var topBar: some View {
        HStack(spacing: 9) {
            Lion(pose: watch.pose, size: 39)
            VStack(alignment: .leading, spacing: 2) {
                HStack(spacing: 7) {
                    Text("Leo").font(.leo(20, .heavy)).foregroundStyle(.white)
                    Circle().fill(watch.prefs.enabled ? Color.mint : .white.opacity(0.45)).frame(width: 6, height: 6)
                    Text(watch.isBusy ? watch.phase : watch.prefs.enabled ? "On duty" : "Off")
                        .font(.leo(12.5, .semibold)).foregroundStyle(Color.white.opacity(0.92)).lineLimit(1)
                }
                TimelineView(.periodic(from: .now, by: 1)) { tick in
                    let last =
                        watch.current.map { "Checked " + age($0.checked, at: tick.date) + " ago" } ?? "No checks yet"
                    let next = watch.next - Int(tick.date.timeIntervalSince1970)
                    Text(
                        last
                            + (next > 0 && watch.prefs.enabled && !watch.isBusy ? "  ·  Next in " + duration(next) : "")
                    )
                    .monospacedDigit().font(.leo(11.5, .medium)).foregroundStyle(Color(0xB9CED0))
                    .lineLimit(1).minimumScaleFactor(0.9)
                }
            }
            Spacer(minLength: 0)
            if watch.prefs.enabled && !watch.reviewingPast {
                if watch.isBusy {
                    ProgressView().controlSize(.small).colorScheme(.dark).frame(width: 28, height: 28)
                } else {
                    IconButton(icon: "arrow.clockwise", label: "Check now", tint: .white) { watch.refresh() }
                }
            }
            IconButton(icon: "slider.horizontal.3", label: "Settings", tint: .white, active: watch.section == .settings)
            {
                watch.past = nil
                watch.navigate(watch.section == .settings ? .status : .settings)
            }
            IconButton(icon: "xmark", label: "Close panel", tint: .white, active: true) { watch.close() }
        }.padding(.horizontal, 16).frame(height: 66).background(Color.night)
    }

    func tabButton(_ tab: SectionTab) -> some View {
        let selected = watch.section == tab
        return Button {
            watch.navigate(tab)
            if tab == .chat { DispatchQueue.main.async { watch.timerFocus = UUID() } }
        } label: {
            VStack(spacing: 0) {
                HStack(spacing: 5) {
                    Image(systemName: tab.icon).font(.system(size: 12.5, weight: .semibold))
                    Text(tab.rawValue).font(.leo(13, .bold)).lineLimit(1)
                    if tab == .status && !watch.alerts.isEmpty && !watch.reviewingPast {
                        Text("\(watch.alerts.count)").font(.leo(10, .heavy)).foregroundStyle(Color.amber)
                            .frame(width: 17, height: 17).background(Circle().fill(Color.orange.opacity(0.23)))
                    }
                }
                .frame(maxWidth: .infinity).frame(height: 37)
                .foregroundStyle(selected ? Color.greenInk : Color.secondaryInk)
                Rectangle().fill(selected ? Color.greenInk : .clear).frame(height: 3).padding(.horizontal, 8)
            }.contentShape(Rectangle())
        }.buttonStyle(.plain)
    }
    @ViewBuilder var content: some View {
        switch watch.section {
        case .status:
            if !watch.reviewingPast && !watch.prefs.enabled && (!watch.activated || !watch.configError.isEmpty) {
                WelcomeView(watch: watch)
            } else if let row = watch.selected {
                SessionDetail(watch: watch, row: row).id(row.id)
            } else {
                SessionList(watch: watch)
            }
        case .machines:
            if let machine = watch.machine {
                MachineDetail(watch: watch, machine: machine).id(machine.host)
            } else {
                MachineList(watch: watch)
            }
        case .history: HistoryView(watch: watch)
        case .chat: ChatView(watch: watch)
        case .settings: PreferencesView(watch: watch)
        }
    }
}

struct SessionList: View {
    @ObservedObject var watch: Watch
    @State private var showShells = false
    @State private var showResolved = true
    @State private var filter = ""
    var body: some View {
        VStack(spacing: 0) {
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    if !watch.prefs.enabled && !watch.reviewingPast {
                        HStack {
                            Text(watch.shown == nil ? "Leo is off." : "Showing the last saved check.").font(
                                .leo(13, .medium))
                            Spacer()
                            Button("Turn on") { watch.option("enabled", true) }
                                .buttonStyle(ActionStyle(filled: true, small: true))
                        }
                    }
                    if let snap = watch.shown {
                        if !snap.notices.isEmpty {
                            ForEach(snap.notices.prefix(3), id: \.self) { message in
                                Label(message, systemImage: "exclamationmark.triangle")
                                    .font(.leo(12.5, .medium)).foregroundStyle(Color.coral)
                                    .fixedSize(horizontal: false, vertical: true)
                            }
                        }
                        if snap.sessions.count > 14 || !filter.isEmpty {
                            TextField("Find a session or machine", text: $filter)
                                .textFieldStyle(.roundedBorder)
                        }
                        let sessions = snap.sessions.filter { row in
                            filter.isEmpty
                                || (row.title + " " + row.detailLabel + " " + row.summary)
                                    .localizedCaseInsensitiveContains(filter)
                        }
                        let attention = sessions.filter { $0.alert }
                        let running = sessions.filter {
                            !$0.alert && !$0.isShell && !["done", "paused", "idle", "offline"].contains($0.state)
                        }
                        let quiet = sessions.filter {
                            !$0.alert && !$0.isShell && ["done", "paused", "idle", "offline"].contains($0.state)
                        }
                        let shells = sessions.filter { $0.isShell }
                        if sessions.isEmpty {
                            EmptyState(
                                pose: 0, title: filter.isEmpty ? "No open sessions" : "No matches",
                                bodyText: filter.isEmpty
                                    ? "New Codex conversations and tmux panes will appear here."
                                    : "Try a different name.")
                        }
                        if !attention.isEmpty { sessionGroup("Needs you", attention) }
                        if !running.isEmpty { sessionGroup("In progress", running) }
                        if !quiet.isEmpty { fold("Finished, idle & paused", quiet, $showResolved) }
                        if !shells.isEmpty { fold("Terminal panes", shells, $showShells) }
                    } else {
                        EmptyState(
                            pose: watch.pose, title: watch.prefs.enabled ? "Checking your sessions" : "Leo is off",
                            bodyText: watch.prefs.enabled
                                ? "I’m checking the machines and preparing your first report."
                                : "Turn Leo on to begin.")
                    }
                }.scrollBody()
            }.scrollIndicators(.hidden)
            if !watch.reviewingPast {
                Rule()
                Button {
                    watch.show(.chat, focus: true)
                } label: {
                    HStack(spacing: 9) {
                        Image(systemName: "bubble.left").font(.system(size: 14, weight: .medium))
                        Text("Ask Leo…").font(.leo(14, .medium))
                        Spacer()
                        Image(systemName: "arrow.up.right").font(.system(size: 12, weight: .semibold))
                    }.foregroundStyle(Color.secondaryInk).padding(.horizontal, 14).frame(height: 39)
                        .background(RoundedRectangle(cornerRadius: 13).fill(Color.well))
                        .contentShape(Rectangle())
                }.buttonStyle(.plain).padding(.horizontal, 18).padding(.vertical, 12)
            }
        }
    }

    func sessionGroup(_ title: String, _ sessions: [Session]) -> some View {
        VStack(alignment: .leading, spacing: 7) {
            LabelHeading(label: title, amount: "\(sessions.count)")
            groupBody(sessions)
        }
    }

    func fold(_ title: String, _ rows: [Session], _ open: Binding<Bool>) -> some View {
        VStack(spacing: 7) {
            Button {
                open.wrappedValue.toggle()
            } label: {
                HStack {
                    LabelHeading(label: title, amount: "\(rows.count)")
                    Image(systemName: open.wrappedValue ? "chevron.up" : "chevron.down")
                        .font(.system(size: 11, weight: .semibold)).foregroundStyle(Color.softInk)
                }.frame(height: 22).contentShape(Rectangle())
            }.buttonStyle(.plain)
            if open.wrappedValue || !filter.isEmpty { groupBody(rows) }
        }
    }

    func groupBody(_ rows: [Session]) -> some View {
        Card(pad: 13) {
            VStack(spacing: 11) {
                ForEach(rows) { row in
                    if row.id != rows.first?.id { Rule() }
                    RowButton {
                        watch.navigate(.status, row.id)
                    } content: {
                        VStack(alignment: .leading, spacing: 4) {
                            HStack(spacing: 6) {
                                Text(row.title).font(.leo(14.5, .bold)).lineLimit(1)
                                Spacer(minLength: 4)
                                CapsuleTag(title: row.label, color: row.tint, icon: row.glyph)
                            }
                            Text(row.alert && row.question?.isEmpty == false ? row.question! : row.summary)
                                .font(.system(size: 13.2)).lineSpacing(1.7).lineLimit(3)
                                .foregroundStyle(Color.ink.opacity(0.92))
                                .multilineTextAlignment(.leading).fixedSize(horizontal: false, vertical: true)
                            HStack(spacing: 5) {
                                Image(
                                    systemName: row.isPrivate == true
                                        ? "eye.slash" : row.kind == "codex" ? "square.stack.3d.up" : "terminal")
                                Text(row.machine + "  ·  " + row.appName + (row.child == true ? " subtask" : ""))
                                if let n = row.terminals, n > 0 { Text("·  \(n) job\(n == 1 ? "" : "s")") }
                                Spacer()
                                Text(
                                    age(row.updated, at: Date(timeIntervalSince1970: Double(watch.shown?.checked ?? 0)))
                                        + " ago"
                                )
                                .monospacedDigit()
                                Image(systemName: "chevron.right").font(.system(size: 9, weight: .bold))
                            }.font(.leo(11.5, .medium)).foregroundStyle(Color.softInk).padding(.top, 3)
                        }
                    }
                }
            }
        }
    }
}

struct SessionDetail: View {
    @ObservedObject var watch: Watch
    let row: Session
    @State private var editing = false
    @State private var note = ""
    var live: Bool { watch.prefs.enabled && !watch.reviewingPast && row.stale != true }
    var body: some View {
        VStack(spacing: 0) {
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    HStack {
                        BackButton(text: "All sessions") { watch.navigate(.status) }
                        Spacer()
                        if live && row.threadURL != nil && (row.writable || !row.alert) {
                            Button {
                                watch.openThread(row)
                            } label: {
                                Label("Open in Codex", systemImage: "arrow.up.right.square")
                            }.buttonStyle(.plain).font(.leo(12, .semibold)).foregroundStyle(Color.greenInk)
                        }
                    }
                    HeaderText(title: row.title, subtitle: row.detailLabel)
                    HStack {
                        CapsuleTag(title: row.label, color: row.tint, icon: row.glyph)
                        if let count = row.queued, count > 0 { CapsuleTag(title: "\(count) queued", color: .blueInk) }
                        Spacer()
                        Text(dateLabel(row.updated, full: true)).font(.leo(11.5, .medium)).foregroundStyle(
                            Color.softInk)
                    }
                    if let q = row.question, !q.isEmpty {
                        VStack(alignment: .leading, spacing: 9) {
                            Text(q).font(.leo(14, .semibold)).lineSpacing(2).fixedSize(
                                horizontal: false, vertical: true
                            )
                            .textSelection(.enabled)
                            if live && row.writable {
                                ForEach(row.options ?? [], id: \.self) { option in
                                    Button {
                                        watch.setDraft(option, for: row, replace: true)
                                        watch.timerFocus = UUID()
                                    } label: {
                                        Text(option).font(.leo(13, .semibold)).foregroundStyle(Color.greenInk)
                                            .multilineTextAlignment(.leading).fixedSize(
                                                horizontal: false, vertical: true
                                            )
                                            .padding(.horizontal, 10).padding(.vertical, 8).frame(
                                                maxWidth: .infinity, alignment: .leading
                                            )
                                            .background(RoundedRectangle(cornerRadius: 9).fill(.white))
                                    }.buttonStyle(.plain)
                                }
                            }
                            if !watch.reviewingPast && row.alert {
                                HStack(spacing: 9) {
                                    if live && row.threadURL != nil && !row.writable {
                                        Button("Open in Codex") { watch.openThread(row) }
                                            .buttonStyle(ActionStyle(filled: true, small: true))
                                    }
                                    Button("Dismiss") { watch.choice(row, "dismissed") }
                                        .buttonStyle(ActionStyle(tint: .secondaryInk, small: true))
                                    if ["unfinished", "unverified", "idle"].contains(row.state) {
                                        Button("Mark complete") { watch.choice(row, "finished") }.buttonStyle(
                                            ActionStyle(small: true))
                                    }
                                }
                            }
                        }.padding(13).frame(maxWidth: .infinity, alignment: .leading)
                            .background(RoundedRectangle(cornerRadius: 14).fill(row.tint.opacity(0.08)))
                    }
                    if row.summary != row.question {
                        Card {
                            VStack(alignment: .leading, spacing: 7) {
                                LabelHeading(label: "Latest progress")
                                Text(row.summary).font(.system(size: 13.5)).lineSpacing(2.5)
                                    .fixedSize(horizontal: false, vertical: true).textSelection(.enabled)
                            }
                        }
                    }
                    if let why = row.decision, !why.isEmpty {
                        VStack(alignment: .leading, spacing: 6) {
                            LabelHeading(label: "Leo’s decision")
                            Text(why).font(.system(size: 13.5)).lineSpacing(2)
                                .fixedSize(horizontal: false, vertical: true).textSelection(.enabled)
                        }
                    }
                    if !row.isShell && (!row.intent.isEmpty || live) {
                        intent
                    }
                    if live {
                        HStack(spacing: 8) {
                            Button(watch.detail.isEmpty ? "Read latest" : "Refresh text") {
                                watch.command("read", ["id": row.id])
                            }.buttonStyle(ActionStyle(small: true))
                            if row.state == "idle" {
                                Button("Mark complete") { watch.choice(row, "finished") }
                                    .buttonStyle(ActionStyle(tint: .secondaryInk, small: true))
                            }
                            Spacer()
                            if !row.isShell {
                                Button(row.isPrivate == true ? "Resume review" : "Exclude from review") {
                                    watch.choice(row, "hidden", row.isPrivate != true)
                                }.buttonStyle(.plain).foregroundStyle(Color.secondaryInk).font(.leo(12, .semibold))
                            }
                        }
                        if !watch.detail.isEmpty {
                            Text(watch.detail).font(
                                .system(size: 12, design: row.kind == "tmux" ? .monospaced : .default)
                            )
                            .frame(maxWidth: .infinity, alignment: .leading).fixedSize(
                                horizontal: false, vertical: true
                            )
                            .textSelection(.enabled).padding(12).background(
                                RoundedRectangle(cornerRadius: 10).fill(Color.well))
                        }
                        if !row.canSend {
                            Label(
                                row.state == "approval"
                                    ? "Handle permissions in the original app."
                                    : "Open the original session to respond. Its input is unavailable.",
                                systemImage: "lock"
                            ).font(.leo(12.5)).foregroundStyle(Color.secondaryInk)
                        }
                    }
                }.scrollBody()
            }.scrollIndicators(.hidden)
            if live && row.canSend {
                Rule()
                Composer(watch: watch, target: row).padding(.horizontal, 18).padding(.vertical, 13)
            }
        }
    }
    var intent: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                LabelHeading(label: row.note?.isEmpty == false ? "Your instructions" : "Understood goal")
                if live {
                    Button(editing ? "Cancel" : "Set intent") {
                        note = row.note ?? ""
                        editing.toggle()
                    }.buttonStyle(.plain).font(.leo(12.5, .bold)).foregroundStyle(Color.greenInk)
                }
            }
            if editing {
                TextField("What should Leo remember for this session?", text: $note, axis: .vertical)
                    .textFieldStyle(.roundedBorder).lineLimit(2...6)
                Button("Save for this session") {
                    watch.choice(row, "note", note)
                    editing = false
                    watch.toast("Session intent saved")
                }.buttonStyle(ActionStyle(filled: true, small: true)).disabled(note.count > 900)
            } else {
                Text(row.intent.isEmpty ? "No goal recorded yet." : row.intent)
                    .font(.system(size: 13.5)).foregroundStyle(Color.secondaryInk).lineSpacing(2)
                    .fixedSize(horizontal: false, vertical: true).textSelection(.enabled)
            }
        }
    }
}
