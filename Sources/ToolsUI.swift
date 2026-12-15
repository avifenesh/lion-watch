import AppKit
import ServiceManagement
import SwiftUI

struct ChatView: View {
    @ObservedObject var watch: Watch
    var body: some View {
        VStack(spacing: 0) {
            ScrollViewReader { scroll in
                ScrollView {
                    VStack(alignment: .leading, spacing: 12) {
                        if watch.chat.isEmpty {
                            EmptyState(
                                pose: watch.prefs.enabled ? 0 : 3, title: "What can I take care of?",
                                bodyText: "Ask about progress or GPUs. Name a session and tell me what to have it do.")
                            VStack(alignment: .leading, spacing: 9) {
                                ForEach(
                                    [
                                        "What’s waiting for me?", "Which GPUs are free?",
                                        "Has any session gone off task?",
                                    ], id: \.self
                                ) { prompt in
                                    Button {
                                        watch.drafts["leo"] = prompt
                                        watch.timerFocus = UUID()
                                    } label: {
                                        HStack {
                                            Text(prompt).font(.leo(13.5, .semibold))
                                            Spacer()
                                            Image(systemName: "arrow.up.left")
                                        }.padding(12).foregroundStyle(Color.greenInk)
                                            .background(
                                                RoundedRectangle(cornerRadius: 12).fill(Color.greenInk.opacity(0.07)))
                                    }.buttonStyle(.plain)
                                }
                            }
                        }
                        ForEach(watch.chat) { message in
                            let me = message.who == "You"
                            HStack(alignment: .bottom, spacing: 0) {
                                if me { Spacer(minLength: 34) }
                                VStack(alignment: .leading, spacing: 6) {
                                    Text(message.who + "  ·  " + dateLabel(message.at))
                                        .font(.leo(11.5, .bold)).foregroundStyle(me ? Color.mint : .greenInk)
                                    Text(message.body).font(.system(size: 13.5)).lineSpacing(2.5)
                                        .fixedSize(horizontal: false, vertical: true).textSelection(.enabled)
                                }
                                .foregroundStyle(me ? Color.white : .ink)
                                .padding(13)
                                .background(
                                    RoundedRectangle(cornerRadius: 16, style: .continuous).fill(me ? Color.pond : .well)
                                )
                                if !me { Spacer(minLength: 24) }
                            }
                        }
                        if let draft = watch.draft,
                            let target = watch.current?.sessions.first(where: { $0.id == draft.target })
                        {
                            Card {
                                VStack(alignment: .leading, spacing: 8) {
                                    LabelHeading(label: "Draft for " + target.title)
                                    Text(draft.text).font(.system(size: 13.5)).textSelection(.enabled)
                                    HStack {
                                        Button("Review draft") {
                                            watch.setDraft(draft.text, for: target, replace: true)
                                            watch.draft = nil
                                            watch.show(.status, target.id, focus: true)
                                        }.buttonStyle(ActionStyle(filled: true, small: true))
                                            .disabled(target.token != draft.token || !target.canSend)
                                        Button("Discard") { watch.draft = nil }
                                            .buttonStyle(ActionStyle(tint: .secondaryInk, small: true))
                                    }
                                    if target.token != draft.token {
                                        Text("Session changed. Request a new draft.").foregroundStyle(Color.amber)
                                    }
                                }
                            }
                        }
                        if watch.waiting {
                            HStack(spacing: 8) {
                                ProgressView().controlSize(.small)
                                Text("Checking your request…").font(.leo(12.5, .medium)).foregroundStyle(
                                    Color.secondaryInk)
                            }
                        }
                        Color.clear.frame(height: 1).id("end")
                    }.scrollBody()
                }.scrollIndicators(.hidden)
                    .onAppear { if !watch.chat.isEmpty { scroll.scrollTo("end", anchor: .bottom) } }
                    .onChange(of: watch.chat.last?.id) { _, _ in scroll.scrollTo("end", anchor: .bottom) }
            }
            Rule()
            Composer(watch: watch).padding(.horizontal, 18).padding(.vertical, 13)
        }
    }
}

