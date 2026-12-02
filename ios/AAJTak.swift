import SwiftUI
import SafariServices
import UniformTypeIdentifiers

struct Topic: Codable, Identifiable {
    let id: String
    let name: String
    let exclusions: String
    let language: String
    let demo: Int
}
struct NewsCard: Codable, Identifiable {
    let id: String
    let topic_id: String
    let title: String
    let summary: String
    let kind: String
    let access: String
    let publisher: String
    let url: String
    let updated_at: String
    let demo: Bool
    let ready: Bool
    let stale: Bool
    let saved: Bool
    let followed: Bool
    let source_count: Int
    let edition_count: Int
    let limitations: [String]
    let questions: [String]
}
struct FeedResponse: Codable {
    let items: [NewsCard]
    let has_more: Bool
    let next_offset: Int
}
struct Citation: Codable, Identifiable {
    var id: String { source_id + quote }
    let source_id: String
    let quote: String
    let url: String
    let publisher: String
}
struct DraftBody: Codable {
    let headline: String
    let summary: String
    let citations: [Citation]
    let limitations: [String]
    let questions: [String]
}
struct Edition: Codable, Identifiable {
    let id: String
    let created_at: String
    let body: DraftBody
}
struct Source: Codable, Identifiable {
    let id: String
    let title: String
    let content: String
    let publisher: String
    let url: String
    let revision: Int
}
struct Answer: Codable, Identifiable {
    let id: String
    let question: String
    let body: DraftBody
}
struct StoryDetail: Codable {
    let id: String
    let topic_id: String
    let title: String
    let summary: String
    let access: String
    let stale: Bool
    let demo: Bool
    let saved: Bool
    let followed: Bool
    let sources: [Source]
    let editions: [Edition]
    let answers: [Answer]
}
struct TaskState: Codable {
    let calls: Int
    let max_calls: Int
    let tools: Int
    let tokens: Int
    let elapsed: Double
}
struct ResearchEvent: Codable, Identifiable {
    var id: Int { seq }
    let seq: Int
    let kind: String
    let message: String
}
struct ResearchTask: Codable, Identifiable {
    let id: String
    let status: String
    let error: String?
    let state: TaskState
    let events: [ResearchEvent]
    var active: Bool { ["queued", "running", "paused"].contains(status) }
}
struct DemoResponse: Codable {
    let topic: Topic
    let story_id: String
}
struct TopicRequest: Encodable {
    let name: String
    let exclusions: String
    let language: String
}
struct QuestionRequest: Encodable { let question: String }
struct CardPatch: Encodable { var saved: Bool? = nil; var followed: Bool? = nil }
struct EmptyRequest: Encodable {}

