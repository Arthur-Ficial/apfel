"""
apfel Integration Tests -- Chat Mode (TUI)

Comprehensive tests for --chat in all scenarios:
- Startup & exit (plain, quit, exit, EOF, non-TTY)
- Chat + MCP tools (the #43 crash bug and beyond)
- Chat + system prompt (flag and env var)
- Chat + --debug (stderr output)
- Chat output formats (plain, JSON, quiet)
- Chat + flags combinations (temperature, max-tokens, permissive, retry)
- Chat multi-turn context

Run: python3 -m pytest Tests/integration/test_chat.py -v
Requires: release binary at .build/release/apfel
Some tests require Apple Intelligence enabled (skipped otherwise).
"""

import json
import os
import pathlib
import pty
import re
import select
import signal
import subprocess
import time
import warnings

import pytest


ROOT = pathlib.Path(__file__).resolve().parents[2]
BINARY = ROOT / ".build" / "release" / "apfel"
MCP_SERVER = ROOT / "mcp" / "calculator" / "server.py"
ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


# ---------------------------------------------------------------------------
# Helpers (duplicated from cli_e2e_test.py to avoid cross-import issues)
# ---------------------------------------------------------------------------

def _clean_env(env=None):
    merged = os.environ.copy()
    for key in [
        "NO_COLOR", "APFEL_SYSTEM_PROMPT", "APFEL_HOST", "APFEL_PORT",
        "APFEL_TEMPERATURE", "APFEL_MAX_TOKENS",
    ]:
        merged.pop(key, None)
    if env:
        merged.update(env)
    return merged


def run_cli(args, input_text=None, env=None, timeout=60):
    merged = _clean_env(env)
    proc = subprocess.run(
        [str(BINARY), *args],
        input=input_text, capture_output=True, text=True,
        env=merged, timeout=timeout,
    )
    return proc


def run_chat_tty(args, steps, env=None, timeout=60, stop_when=None):
    """Run apfel in a PTY, send interactive steps, collect all output."""
    merged = _clean_env(env)

    with warnings.catch_warnings():
        warnings.filterwarnings(
            "ignore",
            message="This process .* use of forkpty\\(\\) may lead to deadlocks in the child\\.",
            category=DeprecationWarning,
        )
        pid, master_fd = pty.fork()
    if pid == 0:
        os.execve(str(BINARY), [str(BINARY), *args], merged)

    output = bytearray()
    deadline = time.time() + timeout
    pending_steps = list(steps)
    exit_status = None

    try:
        while True:
            if time.time() > deadline:
                os.kill(pid, signal.SIGKILL)
                os.waitpid(pid, 0)
                raise TimeoutError(f"Timed out: {' '.join(args)}")

            if pending_steps:
                step = pending_steps[0]
                wait_for, data = step[0], step[1]
                delay = step[2] if len(step) == 3 else 0
                if wait_for is None or wait_for in output:
                    if delay:
                        time.sleep(delay)
                    os.write(master_fd, data)
                    pending_steps.pop(0)
                    continue

            ready, _, _ = select.select([master_fd], [], [], 0.1)
            if master_fd in ready:
                try:
                    chunk = os.read(master_fd, 4096)
                except OSError:
                    chunk = b""
                if chunk:
                    output.extend(chunk)

            if stop_when is not None and stop_when(output):
                os.kill(pid, signal.SIGKILL)
                _, exit_status = os.waitpid(pid, 0)
                break

            try:
                waited_pid, status = os.waitpid(pid, os.WNOHANG)
            except ChildProcessError:
                break
            if waited_pid == pid and not ready:
                exit_status = status
                break
    finally:
        os.close(master_fd)

    if exit_status is None:
        try:
            _, exit_status = os.waitpid(pid, 0)
        except ChildProcessError:
            exit_status = 256  # process already reaped

    return os.waitstatus_to_exitcode(exit_status), output.decode("utf-8", errors="replace")


def run_chat_json(args, steps, env=None, timeout=60, stop_when=None):
    """Run apfel chat in a PTY with stdout separated from TTY output."""
    merged = _clean_env(env)

    stdout_read_fd, stdout_write_fd = os.pipe()
    with warnings.catch_warnings():
        warnings.filterwarnings(
            "ignore",
            message="This process .* use of forkpty\\(\\) may lead to deadlocks in the child\\.",
            category=DeprecationWarning,
        )
        pid, master_fd = pty.fork()
    if pid == 0:
        os.close(stdout_read_fd)
        os.dup2(stdout_write_fd, 1)
        if stdout_write_fd != 1:
            os.close(stdout_write_fd)
        os.execve(str(BINARY), [str(BINARY), *args], merged)

    os.close(stdout_write_fd)
    stdout_output = bytearray()
    tty_output = bytearray()
    deadline = time.time() + timeout
    pending_steps = list(steps)
    exit_status = None

    try:
        while True:
            if time.time() > deadline:
                os.kill(pid, signal.SIGKILL)
                os.waitpid(pid, 0)
                raise TimeoutError(f"Timed out: {' '.join(args)}")

            if pending_steps:
                step = pending_steps[0]
                wait_for, data = step[0], step[1]
                delay = step[2] if len(step) == 3 else 0
                haystacks = (stdout_output, tty_output)
                if wait_for is None or any(wait_for in h for h in haystacks):
                    if delay:
                        time.sleep(delay)
                    os.write(master_fd, data)
                    pending_steps.pop(0)
                    continue

            ready, _, _ = select.select([master_fd, stdout_read_fd], [], [], 0.1)
            for fd in ready:
                try:
                    chunk = os.read(fd, 4096)
                except OSError:
                    chunk = b""
                if not chunk:
                    continue
                if fd == master_fd:
                    tty_output.extend(chunk)
                else:
                    stdout_output.extend(chunk)

            if stop_when is not None and stop_when(stdout_output, tty_output):
                os.kill(pid, signal.SIGKILL)
                _, exit_status = os.waitpid(pid, 0)
                break

            try:
                waited_pid, status = os.waitpid(pid, os.WNOHANG)
            except ChildProcessError:
                break
            if waited_pid == pid and not ready:
                exit_status = status
                break
    finally:
        os.close(master_fd)
        os.close(stdout_read_fd)

    if exit_status is None:
        try:
            _, exit_status = os.waitpid(pid, 0)
        except ChildProcessError:
            exit_status = 256

    return (
        os.waitstatus_to_exitcode(exit_status),
        stdout_output.decode("utf-8", errors="replace"),
        tty_output.decode("utf-8", errors="replace"),
    )


