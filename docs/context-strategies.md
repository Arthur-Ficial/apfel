# Context Strategies

apfel manages the on-device context window (4096 tokens on macOS 26 and on M1/M2 Macs, 8192 on macOS 27 with an M3 or newer chip and 12 GB+ (Apple's AFM 3 Core Advanced model) - read at runtime via `SystemLanguageModel.contextSize`) automatically so chat sessions and long prompts do not crash. Choose a strategy with `--context-strategy` based on what you want apfel to keep when history approaches the limit.

```bash
apfel --chat --context-strategy newest-first     # default: keep recent turns
apfel --chat --context-strategy oldest-first     # keep earliest turns
apfel --chat --context-strategy sliding-window --context-max-turns 6
apfel --chat --context-strategy summarize        # compress old turns via on-device model
apfel --chat --context-strategy strict           # error on overflow, no trimming
apfel --chat --context-output-reserve 256        # custom output token reserve
apfel --chat --context-status                    # print context fill after each turn
```

## Strategies

| Strategy | What it keeps | When to use |
|---|---|---|
| `newest-first` (default) | Most recent turns. Old turns are dropped when the window fills. | Normal chat. You want the model to remember what you just said. |
| `oldest-first` | Earliest turns. New turns are dropped when the window fills. | Instructions or context at the start of a session that must never fall out. |
| `sliding-window` | A rolling window of the last N turns (`--context-max-turns N`). | Keep recent history within the token budget. |
| `summarize` | Old turns compressed into a short summary by the on-device model, then appended as context. | Long sessions where you want continuity without losing old content entirely. Costs one extra on-device inference per rotation. |
| `strict` | Everything. Errors with `contextOverflow` when the window fills. | CI, scripts, batch pipelines - fail loud instead of silently dropping content. |

## When the sliding window applies

With `x_context_strategy` set to `sliding-window`, the server applies `x_context_max_turns` on every request, even when the full history fits the input budget.

In `--chat`, apfel checks the transcript after each turn. While it fits the input budget, the session keeps its history even if it has more than `--context-max-turns` turns.

For example, with `--context-strategy sliding-window --context-max-turns 6`, eight short messages can all stay in context. Once the transcript exceeds the budget, apfel keeps the initial instructions and considers the six most recent turns. If those still exceed the budget, it drops older turns from that selection until the rest fit. Without a turn limit, the token budget alone determines how many recent turns survive.

## Tool exchanges are never split

An assistant `tool_calls` message and the `tool` messages that answer it are one indivisible turn for every strategy: trimming keeps the whole exchange or drops the whole exchange, never an orphaned call or an unexplained result (#482). Consequences:

- `--context-max-turns N` / `x_context_max_turns` counts a complete tool exchange as one turn, the same as a single user or assistant message.
- When the conversation ends with a `tool` message, the exchange it belongs to is pinned in the window so the model can answer from it. If that exchange alone does not fit the runtime-derived budget, the request fails with the context-overflow error (400 `context_length_exceeded` on the server, exit 3 on the CLI) rather than silently dropping the results.
- `summarize` summarizes whole exchanges and describes the tool calls and results in the summary input; the summary is prose and never re-emits an executable call.
- A tool result that answers no call, a call with a missing result, a duplicate result, or a `tool` message without `tool_call_id` is rejected before generation with the offending `messages[i]` path (400 on the server, exit 2 for `--messages`), matching the OpenAI API.

## Output token reserve

`--context-output-reserve N` sets aside `N` tokens for the model's response. The input budget is the runtime context size minus that reserve. With the default reserve of 512, a 4096-token window leaves 3584 tokens for input and history, and an 8192-token window leaves 7680.

## Context status

`--context-status` prints the token count **before** chat trims the transcript. For example, `[context 2381/3584 tokens, 66%, 1203 remaining]` shows 2381 tokens used out of the input budget. A reading above 100% describes the transcript that triggered rotation. Use the next turn's reading to see the updated usage. `--quiet` suppresses these status lines.

## Environment variables

These settings have env var equivalents:

- `APFEL_CONTEXT_STRATEGY` - one of `newest-first`, `oldest-first`, `sliding-window`, `summarize`, `strict`
- `APFEL_CONTEXT_MAX_TURNS` - positive integer for sliding-window
- `APFEL_CONTEXT_OUTPUT_RESERVE` - positive integer, tokens reserved for output

CLI flags always override env vars.