@MainActor
final class Newsroom: ObservableObject {
    @Published var topics: [Topic] = []
    @Published var cards: [NewsCard] = []
    @Published var tasks: [ResearchTask] = []
    @Published var error: String?
    @Published var busy = false
    @Published var hasMore = false
    @Published var selectedTopic = ""
    @Published var baseURL: String = UserDefaults.standard.string(forKey: "server") ?? "https://intelligence-cache-release-bottom.trycloudflare.com"
    private var nextOffset = 0
    private var cacheURL: URL { FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0].appendingPathComponent("saved-feed.json") }

    init() {
        if let data = try? Data(contentsOf: cacheURL), let cached = try? JSONDecoder().decode([NewsCard].self, from: data) { cards = cached }
    }
    func endpoint(_ path: String) throws -> URL {
        guard let url = URL(string: baseURL.trimmingCharacters(in: CharacterSet(charactersIn: "/")) + "/api" + path), ["https", "http"].contains(url.scheme ?? "") else { throw URLError(.badURL) }
        return url
    }
    func get<T: Decodable>(_ path: String) async throws -> T {
        var request = URLRequest(url: try endpoint(path)); request.timeoutInterval = 20
        let (data, response) = try await URLSession.shared.data(for: request)
        try verify(data, response)
        return try JSONDecoder().decode(T.self, from: data)
    }
    func send<T: Decodable, B: Encodable>(_ path: String, _ body: B, method: String = "POST") async throws -> T {
        var request = URLRequest(url: try endpoint(path)); request.httpMethod = method; request.timeoutInterval = 30
        request.setValue("application/json", forHTTPHeaderField: "Content-Type"); request.httpBody = try JSONEncoder().encode(body)
        let (data, response) = try await URLSession.shared.data(for: request)
        try verify(data, response)
        return try JSONDecoder().decode(T.self, from: data)
    }
    private func verify(_ data: Data, _ response: URLResponse) throws {
        guard let http = response as? HTTPURLResponse, (200..<300).contains(http.statusCode) else {
            throw NSError(domain: "AAJTAK", code: 1, userInfo: [NSLocalizedDescriptionKey: String(data: data, encoding: .utf8) ?? "The server is unavailable."])
        }
    }
    func load(more: Bool = false) async {
        guard !busy else { return }
        busy = true; defer { busy = false }
        do {
            let fetchedTopics: [Topic] = try await get("/topics")
            topics = fetchedTopics
            let query = selectedTopic.addingPercentEncoding(withAllowedCharacters: .urlQueryAllowed) ?? ""
            let response: FeedResponse = try await get("/feed?topic_id=\(query)&offset=\(more ? nextOffset : 0)&limit=12")
            cards = more ? cards + response.items : response.items
            hasMore = response.has_more; nextOffset = response.next_offset
            tasks = try await get("/tasks?topic_id=\(query)")
            if let data = try? JSONEncoder().encode(cards.filter(\.saved)) { try? data.write(to: cacheURL, options: .atomic) }
            error = nil
        } catch { self.error = error.localizedDescription }
    }
    func demo() async {
        do {
            let response: DemoResponse = try await send("/demo", EmptyRequest())
            selectedTopic = response.topic.id
            await load()
        } catch { self.error = error.localizedDescription }
    }
    func research() async {
        guard !selectedTopic.isEmpty else { error = "Choose a topic to research."; return }
        do { let _: ResearchTask = try await send("/topics/\(selectedTopic)/research", EmptyRequest()); await load() }
        catch { self.error = error.localizedDescription }
    }
    func follow(name: String, exclusions: String, language: String) async -> Bool {
        do {
            let profile: Topic = try await send("/topics", TopicRequest(name: name, exclusions: exclusions, language: language))
            selectedTopic = profile.id
            let _: ResearchTask = try await send("/topics/\(profile.id)/research", EmptyRequest())
            await load(); return true
        } catch { self.error = error.localizedDescription; return false }
    }
    func patch(_ card: NewsCard) async {
        do { let _: StoryDetail = try await send("/cards/\(card.id)", CardPatch(saved: !card.saved), method: "PATCH"); await load() }
        catch { self.error = error.localizedDescription }
    }
}

@main
struct AAJTakApp: App {
    @StateObject private var newsroom = Newsroom()
    var body: some Scene { WindowGroup { RootView().environmentObject(newsroom).tint(Color(red: 0.19, green: 0.36, blue: 0.28)) } }
}

struct RootView: View {
    @EnvironmentObject var news: Newsroom
    var body: some View {
        TabView {
            ReadingView(mode: "feed").tabItem { Label("Feed", systemImage: "newspaper") }
            ExploreView().tabItem { Label("Explore", systemImage: "safari") }
            ReadingView(mode: "following").tabItem { Label("Following", systemImage: "bell") }
            ReadingView(mode: "saved").tabItem { Label("Library", systemImage: "bookmark") }
        }
        .task {
            while !Task.isCancelled {
                await news.load()
                try? await Task.sleep(for: .seconds(4))
            }
        }
    }
}