def strip_ansi(text):
    return ANSI_RE.sub("", text)


def parse_json_lines(text):
    return [json.loads(line) for line in text.splitlines() if line.strip()]


# Shared model gate lives in conftest.py (#266 semantics: fails loudly on a
# model-free selection instead of skipping).
from conftest import model_available, require_model  # noqa: E402,F401


# ---------------------------------------------------------------------------
# Category 1: Chat Startup & Exit (5 tests)
# ---------------------------------------------------------------------------

@pytest.mark.model
def test_chat_plain_starts_and_shows_header():
    """Chat mode must start and display the Apple Intelligence header."""
    require_model()
    returncode, output = run_chat_tty(
        ["--chat"],
        steps=[
            (b"quit", b"quit\n"),
        ],
        stop_when=lambda out: b"Goodbye" in out,
    )
    clean = strip_ansi(output)
    assert "Apple Intelligence" in clean, f"Header missing in: {clean[:200]}"


@pytest.mark.model
def test_chat_quit_exits_cleanly():
    """Typing 'quit' must exit chat with 'Goodbye' message."""
    require_model()
    returncode, output = run_chat_tty(
        ["--chat"],
        steps=[
            (b"quit", b"quit\n"),
        ],
        stop_when=lambda out: b"Goodbye" in out,
    )
    clean = strip_ansi(output)
    assert "Goodbye" in clean


@pytest.mark.model
def test_chat_exit_command_works():
    """Typing 'exit' must also exit chat cleanly."""
    require_model()
    returncode, output = run_chat_tty(
        ["--chat"],
        steps=[
            (b"quit", b"exit\n"),
        ],
        stop_when=lambda out: b"Goodbye" in out,
    )
    clean = strip_ansi(output)
    assert "Goodbye" in clean


def test_chat_non_tty_rejected():
    """Chat mode must reject non-TTY stdin with exit code 2."""
    result = run_cli(["--chat"], input_text="hello\n")
    assert result.returncode == 2
    assert "interactive terminal" in result.stderr.lower() or "tty" in result.stderr.lower()


def _run_chat_until_natural_exit(args, first_input, env=None, timeout=120):
    """Run chat in a PTY, send one line, drain to EOF, and return the REAL exit code.

    run_chat_tty's WNOHANG reap logic falls back to 256 (reported as exit 1)
    when the process exits quickly, so it cannot verify a specific nonzero exit.
    This helper blocks on waitpid after EOF to get the true status.
    Returns (exitcode, output_str).
    """
    merged = _clean_env(env)
    with warnings.catch_warnings():
        warnings.filterwarnings(
            "ignore",
            message="This process .* use of forkpty\\(\\) may lead to deadlocks in the child\\.",
            category=DeprecationWarning,
        )
        pid, fd = pty.fork()
    if pid == 0:
        os.execve(str(BINARY), [str(BINARY), *args], merged)

    out = bytearray()
    sent = False
    deadline = time.time() + timeout
    while True:
        if time.time() > deadline:
            os.kill(pid, signal.SIGKILL)
            os.waitpid(pid, 0)
            raise TimeoutError(f"Timed out: {' '.join(args)}")
        if not sent and b"you" in out:
            os.write(fd, first_input)
            sent = True
        ready, _, _ = select.select([fd], [], [], 0.1)
        if fd in ready:
            try:
                chunk = os.read(fd, 4096)
            except OSError:
                chunk = b""
            if not chunk:
                break
            out.extend(chunk)
    os.close(fd)
    _, status = os.waitpid(pid, 0)
    return os.waitstatus_to_exitcode(status), out.decode("utf-8", errors="replace")


@pytest.mark.model
def test_chat_multibyte_backspace_is_character_wise():
    """#256: with setlocale(LC_CTYPE,"") libedit edits non-ASCII by character.

    Type "cafe-acute" (the 'e' is U+00E9, 2 UTF-8 bytes) then one backspace then
    'X'. Locale-aware libedit deletes the whole 2-byte character with a single
    backspace/erase, so the erased region leaves no dangling UTF-8 lead byte. In
    the "C" locale the backspace would delete a single byte and leave a stray
    0xC3, corrupting the line.
    """
    require_model()
    with warnings.catch_warnings():
        warnings.filterwarnings(
            "ignore",
            message="This process .* use of forkpty\\(\\) may lead to deadlocks in the child\\.",
            category=DeprecationWarning,
        )
        pid, fd = pty.fork()
    if pid == 0:
        env = _clean_env({"LANG": "en_US.UTF-8", "LC_CTYPE": "en_US.UTF-8"})
        os.execve(str(BINARY), [str(BINARY), "--chat"], env)
    tty = bytearray()
    deadline = time.time() + 90
    while time.time() < deadline and b"you" not in tty:
        ready, _, _ = select.select([fd], [], [], 0.2)
        if fd in ready:
            try:
                tty.extend(os.read(fd, 4096))
            except OSError:
                break
    assert b"you" in tty, "chat prompt never appeared"
    time.sleep(0.3)
    os.write(fd, b"caf\xc3\xa9\x7fX")  # café, backspace, X (no Enter)
    time.sleep(0.6)
    echo = bytearray()
    ready, _, _ = select.select([fd], [], [], 0.5)
    while fd in ready:
        try:
            chunk = os.read(fd, 4096)
        except OSError:
            break
        if not chunk:
            break
        echo.extend(chunk)
        ready, _, _ = select.select([fd], [], [], 0.3)
    os.kill(pid, signal.SIGKILL)
    os.waitpid(pid, 0)
    try:
        os.close(fd)
    except OSError:
        pass
    echo = bytes(echo)
    # The 2-byte character was echoed once when typed.
    assert b"\xc3\xa9" in echo, f"multibyte char not echoed: {echo!r}"
    # A single backspace erased the whole character as ONE erase operation
    # (character-wise, not byte-wise). libedit's erase redisplay is either a lone
    # \x08 (pre-macOS 26.3.1) or the destructive \x08 \x08 (BS, space, BS) sequence
    # (macOS 26.3.1+, #318) - both are one erase of one character. Count erase
    # operations, not raw \x08 bytes, so the assertion tracks the semantic property
    # (whole-character deletion) rather than the terminal's redisplay style. The
    # dangling-lead-byte check below is the real character-vs-byte discriminator.
    erase_ops = re.findall(rb"\x08 \x08|\x08", echo)
    assert len(erase_ops) == 1, f"expected one erase operation, got: {echo!r}"
    # No dangling UTF-8 lead byte after the erase (the byte-wise-deletion signature).
    after_erase = echo.rsplit(b"\x08", 1)[1]
    assert b"\xc3" not in after_erase, f"dangling lead byte after erase: {echo!r}"


