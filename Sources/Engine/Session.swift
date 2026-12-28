// ============================================================================
// Session.swift — FoundationModels session construction, context trimming
// and stream collection. Part of ApfelEngine — SHARED by the CLI, the HTTP
// server and the SwiftUI chat app. The host-specific half (prompt processing
// with MCP tool execution and stderr printing) stays in the main target
// (Sources/Session.swift).
// ============================================================================

import FoundationModels
import Foundation
import ApfelCore

// MARK: - Session Options

/// Options forwarded from CLI flags or OpenAI request parameters.
package struct SessionOptions: Sendable {
    public let temperature: Double?
    public let topP: Double?
    public let maxTokens: Int?
    public let seed: UInt64?
    public let permissive: Bool
    public let contextConfig: ContextConfig
    public let retryEnabled: Bool
    public let retryCount: Int
    /// Which tuned variant of the system model runs the request: the
    /// server maps `apple-foundationmodel-content-tagging` to `.contentTagging`.
    public let useCase: EngineOptions.UseCase

    public init(
        temperature: Double?, topP: Double?, maxTokens: Int?, seed: UInt64?,
        permissive: Bool, contextConfig: ContextConfig,
        retryEnabled: Bool, retryCount: Int,
        useCase: EngineOptions.UseCase = .general
    ) {
        self.temperature = temperature
        self.topP = topP
        self.maxTokens = maxTokens
        self.seed = seed
        self.permissive = permissive
        self.contextConfig = contextConfig
        self.retryEnabled = retryEnabled
        self.retryCount = retryCount
        self.useCase = useCase
    }

    public static let defaults = SessionOptions(
        temperature: nil, topP: nil, maxTokens: nil, seed: nil, permissive: false,
        contextConfig: .defaults, retryEnabled: false, retryCount: 3
    )
}

// MARK: - Generation Options

/// Translate the pure `SamplingDecision` into the SDK's sampling mode.
func makeSamplingMode(_ decision: SamplingDecision) -> GenerationOptions.SamplingMode? {
    switch decision {
    case .greedy:
        return .greedy
    case let .nucleus(probabilityThreshold, seed):
        return .random(probabilityThreshold: probabilityThreshold, seed: seed)
    case let .topK(top, seed):
        return .random(top: top, seed: seed)
    case .defaultMode:
        return nil
    }
}

/// Build the SDK generation options for one request.
///
/// `init(samplingMode:)` replaced the deprecated `init(sampling:)` in the
/// macOS 27 SDK and is back-deployed to macOS 26 (`@backDeployed(before:
/// macOS 27)`, forwarding to `init(sampling:)`), so one unconditional call
/// maps the sampling decision identically on both OSes - no #available
/// split, no deprecation warning (#510 item 5).
///
/// `toolCalling` is macOS 27's runtime-side tool_choice (#510 item 3): the
/// resolved directive is applied under #available(macOS 27, *) and ignored
/// on macOS 26 (see ToolCallingSupport.swift). Tool-free requests pass nil
/// and get byte-identical options to before.
package func makeGenerationOptions(
    _ opts: SessionOptions,
    toolCalling directive: ToolCallingDirective? = nil
) -> GenerationOptions {
    let decision = SamplingDecision.resolve(
        temperature: opts.temperature,
        topP: opts.topP,
        seed: opts.seed
    )
    var options = GenerationOptions(
        samplingMode: makeSamplingMode(decision),
        temperature: SamplingDecision.forwardedTemperature(opts.temperature),
        maximumResponseTokens: BodyLimits.sdkMaxResponseTokens(opts.maxTokens)
    )
    applyToolCallingDirective(directive, to: &options)
    return options
}

// MARK: - Model Selection

package func makeModel(permissive: Bool, useCase: EngineOptions.UseCase = .general) -> SystemLanguageModel {
    SystemLanguageModel(
        useCase: useCase == .contentTagging ? .contentTagging : .general,
        guardrails: permissive ? .permissiveContentTransformations : .default
    )
}

// MARK: - Simple Session (CLI use)

