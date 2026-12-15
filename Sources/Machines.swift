import SwiftUI

struct MachineList: View {
    @ObservedObject var watch: Watch
    var body: some View {
        ScrollView {
            if let snap = watch.shown {
                VStack(alignment: .leading, spacing: 13) {
                    HStack(spacing: 0) {
                        tally("\(snap.online)/\(snap.machines.count)", "Online", .ink)
                        tally("\(snap.gpus.filter { $0.activity == "Active" }.count)", "Active GPUs", .greenInk)
                        tally("\(snap.gpus.filter { $0.lease != nil }.count)", "Leased", .violet)
                        tally("\(snap.gpus.map { $0.waiters.count }.reduce(0,+))", "Queued", .blueInk)
                    }.padding(.vertical, 9)
                        .background(RoundedRectangle(cornerRadius: 14).fill(Color.well))
                    VStack(spacing: 7) {
                        ForEach(snap.machines) { device in
                            Card(pad: 10) {
                                RowButton {
                                    watch.selectedMachine = device.host
                                } content: {
                                    MachineRow(device: device)
                                }
                            }
                        }
                    }
                    Text(
                        "Activity and reservations can overlap. Resident means a process is holding GPU resources with little or no measured activity."
                    )
                    .font(.leo(12)).lineSpacing(1.5).foregroundStyle(Color.softInk)
                }.scrollBody()
            } else {
                EmptyState(
                    pose: watch.pose, title: "No hardware samples yet",
                    bodyText: "Machines will appear after the first check.")
            }
        }.scrollIndicators(.hidden)
    }
    func tally(_ number: String, _ label: String, _ color: Color) -> some View {
        VStack(spacing: 3) {
            Text(number).font(.leo(20, .bold)).monospacedDigit().foregroundStyle(color)
            Text(label).font(.leo(11.5, .semibold)).foregroundStyle(Color.secondaryInk)
        }.frame(maxWidth: .infinity)
    }
}

struct MachineRow: View {
    let device: Machine
    var body: some View {
        VStack(alignment: .leading, spacing: 9) {
            HStack(spacing: 7) {
                Image(systemName: device.symbol).font(.system(size: 15.5, weight: .medium))
                    .foregroundStyle(device.online ? Color.greenInk : .softInk).frame(width: 20)
                Text(device.name).font(.leo(15, .bold)).lineLimit(1)
                if device.leased > 0 {
                    CapsuleTag(
                        title: device.gpus.count > 1 ? "\(device.leased) leased" : "Leased", color: .violet,
                        icon: "lock.fill")
                } else if !device.online {
                    CapsuleTag(title: "Offline", color: .secondaryInk)
                }
                if device.waiting > 0 {
                    Text("\(device.waiting) waiting").font(.leo(11.5, .semibold)).foregroundStyle(Color.blueInk)
                }
                Spacer(minLength: 2)
                if device.online {
                    Text("CPU " + percent(device.cpu)).font(.leo(12, .semibold)).monospacedDigit()
                        .foregroundStyle(Color.secondaryInk)
                }
                Image(systemName: "chevron.right").font(.system(size: 10, weight: .bold)).foregroundStyle(Color.softInk)
            }
            if device.online {
                if device.gpus.isEmpty {
                    Text("No GPU reading").font(.leo(12.5)).foregroundStyle(Color.secondaryInk)
                } else if device.gpus.count == 1, let gpu = device.gpus.first {
                    HStack(spacing: 8) {
                        Text(gpu.shortName).font(.leo(12.5, .medium)).lineLimit(1)
                            .foregroundStyle(Color.secondaryInk)
                        Spacer(minLength: 0)
                        Text(gpu.activity).font(.leo(12, .semibold)).foregroundStyle(gpu.tint)
                        Meter(value: gpu.util, tint: gpu.tint).frame(width: 62)
                        Text(percent(gpu.util)).font(.leo(13, .bold)).monospacedDigit()
                            .frame(width: 40, alignment: .trailing)
                    }
                } else {
                    HStack(spacing: 12) {
                        ForEach(device.gpus) { gpu in
                            VStack(spacing: 5) {
                                HStack(spacing: 3) {
                                    Text(
                                        device.gpus.count == 2
                                            ? (gpu.integrated == true ? "Intel" : gpu.shortName) : "#\(gpu.index)"
                                    ).font(.leo(11, .medium)).lineLimit(1).foregroundStyle(Color.secondaryInk)
                                    if gpu.lease != nil {
                                        Image(systemName: "lock.fill").font(.system(size: 8)).foregroundStyle(
                                            Color.violet)
                                    }
                                    Spacer(minLength: 0)
                                    Text(percent(gpu.util)).font(.leo(12.5, .bold)).monospacedDigit()
                                }
                                Meter(value: gpu.util, tint: gpu.tint)
                            }.frame(maxWidth: .infinity)
                        }
                    }
                }
            } else {
                Text(device.error ?? "Could not contact this machine").font(.leo(12.5)).foregroundStyle(
                    Color.secondaryInk)
            }
        }
    }
}