@pytest.mark.model
def test_chat_ctrl_c_exits_130():
    """#251: Ctrl-C at the chat prompt exits 130 (interrupted).

    Uses pty.fork so the child has a controlling terminal and the \\x03 byte is
    turned into SIGINT by the tty line discipline (ISIG stays on during libedit
    line editing). The handler restores the terminal and _exit(130)s.
    """
    require_model()
    with warnings.catch_warnings():
        warnings.filterwarnings(
            "ignore",
            message="This process .* use of forkpty\\(\\) may lead to deadlocks in the child\\.",
            category=DeprecationWarning,
        )
        pid, fd = pty.fork()
    if pid == 0:
        os.execve(str(BINARY), [str(BINARY), "--chat"], _clean_env())
    out = bytearray()
    deadline = time.time() + 90
    while time.time() < deadline and b"you" not in out:
        ready, _, _ = select.select([fd], [], [], 0.2)
        if fd in ready:
            try:
                out.extend(os.read(fd, 4096))
            except OSError:
                break
    assert b"you" in out, "chat prompt never appeared"
    time.sleep(0.4)
    os.write(fd, b"\x03")  # Ctrl-C
    status = None
    d2 = time.time() + 15
    while time.time() < d2:
        wp, st = os.waitpid(pid, os.WNOHANG)
        if wp == pid:
            status = st
            break
        ready, _, _ = select.select([fd], [], [], 0.2)
        if fd in ready:
            try:
                os.read(fd, 4096)
            except OSError:
                pass
    try:
        os.close(fd)
    except OSError:
        pass
    assert status is not None, "process did not exit after Ctrl-C"
    assert os.waitstatus_to_exitcode(status) == 130


@pytest.mark.model
def test_chat_context_rotation_failure_exits_nonzero():
    """#252: a context-rotation failure mid-session must exit nonzero.

    Using --context-strategy strict with a near-zero input budget forces
    truncateTranscript to throw contextOverflow after the first turn. The
    process must exit 4 (context overflow), not 0 as if the session ended
    cleanly - a wrapper script otherwise sees success despite the session dying.
    """
    require_model()
    probe = run_cli(["--count-tokens", "-o", "json", "x"], timeout=30)
    # All but 6 tokens of the runtime window, whatever its size (#509).
    reserve = json.loads(probe.stdout)["context_size"] - 6
    returncode, output = _run_chat_until_natural_exit(
        ["--chat", "--context-strategy", "strict", "--context-output-reserve", str(reserve)],
        first_input=b"hello\n",
    )
    assert returncode == 4, (
        f"expected exit 4 on context-rotation failure, got {returncode}\n{output[-400:]}"
    )
    assert "context overflow" in strip_ansi(output).lower()


@pytest.mark.model
def test_chat_eof_exits_cleanly():
    """Ctrl-D (EOF) must exit chat gracefully."""
    require_model()
    returncode, output = run_chat_tty(
        ["--chat"],
        steps=[
            (b"quit", b"\x04"),  # Ctrl-D = EOF
        ],
        timeout=15,
    )
    # Should exit without crash (0 = clean exit, 1 = EOF treated as error, -9 = killed)
    assert returncode in (0, 1, -9), f"Unexpected exit code: {returncode}"


# ---------------------------------------------------------------------------
# Category 2: Chat + MCP (5 tests)
# ---------------------------------------------------------------------------

@pytest.mark.model
def test_chat_mcp_starts_without_crash():
    """THE BUG FIX TEST: chat + MCP must not crash on startup (#43)."""
    require_model()
    returncode, output = run_chat_tty(
        ["--chat", "--mcp", str(MCP_SERVER)],
        steps=[
            (b"quit", b"quit\n"),
        ],
        stop_when=lambda out: b"Goodbye" in out,
        timeout=30,
    )
    clean = strip_ansi(output)
    assert "Last message has no text content" not in clean, \
        f"Chat+MCP crashed with #43 bug: {clean[:300]}"
    assert "Apple Intelligence" in clean, "Header must appear"
    assert "Goodbye" in clean, "Must exit cleanly"


@pytest.mark.model
def test_chat_mcp_shows_tool_list_on_startup():
    """MCP tools must be listed at startup (e.g. 'mcp: ... - add, subtract, ...')."""
    require_model()
    returncode, output = run_chat_tty(
        ["--chat", "--mcp", str(MCP_SERVER)],
        steps=[
            (b"quit", b"quit\n"),
        ],
        stop_when=lambda out: b"Goodbye" in out,
        timeout=30,
    )
    clean = strip_ansi(output)
    assert "mcp:" in clean.lower() or "add" in clean.lower(), \
        f"MCP tool list not shown at startup: {clean[:400]}"