/// Create a LanguageModelSession with optional system instructions for CLI use.
/// Uses Transcript.Instructions so streaming and non-streaming read the same source.
package func makeSession(systemPrompt: String?, options: SessionOptions = .defaults) -> LanguageModelSession {
    let model = makeModel(permissive: options.permissive, useCase: options.useCase)
    guard let systemPrompt, !systemPrompt.isEmpty else {
        return LanguageModelSession(model: model)
    }
    let segment = Transcript.TextSegment(content: systemPrompt)
    let instructions = Transcript.Instructions(segments: [.text(segment)], toolDefinitions: [])
    return makeTranscriptSession(model: model, entries: [.instructions(instructions)])
}

package func makePromptEntry(
    _ prompt: String,
    options: SessionOptions = .defaults,
    responseSchema: GenerationSchema? = nil
) -> Transcript.Entry {
    let segment = Transcript.TextSegment(content: prompt)
    let prompt = Transcript.Prompt(
        segments: [.text(segment)],
        options: makeGenerationOptions(options),
        responseFormat: responseSchema.map { Transcript.ResponseFormat(schema: $0) }
    )
    return .prompt(prompt)
}

/// Prompt entry for a user turn with ordered text/image pieces (#510).
/// Text-only pieces produce the same entry as `makePromptEntry(_:options:)`;
/// images become native attachment segments (macOS 27, see VisionSupport).
package func makePromptEntry(
    pieces: [PromptPiece],
    options: SessionOptions = .defaults,
    responseSchema: GenerationSchema? = nil
) -> Transcript.Entry {
    .prompt(Transcript.Prompt(
        segments: promptSegments(pieces: pieces),
        options: makeGenerationOptions(options),
        responseFormat: responseSchema.map { Transcript.ResponseFormat(schema: $0) }
    ))
}

package func makeTranscriptSession(model: SystemLanguageModel, entries: [Transcript.Entry]) -> LanguageModelSession {
    guard !entries.isEmpty else {
        return LanguageModelSession(model: model)
    }
    return LanguageModelSession(model: model, transcript: Transcript(entries: entries))
}

package func transcriptEntries(_ transcript: Transcript) -> [Transcript.Entry] {
    Array(transcript)
}

/// The chat conversation so far as OpenAI messages, for decisions that run
/// outside the persistent session - the guided tool step (#590 item 1): the
/// system prompt, every user/assistant turn from the transcript, then the
/// current turn. The Instructions entry is skipped (in chat it carries the
/// tool list and calling format, which the step builds itself) and so are
/// empty turns. ContextManager trims the result to budget as usual.
package func conversationMessages(
    systemPrompt: String?,
    transcript: Transcript,
    currentTurn: String
) -> [OpenAIMessage] {
    func text(_ segments: [Transcript.Segment]) -> String {
        segments.compactMap { if case .text(let t) = $0 { return t.content } else { return nil } }
            .joined(separator: "\n")
    }
    var messages: [OpenAIMessage] = []
    if let systemPrompt, !systemPrompt.isEmpty {
        messages.append(OpenAIMessage(role: "system", content: .text(systemPrompt)))
    }
    for entry in transcriptEntries(transcript) {
        switch entry {
        case .prompt(let prompt):
            let content = text(prompt.segments)
            if !content.isEmpty { messages.append(OpenAIMessage(role: "user", content: .text(content))) }
        case .response(let response):
            let content = text(response.segments)
            if !content.isEmpty { messages.append(OpenAIMessage(role: "assistant", content: .text(content))) }
        default:
            // Instructions (tool text), tool calls and tool output: the step
            // needs the conversation, not the mechanics of earlier rounds.
            break
        }
    }
    messages.append(OpenAIMessage(role: "user", content: .text(currentTurn)))
    return messages
}

