import SwiftUI

private struct StorageUsage: Decodable {
    let runtimes: Int64?
    let buildCache: Int64?
    let sources: Int64?
    let engines: Int64?
    let logs: Int64?
    let backups: Int64?
    let other: Int64?
    let total: Int64?
    let free: Int64?
}

private struct StorageReport: Decodable {
    struct Cleanup: Decodable {
        let totals: [String: Int64]
        let bytes: Int64
        let incomplete: Bool
    }

    let usage: StorageUsage
    let cleanup: Cleanup
}

struct StorageSettingsPanel: View {
    @EnvironmentObject private var store: Store
    @State private var report: StorageReport?
    @State private var pending: UUID?

    private static let usageRows: [(String, KeyPath<StorageUsage, Int64?>)] = [
        ("游戏运行文件", \.runtimes), ("构建缓存", \.buildCache), ("源文件", \.sources),
        ("引擎副本", \.engines), ("日志与任务记录", \.logs), ("存档备份", \.backups), ("其他", \.other)
    ]
    private static let cleanupRows = [
        ("objects", "未引用的构建缓存"), ("engines", "旧引擎副本"), ("backups", "旧的自动存档备份"),
        ("logs", "旧日志"), ("jobs", "旧任务记录")
    ]

    var body: some View {
        GlassPanel(title:"存储空间",symbol:"internaldrive") {
            if store.preferences.library.isEmpty {
                Text(L("选择游戏库后可查看存储空间。")).foregroundStyle(.secondary)
            } else {
                if let report {
                    usageTable(report.usage)
                    cleanupPreview(report.cleanup)
                } else if pending == nil {
                    Text(L("无法读取存储空间。")).foregroundStyle(.secondary)
                }
                HStack {
                    if pending != nil {
                        ProgressView().controlSize(.small)
                        Text(L("正在计算存储空间…")).foregroundStyle(.secondary)
                    }
                    Spacer()
                    Button(L("重新计算"), action:load).disabled(pending != nil)
                }.font(.callout)
            }
        }
        .onAppear(perform:load)
        .onChange(of:store.preferences.libraryId) {
            report = nil
            pending = nil
            load()
        }
    }

    private func usageTable(_ usage: StorageUsage) -> some View {
        Grid(alignment:.leading,horizontalSpacing:16,verticalSpacing:6) {
            ForEach(Self.usageRows,id:\.0) { name, path in
                row(name, usage[keyPath:path])
            }
            Divider()
            row("合计", usage.total).bold()
            row("游戏库磁盘可用", usage.free)
        }
        .font(.callout)
        .help(L("磁盘占用为估算值，APFS 克隆的共享空间计入一次。"))
    }

    private func cleanupPreview(_ cleanup: StorageReport.Cleanup) -> some View {
        DisclosureGroup {
            Grid(alignment:.leading,horizontalSpacing:16,verticalSpacing:6) {
                ForEach(Self.cleanupRows,id:\.0) { key, name in
                    if let bytes = cleanup.totals[key], bytes > 0 {
                        row(name, bytes)
                    }
                }
            }
            if cleanup.incomplete {
                Text(L("部分内容无法读取，清理预览可能不完整。")).foregroundStyle(.secondary)
            }
        } label: {
            let summary = cleanup.bytes > 0
                ? String(format:L("清理预览 · 预计可释放 %@"), size(cleanup.bytes))
                : L("清理预览 · 未找到可释放空间")
            Text(summary)
        }.font(.callout)
    }

    private func row(_ title: String, _ bytes: Int64?) -> some View {
        GridRow {
            Text(L(title)).foregroundStyle(.secondary)
            Text(size(bytes)).monospacedDigit().gridColumnAlignment(.trailing)
        }
    }

    private func size(_ bytes: Int64?) -> String {
        bytes.map { ByteCountFormatter.string(fromByteCount:$0,countStyle:.file) } ?? "—"
    }

    private func load() {
        guard !store.preferences.library.isEmpty, pending == nil else { return }
        let request = UUID()
        let libraryID = store.preferences.libraryId
        pending = request
        var measured: StorageReport?
        store.worker("storageReport",visible:false,onFinish:{
            guard pending == request, store.preferences.libraryId == libraryID else { return }
            report = measured
            pending = nil
        }) { result in
            measured = Store.decode(StorageReport.self,result)
        }
    }
}
