import SwiftUI

struct ImportPreviewEntry: Decodable, Identifiable {
    struct SubsetSizing: Decodable {
        struct Group: Decodable {
            let keys: Set<String>
            let tocBytes: Int64
            let dataBytes: Int64
        }
        let groups: [Group]
        let headerBytes: Int64
        let tocHeaderBytes: Int64

        func bytes(for selection: Set<String>) -> Int64 {
            let included = groups.filter { !$0.keys.isDisjoint(with:selection) }
            let table = tocHeaderBytes + included.reduce(0) { $0 + $1.tocBytes }
            return headerBytes + ((table + 15) / 16) * 16 + included.reduce(0) { $0 + $1.dataBytes }
        }
    }

    struct Package: Decodable {
        var key: String { "\(type):\(version):\(titleId)" }
        let type: String
        let version: Int
        let display: String?
        let titleId: String
        let baseId: String?
        let name: String?
        let standaloneBytes: Int64?
    }

    var id: String { path }
    let path: String
    let name: String
    let format: String
    let size: Int64?
    let subsetSizing: SubsetSizing?
    let requiresKeys: Bool
    let title: String?
    let packages: [Package]
    let requirements: [String]?
    let allowsPackageSelection: Bool?
    let allowsIndependentInstall: Bool?
    let canCopySave: Bool?
    let metadataDeferred: Bool?
    let error: String?
}

struct ImportReview: Identifiable {
    let id = UUID()
    let libraryId: String
    let entries: [ImportPreviewEntry]
    var previousSelections: [String:[String]] = [:]
    var previousIndependentNups: [String:Bool] = [:]

    func versionWarnings(for entry: ImportPreviewEntry, games: [Game], selectedKeys: Set<String>?) -> [String] {
        guard entry.error == nil else { return [] }
        let packages = entry.packages.filter { selectedKeys?.contains($0.key) ?? true }
        var messages: [String] = []
        for package in packages {
            guard let game = games.first(where: { $0.id == package.baseId }) else { continue }
            let version = "v\(package.version)"
            if game.packages.contains(where: {
                $0.titleId == package.titleId && $0.type == package.type && $0.version == package.version
            }) {
                messages.append(String(format:L("版本 %@ 已在游戏库中。"),version))
            }
            guard ["base","update"].contains(package.type),
                  !packages.contains(where: {
                      $0.baseId == package.baseId && ["base","update"].contains($0.type) && $0.version > package.version
                  }) else { continue }
            var knownVersions = game.packages.filter { ["base","update"].contains($0.type) }.map(\.version)
            if game.ready == true, let label = game.runtimeInternalVersion ?? game.runtimeVersion,
               label.hasPrefix("v"), let installed = Int(label.dropFirst()) {
                knownVersions.append(installed)
            }
            if let latest = knownVersions.max(), latest > package.version {
                messages.append(String(format:L("所选版本 %@ 早于已有版本 %@。"),version,"v\(latest)"))
            }
        }
        var seen = Set<String>()
        return messages.filter { seen.insert($0).inserted }
    }

}

struct ImportReviewView: View {
    @EnvironmentObject var store: Store
    let review: ImportReview
    @State private var selected: Set<String>
    @State private var prepare: Bool
    @State private var independentByPath: [String:Bool]
    @State private var packagesByPath: [String:Set<String>]

    init(review: ImportReview, prepare: Bool) {
        self.review = review
        _selected = State(initialValue:Set(review.entries.filter { $0.error == nil }.map(\.path)))
        _prepare = State(initialValue:prepare)
        _independentByPath = State(initialValue:Dictionary(uniqueKeysWithValues:review.entries.compactMap { entry in
            guard entry.allowsIndependentInstall == true, let copy = review.previousIndependentNups[entry.path] else { return nil }
            return (entry.path, copy && entry.canCopySave == true)
        }))
        _packagesByPath = State(initialValue:Dictionary(uniqueKeysWithValues:review.entries
            .filter { $0.allowsPackageSelection == true }
            .map { entry in
                let available = Set(entry.packages.map(\.key))
                let initial = review.previousSelections[entry.path].map { available.intersection($0) } ?? available
                return (entry.path,initial)
            }))
    }

    private var partialSelections: [String:[String]] {
        var result: [String:[String]] = [:]
        for entry in review.entries where selected.contains(entry.path) {
            if let keys = packagesByPath[entry.path], keys.count != entry.packages.count {
                result[entry.path] = keys.sorted()
            }
        }
        return result
    }

    private var invalidPackageSelection: Bool {
        partialSelections.values.contains { keys in
            !keys.contains { $0.hasPrefix("base:") || $0.hasPrefix("update:") }
        }
    }

    private func sizeLabel(_ bytes: Int64) -> String {
        ByteCountFormatter.string(fromByteCount:bytes,countStyle:.file)
    }