struct ReadingView: View {
    @EnvironmentObject var news: Newsroom
    let mode: String
    @State private var kind = ""
    @State private var showSettings = false
    var filtered: [NewsCard] {
        news.cards.filter { (kind.isEmpty || $0.kind == kind) && (mode != "saved" || $0.saved) && (mode != "following" || $0.followed) }
    }
    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 22) {
                    if mode == "feed" {
                        Text("Your world.\nA little clearer.").font(.system(size: 42, weight: .regular, design: .serif)).tracking(-1)
                        Text("Current affairs and the sources behind the story.").font(.subheadline).foregroundStyle(.secondary)
                        HStack { Button("Try guided replay", action: { Task { await news.demo() } }).buttonStyle(.borderedProminent); Spacer(); NavigationLink("Agent activity") { ActivityView() }.font(.caption) }
                    }
                    Picker("Followed topic", selection: $news.selectedTopic) {
                        Text("All interests").tag("")
                        ForEach(news.topics) { Text($0.name).tag($0.id) }
                    }.pickerStyle(.menu).onChange(of: news.selectedTopic) { _, _ in Task { await news.load() } }
                    Picker("Content type", selection: $kind) { Text("All").tag(""); Text("News").tag("news"); Text("Research").tag("paper") }.pickerStyle(.segmented)
                    if let error = news.error { Label(error, systemImage: "exclamationmark.circle").font(.caption).foregroundStyle(.secondary) }
                    if filtered.isEmpty { ContentUnavailableView("Your reading room awaits", systemImage: "text.book.closed", description: Text("Choose an interest in Explore, or start the guided replay. Saved summaries remain readable offline.")) }
                    ForEach(filtered) { card in
                        VStack(alignment: .leading, spacing: 12) {
                            HStack { Text(card.kind == "paper" ? "RESEARCH PAPER" : "NEWS & CONTEXT").font(.caption2).bold().tracking(1); Spacer(); if card.demo { Text("Fictional replay").font(.caption2) } }.foregroundStyle(.secondary)
                            NavigationLink { StoryView(storyID: card.id) } label: { Text(card.title).font(.system(.title2, design: .serif)).foregroundStyle(.primary).multilineTextAlignment(.leading) }
                            if card.stale { Label("Source changed. Research this short again.", systemImage: "arrow.triangle.2.circlepath").font(.caption).foregroundStyle(.orange) }
                            Text(card.summary).font(.body).lineSpacing(4)
                            Text(card.access + " · " + card.publisher).font(.caption2).foregroundStyle(.secondary)
                            HStack {
                                NavigationLink("Investigate →") { StoryView(storyID: card.id) }.font(.caption).bold()
                                Spacer()
                                Button { Task { await news.patch(card) } } label: { Label(card.saved ? "Saved" : "Save", systemImage: card.saved ? "bookmark.fill" : "bookmark") }.font(.caption)
                            }
                        }.padding(20).background(Color(.secondarySystemGroupedBackground), in: RoundedRectangle(cornerRadius: 14)).overlay(RoundedRectangle(cornerRadius: 14).stroke(Color(.separator).opacity(0.25)))
                    }
                    if news.hasMore { Button("Load more") { Task { await news.load(more: true) } }.frame(maxWidth: .infinity) }
                    else if !filtered.isEmpty { Text("You’re caught up with the retrieved results.").font(.caption).foregroundStyle(.secondary).frame(maxWidth: .infinity) }
                    if !news.selectedTopic.isEmpty {
                        Button("Research topic updates") { Task { await news.research() } }.buttonStyle(.bordered)
                        if let url = try? news.endpoint("/topics/\(news.selectedTopic)/export.md") { ShareLink("Export topic briefing", item: url).font(.caption) }
                    }
                }.padding(20)
            }.background(Color(.systemGroupedBackground)).refreshable { await news.load() }
                .navigationTitle(mode == "saved" ? "Library" : mode == "following" ? "Following" : "aaj tak.")
                .navigationBarTitleDisplayMode(.inline)
                .toolbar { ToolbarItem(placement: .topBarTrailing) { Button { showSettings = true } label: { Image(systemName: "gearshape") }.accessibilityLabel("Connection settings") } }
                .sheet(isPresented: $showSettings) { SettingsView() }
        }
    }
}

