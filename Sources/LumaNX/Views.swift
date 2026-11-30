import SwiftUI
import AppKit
import UniformTypeIdentifiers

final class DroppedURLs: @unchecked Sendable {
    private let lock=NSLock();private var urls:[URL]=[]
    func append(_ u:URL){lock.lock();urls.append(u);lock.unlock()}
    func result()->[URL]{lock.lock();defer{lock.unlock()};return urls}
}
struct ContentView: View {
    @EnvironmentObject var store: Store
    @State private var search = ""
    var body: some View {
        NavigationSplitView {
            VStack(alignment:.leading,spacing:20) {
                HStack(spacing:10) { BrandMark(); VStack(alignment:.leading,spacing:3) { Text(Brand.name).font(.title2.bold()); Text(L("游戏构建与打包")).font(.caption.weight(.medium)).tracking(1.2).foregroundStyle(.secondary) } }.padding(.top,16).padding(.leading,4)
                List(selection:$store.selection) {
                    Label(L("游戏库"),systemImage:"square.grid.2x2").tag("library")
                    Label(L("文件转换"),systemImage:"doc.zipper").tag("conversion")
                    Label(L("准备任务"),systemImage:"arrow.triangle.2.circlepath").badge(store.tasks.filter(\.active).count + store.queue.count).tag("tasks")
                    Label(L("设置"),systemImage:"gearshape").tag("settings")
                }.listStyle(.sidebar).scrollContentBackground(.hidden)
                VStack(alignment:.leading,spacing:6) {
                    Label(store.executionBusy ? L("任务进行中") : L("本地运行"),systemImage:store.executionBusy ? "circle.dotted" : "checkmark.shield")
                    NextendoLibraryStatus(model:store.nextendo)
                    Text(L("游戏与密钥由玩家自行导入")).font(.caption).foregroundStyle(.secondary)
                    Text("LumaNX · " + (Bundle.main.object(forInfoDictionaryKey:"CFBundleShortVersionString") as? String ?? "0.2.7")).font(.caption2).foregroundStyle(.tertiary)
                }.font(.caption).padding(12).frame(maxWidth:.infinity,alignment:.leading).glassSurface(16).padding(.bottom,16)
            }.padding(.horizontal,12).navigationSplitViewColumnWidth(min:205,ideal:225,max:270)
        } detail: {
            Group {
                switch store.selection {
                case "conversion": ConversionView()
                case "tasks": TasksView()
                case "settings": SettingsView()
                default: library
                }
            }
                .safeAreaInset(edge:.bottom,spacing:0) {
                    if !store.showOnboarding,store.selection != "tasks",!store.activeTasks.isEmpty {
                        ActiveTaskBanner()
                    }
                }
                .background(LibraryBackdrop())
                .navigationTitle(store.selection=="conversion" ? L("文件转换") : store.selection=="tasks" ? L("准备任务") : store.selection=="settings" ? L("设置") : L("游戏库"))
                .toolbar {
                    ToolbarItemGroup(placement:.primaryAction) {
                        if store.selection == "library" || store.selection == nil {
                        Button(action:store.chooseGames){Label(L(store.importActionTitle),systemImage:"plus")}.help(L("添加游戏包、NUP 或 Switch 2 已解包目录（⌘O）；NUP 与已解包目录无需密钥。"))
                        }
                    }
                }
        }
        .frame(minWidth:1100,minHeight:720)
        .onAppear {store.checkEnvironmentAtStartup()}
        .sheet(item:$store.importReview,onDismiss:store.applicationSheetDismissed) { review in
            ImportReviewView(review:review,prepare:store.prepareAfterImport).environmentObject(store)
        }
        .sheet(isPresented:$store.showOnboarding,onDismiss:store.onboardingDismissed) { OnboardingView().environmentObject(store) }
        .sheet(isPresented:$store.editingInput,onDismiss:store.applicationSheetDismissed) { InputEditor(game:store.inputGame, initial:store.input(for:store.inputGame)).environmentObject(store) }
        .alert(L("操作未完成"),isPresented:Binding(get:{!store.showOnboarding && store.error != nil},set:{if !$0 && !store.showOnboarding {store.error=nil}})) {
            let diagnostic=store.errorDiagnostic
            Button(L("知道了"),role:.cancel) {store.error=nil}
            if let diagnostic {
                Button(L("查看失败任务")) {store.showFailedTask()}
                Button(L("复制错误摘要")) {store.copyDiagnostic(diagnostic)}
            } else {Button(L("打开日志")) {store.reveal(store.diagnosticLogURL(nil))}}
        } message: {Text(store.failureMessage)}
        // A second alert on its own view: SwiftUI presents one alert per view.
        .background(Color.clear.alert(L("游戏显示了错误"),isPresented:Binding(get:{!store.showOnboarding && store.gameAlert != nil},set:{if !$0 {store.gameAlert=nil}}),presenting:store.gameAlert) { alert in
            Button(L("打开错误说明")) { NSWorkspace.shared.open(alert.page); store.gameAlert=nil }
            Button(L("知道了"),role:.cancel) { store.gameAlert=nil }
        } message: { alert in Text(alert.message) })
        .overlay(alignment:.top) { if let notice = store.notice { HStack { Image(systemName:"checkmark.circle.fill").foregroundStyle(Brand.accent); Text(L(notice)); Button {store.notice=nil} label:{Image(systemName:"xmark")}.buttonStyle(.plain).accessibilityLabel(L("关闭提示")) }.padding().glassSurface().padding().task(id:notice) {
            do {try await Task.sleep(nanoseconds:6_000_000_000)} catch {return}
            if store.notice==notice {store.notice=nil}
        } } }
    }
    var library: some View {
        HStack(spacing:16) {
            VStack(alignment:.leading,spacing:18) {
                VStack(alignment:.leading,spacing:6) { Text(L("随时，开启下一段旅程。")).font(.system(size:26,weight:.bold)); Text(L("让喜爱的游戏，在 Mac 上继续。")).foregroundStyle(.secondary) }.padding(.top,8)
                if store.refreshingLibrary {ProgressView(L("正在读取游戏库…")).progressViewStyle(.linear)}
                GlassEffectContainer(spacing:16) {
                    HStack(spacing:12) {
                        LibraryStat(title:L("款游戏"),value:store.games.count,symbol:"square.stack.3d.up")
                            .fixedSize()
                        LibraryStat(title:L("可启动"),value:store.games.filter{$0.ready==true}.count,symbol:"play.fill")
                            .fixedSize()
                        HStack(spacing:10) {
                            Image(systemName:"magnifyingglass").foregroundStyle(.secondary)
                            TextField(L("搜索游戏或 Title ID"),text:$search).textFieldStyle(.plain).accessibilityLabel(L("搜索游戏"))
                        }.padding(.horizontal,12).frame(minWidth:140,maxWidth:.infinity).libraryControlSurface()
                    }
                }
                if store.games.isEmpty {
                    VStack(spacing:16) {
                        BrandMark(size:104)
                        Text(L("收藏你的第一段旅程")).font(.title2.bold())
                        Text(!store.environmentReady ? L("先检查系统、Xcode 与 Metal 组件，\n再选择游戏库、导入密钥和游戏。") : L("添加游戏包、NUP 或 Switch 2 已解包目录。\nNSP 等游戏包需要 prod.keys；NUP 与已解包目录无需密钥。")).font(.callout).foregroundStyle(.secondary).multilineTextAlignment(.center)
                        Button(action:store.chooseGames){Label(L(store.importActionTitle),systemImage:"plus")}.buttonStyle(.glassProminent).controlSize(.large)
                        Text(L("游戏、密钥与固件均需自行提供")).font(.caption).foregroundStyle(.tertiary)
                    }.frame(maxWidth:.infinity,maxHeight:.infinity)
                } else {
                    List(selection:$store.selectedGame) {
                        ForEach(store.games.filter {search.isEmpty || $0.name.localizedCaseInsensitiveContains(search) || $0.id.contains(search)}) { game in
                            HStack(spacing:16) {
                                GameCover(game:game).frame(width:76,height:76).clipShape(RoundedRectangle(cornerRadius:12)).accessibilityHidden(true)
                                VStack(alignment:.leading,spacing:8) {
                                    Text(game.name).font(.headline).lineLimit(2)
                                    let runtime = game.runtimeVersionLabel
                                    Text(runtime.map { String(format:L("运行版本 %@"),$0) } ?? (game.display.isEmpty ? L("版本待识别") : game.display))
                                        .font(.caption).foregroundStyle(.secondary)
                                    if let retail = game.importedRetailVersion {
                                        let format = retail.isUpdate ? L("已导入更新 %@") : L("已导入本体 %@")
                                        let label = String(format:format,retail.value) + " · " + retail.internalVersion
                                        Text(retail.fromFilename ? label + " · " + L("来自文件名") : label)
                                            .font(.caption).foregroundStyle(.secondary)
                                    }
                                }
                                Spacer()
                                Image(systemName:game.ready == true ? "checkmark.circle.fill" : "arrow.down.circle").foregroundStyle(game.ready == true ? .teal : .secondary)
                            }.padding(12).padding(.vertical,3).tag(game.id).listRowSeparator(.hidden)
                        }
                        if !search.isEmpty && !store.games.contains(where:{ $0.name.localizedCaseInsensitiveContains(search) || $0.id.contains(search) }) {
                            ContentUnavailableView.search(text:search)
                        }
                    }.id(Localization.language).listStyle(.inset).scrollContentBackground(.hidden)

                }
            }.frame(minWidth:390)
            if let game = store.selected {GameDetail(game:game).frame(width:360).contentCard(22)}
        }.padding(24).onDrop(of:[UTType.fileURL],isTargeted:nil) { providers in
            let group=DispatchGroup();let urls=DroppedURLs();for provider in providers {group.enter();_ = provider.loadObject(ofClass:URL.self){url,_ in if let url{urls.append(url)};group.leave()}};group.notify(queue:.main){store.addGames(urls.result())};return true
        }
    }
}
struct GameCover: View {
    let game:Game
    var body:some View {
        if let path=game.cover,let ns=NSImage(contentsOfFile:path),let cg=ns.cgImage(forProposedRect:nil,context:nil,hints:nil) {
            Image(decorative:cg,scale:1).resizable().scaledToFit()
        } else {ZStack{Color.teal.opacity(0.12);Image(systemName:"gamecontroller.fill").font(.system(size:36)).foregroundStyle(.teal)}}
    }
}
struct GameDetail: View {
    @EnvironmentObject var store:Store
    let game:Game
    @State private var cleanKind="cache"
    @State private var confirmClean=false
    @State private var confirmRebuild=false
    @State private var managementExpanded=false
    @State private var detailsExpanded=true
    var body:some View {
        ScrollView {
        GlassEffectContainer(spacing:12) {
        VStack(alignment:.leading,spacing:12) {
            HStack(alignment:.top,spacing:12) {
                GameCover(game:game).frame(width:64,height:64).clipShape(RoundedRectangle(cornerRadius:12)).accessibilityHidden(true)
                VStack(alignment:.leading,spacing:6) {
                    Text(game.name).font(.headline).lineLimit(3).fixedSize(horizontal:false,vertical:true)
                    Text(displayedVersion).font(.callout).foregroundStyle(.secondary)
                }
            }
            if game.needsPreparation==true {
                Label(L("有更新待准备"),systemImage:"arrow.triangle.2.circlepath").font(.caption).foregroundStyle(.secondary)
                    .help(L("新增内容或引擎更新尚未准备；启动将使用上次成功版本。"))
            }
            if game.onlineReady==true, let newer=game.nextendoEngineUpdate {
                Label(String(format:L("Nextendo 引擎可更新至 %@"),newer),systemImage:"arrow.up.circle").font(.caption).foregroundStyle(.orange)
                    .help(L("联机版本使用较旧的 Nextendo 引擎构建。请使用“重新检查并准备”更新。"))
            }
            if game.sourceKind=="dump" {
                Label(L("已解包游戏 · 仅 Mac · 实验性"),systemImage:"desktopcomputer").font(.caption).foregroundStyle(.secondary)
            }
            if game.sourceKind=="nup" {
                Label(L("NUP 游戏 · 仅 Mac · 实验性"),systemImage:"desktopcomputer").font(.caption).foregroundStyle(.secondary)
            }
            if game.ready==true {
                launchButton
            } else if game.archived==true {
                Label(L("已归档到 NAS，恢复到本地后可启动。"),systemImage:"externaldrive").font(.caption).foregroundStyle(.secondary)
                if let archiveSize=game.archiveSize,let restoreSize=game.restoreSize {
                    Text(L("NAS 归档：")+ByteCountFormatter.string(fromByteCount:archiveSize,countStyle:.file)+L("；恢复后本地：")+ByteCountFormatter.string(fromByteCount:restoreSize,countStyle:.file)).font(.caption).foregroundStyle(.secondary)
                }
                Button {store.restoreGame(game)} label:{Label(L("恢复到本地"),systemImage:"arrow.down.to.line").frame(maxWidth:.infinity)}.buttonStyle(.glassProminent).controlSize(.large).disabled(store.executionBusy || !store.queue.isEmpty)
            } else {
                Button {store.enqueue(game)} label:{Label(L("准备运行文件"),systemImage:"hammer").frame(maxWidth:.infinity)}.buttonStyle(.glassProminent).controlSize(.large).disabled(!game.buildable)
                if !(game.missing ?? []).isEmpty {
                    Label(L("准备条件未满足"),systemImage:"exclamationmark.triangle").font(.caption).foregroundStyle(.orange)
                        .help((game.missing ?? []).map {L($0)}.joined(separator:"\n"))
                }
            }
            if store.preferences.onlineEngineDir != nil, game.onlineReady==true, game.ready != true {
                Button {store.launchOnline(game)} label:{Label(L("联机启动"),systemImage:"network")}
                    .controlSize(.small)
                    .disabled(store.executionBusy || !store.queue.isEmpty)
            }
            DisclosureGroup(isExpanded:$detailsExpanded) {
                VStack(alignment:.leading,spacing:10) {
                    HStack(alignment:.top,spacing:16) {
                        GameDetailField(title:"Title ID",value:game.id,monospaced:true)
                        if game.ready==true {GameDetailField(title:"当前运行版本",value:displayedVersion)}
                        // The engine the online build was compiled with; builds from before engine versioning have none.
                        if game.onlineReady==true {GameDetailField(title:"Nextendo 引擎",value:game.onlineEngineVersion ?? L("未记录"),monospaced:game.onlineEngineVersion != nil)}
                    }
                    if game.sourcesOnNAS == true {
                        Label(L("源文件位于 NAS"),systemImage:"externaldrive").font(.caption).foregroundStyle(.secondary)
                    }
                    if !(game.missing ?? []).isEmpty {
                        Label(L("准备条件未满足"),systemImage:"exclamationmark.triangle").font(.subheadline).foregroundStyle(.orange)
                        ForEach(game.missing ?? [],id:\.self){Text(L($0)).font(.caption)}
                        Text(L("当前 nxnative 配置要求指定版本及着色器素材；这与 DLC 或本体是否完整无关。")).font(.caption).foregroundStyle(.secondary)
                    }
                    if (game.ready==true || game.archived==true),game.packages.isEmpty {
                        Text(L("已编译游戏无需源文件即可游玩。添加更新或 DLC 前需重新导入源文件。")).font(.caption).foregroundStyle(.secondary)
                    }
                    if (game.ready==true || game.archived==true),!game.packages.isEmpty,!(game.buildMissing ?? []).isEmpty {
                        Label(L("重新构建所需内容"),systemImage:"hammer").font(.caption).foregroundStyle(.secondary)
                        ForEach(game.buildMissing ?? [],id:\.self){Text(L($0)).font(.caption).foregroundStyle(.secondary)}
                    }
                    if !game.packages.isEmpty {
                        Divider()
                        VStack(alignment:.leading,spacing:6) {
                            Text(L("导入内容")).font(.caption.weight(.medium)).foregroundStyle(.secondary)
                            VStack(alignment:.leading,spacing:12) {
                                ForEach(game.packages){package in
                                    VStack(alignment:.leading,spacing:4){
                                        HStack(alignment:.firstTextBaseline,spacing:8){
                                            Text(package.kindName)
                                            Spacer(minLength:8)
                                            Text(package.display.isEmpty ? "v\(package.version)" : package.display).monospacedDigit()
                                        }.font(.callout.weight(.medium))
                                        HStack(alignment:.firstTextBaseline,spacing:8){
                                            Text(package.titleId).monospaced().textSelection(.enabled)
                                            Spacer(minLength:8)
                                            Text(ByteCountFormatter.string(fromByteCount:package.size,countStyle:.file)).fixedSize()
                                        }.font(.caption).foregroundStyle(.secondary)
                                        if let filename = package.sourceFilename, !filename.isEmpty {
                                            Text(filename)
                                                .font(.caption)
                                                .foregroundStyle(.secondary)
                                                .textSelection(.enabled)
                                        }
                                    }.frame(maxWidth:.infinity,alignment:.leading)
                                }
                            }
                        }
                    }
                }.padding(.horizontal,12).padding(.bottom,12).frame(maxWidth:.infinity,alignment:.leading)
                .id(Localization.language)
            } label:{GameToolLabel(title:"游戏详情",symbol:"info.circle")}
                .disclosureGroupStyle(GameToolDisclosureStyle()).buttonStyle(GameToolButtonStyle())
                .modifier(GameToolCardStyle())
            gameTools
        }.padding(16)
        }
        }
        .onChange(of:game.id) {managementExpanded=false;detailsExpanded=true;confirmRebuild=false}
        .onChange(of:store.preferences.libraryId) {confirmRebuild=false}
        .onChange(of:store.preferences.library) {confirmRebuild=false}
        .onChange(of:store.preferences.onlineEngineDir) {confirmRebuild=false}
        .background {
            let options = store.rebuildOptions(for:game)
            Color.clear.alert(L("选择要重新准备的版本"),isPresented:$confirmRebuild) {
                if options.choices.contains(.both) {
                    Button(L("重新准备离线和联机版本")) {store.prepareAgain(game,choice:.both)}
                        .keyboardShortcut(.defaultAction)
                }
                if options.choices.contains(.onlineOnly) {
                    if options.choices.first == .onlineOnly {
                        Button(L("仅重新准备联机版本")) {store.prepareAgain(game,choice:.onlineOnly)}
                            .keyboardShortcut(.defaultAction)
                    } else {
                        Button(L("仅重新准备联机版本")) {store.prepareAgain(game,choice:.onlineOnly)}
                    }
                }
                if options.choices.contains(.offlineOnly) {
                    Button(L("仅重新准备离线版本")) {store.prepareAgain(game,choice:.offlineOnly)}
                        .keyboardShortcut(.defaultAction)
                }
                Button(L("取消"),role:.cancel) {}
            } message: {
                Text(NextendoPreparationStatus(game:game,catalog:store.nextendoCatalogSnapshot).rebuildMessage(options))
            }
        }
        .sheet(isPresented:$store.showingRecovery,onDismiss:store.applicationSheetDismissed) {GameRecoveryView(game:game).environmentObject(store)}
        .alert(cleanKind=="sources" ? L("删除托管源文件？") : L("清理构建缓存？"),isPresented:$confirmClean) {
            Button(L("取消"),role:.cancel){}
            Button(L("确认清理"),role:.destructive){store.clean(game,kind:cleanKind)}
        } message:{Text(L("仅处理托管副本；原始文件、存档和上次成功的运行版本保留。其他游戏仍在引用的共享文件会保留。"))}
    }