/// The chat transcript after a turn that ran MCP tools, holding the answer
/// the user saw (#590 item 1, review P2-1). A guided tool turn runs outside
/// the persistent session, so the transcript did not grow: append the prompt
/// and the answer. A free-text turn grew it with the model's raw tool-call
/// JSON as the last response: replace that with the answer, so neither the
/// next turn nor the guided decision (conversationMessages) reads tool JSON.
package func recordToolTurn(
    entries: [Transcript.Entry],
    entriesBefore: Int,
    prompt: String,
    answer: String,
    options: SessionOptions = .defaults
) -> [Transcript.Entry] {
    let answerEntry = Transcript.Entry.response(Transcript.Response(
        assetIDs: [], segments: [.text(Transcript.TextSegment(content: answer))]))
    var out = entries
    if out.count <= entriesBefore {
        out.append(makePromptEntry(prompt, options: options))
        out.append(answerEntry)
    } else if case .response = out[out.count - 1] {
        out[out.count - 1] = answerEntry
    }
    return out
}

/// Assemble the full prompt-token accounting input from the entries
/// ContextManager actually built plus the final prompt sent via respond().
/// Tool schemas live in instruction text segments (#555), not native
/// ToolDefinitions, so the entries price exactly what the runtime sees.
package func sessionInputEntries(
    builtEntries: [Transcript.Entry],
    finalPrompt: String,
    options: SessionOptions = .defaults,
    finalPieces: [PromptPiece]? = nil
) -> [Transcript.Entry] {
    var entries = builtEntries
    // An image-bearing final turn is accounted as the entry actually sent
    // (text + attachment segments, #510); the text-only path is unchanged.
    if let finalPieces, hasImagePiece(finalPieces) {
        entries.append(makePromptEntry(pieces: finalPieces, options: options))
    } else {
        entries.append(makePromptEntry(finalPrompt, options: options))
    }
    return entries
}

package func assembleTranscriptEntries<BaseEntries: Collection, HistoryEntries: Collection>(
    base: BaseEntries,
    history: HistoryEntries,
    final: Transcript.Entry? = nil
) -> [Transcript.Entry]
where BaseEntries.Element == Transcript.Entry, HistoryEntries.Element == Transcript.Entry {
    var entries: [Transcript.Entry] = []
    entries.reserveCapacity(base.count + history.count + (final == nil ? 0 : 1))
    entries.append(contentsOf: base)
    entries.append(contentsOf: history)
    if let final {
        entries.append(final)
    }
    return entries
}

/// Prices a candidate transcript for a budget decision. Generation uses
/// `defaultBudgetCount`; the token preflight (#485) injects Apple's exact
/// tokenizer with request-scoped failure tracking, so both trim through the
/// SAME selection code and differ only in how a tokenizer failure surfaces.
package typealias TranscriptBudgetCount = @Sendable ([Transcript.Entry]) async -> Int

/// The runtime-input count (see `TokenCounter.countInput(entries:)`).
package let defaultBudgetCount: TranscriptBudgetCount = { entries in
    await TokenCounter.shared.countInput(entries: entries)
}

/// The entries as the runtime prices them: a transcript without an
/// instructions entry gets the model's default instructions, which an empty
/// instructions entry reproduces in `tokenCount(for:)`. Measured on macOS 27
/// (#485): runtime input for a bare session == tokenCount([emptyInstructions,
/// prompt]), while tokenCount([prompt]) alone undercounts by the default.
package func runtimeInputEntries(_ entries: [Transcript.Entry]) -> [Transcript.Entry] {
    let hasInstructions = entries.contains { entry in
        if case .instructions = entry { return true }
        return false
    }
    guard !hasInstructions else { return entries }
    let empty = Transcript.Instructions(segments: [], toolDefinitions: [])
    return [.instructions(empty)] + entries
}

package func fitsTranscriptBudget(
    _ entries: [Transcript.Entry],
    budget: Int,
    count: TranscriptBudgetCount = defaultBudgetCount
) async -> Bool {
    await count(entries) <= budget
}

package func fitsTranscriptBudget(
    base: [Transcript.Entry],
    history: [Transcript.Entry],
    final: Transcript.Entry? = nil,
    budget: Int,
    count: TranscriptBudgetCount = defaultBudgetCount
) async -> Bool {
    await fitsTranscriptBudget(
        assembleTranscriptEntries(base: base, history: history, final: final),
        budget: budget,
        count: count
    )
}

