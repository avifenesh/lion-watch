import AppKit
import SwiftUI

struct HostChoice: Decodable, Identifiable {
    let id, name: String
    let local: Bool
}

struct Candidate: Decodable, Identifiable {
    let id, title, tool, machine: String
    let excluded: Bool
}

struct Preferences: Decodable {
    var enabled = false
    var interval = 120
    var notify = true
    var rules = ""
    var hosts = ["local"]
}

struct Session: Decodable, Identifiable {
    let id, host, tool, title, kind, state, summary, intent, token, version: String
    let pane, socket, note, question, location, alertKey, decision, hostName: String?
    let local: Bool?
    let options: [String]?
    let updated: Int
    let alert, writable, assessed: Bool
    let stale, pasteOnly, child, running: Bool?
    let isPrivate: Bool?
    let terminals, queued: Int?
    enum CodingKeys: String, CodingKey {
        case id, host, tool, title, kind, state, summary, intent, token, version
        case pane, socket, note, question, location, alertKey, options, decision, hostName, local
        case updated, alert, writable, assessed, stale, pasteOnly, child, running, terminals, queued
        case isPrivate = "private"
    }
    var machine: String { hostName ?? host }
    var isShell: Bool { state == "terminal" || pasteOnly == true }
    var appName: String {
        [
            "agy": "Antigravity", "opencode": "OpenCode", "claude": "Claude", "codex": "Codex",
            "gemini": "Gemini", "aider": "Aider",
        ][tool] ?? tool
    }
    var label: String {
        if state == "question" && !alert { return "Question" }
        return [
            "question": "Needs you", "approval": "Permission", "done": "Finished", "unverified": "Check result",
            "idle": "Idle", "error": "Failed", "unfinished": "Unfinished", "drift": "Off task", "terminal": "Terminal",
            "quiet": "Quiet", "offline": "Last seen",
        ][state] ?? state.capitalized
    }
    var detailLabel: String {
        [machine, appName, pane, child == true ? "Subtask" : nil].compactMap { $0 }.joined(separator: "  ·  ")
    }
    var canSend: Bool { (writable || pasteOnly == true) && stale != true }
    var threadURL: URL? {
        let prefix = host + ":codex:"
        guard local == true, kind == "codex", stale != true, id.hasPrefix(prefix),
            let thread = UUID(uuidString: String(id.dropFirst(prefix.count)))
        else { return nil }
        return URL(string: "codex://threads/" + thread.uuidString.lowercased())
    }
    var replyContext: String { token + "\n" + (question ?? "") }
}

struct Reservation: Decodable {
    let owner: String
    let purpose, pid, source: String?
    let expires, since: Int?
}

struct GPUProcess: Decodable {
    let name: String
    let pid: Int
    let memory, gpuMS: Double?
}

struct GPU: Decodable, Identifiable {
    let index: Int
    let name, activity: String
    let util, memoryUsed, memoryTotal, temperature, watts, limit, fan, clock: Double?
    let shared, leaseKnown: Bool
    let integrated: Bool?
    let lease: Reservation?
    let waiters: [Reservation]
    let processes: [GPUProcess]
    var id: Int { index }
    var shortName: String {
        name.replacingOccurrences(of: "NVIDIA ", with: "")
            .replacingOccurrences(of: "GeForce ", with: "")
            .replacingOccurrences(of: " Laptop GPU", with: "")
            .replacingOccurrences(of: " Blackwell Max-Q Workstation Edition", with: "")
            .replacingOccurrences(of: "Apple ", with: "")
    }
}

