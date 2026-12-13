import Foundation
import Testing
@testable import RssAllInOneApp

@Suite("Client contracts", .serialized)
struct ClientTests {
    @Test func sha1AndEpisodeChecksAreIndependentOfMediaAnalysis() throws {
        var record = Record(value: try JSONDecoder().decode(JSONValue.self, from: Data(#"""
        {"id":"a","details":{"media_analysis":{"enabled":false},"site_labels":{"mandarin":true}},
         "episode_check":{"state":"mismatch","local_count":30,"tmdb_count":32}}
        """#.utf8)))
        #expect(record.canAnalyze("sha1", qb: false))
        #expect(!record.canAnalyze("metadata", qb: false))
        #expect(!record.canAnalyze("episode", qb: false))
        #expect(record.posterStatus("episode").tone == .failure)
        #expect(record.posterStatus("episode").message == "集数不一致：本地 30 集 / TMDB 32 集")
        let labels = record.manualLabels(mandarin: true, effects: false, extended: true, directorsCut: true)
        #expect(!labels["mandarin_override"].flag)
        #expect(labels["extended"].flag && labels["directors_cut"].flag)
        record.value["state"] = .string("importing")
        #expect(!record.canAnalyze("sha1", qb: false))
    }

    @Test func posterStatusesKeepUnknownPartialAndNotApplicableNeutral() throws {
        let value = try JSONDecoder().decode(JSONValue.self, from: Data(#"""
        {"id":"media-a","media_type":"tv","details":{"sha1_status":{"state":"ready","completed":10,"total":10,"skipped":4},
        "media_analysis":{"enabled":true,"intro_enabled":true,"metadata":{"state":"failed","error":"读取失败"},
        "intro":{"state":"no_intro","completed":8,"total":8,"matched":7,"unmatched":1}}},
        "year_check":{"state":"mismatch","source_years":[2023],"expected_year":2022,"season":2}}
        """#.utf8))
        var record = Record(value: value)
        #expect(record.posterStatus("sha1").tone == .success)
        #expect(record.posterStatus("sha1").message.contains("跳过 4"))
        #expect(record.posterStatus("metadata").tone == .failure)
        #expect(record.posterStatus("metadata").message.contains("读取失败"))
        #expect(record.posterStatus("intro").tone == .neutral)
        #expect(record.posterStatus("intro").message == "片头：已检测 8/8 · 匹配 7 · 未匹配 1")
        #expect(record.posterStatus("year").tone == .failure)
        #expect(record.canAnalyze("intro", qb: false))
        #expect(!record.canAnalyze("intro", qb: true))
        record.value["media_id"] = .string("media-a")
        #expect(record.canAnalyze("intro", qb: true))
        record.value["media_type"] = .string("movie")
        #expect(record.posterStatus("intro").message == "片头：电影无需提取片头")
        #expect(!record.canAnalyze("intro", qb: false))
        let unknown = Record(value: .object([:]))
        for kind in ["sha1", "metadata", "intro", "year", "episode"] {
            #expect(unknown.posterStatus(kind).tone == .neutral)
        }
    }

    @Test func compactCardFieldsAndImportedInventoryUseServerMeaning() throws {
        var record = Record(value: try JSONDecoder().decode(JSONValue.self, from: Data(#"""
        {"id":"a","state":"imported","card_summary":{"resource_tokens":["2160p"],"customizations":["加长版@REMUX@U版"],"media_category":"外语电影"},
        "details":{"inventory":{"folder_status":"exists","total_files":8,"exists_count":2}}}
        """#.utf8)))
        #expect(record.resolution == "2160p")
        #expect(record.customization == "加长版@REMUX@U版")
        #expect(record.mediaCategory == "外语电影")
        #expect(record.inventorySummary.isEmpty)
        #expect(!record.inventoryIncomplete)
        record.value["details"]["inventory"]["refresh_mode"] = .string("saved_file_mappings")
        record.value["details"]["inventory"]["refreshed_at"] = .string("2026-11-20")
        #expect(record.inventorySummary == "目录已存在（2/8）")
        #expect(record.inventoryIncomplete)
    }

    @Test func directoryNameUsesServerPlanAndKeepsTitleSeparate() {
        var value: JSONValue = .object([
            "title": .string("茜茜皇后"),
            "details": .object(["inventory_plan": .object([
                "expected_directory": .string("茜茜皇后 (2022) - {tmdbid=131488}")
            ])])
        ])
        #expect(Record(value: value).directoryName == "茜茜皇后 (2022) - {tmdbid=131488}")
        #expect(Record(value: value).title == "茜茜皇后")
        value["card_summary"] = .object(["expected_directory": .string("服务器自定义目录")])
        #expect(Record(value: value).directoryName == "服务器自定义目录")
        value["card_summary"] = .object(["expected_directory": .string("")])
        #expect(Record(value: value).directoryName == "茜茜皇后 (2022) - {tmdbid=131488}")
        value["details"] = .object([:])
        value["target_name"] = .string("旧版服务器目录")
        #expect(Record(value: value).directoryName == "旧版服务器目录")
        value["recognition_state"] = .string("identified")
        value["card_summary"] = .object(["expected_directory": .string("茜茜皇后 (2022) - {tmdbid=131488}")])
        #expect(Record(value: value).directoryName == "茜茜皇后 (2022) - {tmdbid=131488}")
        #expect(Record(value: .object(["title": .string("未识别")])).directoryName.isEmpty)
    }

    @Test func batchActionsRequireASelectionAndCompatibleStates() {
        func record(_ state: String) -> Record {
            Record(value: .object(["id": .string(state), "state": .string(state)]))
        }
        let identified = record("identified")
        let pending = record("pending")
        let imported = record("imported")
        let unidentified = record("unidentified")
        #expect(!RecordBatchAction.queueImport.allows([], qb: false))
        #expect(RecordBatchAction.queueImport.allows([identified], qb: false))
        #expect(!RecordBatchAction.queueImport.allows([identified, pending], qb: false))
        #expect(RecordBatchAction.importMedia.allows([identified, pending], qb: false))
        #expect(!RecordBatchAction.importMedia.allows([identified, imported], qb: false))
        #expect(RecordBatchAction.deleteSource.allows([identified, unidentified], qb: false))
        #expect(!RecordBatchAction.deleteSource.allows([identified, imported], qb: false))
        #expect(RecordBatchAction.deleteQB.allows([identified], qb: true))
        #expect(!RecordBatchAction.deleteQB.allows([], qb: true))
        #expect(!RecordBatchAction.deleteSource.allows([identified], qb: true))
        #expect(!RecordBatchAction.deleteHardlinks.allows([identified], qb: false))
        #expect(RecordBatchAction.deleteBoth.allows([imported], qb: false))
    }

    @Test func preservesUnknownConfigurationFields() throws {
        let data = Data(#"{"config":{"enabled":true,"future":{"x":[1,"二",null]}},"tmdb_id":42}"#.utf8)
        var value = try JSONDecoder().decode(JSONValue.self, from: data)
        var config = value["config"]
        config["enabled"] = .bool(false)
        value["config"] = config
        let decoded = try JSONDecoder().decode(JSONValue.self, from: JSONEncoder().encode(value))
        #expect(decoded["config"]["future"]["x"].array.count == 3)
        #expect(decoded["tmdb_id"].text == "42")
        #expect(decoded["config"]["enabled"].flag == false)
    }

    @Test func forceUploadUsesImportStatesAndRejectsOtherCards() {
        func record(_ state: String) -> Record {
            Record(value: .object(["id": .string(state), "state": .string(state)]))
        }
        #expect(RecordBatchAction.forceUpload.rawValue == "force_upload")
        #expect(!RecordBatchAction.forceUpload.allows([], qb: false))
        let allowed = ["identified", "pending", "rolled_back"].map(record)
        #expect(RecordBatchAction.forceUpload.allows(allowed, qb: false))
        for state in ["unidentified", "existing", "importing", "imported"] {
            #expect(!RecordBatchAction.forceUpload.allows([allowed[0], record(state)], qb: false))
        }
        #expect(!RecordBatchAction.forceUpload.allows(allowed, qb: true))
    }

    @Test func cardIdentityIncludesDownloaderAndHash() {
        let a = Record(value: .object(["downloader_id": .string("A"), "info_hash": .string("hash")]))
        let b = Record(value: .object(["downloader_id": .string("B"), "info_hash": .string("hash")]))
        #expect(a.id != b.id)
        #expect(a.identityPayload["info_hash"].text == "hash")
    }

    @Test func downloadersWithoutNumericIDsHaveDistinctIdentities() {
        let a = Record(value: .object(["name": .string("SSD")]))
        let b = Record(value: .object(["name": .string("UP")]))
        #expect(a.id != b.id)
    }

    @Test func numberIDsKeepAllDigitsAndDoNotUseLocaleGrouping() {
        #expect(JSONValue.number(123456789).text == "123456789")
        #expect(JSONValue.number(1.25).text == "1.25")
    }

    @Test func legacySettingsKeepUnknownFieldsAndEditableRouteStructure() throws {
        let input = Data(#"{"future_flag":true,"cd2_token":"secret","source_routes":"[{\"name\":\"A\",\"prefix\":\"/A\",\"link_roots\":{\"default\":\"/link\"}}]"}"#.utf8)
        let original = try JSONDecoder().decode(JSONValue.self, from: input)
        let normalized = PluginDefaults.normalized(original)
        #expect(normalized["future_flag"].flag)
        #expect(normalized["cd2_token"].text == "secret")
        #expect(normalized["source_routes"].array.first?["enabled"].flag == true)
        #expect(normalized["source_routes"].array.first?["link_roots"]["default"].text == "/link")
    }

    @Test(arguments: ["http://nas:3033", "http://nas:3033/api/v1", "http://nas:3033/"])
    func buildsPluginURL(_ base: String) throws {
        let client = APIClient(config: ServerConfig(baseURL: base))
        let url = try client.url("plugin/RssAllInOne/media", query: [.init(name: "rss_task_ids", value: "a,b")])
        #expect(url.path == "/api/v1/plugin/RssAllInOne/media")
        #expect(URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems?.first?.value == "a,b")
    }

    @Test func keepsReverseProxyPrefixAndRejectsEmbeddedCredentials() throws {
        let client = APIClient(config: ServerConfig(baseURL: "https://nas/mp/"))
        #expect(try client.url("plugin/RssAllInOne").path == "/mp/api/v1/plugin/RssAllInOne")
        #expect(throws: APIError.self) {
            try APIClient(config: ServerConfig(baseURL: "https://name:password@nas")).url("overview")
        }
    }

    @Test func sourceLinkRemovesMaskedSecretsAndRejectsOtherSchemes() {
        #expect(safeWebURL("javascript:alert(1)") == nil)
        let url = safeWebURL("https://pt.example/details.php?id=123&passkey=***")
        #expect(url?.query == "id=123")
        #expect(safeWebURL("https://user:password@pt.example/details.php?id=1")?.user == nil)
    }

    @Test func showsCloudConflictAsExisting() {
        let card = Record(value: .object(["failure_message": .string("云端同路径文件大小不一致：本地=1，云端=2")]))
        #expect(card.failure == "云盘中已存在")
    }

    @Test func sendsStableIdentitiesAndBearerAuthentication() async throws {
        let session = testSession()
        MockProtocol.handler = { request in
            #expect(request.url?.path == "/api/v1/plugin/RssAllInOne/media/mark-unidentified")
            #expect(request.value(forHTTPHeaderField: "Authorization") == "Bearer sample-token")
            #expect(request.httpMethod == "POST")
            return (200, #"{"success":true,"message":"done"}"#)
        }
        let client = APIClient(config: ServerConfig(baseURL: "http://nas", token: "sample-token"), session: session)
        let result = try await client.send("media/mark-unidentified", body: .object(["media_id": .string("qb:a:hash")]))
        #expect(result["success"].flag)
    }

    @Test func applicationFailuresAreNotTreatedAsSuccess() async throws {
        MockProtocol.handler = { _ in (200, #"{"success":false,"message":"not allowed"}"#) }
        let client = APIClient(config: ServerConfig(baseURL: "http://nas"), session: testSession())
        do { _ = try await client.send("media/action"); Issue.record("Expected failure") }
        catch { #expect(error.localizedDescription == "not allowed") }
    }

    @Test func expiredLoginRequiresAuthentication() async throws {
        MockProtocol.handler = { _ in (401, #"{"detail":"expired"}"#) }
        let client = APIClient(config: ServerConfig(baseURL: "http://nas"), session: testSession())
        do { _ = try await client.get("overview"); Issue.record("Expected unauthorized") }
        catch APIError.unauthorized {} catch { Issue.record("Unexpected error: \(error)") }
    }

    @Test func healthViewCanReadFailureDiagnostics() async throws {
        MockProtocol.handler = { _ in (200, #"{"success":false,"startup_error":"SQLite unavailable"}"#) }
        let client = APIClient(config: ServerConfig(baseURL: "http://nas"), session: testSession())
        let reply = try await client.get("health", diagnostic: true)
        #expect(reply["startup_error"].text == "SQLite unavailable")
    }

    @Test func loginEncodesLiteralPlusAndIncludesOTP() async throws {
        MockProtocol.handler = { request in
            #expect(request.url?.path == "/api/v1/login/access-token")
            #expect(request.value(forHTTPHeaderField: "Authorization") == nil)
            let body = Self.body(request)
            #expect(body.contains("password=p%2Ba"))
            #expect(body.contains("otp_password=123456"))
            return (200, #"{"access_token":"new-token"}"#)
        }
        let client = APIClient(config: ServerConfig(baseURL: "http://nas"), session: testSession())
        #expect(try await client.login(username: "me", password: "p+a", otp: "123456") == "new-token")
    }

    @Test func fullTaskSnapshotLoadsEveryPage() async throws {
        MockProtocol.handler = { request in
            let items = URLComponents(url: request.url!, resolvingAgainstBaseURL: false)?.queryItems ?? []
            if items.first(where: { $0.name == "offset" })?.value == "0" {
                return (200, #"{"items":[{"id":"a"}],"total":2}"#)
            }
            return (200, #"{"items":[{"id":"b"}],"total":2}"#)
        }
        let client = APIClient(config: ServerConfig(baseURL: "http://nas"), session: testSession())
        #expect(try await client.allTasks().map { $0["id"].text } == ["a", "b"])
    }

    @Test func partialFailuresKeepServerSummaryAndIndividualReason() async throws {
        MockProtocol.handler = { _ in
            (200, #"{"success":false,"partial":true,"message":"部分完成","results":[{"success":true},{"success":false,"message":"被保护"}]}"#)
        }
        let client = APIClient(config: ServerConfig(baseURL: "http://nas"), session: testSession())
        do { _ = try await client.send("media/action"); Issue.record("Expected partial failure") }
        catch { #expect(error.localizedDescription == "部分完成\n被保护") }
    }

    private static func body(_ request: URLRequest) -> String {
        if let data = request.httpBody { return String(decoding: data, as: UTF8.self) }
        guard let stream = request.httpBodyStream else { return "" }
        stream.open()
        defer { stream.close() }
        var data = Data()
        var bytes = [UInt8](repeating: 0, count: 1024)
        while stream.hasBytesAvailable {
            let count = stream.read(&bytes, maxLength: bytes.count)
            if count <= 0 { break }
            data.append(contentsOf: bytes.prefix(count))
        }
        return String(decoding: data, as: UTF8.self)
    }

    private func testSession() -> URLSession {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [MockProtocol.self]
        return URLSession(configuration: configuration)
    }
}

final class MockProtocol: URLProtocol, @unchecked Sendable {
    private static let lock = NSLock()
    private static var callback: ((URLRequest) -> (Int, String))?
    static var handler: ((URLRequest) -> (Int, String))? {
        get { lock.lock(); defer { lock.unlock() }; return callback }
        set { lock.lock(); defer { lock.unlock() }; callback = newValue }
    }
    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func startLoading() {
        guard let handler = Self.handler, let url = request.url else { return }
        let (status, body) = handler(request)
        guard let response = HTTPURLResponse(url: url, statusCode: status, httpVersion: nil, headerFields: ["Content-Type": "application/json"]) else { return }
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: Data(body.utf8))
        client?.urlProtocolDidFinishLoading(self)
    }
    override func stopLoading() {}
}