package func fitsTranscriptBudget<BaseEntries: Collection, HistoryEntries: Collection>(
    base: BaseEntries,
    history: HistoryEntries,
    final: Transcript.Entry? = nil,
    budget: Int,
    count: TranscriptBudgetCount = defaultBudgetCount
) async -> Bool
where BaseEntries.Element == Transcript.Entry, HistoryEntries.Element == Transcript.Entry {
    await fitsTranscriptBudget(
        assembleTranscriptEntries(base: base, history: history, final: final),
        budget: budget,
        count: count
    )
}

// MARK: - Tool exchange groups (#482)

/// Link a mixed turn's calls to its response without grouping unrelated adjacent turns.
func mixedTurnCallsID(for response: Transcript.Response) -> String {
    "calls-\(response.id)"
}

/// Indivisible index ranges into `history`: an assistant tool-call entry stays
/// with the tool outputs that answer it, so no trimming boundary can hand the
/// model an orphaned call or an unexplained result (#482). Everything else is
/// one group per entry, so tool-free history trims exactly as before.
func historyGroups(_ history: [Transcript.Entry]) -> [Range<Int>] {
    var groups: [Range<Int>] = []
    for group in ToolExchangeGrouping.groups(history.map(historyItem)) {
        let start = group.lowerBound
        if start > 0, case .toolCalls(let calls) = history[start],
           case .response(let response) = history[start - 1], calls.id == mixedTurnCallsID(for: response) {
            groups[groups.count - 1] = (start - 1)..<group.upperBound
        } else {
            groups.append(group)
        }
    }
    return groups
}

private func historyItem(_ entry: Transcript.Entry) -> HistoryItem {
    switch entry {
    case .prompt:
        return .prompt
    case .toolCalls(let calls):
        return .toolCalls(ids: calls.map(\.id))
    case .toolOutput(let output):
        return .toolOutput(id: output.id)
    default:
        return .response
    }
}

/// The entries of `history` covered by `ranges`, in order.
func selectEntries(_ history: [Transcript.Entry], in ranges: [Range<Int>]) -> [Transcript.Entry] {
    ranges.flatMap { history[$0] }
}

/// The budget predicate group-aware selection drives: does base + the
/// selected history + the final prompt fit?
func budgetPredicate(
    base: [Transcript.Entry], history: [Transcript.Entry],
    final: Transcript.Entry?, budget: Int,
    count: @escaping TranscriptBudgetCount = defaultBudgetCount
) -> ([Range<Int>]) async -> Bool {
    { ranges in
        await fitsTranscriptBudget(
            base: base, history: selectEntries(history, in: ranges), final: final,
            budget: budget, count: count)
    }
}

package func trimHistoryEntriesToBudget(
    baseEntries: [Transcript.Entry],
    historyEntries: [Transcript.Entry],
    finalEntry: Transcript.Entry? = nil,
    budget: Int,
    config: ContextConfig = .defaults,
    pinLast: Bool = false,
    count: @escaping TranscriptBudgetCount = defaultBudgetCount
) async -> [Transcript.Entry]? {
    // A trailing tool result is only answerable together with the call that
    // produced it: pin that last exchange and price it as required, so a
    // group too large for the window fails as context overflow instead of
    // being silently dropped (#482).
    let groups = historyGroups(historyEntries)
    let pin = pinLast && !groups.isEmpty
    let pinnedEntries = pin ? Array(historyEntries[groups[groups.count - 1]]) : []
    let requiredEntries = assembleTranscriptEntries(base: baseEntries, history: pinnedEntries, final: finalEntry)
    guard await fitsTranscriptBudget(requiredEntries, budget: budget, count: count) else {
        return nil
    }

    switch config.strategy {
    case .newestFirst:
        return await trimNewestFirst(
            base: baseEntries, history: historyEntries, final: finalEntry, budget: budget,
            pinLast: pin, count: count)
    case .oldestFirst:
        return await trimOldestFirst(
            base: baseEntries, history: historyEntries, final: finalEntry, budget: budget,
            pinLast: pin, count: count)
    case .slidingWindow:
        return await trimSlidingWindow(
            base: baseEntries, history: historyEntries, final: finalEntry,
            budget: budget, maxTurns: config.maxTurns, pinLast: pin, count: count)
    case .summarize:
        return await trimWithSummary(
            base: baseEntries, history: historyEntries, final: finalEntry, budget: budget,
            permissive: config.permissive, pinLast: pin)
    case .strict:
        // No trimming — return all history or nil if it exceeds budget.
        // The final entry is included for the budget CHECK only; like every
        // other strategy the returned entries must NOT contain it, because
        // callers send the final prompt separately via respond(). Including
        // it here made the model see the prompt twice and double-counted it
        // in prompt_tokens.
        let all = assembleTranscriptEntries(base: baseEntries, history: historyEntries, final: finalEntry)
        return await fitsTranscriptBudget(all, budget: budget, count: count)
            ? assembleTranscriptEntries(base: baseEntries, history: historyEntries)
            : nil
    }
}