struct Machine: Decodable, Identifiable {
    let host: String
    let hostName: String?
    let local: Bool?
    let online: Bool
    let sampled: Int
    let cpu, cpuWatts, cpuTemp, memoryUsed, memoryTotal, aneWatts, systemWatts, computeWatts, fanRPM: Double?
    let diskFree, diskTotal, load: Double?
    let cores: Int?
    let thermal, cpuName, platform, error, tempLabel: String?
    let gpus: [GPU]
    let containers: [String]?
    var id: String { host }
    var name: String { hostName ?? host }
    var symbol: String {
        if local == true { return "macbook" }
        if gpus.contains(where: { $0.name.contains("Laptop") }) { return "laptopcomputer" }
        return gpus.count > 1 ? "desktopcomputer" : "externaldrive"
    }
    var leased: Int { gpus.filter { $0.lease != nil }.count }
    var waiting: Int { gpus.map { $0.waiters.count }.reduce(0, +) }
    var gpuWatts: Double? {
        let discrete = gpus.filter { $0.integrated != true }
        let list = discrete.compactMap(\.watts)
        return !list.isEmpty && list.count == discrete.count ? list.reduce(0, +) : nil
    }
}

struct Check: Decodable, Identifiable {
    let id, checked, started, duration, reviewed: Int
    let sessions: [Session]
    let machines: [Machine]
    let notices: [String]
    let model: String
    var alerts: [Session] { sessions.filter(\.alert) }
    var agents: [Session] { sessions.filter { !$0.isShell } }
    var online: Int { machines.filter(\.online).count }
    var gpus: [GPU] { machines.flatMap(\.gpus) }
}
struct HistoryItem: Decodable, Identifiable { let id, at, agents, attention, online: Int }
struct Delivery: Decodable, Identifiable {
    let id, target, mode, status, title, message, outcome: String
    let reason: String?
    let at: Int
}
struct ChatMessage: Decodable, Identifiable {
    let id, at: Int
    let who, body: String
}
struct Draft: Decodable { let target, text, token: String }
struct Event: Decodable {
    let type: String
    let phase, message, target, error, detail, op: String?
    let snapshot: Check?
    let prefs: Preferences?
    let catalog: [HostChoice]?
    let candidates: [Candidate]?
    let configError: String?
    let activated: Bool?
    let history: [HistoryItem]?
    let actions: [Delivery]?
    let chat: [ChatMessage]?
    let draft: Draft?
    let next: Int?
}

enum SectionTab: String, CaseIterable, Identifiable {
    case status = "Status"
    case machines = "Machines"
    case history = "History"
    case chat = "Chat"
    case settings = "Settings"
    var id: String { rawValue }
    var icon: String {
        switch self {
        case .status: return "list.bullet"
        case .machines: return "cpu"
        case .history: return "clock.arrow.circlepath"
        case .chat: return "bubble.left"
        case .settings: return "slider.horizontal.3"
        }
    }
}

func age(_ stamp: Int?, at date: Date = Date()) -> String {
    guard let stamp, stamp > 0 else { return "—" }
    return duration(Int(date.timeIntervalSince1970) - stamp)
}
func duration(_ seconds: Int) -> String {
    switch seconds {
    case ..<0: return "0s"
    case 0..<60: return "\(seconds)s"
    case 60..<3600: return "\(seconds / 60)m"
    case 3600..<86400: return "\(seconds / 3600)h \(seconds % 3600 / 60)m"
    default: return "\(seconds / 86400)d"
    }
}
func dateLabel(_ stamp: Int, full: Bool = false) -> String {
    let date = Date(timeIntervalSince1970: Double(stamp))
    return date.formatted(date: full ? .abbreviated : .omitted, time: .standard)
}
func unit(_ value: Double?, _ suffix: String = "", digits: Int = 0) -> String {
    guard let value, value.isFinite else { return "—" }
    return String(format: "%.\(digits)f", value) + suffix
}
func gib(_ mib: Double?) -> String { unit(mib.map { $0 / 1024 }, " GB", digits: 1) }
func watts(_ value: Double?) -> String {
    unit(value, " W", digits: (value ?? 0) >= 100 ? 0 : (value ?? 0) >= 1 ? 1 : 2)
}
func percent(_ value: Double?) -> String { unit(value, "%") }