    private var launchButton: some View {
        let offersOffline = game.onlineReady == true && store.preferences.onlineEngineDir != nil
        let locked = store.executionBusy || !store.queue.isEmpty
        return Group {
            if offersOffline {
                HStack(spacing:0) {
                    // Balance the arrow so the launch label remains centered in the card.
                    primaryLaunchButton(split:true)
                        .buttonStyle(.plain)
                        .foregroundStyle(.white)
                    Rectangle().fill(.white.opacity(0.35)).frame(width:1,height:16)
                        .accessibilityHidden(true)
                    Menu {
                        Button { store.launch(game, offline:true) } label: {
                            Label(L("离线启动"), systemImage:"play.fill")
                        }
                    } label: {
                        Color.clear.frame(width:38,height:28).contentShape(Rectangle())
                    }
                    .menuStyle(.borderlessButton)
                    .menuIndicator(.hidden)
                    .frame(width:38)
                    .overlay {
                        Image(systemName:"chevron.down")
                            .font(.system(size:11,weight:.semibold))
                            .foregroundStyle(.white)
                            .allowsHitTesting(false)
                            .accessibilityHidden(true)
                    }
                    .accessibilityLabel(L("启动选项"))
                    .help(L("启动选项"))
                    .padding(.trailing,4)
                }
                .background(Brand.accent,in:.capsule)
                .opacity(locked ? 0.45 : 1)
            } else {
                primaryLaunchButton().buttonStyle(.glassProminent)
            }
        }
        .controlSize(.large)
        .disabled(locked)
    }

