// ============================================================================
// main.swift — Entry point for apfel
// Apple Intelligence from the command line.
// https://github.com/Arthur-Ficial/apfel
// ============================================================================

import Foundation
import ApfelCore
import ApfelEngine
import ApfelCLI
import CReadline

// MARK: - Configuration

let version = buildVersion
let appName = "apfel"
let modelName = "apple-foundationmodel"

// MARK: - Exit Codes
// Declared as `let` here (not the ApfelExitCodes struct) so the
// man-page bidirectional-coverage test (test_bidirectional_exit_code_coverage)
// can still scrape them via its `let\s+exit\w+` regex. Values are delegated
// to ApfelCLI.ApfelExitCodes to keep the mapping unit-testable.

let exitSuccess: Int32 = ApfelExitCodes.success
let exitRuntimeError: Int32 = ApfelExitCodes.runtimeError
let exitUsageError: Int32 = ApfelExitCodes.usageError
let exitGuardrail: Int32 = ApfelExitCodes.guardrail
let exitContextOverflow: Int32 = ApfelExitCodes.contextOverflow
let exitModelUnavailable: Int32 = ApfelExitCodes.modelUnavailable
let exitRateLimited: Int32 = ApfelExitCodes.rateLimited
let exitIncomplete: Int32 = ApfelExitCodes.incomplete

/// Map an ApfelError to the appropriate exit code.
/// Thin wrapper around ApfelExitCodes.code(for:) (see Sources/CLI/ExitCodes.swift)
/// so the mapping is unit-testable.
func exitCode(for error: ApfelError) -> Int32 {
    ApfelExitCodes.code(for: error)
}

// MARK: - Locale

// Adopt the user's LC_CTYPE from the environment (LANG/LC_*). apfel otherwise
// runs in the "C" locale, and libedit's multibyte handling (mbrtowc/ct_encode)
// keys off LC_CTYPE - without this, chat line editing of non-ASCII input
// (backspace/arrow over "ü"/emoji) operates byte-wise and corrupts the line.
// Must run before any ChatLineEditor is constructed (#256).
setlocale(LC_CTYPE, "")

// MARK: - Signal Handling

apfel_install_sigint_exit_handler(isatty(STDOUT_FILENO) != 0 ? 1 : 0)

// Ignore SIGPIPE process-wide. A crashed MCP server (or any closed pipe/socket
// peer) must not kill apfel: writes to a dead pipe would otherwise raise SIGPIPE
// with the default disposition and terminate the process (exit 141), taking down
// the whole --serve HTTP server. With SIG_IGN the write instead fails with EPIPE,
// which the throwing write path in MCPClient maps to a recoverable error (#215).
signal(SIGPIPE, SIG_IGN)

// True when stdin is a FIFO/pipe (`command | apfel`) vs a regular file
// redirect (`apfel < file`). We only suggest `2>&1` for the pipe case;
// regular files don't need that advice.
func stdinIsPipe() -> Bool {
    var st = stat()
    guard fstat(STDIN_FILENO, &st) == 0 else { return false }
    return (st.st_mode & S_IFMT) == S_IFIFO
}

/// Read all of stdin as raw bytes — works for piped text and piped binary files alike.
/// Throws `CLIParseError` when the read fails (e.g. stdin redirected from a directory).
func readStdinData() throws -> Data {
    do {
        return try FileHandle.standardInput.readToEnd() ?? Data()
    } catch {
        throw CLIParseError("could not read stdin: \(error.localizedDescription)")
    }
}

/// Turn piped stdin into prompt text: a piped PDF or image is extracted via lesbar
/// (OCR + "what the image is about", same as `-f`); anything else is decoded as UTF-8
/// text — apfel's existing pipe behaviour. Empty or whitespace-only stdin returns "".
/// Throws `CLIParseError` when the bytes are a PDF/image but extraction fails.
func stdinPromptText(_ data: Data) throws -> String {
    if data.isEmpty { return "" }
    if let extracted = try LesbarFileReader.extractPipedIfBinary(data) {
        return extracted
    }
    guard let text = String(data: data, encoding: .utf8) else {
        throw CLIParseError("stdin is not valid UTF-8 text (\(data.count) bytes read)")
    }
    // Drop blank leading lines and trailing whitespace, but keep the first line's
    // indentation: it is significant in piped code.
    let scalars = text.unicodeScalars
    let isText = { (c: Unicode.Scalar) in !CharacterSet.whitespacesAndNewlines.contains(c) }
    guard let first = scalars.firstIndex(where: isText),
          let last = scalars.lastIndex(where: isText) else { return "" }
    let lineStart = scalars[..<first].lastIndex { CharacterSet.newlines.contains($0) }
        .map { scalars.index(after: $0) } ?? scalars.startIndex
    return String(scalars[lineStart...last])
}