final class Bridge {
    private var process: Process?
    private var writer: FileHandle?
    private var started = UUID()
    private var finished = false
    private let io = DispatchQueue(label: "com.avifenesh.leo.input")
    var onData: ((Event) -> Void)?
    var onError: ((String) -> Void)?
    func start() {
        guard let base = Bundle.main.resourceURL else { return }
        let child = Process()
        let input = Pipe()
        let stdout = Pipe()
        let run = UUID()
        started = run
        child.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
        child.arguments = ["-EsBu", base.appendingPathComponent("Backend/service.py").path]
        child.standardInput = input
        child.standardOutput = stdout
        child.standardError = FileHandle.nullDevice
        child.environment = ProcessInfo.processInfo.environment.filter {
            ["HOME", "USER", "TMPDIR", "LOGNAME", "LANG", "SSH_AUTH_SOCK", "PATH"].contains($0.key)
        }
        child.currentDirectoryURL = base
        do {
            try child.run()
            self.writer = input.fileHandleForWriting
            process = child
        } catch {
            onError?("Couldn’t start the monitoring service. \(error.localizedDescription)")
            return
        }
        DispatchQueue.global(qos: .utility).async { [weak self] in
            var buffer = Data()
            let decoder = JSONDecoder()
            let handle = stdout.fileHandleForReading
            while true {
                let data = handle.availableData
                if data.isEmpty { break }
                buffer.append(data)
                while let pos = buffer.firstIndex(of: 10) {
                    let frame = Data(buffer[..<pos])
                    buffer.removeSubrange(...pos)
                    do {
                        let event = try decoder.decode(Event.self, from: frame)
                        DispatchQueue.main.async { [weak self] in
                            guard let self, self.started == run else { return }
                            self.onData?(event)
                        }
                    } catch {
                        DispatchQueue.main.async { [weak self] in
                            self?.onError?("Leo couldn’t read a status update.")
                        }
                    }
                }
            }
            child.waitUntilExit()
            DispatchQueue.main.async { [weak self] in
                guard let self, self.started == run, !self.finished else { return }
                self.writer = nil
                self.process = nil
                self.onError?(
                    child.terminationStatus == 2 ? "Leo is already running." : "Monitor disconnected. Reconnecting…")
                if child.terminationStatus != 2 {
                    DispatchQueue.main.asyncAfter(deadline: .now() + 6) { [weak self] in
                        guard let self, !self.finished else { return }
                        self.start()
                    }
                }
            }
        }
    }
    func send(_ command: [String: Any]) {
        guard let writer, var data = try? JSONSerialization.data(withJSONObject: command) else {
            onError?("Monitor unavailable. Nothing sent.")
            return
        }
        data.append(10)
        let bytes = data
        io.async { [weak self] in
            do { try writer.write(contentsOf: bytes) } catch {
                DispatchQueue.main.async { self?.onError?("Connection lost. Verify the session before retrying.") }
            }
        }
    }
    func stop() {
        finished = true
        if let writer {
            try? writer.write(contentsOf: Data("{\"op\":\"quit\"}\n".utf8))
            try? writer.close()
        }
        writer = nil
    }
}

