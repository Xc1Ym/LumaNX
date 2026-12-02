import SwiftUI

struct AppUpdateFooter: View {
    @EnvironmentObject private var store: Store
    @ObservedObject var updater: AppUpdater

    var body: some View {
        VStack(alignment:.leading,spacing:3) {
            Text("LumaNX · " + (updater.installedVersion.isEmpty ? L("开发版本") : updater.installedVersion))
                .foregroundStyle(.tertiary)
            if let activity = updater.activity {
                Text(L(activity == .download ? "正在下载更新…" : "正在安装更新…"))
                    .foregroundStyle(.secondary)
            } else if let release = updater.release {
                Button {
                    if updater.downloaded && store.canInstallAppUpdate {
                        apply(install:true)
                    } else {
                        updater.showingDetails = true
                    }
                } label: {
                    Text(String(format:L(updater.downloaded ? "安装 %@？" : "更新到 %@"),release.version))
                        .underline()
                }
                .buttonStyle(.plain)
                .foregroundStyle(.tint)
            }
        }
        .font(.caption2)
        .task { await updater.check() }
        .onReceive(NotificationCenter.default.publisher(for:NSApplication.didBecomeActiveNotification)) { _ in
            Task { await updater.check() }
        }
        .sheet(isPresented:$updater.showingDetails) {
            if let release = updater.release {
                details(release)
                    .interactiveDismissDisabled(updater.activity != nil)
            }
        }
    }

    private func apply(install: Bool) {
        Task {
            await updater.run(install:install,canInstall:{store.canInstallAppUpdate},quit:{store.quitApplication()})
        }
    }

    private func details(_ release: AppUpdateRelease) -> some View {
        VStack(alignment:.leading,spacing:14) {
            Text(verbatim:String(format:L("发现更新：%@"),release.version))
                .font(.title2.bold())
            ScrollView {
                if release.notes.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty {
                    Text(L("此版本没有发布说明。")).foregroundStyle(.secondary)
                        .frame(maxWidth:.infinity,alignment:.leading)
                } else {
                    VStack(alignment:.leading,spacing:10) {
                        ForEach(Array(GuideBlock.parse(release.notes).enumerated()),id:\.offset) { _, block in
                            switch block {
                            case .heading(_, let text): GuideInline(text:text).font(.headline)
                            case .paragraph(let text), .list(let text): GuideInline(text:text)
                            case .code(let text): Text(text).font(.caption.monospaced()).textSelection(.enabled)
                            case .table(let headers,let rows):
                                Text(([headers] + rows).map { $0.joined(separator:" · ") }.joined(separator:"\n"))
                            case .rule: Divider()
                            }
                        }
                    }.frame(maxWidth:.infinity,alignment:.leading)
                }
            }.frame(maxHeight:330)
            if let message = updater.message {
                Text(message).foregroundStyle(.orange)
            } else if !store.canInstallAppUpdate {
                Text(L("请等待当前任务结束后再安装更新。")).foregroundStyle(.secondary)
            }
            if let activity = updater.activity {
                ProgressView(L(activity == .download ? "正在下载更新…" : "正在安装更新…"))
                    .controlSize(.small)
            }
            HStack {
                Spacer()
                Button(L("取消"),role:.cancel) { updater.showingDetails = false }
                    .keyboardShortcut(.cancelAction)
                    .disabled(updater.activity != nil)
                if !updater.downloaded {
                    Button(L("仅下载")) { apply(install:false) }
                        .disabled(updater.activity != nil)
                }
                Button(L(updater.downloaded ? "安装并重新启动" : "下载并安装")) { apply(install:true) }
                    .buttonStyle(.borderedProminent)
                    .tint(.blue)
                    .keyboardShortcut(.defaultAction)
                    .disabled(updater.activity != nil || !store.canInstallAppUpdate)
            }
        }
        .padding(22)
        .frame(width:560)
    }
}