struct Metric: View {
    let label: String
    let value: String
    var subtitle: String? = nil
    var tint: Color = .ink
    var body: some View {
        VStack(alignment: .leading, spacing: 3) {
            Text(label).font(.leo(11.5, .medium)).foregroundStyle(Color.secondaryInk).lineLimit(1)
            Text(value).font(.leo(17.5, .bold)).monospacedDigit().foregroundStyle(tint)
                .lineLimit(1).minimumScaleFactor(0.75)
            if let subtitle {
                Text(subtitle).font(.leo(11, .medium)).foregroundStyle(Color.softInk).lineLimit(1).minimumScaleFactor(
                    0.75)
            }
        }.frame(maxWidth: .infinity, alignment: .leading)
    }
}

struct MachineDetail: View {
    @ObservedObject var watch: Watch
    var machine: Machine
    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                BackButton(text: "All machines") { watch.navigate(.machines) }
                HStack(alignment: .center) {
                    HeaderText(
                        title: machine.name,
                        subtitle: machine.online
                            ? [machine.cpuName, machine.cores.map { "\($0) cores" }].compactMap { $0 }.joined(
                                separator: " · ") : "Unavailable at the last check")
                    Spacer(minLength: 0)
                    CapsuleTag(
                        title: machine.online ? "Online" : "Offline",
                        color: machine.online ? .greenInk : .secondaryInk, icon: "circle.fill")
                }
                if machine.online {
                    stats
                    if !machine.gpus.isEmpty {
                        LabelHeading(
                            label: machine.gpus.count > 1 ? "Graphics processors" : "Graphics processor",
                            amount: machine.gpus.count > 1 ? "\(machine.gpus.count)" : nil)
                        ForEach(machine.gpus) { gpu in
                            GPUCard(gpu: gpu, multiple: machine.gpus.count > 1, time: machine.sampled)
                        }
                    } else {
                        Text("No GPU data returned by this machine.").foregroundStyle(Color.secondaryInk)
                    }
                    if let containers = machine.containers, !containers.isEmpty {
                        Card {
                            VStack(alignment: .leading, spacing: 7) {
                                LabelHeading(label: "Running containers")
                                ForEach(containers, id: \.self) { name in
                                    Text(name).font(.system(size: 12, design: .monospaced)).lineLimit(2)
                                        .textSelection(.enabled)
                                }
                            }
                        }
                    }
                    if let rows = watch.shown?.sessions.filter({ $0.host == machine.host && $0.stale != true }),
                        !rows.isEmpty
                    {
                        Card {
                            VStack(spacing: 10) {
                                LabelHeading(label: "On this machine", amount: "\(rows.count)")
                                ForEach(rows) { row in
                                    RowButton {
                                        watch.navigate(.status, row.id)
                                    } content: {
                                        HStack {
                                            Text(row.title).lineLimit(1).font(.leo(13, .semibold))
                                            Spacer()
                                            CapsuleTag(title: row.label, color: row.tint)
                                        }
                                    }
                                }
                            }
                        }
                    }
                } else {
                    EmptyState(
                        pose: 3, title: machine.error ?? "No connection",
                        bodyText: "No current usage or lease data. Leo will try again on the next check.")
                }
                Text(
                    "Sampled " + dateLabel(machine.sampled, full: true)
                        + (machine.online ? "  ·  A dash means a sensor was unavailable." : "")
                )
                .font(.leo(12)).foregroundStyle(Color.softInk).fixedSize(horizontal: false, vertical: true)
            }.scrollBody()
        }.scrollIndicators(.hidden)
    }

    var stats: some View {
        Card {
            VStack(alignment: .leading, spacing: 12) {
                HStack(spacing: 10) {
                    Metric(label: "CPU load", value: percent(machine.cpu))
                    Metric(label: machine.tempLabel ?? "Thermal", value: unit(machine.cpuTemp, "°C", digits: 1))
                    if let compute = machine.computeWatts {
                        Metric(label: "CPU + GPU + CV", value: watts(compute))
                    } else {
                        Metric(label: "CPU power", value: watts(machine.cpuWatts))
                    }
                    if machine.systemWatts != nil {
                        Metric(label: "System", value: watts(machine.systemWatts))
                    } else {
                        Metric(
                            label: machine.gpus.contains { $0.integrated == true } ? "Discrete GPU" : "GPU power",
                            value: watts(machine.gpuWatts))
                    }
                }
                Meter(value: machine.cpu)
                Rule()
                HStack {
                    Text("Memory").font(.leo(13, .semibold))
                    Spacer()
                    Text(gib(machine.memoryUsed) + " / " + gib(machine.memoryTotal)).font(.leo(13, .medium))
                        .foregroundStyle(Color.secondaryInk).monospacedDigit()
                }
                if let used = machine.memoryUsed, let total = machine.memoryTotal, total > 0 {
                    Meter(value: used / total * 100, tint: .blueInk)
                }
                HStack(spacing: 8) {
                    if let temp = machine.thermal {
                        Text("Thermal · " + temp)
                    }
                    if let rpm = machine.fanRPM {
                        Text(unit(rpm, " rpm"))
                    }
                    Spacer(minLength: 0)
                    Text(unit(machine.diskFree, " GB") + " free")
                }.font(.leo(12, .medium)).foregroundStyle(Color.secondaryInk)
            }
        }
    }
}