// MARK: - Argument Parsing

let rawArgs = Array(CommandLine.arguments.dropFirst())

// No args AND stdin is a TTY: with stdout on a TTY too, print a short welcome
// and start an interactive chat (the friendliest thing an empty invocation at
// a terminal can do); the availability gate below still shows the remediation
// text and exits 5 when the model is unavailable. With stdout redirected the
// historical contract is kept: usage on stderr, exit 2 (#250), so scripts
// capturing output never hang on a hidden interactive prompt.
// The bare-pipe case (`echo hi | apfel`) used to be a fast path that ran
// BEFORE parse() and therefore dropped every APFEL_* env var and skipped the
// model-availability gate (#222). It flows through the normal
// parse()/dispatch path below.
var noArgsTTYChat = false
if rawArgs.isEmpty && isatty(STDIN_FILENO) != 0 {
    switch NoArgsLaunch.decide(stdoutIsTTY: isatty(STDOUT_FILENO) != 0) {
    case .usageError:
        printUsage(to: stderr)
        exit(exitUsageError)
    case .welcomeChat:
        noArgsTTYChat = true
    }
}

// True for the bare-pipe invocation (`echo hi | apfel` with no flags). It
// streams by default to preserve the historical output behavior of that path.
let noArgsPipe = rawArgs.isEmpty && !noArgsTTYChat

// Pure, testable parsing. Errors land here as CLIParseError.
let parsed: CLIArguments
do {
    parsed = try CLIArguments.parse(
        noArgsTTYChat ? ["--chat"] : rawArgs,
        env: ProcessInfo.processInfo.environment,
        extractFile: { try LesbarFileReader.extractForPrompt(path: $0) }
    )
} catch let error as CLIParseError {
    printError(error.message)
    exit(exitUsageError)
}

// Handle immediate-exit modes.
switch parsed.mode {
case .help:
    printUsage()
    exit(exitSuccess)
case .version:
    print("\(appName) v\(version)")
    exit(exitSuccess)
case .release:
    printRelease()
    exit(exitSuccess)
case .demos:
    exit(runDemosInstall(target: parsed.demosTarget))
case .completions:
    if let shell = parsed.completionsShell {
        print(ShellCompletions.generate(for: shell), terminator: "")
    }
    exit(exitSuccess)
default:
    break
}

// Apply parsed values to global state used throughout the main target.
if let fmt = parsed.outputFormat { outputFormat = fmt }
if parsed.quiet { quietMode = true }
if parsed.noColor { noColorFlag = true }
if parsed.debug { ApfelDebugConfiguration.isEnabled = true }

// Surface non-fatal parse warnings (invalid APFEL_* env values ignored in
// favor of defaults) on stderr unless --quiet. Collected by parse() so it
// stays pure; printed here (#254).
if !quietMode {
    for warning in parsed.warnings {
        printStderr("\(styledErr("apfel:", .yellow)) \(warning)")
    }
}

// Prewarm the model concurrently with input I/O (#364). Fire-and-forget so
// the model cold-start overlaps the stdin read / conversation parsing below
// instead of following it serially; in chat mode it overlaps the user typing
// the first message. TokenCounter.prewarm() no-ops when the model is
// unavailable, so the exit-5 path is untouched. The server path prewarms in
// startServer (#169), never here.
if PrewarmDecision.shouldPrewarm(mode: parsed.mode) {
    debugLog("prewarm", "firing model prewarm before input read (mode=\(parsed.mode.rawValue))")
    Task.detached(priority: .userInitiated) {
        _ = await TokenCounter.shared.prewarm()
    }
}