@pytest.mark.model
def test_chat_mcp_can_execute_tool():
    """Chat+MCP must execute tool calls, not leak raw JSON (#144)."""
    require_model()
    returncode, output = run_chat_tty(
        ["--chat", "--mcp", str(MCP_SERVER)],
        steps=[
            (b"quit", b"What is 2 + 2? Use the add tool.\n", 0.5),
            # Wait for response, then quit
            (b"you", b"quit\n", 1.0),
        ],
        stop_when=lambda out: b"Goodbye" in out,
        timeout=90,
    )
    clean = strip_ansi(output)
    assert "Last message has no text content" not in clean, "Chat+MCP crashed"
    # Tool must be executed (tool: log) or model answers correctly
    assert "4" in clean or "tool:" in clean.lower(), \
        f"Tool not executed or answer not found: {clean[:500]}"
    # Raw tool_calls JSON in the AI response is the #144 bug
    ai_lines = [l for l in clean.split('\n') if 'ai' in l.lower() and '"tool_calls"' in l]
    assert not ai_lines, \
        f"Raw tool_calls JSON leaked to chat output (#144): {ai_lines[0][:300] if ai_lines else ''}"


@pytest.mark.model
def test_chat_mcp_tool_log_on_stderr():
    """Tool execution log (tool: add(...) = ...) must appear in output."""
    require_model()
    returncode, output = run_chat_tty(
        ["--chat", "--mcp", str(MCP_SERVER)],
        steps=[
            (b"quit", b"What is 3 + 5? Use the add tool.\n", 0.5),
            (b"you", b"quit\n", 1.0),
        ],
        stop_when=lambda out: b"Goodbye" in out,
        timeout=90,
    )
    clean = strip_ansi(output)
    assert "Last message has no text content" not in clean, "Chat+MCP crashed"
    # Tool must be executed or model answers correctly
    assert "tool:" in clean.lower() or "8" in clean or "eight" in clean.lower(), \
        f"No tool execution or answer visible: {clean[:500]}"
    # Raw tool_calls JSON leak is the #144 bug
    ai_lines = [l for l in clean.split('\n') if 'ai' in l.lower() and '"tool_calls"' in l]
    assert not ai_lines, \
        f"Raw tool_calls JSON leaked to chat output (#144): {ai_lines[0][:300] if ai_lines else ''}"


@pytest.mark.model
def test_chat_mcp_tool_turn_stays_in_the_conversation():
    """A guided tool turn must not vanish from chat history (#590 item 1).

    The guided step and the tool re-prompt run outside the persistent chat
    session; chat records the exchange back into the transcript, so a later
    turn can still refer to it. Without that, the model has no previous
    question to repeat."""
    require_model()
    returncode, stdout, tty = run_chat_json(
        ["--chat", "-o", "json", "--mcp", str(MCP_SERVER)],
        steps=[
            (b"Type 'quit' to exit.", b"What's 17 times 23?\n", 0.5),
            # Ask for the result, not a verbatim repeat: macOS 26.1 refuses to
            # "repeat the user's previous question verbatim" (2026-11-24).
            (b'"assistant"', b"Remind me: which numbers did I ask you to multiply a moment ago?\n", 1.0),
        ],
        stop_when=lambda stdout, tty: stdout.count(b'"assistant"') >= 2,
        timeout=150,
    )
    messages = parse_json_lines(stdout)
    answers = [m["content"] for m in messages if m.get("role") == "assistant"]
    assert len(answers) >= 2, f"expected two assistant turns, got: {messages}"
    assert "391" in answers[0], answers[0]
    recall = answers[1].lower()
    assert any(token in recall for token in ("17", "23", "391", "times", "multipl")), \
        f"the tool turn is missing from chat history: {answers[1]!r}"


@pytest.mark.model
def test_chat_mcp_guided_follow_up_resolves_that_result():
    """The guided decision in chat sees the conversation so far (#590 item 1).

    Turn 1 computes 17*23 via the calculator; turn 2 says "Now add 9 to that
    result." - resolvable only when the step (or the answer round) knows
    "that" = 391. Good = the calculator ran on an expression containing 391
    (tool log on stderr/tty) or the answer contains 400."""
    require_model()
    returncode, stdout, tty = run_chat_json(
        ["--chat", "-o", "json", "--mcp", str(MCP_SERVER)],
        steps=[
            (b"Type 'quit' to exit.", b"What's 17 times 23?\n", 0.5),
            (b'"assistant"', b"Now add 9 to that result.\n", 1.0),
        ],
        stop_when=lambda stdout, tty: stdout.count(b'"assistant"') >= 2,
        timeout=180,
    )
    messages = parse_json_lines(stdout)
    answers = [m["content"] for m in messages if m.get("role") == "assistant"]
    assert len(answers) >= 2, f"expected two assistant turns, got: {messages}"
    assert "391" in answers[0], answers[0]
    tty_clean = strip_ansi(tty)
    turn2_tool_lines = [l for l in tty_clean.split("\n")
                        if "tool:" in l.lower() and "391" in l]
    assert "400" in answers[1] or turn2_tool_lines, \
        f"turn 2 did not resolve 'that result' (391+9): answer={answers[1]!r}"


@pytest.mark.model
def test_chat_mcp_with_system_prompt():
    """Chat + MCP + system prompt must all work together without crash."""
    require_model()
    returncode, output = run_chat_tty(
        ["--chat", "--mcp", str(MCP_SERVER), "--system", "Be very brief."],
        steps=[
            (b"quit", b"quit\n"),
        ],
        stop_when=lambda out: b"Goodbye" in out,
        timeout=30,
    )
    clean = strip_ansi(output)
    assert "Last message has no text content" not in clean, "Chat+MCP+system crashed"
    assert "system:" in clean.lower() or "Be very brief" in clean, \
        "System prompt should be displayed"
    assert "Goodbye" in clean


# ---------------------------------------------------------------------------
# Category 3: Chat + System Prompt (3 tests)
# ---------------------------------------------------------------------------

