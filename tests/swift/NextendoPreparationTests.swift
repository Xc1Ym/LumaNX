import XCTest
@testable import LumaNX
@testable import NextendoCore

final class NextendoPreparationTests: XCTestCase {
    private let title = "0100C2500FC20000"

    private func fixture(installed: String = "11.3.0", target: String? = "12.0.0") -> Game {
        let source = NSPPackage(titleId:title,baseId:title,version:2818048,type:"update",
                                name:"Splatoon 3",display:"12.0.0",path:"fixture",
                                size:1,sha256:"fixture",builds:[:])
        var game = Game(id:title,name:"Splatoon 3",display:installed,packages:[source],hidden:false,ready:true)
        game.runtimeRetailVersion = installed
        game.onlinePreparation = OnlinePreparation(version:target,issues:[])
        return game
    }

    private func catalog(expired: Bool = false, versions: [String] = ["11.3.0","12.0.0"]) -> NextendoCatalogSnapshot {
        let now = Date()
        let policy = NextendoGamePolicy(titleIDs:[title.lowercased()],name:"Splatoon 3",enabled:true,
                                        protocolName:"npln",requiredCapabilities:["versions.exact.v1"],
                                        versionPolicy:.exact(versions),recommendedVersion:versions.last)
        let verified = NextendoVerifiedCatalog(revision:25,issuedAt:now.addingTimeInterval(-60),
                                               expiresAt:now.addingTimeInterval(expired ? -1 : 600),games:[policy])
        return NextendoCatalogSnapshot(catalog:verified,fetchedAt:now,refreshError:nil)
    }

    func testUnsupportedInstalledVersionCanPrepareAnAcceptedImportedUpdate() {
        var game = fixture(installed:"1.2.0",target:"1.2.1")
        game.onlineReady = true
        game.onlineEngineVersion = "1.0.3"
        let status = NextendoPreparationStatus(game:game,catalog:catalog(versions:["1.2.1","1.2.2"]))
        XCTAssertTrue(status.canPrepare)
        XCTAssertEqual(status.engineSummary,"1.0.3")
        XCTAssertEqual(status.installedVersion,"1.2.0")
        XCTAssertEqual(status.targetVersion,"1.2.1")
        XCTAssertEqual(status.installedSupport,.unsupported)
        XCTAssertEqual(status.targetSupport,.supported)
        XCTAssertTrue(status.showsTarget)
        XCTAssertTrue(status.acceptedVersionsHelp.contains("1.2.1, 1.2.2"))
    }

    func testContainerLabelDoesNotOverrideTheVerifiedRuntimeVersion() {
        var game = fixture(installed:"1.2.0",target:"1.2.1")
        game.runtimeVersion = "1.2.1"
        game.runtimeRetailVersionSource = "container label"
        let status = NextendoPreparationStatus(game:game,catalog:catalog(versions:["1.2.1"]))
        XCTAssertEqual(status.installedVersion,"1.2.1")
        XCTAssertEqual(status.installedSupport,.supported)
        XCTAssertFalse(status.showsTarget)
        XCTAssertTrue(status.installedVersionHelp.contains("1.2.0"))

        game.runtimeRetailVersionSource = "control"
        let control = NextendoPreparationStatus(game:game,catalog:catalog(versions:["1.2.1"]))
        XCTAssertEqual(control.installedVersion,"1.2.0")
        XCTAssertEqual(control.installedSupport,.unsupported)
    }

    func testMatchingSupportedVersionUsesOneRowAndEngineUpdateUsesOneValue() {
        var game = fixture(installed:"12.0.0",target:"12.0.0")
        game.onlineReady = true
        game.onlineEngineVersion = "1.0.3"
        let current = NextendoPreparationStatus(game:game,catalog:catalog())
        XCTAssertEqual(current.engineSummary,"1.0.3")
        XCTAssertEqual(current.installedSupport,.supported)
        XCTAssertFalse(current.showsTarget)

        game.nextendoEngineUpdate = "1.0.4"
        let updated = NextendoPreparationStatus(game:game,catalog:catalog())
        XCTAssertEqual(updated.engineSummary,"1.0.3 → 1.0.4")
    }