// Build the prompt: positional args + piped stdin + attached files.
var prompt = parsed.prompt
var fileContents = parsed.fileContents
var pipedContent: String? = nil

// One-shot multi-turn (#363): resolve the conversation JSON. `--messages -`
// consumes piped stdin as the conversation, so the prompt-stdin block below
// is skipped for every --messages invocation.
var messagesJSON = parsed.messagesJSON
if parsed.messagesFromStdin {
    guard isatty(STDIN_FILENO) == 0 else {
        printError("--messages - requires a piped JSON conversation on stdin")
        exit(exitUsageError)
    }
    let stdinData: Data
    do {
        stdinData = try readStdinData()
    } catch let e as CLIParseError {
        printError(e.message)
        exit(exitUsageError)
    }
    guard let raw = String(data: stdinData, encoding: .utf8) else {
        printError("--messages - requires UTF-8 JSON on stdin")
        exit(exitUsageError)
    }
    do {
        _ = try MessagesInput.decode(raw)
    } catch let e as MessagesInput.Error {
        printError("invalid --messages JSON from stdin: \(e.message)")
        exit(exitUsageError)
    } catch let e as ToolExchangeGrouping.AssociationError {
        printError("invalid --messages JSON from stdin: \(e.message)")
        exit(exitUsageError)
    }
    messagesJSON = raw
}

// Read stdin when piped (single/stream/count-tokens) -- as the prompt (no args) or prepended to the prompt.
var pipedImageData: Data? = nil
if messagesJSON == nil && parsed.mode.acceptsStdinInput && isatty(STDIN_FILENO) == 0 {
    let stdinContent: String
    do {
        let stdinData = try readStdinData()
        stdinContent = try stdinPromptText(stdinData)
        // Piped image bytes additionally attach natively on macOS 27 (#510).
        if LesbarFileReader.isImageData(stdinData) {
            pipedImageData = stdinData
        }
    } catch let error as CLIParseError {
        printError(error.message)
        exit(exitUsageError)
    }
    if !stdinContent.isEmpty {
        pipedContent = stdinContent
        if prompt.isEmpty && fileContents.isEmpty {
            prompt = stdinContent
        } else {
            fileContents.append(stdinContent)
        }
    } else if !quietMode && stdinIsPipe() {
        // Empty pipe: hint about stderr redirection. Fires whether or not a
        // prompt was given, so the bare-pipe case (`somecmd | apfel`, no args)
        // still gets the hint now that it flows through this path (#152, #222).
        printStderr("\(styledErr("apfel:", .yellow)) piped input was empty - if the command prints to stderr, try: command 2>&1 | apfel")
    }
}

// Prepend file/stdin content to the prompt.
if !fileContents.isEmpty {
    let combined = fileContents.joined(separator: "\n\n")
    if prompt.isEmpty {
        prompt = combined
    } else {
        prompt = combined + "\n\n" + prompt
    }
}

// Debuggable: with --debug, show exactly what each file extracted to and the full
// prompt that goes to the model, so you can see what apfel actually puts to the API.
if ApfelDebugConfiguration.isEnabled {
    for attachment in parsed.fileAttachments {
        debugLog("extract", "\(attachment.path) -> \(attachment.content.count) chars:\n\(attachment.content)")
    }
    debugLog("prompt", "final prompt to model (\(prompt.count) chars):\n\(prompt)")
}

// Native image attachment (#510): on macOS 27 every attached or piped image
// ALSO goes to the model natively - the extracted OCR/classification text
// stays in the prompt (small print needs OCR), the pixels ride along as an
// attachment. On macOS 26 nothing changes: images stay text-only.
var promptImages: [PromptImage] = []
do {
    var imageSources: [(label: String, data: Data)] = []
    for attachment in parsed.fileAttachments {
        if let data = FileManager.default.contents(atPath: attachment.path),
           LesbarFileReader.isImageData(data, filename: attachment.path) {
            imageSources.append((label: attachment.path, data: data))
        }
    }
    if let pipedImageData {
        imageSources.append((label: "piped image", data: pipedImageData))
    }
    if !imageSources.isEmpty {
        if runtimeSupportsVision {
            for source in imageSources {
                do {
                    promptImages.append(try decodePromptImage(data: source.data, label: source.label))
                    debugLog("vision", "\(source.label): image attached natively (macOS 27 vision) in addition to the extracted text")
                } catch {
                    // Extraction already produced text; degrade loudly to text-only.
                    if !quietMode {
                        printStderr("\(styledErr("apfel:", .yellow)) could not decode \(source.label) for native attachment - sending the extracted text only")
                    }
                }
            }
        } else {
            debugLog("vision", "image sent text-only (OCR/classification); native image input requires macOS 27")
        }
    }
}

