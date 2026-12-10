import Foundation
import XCTest
@testable import LumaNX

final class ImportVersionWarningsTests: XCTestCase {
    func testWarnsOnlyAboutSelectedPackagesWithKnownOlderVersions() throws {
        let id = "010015100B514000"
        let title = "010015100B514800"
        let entry = try JSONDecoder().decode(ImportPreviewEntry.self,from:Data("""
        {"path":"/fixture.nup","name":"Fixture","format":"NUP","requiresKeys":false,"packages":[
          {"type":"base","version":0,"titleId":"\(id)","baseId":"\(id)"},
          {"type":"update","version":10,"titleId":"\(title)","baseId":"\(id)"}]}
        """.utf8))
        var game = Game(id:id,name:"Fixture",display:"",packages:[],hidden:false)
        game.ready = true
        game.runtimeInternalVersion = "v20"
        let review = ImportReview(libraryId:"fixture",entries:[entry])
        XCTAssertTrue(review.versionWarnings(for:entry,games:[game],selectedKeys:[]).isEmpty)
        let warnings = review.versionWarnings(for:entry,games:[game],selectedKeys:nil)
        XCTAssertEqual(warnings.count,1)
        XCTAssertTrue(warnings[0].contains("v10"))
        XCTAssertTrue(warnings[0].contains("v20"))
    }
}
