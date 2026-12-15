import SwiftUI

struct WelcomeView: View {
    @ObservedObject var watch: Watch
    var body: some View {
        VStack(spacing: 0) {
            ScrollView {
                VStack(alignment: .leading, spacing: 17) {
                    HStack(spacing: 13) {
                        Lion(pose: 0, size: 64)
                        VStack(alignment: .leading, spacing: 4) {
                            Text("Meet Leo").font(.leo(22, .heavy))
                            Text("A second pair of eyes on your sessions.")
                                .font(.leo(13, .medium)).foregroundStyle(Color.secondaryInk)
                        }
                    }
                    if !watch.configError.isEmpty {
                        Text(watch.configError).foregroundStyle(Color.coral)
                    } else {
                        Text(
                            "When you turn Leo on, he sends short excerpts from active sessions to your signed-in Codex account. He can answer questions, assign follow-ups and approve a limited set of read-only diagnostics without asking you first."
                        )
                        .fixedSize(horizontal: false, vertical: true)
                        Text(
                            "Leo saves summaries and replies on this Mac. New sessions on enabled machines join automatically. Turn him off anytime with the power button."
                        )
                        .foregroundStyle(Color.secondaryInk).fixedSize(horizontal: false, vertical: true)
                        Card {
                            VStack(alignment: .leading, spacing: 10) {
                                HStack {
                                    LabelHeading(label: "Machines")
                                    Spacer()
                                    Button("Edit") { watch.navigate(.settings) }
                                        .buttonStyle(ActionStyle(small: true))
                                }
                                Text(
                                    watch.catalog.filter { watch.prefs.hosts.contains($0.id) }.map(\.name).joined(
                                        separator: ", ")
                                )
                                .font(.leo(14, .semibold))
                                Rule()
                                Text(
                                    "List open sessions to exclude any before review. This uses the selected machines without sending excerpts to the model."
                                )
                                .font(.leo(12.5, .medium)).foregroundStyle(Color.secondaryInk)
                                .fixedSize(horizontal: false, vertical: true)
                                Button(
                                    watch.discovering
                                        ? "Looking for sessions…"
                                        : watch.candidates == nil ? "Choose sessions" : "Refresh list"
                                ) {
                                    watch.discover()
                                }.buttonStyle(ActionStyle(small: true)).disabled(!watch.ready || watch.discovering)
                                if !watch.discoveryNotice.isEmpty {
                                    Text(watch.discoveryNotice).foregroundStyle(Color.coral)
                                }
                                if let rows = watch.candidates {
                                    if rows.isEmpty {
                                        Text("No open agent sessions found.").foregroundStyle(Color.secondaryInk)
                                    } else {
                                        LabelHeading(label: "Include in review")
                                        ForEach(rows) { row in
                                            Toggle(
                                                isOn: Binding(
                                                    get: { !row.excluded },
                                                    set: { include in
                                                        watch.command("exclude", ["id": row.id, "excluded": !include])
                                                    })
                                            ) {
                                                VStack(alignment: .leading, spacing: 2) {
                                                    Text(row.title).lineLimit(2).font(.leo(13, .semibold))
                                                    Text(row.machine + "  ·  " + row.tool).font(.leo(11.5, .medium))
                                                        .foregroundStyle(Color.secondaryInk)
                                                }
                                            }.toggleStyle(LeoSwitch())
                                        }
                                    }
                                }
                            }
                        }
                    }
                }.font(.system(size: 14)).lineSpacing(2).scrollBody()
            }
            Rule()
            HStack {
                Text("Off until you turn Leo on").font(.leo(12, .medium)).foregroundStyle(Color.secondaryInk)
                Spacer()
                Button("Turn Leo on") { watch.option("enabled", true, confirming: true) }
                    .buttonStyle(ActionStyle(filled: true)).disabled(
                        !watch.ready || watch.discovering || !watch.configError.isEmpty)
            }.padding(.horizontal, 18).padding(.vertical, 14)
        }
    }
}
