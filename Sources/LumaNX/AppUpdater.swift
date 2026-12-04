import AppKit
import CryptoKit
import Darwin
import Foundation

struct AppUpdateRelease: Codable, Equatable, Sendable {
    let version: String
    let notes: String
    let sha256: String
    let size: Int64

    private static let repository = "https://github.com/Xc1Ym/LumaNX"
    static let latest = URL(string: "https://api.github.com/repos/Xc1Ym/LumaNX/releases/latest")!
    var filename: String { "LumaNX-\(version)-arm64.dmg" }
    var downloadURL: URL { URL(string: Self.repository + "/releases/download/v\(version)/\(filename)")! }

    static func versionParts(_ text: String) -> [Int]? {
        guard text.range(of: #"^[0-9]{1,9}\.[0-9]{1,9}\.[0-9]{1,9}\z"#, options:.regularExpression) != nil else {
            return nil
        }
        return text.split(separator:".").compactMap { Int($0) }
    }

    func isNewer(than installed: String) -> Bool {
        guard let current = Self.versionParts(installed), let offered = Self.versionParts(version) else { return false }
        return current.lexicographicallyPrecedes(offered)
    }

    var usable: Bool {
        Self.versionParts(version) != nil &&
        sha256.range(of:#"^[0-9a-f]{64}\z"#,options:.regularExpression) != nil &&
        size > 0 && size <= 2 * 1024 * 1024 * 1024
    }

    private struct GitHubRelease: Decodable {
        struct Asset: Decodable {
            let name: String
            let size: Int64
            let digest: String?
            let browser_download_url: URL
        }
        let tag_name: String
        let body: String?
        let draft: Bool
        let prerelease: Bool
        let assets: [Asset]
    }

    static func decode(_ data: Data, installed: String) throws -> Self? {
        guard data.count <= 512 * 1024 else { throw AppUpdateError.invalidRelease }
        let release = try JSONDecoder().decode(GitHubRelease.self,from:data)
        guard !release.draft, !release.prerelease, release.tag_name.hasPrefix("v") else { return nil }
        let version = String(release.tag_name.dropFirst())
        guard let parts = versionParts(version), let installedParts = versionParts(installed),
              installedParts.lexicographicallyPrecedes(parts) else { return nil }
        let assets = release.assets.filter { $0.name == "LumaNX-\(version)-arm64.dmg" }
        guard assets.count == 1, let asset = assets.first, let digest = asset.digest,
              digest.hasPrefix("sha256:") else { throw AppUpdateError.invalidRelease }
        let update = Self(version:version,notes:release.body ?? "",sha256:String(digest.dropFirst(7)),size:asset.size)
        guard update.usable, asset.browser_download_url == update.downloadURL else { throw AppUpdateError.invalidRelease }
        return update
    }

    func verify(_ image: URL) throws {
        let values = try image.resourceValues(forKeys:[.isRegularFileKey,.isSymbolicLinkKey,.fileSizeKey])
        guard usable, values.isRegularFile == true, values.isSymbolicLink != true,
              values.fileSize.map(Int64.init) == size else { throw AppUpdateError.invalidDownload }
        let handle = try FileHandle(forReadingFrom:image)
        defer { try? handle.close() }
        var hash = SHA256()
        while let chunk = try handle.read(upToCount:1024 * 1024), !chunk.isEmpty {
            try Task.checkCancellation()
            hash.update(data:chunk)
        }
        let result = hash.finalize().map { String(format:"%02x",$0) }.joined()
        guard result == sha256 else { throw AppUpdateError.invalidDownload }
    }
}

enum AppUpdateError: LocalizedError, Equatable {
    case invalidRelease, invalidDownload, invalidApp, unavailable, busy, installationFailed

    var errorDescription: String? {
        switch self {
        case .invalidRelease: return L("无法验证此版本的发布信息。")
        case .invalidDownload: return L("下载文件未通过校验。请重新下载更新。")
        case .invalidApp: return L("下载的应用未通过版本或签名校验。")
        case .unavailable: return L("无法连接 LumaNX 发布服务。请稍后重试。")
        case .busy: return L("请等待当前任务结束后再安装更新。")
        case .installationFailed: return L("无法替换 LumaNX。请检查应用所在文件夹的写入权限。")
        }
    }
}

private final class AppUpdateRedirects: NSObject, URLSessionTaskDelegate {
    static func allowed(_ url: URL?) -> Bool {
        guard let url, url.scheme == "https", url.port == nil, url.user == nil, url.password == nil else { return false }
        return ["github.com","api.github.com","release-assets.githubusercontent.com","objects.githubusercontent.com"]
            .contains(url.host ?? "")
    }
    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest, completionHandler: @escaping (URLRequest?) -> Void) {
        completionHandler(Self.allowed(request.url) ? request : nil)
    }
}