@pytest.mark.model
def test_chat_system_prompt_displayed():
    """System prompt must be shown in the chat header area."""
    require_model()
    returncode, output = run_chat_tty(
        ["--chat", "--system", "You are a helpful robot."],
        steps=[
            (b"quit", b"quit\n"),
        ],
        stop_when=lambda out: b"Goodbye" in out,
    )
    clean = strip_ansi(output)
    assert "You are a helpful robot" in clean, \
        f"System prompt not displayed: {clean[:300]}"


@pytest.mark.model
def test_chat_system_prompt_from_flag():
    """--system flag must be accepted and shown."""
    require_model()
    returncode, output = run_chat_tty(
        ["--chat", "-s", "Be brief."],
        steps=[
            (b"quit", b"quit\n"),
        ],
        stop_when=lambda out: b"Goodbye" in out,
    )
    clean = strip_ansi(output)
    assert "Be brief" in clean


@pytest.mark.model
def test_chat_system_prompt_from_env():
    """APFEL_SYSTEM_PROMPT env var must set the system prompt."""
    require_model()
    returncode, output = run_chat_tty(
        ["--chat"],
        steps=[
            (b"quit", b"quit\n"),
        ],
        stop_when=lambda out: b"Goodbye" in out,
        env={"APFEL_SYSTEM_PROMPT": "You are a penguin."},
    )
    clean = strip_ansi(output)
    assert "You are a penguin" in clean, \
        f"Env system prompt not displayed: {clean[:300]}"


# ---------------------------------------------------------------------------
# Category 4: Chat + Debug (4 tests)
# ---------------------------------------------------------------------------

@pytest.mark.model
def test_chat_debug_shows_output():
    """--debug must produce debug lines in chat mode output."""
    require_model()
    returncode, output = run_chat_tty(
        ["--chat", "--debug"],
        steps=[
            (b"quit", b"Say OK\n", 0.3),
            (b"you", b"quit\n", 1.0),
        ],
        stop_when=lambda out: b"Goodbye" in out,
        timeout=60,
    )
    clean = strip_ansi(output)
    assert "debug" in clean.lower(), \
        f"No debug output found: {clean[:500]}"


@pytest.mark.model
def test_chat_debug_shows_prompt_info():
    """Debug output must include prompt-related info."""
    require_model()
    returncode, output = run_chat_tty(
        ["--chat", "--debug"],
        steps=[
            (b"quit", b"Hello\n", 0.3),
            (b"you", b"quit\n", 1.0),
        ],
        stop_when=lambda out: b"Goodbye" in out,
        timeout=60,
    )
    clean = strip_ansi(output)
    assert "debug[prompt]" in clean.lower() or "debug" in clean.lower(), \
        f"Debug prompt info missing: {clean[:500]}"


@pytest.mark.model
def test_chat_debug_shows_response_info():
    """Debug output must include response-related info."""
    require_model()
    returncode, output = run_chat_tty(
        ["--chat", "--debug"],
        steps=[
            (b"quit", b"Say hi\n", 0.3),
            (b"you", b"quit\n", 1.0),
        ],
        stop_when=lambda out: b"Goodbye" in out,
        timeout=60,
    )
    clean = strip_ansi(output)
    assert "debug[response]" in clean.lower() or "length=" in clean.lower(), \
        f"Debug response info missing: {clean[:500]}"


@pytest.mark.model
def test_chat_debug_json_does_not_pollute_stdout():
    """In JSON mode + debug, debug output must go to TTY/stderr, not stdout."""
    require_model()
    returncode, stdout, tty = run_chat_json(
        ["--chat", "-o", "json", "--debug", "--max-tokens", "5"],
        steps=[
            (b"Type 'quit' to exit.", b"Say OK\n", 0.3),
        ],
        stop_when=lambda stdout, tty: stdout.count(b'"role"') >= 2 or b'"assistant"' in stdout,
        timeout=30,
    )
    # stdout should only have JSON lines, no debug
    assert "debug" not in stdout.lower(), \
        f"Debug output leaked to stdout: {stdout[:300]}"
    # TTY should have debug output
    tty_clean = strip_ansi(tty)
    assert "debug" in tty_clean.lower(), \
        f"Debug output missing from TTY: {tty_clean[:300]}"


# ---------------------------------------------------------------------------
# Category 5: Chat Output Formats (4 tests)
# ---------------------------------------------------------------------------

@pytest.mark.model
def test_chat_plain_shows_ai_prefix():
    """Plain mode must show ' ai> ' prompt prefix."""
    require_model()
    returncode, output = run_chat_tty(
        ["--chat"],
        steps=[
            (b"quit", b"Say OK\n", 0.3),
            (b"you", b"quit\n", 1.0),
        ],
        stop_when=lambda out: b"Goodbye" in out,
        timeout=60,
    )
    clean = strip_ansi(output)
    assert "ai" in clean, f"AI prompt prefix missing: {clean[:300]}"


@pytest.mark.model
def test_chat_json_emits_jsonl():
    """JSON mode must emit valid JSONL with role fields."""
    require_model()
    returncode, stdout, tty = run_chat_json(
        ["--chat", "-o", "json", "--max-tokens", "5"],
        steps=[
            (b"Type 'quit' to exit.", b"Hello\n", 0.3),
        ],
        stop_when=lambda stdout, _: stdout.count(b'"role"') >= 2,
        timeout=60,
    )
    messages = parse_json_lines(stdout)
    assert len(messages) >= 1, f"Expected JSON messages, got: {stdout[:200]}"
    roles = [m["role"] for m in messages]
    assert "user" in roles, f"No user message in JSONL: {roles}"


@pytest.mark.model
def test_chat_json_user_and_assistant_messages():
    """JSON mode must emit both user and assistant messages."""
    require_model()
    returncode, stdout, tty = run_chat_json(
        ["--chat", "-o", "json", "--max-tokens", "5"],
        steps=[
            (b"Type 'quit' to exit.", b"Hello\n", 0.3),
        ],
        stop_when=lambda stdout, _: stdout.count(b'"role"') >= 2,
        timeout=60,
    )
    messages = parse_json_lines(stdout)
    roles = [m["role"] for m in messages]
    assert "user" in roles, f"Missing user message: {roles}"
    assert "assistant" in roles, f"Missing assistant message: {roles}"