    private func primaryLaunchButton(split:Bool = false) -> some View {
        Button { store.launch(game) } label: {
            Label(L("启动游戏"), systemImage:"play.fill")
                .padding(.leading,split ? 43 : 0)
                .frame(maxWidth:.infinity,minHeight:split ? 29 : nil)
                .contentShape(Rectangle())
        }
    }
    private var displayedVersion:String {
        if (game.ready==true || game.archived==true),let version=game.runtimeVersionLabel {return version}
        return game.display.isEmpty ? L("版本待识别") : game.display
    }
    private var gameTools:some View {
        DisclosureGroup(isExpanded:$managementExpanded) {
            VStack(spacing:0) {
                toolDivider
                GameLanguagePicker(gameId:game.id)
                toolDivider
                Button {store.inputGame=game;store.editingInput=true} label: {
                    GameToolLabel(title:"键鼠与手柄映射",symbol:"keyboard",accessory:"chevron.right")
                }
                toolDivider
                Button {store.showingRecovery=true} label: {
                    GameToolLabel(title:"存档备份与版本回滚…",symbol:"clock.arrow.circlepath",accessory:"chevron.right")
                }
                toolDivider
                Button {
                    let url=store.libraryURL.appendingPathComponent("saves/\(game.id)")
                    try? FileManager.default.createDirectory(at:url,withIntermediateDirectories:true);store.reveal(url)
                } label: {
                    GameToolLabel(title:"在访达中查看存档",symbol:"folder",accessory:"arrow.up.forward")
                }
                toolDivider
                if game.ready==true || game.preparesOnline(onlineEngineDir:store.preferences.onlineEngineDir) {
                    if game.preparesOnline(onlineEngineDir:store.preferences.onlineEngineDir) {
                        Button {showRebuildConfirmation()} label:{GameToolLabel(title:"重新检查并准备",symbol:"hammer",accessory:"chevron.right")}
                            .disabled(store.executionBusy || !store.queue.isEmpty)
                    } else {
                        Button {store.enqueue(game)} label:{GameToolLabel(title:"重新检查并准备",symbol:"hammer",accessory:"chevron.right")}
                            .disabled(!game.buildable)
                    }
                    toolDivider
                }
                nextendoPreparation
                toolDivider
                Button {store.generateIPA(game)} label:{GameToolLabel(title:"生成 IPA…",symbol:"iphone.and.arrow.forward",accessory:"chevron.right")}
                    .disabled(!game.canExportIPA || !game.buildable || store.executionBusy || !store.queue.isEmpty)
                    .help(game.canExportIPA ? L("导出 iPhone / iPad 未签名包；需 Xcode iOS 平台及 XcodeGen。") : L("NUP 与已解包游戏目前仅支持 Mac 运行，尚未开放 IPA 导出。"))
                toolDivider
                if game.id=="01007EF00011E000" {
                    Button {store.migrate(game)} label:{GameToolLabel(title:"迁移已有旷野之息构建…",symbol:"arrow.down.doc",accessory:"chevron.right")}
                        .disabled(store.executionBusy)
                    toolDivider
                }
                if game.ready==true {
                    GameToolCheckbox(title:"压缩游戏资源（Zstandard）",symbol:"archivebox",isOn:Binding(
                        get:{game.assetCompressionRequested ?? false},
                        set:{store.confirmAssetCompression(game,enabled:$0)}
                    ),locked:store.executionBusy || !store.queue.isEmpty || game.playingFromNAS == true)
                    .help(L("可选。游戏运行时按需解压资源，存档单独保存。"))
                    toolDivider
                    DisclosureGroup {
                        let settingsLocked = store.executionBusy || !store.queue.isEmpty
                        VStack(alignment:.leading,spacing:0) {
                            GameToolCheckbox(title:"性能叠加层（帧率、GPU 时间、内存）",symbol:"gauge",isOn:Binding(
                                get:{store.preferences.performanceHUD ?? false},
                                set:{store.preferences.performanceHUD=$0;store.savePreferences()}
                            ),locked:settingsLocked)
                            .help(L("下次启动时生效。"))
                            GameToolCheckbox(title:"记录性能测试",symbol:"record.circle",isOn:Binding(
                                get:{store.preferences.recordPerformance ?? false},
                                set:{store.preferences.recordPerformance=$0;store.savePreferences()}
                            ),locked:settingsLocked)
                            .help(L("下次启动时生效。记录会保存逐帧计时和报告；比较时请保持相同设置。"))
                            TextField(L("测试标签（例如：本地压缩）"),text:Binding(
                                get:{store.preferences.benchmarkLabel ?? ""},
                                set:{store.preferences.benchmarkLabel=String($0.prefix(80));store.savePreferences()}
                            ))
                            .textFieldStyle(.roundedBorder)
                            .padding(.leading,36).padding(.trailing,12).padding(.vertical,6)
                            .disabled(settingsLocked)
                            Button {store.showPerformancePanel(game)} label:{
                                GameToolLabel(title:"计时面板…",symbol:"timer")
                            }
                            Button {store.openPerformanceReports(game)} label:{
                                GameToolLabel(title:"性能报告…",symbol:"chart.bar.xaxis")
                            }
                        }.padding(.leading,6).background(.primary.opacity(0.025))
                    } label: {
                        GameToolLabel(title:"性能诊断（所有游戏）",symbol:"gauge.with.dots.needle.67percent")
                    }.disclosureGroupStyle(GameToolDisclosureStyle())
                    toolDivider
                }
                if game.ready == true || game.archived == true {
                    DisclosureGroup {
                        VStack(alignment:.leading,spacing:4) {
                            if game.playingFromNAS == true {
                                Label(L("直接从 NAS 游玩"),systemImage:"externaldrive.connected.to.line.below")
                                    .font(.caption).foregroundStyle(.secondary)
                                if (game.localManagedSourceSize ?? 0)>0 {
                                    Button {store.publishManagedSources(game)} label:{GameToolLabel(title:"将托管源文件移至 NAS",symbol:"externaldrive.badge.plus")}
                                }
                                Button {store.moveNASGameBackToMac(game)} label:{GameToolLabel(title:"移回此 Mac",symbol:"arrow.down.to.line")}
                                    .help(L("校验并启用本地副本，保留 NAS 副本。"))
                            } else if game.archived == true {
                                Button {store.restoreGame(game)} label:{GameToolLabel(title:"恢复到本地",symbol:"arrow.down.to.line")}
                            } else {
                                Button {store.publishPlayableGame(game)} label:{GameToolLabel(title:"移至 NAS 并直接游玩",symbol:"externaldrive.connected.to.line.below")}
                                Button {store.archiveGame(game)} label:{GameToolLabel(title:"归档到 NAS…",symbol:"externaldrive.badge.plus")}
                            }
                        }.padding(6).background(.primary.opacity(0.025))
                            .disabled(store.executionBusy || !store.queue.isEmpty)
                    } label: {
                        GameToolLabel(title:"NAS 存储",symbol:"externaldrive")
                    }.disclosureGroupStyle(GameToolDisclosureStyle())
                    toolDivider
                }
                DisclosureGroup {
                    VStack(alignment:.leading,spacing:4) {
                        Button {store.remove(game)} label:{GameToolLabel(title:"移出游戏库（保留文件与存档）",symbol:"minus.circle")}
                        Button(role:.destructive) {cleanKind="cache";confirmClean=true} label:{GameToolLabel(title:"清理构建缓存…",symbol:"trash",destructive:true)}
                        Button(role:.destructive) {cleanKind="sources";confirmClean=true} label:{GameToolLabel(title:"删除托管源文件…",symbol:"trash",destructive:true)}
                    }.padding(6).background(.primary.opacity(0.025))
                } label: {
                    GameToolLabel(title:"清理与移除",symbol:"trash")
                }.disclosureGroupStyle(GameToolDisclosureStyle()).disabled(store.executionBusy)
            }
        } label:{GameToolLabel(title:"管理游戏",symbol:"slider.horizontal.3")}
        .disclosureGroupStyle(GameToolDisclosureStyle()).buttonStyle(GameToolButtonStyle())
        .modifier(GameToolCardStyle())
    }
    private func showRebuildConfirmation() {
        guard let check = store.checkNextendoCatalog() else {confirmRebuild=true; return}
        let library = store.preferences.library
        let engine = store.preferences.onlineEngineDir
        Task {
            await check.value
            guard store.selectedGame == game.id, store.preferences.library == library,
                  store.preferences.onlineEngineDir == engine else { return }
            confirmRebuild = true
        }
    }
    private var nextendoPreparation: some View {
        let status = NextendoPreparationStatus(game:game,catalog:store.nextendoCatalogSnapshot)
        return VStack(alignment:.leading,spacing:4) {
            // Existing online builds use the rebuild choices in Manage Game.
            if !game.preparesOnline(onlineEngineDir:store.preferences.onlineEngineDir) {
                Button {store.prepareOnline(game)} label:{
                    GameToolLabel(title:"添加 Nextendo 支持",symbol:"network",accessory:"chevron.right")
                }
                .disabled(!status.canPrepare || store.executionBusy || !store.queue.isEmpty)
                .help(L("为此游戏准备 Nextendo 多人联机。复用匹配的已编译着色器，并共享现有存档。"))
            }
            VStack(alignment:.leading,spacing:4) {
                Grid(alignment:.leading,horizontalSpacing:12,verticalSpacing:4) {
                    if let engine = status.engineSummary {
                        let help = game.nextendoEngineUpdate == nil ? "" :
                            L("已有新版 Nextendo 引擎。重新准备联机版本即可使用。")
                        nextendoSummaryRow("Nextendo 引擎",value:engine,help:help)
                    }
                    if let version = status.installedVersion {
                        nextendoSummaryRow("已安装",value:version,support:status.installedSupport,help:status.installedVersionHelp)
                    }
                    if status.showsTarget {
                        let help = status.targetVersion == nil ? L("准备期间将检查游戏版本。") : status.acceptedVersionsHelp
                        nextendoSummaryRow("待准备",value:status.targetVersion ?? L("准备时检查"),support:status.targetSupport,help:help)
                    }
                }
                if status.canRetryCatalog && store.checkingNextendoCatalog {
                    Text(L("正在检查 Nextendo 游戏目录…"))
                } else if let reason = status.reason {
                    Text(reason)
                    if status.canRetryCatalog {
                        Button(L("重试检查目录")) { store.checkNextendoCatalog(force:true) }
                            .buttonStyle(.borderless)
                    }
                }
            }.font(.caption).foregroundStyle(.secondary).padding(.leading,42).padding(.trailing,12)
        }
        .onAppear {store.checkNextendoCatalog()}
    }
    private func nextendoSummaryRow(_ title: String, value: String,
                                    support: NextendoPreparationStatus.VersionSupport? = nil,
                                    help: String = "") -> some View {
        let summary = support.map { "\(value) · \($0.label)" } ?? value
        return GridRow {
            Text(L(title)).accessibilityHidden(true).help(help)
            Text(summary)
                .foregroundStyle(support == .unsupported ? Color.orange : Color.primary)
                .accessibilityLabel(Text(verbatim:"\(L(title)) \(summary)"))
                .accessibilityHint(Text(help))
                .help(help)
        }
    }
    private var toolDivider:some View {Divider().padding(.leading,44)}
}
private struct GameDetailField:View {
    let title:String
    let value:String
    var monospaced=false
    var body:some View {
        VStack(alignment:.leading,spacing:4) {
            Text(L(title)).font(.caption.weight(.medium)).foregroundStyle(.secondary)
            Text(value).font(monospaced ? .callout.monospaced().weight(.medium) : .callout.weight(.medium)).textSelection(.enabled)
        }.frame(maxWidth:.infinity,alignment:.leading)
    }
}
private struct GameToolCardStyle:ViewModifier {
    func body(content:Content)->some View {
        content.clipShape(RoundedRectangle(cornerRadius:14)).glassSurface(14)
    }
}
private struct GameToolCheckbox: View {
    let title: String
    let symbol: String
    @Binding var isOn: Bool
    let locked: Bool