final class Watch: ObservableObject {
    @Published var prefs = Preferences()
    @Published var catalog: [HostChoice] = []
    @Published var activated = false
    @Published var candidates: [Candidate]?
    @Published var discovering = false
    @Published var configError = ""
    @Published var discoveryNotice = ""
    @Published var current: Check?
    @Published var past: Check?
    @Published var phase = ""
    @Published var next = 0
    @Published var history: [HistoryItem] = []
    @Published var actions: [Delivery] = []
    @Published var chat: [ChatMessage] = []
    @Published var draft: Draft?
    @Published var section: SectionTab = .status
    @Published var selectedSession: String?
    @Published var selectedMachine: String?
    @Published var detail = ""
    @Published var flash: String?
    @Published var warning: String?
    @Published var waiting = false
    @Published var ready = false
    @Published var drafts: [String: String] = [:]
    @Published var timerFocus = UUID()
    @Published var noticeTarget: String?
    @Published var panelOpen = false
    @Published var deliveryLog = false
    @Published private var draftContexts: [String: String] = [:]
    @Published var scale: Double = (UserDefaults.standard.object(forKey: "scale") as? Double) ?? 1
    let bridge = Bridge()
    var onRequest: ((SectionTab, String?, Bool) -> Void)?
    var onClose: (() -> Void)?
    var onNotice: ((Session?) -> Void)?
    var onRefresh: (() -> Void)?
    var onScale: (() -> Void)?
    private var lastAlertKeys = Set<String>()
    private var pendingEnabled: Bool?
    private var restoringHolds = true
    private var pendingText: (target: String, text: String)?
    var preview = false
    var shown: Check? { past ?? current }
    var reviewingPast: Bool { past != nil }
    var selected: Session? { shown?.sessions.first { $0.id == selectedSession } }
    var machine: Machine? { shown?.machines.first { $0.host == selectedMachine } }
    var prompt: Session? { current?.alerts.first { $0.id == noticeTarget } }
    var isBusy: Bool { !phase.isEmpty }
    var alerts: [Session] { prefs.enabled ? current?.alerts ?? [] : [] }
    var status: String {
        if !prefs.enabled { return "Off" }
        if !ready { return "Starting" }
        if waiting { return "Thinking" }
        if isBusy { return "Checking" }
        if !alerts.isEmpty { return "\(alerts.count) question\(alerts.count == 1 ? "" : "s")" }
        if warning != nil { return "Check Leo" }
        if current?.notices.contains(where: { $0.contains("Local status only. Codex") }) == true { return "Retrying" }
        return "On duty"
    }
    var pose: Int {
        if !prefs.enabled { return 3 }
        if isBusy || waiting || !ready { return 1 }
        return alerts.isEmpty ? 0 : 2
    }
    func start() {
        bridge.onData = { [weak self] msg in self?.update(msg) }
        bridge.onError = { [weak self] reason in
            self?.phase = ""
            self?.warning = reason
            self?.waiting = false
            self?.discovering = false
            self?.pendingEnabled = nil
            self?.pendingText = nil
            self?.restoringHolds = true
            self?.onRefresh?()
        }
        bridge.start()
    }
    func update(_ e: Event) {
        switch e.type {
        case "scope":
            candidates = e.candidates
            discovering = false
            if let message = e.message { discoveryNotice = message }
        case "state":
            if let list = e.catalog { catalog = list }
            if let confirmed = e.activated { activated = confirmed }
            configError = e.configError ?? ""
            if let p = e.prefs {
                if p.hosts != prefs.hosts || p.enabled {
                    candidates = nil
                    discovering = false
                    discoveryNotice = ""
                }
                prefs = p
                if let pendingEnabled {
                    if p.enabled == pendingEnabled { self.pendingEnabled = nil } else { prefs.enabled = pendingEnabled }
                }
            }
            current = e.snapshot
            phase = prefs.enabled ? e.phase ?? "" : ""
            history = e.history ?? []
            actions = e.actions ?? []
            chat = e.chat ?? []
            next = e.next ?? 0
            let booting = !ready
            ready = true
            if restoringHolds {
                for key in draftContexts.keys { command("hold", ["id": key, "active": true]) }
                restoringHolds = false
            }
            let ids = Set(alerts.compactMap(\.alertKey))
            if !booting, prefs.enabled, prefs.notify, !panelOpen, prompt == nil,
                let new = alerts.first(where: { !lastAlertKeys.contains($0.alertKey ?? "") })
            {
                noticeTarget = new.id
                onNotice?(new)
            } else if prompt == nil || !prefs.enabled || !prefs.notify {
                noticeTarget = nil
                onNotice?(nil)
            }
            lastAlertKeys = ids
            if warning?.contains("Reconnecting") == true { warning = nil }
        case "phase": if prefs.enabled { phase = e.phase ?? "" }
        case "detail":
            if selectedSession == e.target { detail = e.detail ?? "" }
        case "sent":
            finishInput()
            dismissNotice()
            toast(e.message ?? "Sent")
        case "answer":
            finishInput()
            chat = e.chat ?? chat
            draft = e.draft
        case "past":
            past = e.snapshot
            if past != nil { navigate(.status) }
        case "history":
            if let more = e.history { history += more }
        case "error":
            if e.op == "chat" || e.op == "send" || e.op == nil {
                waiting = false
                pendingText = nil
            }
            if e.op == "prefs" {
                if let attempted = pendingEnabled { prefs.enabled = !attempted }
                pendingEnabled = nil
            }
            discovering = false
            warning = e.error
            phase = ""
        default: break
        }
        onRefresh?()
    }
    func show(_ tab: SectionTab, _ session: String? = nil, focus: Bool = false) {
        past = nil
        navigate(tab, session)
        dismissNotice()
        onRequest?(tab, session, focus)
    }
    func openThread(_ session: Session) {
        guard !reviewingPast, let url = session.threadURL else { return }
        guard NSWorkspace.shared.open(url) else {
            warning = "Couldn’t open the local Codex chat."
            return
        }
        dismissNotice()
        close()
    }
    func navigate(_ tab: SectionTab, _ session: String? = nil) {
        section = tab
        selectedSession = session
        selectedMachine = nil
        detail = ""
    }
    func close() { onClose?() }
    func dismissNotice() {
        noticeTarget = nil
        onNotice?(nil)
    }
    func command(_ op: String, _ args: [String: Any] = [:]) {
        if preview { return }
        bridge.send(args.merging(["op": op]) { _, v in v })
    }
    func discover() {
        guard !discovering, !prefs.enabled, ready, configError.isEmpty else { return }
        discovering = true
        discoveryNotice = ""
        command("discover")
    }