@MainActor final class AppUpdater: ObservableObject {
    @Published private(set) var release: AppUpdateRelease?
    @Published private(set) var downloaded = false
    @Published private(set) var activity: Activity?
    @Published private(set) var message: String?
    @Published var showingDetails = false

    enum Activity { case download, install }

    private let storage: URL
    private let app: URL
    let installedVersion: String
    private var lastCheck: Date?
    private let session: URLSession

    init(storage: URL, bundle: Bundle = .main) {
        self.storage = storage
        app = bundle.bundleURL
        installedVersion = (bundle.object(forInfoDictionaryKey:"CFBundleShortVersionString") as? String) ?? ""
        let configuration = URLSessionConfiguration.ephemeral
        configuration.timeoutIntervalForRequest = 25
        configuration.timeoutIntervalForResource = 600
        configuration.httpShouldSetCookies = false
        session = URLSession(configuration:configuration,delegate:AppUpdateRedirects(),delegateQueue:nil)
    }

    private var record: URL { storage.appendingPathComponent("release.json") }
    private func image(_ release: AppUpdateRelease) -> URL { storage.appendingPathComponent(release.sha256 + ".dmg") }

    func check() async {
        guard activity == nil, lastCheck.map({ Date().timeIntervalSince($0) >= 6 * 3600 }) ?? true,
              AppUpdateRelease.versionParts(installedVersion) != nil else { return }
        lastCheck = Date()
        if release == nil, let data = try? Data(contentsOf:record), data.count <= 512 * 1024,
           let saved = try? JSONDecoder().decode(AppUpdateRelease.self,from:data),
           saved.usable, saved.isNewer(than:installedVersion), FileManager.default.fileExists(atPath:image(saved).path) {
            release = saved
            downloaded = true
        }
        do {
            var request = URLRequest(url:AppUpdateRelease.latest)
            request.setValue("application/vnd.github+json",forHTTPHeaderField:"Accept")
            let (data,response) = try await session.data(for:request)
            try Self.checkResponse(response)
            let available = try AppUpdateRelease.decode(data,installed:installedVersion)
            if activity == nil, available != release {
                release = available
                downloaded = false
            }
        } catch {
            // A previously downloaded and verified image remains available offline.
        }
    }

    private static func checkResponse(_ response: URLResponse) throws {
        guard let http = response as? HTTPURLResponse, http.statusCode == 200, AppUpdateRedirects.allowed(http.url) else {
            throw AppUpdateError.unavailable
        }
    }

    func run(install: Bool, canInstall: @MainActor () -> Bool, quit: @MainActor () -> Void) async {
        guard activity == nil, let release else { return }
        message = nil
        guard !install || canInstall() else {
            message = AppUpdateError.busy.errorDescription
            return
        }
        activity = downloaded ? .install : .download
        defer { activity = nil }
        let image = image(release)
        do {
            if !downloaded {
                let (temporary,response) = try await session.download(from:release.downloadURL)
                defer { try? FileManager.default.removeItem(at:temporary) }
                try Self.checkResponse(response)
                try FileManager.default.createDirectory(at:storage,withIntermediateDirectories:true,
                                                         attributes:[.posixPermissions:0o700])
                try await Task.detached { try release.verify(temporary) }.value
                if FileManager.default.fileExists(atPath:image.path) { try FileManager.default.removeItem(at:image) }
                try FileManager.default.moveItem(at:temporary,to:image)
                try JSONEncoder().encode(release).write(to:record,options:.atomic)
                downloaded = true
            }

            guard install else { showingDetails = false; return }
            guard canInstall() else { throw AppUpdateError.busy }
            activity = .install
            let destination = app
            let staged = try await Task.detached {
                try AppUpdateInstaller.stage(image:image,release:release,destination:destination)
            }.value
            do {
                guard canInstall() else { throw AppUpdateError.busy }
                try AppUpdateInstaller.activate(staged:staged,destination:destination,release:release,
                                                dataRoot:storage.deletingLastPathComponent())
            } catch {
                try? FileManager.default.removeItem(at:staged.deletingLastPathComponent())
                throw error
            }
            showingDetails = false
            quit()
        } catch {
            if error as? AppUpdateError == .invalidDownload {
                downloaded = false
            }
            message = (error as? AppUpdateError)?.errorDescription ?? L("无法完成更新，请稍后重试。")
            showingDetails = true
        }
    }
}


enum AppUpdateInstaller {
    private static func run(_ tool: String, _ arguments: [String]) throws {
        let process = Process()
        process.executableURL = URL(fileURLWithPath:tool)
        process.arguments = arguments
        process.standardOutput = FileHandle.nullDevice
        process.standardError = FileHandle.nullDevice
        try process.run()
        process.waitUntilExit()
        guard process.terminationStatus == 0 else { throw AppUpdateError.invalidApp }
    }