    var body: some View {
        HStack(spacing:0) {
            GameToolLabel(title:title,symbol:symbol).accessibilityHidden(true)
            Toggle(L(title),isOn:$isOn)
                .toggleStyle(.checkbox)
                .labelsHidden()
                .padding(.trailing,12)
                .disabled(locked)
        }.contentShape(Rectangle())
    }
}

private struct GameToolLabel:View {
    let title:String
    let symbol:String
    var accessory:String?=nil
    var destructive=false
    var body:some View {
        HStack(spacing:10) {
            Image(systemName:symbol).font(.system(size:15,weight:.medium)).foregroundStyle(destructive ? Color.red : Brand.accent).frame(width:20)
            Text(L(title)).font(.callout.weight(.medium)).fixedSize(horizontal:false,vertical:true)
                .foregroundStyle(destructive ? Color.red : Color.primary)
            Spacer(minLength:4)
            if let accessory {Image(systemName:accessory).font(.system(size:10,weight:.semibold)).foregroundStyle(.tertiary)}
        }.padding(.horizontal,12).padding(.vertical,10).frame(maxWidth:.infinity,alignment:.leading).contentShape(Rectangle())
    }
}
private struct GameToolButtonStyle:ButtonStyle {
    @Environment(\.isEnabled) private var isEnabled
    @State private var hovering=false
    func makeBody(configuration:Configuration)->some View {
        configuration.label
            .background(Brand.accent.opacity(configuration.isPressed ? 0.14 : hovering && isEnabled ? 0.07 : 0))
            .opacity(isEnabled ? 1 : 0.45)
            .onHover {hovering=$0}
    }
}
private struct GameToolDisclosureStyle:DisclosureGroupStyle {
    func makeBody(configuration:Configuration)->some View {
        VStack(spacing:0) {
            Button {withAnimation(.easeInOut(duration:0.18)){configuration.isExpanded.toggle()}} label: {
                configuration.label.overlay(alignment:.trailing) {
                    Image(systemName:"chevron.right").font(.system(size:10,weight:.semibold)).foregroundStyle(.tertiary)
                        .rotationEffect(.degrees(configuration.isExpanded ? 90 : 0)).padding(.trailing,12)
                }
            }.accessibilityValue(configuration.isExpanded ? L("已展开") : L("已折叠"))
            if configuration.isExpanded {configuration.content}
        }
    }
}
struct TasksView: View {
    @EnvironmentObject var store: Store
    private var attention: [TaskRecord] {store.tasks.filter {!$0.active && (["failed","interrupted"].contains($0.state) || $0.hasWarnings)}}
    private var history: [TaskRecord] {store.tasks.filter {!$0.active && !["failed","interrupted"].contains($0.state) && !$0.hasWarnings}}
    var body: some View {
        WorkspacePage(maxWidth:820) {
            WorkspaceHeading(title:"准备任务",subtitle:"",symbol:"checklist") {
                Button(L("打开日志")) {store.reveal(store.privateRoot.appendingPathComponent("logs"))}.buttonStyle(.glass)
            }
            HStack(spacing:8) {
                StatusPill(title:"进行中 \(store.activeTasks.count)",symbol:"circle.dotted")
                StatusPill(title:"等待中 \(store.queue.count)",symbol:"clock",color:.secondary)
                Spacer()
            }
            if store.tasks.isEmpty && store.queue.isEmpty {
                GlassPanel {
                    ContentUnavailableView(L("暂无任务"),systemImage:"checklist")
                        .frame(minHeight:160)
                }
            }
            ForEach(store.tasks.filter(\.active)) {task in TaskCard(task:task)}
            if !store.queue.isEmpty {
                GlassPanel(title:"等待队列",symbol:"clock") {
                    ForEach(Array(store.queue.enumerated()),id:\.element) { i,id in
                        HStack(spacing:12) {
                            Text("\(i+1)").font(.caption.monospacedDigit()).foregroundStyle(.secondary).frame(width:24)
                            Text(store.games.first(where:{$0.id==id})?.name ?? id).lineLimit(1)
                            if store.isQueuedForNextendo(id) {
                                Label(L("准备 Nextendo 联机"),systemImage:"network").font(.caption).foregroundStyle(.secondary)
                            }
                            Spacer()
                            Button(L("移出队列")) {store.dequeue(id)}.controlSize(.small)
                        }.padding(.vertical,4)
                    }
                }
            }
            ForEach(attention) {task in TaskCard(task:task)}
            if !history.isEmpty {
                GlassPanel {
                    CompactDisclosure(title:"历史任务",subtitle:"\(history.count)",symbol:"clock.arrow.circlepath") {
                        LazyVStack(spacing:10) {ForEach(history) {task in TaskCard(task:task,embedded:true)}}
                    }
                }
            }
        }
    }
}
struct TaskCard: View {
    @EnvironmentObject var store: Store
    let task: TaskRecord
    var embedded=false
    var body: some View {
        Group {
            if embedded {content.padding(10).contentCard(14)}
            else {content.padding(12).frame(maxWidth:.infinity,alignment:.leading).glassSurface(16)}
        }
    }
    private var content:some View {
        VStack(alignment:.leading,spacing:8) {
            HStack(spacing:10) {
                Image(systemName:task.state=="failed" || task.hasWarnings ? "exclamationmark.triangle.fill" : task.state=="completed" ? "checkmark.circle.fill" : "circle.dotted")
                    .foregroundStyle(task.state=="failed" || task.hasWarnings ? Color.orange : WorkspacePalette.accent)
                VStack(alignment:.leading,spacing:3) {
                    Text(task.title).font(.headline)
                    if let name=store.games.first(where:{$0.id==task.gameId})?.name {Text(name).font(.caption).foregroundStyle(.secondary).lineLimit(1)}
                }
                Spacer()
                if let started=task.started {
                    Text(Date(timeIntervalSince1970:started),format:.dateTime.month().day().hour().minute())
                        .font(.caption).foregroundStyle(.secondary).monospacedDigit().fixedSize()
                }
                StatusPill(title:task.stateName,symbol:task.active ? "circle.dotted" : "circle.fill",color:task.hasWarnings || task.state=="failed" ? .orange : .secondary)
                if task.active {
                    if store.canPause(task) {
                        Button(task.state == "paused" ? L("继续任务") : L("暂停任务")) {store.togglePause(task)}
                            .controlSize(.small)
                            .help(L("暂停保留当前进程；退出应用仍会取消任务。"))
                    }
                    Button(task.operation=="launch" ? L("结束游戏") : L("取消任务")) {store.cancel(task)}.disabled(task.state=="cancelling").controlSize(.small)
                } else if ["failed","interrupted","cancelled"].contains(task.state),task.gameId != nil || task.conversion != nil || task.importPaths != nil {
                    Button(L("重试")) {store.retry(task)}.disabled(store.executionBusy).controlSize(.small)
                }
                if !task.active {
                    Button(L("删除"),role:.destructive) {store.deleteTask(task)}
                        .controlSize(.small).disabled(!store.canDeleteTask(task))
                        .accessibilityLabel(L("删除任务记录")).help(L("仅删除任务记录，保留日志和生成文件。"))
                }
            }.buttonStyle(.glass)
            if let msg=task.message,!msg.isEmpty,msg != task.stage,(task.diagnostics ?? []).isEmpty {
                Text(L(msg)).font(.caption).foregroundStyle(.secondary).textSelection(.enabled)
            }
            if task.active {
                if task.milestone == nil,let stage=task.stage,!stage.isEmpty {Text(L(stage)).font(.caption).foregroundStyle(.secondary)}
                TaskProgressView(task:task,compact:true)
            }
            ForEach(task.diagnostics ?? []) {diagnostic in TaskDiagnosticCard(diagnostic:diagnostic)}
            if task.operation=="exportIPA",task.state=="completed",let path=task.outputPath {
                Button(L("在访达中查看 IPA")) {store.reveal(URL(fileURLWithPath:path))}
            }
            if task.operation=="convertFiles",task.state=="completed",let path=task.outputPath {
                HStack {
                    Button(L("查看转换结果")){store.reveal(URL(fileURLWithPath:path))}
                    if (task.outputFiles ?? []).contains(where:{URL(fileURLWithPath:$0).pathExtension.lowercased()=="nsp"}) {Button(L("导入生成的 NSP")){store.importConverted(task)}}
                }
            }
        }
    }
}