// MARK: - Dispatch

let contextConfig = ContextConfig(
    strategy: parsed.contextStrategy ?? .newestFirst,
    maxTurns: parsed.contextMaxTurns,
    outputReserve: parsed.contextOutputReserve ?? BodyLimits.defaultOutputReserveTokens,
    permissive: parsed.permissive
)

let sessionOpts = SessionOptions(
    temperature: parsed.temperature,
    topP: parsed.topP,
    maxTokens: parsed.maxTokens,
    seed: parsed.seed,
    permissive: parsed.permissive,
    contextConfig: contextConfig,
    retryEnabled: parsed.retryEnabled,
    retryCount: parsed.retryCount
)

// Resolve the final allowed-origins list: defaults + any CLI-specified values.
let serverAllowedOrigins: [String] = {
    var origins = OriginValidator.defaultAllowedOrigins
    for origin in parsed.serverAllowedOrigins where !origins.contains(origin) {
        origins.append(origin)
    }
    return origins
}()

// Reject empty-prompt single/stream invocations BEFORE the model-availability
// gate, so "nothing to do" is a usage error (exit 2) regardless of whether the
// model is available. This preserves the old bare-pipe behavior: an empty pipe
// with no args prints the hint above and exits 2 without touching the model.
if (parsed.mode == .single || parsed.mode == .stream) && prompt.isEmpty && messagesJSON == nil {
    printError("no prompt provided")
    exit(exitUsageError)
}

// --batch reads JSONL records from piped stdin (#481). A terminal on stdin
// would wait forever for records nobody is typing as JSON: usage error, and
// before the availability gate so it never depends on the model.
if parsed.mode == .batch && isatty(STDIN_FILENO) != 0 {
    printError("--batch reads JSONL records from piped stdin, e.g. jq -c ... records.json | apfel --batch")
    exit(exitUsageError)
}

// Check model availability for modes that need it. If unavailable, surface
// the specific reason (appleIntelligenceNotEnabled / deviceNotEligible /
// modelNotReady) so users know exactly what to fix. See #59.
switch parsed.mode {
case .modelInfo, .serve, .update, .countTokens:
    break
default:
    let availability = await TokenCounter.shared.availability
    if !availability.isAvailable {
        printError("Model unavailable: \(availability.shortLabel)")
        printStderr("")
        printStderr(availability.remediation)
        printStderr("")
        printStderr("For full diagnostic info run: apfel --model-info")
        exit(exitModelUnavailable)
    }
}

// --require-complete with an explicit output cap needs an exact finish
// signal; refuse before generating where this Mac only estimates tokens
// (PR #551 review). Capability via the #315 TokenCountFallback plumbing.
if parsed.requireComplete {
    if let refusal = CompletionPolicy.preflightRefusal(
        requireComplete: true,
        maxTokens: parsed.maxTokens,
        tokenCountFallback: await TokenCounter.shared.tokenCountFallback
    ) {
        printError(refusal)
        exit(CompletionPolicy.preflightExitCode)
    }
}

// --batch reports a truncated record as incomplete, never ok (#481): an
// explicit cap this Mac cannot detect is refused before reading records.
if parsed.mode == .batch,
   let refusal = CompletionPolicy.batchPreflightRefusal(
       maxTokens: parsed.maxTokens,
       tokenCountFallback: await TokenCounter.shared.tokenCountFallback) {
    printError(refusal)
    exit(CompletionPolicy.preflightExitCode)
}