struct ExploreView: View {
    @EnvironmentObject var news: Newsroom
    @State private var name = ""
    @State private var exclusions = ""
    @State private var language = "en"
    @State private var submitting = false
    var body: some View {
        NavigationStack {
            Form {
                Section { Text("Follow your curiosity.").font(.system(.largeTitle, design: .serif)); Text("The agent researches reporting and paper abstracts for your topic.").foregroundStyle(.secondary) }
                Section("Your interest") { TextField("e.g. India’s clean energy transition", text: $name); TextField("Optional exclusions", text: $exclusions); Picker("Language", selection: $language) { Text("English").tag("en"); Text("Hindi").tag("hi") } }
                Section("Start somewhere") { ForEach(["Indian public policy", "Artificial intelligence research", "Climate science", "International relations"], id: \.self) { value in Button(value) { name = value } } }
                Section { Button(submitting ? "Starting research…" : "Follow & research") { submitting = true; Task { if await news.follow(name: name, exclusions: exclusions, language: language) { name = ""; exclusions = "" }; submitting = false } }.disabled(name.count < 2 || submitting) }
                if let error = news.error { Section { Text(error).font(.caption) } }
                Section { NavigationLink("Research activity") { ActivityView() } }
            }.navigationTitle("Explore")
        }
    }
}

struct ActivityView: View {
    @EnvironmentObject var news: Newsroom
    var body: some View {
        List {
            ForEach(news.tasks) { task in
                Section(task.status.replacingOccurrences(of: "_", with: " ").capitalized) {
                    Text("\(task.state.calls)/\(task.state.max_calls) model calls · \(task.state.tools) tools · \(task.state.tokens) tokens").font(.caption)
                    if let error = task.error { Text(error).font(.caption).foregroundStyle(.secondary) }
                    ForEach(task.events.filter { !["model", "model_result"].contains($0.kind) }) { event in Text(event.message).font(.subheadline) }
                    HStack {
                        ForEach(task.status == "paused" || task.status == "failed" ? ["resume", "cancel"] : task.active ? ["pause", "cancel"] : [], id: \.self) { action in
                            Button(action.capitalized) { Task { do { let _: ResearchTask = try await news.send("/tasks/\(task.id)/\(action)", EmptyRequest()); await news.load() } catch { news.error = error.localizedDescription } } }
                        }
                    }
                }
            }
        }.navigationTitle("Research activity")
    }
}