struct HistoryView: View {
    @ObservedObject var watch: Watch
    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Picker("Activity", selection: $watch.deliveryLog) {
                Text("Saved checks").tag(false)
                Text("Messages sent").tag(true)
            }.pickerStyle(.segmented).labelsHidden().padding(.horizontal, 18).padding(.top, 14)
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 12) {
                    if watch.deliveryLog {
                        if watch.actions.isEmpty {
                            EmptyState(
                                pose: 0, title: "No messages sent",
                                bodyText: "Your replies and Leo’s decisions will appear here.")
                        }
                        ForEach(watch.actions) { action in
                            Card {
                                VStack(alignment: .leading, spacing: 7) {
                                    HStack {
                                        Text(action.title).font(.leo(14, .bold)).lineLimit(1)
                                        Spacer()
                                        CapsuleTag(
                                            title: action.status == "sent"
                                                ? (action.mode == "paste" ? "Pasted" : "Sent")
                                                : (action.status == "skipped" ? "Skipped" : "Verify"),
                                            color: action.status == "sent" ? .greenInk : .amber)
                                    }
                                    Text(action.message).font(.system(size: 13)).lineSpacing(2).textSelection(.enabled)
                                    if let reason = action.reason, !reason.isEmpty {
                                        Text(reason).font(.leo(12.5)).foregroundStyle(Color.secondaryInk)
                                    }
                                    Text(action.outcome).font(.leo(12.5)).foregroundStyle(Color.secondaryInk)
                                    Text(
                                        ([
                                            "answer": "Leo replied", "refocus": "Leo checked scope",
                                            "resume": "Leo delegated", "recover": "Leo followed up",
                                            "verify": "Leo checked completion", "delegate": "You delegated",
                                            "inspect": "Leo allowed one check",
                                            "manual": "You replied", "paste": "You pasted",
                                        ][action.mode] ?? action.mode)
                                            + "  ·  " + dateLabel(action.at, full: true)
                                    )
                                    .font(.leo(11.5, .medium)).foregroundStyle(Color.softInk)
                                }
                            }
                        }
                    } else {
                        if watch.history.isEmpty {
                            EmptyState(
                                pose: 1, title: "The first check is pending",
                                bodyText:
                                    "Every completed check saves the session summaries and hardware readings together.")
                        }
                        ForEach(watch.history) { check in
                            RowButton {
                                watch.command("load", ["id": check.id])
                            } content: {
                                HStack(spacing: 10) {
                                    Image(systemName: "clock.arrow.circlepath").font(.system(size: 15, weight: .medium))
                                        .foregroundStyle(Color.greenInk).frame(width: 30, height: 30)
                                        .background(Circle().fill(Color.greenInk.opacity(0.09)))
                                    VStack(alignment: .leading, spacing: 4) {
                                        Text(dateLabel(check.at, full: true)).font(.leo(13.5, .bold))
                                        Text("\(check.agents) sessions  ·  \(check.online) machines online")
                                            .font(.leo(12, .medium)).foregroundStyle(Color.secondaryInk)
                                    }
                                    Spacer()
                                    if check.attention > 0 {
                                        CapsuleTag(title: "\(check.attention)", color: .amber, icon: "bubble.left.fill")
                                    }
                                    Image(systemName: "chevron.right").font(.system(size: 10, weight: .bold))
                                        .foregroundStyle(Color.softInk)
                                }
                            }
                            Rule()
                        }
                        if !watch.history.isEmpty && watch.history.count.isMultiple(of: 60),
                            let last = watch.history.last
                        {
                            Button("Load older checks") { watch.command("history", ["before": last.id]) }
                                .buttonStyle(ActionStyle())
                        }
                    }
                }.scrollBody()
            }.scrollIndicators(.hidden)
        }
    }
}