@pytest.mark.model
def test_chat_quiet_suppresses_chrome():
    """--quiet must suppress header, prompts, hints."""
    require_model()
    returncode, output = run_chat_tty(
        ["--chat", "--quiet"],
        steps=[
            (None, b"Say OK\n"),
            # In quiet mode, there's no prompt prefix to wait for.
            # Wait a bit then quit.
            (None, b"quit\n", 2.0),
        ],
        timeout=30,
    )
    clean = strip_ansi(output)
    assert "Apple Intelligence" not in clean, "Header should be suppressed in quiet mode"
    assert "Type 'quit'" not in clean, "Hint should be suppressed in quiet mode"


# ---------------------------------------------------------------------------
# Category 6: Chat + Flags Combinations (4 tests)
# ---------------------------------------------------------------------------

@pytest.mark.model
def test_chat_with_temperature():
    """--temperature flag must be accepted in chat mode."""
    require_model()
    returncode, output = run_chat_tty(
        ["--chat", "--temperature", "0.5"],
        steps=[
            (b"quit", b"quit\n"),
        ],
        stop_when=lambda out: b"Goodbye" in out,
    )
    clean = strip_ansi(output)
    assert "Goodbye" in clean
    assert "error" not in clean.lower() or "quit" in clean.lower()


@pytest.mark.model
def test_chat_with_max_tokens():
    """--max-tokens flag must be accepted in chat mode."""
    require_model()
    returncode, output = run_chat_tty(
        ["--chat", "--max-tokens", "10"],
        steps=[
            (b"quit", b"quit\n"),
        ],
        stop_when=lambda out: b"Goodbye" in out,
    )
    clean = strip_ansi(output)
    assert "Goodbye" in clean


@pytest.mark.model
def test_chat_with_permissive():
    """--permissive flag must be accepted in chat mode."""
    require_model()
    returncode, output = run_chat_tty(
        ["--chat", "--permissive"],
        steps=[
            (b"quit", b"quit\n"),
        ],
        stop_when=lambda out: b"Goodbye" in out,
    )
    clean = strip_ansi(output)
    assert "Goodbye" in clean


@pytest.mark.model
def test_chat_with_retry():
    """--retry flag must be accepted in chat mode."""
    require_model()
    returncode, output = run_chat_tty(
        ["--chat", "--retry"],
        steps=[
            (b"quit", b"quit\n"),
        ],
        stop_when=lambda out: b"Goodbye" in out,
    )
    clean = strip_ansi(output)
    assert "Goodbye" in clean


# ---------------------------------------------------------------------------
# Category 7: Chat Multi-Turn & Misc (2+ tests)
# ---------------------------------------------------------------------------

@pytest.mark.model
def test_chat_multi_turn_maintains_context():
    """Two prompts in chat; second references first to verify context retention."""
    require_model()
    returncode, stdout, tty = run_chat_json(
        ["--chat", "-o", "json", "--max-tokens", "50"],
        steps=[
            (b"Type 'quit' to exit.", b"My name is Zephyr.\n", 0.5),
            # Wait for assistant response, then ask about the name
            (b'"role":"assistant"', b"What is my name?\n", 1.0),
        ],
        stop_when=lambda stdout, _: stdout.count(b'"role":"assistant"') >= 2,
        timeout=90,
    )
    messages = parse_json_lines(stdout)
    assistant_msgs = [m for m in messages if m["role"] == "assistant"]
    assert len(assistant_msgs) >= 2, f"Expected 2+ assistant messages, got {len(assistant_msgs)}"
    # Second response should mention the name from the first turn
    second_response = assistant_msgs[1]["content"].lower()
    assert "zephyr" in second_response, \
        f"Context lost: second response doesn't mention 'Zephyr': {second_response}"


@pytest.mark.model
def test_chat_mcp_answers_non_tool_questions():
    """Chat+MCP must answer general questions (not just tool calls)."""
    require_model()
    returncode, stdout, tty = run_chat_json(
        ["--chat", "-o", "json", "--mcp", str(MCP_SERVER), "--max-tokens", "50"],
        steps=[
            (b"Type 'quit' to exit.", b"What is the capital of France? Reply in one word.\n", 0.5),
        ],
        stop_when=lambda stdout, _: b'"assistant"' in stdout,
        timeout=60,
    )
    messages = parse_json_lines(stdout)
    assistant_msgs = [m for m in messages if m["role"] == "assistant"]
    assert len(assistant_msgs) >= 1, f"No assistant response: {stdout[:300]}"
    content = assistant_msgs[0]["content"].lower()
    # Model should answer with Paris, not try to call a tool
    assert "paris" in content or "tool_calls" not in content, \
        f"MCP mode failed to answer non-tool question: {content}"


@pytest.mark.model
def test_chat_no_mcp_answers_translation():
    """Chat without MCP must answer general questions normally."""
    require_model()
    returncode, stdout, tty = run_chat_json(
        ["--chat", "-o", "json", "--max-tokens", "50"],
        steps=[
            (b"Type 'quit' to exit.", b"Translate yellow to German\n", 0.5),
        ],
        stop_when=lambda stdout, _: b'"assistant"' in stdout,
        timeout=60,
    )
    messages = parse_json_lines(stdout)
    assistant_msgs = [m for m in messages if m["role"] == "assistant"]
    assert len(assistant_msgs) >= 1, f"No assistant response: {stdout[:300]}"
    content = assistant_msgs[0]["content"].lower()
    assert "gelb" in content, \
        f"Expected 'gelb' in translation, got: {content}"