struct GPUCard: View {
    let gpu: GPU
    let multiple: Bool
    let time: Int
    @State private var expanded = false
    var body: some View {
        Card {
            VStack(alignment: .leading, spacing: 11) {
                HStack(spacing: 6) {
                    Text((multiple ? "#\(gpu.index)  " : "") + gpu.shortName)
                        .font(.leo(14.5, .bold)).lineLimit(1).minimumScaleFactor(0.83)
                    Spacer(minLength: 0)
                    CapsuleTag(title: gpu.activity, color: gpu.tint)
                    if gpu.lease != nil {
                        CapsuleTag(title: "Leased", color: .violet, icon: "lock.fill")
                    }
                }
                HStack(spacing: 8) {
                    Metric(
                        label: gpu.integrated == true ? "Peak engine" : "GPU load", value: percent(gpu.util),
                        tint: .greenInk)
                    Metric(label: "Temperature", value: unit(gpu.temperature, "°C", digits: 1))
                    Metric(label: "Power", value: watts(gpu.watts))
                    if gpu.limit != nil {
                        Metric(label: "Power limit", value: watts(gpu.limit))
                    } else if let clock = gpu.clock {
                        Metric(label: "Clock", value: unit(clock, " MHz"))
                    }
                }
                Meter(value: gpu.util)
                HStack {
                    if let used = gpu.memoryUsed, let total = gpu.memoryTotal {
                        Text("VRAM  " + gib(used) + " / " + gib(total))
                    } else if gpu.shared {
                        Text("Shared system memory")
                    }
                    Spacer()
                    if let fan = gpu.fan { Text("Fan " + percent(fan)) }
                }.font(.leo(12, .medium)).foregroundStyle(Color.secondaryInk)
                Rule()
                if let owner = gpu.lease {
                    HStack {
                        Label(owner.owner, systemImage: "lock.fill").font(.leo(13, .bold)).foregroundStyle(Color.violet)
                        Spacer()
                        if let expiry = owner.expires {
                            Text(duration(max(0, expiry - time)) + " left at check")
                                .font(.leo(11.5, .semibold)).foregroundStyle(Color.softInk)
                        } else if let source = owner.source {
                            Text(source).font(.leo(12, .medium)).foregroundStyle(Color.softInk)
                        }
                    }
                    if let why = owner.purpose, !why.isEmpty {
                        Text(why).font(.system(size: 13)).fixedSize(horizontal: false, vertical: true)
                            .textSelection(.enabled)
                    }
                } else {
                    Text(gpu.leaseKnown ? "No active lease" : "Lease information unavailable")
                        .font(.leo(12.5, .semibold)).foregroundStyle(Color.secondaryInk)
                }
                if !gpu.waiters.isEmpty {
                    ForEach(Array(gpu.waiters.enumerated()), id: \.offset) { idx, ticket in
                        HStack(alignment: .top, spacing: 6) {
                            Image(systemName: "clock")
                            Text("\(idx+1). " + ticket.owner + (ticket.purpose.map { " · " + $0 } ?? ""))
                            Spacer()
                            if let since = ticket.since, since > 0 { Text(duration(time - since)) }
                        }.font(.leo(12, .medium)).foregroundStyle(Color.blueInk)
                    }
                } else if gpu.leaseKnown {
                    Text("No queued requests").font(.leo(12)).foregroundStyle(Color.softInk)
                }
                if !gpu.processes.isEmpty {
                    Button {
                        expanded.toggle()
                    } label: {
                        HStack {
                            Text("GPU processes · \(gpu.processes.count)").font(.leo(12.5, .bold))
                            Spacer()
                            Image(systemName: expanded ? "chevron.up" : "chevron.down").font(
                                .system(size: 11, weight: .semibold))
                        }.contentShape(Rectangle()).foregroundStyle(Color.greenInk)
                    }.buttonStyle(.plain)
                    if expanded {
                        ForEach(gpu.processes, id: \.pid) { proc in
                            HStack {
                                Text(proc.name).lineLimit(1).font(.leo(12.5, .semibold))
                                Text("\(String(proc.pid))").foregroundStyle(Color.softInk)
                                Spacer()
                                if let mib = proc.memory {
                                    Text(gib(mib))
                                } else if let ms = proc.gpuMS {
                                    Text(unit(ms, " ms/s"))
                                }
                            }.font(.leo(12)).monospacedDigit()
                        }
                    }
                }
            }
        }
    }
}
