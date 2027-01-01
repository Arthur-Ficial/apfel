// ============================================================================
// ToolOutputTruncatorTests.swift - Pure head+tail tool-output truncation (#221)
// ============================================================================

import Foundation
import ApfelCore

func runToolOutputTruncatorTests() {

    test("no truncation when the result already fits the budget (#221)") {
        let r = ToolOutputTruncator.truncate("small result", tokenCount: 3, budgetTokens: 100)
        try assertEqual(r.text, "small result")
        try assertTrue(!r.wasTruncated)
    }

    test("no truncation when token count equals budget (#221)") {
        let r = ToolOutputTruncator.truncate("abc", tokenCount: 50, budgetTokens: 50)
        try assertTrue(!r.wasTruncated)
        try assertEqual(r.text, "abc")
    }

    test("empty text is never truncated (#221)") {
        let r = ToolOutputTruncator.truncate("", tokenCount: 0, budgetTokens: 0)
        try assertEqual(r.text, "")
        try assertTrue(!r.wasTruncated)
    }

    test("over-budget result keeps head and tail with a marker (#221)") {
        // 1000 'a' chars, measured as 1000 tokens (1 token/char), budget 100.
        let text = String(repeating: "a", count: 500) + String(repeating: "b", count: 500)
        let r = ToolOutputTruncator.truncate(text, tokenCount: 1000, budgetTokens: 100)
        try assertTrue(r.wasTruncated)
        try assertTrue(r.text.hasPrefix("a"), "must keep the head")
        try assertTrue(r.text.hasSuffix("b"), "must keep the tail")
        try assertTrue(r.text.contains("[tool output truncated:"), "must carry the marker")
        try assertTrue(r.text.contains("of 1000 tokens shown]"), "marker must report the original total")
        // The kept content is far smaller than the original.
        try assertTrue(r.text.count < text.count, "must be shorter than the original")
    }

    test("marker reports fewer shown tokens than the total (#221)") {
        let text = String(repeating: "x", count: 2000)
        let r = ToolOutputTruncator.truncate(text, tokenCount: 2000, budgetTokens: 200)
        try assertTrue(r.wasTruncated)
        // Extract N from "truncated: N of 2000".
        guard let range = r.text.range(of: "truncated: "),
              let end = r.text.range(of: " of 2000") else {
            throw TestFailure("marker not found in \(r.text)")
        }
        let n = Int(r.text[range.upperBound..<end.lowerBound]) ?? -1
        try assertTrue(n >= 0 && n < 2000, "shown tokens \(n) must be in [0, 2000)")
    }

    test("tiny budgets keep a prefix and say it is cut off when that fits (#221)") {
        let text = "head" + String(repeating: "data", count: 29)
        for budget in 0...24 {
            let r = ToolOutputTruncator.truncate(text, tokenCount: text.count / 4, budgetTokens: budget)
            try assertTrue(r.wasTruncated)
            let expected = budget > 8 ? String(text.prefix((budget - 8) * 4)) + " [cut off, incomplete]" : String(text.prefix(budget * 4))
            try assertEqual(r.text, expected)
            try assertTrue(r.text.count <= budget * 4)
        }
    }

    test("truncation cannot make a short tool result larger (#221)") {
        let text = String(repeating: "data", count: 10)
        let r = ToolOutputTruncator.truncate(text, tokenCount: 10, budgetTokens: 8)
        try assertTrue(r.wasTruncated)
        try assertTrue(r.text.count / 4 <= 8)
    }

    test("budget just above the marker reserve keeps the marker (#221)") {
        let text = String(repeating: "data", count: 30)
        let r = ToolOutputTruncator.truncate(text, tokenCount: 30, budgetTokens: 25)
        try assertTrue(r.text.contains("[tool output truncated:"))
        try assertTrue(r.text.count / 4 <= 25)
    }
}