struct TaskDiagnosticCard: View {
    @EnvironmentObject var store: Store
    let diagnostic: TaskDiagnostic
    @State private var expanded=false
    var body: some View {
        VStack(alignment:.leading,spacing:6) {
            Label(L(diagnostic.summary),systemImage:diagnostic.isWarning ? "exclamationmark.triangle" : "xmark.octagon")
                .font(.callout.weight(.medium)).foregroundStyle(diagnostic.isWarning ? .orange : .red)
            DisclosureGroup(L("诊断详情"),isExpanded:$expanded) {
                VStack(alignment:.leading,spacing:6) {
                    if !diagnostic.suggestion.isEmpty {Text(L(diagnostic.suggestion)).font(.caption).textSelection(.enabled)}
                    Text(diagnostic.code).font(.caption.monospaced()).foregroundStyle(.secondary)
                    if let stage=diagnostic.stage,!stage.isEmpty {Text(L("失败阶段：")+L(stage)).font(.caption).foregroundStyle(.secondary)}
                    if !diagnostic.detail.isEmpty {
                        Text(L("编译器输出（已脱敏）")).font(.caption).foregroundStyle(.secondary)
                        ScrollView {Text(diagnostic.detail).font(.caption.monospaced()).textSelection(.enabled).frame(maxWidth:.infinity,alignment:.leading)}.frame(maxHeight:160)
                    }
                }.frame(maxWidth:.infinity,alignment:.leading).padding(.top,4)
            }.disclosureGroupStyle(InlineGlassDisclosureStyle {
                Button(L("打开对应日志")) {store.reveal(store.diagnosticLogURL(diagnostic))}
                Button(L("复制错误摘要")) {store.copyDiagnostic(diagnostic)}
                Spacer(minLength:0)
            }).font(.caption)
        }.padding(10).frame(maxWidth:.infinity,alignment:.leading)
            .glassSurface(12)
    }
}
struct SettingsView: View {
    @EnvironmentObject var store: Store
    var body: some View {
        WorkspacePage {
            WorkspaceHeading(title:"设置",subtitle:"",symbol:"slider.horizontal.3") {
                Button(L("导出诊断包…"),action:store.exportDiagnostics).buttonStyle(.glass)
            }
            HStack(alignment:.top,spacing:16) {
                GlassPanel(title:"语言与外观",symbol:"paintpalette") {
                    VStack(alignment:.leading,spacing:6) {Text(L("语言")).font(.caption).foregroundStyle(.secondary);LanguagePicker().labelsHidden().controlSize(.large)}
                    VStack(alignment:.leading,spacing:6) {Text(L("外观")).font(.caption).foregroundStyle(.secondary);AppearancePicker().labelsHidden().controlSize(.large)}
                    Divider()
                    VStack(alignment:.leading,spacing:6) {
                        Text(L("默认游戏语言")).font(.caption).foregroundStyle(.secondary)
                        GameLanguagePicker().labelsHidden().controlSize(.large).frame(maxWidth:.infinity,alignment:.leading)
                    }
                }
                GlassPanel(title:"游戏库与玩家数据",symbol:"externaldrive") {
                    HStack {
                        Image(systemName:"folder").foregroundStyle(WorkspacePalette.accent)
                        Text(store.preferences.library.isEmpty ? L("未选择") : URL(fileURLWithPath:store.preferences.library).lastPathComponent).lineLimit(1).truncationMode(.middle)
                        Spacer()
                        Button(L("选择或切换游戏库…"),action:store.chooseLibrary).disabled(store.executionBusy).controlSize(.small)
                    }
                    HStack {
                        Label(L(store.keyStatus),systemImage:"key").font(.caption).foregroundStyle(.secondary)
                        Spacer()
                        Button(L("导入 prod.keys…"),action:store.importKeys).disabled(store.importingKeys).controlSize(.small)
                    }
                    Divider()
                    Toggle(L("导入后自动准备支持的游戏"),isOn:Binding(get:{store.prepareAfterImport},set:{store.prepareAfterImport=$0})).toggleStyle(.switch).controlSize(.small)
                }
            }
            NextendoPanel(model:store.nextendo)
            GlassPanel {
                HStack {
                    Label(L("运行与构建环境"),systemImage:"cpu").font(.headline)
                    Spacer()
                    Button(L("重新打开首次运行向导"),action:store.openOnboarding).controlSize(.small)
                    Button(L("重新检查")) {store.savePreferences();store.checkEnvironment()}.disabled(store.checkingEnvironment || store.executionBusy).controlSize(.small)
                }
                EnvironmentToolsView(showsRecheck:false)
                EnvironmentDetailsView()
            }
            GlassPanel {
                ViewThatFits(in:.horizontal) {
                    HStack(spacing:12) {
                        Label(L("键鼠与手柄映射"),systemImage:"gamecontroller").font(.headline)
                        Spacer()
                        inputMappingAction
                    }
                    VStack(alignment:.leading,spacing:12) {
                        Label(L("键鼠与手柄映射"),systemImage:"gamecontroller").font(.headline)
                        inputMappingAction
                    }
                }.controlSize(.small)
            }
            GlassPanel {
                HStack(spacing:12) {
                    Label {
                        Text(L("关于 LumaNX"))
                    } icon:{Image(systemName:"info.circle").foregroundStyle(WorkspacePalette.accent)}.font(.headline)
                    Text("LumaNX · \(Bundle.main.object(forInfoDictionaryKey:"CFBundleShortVersionString") as? String ?? L("开发版本"))")
                        .font(.caption).foregroundStyle(.secondary)
                    Spacer(minLength:0)
                    Button(L("开源许可与版权说明")){store.openDocumentation(.licenses)}.controlSize(.small)
                }
                Text(L("LumaNX 是 nxnative 的第三方图形界面，支持 Switch 游戏准备、macOS 启动及 iPhone / iPad 未签名 IPA 导出。与 Nintendo 无隶属或认可关系。")).font(.caption).foregroundStyle(.secondary)
            }
        }.buttonStyle(.glass).disclosureGroupStyle(GlassDisclosureStyle()).navigationTitle(L("设置"))
    }
    private var inputMappingAction:some View {
        Button(L("设置全局键鼠与手柄映射")) {store.inputGame=nil;store.editingInput=true}
    }

}

