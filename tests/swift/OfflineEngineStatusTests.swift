import XCTest
@testable import LumaNX

final class OfflineEngineStatusTests: XCTestCase {
    func testSummaryOnlyShowsANewerRevision() {
        let built = String(repeating: "a", count: 40)
        let selected = String(repeating: "b", count: 40)
        var status = OfflineEngineStatus(builtRevision:built,selectedRevision:selected,change:nil)
        XCTAssertEqual(status.revisionSummary,"aaaaaaa")
        XCTAssertNil(status.comparisonURL)

        status.change = .different
        XCTAssertEqual(status.revisionSummary,"aaaaaaa")
        XCTAssertNil(status.comparisonURL)

        status.change = .update
        XCTAssertEqual(status.revisionSummary,"aaaaaaa → bbbbbbb")
        XCTAssertEqual(status.comparisonURL?.lastPathComponent,"\(built)...\(selected)")

        status.selectedRevision = built
        XCTAssertEqual(status.revisionSummary,"aaaaaaa")
        XCTAssertNil(status.comparisonURL)
    }
}