struct PreferencesView: View {
    @ObservedObject var watch: Watch
    @State private var rules = ""
    @State private var interval = 120
    @State private var login = SMAppService.mainApp.status == .enabled
    @State private var edited = false
    @State private var custom = false
    let choices = [30, 60, 120, 300, 600, 900, 1800, 3600]
    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 15) {
                BackButton(text: "Status") { watch.navigate(.status) }
                HeaderText(title: "Settings", subtitle: "Leo stays above other windows. Drag the lion to move it.")
                Card {
                    VStack(spacing: 12) {
                        setting("Leo on duty", "enabled", watch.prefs.enabled)
                        Rule()
                        HStack {
                            Text("Check every").font(.leo(13.5, .semibold))
                            Spacer()
                            Picker(
                                "Check every",
                                selection: Binding(
                                    get: { custom ? 0 : watch.prefs.interval },
                                    set: { v in
                                        custom = v == 0
                                        if v != 0 {
                                            interval = v
                                            watch.option("interval", v)
                                        }
                                    })
                            ) {
                                ForEach(choices, id: \.self) { seconds in
                                    Text(intervalText(seconds)).tag(seconds)
                                }
                                Text("Custom…").tag(0)
                            }.tag("cadence").labelsHidden().frame(width: 155)
                        }
                        if custom {
                            HStack {
                                Stepper("\(interval) seconds", value: $interval, in: 30...3600, step: 5)
                                Spacer()
                                Button("Apply") {
                                    watch.option("interval", interval)
                                    watch.toast("Check interval updated")
                                }.buttonStyle(ActionStyle(small: true))
                            }
                        }
                        setting("Show questions beside Leo", "notify", watch.prefs.notify)
                        HStack {
                            Text("Widget size").font(.leo(13.5, .semibold))
                            Spacer()
                            Picker(
                                "Size",
                                selection: Binding(
                                    get: { watch.scale },
                                    set: { v in
                                        watch.scale = v
                                        UserDefaults.standard.set(v, forKey: "scale")
                                        watch.onScale?()
                                    })
                            ) {
                                Text("S").tag(0.85)
                                Text("M").tag(1.0)
                                Text("L").tag(1.2)
                            }.pickerStyle(.segmented).frame(width: 145).labelsHidden()
                        }
                        Toggle(
                            "Open at login",
                            isOn: Binding(
                                get: { login },
                                set: { enabled in
                                    do {
                                        if enabled {
                                            try SMAppService.mainApp.register()
                                        } else {
                                            try SMAppService.mainApp.unregister()
                                        }
                                        login = SMAppService.mainApp.status == .enabled
                                        if enabled && !login {
                                            watch.toast("Allow Leo in System Settings → Login Items.")
                                        }
                                    } catch { watch.warning = error.localizedDescription }
                                })
                        ).toggleStyle(LeoSwitch()).controlSize(.small).font(.leo(13.5, .semibold))
                    }
                }
                Card {
                    VStack(alignment: .leading, spacing: 11) {
                        LabelHeading(label: "How Leo works")
                        explanation(
                            "While on duty, Leo answers routine questions, delegates follow-ups and checks results. He asks you only for a decision he can’t make."
                        )
                        explanation(
                            "Short session excerpts and chat use your Codex plan. Exclude a session from its detail view. See what Leo did in History."
                        )
                    }
                }
                Card {
                    VStack(alignment: .leading, spacing: 9) {
                        LabelHeading(label: "My standing instructions")
                        TextField("For example, use English for reports.", text: $rules, axis: .vertical)
                            .textFieldStyle(.plain).font(.system(size: 13.5)).lineLimit(3...7)
                            .padding(10).background(RoundedRectangle(cornerRadius: 10).fill(Color.well))
                            .onChange(of: rules) { _, v in edited = v != watch.prefs.rules }
                        HStack {
                            Text("For one task, use Set intent in its session.")
                                .font(.leo(11.5, .medium)).foregroundStyle(Color.softInk)
                            Spacer()
                            Button("Save") {
                                watch.option("rules", rules)
                                watch.toast("Instructions saved")
                                edited = false
                            }.buttonStyle(ActionStyle(filled: true, small: true)).disabled(
                                !edited || rules.count > 1800)
                        }
                    }
                }
                Card {
                    VStack(alignment: .leading, spacing: 10) {
                        LabelHeading(label: "Machines")
                        ForEach(watch.catalog) { choice in
                            let host = choice.id
                            Toggle(
                                choice.name,
                                isOn: Binding(
                                    get: { watch.prefs.hosts.contains(host) },
                                    set: { active in
                                        var hosts = Set(watch.prefs.hosts)
                                        if active { hosts.insert(host) } else { hosts.remove(host) }
                                        watch.option("hosts", Array(hosts))
                                    })
                            ).toggleStyle(LeoSwitch()).controlSize(.small)
                                .font(.leo(13, .medium)).disabled(choice.local)
                        }
                        explanation(
                            "Add SSH aliases to machines.json in the data folder, then restart Leo. Only enable machines you trust."
                        )
                    }
                }
                explanation(
                    "Saved locally for up to 14 days or 10,000 checks. The delivery log keeps 30 days. Turning Leo off stops monitoring and replies."
                )
                HStack {
                    Button("Open data folder") {
                        NSWorkspace.shared.open(
                            FileManager.default.homeDirectoryForCurrentUser
                                .appendingPathComponent("Library/Application Support/Leo"))
                    }.buttonStyle(ActionStyle(tint: .secondaryInk, small: true))
                    Spacer()
                    Button("Quit Leo") { NSApp.terminate(nil) }
                        .buttonStyle(ActionStyle(tint: .coral, small: true))
                }
            }.scrollBody()
        }.scrollIndicators(.hidden)
            .onAppear {
                rules = watch.prefs.rules
                interval = watch.prefs.interval
                custom = !choices.contains(interval)
            }
    }
    func intervalText(_ v: Int) -> String {
        if v == 30 { return "30 seconds" }
        if v == 3600 { return "1 hour" }
        return "\(v / 60) minute" + (v == 60 ? "" : "s")
    }
    func explanation(_ text: String) -> some View {
        Text(text).font(.leo(12.5)).foregroundStyle(Color.secondaryInk).lineSpacing(1.5)
            .fixedSize(horizontal: false, vertical: true)
    }
    func setting(_ title: String, _ key: String, _ value: Bool) -> some View {
        Toggle(title, isOn: Binding(get: { value }, set: { watch.option(key, $0) }))
            .toggleStyle(LeoSwitch()).controlSize(.small).font(.leo(13.5, .semibold))
    }
}