struct EnvironmentDetailsView:View {
    @EnvironmentObject var store:Store
    @State private var expanded=false
    var body:some View {
        DisclosureGroup(isExpanded:$expanded) {
            ToolChecks(flattened:true).padding(.top,12)
        } label:{
            HStack(spacing:10) {
                Image(systemName:"checkmark.shield").foregroundStyle(WorkspacePalette.accent).frame(width:20)
                Text(L("环境检查详情")).font(.callout.weight(.semibold)).fixedSize()
                EnvironmentSummary(compact:true)
                Spacer(minLength:8)
                if !store.checks.isEmpty {
                    Text(L("\(store.checks.filter{!$0.ok}.count) 项检查待处理")).font(.caption).foregroundStyle(.secondary)
                        .lineLimit(1)
                }
            }.padding(.vertical,2)
        }.tint(WorkspacePalette.accent)
    }
}

struct ToolChecks: View {
    @EnvironmentObject var store: Store
    var flattened=false
    @State private var showPassed=false
    private let groups=[("system","Mac 与图形"),("apple","Apple 工具链"),("engine","内置引擎"),("bundled","应用内置组件"),("storage","游戏库存储")]
    var body: some View {
        let passed=store.checks.filter(\.ok)
        VStack(alignment:.leading,spacing:12) {
            if flattened {
                checkGroups(store.checks)
            } else {
                checkGroups(store.checks.filter{!$0.ok})
                if !passed.isEmpty {
                    DisclosureGroup(isExpanded:$showPassed) {
                        VStack(alignment:.leading,spacing:12) {checkGroups(passed)}.padding(.top,8)
                    } label: {
                        Label(L("已通过的检查（\(passed.count) 项）"),systemImage:"checkmark.circle.fill")
                            .font(.callout).foregroundStyle(.teal)
                    }
                }
            }
        }.id(Localization.language)
            .onChange(of:store.checkingEnvironment) {_,checking in if checking {showPassed=false}}
    }
    @ViewBuilder private func checkGroups(_ checks:[ToolCheck])->some View {
        ForEach(groups,id:\.0) { group,title in
            let items=checks.filter {
                let key=$0.group ?? "system"
                return (groups.contains(where:{$0.0==key}) ? key : "system")==group
            }
            if !items.isEmpty {
                VStack(alignment:.leading,spacing:12) {
                    Text(L(title)).font(.headline)
                    ForEach(items) {check in EnvironmentCheckRow(check:check,flattened:flattened)}
                }
            }
        }
    }
}
struct EnvironmentCheckRow: View {
    @EnvironmentObject var store: Store
    let check: ToolCheck
    var flattened=false
    private var actionTitle:String {
        switch check.action {
        case "chooseEngine":return "选择 nxnative 目录…"
        case "prepareEngine":return "准备引擎工具"
        case "xcodeStore":return "获取 Xcode"
        case "openXcode":return "打开 Xcode 完成设置"
        case "installMetal":return "安装 Metal 编译组件"
        case "reinstall":return "下载完整应用"
        case "systemUpdate":return "打开软件更新"
        case "library":return "选择游戏库"
        default:return ""
        }
    }
    var body:some View {
        HStack(alignment:.top,spacing:10) {
            Image(systemName:check.ok ? "checkmark.circle.fill" : "exclamationmark.triangle.fill").foregroundStyle(check.ok ? .teal : .orange).padding(.top,2)
            VStack(alignment:.leading,spacing:5) {
                HStack {
                    Text(L(check.name)).fontWeight(.medium)
                    Spacer()
                    Text(L(check.required(for:"launch") ? "准备与启动" : check.required(for:"prepare") ? "准备时需要" : "首次准备工具时需要")).font(.caption2).foregroundStyle(.secondary)
                }
                Text(L(check.message)).font(.caption).foregroundStyle(.secondary).textSelection(.enabled)
                if flattened {
                    if let location=check.location,!location.isEmpty {
                        Text(location).font(.caption.monospaced()).foregroundStyle(.secondary)
                            .lineLimit(1).truncationMode(.middle).textSelection(.enabled).help(location)
                    }
                    if !check.ok {repairDetails}
                } else {
                    if let location=check.location {
                        DisclosureGroup(L("组件位置")) {
                            VStack(alignment:.leading,spacing:4) {
                                Text(L(check.group == "engine" ? "内置引擎或其私有工具缓存的当前位置。" : "随应用安装位置动态解析，以下是当前完整路径。")).font(.caption).foregroundStyle(.secondary)
                                Text(location).font(.caption.monospaced()).textSelection(.enabled)
                            }.padding(.top,4)
                        }.font(.caption)
                    }
                    if check.help != nil {
                        DisclosureGroup(L("安装与修复方法")) {
                            repairDetails.padding(.top,6)
                        }.font(.caption)
                    }
                }
            }
        }
    }
    private var repairDetails:some View {
        VStack(alignment:.leading,spacing:8) {
            if let help=check.help,!help.isEmpty {Text(L(help)).font(.caption).foregroundStyle(.secondary).textSelection(.enabled)}
            if !actionTitle.isEmpty,let action=check.action {
                Button(L(actionTitle)){store.repairEnvironment(action)}
                    .disabled(store.checkingEnvironment || store.executionBusy || action=="installMetal" && (!store.xcodeInitialized || store.metalInstalled) || action=="library" && !store.queue.isEmpty)
            }
            if let detail=check.detail,!detail.isEmpty {Text(detail).font(.caption.monospaced()).foregroundStyle(.secondary).textSelection(.enabled)}
            if let command=check.repairCommand,!command.isEmpty {
                Text(command).font(.caption.monospaced()).textSelection(.enabled)
                Button(L("复制修复命令")) {
                    NSPasteboard.general.clearContents()
                    NSPasteboard.general.setString(command,forType:.string)
                    store.notice="已复制修复命令，请在终端中手动执行。"
                }
            }
        }.controlSize(.small)
    }
}
struct EnvironmentSummary: View {
    @EnvironmentObject var store:Store
    var compact=false
    var body:some View {
        HStack {
            if store.checkingEnvironment {
                if compact {
                    Label(L("正在逐项验证环境，请稍候…"),systemImage:"circle.dotted").foregroundStyle(.secondary)
                } else {
                    VStack(alignment:.leading,spacing:6) {
                        Text(L("正在逐项验证环境，请稍候…"))
                        if let task=store.tasks.first(where:{$0.operation=="preflight" && $0.active}) {TaskProgressView(task:task,compact:true)}
                        else {ProgressView().progressViewStyle(.linear)}
                    }
                }
            }
            else if store.environmentReady {Label(L("构建与启动环境均已就绪"),systemImage:"checkmark.shield.fill").foregroundStyle(.teal)}
            else if store.runtimeReady {Label(L("可启动已准备的游戏，构建环境仍需修复"),systemImage:"checkmark.circle").foregroundStyle(.secondary)}
            else {Label(L("完成环境检查后再导入游戏"),systemImage:"wrench.and.screwdriver").foregroundStyle(.secondary)}
        }.font(compact ? .caption : .callout)
    }
}
struct EnvironmentSetupView: View {
    @EnvironmentObject var store:Store
    var body:some View {
        VStack(alignment:.leading,spacing:14) {
            EnvironmentSummary()
            EnvironmentToolsView()
            // Failed requirements stay visible during setup so the next action is clear.
            if store.checks.contains(where:{!$0.ok}) {ToolChecks()}
            else {
                CompactDisclosure(title:"环境检查详情",subtitle:"Xcode · Metal · nxnative",symbol:"checkmark.shield") {
                    ToolChecks()
                }
            }
            CompactDisclosure(title:"安装其他环境",symbol:"questionmark.circle") {
                Text(L("先准备 Mac 运行环境。需要 Apple Silicon、macOS 26 或更新系统、完整 Xcode 和 Metal 编译组件。检查通过后再导入玩家内容。"))
                Text(L("1. 获取完整 Xcode，打开一次，完成许可与初始组件安装。\n2. 选择 Xcode.app 并重新检查，缺少 Metal 时点击安装。\n3. 展开每项“安装与修复方法”查看具体步骤，全部通过后继续。"))
                Text(L("Python、Python 扩展、.NET 运行时、SPIRV-Cross、Zstandard 与 nxnative 随应用提供。首次准备工具无需单独下载引擎或安装 .NET SDK。"))
            }.font(.caption).foregroundStyle(.secondary)
        }
    }
}