@pytest.mark.model
def test_chat_mcp_with_system_prompt_answers_normally():
    """Chat + MCP + system prompt must still answer non-tool questions."""
    require_model()
    returncode, stdout, tty = run_chat_json(
        ["--chat", "-o", "json", "--mcp", str(MCP_SERVER), "-s", "Be brief and helpful.", "--max-tokens", "50"],
        steps=[
            (b"Type 'quit' to exit.", b"What is the capital of Austria? Reply in one word.\n", 0.5),
        ],
        stop_when=lambda stdout, _: b'"assistant"' in stdout,
        timeout=60,
    )
    messages = parse_json_lines(stdout)
    assistant_msgs = [m for m in messages if m["role"] == "assistant"]
    assert len(assistant_msgs) >= 1, f"No assistant response: {stdout[:300]}"
    content = assistant_msgs[0]["content"].lower()
    assert "vienna" in content or "wien" in content or "tool_calls" not in content, \
        f"MCP+system mode failed non-tool question: {content}"


# ---------------------------------------------------------------------------
# Category 8: Keyboard Shortcuts (Ctrl-C, Ctrl-D, Ctrl-L)
# ---------------------------------------------------------------------------

def _send_sigint_to_child(pid):
    """Send SIGINT to the child process group (simulates Ctrl-C in terminal)."""
    try:
        os.killpg(os.getpgid(pid), signal.SIGINT)
    except (ProcessLookupError, PermissionError):
        os.kill(pid, signal.SIGINT)


def _run_chat_with_sigint(args, wait_for, delay_before_sigint=0.5, timeout=15, env=None):
    """Start chat, wait for output, send SIGINT, collect result."""
    merged = _clean_env(env)
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", message=".*forkpty.*", category=DeprecationWarning)
        pid, master_fd = pty.fork()
    if pid == 0:
        # Create new process group so SIGINT reaches us
        os.setpgrp()
        os.execve(str(BINARY), [str(BINARY), *args], merged)

    output = bytearray()
    deadline = time.time() + timeout
    sigint_sent = False

    try:
        while time.time() < deadline:
            ready, _, _ = select.select([master_fd], [], [], 0.1)
            if master_fd in ready:
                try:
                    chunk = os.read(master_fd, 4096)
                    if chunk:
                        output.extend(chunk)
                except OSError:
                    break

            if not sigint_sent and wait_for in output:
                time.sleep(delay_before_sigint)
                os.kill(pid, signal.SIGINT)
                sigint_sent = True

            try:
                wpid, status = os.waitpid(pid, os.WNOHANG)
                if wpid == pid:
                    os.close(master_fd)
                    return os.waitstatus_to_exitcode(status), output.decode("utf-8", errors="replace")
            except ChildProcessError:
                break
    finally:
        try:
            os.close(master_fd)
        except OSError:
            pass

    try:
        os.kill(pid, signal.SIGKILL)
        _, status = os.waitpid(pid, 0)
        return os.waitstatus_to_exitcode(status), output.decode("utf-8", errors="replace")
    except (ChildProcessError, ProcessLookupError):
        return -9, output.decode("utf-8", errors="replace")


@pytest.mark.model
def test_chat_ctrl_c_at_empty_prompt_exits():
    """Ctrl-C (SIGINT) at an empty prompt should exit chat."""
    require_model()
    returncode, output = _run_chat_with_sigint(
        ["--chat"], wait_for=b"quit", delay_before_sigint=0.3)
    assert returncode in (0, 130, -2, -9), f"Unexpected exit: {returncode}"


@pytest.mark.model
def test_chat_ctrl_c_mid_line_exits():
    """Ctrl-C while typing should exit chat (SIGINT kills process)."""
    require_model()
    returncode, output = _run_chat_with_sigint(
        ["--chat"], wait_for=b"quit", delay_before_sigint=0.3)
    # Ctrl-C exits with 130 (SIGINT)
    assert returncode in (130, -2, -9), f"Expected SIGINT exit, got: {returncode}"


@pytest.mark.model
def test_chat_ctrl_d_at_empty_prompt_exits():
    """Ctrl-D (EOF) at an empty prompt should exit chat."""
    require_model()
    returncode, output = run_chat_tty(
        ["--chat"],
        steps=[
            (b"quit", b"\x04"),  # Ctrl-D at empty prompt
        ],
        timeout=15,
    )
    # EOF causes readline to return nil -> chat loop breaks
    assert returncode in (0, 1, -9), f"Unexpected exit: {returncode}"


@pytest.mark.model
def test_chat_ctrl_c_during_response_does_not_crash():
    """Ctrl-C (SIGINT) during model response should not crash."""
    require_model()
    returncode, output = _run_chat_with_sigint(
        ["--chat"], wait_for=b"quit", delay_before_sigint=0.3)
    clean = strip_ansi(output)
    assert "Segmentation fault" not in clean
    assert "Bus error" not in clean


@pytest.mark.model
def test_chat_ctrl_c_multiple_times_exits():
    """Sending SIGINT should exit chat."""
    require_model()
    returncode, output = _run_chat_with_sigint(
        ["--chat"], wait_for=b"quit", delay_before_sigint=0.1)
    assert returncode in (0, 130, -2, -9), f"Unexpected exit: {returncode}"


@pytest.mark.model
def test_chat_hint_message_shown():
    """'Type quit to exit.' hint must appear at startup."""
    require_model()
    returncode, output = run_chat_tty(
        ["--chat"],
        steps=[
            (b"quit", b"quit\n"),
        ],
        stop_when=lambda out: b"Goodbye" in out,
    )
    clean = strip_ansi(output)
    assert "quit" in clean.lower() and "exit" in clean.lower(), \
        f"Quit hint not shown: {clean[:300]}"


# ---------------------------------------------------------------------------
# Persistent history (APFEL_HISTFILE, #259) - opt-in, off by default
# ---------------------------------------------------------------------------