    func testRebuildConfirmationShowsTargetOrBlockersWithoutRepeatingSharedIssue() {
        let status = NextendoPreparationStatus(game:fixture(installed:"11.2.0"),catalog:catalog())
        let both = GameRebuildOptions(offlineIssue:nil,onlineIssue:nil)
        XCTAssertTrue(status.rebuildMessage(both).contains("12.0.0"))
        let offlineOnly = GameRebuildOptions(offlineIssue:nil,onlineIssue:"Catalog unavailable")
        XCTAssertTrue(status.rebuildMessage(offlineOnly).contains("Catalog unavailable"))
        XCTAssertFalse(status.rebuildMessage(offlineOnly).contains("12.0.0"))
        let bothBlocked = GameRebuildOptions(offlineIssue:"Missing sources",onlineIssue:"Missing sources")
        XCTAssertEqual(status.rebuildMessage(bothBlocked),"Missing sources")
    }

    func testIneligibleBuildOrTitleCannotPrepare() {
        let incompatible = NextendoPreparationStatus(game:fixture(installed:"11.2.0",target:"11.2.0"),catalog:catalog())
        XCTAssertEqual(incompatible.eligibility,.versionNotAccepted(["11.3.0","12.0.0"]))
        XCTAssertFalse(incompatible.canPrepare)
        XCTAssertEqual(incompatible.targetSupport,.unsupported)
        XCTAssertTrue(incompatible.showsTarget)
        var unlisted = fixture()
        unlisted.id = "0400D4201C6EA000"
        let status = NextendoPreparationStatus(game:unlisted,catalog:catalog())
        XCTAssertEqual(status.eligibility,.notListed)
        XCTAssertFalse(status.canPrepare)
        XCTAssertNil(status.targetVersion)
    }

    func testMissingSourcesBlockPreparationAndUnknownDerivedVersionCanBeCheckedByWorker() {
        var missing = fixture()
        missing.packages = []
        let blocked = NextendoPreparationStatus(game:missing,catalog:catalog())
        XCTAssertEqual(blocked.eligibility,.accepted)
        XCTAssertFalse(blocked.canPrepare)
        let unknownVersion = NextendoPreparationStatus(game:fixture(target:nil),catalog:catalog())
        XCTAssertEqual(unknownVersion.eligibility,.versionUnknown)
        XCTAssertTrue(unknownVersion.canPrepare)
        XCTAssertTrue(unknownVersion.showsTarget)
        XCTAssertNil(unknownVersion.targetSupport)
    }

    func testUnavailableAndExpiredCatalogsCanBeRetried() {
        for snapshot in [nil, catalog(expired:true)] {
            let status = NextendoPreparationStatus(game:fixture(),catalog:snapshot)
            XCTAssertFalse(status.canPrepare)
            XCTAssertTrue(status.canRetryCatalog)
            XCTAssertTrue(status.acceptedVersions.isEmpty)
            XCTAssertFalse(status.showsTarget)
            XCTAssertNotNil(status.reason)
        }
    }
    func testPatchFreeMarioKartWorldIsEligibleWithoutAnEntryInThePatchCatalog() {
        var game=fixture(target:"1.8.0")
        game.id="0400C3F00006E000"
        game.onlinePreparation?.patchFree=true
        let status=NextendoPreparationStatus(game:game,catalog:catalog())
        XCTAssertTrue(status.canPrepare)
        XCTAssertEqual(status.acceptedVersions,["1.8.0"])
        XCTAssertEqual(status.targetVersion,"1.8.0")
    }

    func testRebuildChoicesRequireAnExistingOnlineBuildAndConfiguredEngine() {
        var game = fixture()
        XCTAssertFalse(game.preparesOnline(onlineEngineDir:"/engine"))
        game.onlineReady = true
        XCTAssertTrue(game.preparesOnline(onlineEngineDir:"/engine"))
        XCTAssertFalse(game.preparesOnline(onlineEngineDir:nil))
    }

    func testCatalogFlagForOfflinePlayFromTheOnlineBuildDecodes() throws {
        let data = Data(#"{"id":"\#(title)","name":"Splatoon 3","display":"12.0.0","packages":[],"hidden":false,"ready":true,"onlineReady":true,"offlineFromOnline":true}"#.utf8)
        let game = try JSONDecoder().decode(Game.self,from:data)
        XCTAssertEqual(game.offlineFromOnline,true)
        XCTAssertTrue(game.preparesOnline(onlineEngineDir:"/engine"))
    }
}