struct OnboardingView: View {
    @EnvironmentObject var store: Store
    private var step:Int { store.onboardingStep }
    let titles=[L("检查并安装环境"),L("选择游戏库"),L("导入 prod.keys"),L("添加游戏")]
    var body: some View {
        VStack(alignment:.leading,spacing:16) {
            HStack(spacing:16) {
                BrandMark(size:48)
                VStack(alignment:.leading,spacing:5) {
                    Text(L("欢迎使用璃游")).font(.title2.bold())
                    Text(L("先准备环境，再导入密钥和游戏。")).foregroundStyle(.secondary)
                }
            }
            LanguagePicker().labelsHidden().frame(maxWidth:400)
            HStack {
                ForEach(0..<4) { i in
                    HStack {
                        Text("\(i+1)").font(.caption.bold()).frame(width:24,height:24).background(i<=step ? Color.teal : Color.secondary.opacity(0.2),in:Circle()).foregroundStyle(i<=step ? .white : .secondary)
                        Text(L(titles[i])).font(.caption)
                        if i<3 {Image(systemName:"chevron.right").foregroundStyle(.tertiary)}
                    }
                }
            }.padding(14).frame(maxWidth:.infinity,alignment:.leading).glassSurface(16).id(Localization.language)
            ScrollView {
                GlassPanel(title:titles[step],symbol:["checkmark.shield","folder","key","plus.circle"][step]) {
                    if step==0 {
                        EnvironmentSetupView()
                    } else if step==1 {
                        Text(L("游戏文件会复制到此位置，支持外置硬盘。请为大型游戏预留充足空间。璃游不附带游戏、密钥或固件，所有内容均由玩家自行导入。")).foregroundStyle(.secondary)
                        Button(L("选择游戏库文件夹…"),action:store.chooseLibrary).buttonStyle(.glassProminent)
                        Text(store.preferences.library.isEmpty ? L("尚未选择") : store.preferences.library).font(.callout).textSelection(.enabled)
                    } else if step==2 {
                        Text(L("NSP 等游戏包需要 prod.keys；NUP 与 Switch 2 已解包目录无需密钥，可跳过此步。")).foregroundStyle(.secondary)
                        Button(L("导入 prod.keys…"),action:store.importKeys).buttonStyle(.glassProminent).disabled(store.importingKeys)
                        Button(L("仅添加 NUP 或已解包游戏，跳过密钥")){store.onboardingStep=3}.disabled(store.importingKeys)
                        if let task=store.tasks.first(where:{$0.operation=="keys" && $0.active}) {TaskProgressView(task:task,compact:true)}
                        Label(L(store.keyStatus),systemImage:store.hasImportedKeys ? "checkmark.circle.fill" : "key").foregroundStyle(store.hasImportedKeys ? Color.teal : .secondary)
                        Text(L("导入时检查格式，首次读取游戏时验证解密能力。密钥仅保存在本机私有目录，源文件保持原样。")).font(.caption).foregroundStyle(.secondary)
                    } else {
                        Label(L("可以添加游戏"),systemImage:"checkmark.circle.fill").foregroundStyle(.teal)
                        Text(L("选择游戏包，或包含 base/exefs 与 base/romfs 的已解包根目录。更新需要合并后的完整 RomFS；导入后校验版本并准备 Mac 运行文件。")).foregroundStyle(.secondary)
                        Toggle(L("导入后自动准备支持的游戏"),isOn:Binding(get:{store.prepareAfterImport},set:{store.prepareAfterImport=$0}))
                        Text(L("文件齐全后加入准备队列；完成后由你点击“启动游戏”。可在设置中关闭自动准备。")).font(.caption).foregroundStyle(.secondary)
                        Label(L("环境检查已通过，导入后会再次检查准备条件。"),systemImage:"checkmark.shield").font(.caption).foregroundStyle(.secondary)
                    }
                }.frame(maxWidth:.infinity,alignment:.leading)
            }
            Divider()
            Text(L("可稍后在设置中继续。环境检查通过后才能导入和准备游戏。"))
                .font(.caption).foregroundStyle(.secondary)
            HStack {
                Button(L("退出璃游")) { store.quitApplication() }
                    .keyboardShortcut("q",modifiers:.command)
                Button(store.preferences.onboardingComplete ? L("关闭") : L("稍后设置"),action:store.deferOnboarding)
                    .keyboardShortcut(.cancelAction)
                Spacer()
                if step>0 {Button(L("上一步")){store.onboardingStep-=1}}
                if step==3 {Button(L("稍后添加")){store.finishOnboarding(addGames:false)}}
                Button(step==3 ? L("添加游戏…") : L("继续")) {
                    if step<3 {store.onboardingStep+=1}
                    else {store.finishOnboarding(addGames:true)}
                }.buttonStyle(.glassProminent).disabled(!store.environmentReady || step==1 && store.preferences.library.isEmpty || step==2 && (!store.hasImportedKeys || store.importingKeys))
            }
        }.padding(24).frame(width:860,height:660).background(LibraryBackdrop()).tint(WorkspacePalette.accent)
        .onAppear {store.checkEnvironmentAtStartup()}
        .alert(L("操作未完成"),isPresented:Binding(get:{store.error != nil},set:{if !$0 {store.error=nil}})) {
            let diagnostic=store.errorDiagnostic
            Button(L("知道了"),role:.cancel) {store.error=nil}
            if let diagnostic {
                Button(L("查看失败任务")) {store.showFailedTask()}
                Button(L("复制错误摘要")) {store.copyDiagnostic(diagnostic)}
            } else {Button(L("打开日志")) {store.reveal(store.diagnosticLogURL(nil))}}
        } message:{Text(store.failureMessage)}
    }
}