// Initialize MCP servers if any.
var mcpManager: MCPManager?
if !parsed.mcpServerPaths.isEmpty {
    do {
        mcpManager = try await MCPManager(paths: parsed.mcpServerPaths, bearerToken: parsed.mcpBearerToken, timeoutSeconds: parsed.mcpTimeoutSeconds)
    } catch {
        printError("MCP server failed to start: \(error)")
        exit(exitRuntimeError)
    }
}

// Shut MCP servers down before the process exits. This must be an awaited call
// on every exit path, NOT a `defer { Task { ... } }`: async main returns and the
// process exits before an unstructured Task is ever scheduled, so children would
// only die on stdin EOF (a server ignoring EOF is orphaned) and the remote DELETE
// would never fire. terminate() + bounded waitUntilExit() reaps locals; the
// remote branch awaits its DELETE (#246).
func shutdownMCP() async {
    await mcpManager?.shutdown()
}

// The welcome banner for the no-args auto-chat (printed after the model
// availability gate above, so an unavailable model shows remediation instead).
if noArgsTTYChat && !quietMode {
    for line in WelcomeBanner.lines(appName: appName) {
        print(styled(line, .dim))
    }
    print()
}

do {
    switch parsed.mode {
    case .serve:
        var serverToken = parsed.serverToken
        let tokenWasAutoGenerated = parsed.serverTokenAuto && serverToken == nil
        if parsed.serverTokenAuto && serverToken == nil {
            serverToken = UUID().uuidString
        }
        let config = ServerConfig(
            host: parsed.serverHost,
            port: parsed.serverPort,
            cors: parsed.serverCORS,
            maxConcurrent: parsed.serverMaxConcurrent,
            debug: parsed.debug,
            allowedOrigins: parsed.serverOriginCheckEnabled ? serverAllowedOrigins : ["*"],
            originCheckEnabled: parsed.serverOriginCheckEnabled,
            token: serverToken,
            tokenWasAutoGenerated: tokenWasAutoGenerated,
            publicHealth: parsed.serverPublicHealth,
            retryEnabled: parsed.retryEnabled,
            retryCount: parsed.retryCount,
            permissive: parsed.permissive,
            toolCalling: parsed.toolCalling
        )
        try await startServer(config: config, mcpManager: mcpManager)

    case .update:
        performUpdate()

    case .modelInfo:
        await printModelInfo()

    case .benchmark:
        try await runBenchmarks()

    case .chat:
        // `-f file` / piped / positional content is merged into `prompt` above;
        // seed it into the chat context instead of dropping it silently (#370).
        try await chat(systemPrompt: parsed.systemPrompt, initialContext: prompt.isEmpty ? nil : prompt, options: sessionOpts, mcpManager: mcpManager, contextStatus: parsed.contextStatus, toolCalling: parsed.toolCalling)

    case .stream:
        if let messagesJSON {
            // --messages --stream: stream the next assistant turn (#363).
            let status = try await messagesPrompt(
                messagesJSON: messagesJSON, systemPrompt: parsed.systemPrompt,
                stream: true, schemaJSON: parsed.schemaJSON, schemaName: parsed.schemaName,
                options: sessionOpts, mcpManager: mcpManager,
                requireComplete: parsed.requireComplete, stopSequences: parsed.stopSequences,
                toolCalling: parsed.toolCalling)
            if status != 0 {
                await shutdownMCP()
                exit(status)
            }
        } else {
            guard !prompt.isEmpty else {
                printError("no prompt provided")
                await shutdownMCP()
                exit(exitUsageError)
            }
            if let schemaJSON = parsed.schemaJSON {
                // --stream --schema (#532): the schema-valid JSON, printed as
                // it is generated. MCP, --stop and --require-complete were
                // rejected with --schema at parse time.
                try await structuredSinglePrompt(
                    prompt, systemPrompt: parsed.systemPrompt,
                    schemaJSON: schemaJSON, schemaName: parsed.schemaName ?? "schema",
                    stream: true, options: sessionOpts)
            } else {
                let status = try await singlePrompt(prompt, systemPrompt: parsed.systemPrompt, stream: true, options: sessionOpts, mcpManager: mcpManager, requireComplete: parsed.requireComplete, images: promptImages, stopSequences: parsed.stopSequences, toolCalling: parsed.toolCalling)
                if status != 0 {
                    await shutdownMCP()
                    exit(status)
                }
            }
        }

    case .single:
        // --code (#373): append the steering directive so the model answers
        // with exactly one fenced block; the deterministic crop happens in
        // singlePrompt/messagesPrompt regardless of compliance.
        let effectiveSystemPrompt = parsed.codeOnly
            ? [parsed.systemPrompt, CodeCropper.steeringDirective].compactMap { $0 }.joined(separator: "\n\n")
            : parsed.systemPrompt
        if let messagesJSON {
            // --messages: one-shot multi-turn (#363); composes with --schema.
            let status = try await messagesPrompt(
                messagesJSON: messagesJSON, systemPrompt: effectiveSystemPrompt,
                stream: false, schemaJSON: parsed.schemaJSON, schemaName: parsed.schemaName,
                options: sessionOpts, mcpManager: mcpManager, codeOnly: parsed.codeOnly,
                requireComplete: parsed.requireComplete, stopSequences: parsed.stopSequences,
                toolCalling: parsed.toolCalling)
            if status != 0 {
                await shutdownMCP()
                exit(status)
            }
        } else if prompt.isEmpty {
            printError("no prompt provided")
            await shutdownMCP()
            exit(exitUsageError)
        } else if let schemaJSON = parsed.schemaJSON {
            // --schema: schema-guaranteed structured output (#361). Validated
            // at parse time; MCP/stream/chat combinations are rejected there.
            try await structuredSinglePrompt(
                prompt, systemPrompt: parsed.systemPrompt,
                schemaJSON: schemaJSON, schemaName: parsed.schemaName ?? "schema",
                options: sessionOpts)
        } else {
            // The bare-pipe case (`echo hi | apfel`) streams to preserve its
            // historical output behavior; an explicit prompt does not (#222).
            let status = try await singlePrompt(prompt, systemPrompt: effectiveSystemPrompt, stream: noArgsPipe, options: sessionOpts, mcpManager: mcpManager, codeOnly: parsed.codeOnly, requireComplete: parsed.requireComplete, images: promptImages, stopSequences: parsed.stopSequences, toolCalling: parsed.toolCalling)
            if status != 0 {
                await shutdownMCP()
                exit(status)
            }
        }

    case .countTokens:
        guard !prompt.isEmpty || parsed.systemPrompt != nil else {
            printError("no prompt or file content provided")
            await shutdownMCP()
            exit(exitUsageError)
        }
        let report = try await countTokens(
            mergedPrompt: prompt,
            positionalPrompt: parsed.prompt,
            pipedContent: pipedContent,
            fileAttachments: parsed.fileAttachments,
            systemPrompt: parsed.systemPrompt,
            options: sessionOpts,
            mcpManager: mcpManager,
            nativeImageCount: promptImages.count
        )
        if parsed.strictCount && !report.fits {
            await shutdownMCP()
            exit(exitContextOverflow)
        }

    case .batch:
        // JSONL records in, one result line per record out (#481). Every
        // model error is record-local; the aggregate exit is 0 or 1.
        let status = await runBatch(
            systemPrompt: parsed.systemPrompt, schemaJSON: parsed.schemaJSON,
            schemaName: parsed.schemaName, options: sessionOpts,
            stopSequences: parsed.stopSequences)
        if status != 0 {
            await shutdownMCP()
            exit(status)
        }

    case .help, .version, .release, .demos, .completions:
        break   // Already handled above; exhaustive switch.
    }
} catch {
    let classified = classifyModelError(error)
    // --debug shows the raw FoundationModels error so a new OS release that
    // changes error types (macOS 27: LanguageModelError) can be diagnosed
    // from the terminal instead of a Swift probe (#193).
    debugLog("error", "raw type=\(String(describing: type(of: error))) mirror=\(String(reflecting: error).prefix(300)) localized=\(error.localizedDescription) -> \(classified)")
    let hasFileInput = !parsed.fileAttachments.isEmpty
    printError(ApfelExitCodes.cliErrorMessage(for: classified, hasFileInput: hasFileInput))
    await shutdownMCP()
    exit(exitCode(for: classified))
}

// Normal completion: await MCP shutdown before the process exits (#246).
await shutdownMCP()