    func option(_ key: String, _ value: Any, confirming: Bool = false) {
        if key == "enabled", let enabled = value as? Bool {
            if enabled && ((!activated && !confirming) || !configError.isEmpty) {
                show(.status)
                return
            }
            if !preview { pendingEnabled = enabled }
            prefs.enabled = enabled
            if !enabled {
                phase = ""
                detail = ""
                waiting = false
                pendingText = nil
                dismissNotice()
            }
        }
        command("prefs", ["values": [key: value]])
        onRefresh?()
    }
    func refresh() {
        if !isBusy && prefs.enabled {
            warning = nil
            phase = "Checking machines"
            command("check")
        }
    }
    func choice(_ row: Session, _ key: String, _ value: Any = true) {
        command("choice", ["id": row.id, "token": row.token, "key": key, "value": value])
        if key == "dismissed" || key == "finished" { dismissNotice() }
    }
    func setDraft(_ text: String, for row: Session?, replace: Bool = false) {
        let target = row?.id ?? "leo"
        drafts[target] = text
        guard let row else { return }
        if text.isEmpty {
            if draftContexts.removeValue(forKey: target) != nil {
                command("hold", ["id": target, "active": false])
            }
        } else if draftContexts[target] == nil || replace {
            draftContexts[target] = row.replyContext
            command("hold", ["id": target, "active": true])
        }
    }
    func contextChanged(_ row: Session?) -> Bool {
        guard let row, let context = draftContexts[row.id] else { return false }
        return context != row.replyContext
    }
    func keepDraft(for row: Session) {
        draftContexts[row.id] = row.replyContext
    }
    func send(_ row: Session?) {
        let target = row?.id ?? "leo"
        let text = (drafts[target] ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        guard !waiting, !text.isEmpty, prefs.enabled, !contextChanged(row),
            row?.canSend ?? true, !reviewingPast
        else { return }
        warning = nil
        pendingText = (target, text)
        waiting = true
        if let row {
            command(
                "send",
                [
                    "id": row.id, "token": row.token, "text": text, "request": UUID().uuidString,
                    "paste": row.pasteOnly == true,
                ])
        } else {
            command("chat", ["text": text])
        }
    }
    func finishInput() {
        if let pendingText {
            let target = pendingText.target
            if drafts[target]?.trimmingCharacters(in: .whitespacesAndNewlines) == pendingText.text {
                drafts[target] = ""
                draftContexts.removeValue(forKey: target)
                if target != "leo" { command("hold", ["id": target, "active": false]) }
            } else if target != "leo", draftContexts[target] != nil {
                command("hold", ["id": target, "active": true])
            }
        }
        pendingText = nil
        waiting = false
    }
    func toast(_ text: String) {
        flash = text
        DispatchQueue.main.asyncAfter(deadline: .now() + 4) { [weak self] in
            if self?.flash == text { self?.flash = nil }
        }
    }
}
