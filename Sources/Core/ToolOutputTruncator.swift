// ============================================================================
// ToolOutputTruncator.swift - Head+tail truncation of tool output to a token
// budget before the follow-up prompt (#221). Pure logic, part of ApfelCore.
// ============================================================================

import Foundation

/// Truncates a tool result so it fits a token budget before it is fed back to
/// the model, whose context window is small and read at runtime.
///
/// A large tool result (file reader, web fetch, DB query) fed back verbatim
/// either overflows the context window after the tool already ran (CLI) or is
/// dropped whole by the context trimmer while the prompt still references it
/// (server) - a confident hallucination. For budgets above 24 tokens, truncation
/// keeps the head and tail and replaces the middle with a marker. Smaller
/// budgets keep a prefix followed by a short marker. Budgets too small for the
/// short marker get a plain prefix.
///
/// The split is character-proportional to the measured tokens-per-character
/// ratio: token counting itself needs the model (root target), so the caller
/// passes in the already-measured `tokenCount` and the derived `budgetTokens`.
public enum ToolOutputTruncator {

    /// Token headroom reserved for the truncation marker itself.
    static let markerReserveTokens = 24

    /// Used when the full marker does not fit, so the model still knows data is missing.
    static let shortMarker = " [cut off, incomplete]"
    static let shortMarkerReserveTokens = 8

    /// The outcome of a truncation attempt.
    public struct Result: Equatable, Sendable {
        /// The (possibly truncated) text to feed to the model.
        public let text: String
        /// Whether the text was actually truncated.
        public let wasTruncated: Bool

        public init(text: String, wasTruncated: Bool) {
            self.text = text
            self.wasTruncated = wasTruncated
        }
    }

    /// Truncate `text` (which measures `tokenCount` tokens) to fit within
    /// `budgetTokens`.
    ///
    /// Returns the text unchanged when it already fits (`tokenCount <=
    /// budgetTokens`) or when it is empty.
    ///
    /// - Parameters:
    ///   - text: the full tool result.
    ///   - tokenCount: the measured token count of `text`.
    ///   - budgetTokens: the maximum tokens the result may occupy.
    public static func truncate(_ text: String, tokenCount: Int, budgetTokens: Int) -> Result {
        let charCount = text.count
        guard charCount > 0, tokenCount > budgetTokens else {
            return Result(text: text, wasTruncated: false)
        }

        let tokensPerChar = Double(tokenCount) / Double(charCount)
        // Reserve headroom for the marker text so the marked result still fits.
        let includeMarker = budgetTokens > markerReserveTokens
        let includeShortMarker = !includeMarker && budgetTokens > shortMarkerReserveTokens
        let reservedTokens = includeMarker ? markerReserveTokens : includeShortMarker ? shortMarkerReserveTokens : 0
        let contentTokenBudget = max(0, budgetTokens - reservedTokens)
        // Characters that fit in the content budget at the measured ratio.
        var allowedChars = tokensPerChar > 0 ? Int(Double(contentTokenBudget) / tokensPerChar) : 0
        allowedChars = min(max(allowedChars, 0), charCount)

        guard includeMarker else {
            return Result(text: String(text.prefix(allowedChars)) + (includeShortMarker ? shortMarker : ""), wasTruncated: true)
        }

        let headChars = allowedChars / 2
        let tailChars = allowedChars - headChars
        let shownTokens = Int((Double(allowedChars) * tokensPerChar).rounded())

        let head = String(text.prefix(headChars))
        let tail = String(text.suffix(tailChars))
        let marker = "\n\n[tool output truncated: \(shownTokens) of \(tokenCount) tokens shown]\n\n"

        return Result(text: head + marker + tail, wasTruncated: true)
    }
}
