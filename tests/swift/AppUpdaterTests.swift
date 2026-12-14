import CryptoKit
import Foundation
import XCTest
@testable import LumaNX

final class AppUpdaterTests: XCTestCase {
    private let version = "0.4.10"

    private func releaseJSON(version: String = "0.4.10", hash: String? = String(repeating:"a",count:64),
                             host: String = "github.com", prerelease: Bool = false) throws -> Data {
        let file = "LumaNX-\(version)-arm64.dmg"
        var asset: [String:Any] = [
            "name":file, "size":14, "browser_download_url":"https://\(host)/Xc1Ym/LumaNX/releases/download/v\(version)/\(file)",
        ]
        if let hash { asset["digest"] = "sha256:" + hash }
        return try JSONSerialization.data(withJSONObject:[
            "tag_name":"v"+version, "body":"## Changes\n- Better graphics.", "draft":false,
            "prerelease":prerelease, "assets":[asset],
        ])
    }

    func testOffersOnlyNewerStableOfficialReleasesWithAVerifiedDigest() throws {
        let result = try XCTUnwrap(AppUpdateRelease.decode(releaseJSON(),installed:"0.4.9"))
        XCTAssertEqual(result.version,version)
        XCTAssertTrue(result.notes.contains("Better graphics."))
        XCTAssertNil(try AppUpdateRelease.decode(releaseJSON(),installed:version))
        XCTAssertNil(try AppUpdateRelease.decode(releaseJSON(),installed:"0.5.0"))
        XCTAssertNil(try AppUpdateRelease.decode(releaseJSON(prerelease:true),installed:"0.4.9"))
        XCTAssertThrowsError(try AppUpdateRelease.decode(releaseJSON(host:"example.com"),installed:"0.4.9"))
        XCTAssertThrowsError(try AppUpdateRelease.decode(releaseJSON(hash:nil),installed:"0.4.9"))
    }

    func testDownloadVerificationRejectsChangedBytes() throws {
        try withFolder { folder in
            let image = folder.appendingPathComponent("fixture.dmg")
            let data = Data("verified bytes".utf8)
            try data.write(to:image)
            let release = makeRelease(data)
            XCTAssertNoThrow(try release.verify(image))
            try Data("tampered bytes".utf8).write(to:image)
            XCTAssertThrowsError(try release.verify(image))
        }
    }

    @MainActor func testInstallationIsBlockedByRunningPausedAndQueuedTasks() async throws {
        try withFolder { folder in
            let store = Store(privateRoot:folder)
            XCTAssertTrue(store.canInstallAppUpdate)
            for state in ["running","paused","queued","cancelling"] {
                store.tasks = [TaskRecord(id:"test",operation:"build",state:state)]
                XCTAssertFalse(store.canInstallAppUpdate)
            }
            store.tasks = [TaskRecord(id:"test",operation:"build",state:"completed")]
            XCTAssertTrue(store.canInstallAppUpdate)
            store.queue = ["waiting"]
            XCTAssertFalse(store.canInstallAppUpdate)
        }
    }

    func testStagesSignedDMGAndCanSwapBundlesWithoutChangingTheirContents() throws {
        try withFolder { folder in
            let volume = folder.appendingPathComponent("volume",isDirectory:true)
            let replacement = volume.appendingPathComponent("LumaNX.app",isDirectory:true)
            let destination = folder.appendingPathComponent("LumaNX.app",isDirectory:true)
            try writeBundle(replacement,version:version)
            try writeBundle(destination,version:"0.4.9")
            try tool("/usr/bin/codesign",["--force","--sign","-",replacement.path])
            let image = folder.appendingPathComponent("fixture.dmg")
            try tool("/usr/bin/hdiutil",["create","-srcfolder",volume.path,"-format","UDZO","-volname","UpdateFixture",image.path])
            let release = makeRelease(try Data(contentsOf:image))
            let staged = try AppUpdateInstaller.stage(image:image,release:release,destination:destination)
            XCTAssertEqual(try bundleVersion(destination),"0.4.9")
            XCTAssertEqual(try bundleVersion(staged),version)
            try AppUpdateInstaller.swap(staged,destination)
            XCTAssertEqual(try bundleVersion(destination),version)
            XCTAssertEqual(try bundleVersion(staged),"0.4.9")
            try AppUpdateInstaller.swap(staged,destination)
            XCTAssertEqual(try bundleVersion(destination),"0.4.9")
        }
    }

    func testRejectsSignedDMGWithoutArm64Executable() throws {
        try withFolder { folder in
            let volume = folder.appendingPathComponent("volume",isDirectory:true)
            let replacement = volume.appendingPathComponent("LumaNX.app",isDirectory:true)
            let destination = folder.appendingPathComponent("LumaNX.app",isDirectory:true)
            try writeBundle(replacement,version:version,architecture:"x86_64")
            try writeBundle(destination,version:"0.4.9")
            try tool("/usr/bin/codesign",["--force","--sign","-",replacement.path])
            let image = folder.appendingPathComponent("fixture.dmg")
            try tool("/usr/bin/hdiutil",["create","-srcfolder",volume.path,"-format","UDZO","-volname","UpdateFixture",image.path])
            let release = makeRelease(try Data(contentsOf:image))
            XCTAssertThrowsError(try AppUpdateInstaller.stage(image:image,release:release,destination:destination)) {
                XCTAssertEqual($0 as? AppUpdateError,.invalidApp)
            }
            XCTAssertEqual(try bundleVersion(destination),"0.4.9")
        }
    }