struct StoryView: View {
    @EnvironmentObject var news: Newsroom
    let storyID: String
    @State private var detail: StoryDetail?
    @State private var question = ""
    @State private var error: String?
    @State private var working = false
    func reload() async {
        do { detail = try await news.get("/cards/\(storyID)"); error = nil } catch { self.error = error.localizedDescription }
    }
    func research(_ text: String = "") async {
        working = true; defer { working = false }
        do { let _: ResearchTask = try await news.send("/cards/\(storyID)/research", QuestionRequest(question: text)); question = ""; await news.load(); await reload() } catch { self.error = error.localizedDescription }
    }
    var body: some View {
        ScrollView {
            if let detail {
                VStack(alignment: .leading, spacing: 22) {
                    Text(detail.demo ? "FICTIONAL REPLAY" : detail.access.uppercased()).font(.caption2).bold().foregroundStyle(.secondary)
                    Text(detail.title).font(.system(.largeTitle, design: .serif))
                    Text(detail.summary).font(.title3).lineSpacing(5)
                    if detail.stale { Label("The source changed. This edition needs research.", systemImage: "exclamationmark.circle").foregroundStyle(.orange) }
                    HStack {
                        Button(detail.saved ? "Saved" : "Save") { Task { do { let _: StoryDetail = try await news.send("/cards/\(storyID)", CardPatch(saved: !detail.saved), method: "PATCH"); await reload(); await news.load() } catch { self.error = error.localizedDescription } } }
                        Button(detail.followed ? "Following" : "Follow") { Task { do { let _: StoryDetail = try await news.send("/cards/\(storyID)", CardPatch(followed: !detail.followed), method: "PATCH"); await reload() } catch { self.error = error.localizedDescription } } }
                    }.buttonStyle(.bordered)
                    if detail.demo && !detail.sources.contains(where: { $0.revision > 1 }) {
                        Button("Introduce a source correction") { Task { do { let _: StoryDetail = try await news.send("/cards/\(storyID)/correction", EmptyRequest()); await reload(); await news.load() } catch { self.error = error.localizedDescription } } }.buttonStyle(.bordered)
                    }
                    Button("Research this story") { Task { await research() } }.disabled(working).buttonStyle(.borderedProminent)
                    NavigationLink("See the agent’s work") { ActivityView() }
                    Divider()
                    Text("Ask the next question").font(.system(.title2, design: .serif))
                    TextField("What is still unclear?", text: $question, axis: .vertical).textFieldStyle(.roundedBorder)
                    Button("Investigate") { Task { await research(question) } }.disabled(question.isEmpty || working)
                    ForEach(detail.answers) { answer in
                        Text(answer.question).bold(); Text(answer.body.summary); EvidenceList(citations: answer.body.citations)
                    }
                    if let edition = detail.editions.first {
                        Divider(); Text("Behind the short").font(.system(.title2, design: .serif)); EvidenceList(citations: edition.body.citations)
                        Text("Limitations & questions").font(.headline)
                        ForEach(edition.body.limitations + edition.body.questions, id: \.self) { Text("• " + $0).font(.subheadline).foregroundStyle(.secondary) }
                    }
                    Divider(); Text("Story timeline").font(.system(.title2, design: .serif))
                    ForEach(detail.editions) { edition in DisclosureGroup(edition.created_at) { Text(edition.body.summary).font(.subheadline); EvidenceList(citations: edition.body.citations) } }
                    Divider(); Text("Original documents").font(.system(.title2, design: .serif))
                    ForEach(detail.sources) { source in DisclosureGroup(source.title + " · v\(source.revision)") { Text(source.content).font(.caption).textSelection(.enabled); if let url = URL(string: source.url), url.scheme == "https" { Link("Open original source", destination: url) } } }
                    if let url = try? news.endpoint("/topics/\(detail.topic_id)/export.md") { ShareLink("Export cited briefing", item: url) }
                }.padding(22)
            } else { ProgressView("Opening evidence…").padding(40) }
            if let error { Text(error).font(.caption).foregroundStyle(.secondary).padding() }
        }.navigationTitle("The whole picture").navigationBarTitleDisplayMode(.inline)
            .task { while !Task.isCancelled { await reload(); try? await Task.sleep(for: .seconds(3)) } }
    }
}

struct EvidenceList: View {
    let citations: [Citation]
    var body: some View {
        ForEach(citations) { citation in
            VStack(alignment: .leading, spacing: 8) {
                Text("“" + citation.quote + "”").font(.system(.body, design: .serif)).textSelection(.enabled)
                if let url = URL(string: citation.url), ["https", "http"].contains(url.scheme ?? "") { Link(citation.publisher + " ↗", destination: url).font(.caption) }
                Text("Snapshot " + citation.source_id).font(.caption2).foregroundStyle(.secondary)
            }.padding(16).frame(maxWidth: .infinity, alignment: .leading).background(Color(.secondarySystemGroupedBackground), in: RoundedRectangle(cornerRadius: 10))
        }
    }
}

struct SettingsView: View {
    @EnvironmentObject var news: Newsroom
    @Environment(\.dismiss) var dismiss
    var body: some View {
        NavigationStack {
            Form {
                Section("Research server") { TextField("https://your-demo-url", text: $news.baseURL).textInputAutocapitalization(.never).autocorrectionDisabled().keyboardType(.URL); Text("The simulator can use localhost. On your iPhone, enter the public HTTPS demo address or your Mac’s reachable LAN address.").font(.caption).foregroundStyle(.secondary) }
                Section { Button("Save & reconnect") { UserDefaults.standard.set(news.baseURL, forKey: "server"); Task { await news.load() }; dismiss() } }
                Section { Text("Independent Bytecoders prototype. No affiliation with the Aaj Tak broadcaster. Source checks establish provenance. AI summaries require critical reading.").font(.caption) }
            }.navigationTitle("Connection").toolbar { ToolbarItem(placement: .topBarTrailing) { Button("Done") { dismiss() } } }
        }
    }
}