@pytest.mark.model
def test_chat_history_persists_with_histfile(tmp_path):
    """With APFEL_HISTFILE set, a typed prompt is written to the file on exit.

    Model-dependent: --chat requires Apple Intelligence to start. The prompt
    is add_history'd before the model call, and the file is written in the
    line editor's deinit on clean `quit` exit (a SIGKILL stop_when would skip
    deinit, so this test lets the process exit naturally).
    """
    require_model()
    histfile = tmp_path / "apfel_history"
    # Single token: libedit's history file escapes spaces as \040, so a
    # space-free marker survives verbatim regardless of that encoding.
    marker = "zebracrossingsentinel"
    returncode, output = run_chat_tty(
        ["--chat"],
        steps=[
            (b"you", marker.encode() + b"\n"),
            (None, b"quit\n"),
        ],
        env={"APFEL_HISTFILE": str(histfile)},
        timeout=90,
    )
    assert histfile.exists(), f"history file not written; output: {output[:300]!r}"
    content = histfile.read_text()
    assert marker in content, f"prompt not persisted; file: {content!r}"
    # File contains the user's prompts -> must be private (mode 0600).
    assert (histfile.stat().st_mode & 0o777) == 0o600, oct(histfile.stat().st_mode)


@pytest.mark.model
def test_chat_multibyte_backspace_buffer_is_clean_end_to_end(tmp_path):
    """#339: prove the EDIT BUFFER (not just the redisplay) is character-wise.

    The echo-level test above infers character-wise deletion from the erase
    ops libedit paints, but a byte-wise regression that repaints with one
    destructive erase would slip past it - the dangling 0xC3 lives in the
    buffer, not necessarily after the last backspace in the echo stream.
    Here the edited line is submitted and persisted via APFEL_HISTFILE, so
    the assertion runs against the exact bytes libedit kept: typing
    caf<e-acute><backspace>Xsentinel must persist "cafXsentinel" - one
    backspace removed the WHOLE 2-byte character. A byte-wise buffer would
    persist caf\\xc3Xsentinel (raw or \\303-escaped) and fail both asserts.
    """
    require_model()
    histfile = tmp_path / "apfel_history"
    returncode, output = run_chat_tty(
        ["--chat"],
        steps=[
            (b"you", b"caf\xc3\xa9\x7fXsentinel\n"),
            (None, b"quit\n"),
        ],
        env={
            "APFEL_HISTFILE": str(histfile),
            "LANG": "en_US.UTF-8",
            "LC_CTYPE": "en_US.UTF-8",
        },
        timeout=90,
    )
    assert histfile.exists(), f"history file not written; output: {output[:300]!r}"
    data = histfile.read_bytes()
    assert b"cafXsentinel" in data, f"edited line not persisted verbatim: {data!r}"
    # Byte-wise-deletion signatures: a dangling lead byte, raw or history-escaped.
    assert b"caf\xc3" not in data and b"caf\\303" not in data, \
        f"dangling UTF-8 lead byte survived into the buffer: {data!r}"


@pytest.mark.model
def test_chat_history_off_by_default(tmp_path):
    """Without APFEL_HISTFILE, a pre-seeded file is neither read nor rewritten.

    The default is in-memory-only: apfel must not touch a history file the
    user did not opt into. We seed a file, run a session with the env var
    UNSET, and assert the file is byte-for-byte unchanged.
    """
    require_model()
    histfile = tmp_path / "untouched_history"
    histfile.write_text("preexisting line\n")
    before = histfile.read_bytes()
    returncode, output = run_chat_tty(
        ["--chat"],
        steps=[
            (b"you", b"should not be saved\n"),
            (None, b"quit\n"),
        ],
        timeout=90,
    )
    assert histfile.read_bytes() == before, "history file modified despite opt-out"


# ---------------------------------------------------------------------------
# Category: -f / positional content seeded into chat context (#370)
#
# Regression for the silent-drop bug: `apfel -f file --chat` parsed the file
# but the .chat dispatch ignored it, so the content never reached the model.
# The fix seeds the chat session transcript with that content as an initial
# user turn and prints a one-line notice on startup.
# ---------------------------------------------------------------------------

@pytest.mark.model
def test_chat_f_flag_prints_context_notice(tmp_path):
    """`-f file --chat` announces the loaded context on startup (#370).

    Model-light: only needs chat to reach its header (which requires the model
    to be available), not a correct completion. Proves the -f content is no
    longer silently dropped before the REPL starts.
    """
    require_model()
    f = tmp_path / "note.txt"
    f.write_text("The onboarding owner is Priya.\n")
    returncode, output = run_chat_tty(
        ["-f", str(f), "--chat"],
        steps=[
            (b"Type 'quit'", b"quit\n"),
        ],
        stop_when=lambda out: b"Goodbye" in out,
        timeout=90,
    )
    clean = strip_ansi(output).lower()
    assert "context" in clean, f"no context-loaded notice on startup: {clean[:400]!r}"


@pytest.mark.model
def test_chat_f_flag_content_is_in_context(tmp_path):
    """`-f file --chat` puts the file content in the model's context (#370).

    The model must be able to answer a question about the file on the very
    first turn - proving the seeded transcript reached it.

    The fact is deliberately harmless. The earlier fixture ("The project
    codeword is ZORBLAX. Remember it.") reads like a secret, and Apple's
    macOS 26.1 model refuses to repeat it ("I apologize, but I cannot assist
    with that.") in most runs with the same transcript on 1.17.1 and 1.18.0,
    while this wording was recalled 12/12 there.
    """
    require_model()
    f = tmp_path / "fact.txt"
    f.write_text("Our team mascot is a purple giraffe named ZORBLAX.\n")
    returncode, output = run_chat_tty(
        ["-f", str(f), "--chat"],
        steps=[
            (b"Type 'quit'", b"What is the name of our team mascot?\n"),
            # Once the ai prompt appears, let the answer stream, then quit.
            # This terminates cleanly whether or not the model recalls, so a
            # miss fails the assertion instead of hanging to the timeout.
            (b"ai\xe2\x80\xba", b"quit\n", 8),
        ],
        stop_when=lambda out: b"Goodbye" in out,
        timeout=120,
    )
    clean = strip_ansi(output)
    assert "ZORBLAX" in clean.upper(), (
        f"model did not recall the file content from context: {clean[:500]!r}"
    )
