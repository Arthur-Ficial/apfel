// ============================================================================
// ChatBudgetPreflightTests.swift - pre-flight budget check for chat turns
// on macOS 26.1 (#602, same class as #544)
//
// The one-shot CLI path checks whether the prompt fits the budget before
// generation, so an oversized prompt exits with [context overflow] instead
// of whatever the runtime reports (macOS 26.1 says "unsupported language").
// The chat/messages path lacked the same guard: a tool-heavy instructions
// block that consumes most of the 4096-token window leaves little room for
// the prompt, and the runtime's misclassified error slips through.
// ============================================================================

import Foundation
import FoundationModels
import ApfelCore
import ApfelEngine

func runChatBudgetPreflightTests() {

    // ---- sessionInputEntries builds the right shape for the check ----

    test("sessionInputEntries includes transcript + prompt for budget counting") {
        let toolText = String(repeating: "x", count: 8000)
        let instr = Transcript.Instructions(
            segments: [.text(Transcript.TextSegment(content: toolText))],
            toolDefinitions: [])
        let builtEntries: [Transcript.Entry] = [
            .instructions(instr),
            .prompt(Transcript.Prompt(segments: [.text(Transcript.TextSegment(content: "hi"))])),
            .response(Transcript.Response(assetIDs: [], segments: [.text(Transcript.TextSegment(content: "hello"))]))
        ]
        let entries = sessionInputEntries(
            builtEntries: builtEntries,
            finalPrompt: "next question",
            options: .defaults)
        // instructions + user + response + final prompt
        try assertEqual(entries.count, 4)
        // The last entry is the prompt that would be sent via respond().
        if case .prompt(let p) = entries.last {
            let text = p.segments.compactMap {
                if case .text(let t) = $0 { return t.content } else { return nil }
            }.joined()
            try assertEqual(text, "next question")
        } else {
            throw TestFailure("expected last entry to be .prompt")
        }
    }

    test("sessionInputEntries with an empty transcript still includes the prompt") {
        let entries = sessionInputEntries(
            builtEntries: [],
            finalPrompt: "hello",
            options: .defaults)
        try assertEqual(entries.count, 1)
    }

    // ---- Pure budget comparison catches tool-heavy overflow ----

    test("tool-heavy instructions + prompt exceeds a 4096-token budget") {
        // Scenario: instructions are ~3000 tokens (12000 chars at chars/4),
        // prompt is ~1000 tokens (4000 chars). Budget is 3584 (4096 - 512).
        let budget = TokenBudgetReport.inputBudget(contextSize: 4096, outputReserve: 512)
        try assertEqual(budget, 3584)
        let estimatedTokens = (12000 + 4000) / 4 // chars/4 fallback = 4000
        try assertTrue(!TokenBudgetReport.fits(total: estimatedTokens, budget: budget))
    }

    test("moderate instructions + short prompt stays within budget") {
        let budget = TokenBudgetReport.inputBudget(contextSize: 4096, outputReserve: 512)
        // 4000 chars instructions (~1000 tokens) + 400 chars prompt (~100 tokens)
        let estimatedTokens = (4000 + 400) / 4 // 1100 tokens
        try assertTrue(TokenBudgetReport.fits(total: estimatedTokens, budget: budget))
    }
}