    func testRestartRestoresPreviousBundleIfNewAppExitsBeforeOpeningAWindow() throws {
        try withFolder { folder in
            let destination = folder.appendingPathComponent("LumaNX.app",isDirectory:true)
            let work = folder.appendingPathComponent(".LumaNX-update-" + UUID().uuidString,isDirectory:true)
            let previous = work.appendingPathComponent("Previous.app",isDirectory:true)
            try writeBundle(destination,version:version)
            try writeBundle(previous,version:"0.4.9")
            let opener = folder.appendingPathComponent("open-fixture")
            try Data("""
                #!/bin/sh
                if [ "$1" = "-W" ]; then exit 0; fi
                /usr/bin/touch "$(dirname "$2")/previous-reopened"
                """.utf8).write(to:opener)
            try FileManager.default.setAttributes([.posixPermissions:0o700],ofItemAtPath:opener.path)
            let helper = try AppUpdateInstaller.restartHelper(staged:previous,destination:destination,
                dataRoot:folder,exitingPID:Int32.max,opener:opener)
            try helper.run()
            helper.waitUntilExit()
            XCTAssertEqual(try bundleVersion(destination),"0.4.9")
            XCTAssertEqual(try bundleVersion(work.appendingPathComponent("Failed.app")),version)
            XCTAssertTrue(FileManager.default.fileExists(atPath:folder.appendingPathComponent("previous-reopened").path))
        }
    }

    func testStartupReceiptKeepsTheNewBundleWhenTheAppExits() throws {
        try withFolder { folder in
            let token = UUID()
            let destination = folder.appendingPathComponent("LumaNX.app",isDirectory:true)
            let work = folder.appendingPathComponent(".LumaNX-update-" + token.uuidString,isDirectory:true)
            let previous = work.appendingPathComponent("Previous.app",isDirectory:true)
            try writeBundle(destination,version:version)
            try writeBundle(previous,version:"0.4.9")
            let receipt = work.appendingPathComponent("startup-ready")
            AppUpdateInstaller.acknowledgeStartup(bundle:destination,arguments:["LumaNX","--lumanx-update-startup","invalid"])
            XCTAssertFalse(FileManager.default.fileExists(atPath:receipt.path))
            AppUpdateInstaller.acknowledgeStartup(bundle:destination,arguments:["LumaNX","--lumanx-update-startup",token.uuidString])
            XCTAssertTrue(FileManager.default.fileExists(atPath:receipt.path))
            let helper = try AppUpdateInstaller.restartHelper(staged:previous,destination:destination,
                dataRoot:folder,exitingPID:Int32.max,opener:URL(fileURLWithPath:"/usr/bin/true"))
            try helper.run()
            helper.waitUntilExit()
            XCTAssertEqual(helper.terminationStatus,0)
            XCTAssertEqual(try bundleVersion(destination),version)
            XCTAssertEqual(try bundleVersion(previous),"0.4.9")
        }
    }

    private func makeRelease(_ data: Data) -> AppUpdateRelease {
        let sha = SHA256.hash(data:data).map { String(format:"%02x",$0) }.joined()
        return AppUpdateRelease(version:version,notes:"",sha256:sha,size:Int64(data.count))
    }

    private func withFolder(_ run: (URL) throws -> Void) throws {
        let folder = FileManager.default.temporaryDirectory.resolvingSymlinksInPath().appendingPathComponent(UUID().uuidString,isDirectory:true)
        try FileManager.default.createDirectory(at:folder,withIntermediateDirectories:false)
        defer { try? FileManager.default.removeItem(at:folder) }
        try run(folder)
    }

    private func writeBundle(_ bundle: URL, version: String, architecture: String = "arm64") throws {
        let contents = bundle.appendingPathComponent("Contents",isDirectory:true)
        let binaries = contents.appendingPathComponent("MacOS",isDirectory:true)
        try FileManager.default.createDirectory(at:binaries,withIntermediateDirectories:true)
        let source = bundle.deletingLastPathComponent().appendingPathComponent("fixture.c")
        try Data("int main(void) { return 0; }".utf8).write(to:source)
        try tool("/usr/bin/clang",["-arch",architecture,source.path,"-o",binaries.appendingPathComponent("LumaNX").path])
        try FileManager.default.removeItem(at:source)
        let info = ["CFBundleIdentifier":"org.nsmac.launcher","CFBundleExecutable":"LumaNX",
                    "CFBundlePackageType":"APPL","CFBundleShortVersionString":version,"CFBundleVersion":"1"]
        try PropertyListSerialization.data(fromPropertyList:info,format:.xml,options:0)
            .write(to:contents.appendingPathComponent("Info.plist"))
    }

    private func bundleVersion(_ app: URL) throws -> String? {
        let data = try Data(contentsOf:app.appendingPathComponent("Contents/Info.plist"))
        let info = try PropertyListSerialization.propertyList(from:data,format:nil) as? [String:Any]
        return info?["CFBundleShortVersionString"] as? String
    }

    private func tool(_ path: String, _ arguments: [String]) throws {
        let process = Process()
        process.executableURL = URL(fileURLWithPath:path)
        process.arguments = arguments
        try process.run()
        process.waitUntilExit()
        XCTAssertEqual(process.terminationStatus,0,path)
    }
}