    private func selectedSize(for entry: ImportPreviewEntry) -> Int64? {
        guard selected.contains(entry.path) else { return nil }
        guard let keys = packagesByPath[entry.path], keys.count != entry.packages.count else { return entry.size }
        guard !keys.isEmpty else { return 0 }
        return entry.subsetSizing?.bytes(for:keys)
    }

    var body: some View {
        VStack(alignment:.leading,spacing:16) {
            Text(L("检查要导入的游戏")).font(.title2.bold())
            Text(L("请选择要复制到游戏库的文件或文件夹。")).foregroundStyle(.secondary)
            if review.entries.contains(where:{ $0.allowsPackageSelection == true }) {
                Text(L("可单独选择 NUP 内容。各内容大小按单独导入计算；共享数据只计入所选大小一次。"))
                    .font(.callout).foregroundStyle(.secondary)
            }
            List(review.entries) { entry in
                VStack(alignment:.leading,spacing:5) {
                    Toggle(entry.title ?? entry.name,isOn:Binding(
                        get:{ selected.contains(entry.path) },
                        set:{ if $0 { selected.insert(entry.path) } else { selected.remove(entry.path) } }
                    )).disabled(entry.error != nil).fontWeight(.medium)
                    Text([entry.format, entry.size.map { String(format:L("源文件：%@"),sizeLabel($0)) }, entry.title == nil ? nil : entry.name].compactMap { $0 }.joined(separator:" · "))
                        .textSelection(.enabled)
                    ForEach(Array(entry.packages.enumerated()),id:\.offset) { _, package in
                        let kind = ["base":L("本体"),"update":L("更新"),"dlc":"DLC"][package.type] ?? package.type
                        let internalVersion = "v\(package.version)"
                        let version = package.display.flatMap { $0.isEmpty || $0 == internalVersion ? nil : $0 } ?? internalVersion
                        let label = [package.name == entry.title ? nil : package.name, kind, version, package.titleId, package.standaloneBytes.map(sizeLabel)]
                            .compactMap { $0 }.joined(separator:" · ")
                        if entry.allowsPackageSelection == true {
                            Toggle(label,isOn:Binding(
                                get:{ packagesByPath[entry.path]?.contains(package.key) == true },
                                set:{ enabled in
                                    if enabled { packagesByPath[entry.path,default:[]].insert(package.key) }
                                    else { packagesByPath[entry.path]?.remove(package.key) }
                                }
                            )).padding(.leading,20).disabled(!selected.contains(entry.path) || entry.error != nil)
                        } else {
                            Text(label).textSelection(.enabled)
                        }
                    }
                    if let bytes = selectedSize(for:entry), entry.allowsPackageSelection == true {
                        Text(String(format:L("所选导入内容：%@"),sizeLabel(bytes))).fontWeight(.medium)
                    }
                    if entry.allowsIndependentInstall == true {
                        VStack(alignment:.leading,spacing:5) {
                            Toggle(L("独立安装"),isOn:Binding(
                                get:{ independentByPath[entry.path] != nil },
                                set:{ independentByPath[entry.path] = $0 ? false : nil }
                            ))
                            if independentByPath[entry.path] != nil && entry.canCopySave == true {
                                Toggle(L("从现有安装复制一次存档"),isOn:Binding(
                                    get:{ independentByPath[entry.path] == true },
                                    set:{ independentByPath[entry.path] = $0 }
                                )).padding(.leading,20)
                            }
                        }.disabled(!selected.contains(entry.path) || entry.error != nil)
                    }
                    if entry.metadataDeferred == true {
                        Text(L("此文件的详细内容将在导入时读取。"))
                    }
                    ForEach(Array((entry.requirements ?? []).enumerated()),id:\.offset) { _, warning in
                        Text(L(warning)).foregroundStyle(.orange)
                    }
                    if selected.contains(entry.path) && independentByPath[entry.path] == nil {
                        ForEach(review.versionWarnings(for:entry,games:store.games,selectedKeys:packagesByPath[entry.path]),id:\.self) { warning in
                            Label(warning,systemImage:"exclamationmark.triangle").foregroundStyle(.orange)
                        }
                    }
                    if let error = entry.error { Text(L(error)).foregroundStyle(.red) }
                }.font(.callout).padding(.vertical,6)
            }
            Toggle(L("导入后准备游戏"),isOn:$prepare)
            HStack {
                Spacer()
                Button(L("取消")) { store.importReview = nil }.keyboardShortcut(.cancelAction)
                Button(L("导入所选内容")) {
                    store.confirmImport(review,paths:selected,prepare:prepare,nupSelections:partialSelections,
                                        independentNups:independentByPath.filter { selected.contains($0.key) })
                }
                    .keyboardShortcut(.defaultAction)
                    .disabled(selected.isEmpty || invalidPackageSelection)
            }
        }.padding(22).frame(width:720,height:500)
    }
}