// MARK: - Strategy: Newest First (default)

package func trimNewestFirst(
    base: [Transcript.Entry], history: [Transcript.Entry],
    final: Transcript.Entry?, budget: Int, pinLast: Bool = false,
    count: @escaping TranscriptBudgetCount = defaultBudgetCount
) async -> [Transcript.Entry] {
    let kept = await ToolExchangeGrouping.newestFirst(
        groups: historyGroups(history), pinLast: pinLast,
        fits: budgetPredicate(base: base, history: history, final: final, budget: budget, count: count))
    return assembleTranscriptEntries(base: base, history: selectEntries(history, in: kept))
}

// MARK: - Strategy: Oldest First

package func trimOldestFirst(
    base: [Transcript.Entry], history: [Transcript.Entry],
    final: Transcript.Entry?, budget: Int, pinLast: Bool = false,
    count: @escaping TranscriptBudgetCount = defaultBudgetCount
) async -> [Transcript.Entry] {
    let kept = await ToolExchangeGrouping.oldestFirst(
        groups: historyGroups(history), pinLast: pinLast,
        fits: budgetPredicate(base: base, history: history, final: final, budget: budget, count: count))
    return assembleTranscriptEntries(base: base, history: selectEntries(history, in: kept))
}

// MARK: - Strategy: Sliding Window

/// `maxTurns` counts whole groups: a tool exchange (call plus its results) is
/// one turn, the same as a user or assistant message (#482).
func trimSlidingWindow(
    base: [Transcript.Entry], history: [Transcript.Entry],
    final: Transcript.Entry?, budget: Int, maxTurns: Int?, pinLast: Bool = false,
    count: @escaping TranscriptBudgetCount = defaultBudgetCount
) async -> [Transcript.Entry] {
    let windowed = ToolExchangeGrouping.window(
        groups: historyGroups(history), pinLast: pinLast, maxGroups: maxTurns)
    // Apply token-budget safety net (drop from front if over budget)
    let kept = await ToolExchangeGrouping.newestFirst(
        groups: windowed, pinLast: pinLast,
        fits: budgetPredicate(base: base, history: history, final: final, budget: budget, count: count))
    return assembleTranscriptEntries(base: base, history: selectEntries(history, in: kept))
}

// MARK: - Streaming Helper

/// Stream a response, optionally printing deltas to stdout.
/// FoundationModels returns cumulative snapshots; we compute deltas by tracking prev length.
///
/// Resolves `finishReason` two ways:
///   - Natural stream completion: `.length` if `completionTokens >= maxTokens`,
///     else `.stop`. Tool-call detection happens at higher layers.
///   - Output-side context overflow (model ran into the dynamic context
///     ceiling after producing content): graceful `.length`. Prompt-side
///     overflow (no content produced before the throw) still throws.
///
///   - Stop sequences (#483): the first completed delimiter ends the call
///     with `.stop`. The delimiter and everything after it are dropped, the
///     sink only ever sees released text, and the model stream is no longer
///     consumed (cooperative cancellation: the framework may still have
///     produced a little more internally).
///
/// - Returns: A `GenerationOutcome` carrying the accumulated content, the
///   resolved finish reason, and the runtime-reported usage when the SDK
///   provides it (macOS 27+; nil on macOS 26).
package func collectStream(
    _ session: LanguageModelSession,
    prompt: String,
    sink: StreamPrintSink? = nil,
    options: GenerationOptions = GenerationOptions(),
    stopSequences: [String] = []
) async throws -> GenerationOutcome {
    try await collectStream(session, prompt: Prompt(prompt), sink: sink, options: options, stopSequences: stopSequences)
}