    static func stage(image: URL, release: AppUpdateRelease, destination: URL) throws -> URL {
        try release.verify(image)
        let fm = FileManager.default
        let parent = destination.deletingLastPathComponent()
        guard destination.pathExtension == "app", destination.path == destination.resolvingSymlinksInPath().path,
              fm.isWritableFile(atPath:parent.path) else { throw AppUpdateError.installationFailed }
        let work = parent.appendingPathComponent(".LumaNX-update-" + UUID().uuidString, isDirectory:true)
        do {
            try fm.createDirectory(at:work,withIntermediateDirectories:false,attributes:[.posixPermissions:0o700])
        } catch { throw AppUpdateError.installationFailed }
        let mount = work.appendingPathComponent("image",isDirectory:true)
        var installed = false
        var attached = false
        defer {
            if attached, (try? run("/usr/bin/hdiutil", ["detach",mount.path])) != nil { attached = false }
            if !installed && !attached { try? fm.removeItem(at:work) }
        }
        try fm.createDirectory(at:mount,withIntermediateDirectories:false)
        try run("/usr/bin/hdiutil",["attach","-readonly","-nobrowse","-noautoopen","-mountpoint",mount.path,image.path])
        attached = true
        let mounted = mount.appendingPathComponent("LumaNX.app",isDirectory:true)
        let staged = work.appendingPathComponent("Previous.app",isDirectory:true)
        guard mounted.path == mounted.resolvingSymlinksInPath().path else { throw AppUpdateError.invalidApp }
        try run("/usr/bin/ditto",[mounted.path,staged.path])
        let plistURL = staged.appendingPathComponent("Contents/Info.plist")
        guard let info = try PropertyListSerialization.propertyList(from:Data(contentsOf:plistURL),format:nil) as? [String:Any],
              info["CFBundleIdentifier"] as? String == "org.nsmac.launcher",
              info["CFBundleShortVersionString"] as? String == release.version,
              info["CFBundleExecutable"] as? String == "LumaNX" else { throw AppUpdateError.invalidApp }
        guard Bundle(url:staged)?.executableArchitectures?.contains(where: { $0.int32Value == CPU_TYPE_ARM64 }) == true else {
            throw AppUpdateError.invalidApp
        }
        try run("/usr/bin/codesign",["--verify","--deep","--strict",staged.path])
        try run("/usr/bin/hdiutil",["detach",mount.path])
        attached = false
        try fm.removeItem(at:mount)
        installed = true
        return staged
    }

    // Both bundles are on the same filesystem. The app path always names a complete bundle.
    static func swap(_ a: URL, _ b: URL) throws {
        let result = a.path.withCString { first in
            b.path.withCString { second in renamex_np(first,second,UInt32(RENAME_SWAP)) }
        }
        guard result == 0 else { throw AppUpdateError.installationFailed }
    }

    @MainActor static func activate(staged: URL, destination: URL, release: AppUpdateRelease, dataRoot: URL) throws {
        let info = destination.appendingPathComponent("Contents/Info.plist")
        guard let dictionary = try PropertyListSerialization.propertyList(from:Data(contentsOf:info),format:nil) as? [String:Any],
              dictionary["CFBundleIdentifier"] as? String == "org.nsmac.launcher",
              let version = dictionary["CFBundleShortVersionString"] as? String, release.isNewer(than:version) else {
            throw AppUpdateError.installationFailed
        }
        try swap(staged,destination)
        let helper = Process()
        helper.executableURL = URL(fileURLWithPath:"/bin/sh")
        // Pass paths as arguments. Once this process exits, open the replacement at the same path.
        helper.arguments = ["-c","""
            attempts=0
            while [ "$attempts" -lt 150 ]; do
                if ! /bin/kill -0 "$1" 2>/dev/null; then
                    /usr/bin/open -n "$2" --args --data-root "$4" && exit 0
                    if /bin/mv "$2" "$3/Failed.app"; then
                        if /bin/mv "$3/Previous.app" "$2"; then
                            /usr/bin/open -n "$2" --args --data-root "$4"
                        else
                            /bin/mv "$3/Failed.app" "$2"
                        fi
                    fi
                    exit 1
                fi
                /bin/sleep 0.2
                attempts=$((attempts + 1))
            done
            ""","lumanx-restart",String(ProcessInfo.processInfo.processIdentifier),destination.path,staged.deletingLastPathComponent().path,dataRoot.path]
        helper.standardOutput = FileHandle.nullDevice
        helper.standardError = FileHandle.nullDevice
        do { try helper.run() }
        catch {
            try swap(staged,destination)
            throw AppUpdateError.installationFailed
        }
    }
}