struct LanguagePicker: View {
    @EnvironmentObject var store: Store
    var body: some View {
        Picker(L("语言"),selection:Binding(get:{store.language},set:{store.language=$0})) {
            ForEach(AppLanguage.allCases) { language in Text(language.name).tag(language) }
        }.pickerStyle(.segmented).id("app-language-"+Localization.language)
    }
}

struct GameLanguagePicker: View {
    @EnvironmentObject var store: Store
    var gameId: String? = nil
    private var selection: Binding<String> {
        Binding(get:{
            if let gameId { return store.gameLanguageOverride(for:gameId)?.rawValue ?? "" }
            return store.defaultGameLanguage.rawValue
        },set:{ value in
            if let gameId { store.setGameLanguage(GameLanguage(rawValue:value),for:gameId) }
            else if let language=GameLanguage(rawValue:value) { store.defaultGameLanguage=language }
        })
    }
    private var picker: some View {
        Picker(L(gameId == nil ? "默认游戏语言" : "启动语言"),selection:selection) {
            if gameId != nil { Text(L("跟随默认（\(store.defaultGameLanguage.name)）")).tag("") }
            ForEach(GameLanguage.allCases) { language in Text(language.name).tag(language.rawValue) }
        }.pickerStyle(.menu).id("game-language-"+(gameId ?? "default")+"-"+Localization.language)
    }
    var body: some View {
        if gameId == nil { picker }
        else {
            HStack(spacing:10) {
                Image(systemName:"character.bubble").font(.system(size:15,weight:.medium)).foregroundStyle(Brand.accent).frame(width:20)
                Text(L("启动语言")).font(.callout.weight(.medium)).fixedSize()
                picker.labelsHidden().lineLimit(1).frame(maxWidth:.infinity)
            }.padding(12)
        }
    }
}

struct AppearancePicker: View {
    @EnvironmentObject var store: Store
    var body: some View {
        Picker(L("外观"),selection:Binding(get:{store.appearance},set:{store.appearance=$0})) {
            ForEach(AppAppearance.allCases) { appearance in Text(appearance.name).tag(appearance) }
        }.pickerStyle(.segmented).id("app-appearance-"+Localization.language)
    }
}