/// Prompt-typed variant so an image-bearing user turn (macOS 27, #510)
/// streams through the same path as text.
package func collectStream(
    _ session: LanguageModelSession,
    prompt: Prompt,
    sink: StreamPrintSink? = nil,
    options: GenerationOptions = GenerationOptions(),
    stopSequences: [String] = []
) async throws -> GenerationOutcome {
    let stream = session.streamResponse(to: prompt, options: options)
    var prev = ""
    var reported: TokenUsage? = nil
    // One matcher per call: a retried call restarts from an empty snapshot,
    // and the sink's high-water mark keeps the printed prefix printed once.
    var matcher: StopSequenceMatcher? = stopSequences.isEmpty ? nil : StopSequenceMatcher(stops: stopSequences)
    do {
        for try await snapshot in stream {
            reported = reportedUsage(of: snapshot) ?? reported
            var content = snapshot.content
            if var active = matcher {
                active.feed(cumulative: content)
                matcher = active
                content = active.delivered
            }
            // Feed the cumulative snapshot to the (optional) print sink. The sink
            // tracks a high-water mark across retries and emits only the suffix
            // beyond what it has already printed, so a retried re-run never
            // reprints the already-streamed prefix (#182).
            if let sink {
                await sink.feed(cumulative: content)
            }
            prev = content
            if let matched = matcher?.matchedStop {
                // Stop consuming: dropping the iterator ends the stream.
                return GenerationOutcome(content: prev, finishReason: .stop, usage: reported, matchedStop: matched)
            }
        }
        // End of stream without a match: release the held-back suffix.
        if var active = matcher {
            active.finish()
            prev = active.delivered
            if let sink { await sink.feed(cumulative: prev) }
        }
        // Completion tokens for the finish-reason decision: the runtime's own
        // number when reported (macOS 27+), else one tokenizer count (macOS 26).
        let completionTokens: Int
        if let reported {
            completionTokens = reported.completionTokens
        } else {
            completionTokens = await TokenCounter.shared.count(prev)
        }
        let reason = FinishReasonResolver.resolve(
            hasToolCalls: false,
            completionTokens: completionTokens,
            maxTokens: options.maximumResponseTokens
        )
        return GenerationOutcome(
            content: prev, finishReason: reason, usage: reported,
            truncation: TruncationCause.resolve(finishReason: reason, maxTokens: options.maximumResponseTokens))
    } catch {
        let classified = classifyModelError(error)
        // An error ends the stream too: text held back for a delimiter that
        // never completed is real output and belongs to the truncated answer.
        if var active = matcher, !active.isMatched {
            active.finish()
            prev = active.delivered
            if let sink { await sink.feed(cumulative: prev) }
        }
        switch StreamErrorResolver.resolve(prev: prev, error: classified) {
        case .truncated(let content):
            // The last snapshot's reported usage prices the truncated content.
            return GenerationOutcome(content: content, finishReason: .length, usage: reported, truncation: .contextWindow)
        case .fatal(let err):
            throw err
        }
    }
}

/// Outcome of one streamed model call: content, finish reason, and the
/// runtime-reported usage when the SDK provides it (macOS 27+; nil on 26).
package struct GenerationOutcome: Sendable {
    public let content: String
    public let finishReason: FinishReason
    public let usage: TokenUsage?
    /// Why a `.length` finish happened; nil for every other finish.
    public let truncation: TruncationCause?
    /// The stop sequence that ended generation (#483), else nil.
    public let matchedStop: String?

    public init(
        content: String, finishReason: FinishReason, usage: TokenUsage?,
        truncation: TruncationCause? = nil, matchedStop: String? = nil
    ) {
        self.content = content
        self.finishReason = finishReason
        self.usage = usage
        self.truncation = truncation
        self.matchedStop = matchedStop
    }
}
