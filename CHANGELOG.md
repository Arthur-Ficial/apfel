# Changelog

All notable changes to this project will be documented in this file.

The format is based on [https://keepachangelog.com/en/1.1.0/](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [https://semver.org/](https://semver.org/).

## [Unreleased]

### Fixed

- An input that fits the context window but not together with the output reserve no longer reports "exceeds the model's context window: the input is 8048 tokens, the window is 8192 tokens". The message now says the input leaves too little room for the answer. Exit code 4, HTTP 400 and `context_length_exceeded` are unchanged (#509).

## [1.20.0] - 2026-11-24

### Changed

- The guided tool step now decides the first round of every tool path, not only client tools on `/v1/chat/completions` (#590 item 1). Server-injected `--mcp` tools: the decided call enters the existing auto-execute pipeline (follow-up rounds after a tool result stay free text), an `answer` is written without tool instructions; streaming and non-streaming. `/v1/responses` function tools: a call becomes the same `function_call` output item a detected free-text call produces, an `answer` a plain message (function tools with `stream: true` stay a 501). CLI `--mcp` (one-shot, `--messages`, `--chat`): the step decides; a call is executed and re-prompted as today, an answer streams live without the tool list in scope (in `--chat` it comes from the history-carrying session). `--tool-calling guided|text` now applies to the CLI `--mcp` path too, not just `--serve`. All paths fall back to the free-text format when the step cannot run (inexpressible tool schema) or does not fit the context window (#590 item 2 rule).
- The guided tool step's decision text shows two examples that answer (a greeting, a short poem) (#590 item 3). Measured 2026-11-24, 20 runs per prompt streamed and non-streamed: macOS 26.1 (M5) guided went from 254/360 to 292/360 ("Hello" 23/40 to 40/40, a short story 3/40 to 19/40, no prompt worse); macOS 27.0.1 (M2) stayed at 360/360.

### Fixed

- CLI `--mcp`: after a tool ran, `finish_reason` (the `-o json` envelope and the truncation note) comes from the re-prompt answer instead of a hardcoded `stop`, so a `--max-tokens` cap that cuts the answer shows as `length` (#597).
- `/v1/responses/input_tokens` keeps counting exactly what `/v1/responses` sends first: with function tools in scope that is now the guided tool step's request (#590 item 1), so the preflight counts the tool list, decision text and step schema; a step that would not fit is counted in the free-text format, matching generation's fallback.
- `--chat --mcp`: a tool turn leaves the answer the user saw in the chat transcript, also when the free-text format ran it; before, the raw tool-call JSON stayed as the turn's reply and the next turn (and the guided decision) read it (#590 review).
- A guided tool step that does not fit the context window falls back to the free-text tool-call format instead of returning 400 `context_length_exceeded` (#590 item 2). The step schema and tool list cost tokens free text does not; only a request free text cannot fit either still gets the 400.
- Salvage scanner recovers the tool name after a bare `arguments` value (`null`, a number) instead of losing it to the depth counter (#590 item 4). `removingArgumentValues` now breaks on a closing brace when depth goes negative for a non-container value.
- `parseToolCallJSON` reads arguments from `function.arguments` when the call carries both `name` and a `function` dict without its own `name` key (#590 item 5). Previously the `{"name": "x", "function": {"arguments": {...}}}` shape lost its arguments to `{}`.
- `--model-info` and the model-unavailable error no longer tell an Apple Silicon owner that "device not eligible" means an Intel Mac (#592). The remediation now lists the causes Apple documents (no M1 or later chip; devices purchased in China mainland, or used there with a China mainland Apple Account), drops an undocumented memory cause, and points at `fm available` on macOS 27 to confirm the status comes from Apple's framework. `docs/install.md` matches.

## [1.19.0] - 2026-11-17

### Added

- `apfel --serve` serves Apple's content-tagging adapter as a second model, `apple-foundationmodel-content-tagging` (`SystemLanguageModel(useCase: .contentTagging)`, macOS 26 and 27, no availability branch). Clients pick it with the `model` field of `/v1/chat/completions`, `/v1/responses` and `/v1/responses/input_tokens`; `/v1/models` lists both models; every response and stream chunk echoes the requested id. `apple-foundationmodel` stays the default and behaves as before. The adapter returns labels, not prose, and is meant for `response_format: json_schema`. It never calls a tool (probed on macOS 26.7.3), so client `tools` sent to it are a 400 and the server's `--mcp` tools are not attached to its requests; `/v1/models` advertises no tool parameters or `tool_calling` capability for it. Context-window summaries stay on the general model. An unknown model's 404 now lists every available id. ApfelCore gains `ServedModel`; `ResponsesRequestValidator.Failure` gains `toolsUnsupportedForModel` (follow-up to #170).
- `/v1/models` entries and `/health` now say which Apple Foundation Model serves requests: `"variant": {"id": "coreAdvanced3", "display_name": "AFM 3 Core Advanced"}`, and `apfel --model-info` prints a `variant:` line (#576). On macOS 27 apfel reads `SystemLanguageModel.variant` (`core3` or `coreAdvanced3`; an unknown newer variant keeps the runtime's display name as id). macOS 26 does not report a variant, so the OS version decides, following Apple's "Detecting available Apple Foundation Models": `core2_1` (AFM 2.1 Core) from 26.4, `core2` (AFM 2 Core) before. Additive: existing fields are unchanged. `ModelVariant` is new public ApfelCore API.

### Changed

- Client tool calls on `/v1/chat/completions` are now written under guided generation instead of as free text (#533, fixes the rest of #580 and #581). The model's decision is generated under a JSON schema, `{"action": <tool name or "answer">, "arguments": {<tool>: {...}}}`: argument names come from the tool's schema, so invented keys, broken escaping and dropped required arguments cannot happen, and a call the model left without arguments gets one more guided request under that tool's own schema. `answer` is written by a plain request without tool instructions, so it streams as before and its `usage` includes the decision step. The wire format is unchanged (OpenAI `tool_calls`), `tool_choice` keeps its meaning (`required` removes `answer`, a named function leaves only that function) and apfel still never runs client tools (#119). Measured with the #580/#581 tool sets, 20 runs per prompt, streamed and non-streamed: macOS 27.0.1 (M2) 360/360 good replies guided vs 231/360 free text; macOS 26.1 (M5) 241/360 vs 183/360. On macOS 26.1 the older model still calls a tool for a greeting or a story more often than in free text (hello 16/40 vs 40/40, story 0/40 vs 27/40), see docs/tool-calling-guide.md. New server flag `--tool-calling guided|text` (default `guided`); `text` restores the free-text format. Tools attached with `--mcp`, `/v1/responses` and the CLI keep the free-text format for now. A tool whose parameters guided generation cannot express (a map with schema-valued `additionalProperties` or `patternProperties`, a root `$ref` or union) makes that request use the free-text format.

### Removed

- nixpkgs is no longer a distribution channel. The nixpkgs bump tooling, its launchd job, its tests, the nixpkgs step in `scripts/publish-release.sh` and the nixpkgs check in `scripts/dist-watch.sh` are removed. Install with Homebrew.

### Fixed

- A tool call cut off by `max_tokens` or the context window whose arguments are not valid JSON is delivered as content with `finish_reason: "length"`, not as a call with arguments that do not parse (measured on macOS 26.1: a degenerate `{"latitude":` followed by tabs reached the client as `tool_calls`).
- MCP tool calls with extra arguments no longer rejected when the tool's `inputSchema` omits `additionalProperties`. Per JSON Schema, the default is `true` (extra properties allowed); only an explicit `"additionalProperties": false` now rejects unknown keys. Previously apfel treated absent as false, refusing valid calls the server would have accepted (#584).
- Tool-call `arguments` are always valid JSON when the model writes a LaTeX command such as `\times` (#578). In the envelope's escaped `arguments` string, `\t` of `\times` decodes to a raw tab (`\beta`, `\frac`, `\neq`, `\rho` likewise to backspace, form feed, newline, carriage return), and a raw control character inside a JSON string is invalid JSON, so Python, Node and jq rejected the arguments. When the arguments do not parse, apfel now escapes the control characters inside their string values and keeps every other byte (valid arguments are passed through unchanged).
- Tool schema annotations (`minLength`, `maxLength`, `title`, `default`, `minimum`, ...) no longer leak into the model's argument list (#581). The old `; schema {...}` suffix sat inside the semicolon-separated argument list, so the model read `schema`, `minLength` and `maxLength` as argument names. Simple constraints are now rendered as words in the type label (e.g. `min length 1, max length 4096`), annotation-only keys (`title`, `$schema`, `examples`) are dropped, and structural keys (`items`, `properties`, `oneOf`, ...) use bracket notation (`[schema: ...]`) that does not parse as a new argument.
- Tool calls in variant shapes no longer leak as `content` or lose their arguments (#580). Since #556 the model frequently writes the function name under `type`, `function_name` or `name` instead of the documented `function.name`, and puts arguments as sibling keys instead of an `arguments` wrapper. `parseToolCallJSON` now resolves the name from all five key positions and collects sibling keys as arguments when the `arguments` key is absent; `salvageUnparseableToolCall` matches the same key variants. Before, these shapes returned `nil` (leaked as `content` with `finish_reason: "stop"`) or dropped the arguments to `{}`.
- Client tool calls are held to the tool's declared `parameters` schema before they reach the client (#580). A call with arguments that are not valid JSON, miss a `required` argument (the model wrote `{}` for `convert_time`, which requires `time`, or a bare string that became `{"value": ...}`), or carry an undeclared one under `additionalProperties: false`, now gets the bounded repair round tool-policy violations already get (#480), with the validator's message as feedback, and a second failure is a 500 with `code: "invalid_tool_arguments"`. Text that starts the `{"tool_calls"` envelope but cannot be read as a call is handled the same way (`code: "invalid_tool_call"`) instead of reaching the client as `content` with `finish_reason: "stop"`. A reply cut off by `max_tokens` is an incomplete answer, not a malformed call, and keeps its length finish. Applies to `/v1/chat/completions` (streaming and not) and `/v1/responses`; MCP tools keep their own validation and error feedback (#241). `ToolPolicy` gains `withArgumentSchemas(_:)`, `parameterSchemas(of:)` and `evaluate(output:)`.
- macOS 27: requests with tools no longer fail with HTTP 500 "Failed to parse generated content". apfel set `GenerationOptions.toolCallingMode = .allowed` for tool requests; with no registered `FoundationModels.Tool` (apfel calls tools out of band, #119) the runtime then tried to parse the model's own tool-call tokens and threw on 5 of 120 tool requests in our measurement (macOS 27.0.1, M2; 0 of 420 with the mode unset). The mode is now left unset for `auto`; `tool_choice: "none"` still sets `.disallowed`.

## [1.18.0] - 2026-11-15

### Added

- Streamed schema-constrained output (#532). `stream: true` with `response_format: json_schema` on `/v1/chat/completions` now delivers the JSON in many `delta.content` chunks while it is generated, instead of one chunk at the end, and the CLI accepts `--stream --schema` (and `--messages --stream --schema`) and prints the JSON as it grows. Every chunk is append-only: concatenating the deltas gives exactly the document the non-streamed request returns, byte for byte. apfel renders each runtime snapshot itself and sends only its settled part (an open string grows in place; a number or boolean is sent once complete, because a partial number can still change, e.g. 4 -> 4.5). `finish_reason`, `usage` and `include_usage` behave as in the plain-text stream. Works the same on macOS 26 and 27. `/v1/responses` with `json_schema` and `stream: true` stays an honest 501 for now.
- `--require-complete`: scripts can now tell a finished response from a truncated one. When generation ends with `finish_reason=length` (the `--max-tokens` cap or the context window running out mid-generation), apfel writes nothing to stdout for buffered output (plain, `-o json`, `--code`, `--messages`) and exits with the new exit code 8; with `--stream` the already printed tokens stay and the exit code is the contract. `--quiet` does not change it. Combining it with `--chat`, `--serve`, `--count-tokens`, `--schema` or MCP tools is a usage error (exit 2), because those paths report no finish reason apfel could check. Default behavior is unchanged: without the flag a truncated response is printed with a stderr warning and exit 0. On macOS older than 26.4 an explicit output cap (`--max-tokens` / `APFEL_MAX_TOKENS`) cannot be detected exactly (no on-device tokenizer API, token counts are estimated), so `--require-complete` with such a cap is refused before generating (exit 2, the message names the macOS version and the way out: drop `--max-tokens` or update macOS); without an explicit cap it works on every macOS 26 and 27, because a context-window cut-off is an exact signal. Completion means the engine stopped on its own, not that the answer is correct (#484).
- The CLI `-o json` envelope now carries `finish_reason` (`"stop"` or `"length"`) for single prompts, `--stream`, `--messages` and `--code`; `content` is unchanged and `--schema` output omits the key. With an explicit `--max-tokens` cap on macOS older than 26.4 the key is also omitted, with a stderr note: there the stop/length decision is only a chars/4 estimate (a cut-off answer read as `stop` on macOS 26.1), and apfel reports unknown instead of a guess; a context-window cut-off is still reported as `length` (#484).
- `stop` sequences on `/v1/chat/completions` (string or array of up to 4 strings, 256 Unicode scalars in total) and a repeatable CLI `--stop <text>` for one-shot prompts (`apfel`, `--stream`, `--messages`). Before, every non-null `stop` was a 400, which broke OpenAI clients that bind one by default, such as LangChain's classic ReAct agent (`stop: ["\nObservation"]`). apfel applies the delimiter on the output side: text that cannot become part of a delimiter is released at once, only the ambiguous suffix is held back, the first delimiter to be completed ends the answer with `finish_reason: "stop"`, and the delimiter plus everything after it is never delivered. Streaming and non-streaming share one pure matcher (`StopSequenceMatcher` in ApfelCore) and deliver identical text; after a match apfel stops consuming the model stream and the request releases its permit (cancellation is cooperative, so the framework may still produce a little more internally). Plain text only for now: `stop` with tools in scope (client tools, or the server's `--mcp` tools, unless `tool_choice` is `none`), `json_object` or `json_schema` is a 400 on `param: "stop"`; `--stop` with `--chat`, `--schema` or `--mcp` is exit 2. An empty, non-string, over-limit or wrongly typed value is a 400 / exit 2. `/v1/models` lists `stop` as supported. A matched `--stop` is `finish_reason=stop`: complete under `--require-complete` (exit 0) and reported as `"stop"` in the `-o json` envelope on every macOS, also with an explicit `--max-tokens` cap below 26.4, because the match is observed rather than estimated (#483).
- `apfel --batch`: process a JSONL file record by record without writing an HTTP client or starting one process per item (`jq -c ... | apfel --batch | jq ...`). Each input line is `{"custom_id": "...", "prompt": "..."}` or `{"custom_id": "...", "messages": [...]}` (other fields are rejected); each record runs in a fresh session, so nothing from one record reaches another, while the process and the loaded model are reused. Records run serially and each result is written as one compact JSON line (`line`, `custom_id`, `status`, `content`, `finish_reason`, `partial_content`, `error`) as soon as it is done, before stdin ends. Malformed lines, missing or conflicting fields, oversized records (over 1048576 bytes) and model errors become `status: "error"` lines and the batch continues; a truncated answer is `status: "incomplete"` with its text in `partial_content`, never in `content`. Exit 0 when every record is ok, 1 when any failed; `-s`, `--schema`, `--stop` and the generation flags apply to every record. Memory stays bounded by one record plus one 64 KiB read chunk, and a slow stdout consumer pauses stdin intake. A closed stdout exits 141, Ctrl-C 130. Invalid combinations (positional prompt, `-f`, `--messages`, `-o`, `--code`, `--require-complete`, MCP tools, a terminal on stdin) exit 2. On macOS older than 26.4 an explicit `--max-tokens` / `APFEL_MAX_TOKENS` cap cannot be detected, so `--batch` with one is refused before reading (exit 2) rather than reporting a cut-off record as `ok`; without a cap it works on every macOS 26 and 27 (#481).
- `POST /v1/responses/input_tokens`: the OpenAI token-count call (`client.responses.input_tokens.count(...)`) for the stateless text + function-tool subset of the Responses API. It counts the input `/v1/responses` would send - same instructions, roles, tool definitions, `text.format` schema and truncation - with Apple's on-device tokenizer, without generating and without running a tool. The response is `{"object": "response.input_tokens", "input_tokens": N}` plus an additive `x_apfel` report: runtime `context_size`, `output_reserve`, `input_budget`, `untrimmed_input_tokens`, `fits`, `trimmed` and the `removed_input_items` that `truncation: "auto"` drops. `truncation: "disabled"` over budget is a 400 `context_length_exceeded` with the numbers. There is no estimate path: below macOS 26.4 (no tokenizer API) the endpoint returns 501 `token_counting_unavailable`, with Apple Intelligence down 503, and a tokenizer failure 503 `token_counting_failed`. Images, files, `conversation`, `previous_response_id` and generation-only parameters (`stream`, `temperature`, `max_output_tokens`, ...) are rejected by name. On macOS 27 the count equals the runtime-reported `usage.input_tokens` of the same request for text, instructions, multi-turn, `json_schema` and auto-truncated input, and with function tools since #555 (#485).

### Fixed

- On macOS older than 26.4 the stderr note for a `--max-tokens` run (apfel cannot tell a cap cut-off from a natural stop there) ended with "finish_reason is left out of the JSON envelope" even for plain output. That clause now appears only with `-o json` (#564).
- Tool descriptions and argument schemas now reach the model (#555). apfel passed client and MCP tools as transcript-only `ToolDefinition`s, which the macOS 26 and 27 runtimes silently ignore when no tool is registered with the session: the model saw only the tool names and guessed argument names. Every tool is now described in the instructions as a plain-language list placed before the call format (`- add: Add two numbers. Arguments: a (number, required); b (number, required)`; nested argument schemas as compact JSON), the way `--chat` already described tools (#144); tool execution stays out-of-band (#119). Measured with a tool whose arguments (`loc_code`, `unit_sys`) cannot be guessed from its name, 10 seeds: correct argument names 0/10 before on both macOS 26.1 and 27.0.1, 10/10 after on 27 and 9-10/10 on 26.1. A list was chosen over JSON schema text because on macOS 26.1 JSON schema text made the guardrail block `What is 2+2? Reply with just the number.` with the calculator tools (5/5), the list before the call format did not (0/5), and it costs fewer tokens. Prompt tokens rise because the model now reads the tools (one such tool on macOS 27: 178 -> 264). Budget checks and counted prompt tokens price exactly what the runtime reads, so `POST /v1/responses/input_tokens` with function tools equals the runtime-reported `usage.input_tokens` on macOS 27 (198 = 198 for one `add` tool; before: count 374, reported 173).
- The man page described the `-o json` envelope as having `usage` and `finish_reason` keys; it now lists the real keys (`model`, `content`, `finish_reason`, `metadata`) (#484).
- `--code` no longer exits 0 with empty stdout when the extracted code block is empty. A capped run (`--code --max-tokens 4`) often produced only the opening fence, and the empty block was printed as success (`"content": ""` with `-o json`). Empty extracted code now exits 7 (no code) like an empty response, with a stderr message (#484).
- The truncation warning named the context window even when an explicit `--max-tokens` cap was hit and told the user to pass `--max-tokens`. It now says the `--max-tokens N` cap was reached, and mentions the context window only when the context window was the cause; the `--require-complete` error names the cause the same way (#484).

### Changed

- JSON Schema properties are generated in the order the schema declares them, not alphabetically (#560). `SchemaParser` used to sort property names, so for a schema declaring `title` then `lines` the model wrote the lines first and the title last. The declared order is what OpenAI Structured Outputs follows, and the order a schema author chose matters for what the model writes (a title written first steers the text; reasoning before an answer). Measured on macOS 27.0.1 and 26.1: the model generates the properties in the order of the generation schema. The order is read from the raw schema text, for nested objects and `$ref` targets too; a nullable object (`anyOf` with `null`) and a schema with a duplicate property key keep the sorted order.
- Schema-constrained JSON (`response_format: json_schema` on `/v1/chat/completions`, `text.format: json_schema` on `/v1/responses`, CLI `--schema`, `--messages --schema` and `--batch --schema`) now lists keys in a stable order: the order the schema declares them (#560), which is the order the model generates them. Before, the key order came from the runtime and changed from run to run. The JSON values and the layout (`", "` and `": "` separators) are unchanged (#532).
- Context budgets and counted prompt tokens now include the default instructions the runtime adds to a conversation without a system message (46 tokens on macOS 27.0.1, measured as runtime `usage.input_tokens` against `tokenCount(for:)`), and a `json_schema` response format's prompt overhead on `/v1/chat/completions` and `/v1/responses`. Before, both were left out, so a request within about 50 tokens of the budget could pass the budget check and then overflow in the runtime. The MCP tool-result truncation on the server and the `--chat` rotation check price their input the same way, so they agree with the budget check. `--count-tokens` is unchanged. Only applies where Apple's tokenizer is available (macOS 26.4+); the chars/4 fallback is unchanged (#485).

## [1.17.1] - 2026-11-11

### Changed

- Hummingbird 2.26.0 -> 2.27.1. 2.27.1 fixes a lost `produceMore` event that could hang a request body when an inbound-close handler is in use - the mechanism the server now uses to cancel abandoned requests (#542).

### Fixed

- A one-shot prompt far beyond the context window exits 4 with `[context overflow]` and the real token count on every OS; macOS 26.1 used to reject it as an unsupported language (exit 1) before looking at its size. Only prompts that could reach half the budget pay for the extra token count (new `PromptBudgetCheck` in ApfelCore) (#544).
- When the on-device tokenizer is unavailable (macOS 26.0 to 26.3, or the model not ready), the fallback estimate for a conversation now includes the chat-template framing the chars/4 text estimate cannot see: 5 tokens per message plus 64 per conversation, measured on macOS 27.0.1. Before, trimming a long history kept about 1000 tokens too many and the request failed with a context overflow (new `TokenEstimate` in ApfelCore) (#544).
- Non-streaming `/v1/chat/completions` and `/v1/responses` requests now cancel generation and release their concurrency permit when the client disconnects mid-flight. Before, the handler ran `collectStream` to completion and held the semaphore - clients that retried on timeout stacked up and after `--max-concurrent` of them every new request got 429. The fix wraps both routes in Hummingbird's `consumeWithCancellationOnInboundClose`, which detects inbound TCP close and cancels the handler task. Trade-off: HTTP keep-alive is lost on these routes; on localhost the reconnection cost is negligible (#542).
- `ApfelError.decodingFailure` is now retryable. On macOS 26.1 the smaller model fails guided decoding more often; retrying (up to 3 attempts with exponential backoff) gives it another chance before surfacing a 500 to the client (#544).
- Tool calls the macOS 26.1 model writes inside a ```` ```function ```` fence are detected: any one-word fence tag is stripped, and inside a fence tagged `function` / `tool_call(s)` the bare form `[{"name": "add", "arguments": {...}}]` is read as a call. Before, such a call came back as plain text and the MCP tool never ran. The same JSON as a whole answer or in a `json` fence stays content (#544).
- Server streaming (SSE `/v1/chat/completions`, Responses `/v1/responses`, CLI `StreamPrintSink`) now computes content deltas in Unicode scalars instead of Characters. If a snapshot boundary ever falls inside a grapheme cluster (CR then CRLF, a base letter then a combining accent, an emoji then a skin-tone modifier), the merged scalars are no longer silently lost from the stream (#543).

## [1.17.0] - 2026-11-11

### Added

- Bare `apfel` at an interactive terminal (stdin AND stdout on a TTY) now prints a 4-line welcome (one-shot, `--chat`, `--help` entry points) and starts an interactive chat instead of failing with usage/exit 2. The historical contract is kept whenever stdout is redirected (usage on stderr, exit 2, empty stdout, #250), so scripts can never hang on a hidden prompt; an unavailable model still shows the existing remediation text and exits 5. Decision policy (`NoArgsLaunch`) and banner (`WelcomeBanner`) are pure ApfelCLI and unit-tested.
- `unknown option` errors now suggest the nearest known flag ("did you mean --serve?") for conservative near-misses (edit distance <= 2, flag core >= 4 chars) and always point at `apfel --help`. Pure `FlagSuggestion` in ApfelCLI, unit-tested.
- `apfel --serve` with the model unavailable prints a loud startup notice on stderr naming the reason and the remediation; the server still starts (availability can flip while running, /health and /v1/models work regardless). Notice text is pure ApfelCLI (`ServeStartupNotice`) and unit-tested.
- New `ApfelEngine` library product (preview): a print-free, on-device generation engine a downstream app (for example a GUI chat app) can import instead of driving FoundationModels itself. Its surface is data only, no FoundationModels types: the `Engine` protocol (`send` streaming `EngineEvent` deltas, usage and the finished `EngineResponse`; `send(_:images:)` for image turns on macOS 27, capability-gated by the caller; `modelInfo()` with availability, the runtime context window, capabilities and the macOS 27 variant name; `contextStatus`, `sessionUsage`, `transcript`/`resume`, `reset`, `setOptions`), `OnDeviceEngine` and `EngineFactory`. Usage is counted with the on-device tokenizer; a failed or cancelled turn never counts, and `.revert` also restores the conversation after a cancelled turn. Only the engine surface is public: its internal session and trimming helpers are `package` (visible to apfel itself, not to apps). Capabilities and the variant name are read by the engine itself, so a consumer gets the macOS 27 values without any host wiring. Covered by unit tests against a fake backend and a downstream-package smoke test. Preview means the API may still change in a minor release; see STABILITY.md (#531, thanks @tcsenpai).
- New additive `ApfelCore` types for the engine: `EngineTranscript` (apfel's own versioned, Codable conversation format; a future format version is refused with `EngineTranscriptError.unsupportedVersion` instead of misread), `EngineOptions` (Codable per-conversation generation options with `normalized()` clamping before they reach the SDK, which silently accepts out-of-range values such as temperature 5.0; `.defaults` reproduces the previous behavior) and `ErrorRecovery` (`.preserve` / `.revert`: what happens to the conversation when a turn fails) (#531).

### Changed

- When the guardrails refuse a request that has `-f` / `--file` input, the error now suggests `--permissive` instead of only "Try rephrasing". The default guardrails stay as they are; on macOS 27 they refuse OCR'd image text more often than on 26 (3 of 5 test images vs 0 of 5), and the message now points at the opt-out (#505).
- `--help` OPTIONS are grouped (Generation / Input & output / Tools (MCP) / Diagnostics / Meta) with no flag added, removed or renamed. The text moved to ApfelCLI (`UsageText`) so unit tests guard both the grouping and full `knownFlags` coverage; the `OPTIONS:` / `CONTEXT OPTIONS:` / `SERVER OPTIONS:` section headers parsed by the drift tests are unchanged.
- `TokenCounter`, the session core, `ContextManager`, `Summarizer` and the FoundationModels helpers (`SchemaConverter`, `VisionSupport`, `TypedErrorSupport`, `UsageAccounting`, `ToolCallingSupport`) moved from the executable into `ApfelEngine`, so the CLI, the server and library consumers share one generation core. Refactor only: CLI and server behavior are unchanged (#531).

### Fixed

- A remote MCP server (`--mcp https://...`) that keeps sending is cut off at the 10 MB response cap while reading; before, the cap was checked only after the whole body was in memory, and the request timeout is an idle timeout, so an endless response was buffered without bound.
- `--debug` keeps at most 64 KiB of each request body in the log store and on stderr (with a marker naming the full size); bodies can be 24 MiB on macOS 27, and 1000 of them were kept whole. New `LogBody.truncatedUTF8(_:limit:)` in ApfelCore.
- A streamed answer that runs into the context window keeps its content: with `response_format: json_object`, while the tool-call gate was holding, or under a forced `tool_choice`, the stream sent `finish_reason: "length"` and no text (the same request without streaming returned 2058 characters). A cut-off `json_object` answer also loses its unclosed ```` ```json ```` opening fence in both modes (new `JSONFenceStripper.stripTruncated(_:)` in ApfelCore).
- `response_format: json_object` holds after an MCP tool round on `apfel --serve --mcp`: "What is 247 times 83?" came back as prose ("247 times 83 is 20,501.") instead of JSON.
- The MCP auto-execute path reports `finish_reason: "length"` when `max_tokens` cuts the answer, instead of always `"stop"`. A streamed answer after a tool-policy repair round decides `length` vs `stop` from the final round's tokens, not the sum with the discarded round.
- An empty `APFEL_TOKEN` is treated as unset, like every other `APFEL_*` variable, and `--token ""` is rejected; before, either locked the server (every request 401, no client can send an empty token).
- A `max_tokens` above 2147483647 (`Int32.max`) is clamped to that value instead of failing with an opaque HTTP 500 / exit 1; the context window ends generation long before either. New `BodyLimits.sdkMaxResponseTokens(_:)` in ApfelCore.
- A temperature between 0 and 0.001 (`temperature: 0.0001`, `--temperature 1e-5`, as clients send for "deterministic") no longer stalls the model: on-device sampling at such values emits garbage until the context window fills (measured 3.5 minutes, then a false context-overflow error, and every other request queued behind it). apfel now treats any temperature below 0.001 as greedy decoding and does not forward it, in the CLI, the server and ApfelEngine. `temperature: 0` together with `top_p` is now greedy too, matching what OpenAI clients mean by temperature 0. New `SamplingDecision.minimumSamplingTemperature` and `forwardedTemperature(_:)` in ApfelCore.
- `make build` / `make install` now fails early with a clear message when the active SDK is older than macOS 27, instead of falling through to `swift build` which produces cryptic compiler errors about missing FoundationModels types. Since v1.15.0 the sources use macOS 27-only API (`LanguageModelSession.Usage`, `LanguageModelCapabilities`, etc.) behind runtime `#available` gates; the compiler needs the 27 SDK to see those declarations even though the binary runs on macOS 26. Prebuilt binaries (`brew install apfel`, nixpkgs) are unaffected (#520).
- CI builds on GitHub's `xcode-27` runner (macOS 27 SDK) and is green again; a new `macos-26-launch` job starts the SDK-27-built binary on a real macOS 26 runner (deployment floor `26.0`, `--version`, `--model-info`, `--serve` + `/health`), so a strongly linked macOS 27-only symbol can no longer slip into a release unnoticed (#520, #205).
- `--retry` (and the server's retry setting) now retries a macOS 27 typed `rateLimited` error whatever language its message is in. Every retry in apfel now decides through the same typed classifier as the rest of the error handling; before, it matched English keywords only, so on a non-English system a rate limit was not retried. ApfelCore gains an additive `withRetry(maxRetries:delays:classify:operation:)` overload for hosts that can classify typed errors (#522).
- On macOS 27, reasoning entries in a transcript (`Transcript.Entry.reasoning`) now count toward the chars/4 token estimate apfel falls back to when the tokenizer is unavailable; before they were skipped and the estimate came out low. The exact tokenizer path was not affected. Builds against the macOS 27 SDK are free of the non-exhaustive-switch warnings this caused, and source comments no longer name a fixed context size (#513, #192, #330).
- On macOS 27, when the model refuses after a tool-policy repair round, the refusal's `usage` now includes the earlier round instead of dropping it: the earlier round's runtime-reported tokens plus the counted refused round, in chat (streaming and non-streaming), the tool-calling path and `/v1/responses`. On macOS 26 the numbers are unchanged. New ApfelCore helper `TokenUsage.refusal(completedRounds:refusedRound:)` (#516).
- `brew install apfel` on macOS 27 gets the macOS 27 error behaviour (the real token count and window on context overflow, `Retry-After` on rate limits) like the release tarball does. The runtime decides by the binary's SDK stamp, and SwiftPM's default build system - which homebrew-core uses - stamped `sdk 26.0` even on the 27 SDK (the 1.16.0 bottle measured `minos 26.0 sdk 26.0`). `Package.swift` now pins the stamp to `26.0` / `27.0` for every build system; CI checks it on the binary (#521).
- Non-streaming `/v1/chat/completions` and `/v1/responses` requests now cancel generation and release their concurrency permit when the client disconnects mid-flight. Before, the handler ran `collectStream` to completion and held the semaphore - clients that retried on timeout stacked up and after `--max-concurrent` of them every new request got 429. The fix wraps both routes in Hummingbird's `consumeWithCancellationOnInboundClose`, which detects inbound TCP close and cancels the handler task. Trade-off: HTTP keep-alive is lost on these routes; on localhost the reconnection cost is negligible (#542).

## [1.16.0] - 2026-10-05

### Added

- `tool_choice` reaches the macOS 27 runtime (#510 item 3, #197). On macOS 27 apfel sets `GenerationOptions.ToolCallingMode` for the request: `auto` (and an omitted `tool_choice` with tools in scope) maps to `.allowed`, `none` to `.disallowed`, on both `/v1/chat/completions` and `/v1/responses`; the debug trace names the applied mode (`runtime_mode=`). The SDK's `.required` mode is deliberately NOT used: with apfel's out-of-band tool calling (#119 - transcript tool definitions, no registered `FoundationModels.Tool`) the runtime rejected every `.required` request with `LanguageModelError` "An unsupported generation guide was used" (0/10 seeds survived on macOS 27.0.1/M2), while apfel's existing prompt steering + `ToolPolicy` enforcement satisfied `tool_choice: "required"` on 10/10 of the same requests - so `required` and named functions keep the steering + enforcement path on every OS (there is also no per-tool mode in the SDK). Measured before/after on the bundled calculator's `multiply` schema, 10 seeds each: `required` on a greeting prompt 10/10 -> 10/10 tool calls, `auto` on the same prompt 0/10 -> 0/10, `auto` on a multiplication prompt 10/10 -> 10/10, `none` on the multiplication prompt 0/10 -> 0/10 - behavior preserved, with the runtime now told the same contract. macOS 26 generation options are byte-identical to before. New `ApfelCore` surface (additive): `ToolCallingDirective` (#510)
- Typed `LanguageModelError` classification on macOS 27 (#510 item 4, #197). Every main-target catch site now classifies via the typed cases before falling back to the mirror/keyword classifier (which remains the macOS 26 path and the fallback, #181/#193 tests untouched). Context overflow names the real numbers on macOS 27 - CLI: `[context overflow] Input exceeds the model's context window: the input is 4362 tokens, the window is 4096 tokens.` (exit 4), server: the same message on the 400 `context_length_exceeded`, from the SDK payload when the model throws and from apfel's own counted numbers when the pre-generation budget check fires; macOS 26 keeps the generic wording byte-identical (verified on macOS 26.1). A typed `rateLimited` with a `resetDate` becomes a `Retry-After` header on the 429. `timeout`, `unsupportedCapability` and `unsupportedTranscriptContent` have no dedicated `ApfelError` home and map to `.unknown` with the SDK message preserved. New `ApfelCore` surface (additive): `ApfelError.contextWindowExceeded(tokenCount:contextSize:)`, `ApfelError.rateLimitedUntil(retryAfterSeconds:)`, `ApfelError.retryAfterSeconds` property and `ApfelError.retryAfterSeconds(until:now:)` (#510) Applies to binaries linked against the macOS 27 SDK (the GitHub release tarball and the Homebrew tap; `make preflight` now asserts the stamp). A binary built from source with a plain `swift build` or an older SDK is stamped 26.0 and keeps the generic messages.

### Changed

- `GenerationOptions` are built with the macOS 27 SDK's `init(samplingMode:...)` instead of the deprecated `init(sampling:...)` (#510 item 5). The new initializer is back-deployed by the SDK to macOS 26 and forwards to the old one, so the sampling mapping (temperature 0 greedy, top-p nucleus, seeded top-k) is identical on both OS versions - verified via the seeded-determinism integration tests on macOS 27.0.1 and a seeded `--temperature 0` double-run on macOS 26.1. This removes the only deprecation warning in a macOS 27 SDK build (#510)

### Fixed

- A context overflow in the middle of a streamed answer on macOS 27 truncates gracefully again (`finish_reason: length`, partial content kept, exit 0) instead of discarding the streamed text with exit 4 / HTTP 400: the typed `contextWindowExceeded` case is now treated like `contextOverflow` by the stream resolver. macOS 26 was never affected (#510).

## [1.15.0] - 2026-10-05

### Added

- Image input on macOS 27 (#510 item 2). `/v1/chat/completions` and `/v1/responses` accept OpenAI-shape image parts (`image_url` / `input_image`) as base64 data URLs (`image/png`, `image/jpeg`, `image/webp`, `image/heic`, `image/gif` first frame; 20 MB base64 cap per image; longest side downscaled to 4096 px; `detail` accepted and ignored) and attach them to the on-device model natively - streaming, `json_schema`, tool-calling rounds and history turns included, with image turns surviving session rebuilds and retries. Remote `http(s)` URLs are always 400 ("apfel does not fetch remote images - send a data URL"; 100% on-device), and `file://` URLs / local paths are always 400 (the server never reads files for an HTTP client). The request-body cap is 24 MiB where images are accepted; macOS 26 keeps the 1 MiB cap and its exact existing 400, extended with "image input requires macOS 27". CLI: `-f photo.jpg` and piped image bytes on macOS 27 attach the image natively IN ADDITION to the extracted OCR/classification text (`--debug` reports which), and `--count-tokens` says on stderr that the attachment is priced by the runtime at generation time. New `ApfelCore` surface (additive): `ImageInput`, `ImageInputPolicy`, `ImageURLContent`, `ContentPart.image_url`, `OpenAIMessage.textIgnoringImages` / `imageParts`, `ResponsesInputItem.imageParts` / `unsupportedPartTypes`, validator `imagePolicy` overloads, `ApfelError.invalidImageInput`, `BodyLimits.visionMaxRequestBodyBytes` (#510)
- Model capabilities on the wire (#510 item 6, capabilities half). `apfel --model-info` gains a `capabilities:` line, `/health` and `/v1/models` gain a `capabilities` array (snake_case names read from `LanguageModelCapabilities` on macOS 27: `vision`, `tool_calling`, `guided_generation`, `reasoning` when present) plus a `capabilities_reported` boolean that is `false` on macOS 26 - mirroring `context_window_measured` so clients can feature-detect instead of guessing. New `ApfelCore` surface (additive): `ModelCapability`, `CapabilitiesReport` (#510)

## [1.14.0] - 2026-10-05

### Changed

- `usage` comes from the FoundationModels runtime itself on macOS 27 (#510 item 1, #504). Every response on macOS 27 carries `Response.usage` (and each stream snapshot carries the running equivalent), so `/v1/chat/completions` (non-stream, stream with `stream_options.include_usage`, MCP auto-execute, `json_schema`), `/v1/responses` (non-stream and stream) and the CLI's finish-reason check now take `prompt_tokens`/`completion_tokens` straight from the SDK instead of making separate `tokenCount(for:)` round trips before and after the model call; requests with several model calls (tool-call rounds, tool-policy repair rounds) report the per-call sum, and `/v1/responses` now fills `input_tokens_details.cached_tokens` with the runtime's real prefix-cache number. Measured on an idle M2 (macOS 27.0.1), non-streaming "Reply with exactly: hello": median 0.49 s before, 0.34 s after (x5 `curl time_total`) - most of the server-vs-`fm` gap from #504. The numbers themselves become the runtime's own accounting: the same hello request reports `prompt_tokens` 60 instead of 14 (Apple's chat-template framing is now included) and tool definitions are priced as the runtime actually renders them (~113 tokens for a definition the entry-counting path priced at ~1635). macOS 26 is byte-identical on the wire: no runtime-reported usage exists there, and the TokenCounter path runs unchanged (verified against the v1.13.0 binary on macOS 26.1). Refusals and pre-response errors still count via TokenCounter on both OS versions - a thrown error reports no usage. Context-budget pre-flights and `--count-tokens` are unaffected. New `ApfelCore` surface: `TokenUsage` (additive).

## [1.13.0] - 2026-10-05

### Changed

- Documentation no longer claims an 8192-token context window on macOS 27. That figure came from a macOS 27 beta; on the shipped macOS 27.0.1 the model reports 4096 tokens (`context_window_measured: true`), the same as macOS 26. README and docs now say "4096 tokens on macOS 26 and on M1/M2 Macs, 8192 on macOS 27 with an M3 or newer chip and 12 GB+ (Apple's AFM 3 Core Advanced model)" and point to `apfel --model-info` for the live value. New page [docs/apfel-vs-fm.md](docs/apfel-vs-fm.md) compares apfel with Apple's `fm` CLI that ships in macOS 27 (#192, #193).

- `docs/file-extraction.md` documents that macOS 27's default guardrails sometimes refuse prompts built from OCR'd image text (3 of 5 runs on the Apollo 11 plaque fixture, none on macOS 26) and that `--permissive` is the intended remedy; the OCR integration test now runs with `--permissive` for that reason (#193).

### Fixed

- MCP tool calls are validated against the tool's declared `inputSchema` before execution, and schema-rejected calls are retried with a corrective re-prompt. On macOS 27 the model can invent an argument shape - e.g. `multiply({"numbers": [247, 83]})` against a schema requiring `a` and `b` - and an all-optional-params server then "succeeds" with defaults (returning 0). apfel now checks that every `required` key is present and that no keys outside a non-empty `properties` appear (`additionalProperties: true` lifts that check; an empty `properties` object does not close the schema, matching JSON Schema), rejects the call without executing it, feeds an error tool-result naming the tool, the missing/unexpected keys and the expected parameters (with types) back, and re-prompts with the tool schemas back in scope plus a reliability-tested corrective instruction, so the model re-emits the call with the correct names within the existing re-prompt cap. The model's habit of dropping the final `}` of the retried arguments is repaired when (and only when) the balanced text parses as JSON. Valid calls take exactly the same path as before; measured 10/10 correct `multiply` answers against the bundled calculator and 5/5 against a defaults-answering server on macOS 27.0.1. New `ApfelCore` surface: `MCPProtocol.validateToolArguments(name:arguments:inputSchemaJSON:)` and `MCPProtocol.toolRetryPrompt(name:inputSchemaJSON:)` (#193). The repair only adds missing closing braces/brackets after a complete value and never closes a truncated string or number, so a call like `{"path": "/usr/lo` still fails loud and is retried instead of executing with a fabricated value. `additionalProperties: true` or a schema object for it keeps extra keys allowed.
- Guardrail hits on macOS 27 are classified again for binaries built against a macOS 26 SDK (every Homebrew, nixpkgs and MacPorts build so far). macOS 27 throws the legacy `GenerationError` to such binaries without a case name in its mirror (`May contain unsafe content`, description `Detected content likely to be unsafe`), and the classifier returned `.unknown`: the CLI exited 1 with `[error]` instead of 3 with `[guardrail]`, and the server answered HTTP 500 `server_error` instead of 400 `content_policy_violation`. The type-name branch now falls through to the description keywords. Binaries built against the macOS 27 SDK receive `LanguageModelError` ("The model's safety guardrails were triggered.") and were already classified correctly. `--debug` now prints the raw error type, mirror and description next to the classification so the next OS change is diagnosable from the terminal (#193).
- `apfel --code` on macOS 27. The new on-device model read the steering directive's phrase "use a correct language info string on the fence" as a data field and answered with `{"language_info": {"name": "English", "iso_639": "en"}, "command": "brew outdated"}`, `# lang: python` suffixes or a `LANG=en_US` prefix instead of a bare command. The directive now shows the fence by example ("three backticks followed by the language name, for example ```bash") and no longer says "info string"; verified 3/3 prompts on macOS 27.0.1 and 3/3 on macOS 26.1 with the same wording (#193).

## [1.12.0] - 2026-09-24

### Added

- Structured-output and tool-parameter schemas resolve local `$ref` pointers. `response_format.json_schema` (Chat Completions), `text.format` (Responses), `apfel --schema` and `tools[].function.parameters` all run through one compiler, which now expands `#/$defs/...` and `#/definitions/...` references in place - including references to any local node, RFC 6901 escapes (`~0`, `~1`) and percent-encoded segments, a `description` sibling next to the `$ref`, definitions that reference other definitions, and the Pydantic `Optional[Model]` shape `anyOf: [{"$ref": ...}, {"type": "null"}]`. Ordinary Pydantic / zod models with nested types now work through `client.chat.completions.parse(...)` without a hand-flattened copy. External references (`https://...`, `other.json`) are rejected without any filesystem or network access, unresolved pointers and recursive schemas are rejected explicitly, and expansion is bounded (16 nested references, 512 nodes). New `ApfelCore` surface: `SchemaIR.boundedInteger`, `.boundedNumber`, `.boundedArray`; `SchemaParser.Error.externalReference`, `.unresolvedReference`, `.cyclicReference`, `.referenceDepthExceeded`, `.schemaTooLarge`, `.unsupportedConstraint`, `.invalidConstraint`, and `SchemaParser.Error: CustomStringConvertible` - additive enum cases, a MINOR change under the STABILITY.md enum-evolution policy (#479).
- Numeric and array bounds reach the model. `minimum` / `maximum` / `exclusiveMinimum` / `exclusiveMaximum` on `integer` and `number` nodes and `minItems` / `maxItems` on arrays were parsed and then discarded; they now compile to FoundationModels generation guides and array element limits, so a `rating` declared `1..5` is generated in `1..5` and a `tags` array declared `minItems: 2, maxItems: 3` has two or three entries. Exclusive bounds become the equivalent inclusive bound (the adjacent integer, or the adjacent representable `Double`), and the draft-4 boolean `exclusiveMinimum: true` form is honoured. Supported and rejected keywords are documented in `docs/openai-api-compatibility.md`, "JSON Schema support" (#479).

### Fixed

- Two differently shaped nested objects (or string enums) that share a property name no longer lose one shape. FoundationModels hoists every named node into `$defs` by name and lets the first definition win, and apfel named nested nodes after their property key - so with `person.contact {email}` and `company.contact {phone}` in one schema, `company.contact` was generated with the email shape: HTTP 200, `strict: true` echoed back, and output that violated the caller's schema with nothing in the response to show it. Object and enum names are now unique per distinct shape within one schema document; a later, differently shaped node with the same key is titled `contact_2`. Identical shapes still share one name (#479).
- Validation keywords that on-device schema-guided generation cannot enforce are rejected before generation instead of being silently dropped. The response is a 400 `invalid_request_error` naming the keyword and its JSON pointer (`"multipleOf" at #/properties/price ...`) on `/v1/chat/completions` - also with `stream: true`, before any SSE frame - and `/v1/responses`; `apfel --schema` exits 2 with the same message and the file name. Rejected: `multipleOf`; `minLength`, `maxLength`, `pattern`, `contentEncoding`, `contentMediaType`, `contentSchema`; `uniqueItems: true`, `contains`, `minContains`, `maxContains`, `prefixItems`, `additionalItems`; `minProperties`, `maxProperties`, `patternProperties`, `propertyNames`, `dependentRequired`, `dependentSchemas`, `dependencies`, schema-valued `additionalProperties` / `unevaluatedProperties` / `unevaluatedItems`; `enum` / `const` on non-string types; `not`, `if`, `then`, `else`, `$dynamicRef`, `$recursiveRef`. Unsatisfiable schemas are rejected the same way: `minimum` above `maximum`, `minItems` above `maxItems`, negative or fractional counts, an empty `enum`, `required` naming a property that is not declared. Keywords that do not apply to the node's type (`minLength` on an integer), unknown keywords, boolean `additionalProperties`, and annotations (`title`, `default`, `examples`, `format`, `$schema`, `$id`, `nullable`, `x-*`) stay accepted. Tool parameter schemas keep the documented text-injection fallback rather than failing the request. A string `enum` without an explicit `type` (Pydantic `Literal[...]`) now parses as a string choice instead of an empty object, and a string `const` as a single-value choice (#479).

## [1.11.1] - 2026-09-24

### Fixed

- `make install` and `make build` no longer fail under Command Line Tools on SwiftPM 6.4+. SwiftPM 6.4 changed the default `--build-system` from `native` to `swiftbuild`, which dies with "Unknown error parsing property list" without Xcode. All Makefile and `scripts/*.sh` `swift build` and `swift run` invocations now pin `--build-system native`, and a policy test keeps it that way. `docs/install.md` updated with a troubleshooting section for users running `swift build` directly (#194).
- Trimming client-supplied history no longer splits a tool exchange. Every strategy selected individual transcript entries (`suffix(k)` / `prefix(k)` / a per-entry window), so a boundary landing between an assistant `tool_calls` message and the `tool` messages answering it handed the model an orphaned call or an unexplained result, and a trailing tool result could be trimmed away entirely while the synthetic "respond to the tool result above" prompt still referenced it - under `oldest-first` the continuation lost the results even when every message was small. A pure `ApfelCore.ToolExchangeGrouping` now treats a tool-call message and all its matching results as one indivisible group; `newest-first`, `oldest-first`, `sliding-window` and `summarize` select whole groups (a tool exchange counts as one `x_context_max_turns` / `--context-max-turns` turn), the exchange a trailing tool result belongs to is pinned and priced as required (too large for the runtime-derived budget is a context-overflow error before generation, not a silent drop), and the summarizer describes tool calls and results instead of dropping them. Tool results resolve their name through `tool_call_id` instead of the optional client `name`, and a result that answers no call, a call with a missing or duplicate result, or a `tool` message without `tool_call_id` is rejected up front with the offending `messages[i]` path - 400 on `/v1/chat/completions`, exit 2 for `apfel --messages` - matching the OpenAI API. The `--mcp` auto-execute follow-up now prices a large tool result against the transcript it will actually build (instructions, originating prompt, tool-call entry, final prompt) instead of the joined message text, so the #221 truncation leaves room for the pinned exchange (#482).
- `tool_choice` and `parallel_tool_calls` are now enforced at the response boundary instead of only steered by prompt instructions. Before, `tool_choice: "none"` still let tool-call-shaped model output through as an executable `tool_calls` response (and, with `--mcp`, still auto-executed it), a forced choice the model ignored came back as HTTP 200 with a plain-text answer that looked complete, a call to a function the client never defined was exposed as-is, and `parallel_tool_calls` was not decoded at all. A pure `ApfelCore.ToolPolicy` now resolves the contract from `tool_choice`, the effective tool set (client tools or attached MCP tools) and `parallel_tool_calls`, and judges every detected call on the non-streaming, streaming, MCP auto-execute and `/v1/responses` paths: `none` makes tool-shaped output ordinary content and disables MCP dispatch; a `required` or named choice that nothing in scope can satisfy is a 400 with `param: "tool_choice"` before generation; a named choice presents only that function to the model and may name an attached MCP tool; plain text under a forced choice, or a call to a function outside the scope, is a typed 500 (`code: "tool_choice_not_satisfied"` / `"tool_call_not_allowed"`, terminating an SSE stream with the same error object); `parallel_tool_calls: false` returns at most one call. `/v1/models` advertises `parallel_tool_calls` (#480).

## [1.11.0] - 2026-09-19

### Fixed

- Exported `APFEL_SYSTEM_PROMPT`, `APFEL_TEMPERATURE`, `APFEL_MAX_TOKENS`, `APFEL_CONTEXT_STRATEGY`, `APFEL_CONTEXT_MAX_TURNS` or `APFEL_CONTEXT_OUTPUT_RESERVE` no longer make `apfel --serve` (and `--benchmark`, `--model-info`, `--update`) exit 2 with an error about a flag the user never passed. The #370 guard rejected env-derived prompt defaults exactly like explicit flags; those variables are standing defaults for prompt modes, so they are now dropped in input-ignoring modes with a one-line stderr notice `apfel: ignoring APFEL_... in --serve mode`. Explicit flags keep the hard error (#496).
- `max_completion_tokens` in chat-completions requests was silently ignored because `ChatCompletionRequest` only decoded `max_tokens`. Modern OpenAI clients (LangChain, openai-python) send `max_completion_tokens` instead, so the caller's output-token cap was dropped and the model generated an unbounded response. Both fields are now decoded and resolved to one effective limit; providing both with different values returns 400 with `param: "max_completion_tokens"`. `/v1/models` advertises the new field (#478).
- `apfel --model-info`, `/health` and `/v1/models` no longer present the assumed context-window floor as a measured value. `TokenCounter.contextSize` falls back to 4096 when `SystemLanguageModel.contextSize` reports 0, which it does for the whole macOS 27 cold start (~80s) and whenever the model is not ready - the floor is correct and stays, because without it `inputBudget` goes negative and the model never warms up (#192). What was wrong is that the fallback was rendered indistinguishably from a real reading. On macOS 26 that is invisible, since the floor equals the true window; on macOS 27 the true window is 8192, so every one of these surfaces reported half the machine's real capacity as fact, and `/health` is what an OpenAI-compatible client reads to size `max_tokens`. The measured/assumed distinction now lives in `ApfelCore.ContextWindowTracker`, `--model-info` marks an assumed value, and `/health` and `/v1/models` carry an additive `context_window_measured` boolean - `context_window` stays a positive integer, so the #192 guarantee and existing clients are unaffected (#491).

## [1.10.0] - 2026-09-07

### Fixed

- An MCP server can no longer hang apfel forever. `--mcp-timeout` bounded only the read side; `send` did a blocking `write(2)` with no deadline at all. The amplifier was the ping path: `classifyIncoming` echoes the server's `id` back verbatim, so the server chose how many bytes apfel had to write - a ping carrying a 256 KiB id forces a ~256 KiB reply into a ~64 KiB pipe, and if the server then stops reading its stdin apfel blocks in `write(2)` and never returns. The whole process wedged and had to be SIGKILLed, `Ctrl-C` never ran, and in `--serve` mode one misbehaving MCP server took the model endpoint down for every client. Writes are now non-blocking and bounded by `poll` against the same deadline, and an oversized ping id is refused rather than echoed (#418).
- `chatFailure` and `responsesFailure` were identical duplicates of the same HTTP failure builder; they are now one shared `openAIFailure`. Internal only, no change to wire behaviour (#437).
- The `--chat` history file is created `0600` before libedit writes prompts into it, and its parent directories `0700`. libedit's `write_history()` uses `fopen(path, "w")`, which creates the file at `0666 & ~umask` - 0644 under the default umask - so the user's prompts were written into a world-readable file and only chmod'd afterwards. If `write_history` failed, the early return left it at 0644 for good. An existing file that has drifted to a wider mode is now corrected too. History persistence is still opt-in via `APFEL_HISTFILE` (#473).
- A stream retry no longer splices the previous attempt's partial output onto the new attempt's text. `StreamPrintSink` tracked only a character-count high-water mark and assumed a retried generation reproduces the same prefix, so when the retry produced different wording - the normal case at any temperature above 0 - the user saw the first attempt's prefix welded to the tail of the second, with exit code 0 and text that looked plausible. The sink now compares the actual emitted text and signals the discontinuity instead of hiding it (#402).
- Exhausting the MCP re-prompt cap is now reported as an error instead of a successful answer. When the model was still requesting a tool call after 3 rounds, apfel stripped the pending tool-call JSON and returned whatever text was left with `finish_reason: stop`, so the caller received a half-finished answer with no indication that tool work had been abandoned. Stripping the raw JSON is right - it must never leak to the user (#187, #358) - but presenting the remainder as a normal completion was not. Both the CLI and HTTP paths now fail loudly, and the cap lives in one shared constant rather than being written twice (#435).
- `shellOutput` drains the child's stdout before waiting for it to exit, and distinguishes failure from empty output. Reading after `waitUntilExit()` deadlocks once the child's output exceeds the OS pipe buffer - the child blocks in `write(2)` waiting for the parent to read, and the parent will not read until the child exits. The helper also swallowed launch errors, discarded stderr and ignored a non-zero exit status, so all three failure modes were indistinguishable from a successful empty result; it now returns `nil` on failure. Latent rather than live before this - `brew info --json=v2 apfel` is ~4.5 KB against a 64 KiB pipe - but one formula-metadata growth spurt from hanging `apfel --update` (#433).
- A remote (Streamable HTTP) MCP server that rejects `notifications/initialized` now fails the handshake instead of being attached and used anyway. The remote path discarded the error with `try?` while the stdio path propagated it, so the two transports disagreed about whether initialization had to succeed (#432).
- Blocking MCP stdio I/O now runs on a GCD thread instead of `Task.detached`. The code said it ran "off the cooperative thread pool", but `Task.detached` changes context inheritance (priority, task-locals, cancellation), not the executor - a detached task is still scheduled on Swift's cooperative executor, so the synchronous `poll`/`read` loop parked a cooperative worker for the whole exchange while holding a lock and blocking on the subprocess (#431).
- A truncated `/v1/responses` stream now ends with `response.incomplete` instead of `response.completed` carrying a payload that says `"status": "incomplete"`. Both terminal paths computed the correct status and then hardcoded the wrong event name, and `response.incomplete` appeared nowhere in the codebase - so a client switching on the event name, which is what SSE clients do, recorded a truncated answer as a complete one (#412).
- `/v1/responses` returns 400 for malformed input content instead of 500, and rejects image parts instead of silently discarding them. An empty string, a non-string scalar, or a text part with no `text` all reached generation and surfaced as HTTP 500 "Last message has no text content" - caller mistakes reported as server faults - while an `input_image` part was dropped and the request succeeded with 200, so the caller believed the image had been considered. Chat Completions already got both right (`.emptyLastMessageContent` from #233, and `.imageContent`); the Responses surface now matches (#409).
- An unrecognised `role` on any message other than the last is now a 400 instead of silently deleting that turn. `ChatRequestValidator` only checked `messages.last?.role`; earlier messages went to `ContextManager.historyEntry`, which returns `nil` for an unknown role, and the caller's `compactMap` removed them. A typo like `"assistent"` - or the wrong case, `"User"` - deleted conversation history and the answer was generated against a conversation the caller never sent, with HTTP 200 and no indication anywhere in the response. OpenAI returns a 400 here, so SDKs and test suites written against the real API would not catch it either. `developer` is now a recognised instruction role and reaches the model, rather than being accepted and then dropped by the same mechanism (#405).
- `apfel --count-tokens --mcp <server>` now includes the prompt in the reported `total`. `ContextManager.makeSession` deliberately excludes the final prompt from its transcript entries because generation sends it separately, so every other call site wraps the result in `sessionInputEntries(builtEntries:finalPrompt:options:)` to add it back - the `--mcp` branch assigned the raw entries instead. The total was therefore the same no matter how long the prompt was, making both the `fits` verdict and the reported headroom wrong exactly when a user is checking whether a long prompt will fit (#399).
- Repeating `--messages` now follows last-flag-wins like every other repeated flag in the parser. `--messages -` set `messagesFromStdin` and a later `--messages <file>` set `messagesJSON` without clearing it, and `main.swift` checks the stdin flag first - so the file that was read and validated was thrown away, apfel read empty stdin, and it exited 2 with `invalid --messages JSON from stdin` while a perfectly valid conversation file sat unused. The error pointed at stdin, which the user had not asked for on that invocation (#416).
- Unreadable or invalid-UTF-8 piped stdin now fails loudly instead of being silently treated as empty. `readStdinData` mapped any read failure to empty `Data()` and `stdinPromptText` mapped a failed UTF-8 decode to `""`, so `producer | apfel 'summarise this'` returned a confident answer about nothing at all - with exit status 0, so no caller could detect it - and the "piped input was empty" hint actively misled, because the input was not empty. Data loss under a success exit code is the one failure mode a UNIX tool must never have (#397).
- A JSON number outside `Double`'s range in a caller-supplied schema is now rejected with a 400 instead of being silently rewritten to `null`. `AnyCodable` ended with an unconditional `value = nil` fallback, so `{"maximum": 1e999}` became `{"maximum": null}` - the schema apfel applied was not the schema that was sent, the response could violate a constraint the caller believed was in force, and nothing in the request or response indicated the substitution. `RawJSON` backs `response_format.json_schema.schema` and `tools[].function.parameters`, so this reached both. An explicit `null` is still a legitimate value (#455).
- Benchmark cases no longer discard errors with `try?`. Three timed operations swallowed every failure, so an operation that threw on every iteration was still timed and still reported - as a fast, `validated: true` result. A benchmark that measures nothing looked like a benchmark that got faster, which would have hidden exactly the regression the case exists to catch. The root cause was `measure(iterations:)` accepting a non-throwing closure, forcing every call site to discard errors at the boundary; it now takes a throwing closure and rethrows (#436).
- The three #213 permit-leak regression tests now run in CI. `test_stream_permit_release.py` carried a whole-suite `pytest.mark.model`, so the per-PR job's `-m "not model"` filter excluded them, and the job did not name the file anyway - the guard against a remote unauthenticated permit-exhaustion DoS was running nowhere except a full local release. None of the three needs the model: every request fails validation and returns 400 before a `LanguageModelSession` is constructed. They are now marked `serial` (they assert `/health`'s global `active_requests` counter, so they cannot share servers with parallel workers) and run as their own step (#434).
- `/v1/responses` honours the `truncation` field instead of accepting it, silently truncating anyway, and echoing `"disabled"` back regardless. `ResponsesRequest` never decoded the field, the handler hardcoded the newest-first strategy, and the encoder hardcoded the string `"disabled"` into every response - so a caller who explicitly opted out of truncation got silently truncated data and a 200 claiming truncation was off, with no way to detect the loss. `"disabled"` now maps to the strict context strategy and returns 400 on oversized input (matching Chat Completions' `x_context_strategy: strict`, which the two surfaces previously disagreed on), `"auto"` and absent keep newest-first trimming, unknown values are a 400 naming `truncation` in `param`, and the envelope echoes what was actually applied (#391).
- `response_format: json_schema` against a server started with `--mcp` now returns a 400 naming the conflict, instead of being silently ignored while the model answered in free text. `handleChatCompletion` built the `GenerationSchema` up front, but the MCP auto-execute branch returned before the schema-guided generation branch was ever reached. Structured output is documented as a guarantee (#167), so any client that parses the result broke the moment an operator added `--mcp` to the server - with no error, no warning, and nothing visible in the request/response pair (#392).
- Every `system` message after the first is no longer silently discarded. `ContextManager.makeSession` strips all system messages out of the conversation and `buildInstructions` copied only the first one back, so a caller stacking a base system prompt and a task-specific one - which SDKs and agent frameworks routinely do - got a 200 and an answer that ignored instructions they believed were in force, with no warning and no token accounting. All system messages are now joined into the instructions block in order. Also affects Responses `developer` messages and CLI `--messages` combined with `-s` (#390).
- The server sets a 30-second HTTP idle timeout, so a stalled request body can no longer hold a concurrency permit forever. The route handler takes the permit before the body is read and the Hummingbird `Application` was built with no server channel configuration, leaving `HTTP1Channel.Configuration.idleTimeout` at `nil` - no idle, read, or connection timeout anywhere in the stack. `--max-concurrent` connections carrying ~150 bytes each took the server out of service for as long as they were held, and this needed no attacker: a client that died or lost its network mid-upload leaked a permit until the OS reaped the half-open connection. Long generations and streaming are unaffected (#463).
- MCP tool arguments and full tool results are no longer written to the server's stderr without `--debug`. `RequestLog.request_body` and `response_body` are deliberately debug-gated and truncated, but the `events` array carried the same class of data with neither protection, so anything an MCP tool returned - file contents, database rows, API responses, credentials the tool was given - landed in the log on a default `apfel --serve --mcp ...`. Under `brew services` that stderr is a durable, world-readable file (`var/log/apfel.log`, mode 0644). Without `--debug` the event now records only the tool name, ok/error status and result length; with `--debug` arguments and results appear, truncated to 512 characters (#464).
- `--allowed-origins '*'` now fires the same red startup warning as `--no-origin-check`, and the banner reads `disabled (all origins allowed)` instead of the actively misleading `localhost only (..., *)`. The wildcard short-circuits `OriginValidator.isAllowed` to `true` for every origin and forces `Access-Control-Allow-Origin: *`, reaching the identical posture to `--no-origin-check` by a route the #232 warning did not cover. Both the banner and the warning now key off a single `ServerSecurity.originValidationConstrains` predicate (#465).
- A deeply nested JSON value in a caller-supplied schema no longer aborts the server process. `AnyCodable` recursed once per nesting level with no cap; Foundation's own JSON scanner only rejects at ~512 levels, far deeper than the stack of the cooperative-pool thread request bodies are decoded on, so a ~1.3 KB unauthenticated POST to `tools[].function.parameters`, `response_format.json_schema.schema` or `text.format.schema` exhausted the stack and killed the process with SIGBUS, taking every in-flight request with it. Because the crash happened during body decoding, before the handler ran, `--token` did not protect against it. Nesting is now capped at 64 levels and an over-nested body is rejected with a 400 (#462).
- Streaming to a closed stdout pipe (`apfel --stream ... | head -1`) no longer aborts the process with an uncatchable `NSFileHandleOperationException` and a stack trace on the user's terminal. apfel ignores SIGPIPE process-wide (#215), so a vanished reader surfaces as EPIPE, and the legacy non-throwing `FileHandle.write(_:)` converts that into an Objective-C exception Swift cannot catch. Writes now go through `ApfelCore.writeTolerantly`: stdout exits quietly with status 141 (128 + SIGPIPE) the way a UNIX filter does, while a lost diagnostic on stderr is dropped without changing the exit status. The same latent abort in `printStderr`, `printError` and the retry banner is fixed in the same change (#389).
- Scalar tool-call `arguments` (a number or a bool, e.g. `"arguments": 7`) no longer abort the process. `JSONSerialization.data(withJSONObject:)` raises an Objective-C `NSInvalidArgumentException` on a non-container top-level value, which `try?` cannot catch, so any client able to steer the model into emitting that shape could kill the server and every in-flight request with it. The write now uses `.fragmentsAllowed`, excludes `NSNull`, and routes the result through `ensureJSONArguments`, so a bare scalar is wrapped exactly as a bare string already was. Object and string arguments are unchanged (#388).
- CI installs Python test dependencies into a venv instead of `pip3 install --break-system-packages` into the runner's brew-managed system prefix. brew's `typing_extensions` ships no `RECORD` file, so pip could not uninstall it to satisfy a transitive dependency and aborted the job - non-deterministically, on roughly a third of runs, regardless of the diff under test. Every red check in the PR queue had become meaningless as a result. Guarded by `Tests/integration/test_ci_python_env.py` (#477).

## [1.9.1] - 2026-08-05

### Changed

- Bumped `github.com/hummingbird-project/hummingbird` from 2.25.1 to 2.26.0 (#382, Dependabot).

## [1.9.0] - 2026-08-02

### Added

- `ApfelCore.EventStreamResponseHeaders`: new public policy value describing the SSE response headers (`Content-Type: text/event-stream`, `Cache-Control: no-cache`, `Connection: keep-alive`) as ordered (name, value) pairs - the single source of truth for every streaming endpoint, locked down by a unit test.

### Changed

- Single-sourced HTTP response construction across the OpenAI-compatible handlers (internal, behavior-preserving): the five hand-rolled SSE header blocks in `Handlers.swift`/`ResponsesHandlers.swift` now build from `EventStreamResponseHeaders` via a shared `eventStreamHeaders()` helper, and the five hand-rolled JSON success responses plus `openAIError` now route through the existing `jsonResponse(_:status:)` helper. No change to payloads, status codes, header names/values, or CORS.

## [1.8.4] - 2026-07-22

### Fixed

- `/health` and `/v1/models` no longer report `context_window: 0` on macOS 27 cold start (#192). On macOS 27 the SDK's `model.contextSize` returns 0 during initialization (observed for 80+ seconds); the server previously cached this at startup and locked in 0 for the process lifetime. `TokenCounter.contextSize` now uses a high-water mark that never regresses to 0 once a positive value is observed, with a floor of 4096 (the known minimum for any Apple Intelligence model). Both `/health` and `/v1/models` read per-request instead of using a startup cache. This also fixes the generation deadlock where `inputBudget` returned -512, rejecting all requests before the model could warm up.

### Changed

- Documentation now describes the on-device context window as **dynamic** rather than a fixed 4096 (#192). The FoundationModels on-device window doubled from 4096 tokens on macOS 26 to 8192 on macOS 27 (confirmed on real hardware); apfel already reads the live size at runtime via `SystemLanguageModel.contextSize`, so `apfel --model-info` prints the true value on any OS. Swept the hardcoded "4096" references across `README.md`, `docs/` (incl. `docs/coreai-impact.md`, now recording the confirmed 8192 finding), the `demo/README.md` embed, and the CLAUDE.md honesty principle; measured macOS-26 walkthroughs and dated design artifacts keep their literals with a clarifying note.
- Integration tests run in two marker-partitioned phases (#374): the model-free, parallel-safe partition first (`-m "not model and not serial"`, parallelized with pytest-xdist one-worker-per-file when installed), then the serial on-device-model phase (`-m "model or serial"`). Every test still runs exactly once and `APFEL_REQUIRE_FULL=1` still forbids skips; cheap doc-drift gates now fail in seconds instead of after ~10 minutes of model tests. `make preflight` is light by default (build + unit + model-free phase, ~1.5 min warm; `FULL=1` restores the full qualification) because `make release` runs the complete suite against the stamped release binary anyway - one full model pass per release instead of two. Marker hygiene enforced by the new `test_marker_discipline.py` source-scan suite (runs on CI): whole-suite `pytestmark` declarations for the generation-driven files (incl. the previously unmarked `test_chat.py`), a single shared `require_model()` in `conftest.py`, and a new `serial` marker for suites that mutate machine-global state (`test_brew_service.py`). Benchmark medians default to 3 runs (`APFEL_BENCH_RUNS=5` to restore the #264-era count).

## [1.8.3] - 2026-07-09

### Added

- `--code`: print only the code. Crops the response to the content of its first fenced code block (fence markers and surrounding prose removed); when the model returns no fence at all, the whole response passes through as the code, and a response that is exactly one inline code span is unwrapped. A steering directive is appended to the system prompt (composes with `-s`); extraction is deterministic regardless of model compliance. `apfel --code "python calculator" > calc.py` and `apfel --code "battery one-liner" | pbcopy` now work without a hand-rolled fence stripper. Composes with `-f`, `--messages`, piped stdin, and `-o json` (envelope gains an advisory `language` key); rejects `--stream`, `--chat`, and `--schema` with a usage error. New exit code 7: the model returned an empty response. Empirically validated against a 20-prompt battery across bash, git, awk, sed, curl, ffmpeg, python, swift, node, sql, jq, and German-language asks (#373).

## [1.8.2] - 2026-07-09

### Fixed

- `-f file` (and a positional prompt or piped content) is now honored in `--chat` instead of being silently dropped. The extracted content is folded into the session instructions so the model already has it in context on the first turn, and chat prints a one-line `context:` notice on startup. Previously `apfel -f code.swift --chat` read/OCR'd the file at parse time and then threw it away (#370).

### Changed

- Modes that neither read a one-shot prompt nor run per-request generation - `--serve`, `--benchmark`, `--model-info`, `--update` - now reject a positional prompt, `-f/--file` content, `-s/--system`, or any generation/context tuning flag (`--temperature`, `--top-p`, `--max-tokens`, `--seed`, `--context-strategy`, `--context-max-turns`, `--context-output-reserve`) with a usage error (exit 2) instead of parsing and silently ignoring it. `--context-status` is likewise rejected outside `--chat`. `--serve` still consumes `--permissive`, `--retry*`, `--mcp`, and the server flags. Found by an audit of the same silent-drop class as #370.

## [1.8.1] - 2026-07-09

### Fixed

- A model-emitted tool call whose arguments are a quoted string with unescaped inner quotes (e.g. `"arguments": "{"value1": 1234, "value2": 5678}"`) is no longer dropped when the argument object is actually recoverable. `salvageUnparseableToolCall` now runs a string-aware balanced-brace scan (`extractFirstBalancedObject`) over the raw arguments text and, when it finds a single balanced `{ ... }` that parses as valid JSON, substitutes it so the tool call executes; when no unambiguous object is extractable the raw text is kept so validation still fails loud, preserving #241's "never guess" principle. Follow-up to #358 (#367).

### Changed

- CI now blocks any pull request that changes production source (`Sources/**`, excluding the generated `BuildInfo.swift`) without a `CHANGELOG.md [Unreleased]` entry, via the `changelog-gate` job and `scripts/check-changelog.sh`. This moves the empty-`[Unreleased]` enforcement from release time (`stamp-changelog.sh`, #263) to merge time, so a code fix can no longer merge changelog-less and stall the next release - the root cause of the v1.8.1 delay (#369).

## [1.8.0] - 2026-07-03

### Changed

- The CLI now prewarms the on-device model concurrently with input I/O (`LanguageModelSession.prewarm`, the mechanism the server has used since #169): single/stream invocations overlap the model cold-start with the piped-stdin read, and `--chat` warms while the user types the first message. No flags, no output changes - pure latency. `--serve` (own prewarm), `--count-tokens` (never calls the model), and `--benchmark` (would skew cold-start measurements) are excluded (#364).

### Added

- `POST /v1/responses`: the OpenAI Responses API, served as a translation layer over the same on-device pipeline as chat completions. Supported: string and message-list `input` (incl. `input_text` parts and the `developer` role), `instructions`, `temperature`/`top_p`/`max_output_tokens`/`metadata` echo, `text.format` `json_object` and `json_schema` (guided generation), non-streaming function tools returned as `function_call` output items, and streaming with the canonical named-event sequence (`response.created` through `response.completed`, `sequence_number` on every event) - verified end-to-end against the official `openai` Python SDK's `client.responses.create()`, streaming and non-streaming. Honest 501s, never silent downgrades, for what a stateless on-device server cannot do: `previous_response_id`, `store: true`, `background`, `reasoning`, `include`, hosted tools, `function_call_output` items, and tools/json_schema combined with `stream: true`. Every response reports `"store": false` (#365).
- `--messages <file|->`: one-shot multi-turn on the UNIX tool surface. Pass an OpenAI-style conversation (a bare JSON message array or an object with a `messages` key, from a file or piped stdin via `-`) and apfel prints the next assistant message - multi-turn agents in pure shell with `jq`, no server process, no TUI. Reuses the server's transcript building (`ContextManager.makeSession`) so CLI and server multi-turn semantics cannot drift, including the last-message-must-be-user-or-tool rule and context-strategy trimming. Composes with `--stream` and `--schema`; positional prompts, `-f`, and `--chat` combinations are usage errors (exit 2) (#363).
- `--schema <file>`: guaranteed structured output on the UNIX tool surface. The single-shot CLI now accepts a JSON Schema file and constrains generation with FoundationModels guided generation (the same `DynamicGenerationSchema` path the server's `response_format: json_schema` uses since #167), so stdout is always one schema-valid JSON object - no fence stripping, no invalid-JSON retries, jq-ready. Malformed or unsupported schemas fail at argument-parse time with exit 2; `--chat`, `--stream`, `--count-tokens`, and MCP combinations are rejected as usage errors; `-o json` wraps the object as a string in the standard envelope (#361).

## [1.7.2] - 2026-07-02

### Fixed

- A model-emitted tool call whose JSON is unparseable (e.g. a literal `<escaped_json_string>` placeholder with unescaped nested quotes, live-reproduced on the macOS 26.5.2 model at seed 7) no longer leaks the raw `{"tool_calls": ...}` protocol text to the client as `message.content`. `detectToolCall` now salvages the function name from such an attempt and keeps the raw (still invalid) arguments, so the existing invalid-arguments recovery (#241) feeds a tool error back to the model instead. `stripToolCallJSON` moved into ApfelCore (`ToolCallHandler`) with unit coverage, including the strip-to-end fallback for never-balancing garbage (#358).
- The bundled MCP calculator no longer string-concatenates non-numeric arguments: `add({"a":"999","b":"1"})` returned `9991` as a successful tool result (published verbatim in docs/EXAMPLES.md) and `add({"a":"abc","b":"1"})` returned `"abc1"`. Operands are now coerced to numbers and non-numeric input returns an `isError` tool result. Covered by a new model-free direct JSON-RPC suite wired into CI (#322).
- `--benchmark`'s `token_counter_available` field now reports tokenizer availability instead of model generation availability. On macOS 26.0-26.3 with Apple Intelligence enabled it said `true` while every count in the report was chars/4 - the pre-#315 misclassification surviving on this surface. This also gives `isTokenCountingAvailable` its one real caller again (dead code since #315 rewired the CLI) (#325, #328).
- `--count-tokens --mcp` on macOS older than 26.4 no longer counts MCP tool schemas as 0. The skip-session gate keyed on "any fallback" but only a genuinely unavailable model makes session construction unsafe; under `osTooOld` entries are now built normally and counted via the chars/4 fallback, which prices tool definitions - so `--strict` can no longer false-pass while the real request overflows (#326).
- `--count-tokens` can no longer report `"approximate": false` for numbers that were actually chars/4. If `tokenCount(for:)` throws at runtime, or availability flips after the pre-flight check, the counter records the fallback and the report folds it in, with a distinct stderr warning naming the runtime failure (#327).
- `/health`'s `supported_languages` no longer contains duplicates. The SDK reports locale variants (`en_US`, `en_GB`, `en_AU`...) whose language codes all collapse to the same bare code; the list is now deduplicated preserving SDK order (was: `en` x3, `es` x3, `zh` x3, `fr` x2, `pt` x2 in 23 entries) (#329).
- The `contextOverflow` client-facing message no longer hardcodes "4096-token": the window size is dynamic everywhere else (`TokenCounter.contextSize`) and the pinned number would become a lie the day the OS reports a different window (#330).
- docs/EXAMPLES.md's Table of Contents now includes section 14 (File Extraction): the generator script's hardcoded TOC had drifted from the sections it emits, so every regeneration reproduced a TOC contradicting the body. A model-free CI test now asserts TOC-vs-body consistency (#331).
- The release workflow re-stamps the docs/EXAMPLES.md header with the version being released. The doc is regenerated from the installed binary before the bump, so its stamp was permanently one version behind the tag shipping it (#332).
- Documentation truthfulness sweep: CLAUDE.md's stale "53 prompts" claim dropped (the suite runs 60), the README keeps exactly one Swift-library link per the structure rule, the man page and docs/cli-reference.md now document the `--count-tokens` chars/4 fallback and the JSON `approximate` field, stale "as tested" labels across docs/tool-calling-guide.md, docs/PERMISSIVE.md, and all ten docs/guides footers were refreshed with honest provenance, and STABILITY.md now defines the patch-release policy for fix-supporting public API (the v1.7.1 `TokenCountFallback` precedent) (#333, #334, #335, #336, #338).
- Test hardening against the macOS 26.5.2 model's aggressive in-band guardrail refusals: a shared conftest helper (broadened refusal matcher + seed rotation) now protects every seed-pinned content assertion across the MCP and OpenAI-client suites - one fixture was already receiving refusal text at its pinned seed and passing by luck. The two MCP-timeout tests now follow the `require_model()` marker discipline, and the multibyte-backspace guarantee is proven end-to-end against the persisted line-editor buffer via `APFEL_HISTFILE` (#323, #324, #337, #339).

## [1.7.1] - 2026-07-02

### Fixed

- The `--count-tokens` chars/4 fallback warning now names the actual reason instead of always blaming Apple Intelligence. On a Mac running macOS older than 26.4 the `tokenCount(for:)` API does not exist at runtime even though generation works fine, so the old message ("Apple Intelligence unavailable") was false and misleading - it made real doc output look like a broken machine. The reason decision is a pure, unit-tested `TokenCountFallback` in ApfelCore: `osTooOld` (names the required 26.4 and the actual OS version) wins over `modelUnavailable`. Covered by unit tests and a model-free cli_e2e test that asserts the warning against the host OS version (#315).

## [1.7.0] - 2026-07-02

### Added

- On-device file extraction for `-f`/`--file` (and piped files) via the public [lesbar](https://github.com/Arthur-Ficial/lesbar) package: `apfel -f report.pdf "summarize"` now reads PDFs (PDFKit text, Vision OCR fallback for scans) and images (Vision OCR text plus a short scene description) entirely on device, no network. Many image formats are supported (PNG, JPEG, HEIC, TIFF, GIF, BMP, WebP and more) alongside plain text and PDF. Piped files (`cat report.pdf | apfel "summarize"`) route through the same extractor with format sniffing. Documented in [docs/file-extraction.md](docs/file-extraction.md) (#211).
- Shell completions via a new `apfel completions <shell>` subcommand (`bash`, `zsh`, `fish`) that prints a completion script to stdout, plus the three generated scripts committed under `completions/` for packagers. The completion flag table is derived from the parser's own `CLIArguments.knownFlags` (single source of truth, unit-enforced to match exactly), so a new flag cannot ship without its completion. Completions cover every flag, the five `--context-strategy` values, `plain`/`json` for `-o`, file completion for `-f`/`--file`/`--mcp`/`--system-file`, and the `completions` subcommand's own shell names. The Homebrew tap formula installs them to the standard per-shell directories, and the release tarball now ships `completions/`. Covered by generator unit tests (name-set equality, per-shell markers, strategy/file coverage) and cli_e2e tests including a committed-file-vs-binary drift guard (#259).
- Opt-in persistent `--chat` history via the `APFEL_HISTFILE` environment variable. Off by default (the honest, secure default): when unset, chat line-editing history stays in memory only and nothing is written to disk. When set to a path, prior history is loaded at startup (up-arrow reaches earlier sessions) and the file is rewritten on exit, bounded to the most recent 500 entries and chmod 0600 (it contains your prompts). A leading `~` is expanded. macOS libedit exposes `read_history`/`write_history`/`history_truncate_file` but not GNU readline's `append_history`, so the merged in-memory list is written and then truncated to stay bounded. The opt-in path decision is a pure, unit-tested `ChatHistory.filePath(env:)` in ApfelCLI; persistence is verified end-to-end via a PTY test (#259).

### Changed

- Release tarballs now ship a Developer ID signed, notarized `apfel` binary and a checksum asset. The binary is signed with the "Developer ID Application: Franz Enzenhofer (7D2YX5DQ6M)" identity under a hardened runtime and the submission is notarized by Apple, so downloads outside Homebrew are no longer Gatekeeper-quarantined. It is intentionally not stapled - a bare CLI binary in a tarball cannot carry a stapled ticket, so Gatekeeper verifies notarization online. Each release also publishes `apfel-<version>-arm64-macos.tar.gz.sha256` as a second asset; `scripts/post-release-verify.sh` cross-checks the tarball digest against it and the Homebrew tap formula and confirms the TeamIdentifier. `make release` hard-fails if signing or notarization fails; local `make build`/`make package-release-asset` on a machine without the identity still produce an ad-hoc binary (#226).
- JSON output now ends with a single trailing newline. `apfel -o json ...`, `apfel --count-tokens -o json ...`, and `apfel --benchmark -o json` previously printed the final JSON object with no terminating newline (last byte `}`), which made `while read` loops and `wc -l` awkward. This reverses the earlier GH-9 no-trailing-newline behavior; JSONL chat lines already ended with a newline and are unchanged (no double newline). Covered by a model-free cli_e2e test on `--count-tokens -o json` and an updated single-prompt JSON test (#259).
- STABILITY.md now documents enum evolution for the ApfelCore library: public enums are non-frozen and may gain new cases in minor releases (always switch with a `default` branch); removals and signature changes remain major. The CI API-breakage gate enforces exactly this split instead of failing on every added case.
- The tool-schema conversion cache (`SchemaConversionCache`) is now a bounded LRU: when full it evicts only the single least-recently-used entry instead of wiping all 64. Previously the 65th distinct tool set flushed the entire cache, so two alternating clients each with more than 32 distinct tool sets caused pathological full-cache churn. Backed by a new pure `LRUCache` in ApfelCore with unit coverage of eviction and the hot-entry-survives property (#247).

### Fixed

- A chat-completions request with a negative `seed` no longer crashes the entire server process. `seed: -1` trapped the `UInt64` conversion in the request handler - a remote, unauthenticated denial of service on the default loopback bind (one malformed curl killed `apfel --serve`). The validator now rejects negative seeds with HTTP 400 before the conversion is reached (#212).
- Documentation test-count and release-step claims are back in sync with reality. `CLAUDE.md` (Current Status, Build & Test, the CI section, and the release-step list) and `docs/release.md` had drifted: they cited 687 unit / 301 integration (now 890 unit / 393 integration), an arithmetically impossible CI subtotal, and release steps that omitted the CHANGELOG stamp and the whole nixpkgs bump step. Counts were recomputed from `swift run apfel-tests` and a full `make test`, the CI numbers were derived from `ci.yml` plus `-m "not model"` collect counts (890 unit + 127 model-free integration), and the release-step lists now describe `publish-release.sh` faithfully (CHANGELOG stamp, signing, notarization, sha256 sidecar, nixpkgs bump) (#270).
- The `--help` ENVIRONMENT section now lists `APFEL_MCP_TOKEN` (the bearer token for remote MCP servers) and describes `APFEL_MCP` as comma-separated with colon accepted for local paths, matching the parser (commas are canonical because a colon would split remote URLs like `https://host:8080`) and the man page. Previously the token was only mentioned in the `--mcp-token` flag description and `--help` called `APFEL_MCP` colon-separated, contradicting both the parser and the man page. A new section-scoped man-page test asserts the ENVIRONMENT lists in `--help` and the man page contain the same variables (#257).
- The relative link to the CLI reference in `docs/tool-calling-guide.md` no longer 404s on GitHub. The target was written as `docs/cli-reference.md`, but since the file already lives in `docs/`, it resolved to `docs/docs/cli-reference.md`; it now points at `cli-reference.md`. A scripted sweep of the whole `docs/` tree confirmed this was the only self-referencing `docs/` link (#267).
- `apfel --update` no longer hardcodes `/opt/homebrew/bin/{brew,apfel}`, which broke on non-default Homebrew prefixes (Intel `/usr/local`, a custom `~/homebrew`, etc.): `detectInstallMethod` correctly returned `.homebrew`, but the update shelled out to a nonexistent `/opt/homebrew/bin/brew` ("Could not check for updates.") and the post-upgrade version echo ran the wrong/absent binary (printing "Updated to " with an empty version). The brew prefix is now derived from the resolved binary path (the component before `/Cellar/` or `/opt/apfel/`) via a pure `homebrewPrefix(fromBinaryPath:)` in ApfelCLI with unit coverage, with a `PATH` lookup of `brew`/`apfel` as fallback; the post-upgrade echo uses the same derived prefix (#260).
- Chat line editing of non-ASCII input is now character-wise instead of byte-wise. apfel never called `setlocale`, so it ran in the `"C"` locale regardless of `LANG=...UTF-8`, and libedit's multibyte handling (`mbrtowc`/`ct_encode`) keys off `LC_CTYPE` - editing a line with `ü`/`é`/emoji (backspace, arrow-left, Ctrl-W) operated on single bytes, so one backspace over `é` left a dangling `0xC3` byte and misdrew the line. `setlocale(LC_CTYPE, "")` now runs once at startup in main.swift before any `ChatLineEditor` is constructed. Verified via a PTY: one backspace erases the whole 2-byte character (#256).
- Ctrl-C at the interactive chat prompt now restores the terminal before exiting. The SIGINT handler `_exit(130)`s straight out of libedit, so its `rl_deprep_terminal`/atexit cleanup never runs and the tty was left in raw/no-echo mode - fine under zsh (which repairs its own tty) but broken for `sh`, script wrappers, and expect-style harnesses. The handler now captures the cooked termios before libedit switches to raw mode and restores it via `tcsetattr` (async-signal-safe) inside the handler. Exit code 130 (interrupted) is now documented in the man page EXIT STATUS and `--help` EXIT CODES. Verified via a PTY: ICANON/ECHO restored and exit 130 (#251).
- A context-rotation failure during a `--chat` session now exits nonzero instead of 0. Previously, if `truncateTranscript` threw (e.g. `--context-strategy strict` with history over budget throwing `contextOverflow`), the loop broke, "Goodbye." printed, and the process exited 0 - so a wrapper script saw success despite the session dying, while single-prompt mode mapped the same error to exit 4. The rotation failure is now captured and rethrown after the loop so main.swift's top-level handler maps it via `exitCode(for:)` (exit 4 for context overflow). A plain `throw` inside the turn body would have been swallowed by the per-turn model-error catch, so the error is threaded out explicitly (#252).
- Usage text on usage-error exits (exit 2) now goes to stderr instead of stdout, so a failed invocation no longer pollutes a downstream pipe with ~5 KB of help text. `printUsage(to:)` takes a destination: `--help`/`.help` keeps usage on stdout with exit 0, while the no-args-at-a-terminal error path writes to stderr. Color for the stderr variant is gated on stderr's TTY-ness (#250).
- ANSI color for stderr-destined output now keys off stderr's own TTY-ness instead of stdout's. Previously `styled()` gated colorization on `isatty(STDOUT_FILENO)` for every write, so `apfel --bogus-flag 2>err.log` in a terminal wrote raw escape codes into the log (and, conversely, `apfel ... | cat` with stderr on a TTY printed uncolored errors). A new `styledErr()` keys off `isatty(STDERR_FILENO)`, and all unconditional-stderr sites (error messages, debug logs, the tool log, the `--serve` startup banner, MCP/parse warnings) route through it. The gating decision is a pure `ColorPolicy.shouldColorize` in ApfelCLI with unit coverage (#249).
- An empty `NO_COLOR=` (empty string) no longer disables color. Per https://no-color.org and apfel's own man page, only a non-empty `NO_COLOR` value disables ANSI color; an empty value (e.g. from `env -i NO_COLOR=` or a CI template) is now treated as absence. The env check moved to a pure `ColorPolicy.noColorFromEnv` in ApfelCLI with unit coverage (#258).
- The no-args pipe path (`echo "prompt" | apfel`) now honors every `APFEL_*` environment variable and applies the model-availability gate. Previously a fast path ran before `CLIArguments.parse()` was ever called, so `APFEL_SYSTEM_PROMPT`, `APFEL_TEMPERATURE`, `APFEL_MAX_TOKENS`, `APFEL_MCP`, `APFEL_DEBUG`, and the `APFEL_CONTEXT_*` vars were silently dropped and an unavailable model surfaced as a classified runtime error instead of the documented exit 5. The fast path is gone; the bare pipe flows through the normal parse/dispatch path, still streaming by default to preserve its output behavior. The only remaining no-args special case is "no args and stdin is a TTY -> usage + exit 2" (#222).
- Flag-like tokens placed after the prompt (`apfel summarize this --output json`) now emit a stderr warning explaining that they are treated as prompt text and pointing at flag placement / `--`. Behavior is unchanged (still non-breaking: the whole tail is the prompt verbatim), but the previously-silent swallowing of a valid flag into the prompt is now surfaced. Detection uses the parser's own `knownFlags` table (single source of truth, no second hardcoded list) so only real flag spellings trigger it; a genuinely textual dash token like `-2` does not (#255).
- Invalid `APFEL_*` environment values now print a stderr warning instead of being silently dropped to the default while the equivalent flag hard-errors. `APFEL_PORT=99999` (out of range), `APFEL_TEMPERATURE=abc` (non-numeric/negative), `APFEL_CONTEXT_STRATEGY=newest_first` (typo), `APFEL_MAX_TOKENS`, `APFEL_MCP_TIMEOUT`, `APFEL_CONTEXT_MAX_TURNS`, and `APFEL_CONTEXT_OUTPUT_RESERVE` each emit a line like `apfel: ignoring APFEL_PORT=99999 (not in 1-65535)`. Warnings are collected on the parsed struct by the pure `parse()` (unit-testable) and printed by the executable unless `--quiet`. A set-but-empty var is still treated as absence, not a misconfiguration (#254).
- `apfel --retry N` no longer silently swallows a numeric first prompt word. The optional `--retry` count is genuinely ambiguous with a numeric prompt, so the next token is now consumed as the count only when it is a positive integer *and* at least one more token follows it: `apfel --retry 7` keeps "7" as the prompt with the default count, while `apfel --retry 3 "prompt"` still consumes 3 as the count (backward compatible). A new `--retry=N` spelling sets the count unambiguously. The ambiguity is documented in `--help` and the man page (#253).
- `apfel demos --help` / `apfel demos -h` now prints usage and exits 0 instead of immediately writing the nine bundled demo files into the current directory. The `demos` subcommand branch previously returned as soon as it saw the `demos` token, so every flag after it (`-h`, `-q`, `-o json`, unknown flags) was silently discarded. It now scans the tokens after `demos`: `-h`/`--help` shows help, the first non-dash token is the target directory, and any other dash token is a hard `unknown option` error (exit 2) instead of being ignored (#248).
- The server now validates the `Host` header as a DNS-rebinding defense when origin checking is enabled and the bind host is loopback. Same-origin GET requests carry no Origin header, so origin checking alone could not stop a rebound attacker domain (`attacker.com` re-resolved to `127.0.0.1`) from reading `/health` and `/v1/models`. Requests whose Host is not a loopback name (`localhost`/`127.0.0.1`/`[::1]`, with or without a port) or the configured bind host are now rejected with 403. Legitimate localhost clients (which send Host with the port) and health checks are unaffected; a deliberately network-exposed bind (`0.0.0.0`) is exempt since its Host values cannot be enumerated. The host-allowlist logic is a new pure `ServerSecurity.isAllowedHostHeader` in ApfelCore with unit coverage (#230).
- Local (stdio) MCP subprocesses now run with a scrubbed environment instead of inheriting apfel's entire environment. Previously `MCPConnection` spawned the child without setting `Process.environment`, so a third-party `--mcp ./tool.py` script inherited `APFEL_TOKEN`, `APFEL_MCP_TOKEN`, and any cloud/API keys in the shell. The child now gets an explicit allowlist (PATH/HOME/TMPDIR/LANG, plus `LC_*`, `PYTHON*`, and `VIRTUAL_ENV` for python3/FastMCP/venv servers); every `APFEL_*` var and any var whose name contains TOKEN/KEY/SECRET is excluded. The allowlist logic is a new pure `ServerSecurity.scrubbedMCPEnvironment` in ApfelCore with unit coverage; documented in docs/server-security.md (#229).
- Binding the server to a non-loopback address (`--host 0.0.0.0`, `APFEL_HOST=0.0.0.0`, or any LAN address) with no token now prints a loud red startup warning as prominent as the footgun warning, pointing at `--token`/`--token-auto` and docs/server-security.md. Previously it started silently with zero authentication - every host on the network could hit `/v1/chat/completions` with no credentials. The server still binds (no breaking behavior change); it just warns loudly. The host-classification and warning-gate logic is a new pure `ServerSecurity` in ApfelCore with unit coverage (#228).
- The prominent multi-line red startup warning now fires whenever origin validation is disabled, not only when CORS is also enabled. Previously `--no-origin-check` alone (CORS off) turned off origin validation but showed only the muted `origin: disabled (all origins allowed)` status line; the loud "Any website can access this server and read responses!" warning was gated behind `--footgun` (no origin check AND CORS). The warning headline now distinguishes footgun mode from plain origin-check-disabled (#232).
- The server bearer token is now compared in constant time. Previously `OriginValidator.isValidToken` used Swift `String ==`, which short-circuits on the first differing byte, so comparison time correlated with the shared prefix length - a timing side channel on the token. Comparison now XOR-accumulates over the UTF-8 bytes with the length difference folded into the accumulator (no early return on length mismatch), via a new pure `OriginValidator.constantTimeEquals` in ApfelCore with unit coverage (#231).
- The server-side MCP auto-execute path now runs the same bounded re-detection loop as the CLI path (`maxReprompts = 3`) plus `stripToolCallJSON` on cap exhaustion, instead of executing exactly one round and returning the follow-up content verbatim. If the model answered the tool-result follow-up with another `{"tool_calls": ...}` (common in tool chains), the HTTP client previously received raw tool-call JSON as `message.content` with `finish_reason: "stop"`. Chained tool calls are now executed and re-prompted, and any trailing tool-call JSON is stripped so it never leaks. The per-result truncation was extracted to a shared helper reused across rounds (#240).
- Large MCP tool results are now token-budget-truncated (head+tail, with an explicit `[tool output truncated: N of M tokens shown]` marker) before the follow-up prompt. A result bigger than the 4096-token window previously killed the CLI request with "Input exceeds the 4096-token context window" after the tool already ran, and in `--serve` mode the context trimmer dropped the oversized tool message whole while still instructing the model to "answer based on the tool result above" - a confident hallucination. The budget is the input window (context size minus a 512-token output reserve) minus the prompt overhead. The truncation math lives in a new pure `ToolOutputTruncator` in ApfelCore with unit coverage; token counting is wired at both the CLI and server call sites, and the server path keeps the tool message present (truncated) instead of dropping it (#221).
- An MCP tool result with `isError: true` (e.g. `divide(1, 0)` returning "division by zero") is now fed back to the model as an error result so it can see the failure and recover, instead of aborting the request with HTTP 500 (`--serve`) or a runtime error (CLI). Per the MCP spec, execution errors "should be reported inside the result object ... so the LLM can see it and act". `callTool`/`execute` now return the `ToolCallResult` (text + isError) instead of throwing on isError; `detectAndExecuteMCPTools` records it like the existing `toolNotFound`/`invalidArguments` branches. Only transport/protocol failures (timeout, dead pipe, JSON-RPC error) still surface as 500 (#220).
- Tool-name collisions across multiple `--mcp` servers no longer silently shadow earlier servers. When two servers expose a tool with the same name, apfel now prints a loud stderr warning naming the tool and both servers and keeps the first registration (first registration wins - predictable routing, no rename surprises); the shadowed duplicate is dropped from `allTools()` instead of being injected into the 4096-token prompt a second time. Previously the last-registered server won with no warning and both identical schemas were sent to the model. The dedup/collision logic is a new pure `MCPToolRegistry` in ApfelCore with unit coverage (#239).
- A model-emitted tool call that omits (or blanks) the `"id"` field is no longer dropped and leaked to the user as raw `{"tool_calls":...}` JSON. The parser now synthesizes a `call_<8 hex chars>` id when one is missing or empty, consistent with the lenient parsing that already tolerates unclosed brackets, preambles, and string-vs-object `function` shapes. The on-device 3B model routinely deviates from the exact prompt format, and omitting the id was the one deviation that still hard-failed (no tool executed, protocol JSON printed verbatim) (#244).
- Concurrent tool calls on one local MCP connection in `--serve` mode no longer race on the child's stdio: the full send+receive exchange (and standalone notification writes) is now serialized per connection with a dedicated lock. Previously two simultaneous requests could interleave stdin writes (corrupting arguments larger than PIPE_BUF) and consume each other's stdout lines, delivering swapped or dropped tool results (#218).
- MCP JSON-RPC responses are now correlated by `id`: the stdio reader loops under one shared deadline until the response matching the request id arrives, skipping server notifications (e.g. the `notifications/message` log lines FastMCP's `ctx.info()` emits), skipping responses to other ids, and answering server `ping` requests. Previously the next stdout line - whatever it was - was parsed as the response, so a single server log line failed the call with "Missing content" and left the real response buffered, desyncing every subsequent call on the connection permanently (#217).
- MCP `tools/call` results with multiple text content blocks no longer lose everything after block 0 - all `type: "text"` blocks are now joined with newlines. Spec-legal results that previously failed the whole request with "Missing content" now parse: an empty `content` array is a valid empty result, a result whose content has no text blocks (e.g. an image block from a side-effect tool) falls back to serializing `structuredContent` (2025-06-18 spec, the `protocolVersion` apfel advertises) or an empty result. Only a response with neither `content` nor `structuredContent` is rejected (#242).
- Malformed model-emitted tool-call arguments (e.g. truncated JSON) are no longer silently replaced with `{}` before hitting the MCP server - a tool with all-optional parameters "succeeded" with defaults and produced a confidently wrong answer with no trace. The call sites now validate the arguments first and throw a typed `MCPError.invalidArguments`, which is fed back to the model as a retryable tool-error result in the tool log (#241).
- MCP servers are now shut down before the process exits, instead of via a fire-and-forget `defer { Task { await mcpManager?.shutdown() } }` that frequently never ran - async main returned and the process exited before the unstructured Task was scheduled, so children only died on stdin EOF (a server ignoring EOF was orphaned) and on explicit `exit()` paths after MCP init (no-prompt exit 2, `--count-tokens --strict` overflow exit 4, classified-error exits) the defer never ran at all. Shutdown is now an awaited call on every exit path and on normal completion: local children get `terminate()` + a bounded `waitUntilExit()` (SIGKILL escalation after a grace period) and remote connections get their session `DELETE` awaited (#246).
- A timed-out MCP connection is now deregistered instead of staying permanently registered but dead. Previously, when a tool call timed out, the connection was terminated but never removed from the routing tables, so the model kept being offered the dead tool via `allTools()` and every later call routed to the dead connection (a permanently broken tool with no recovery, and - before the sibling SIGPIPE fix - a process crash). apfel now removes the connection's tools from the routing map on timeout and reaps its child (SIGTERM, then SIGKILL after a bounded grace period, then a blocking wait so no zombie is left behind) (#216).
- A crashed MCP server no longer kills the whole apfel process. Previously, if an MCP server exited between calls, the next tool call wrote to a pipe whose read end was closed, raising SIGPIPE (fatal by default, exit 141) and, in `--serve` mode, taking down the entire HTTP server - a remote/third-party MCP server could therefore crash the local process. apfel now ignores SIGPIPE process-wide and guards the stdin write with a `process.isRunning` check plus the throwing `write(contentsOf:)` (the legacy non-throwing `FileHandle.write(_:)` raised an uncatchable ObjC exception on EPIPE), mapping the failure to a recoverable `MCPError.processError` so the tool call returns a structured `500` and the server stays up (#215).
- A `response_format: json_schema` property typed `{"type":"number"}` can now produce fractional values (e.g. `{"price": 9.99}`, `{"temperature": 0.7}`). The schema IR previously conflated JSON Schema `integer` and `number` into one case that mapped to `Int`, so fractional outputs were silently unreachable under schema-guided structured output. The IR now has distinct `.integer` (-> `Int`) and `.number` (-> `Double`) cases (#243).
- JSON Schema nodes using the common nullable-optional pattern - `anyOf`/`oneOf` `[X, {"type":"null"}]` (any order) or a two-element `"type":["string","null"]` array - now parse as `X` with optional semantics, instead of silently degrading to an empty (unconstrained) object schema. Every `Optional[...]` field in a Pydantic/zod-generated MCP tool schema emits this pattern, so previously the model was told such tools took `{}` and emitted argument-less calls. Any other union (`allOf`, multi-type unions, type arrays without exactly one `null`) now throws the parser's unsupported error, so tool conversion engages the existing text-injection fallback and a `response_format: json_schema` request gets an honest `400` instead of a `200` with unconstrained generation (#219).
- `stream: true` with client-supplied `tools` no longer leaks the raw tool-call JSON to the client as `delta.content`. While tools are in play the streaming path holds back content that is still a plausible tool-call prefix and flushes it as content only once it diverges, so plain text answers still stream token-by-token while tool calls are buffered. On detection the `tool_calls` delta is emitted in its own chunk (`finish_reason: null`) followed by a SEPARATE empty-delta chunk carrying `finish_reason: "tool_calls"` (OpenAI parity), instead of the previous single chunk that bundled both. The plausible-prefix decision lives in the new `StreamingToolCallGate` (ApfelCore) with unit coverage (#224).
- `stream: true` with `response_format: {"type": "json_object"}` now delivers valid JSON: the streaming path buffers the response and emits a single fence-stripped content delta (mirroring the structured-output stream), so the concatenated deltas parse directly. Previously the first delta was a ` ```json ` fence and the joined stream was invalid JSON even though the non-streaming path was already correct (#223).
- Streaming responses with `stream_options.include_usage: true` now send an explicit `"usage": null` on every non-final chunk (matching OpenAI), instead of omitting the key; the single final chunk still carries the real usage stats. Without the opt-in no `usage` key is emitted at all (#238).
- An invalid `tool_choice` (an unrecognized string like `"banana"` or an undecodable object) now returns `400 invalid_request_error` instead of being silently coerced to `auto`. `ToolChoice` decodes such values to a new `.invalid` case that the validator rejects (#238).
- An unknown `x_context_strategy` value (e.g. `sliding-window` typo'd as `sliding_window`) now returns `400 invalid_request_error` listing the valid values, instead of silently falling back to `newest-first` while the caller believes their strategy is active. The sibling `x_context_max_turns`/`x_context_output_reserve` params were already strictly validated (#237).
- The OpenAI error object now always includes `param` and `code` (explicit `null` when absent), so router/proxy front-ends that branch on `error.code` see the key. An unknown `model` now returns `404` with `code: "model_not_found"` and `param: "model"` (OpenAI parity) instead of `400` with the keys omitted (#236).
- `top_p` outside `[0, 1]` and `temperature` above `2` now return `400 invalid_request_error` instead of passing through to FoundationModels and surfacing as an opaque `500`. The existing `temperature < 0` check is unchanged; OpenAI caps `temperature` at 2 and requires `top_p` in `[0, 1]` (#235).
- A `/v1/chat/completions` request body over 1 MiB now returns `413` with an OpenAI error object, CORS headers, and a request-log entry, instead of a bare `413` with `Content-Length: 0` (no error object, unreadable by browser clients, unlogged). The over-limit `collect` error is caught inside the handler and returned as a normal response so the CORS middleware and request logger both run (#234).
- Empty or null `content` in the last (non-tool) user message of a `/v1/chat/completions` request now returns `400 invalid_request_error` ("The last message must have non-empty 'content'") instead of `500 server_error`. A missing prompt is a client-input problem, not a server fault (#233).
- Streaming requests that fail before the SSE body is built (validation failure, bad `json_schema`, context-build failure) no longer leak a concurrency permit and an `active_requests` count. Previously `--max-concurrent` (default 5) malformed `"stream": true` requests permanently exhausted server capacity - a remote unauthenticated DoS. Cleanup is now keyed on an explicit `ownsCleanup` trace flag set only by live SSE stream responses, instead of on the requested `stream` value (#213).
- A request that waits the full 30s for a concurrency permit no longer crashes the whole server with SIGABRT ("freed pointer was not the last allocation"); it now gets the intended 429. The semaphore timeout task no longer uses the clock-based `Task.sleep(for:)` (which aborted the task allocator on resume under the server executor) and is now stored on the actor and cancelled by `signal()` when a permit is handed over. `AsyncSemaphore` moved into `ApfelCore` for unit-test coverage (#214).

## [1.6.1] - 2026-06-23

### Added

- `apfel --count-tokens` - zero-inference token-budget preflight. Reports how many tokens a prompt would consume before calling the on-device model, broken down by prompt/system/file/MCP component against the context budget. Accepts the same inputs as prompt mode (stdin, `-f`, `-s`, `--system-file`, `--mcp`), supports `-o json` for a machine-readable breakdown, and `--strict` (exit 4 when over budget). Runs even when Apple Intelligence is unavailable via a chars/4 fallback (`approximate: true`) (#207).

### Fixed

- Tap formula no longer prints Homebrew 6's `depends_on :macos` with `depends_on macos:` runtime deprecation on every `brew` operation. The macOS version floor moved into an `on_macos` block (as Homebrew's deprecation message prescribes) while the bare top-level `depends_on :macos` - the only hard Linux block for the prebuilt-binary tap - is preserved (#206).
- `message_text_content` benchmark no longer flakes the release preflight. It is a single-pass correctness refactor with no reliably measurable speedup, so the performance test now validates its output rather than asserting a wall-clock speedup ratio it cannot stably deliver.

## [1.6.0] - 2026-06-14

### Added

- `apfel demos [dir]` writes the bundled demo scripts (cmd, explain, oneliner, wtd, naming, port, gitsum, mac-narrator) to a directory. The demos are embedded in the binary, so it behaves identically on homebrew-core, the tap, and source builds (#204).

### Changed

- CHANGELOG.md is now backfilled through every release and kept current automatically by the release workflow (#201).

### Fixed

- Tap formula keeps its macOS-only guard: silence the `Homebrew/OSDependsOn` style warning without dropping `depends_on :macos`, which is the only hard Linux block for the prebuilt-binary tap (#203).

## [1.5.5] - 2026-06-09

### Fixed

- Handle function-name string tool calls (#200).

## [1.5.4] - 2026-06-09

### Changed

- Zero-touch nixpkgs distribution via r-ryantm + merge bot.

## [1.5.3] - 2026-06-09

### Fixed

- Strict context strategy no longer duplicates the final prompt.
- Support the standard `--` end-of-options separator.
- Blank line in MCP reader leftover no longer stalls into a timeout.

## [1.5.2] - 2026-06-08

### Fixed

- Repair unclosed bracket in model tool call JSON (#187).

## [1.5.1] - 2026-06-01

### Removed

- Removed the `apfel tag` subcommand - feature creep, moved to sister tool [https://github.com/Arthur-Ficial/apfel-tag](https://github.com/Arthur-Ficial/apfel-tag).

## [1.5.0] - 2026-06-01

### Added

- `APFEL_DEBUG` env var enables debug logging (#164).

### Changed

- Bump hummingbird to 2.25.0 (#162).

## [1.4.0] - 2026-06-01

### Added

- Native `response_format` json_schema via DynamicGenerationSchema (#167).
- Honor `top_p` (nucleus sampling) and make `temperature:0` deterministic via `.greedy` (#168).
- Model prewarm at startup, `/health` reports "prewarmed" (#169).

### Fixed

- Bound summary tokens and verify assembled transcript fits budget (#175).
- Count pre-refusal streamed content in `completion_tokens` (#179).
- Print streamed output once across retries (#182).
- String-aware brace scan + bounded CLI re-detection (#178).
- Fallback token counter counts tool definitions and tool-call args (#176).
- Unknown `GenerationError` case classifies to `.unknown`, not a locale keyword guess (#181).
- `SchemaParser` throws on non-dictionary property schema instead of silently dropping it (#180).
- Env vars and `--retry` enforce the same validation as their flags (#177).
- `JSONFenceStripper.strip` returns trimmed content when no fence present (#183).

## [1.3.8] - 2026-05-21

### Added

- `--context-status` flag to show context fill after each turn (#157).

## [1.3.7] - 2026-05-20

### Added

- Ship `demo/` scripts as `apfel-<name>` companion commands in Homebrew (#155).

## [1.3.6] - 2026-05-20

### Added

- Detect MacPorts install on `--update` (#151).

### Changed

- Bump hummingbird dependency.

## [1.3.5] - 2026-05-18

### Fixed

- Warn when piped stdin is empty (#152).

## [1.3.4] - 2026-05-14

### Added

- Auto-bump nixpkgs as final step of `make release`.
- Zed agent panel integration guide.

### Fixed

- Use text-only tool instructions to prevent native interception (#144).

### Changed

- Bump swift-docc-plugin from 1.4.6 to 1.5.0.
- Bump hummingbird dependency.

## [1.3.3] - 2026-04-27

### Fixed

- Graceful `finish_reason=length`; drop arbitrary 1024 default (#136).

## [1.3.2] - 2026-04-26

### Fixed

- CLI/server parity for `max_tokens` default and `--serve --permissive` (#130).

## [1.3.1] - 2026-04-26

### Fixed

- Apply default `max_tokens` when client omits the field (#128).

## [1.3.0] - 2026-04-25

### Fixed

- Return 200 OK + `content_filter` for on-device refusals instead of 500 (#118).

## [1.2.2] - 2026-04-24

### Fixed

- Cache static model metadata at startup to avoid `/health` cold-start timeout and mid-flight SDK crash (#125).

## [1.2.1] - 2026-04-24

### Added

- TDD coverage for `ApfelError.refusal` + extract `exitCode` mapping into ApfelCLI (#124).

## [1.2.0] - 2026-04-24

### Added

- Preserve refusal explanation via `ApfelError.refusal(String)` (#120).

## [1.1.2] - 2026-04-24

### Changed

- Extract FoundationModels `GenerationError` classification into typed enum (#117).

## [1.1.1] - 2026-04-22

### Changed

- Reframe golden goal in README, trim Swift library content to a single link per CLAUDE.md structure rule.

## [1.1.0] - 2026-04-22

### Added

- `ApfelCore` exposed as a public Swift Package library product (#114, #105).
- Downstream-consumer smoke coverage for importing `ApfelCore` from another package.
- DocC catalog, examples, and package metadata for `ApfelCore`.

### Fixed

- Stop regenerating `BuildInfo.swift` on every local build (#108).

### Changed

- Replace the unsafe global debug flag with `ApfelDebugConfiguration`.
- Serialize same-reader `BufferedLineReader` access so the type is safely `Sendable`.
- Narrow package-only streaming and prompt-processing helpers out of the public semver surface.

## [1.0.5] - 2026-04-16

### Added

- `apfel(1)` man page with drift-prevention (#103).

## [1.0.4] - 2026-04-15

### Added

- Scripting-language guides for Python, Node.js, Ruby, PHP, Bash, Zsh, AppleScript, Swift, Perl, and AWK.

### Fixed

- Gate streaming usage chunk on `stream_options.include_usage`.
- Strip markdown fence from `json_object` output.

## [1.0.3] - 2026-04-15

### Changed

- Extract pure modules from `Handlers.swift`; add unit tests (#98).

## [1.0.2] - 2026-04-14

### Added

- PR auto-review routine with hard guardrails (#89).
- Automate nixpkgs version bumps (#86).

### Fixed

- `make install` creates missing `PREFIX/bin`, build cache stable (#84, #83).

### Changed

- Extract pure `SchemaIR` + `SchemaParser` from `SchemaConverter` (#94).

## [1.0.1] - 2026-04-12

### Added

- `make test` - single command for all tests.

### Fixed

- Read piped stdin in `--stream` mode (#82).
- Harden release process and `make install` PATH handling.

## [1.0.0] - 2026-04-12

First stable release. CLI flags, exit codes, API endpoints, and response schemas are now semver-protected (see [STABILITY.md](STABILITY.md)).

### Added

- Stable release contract under semantic versioning.
- Full release qualification gate (362 unit + 157 integration tests).
- Security policy ([SECURITY.md](SECURITY.md)).
- `brew install apfel` via homebrew-core.

---

For pre-1.0 release history, see [https://github.com/Arthur-Ficial/apfel/releases](https://github.com/Arthur-Ficial/apfel/releases).
