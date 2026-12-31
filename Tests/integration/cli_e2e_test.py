"""
apfel Integration Tests — CLI E2E

Exercises the release binary as a real UNIX tool:
- help/version/exit codes
- ANSI vs NO_COLOR under a TTY
- direct prompt, piped stdin, streaming, and quiet JSON output

Run via `make test` (or `python3 -m pytest Tests/integration/`) after the
release binary has been built.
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
ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


def run_cli(args, input_text=None, env=None, timeout=60):
    merged_env = os.environ.copy()
    for key in [
        "NO_COLOR",
        "APFEL_SYSTEM_PROMPT",
        "APFEL_HOST",
        "APFEL_PORT",
        "APFEL_TEMPERATURE",
        "APFEL_MAX_TOKENS",
    ]:
        merged_env.pop(key, None)
    if env:
        merged_env.update(env)
    return subprocess.run(
        [str(BINARY), *args],
        input=input_text,
        text=True,
        capture_output=True,
        env=merged_env,
        timeout=timeout,
    )


def run_cli_bytes(args, input_bytes, env=None, timeout=60):
    """Like run_cli but pipes raw bytes (no text encoding)."""
    merged_env = os.environ.copy()
    for key in [
        "NO_COLOR",
        "APFEL_SYSTEM_PROMPT",
        "APFEL_HOST",
        "APFEL_PORT",
        "APFEL_TEMPERATURE",
        "APFEL_MAX_TOKENS",
    ]:
        merged_env.pop(key, None)
    if env:
        merged_env.update(env)
    return subprocess.run(
        [str(BINARY), *args],
        input=input_bytes,
        capture_output=True,
        env=merged_env,
        timeout=timeout,
    )


def run_cli_tty(args, env=None, timeout=30):
    merged_env = os.environ.copy()
    for key in [
        "NO_COLOR",
        "APFEL_SYSTEM_PROMPT",
        "APFEL_HOST",
        "APFEL_PORT",
        "APFEL_TEMPERATURE",
        "APFEL_MAX_TOKENS",
    ]:
        merged_env.pop(key, None)
    if env:
        merged_env.update(env)

    master_fd, slave_fd = pty.openpty()
    proc = subprocess.Popen(
        [str(BINARY), *args],
        stdin=slave_fd,
        stdout=slave_fd,
        stderr=slave_fd,
        env=merged_env,
        close_fds=True,
    )
    os.close(slave_fd)

    output = bytearray()
    deadline = time.time() + timeout
    try:
        while True:
            if time.time() > deadline:
                proc.kill()
                raise TimeoutError(f"Timed out waiting for {' '.join(args)}")

            ready, _, _ = select.select([master_fd], [], [], 0.1)
            if master_fd in ready:
                try:
                    chunk = os.read(master_fd, 4096)
                except OSError:
                    break
                if not chunk:
                    break
                output.extend(chunk)

            if proc.poll() is not None and master_fd not in ready:
                break
    finally:
        os.close(master_fd)

    proc.wait(timeout=max(1, int(deadline - time.time())))
    return proc.returncode, output.decode("utf-8", errors="replace")


def run_cli_chat_json(args, steps, env=None, timeout=60, stop_when=None):
    merged_env = os.environ.copy()
    for key in [
        "NO_COLOR",
        "APFEL_SYSTEM_PROMPT",
        "APFEL_HOST",
        "APFEL_PORT",
        "APFEL_TEMPERATURE",
        "APFEL_MAX_TOKENS",
    ]:
        merged_env.pop(key, None)
    if env:
        merged_env.update(env)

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
        os.execve(str(BINARY), [str(BINARY), *args], merged_env)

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
                raise TimeoutError(f"Timed out waiting for {' '.join(args)}")

            if pending_steps:
                step = pending_steps[0]
                if len(step) == 2:
                    wait_for, data = step
                    delay = 0
                else:
                    wait_for, data, delay = step
                haystacks = (stdout_output, tty_output)
                if wait_for is None or any(wait_for in output for output in haystacks):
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

            waited_pid, status = os.waitpid(pid, os.WNOHANG)
            if waited_pid == pid and not ready:
                exit_status = status
                break
    finally:
        os.close(master_fd)
        os.close(stdout_read_fd)

    if exit_status is None:
        _, exit_status = os.waitpid(pid, 0)

    return (
        os.waitstatus_to_exitcode(exit_status),
        stdout_output.decode("utf-8", errors="replace"),
        tty_output.decode("utf-8", errors="replace"),
    )


def run_cli_chat_tty(args, steps, env=None, timeout=60, stop_when=None):
    merged_env = os.environ.copy()
    for key in [
        "NO_COLOR",
        "APFEL_SYSTEM_PROMPT",
        "APFEL_HOST",
        "APFEL_PORT",
        "APFEL_TEMPERATURE",
        "APFEL_MAX_TOKENS",
    ]:
        merged_env.pop(key, None)
    if env:
        merged_env.update(env)

    with warnings.catch_warnings():
        warnings.filterwarnings(
            "ignore",
            message="This process .* use of forkpty\\(\\) may lead to deadlocks in the child\\.",
            category=DeprecationWarning,
        )
        pid, master_fd = pty.fork()
    if pid == 0:
        os.execve(str(BINARY), [str(BINARY), *args], merged_env)

    output = bytearray()
    deadline = time.time() + timeout
    pending_steps = list(steps)
    exit_status = None

    try:
        while True:
            if time.time() > deadline:
                os.kill(pid, signal.SIGKILL)
                os.waitpid(pid, 0)
                raise TimeoutError(f"Timed out waiting for {' '.join(args)}")

            if pending_steps:
                step = pending_steps[0]
                if len(step) == 2:
                    wait_for, data = step
                    delay = 0
                else:
                    wait_for, data, delay = step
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

            waited_pid, status = os.waitpid(pid, os.WNOHANG)
            if waited_pid == pid and master_fd not in ready:
                exit_status = status
                break
    finally:
        os.close(master_fd)

    if exit_status is None:
        _, exit_status = os.waitpid(pid, 0)

    return os.waitstatus_to_exitcode(exit_status), output.decode("utf-8", errors="replace")


def parse_json_lines(text):
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def parse_json_lines_from_output(text):
    return [json.loads(line) for line in text.splitlines() if line.lstrip().startswith("{")]


# Shared model gate lives in conftest.py (#266 semantics, was duplicated
# per suite file).
from conftest import GUARDRAIL_SEEDS, model_available, require_model  # noqa: E402,F401


def test_release_binary_exists():
    assert BINARY.exists(), f"Expected release binary at {BINARY}"


def test_help_exit_success():
    result = run_cli(["--help"])
    assert result.returncode == 0
    assert "USAGE:" in result.stdout


def test_version_exit_success():
    result = run_cli(["--version"])
    assert result.returncode == 0
    assert result.stdout.startswith("apfel v")


def test_count_tokens_in_help():
    result = run_cli(["--help"])
    assert result.returncode == 0
    assert "--count-tokens" in result.stdout
    assert "--strict" in result.stdout


# --- Shell completions (#259) ------------------------------------------------

def test_completions_zsh_exit_and_content():
    """`apfel completions zsh` exits 0 and prints a zsh completion script."""
    result = run_cli(["completions", "zsh"], timeout=15)
    assert result.returncode == 0, f"stderr: {result.stderr}"
    assert result.stdout.startswith("#compdef apfel"), result.stdout[:80]
    assert "--context-strategy" in result.stdout
    assert "newest-first" in result.stdout


def test_completions_bash_and_fish_content():
    bash = run_cli(["completions", "bash"], timeout=15)
    assert bash.returncode == 0
    assert "complete -F _apfel apfel" in bash.stdout
    fish = run_cli(["completions", "fish"], timeout=15)
    assert fish.returncode == 0
    assert "complete -c apfel" in fish.stdout


def test_completions_missing_shell_is_usage_error():
    result = run_cli(["completions"], timeout=15)
    assert result.returncode == 2
    assert "shell" in result.stderr.lower()


def test_completions_bad_shell_is_usage_error():
    result = run_cli(["completions", "powershell"], timeout=15)
    assert result.returncode == 2


def test_completions_in_help():
    result = run_cli(["--help"])
    assert result.returncode == 0
    assert "completions" in result.stdout


# ---------------------------------------------------------------------------
# Silent-drop guard (#370 audit): input-ignoring modes reject input they would
# otherwise discard. Model-free - all exit at validation before the model.
# ---------------------------------------------------------------------------

def test_serve_rejects_positional_prompt():
    result = run_cli(["--serve", "hello"], timeout=15)
    assert result.returncode == 2
    assert "does not accept" in result.stderr.lower()
    assert "positional prompt" in result.stderr.lower()


def test_serve_rejects_system_prompt():
    result = run_cli(["--serve", "-s", "be terse"], timeout=15)
    assert result.returncode == 2
    assert "system" in result.stderr.lower()


def test_serve_rejects_generation_flag():
    result = run_cli(["--serve", "--temperature", "0.5"], timeout=15)
    assert result.returncode == 2
    assert "temperature" in result.stderr.lower()


def test_benchmark_rejects_positional_prompt():
    result = run_cli(["--benchmark", "hello"], timeout=15)
    assert result.returncode == 2
    assert "does not accept" in result.stderr.lower()


def test_model_info_rejects_tuning_flag():
    result = run_cli(["--model-info", "--seed", "3"], timeout=15)
    assert result.returncode == 2
    assert "seed" in result.stderr.lower()


def test_env_prompt_defaults_do_not_block_input_ignoring_modes():
    """Exported APFEL_* prompt defaults must not turn --model-info / --serve into
    a usage error (#496). The flag form is rejected (tests above); the env form
    is a standing default for prompt modes and is dropped with a warning.
    --model-info runs validate() and exits 0 with or without the model."""
    result = run_cli(
        ["--model-info"],
        env={"APFEL_CONTEXT_OUTPUT_RESERVE": "1024", "APFEL_TEMPERATURE": "0.7"},
        timeout=20,
    )
    assert result.returncode == 0, result.stderr
    assert "does not accept" not in result.stderr.lower()
    assert "ignoring apfel_context_output_reserve" in result.stderr.lower()
    assert "ignoring apfel_temperature" in result.stderr.lower()
    assert "--model-info" in result.stderr


def test_context_status_rejected_outside_chat():
    result = run_cli(["--context-status", "hi"], timeout=15)
    assert result.returncode == 2
    assert "context-status" in result.stderr.lower()


def test_serve_still_accepts_server_flags():
    # --permissive is consumed by the server, so it must NOT be rejected.
    # --help short-circuits before the server binds a port.
    result = run_cli(["--serve", "--permissive", "--help"], timeout=15)
    assert result.returncode == 0


def test_committed_completion_files_match_binary():
    """The checked-in completions/apfel.{bash,zsh,fish} must match the binary.

    Packagers install the committed files; if the generator changes, they must
    be regenerated (`apfel completions <shell> > completions/apfel.<shell>`).
    """
    for shell in ("bash", "zsh", "fish"):
        committed = (ROOT / "completions" / f"apfel.{shell}").read_text()
        generated = run_cli(["completions", shell], timeout=15).stdout
        assert committed == generated, (
            f"completions/apfel.{shell} is stale; regenerate it from the binary"
        )


def test_count_tokens_json_shape():
    """--count-tokens -o json returns the documented breakdown (model-free)."""
    result = run_cli(["--count-tokens", "-o", "json", "hello"], timeout=30)
    assert result.returncode == 0, f"stderr: {result.stderr}"
    import json
    data = json.loads(result.stdout.strip())
    for key in (
        "prompt_tokens", "system_tokens", "file_tokens", "mcp_tool_tokens",
        "total", "budget", "output_reserve", "fits", "approximate", "context_size",
    ):
        assert key in data, f"missing key {key!r} in {data}"
    assert isinstance(data["file_tokens"], list)
    assert isinstance(data["fits"], bool)


def test_count_tokens_fallback_warning_names_real_reason():
    """#315: when --count-tokens falls back to chars/4, the stderr warning
    must name the actual cause. On macOS < 26.4 the tokenizer API does not
    exist at runtime, so the warning must say so - not falsely claim
    "Apple Intelligence unavailable" while generation works fine.
    Model-free: asserts against the host OS version, not model output."""
    import platform
    result = run_cli(["--count-tokens", "-o", "json", "hello"], timeout=30)
    assert result.returncode == 0, f"stderr: {result.stderr}"
    data = json.loads(result.stdout.strip())
    mac_ver = tuple(int(x) for x in platform.mac_ver()[0].split(".")[:2])
    if mac_ver < (26, 4):
        assert data["approximate"] is True
        assert "token count is approximate" in result.stderr
        assert "macOS 26.4" in result.stderr, (
            f"warning must name the OS requirement (#315): {result.stderr!r}"
        )
        assert "Apple Intelligence unavailable" not in result.stderr, (
            f"warning must not blame Apple Intelligence for a missing OS API "
            f"(#315): {result.stderr!r}"
        )
    elif "token count is approximate" in result.stderr:
        # OS supports the API: the only truthful fallback reason left is
        # genuine model unavailability.
        assert data["approximate"] is True
        assert "Apple Intelligence unavailable" in result.stderr, (
            f"unexpected fallback reason on macOS >= 26.4: {result.stderr!r}"
        )
    else:
        assert data["approximate"] is False


def test_count_tokens_strict_exit_over_budget():
    """--strict exits 4 when input exceeds the token budget.
    50 000 x's ≈ 6 200 real tokens (measured: 20 000 x's → 2 508 tokens),
    safely above the 3 584-token budget regardless of tokenizer path.
    """
    huge = "x" * 50000
    result = run_cli(["--count-tokens", "--strict", huge], timeout=30)
    assert result.returncode == 4, f"expected exit 4, got {result.returncode}: {result.stderr}"


@pytest.mark.model
def test_count_tokens_mcp_total_includes_prompt():
    """#399: --count-tokens --mcp must include the prompt in `total`.

    A longer prompt must produce a larger total. Before the fix, the MCP
    branch of countTokens() skipped sessionInputEntries(), so `total`
    was constant regardless of prompt length.
    """
    mcp_server = str(ROOT / "mcp" / "calculator" / "server.py")
    short = run_cli(
        ["--count-tokens", "-o", "json", "--mcp", mcp_server, "hello"],
        timeout=60,
    )
    assert short.returncode == 0, f"short stderr: {short.stderr}"
    long_prompt = "hello " * 100
    long = run_cli(
        ["--count-tokens", "-o", "json", "--mcp", mcp_server, long_prompt],
        timeout=60,
    )
    assert long.returncode == 0, f"long stderr: {long.stderr}"
    short_data = json.loads(short.stdout.strip())
    long_data = json.loads(long.stdout.strip())
    assert long_data["total"] > short_data["total"], (
        f"total must grow with prompt length: short={short_data['total']}, "
        f"long={long_data['total']}"
    )


@pytest.mark.model
def test_count_tokens_mcp_total_equals_plain_plus_tools():
    """#399: total with --mcp must equal the plain total plus mcp_tool_tokens.

    This arithmetic relationship proves the prompt is counted in both paths
    and the tool-token subtraction is consistent.
    """
    mcp_server = str(ROOT / "mcp" / "calculator" / "server.py")
    prompt = "what is 2 + 2"
    mcp_result = run_cli(
        ["--count-tokens", "-o", "json", "--mcp", mcp_server, prompt],
        timeout=60,
    )
    assert mcp_result.returncode == 0, f"mcp stderr: {mcp_result.stderr}"
    plain_result = run_cli(
        ["--count-tokens", "-o", "json", prompt],
        timeout=60,
    )
    assert plain_result.returncode == 0, f"plain stderr: {plain_result.stderr}"
    mcp_data = json.loads(mcp_result.stdout.strip())
    plain_data = json.loads(plain_result.stdout.strip())
    expected = plain_data["total"] + mcp_data["mcp_tool_tokens"]
    assert mcp_data["total"] == expected, (
        f"mcp total ({mcp_data['total']}) != plain total ({plain_data['total']}) "
        f"+ mcp_tool_tokens ({mcp_data['mcp_tool_tokens']})"
    )


def test_invalid_flag_exit_code():
    result = run_cli(["--definitely-not-a-real-flag"])
    assert result.returncode == 2
    assert "unknown option" in result.stderr


def test_help_uses_ansi_under_tty():
    returncode, output = run_cli_tty(["--help"])
    assert returncode == 0
    assert ANSI_RE.search(output), output


def test_no_color_disables_ansi_under_tty():
    returncode, output = run_cli_tty(["--help"], env={"NO_COLOR": "1"})
    assert returncode == 0
    assert not ANSI_RE.search(output), output


def test_empty_no_color_still_colors_under_tty():
    """#258: NO_COLOR="" (empty) must NOT disable color."""
    returncode, output = run_cli_tty(["--help"], env={"NO_COLOR": ""})
    assert returncode == 0
    assert ANSI_RE.search(output), output


def _run_split_tty(args, env=None, timeout=30):
    """Run the binary with stdout on a pty (a TTY) but stderr on a plain pipe.

    Reproduces the `apfel ... 2>err.log` case from a terminal: stdout is a
    terminal, stderr is redirected. Returns (returncode, stderr_bytes).
    """
    merged_env = os.environ.copy()
    for key in ["NO_COLOR", "APFEL_SYSTEM_PROMPT", "APFEL_HOST",
                "APFEL_PORT", "APFEL_TEMPERATURE", "APFEL_MAX_TOKENS"]:
        merged_env.pop(key, None)
    if env:
        merged_env.update(env)

    stdout_master, stdout_slave = pty.openpty()
    err_read, err_write = os.pipe()
    proc = subprocess.Popen(
        [str(BINARY), *args],
        stdin=stdout_slave, stdout=stdout_slave, stderr=err_write,
        env=merged_env, close_fds=True,
    )
    os.close(stdout_slave)
    os.close(err_write)
    err = bytearray()
    deadline = time.time() + timeout
    while True:
        if time.time() > deadline:
            proc.kill()
            raise TimeoutError(f"Timed out waiting for {' '.join(args)}")
        try:
            chunk = os.read(err_read, 4096)
        except OSError:
            break
        if not chunk:
            break
        err.extend(chunk)
    os.close(err_read)
    os.close(stdout_master)
    proc.wait(timeout=max(1, int(deadline - time.time())))
    return proc.returncode, bytes(err)


def test_redirected_stderr_has_no_ansi_when_stdout_is_tty():
    """#249: color must key off stderr's TTY-ness, not stdout's.

    With stdout on a terminal and stderr redirected, the error line must
    contain no ANSI escape bytes.
    """
    returncode, err = _run_split_tty(["--definitely-not-a-real-flag"])
    assert returncode == 2
    assert b"\x1b" not in err, err


def test_empty_stdin_usage_error_keeps_stdout_empty():
    """#250: usage-error exit (2) must not write usage to stdout."""
    result = run_cli([], input_text="")
    assert result.returncode == 2
    assert result.stdout == "", f"stdout should be empty on usage error, got: {result.stdout!r}"


def test_invalid_utf8_stdin_is_rejected():
    """#397: invalid UTF-8 on stdin must exit non-zero, not silently discard."""
    result = run_cli_bytes(
        ["--count-tokens", "-o", "json", "Question"],
        input_bytes=b"hello\xffworld",
    )
    assert result.returncode != 0, (
        f"expected non-zero exit for invalid UTF-8 stdin, got {result.returncode}"
    )
    stderr = result.stderr.decode(errors="replace")
    assert "empty" not in stderr.lower(), (
        f"stderr must not claim input was empty: {stderr!r}"
    )
    assert "utf-8" in stderr.lower() or "utf8" in stderr.lower(), (
        f"stderr should mention UTF-8: {stderr!r}"
    )


def test_invalid_utf8_stdin_messages_is_rejected():
    """#397: --messages - with non-UTF-8 stdin must exit 2."""
    result = run_cli_bytes(
        ["--messages", "-"],
        input_bytes=b'{"messages": [{"role":"user","content":"hi\xff"}]}',
    )
    assert result.returncode == 2, (
        f"expected exit 2 for non-UTF-8 --messages stdin, got {result.returncode}"
    )
    stderr = result.stderr.decode(errors="replace")
    assert "utf-8" in stderr.lower() or "utf8" in stderr.lower(), (
        f"stderr should mention UTF-8: {stderr!r}"
    )


def test_empty_stdin_still_hints():
    """#397: genuinely empty stdin still produces the existing hint."""
    result = run_cli(["Question"], input_text="")
    stderr = result.stderr
    assert "piped input was empty" in stderr, (
        f"empty stdin should still show the hint: {stderr!r}"
    )


def _run_no_args_tty_stdin(timeout=15):
    """No args with stdin on a pty (interactive TTY), stdout/stderr on pipes.

    Reproduces launching `apfel` with nothing to do at a terminal. Returns
    (returncode, stdout_bytes, stderr_bytes).
    """
    merged_env = os.environ.copy()
    for key in ["NO_COLOR", "APFEL_SYSTEM_PROMPT", "APFEL_HOST",
                "APFEL_PORT", "APFEL_TEMPERATURE", "APFEL_MAX_TOKENS"]:
        merged_env.pop(key, None)
    stdin_master, stdin_slave = pty.openpty()
    out_r, out_w = os.pipe()
    err_r, err_w = os.pipe()
    proc = subprocess.Popen(
        [str(BINARY)],
        stdin=stdin_slave, stdout=out_w, stderr=err_w,
        env=merged_env, close_fds=True,
    )
    os.close(stdin_slave)
    os.close(out_w)
    os.close(err_w)
    out = b"".join(iter(lambda: os.read(out_r, 4096), b""))
    err = b"".join(iter(lambda: os.read(err_r, 4096), b""))
    os.close(out_r)
    os.close(err_r)
    os.close(stdin_master)
    proc.wait(timeout=timeout)
    return proc.returncode, out, err


def test_no_args_tty_usage_goes_to_stderr():
    """#250: no-args at a terminal prints usage to stderr, not stdout, exit 2."""
    returncode, out, err = _run_no_args_tty_stdin()
    assert returncode == 2
    assert out == b"", f"stdout should be empty, got {out[:80]!r}"
    assert b"USAGE:" in err, err[:120]


def test_help_usage_goes_to_stdout():
    """#250: --help keeps usage on stdout and exits 0."""
    result = run_cli(["--help"])
    assert result.returncode == 0
    assert "USAGE:" in result.stdout
    assert result.stderr == "", f"--help should not write to stderr, got: {result.stderr!r}"


@pytest.mark.model
def test_quiet_json_prompt_output_is_machine_readable():
    require_model()
    result = run_cli(
        ["-q", "-o", "json", "What is 2+2? Reply with just the number."],
        timeout=90,
    )
    assert result.returncode == 0
    payload = json.loads(result.stdout)
    assert payload["model"] == "apple-foundationmodel"
    assert payload["content"].strip()
    assert result.stderr == ""


@pytest.mark.model
def test_piped_stdin_json_output_is_machine_readable():
    require_model()
    result = run_cli(
        ["-q", "-o", "json"],
        input_text="What is 2+2? Reply with just the number.",
        timeout=90,
    )
    assert result.returncode == 0
    payload = json.loads(result.stdout)
    assert payload["model"] == "apple-foundationmodel"
    assert payload["content"].strip()
    assert result.stderr == ""


@pytest.mark.model
def test_json_output_trailing_newline():
    """--json piped output ends with exactly one trailing newline (#259).

    Reverses the earlier GH-9 no-trailing-newline decision: a single final
    newline makes `read`-loop and `wc -l` consumption of JSON output work
    without an awkward last byte of `}`. Exactly one newline, never two.
    """
    require_model()
    result = run_cli(
        ["-q", "-o", "json", "What is 2+2? Reply with just the number."],
        timeout=90,
    )
    assert result.returncode == 0
    assert result.stdout.endswith("}\n"), (
        f"JSON stdout should end with '}}\\n': {result.stdout!r}"
    )
    assert not result.stdout.endswith("}\n\n"), (
        f"JSON stdout has a double trailing newline: {result.stdout!r}"
    )
    # Ensure the output is still valid JSON
    json.loads(result.stdout)


def test_count_tokens_json_trailing_newline():
    """--count-tokens -o json output ends with a single trailing newline (#259).

    Model-free: --count-tokens never calls the model, so this runs everywhere.
    """
    result = run_cli(["--count-tokens", "-o", "json", "hello"], timeout=30)
    assert result.returncode == 0, f"stderr: {result.stderr}"
    assert result.stdout.endswith("}\n"), (
        f"count-tokens JSON should end with '}}\\n': {result.stdout!r}"
    )
    assert not result.stdout.endswith("}\n\n"), (
        f"count-tokens JSON has a double trailing newline: {result.stdout!r}"
    )
    json.loads(result.stdout)


@pytest.mark.model
def test_stream_returns_content():
    require_model()
    result = run_cli(["--stream", "Reply with the single word OK."], timeout=90)
    assert result.returncode == 0
    assert result.stdout.strip()


@pytest.mark.model
def test_chat_json_left_arrow_edits_input():
    require_model()
    returncode, output = run_cli_chat_tty(
        ["--chat", "-o", "json", "--max-tokens", "1"],
        steps=[
            (b"you\xe2\x80\xba ", b"helo\x1b[D\x1b[Dl\n", 0.2),
        ],
        stop_when=lambda output: output.count(b'"role":"user"') >= 1,
    )
    assert returncode != 0
    messages = parse_json_lines_from_output(output)
    user_messages = [message for message in messages if message["role"] == "user"]
    assert user_messages[0]["content"] == "hello"
    assert "^[[D" not in output
    assert "\x1b[D" not in output


@pytest.mark.model
def test_chat_json_up_arrow_replays_previous_prompt():
    require_model()
    first_prompt = "Reply ALPHA."
    returncode, output = run_cli_chat_tty(
        ["--chat", "-o", "json", "--max-tokens", "1"],
        steps=[
            (b"you\xe2\x80\xba ", f"{first_prompt}\n\x1b[A\n".encode("utf-8"), 0.2),
        ],
        stop_when=lambda output: output.count(b'"role":"user"') >= 2,
    )
    assert returncode != 0
    messages = parse_json_lines_from_output(output)
    user_messages = [message for message in messages if message["role"] == "user"]
    assert [message["content"] for message in user_messages[:2]] == [
        first_prompt,
        first_prompt,
    ]


@pytest.mark.model
def test_chat_json_keeps_prompt_chrome_off_stdout():
    require_model()
    returncode, stdout, tty = run_cli_chat_json(
        ["--chat", "-o", "json", "--max-tokens", "1"],
        steps=[
            (b"Type 'quit' to exit.", b"Hello\n", 0.2),
        ],
        stop_when=lambda stdout, _tty: stdout.count(b'"role":"user"') >= 1,
    )
    assert returncode != 0
    messages = parse_json_lines(stdout)
    assert [message["role"] for message in messages] == ["user"]
    assert messages[0]["content"] == "Hello"
    assert "Type 'quit' to exit." not in stdout
    assert "you› " not in stdout
    assert "Type 'quit' to exit." in tty


def _assert_system_prompt_honored(args):
    """The model reliably adopts the pirate REGISTER but does not always emit
    the literal tokens it was asked for (observed on macOS 26.5.x: a fully
    pirate-voiced reply - "Recursion be a clever trick... Have ye seen the
    island?" - without "matey"/"arrr"). Accept any clear pirate marker and
    retry a few unseeded attempts before failing, mirroring the rotating-seed
    hardening policy (#324)."""
    require_model()
    system_prompt = "You are a pirate. Reply in pirate speech and include matey or arrr."
    command = [
        system_prompt if arg == "__SYSTEM_PROMPT__" else arg
        for arg in args
    ]
    markers = ("matey", "arrr", "arr", " ye ", "ahoy", "aye", "pirate", " be ")
    last_content = None
    for _ in range(3):
        result = run_cli(["-q", "-o", "json", *command], timeout=90)
        assert result.returncode == 0, result.stderr
        payload = json.loads(result.stdout)
        content = payload["content"].lower()
        last_content = payload["content"]
        if any(marker in content for marker in markers):
            return
    assert False, f"no pirate marker after 3 attempts: {last_content}"


@pytest.mark.model
def test_system_prompt_controls_non_stream_prompt():
    _assert_system_prompt_honored(["-s", "__SYSTEM_PROMPT__", "What is recursion?"])


@pytest.mark.model
def test_system_prompt_is_honored_with_stream_after_short_flag():
    _assert_system_prompt_honored(["-s", "__SYSTEM_PROMPT__", "--stream", "What is recursion?"])


@pytest.mark.model
def test_system_prompt_is_honored_with_stream_before_short_flag():
    _assert_system_prompt_honored(["--stream", "-s", "__SYSTEM_PROMPT__", "What is recursion?"])


# --- File flag (-f/--file) tests (GH-12) ---


def test_help_shows_file_flag():
    result = run_cli(["--help"])
    assert result.returncode == 0
    assert "--file" in result.stdout
    assert "-f," in result.stdout


def test_file_flag_missing_path():
    result = run_cli(["-f"])
    assert result.returncode == 2
    assert "requires a file path" in result.stderr


def test_file_flag_nonexistent_file():
    result = run_cli(["-f", "/tmp/apfel_no_such_file_ever.txt", "summarize"])
    assert result.returncode == 2
    assert "no such file" in result.stderr


def test_file_flag_image_gives_clear_error():
    """Attaching an image file should explain that vision is not supported."""
    tmp = pathlib.Path("/tmp/apfel_test_image.jpeg")
    tmp.write_bytes(b'\xff\xd8\xff\xe0\x00\x10JFIF')  # JPEG header
    result = run_cli(["-f", str(tmp), "describe this"])
    assert result.returncode == 2
    assert "text-only" in result.stderr or "image" in result.stderr, \
        f"Expected image-specific error, got: {result.stderr}"
    tmp.unlink()


def test_file_flag_binary_gives_clear_error():
    """Attaching a binary file should explain that only text is supported."""
    tmp = pathlib.Path("/tmp/apfel_test_binary.zip")
    tmp.write_bytes(b'PK\x03\x04' + bytes(range(128, 256)) * 4)  # ZIP header + invalid UTF-8
    result = run_cli(["-f", str(tmp), "read this"])
    assert result.returncode == 2
    assert "binary" in result.stderr or "text" in result.stderr, \
        f"Expected binary-specific error, got: {result.stderr}"
    tmp.unlink()


def test_file_flag_unknown_binary_gives_utf8_error():
    """Attaching an unknown binary file should mention UTF-8."""
    tmp = pathlib.Path("/tmp/apfel_test_unknown.dat2")
    tmp.write_bytes(b'\x80\x81\x82\x83\xff\xfe')  # invalid UTF-8
    result = run_cli(["-f", str(tmp), "read this"])
    assert result.returncode == 2
    assert "utf-8" in result.stderr.lower() or "binary" in result.stderr.lower() or "text" in result.stderr.lower(), \
        f"Expected UTF-8/binary error, got: {result.stderr}"
    tmp.unlink()


@pytest.mark.model
def test_file_flag_with_prompt():
    """apfel -f <file> <prompt> should prepend file content to the prompt."""
    require_model()
    tmp = pathlib.Path("/tmp/apfel_test_file_flag.txt")
    tmp.write_text("The capital of Austria is Vienna.")
    try:
        result = run_cli(
            ["-q", "-o", "json", "-f", str(tmp), "What city is mentioned? Reply with just the city name."],
            timeout=90,
        )
        assert result.returncode == 0
        payload = json.loads(result.stdout)
        assert "vienna" in payload["content"].lower()
    finally:
        tmp.unlink(missing_ok=True)


@pytest.mark.model
def test_file_flag_no_prompt():
    """apfel -f <file> with no prompt argument should use file content as the prompt."""
    require_model()
    tmp = pathlib.Path("/tmp/apfel_test_file_noprompt.txt")
    tmp.write_text("What is 2+2? Reply with just the number.")
    try:
        result = run_cli(
            ["-q", "-o", "json", "-f", str(tmp)],
            timeout=90,
        )
        assert result.returncode == 0
        payload = json.loads(result.stdout)
        assert payload["content"].strip()
    finally:
        tmp.unlink(missing_ok=True)


@pytest.mark.model
def test_multiple_file_flags():
    """apfel -f a.txt -f b.txt <prompt> should include content from both files."""
    require_model()
    tmp_a = pathlib.Path("/tmp/apfel_test_multi_a.txt")
    tmp_b = pathlib.Path("/tmp/apfel_test_multi_b.txt")
    tmp_a.write_text("Fact A: The sky is blue.")
    tmp_b.write_text("Fact B: Grass is green.")
    try:
        result = run_cli(
            ["-q", "-o", "json", "-f", str(tmp_a), "-f", str(tmp_b),
             "List both facts. Reply with just the two facts, one per line."],
            timeout=90,
        )
        assert result.returncode == 0
        payload = json.loads(result.stdout)
        content = payload["content"].lower()
        assert "blue" in content
        assert "green" in content
    finally:
        tmp_a.unlink(missing_ok=True)
        tmp_b.unlink(missing_ok=True)


@pytest.mark.model
def test_stdin_with_prompt_argument():
    """Piped stdin + prompt argument should combine (stdin prepended to prompt)."""
    require_model()
    result = run_cli(
        ["-q", "-o", "json", "What city is mentioned above? Reply with just the city name."],
        input_text="The capital of France is Paris.",
        timeout=90,
    )
    assert result.returncode == 0
    payload = json.loads(result.stdout)
    assert "paris" in payload["content"].lower()


@pytest.mark.model
def test_file_flag_with_stdin_and_prompt():
    """apfel -f <file> <prompt> with piped stdin should include all three."""
    require_model()
    tmp = pathlib.Path("/tmp/apfel_test_file_stdin.txt")
    tmp.write_text("File content: The answer is 42.")
    try:
        result = run_cli(
            ["-q", "-o", "json", "-f", str(tmp),
             "What number is mentioned? Reply with just the number."],
            input_text="Stdin content: ignore this.",
            timeout=90,
        )
        assert result.returncode == 0
        payload = json.loads(result.stdout)
        assert "42" in payload["content"]
    finally:
        tmp.unlink(missing_ok=True)


# --- Stdin + --stream tests (GH-82) ---


@pytest.mark.model
def test_stdin_with_stream_flag():
    """Piped stdin + --stream + prompt should combine (GH-82)."""
    require_model()
    result = run_cli(
        ["-q", "-o", "json", "--stream",
         "What city is mentioned above? Reply with just the city name."],
        input_text="The capital of France is Paris.",
        timeout=90,
    )
    assert result.returncode == 0, f"stderr: {result.stderr}"
    payload = json.loads(result.stdout)
    assert "paris" in payload["content"].lower()


@pytest.mark.model
def test_stdin_only_with_stream_flag():
    """Piped stdin as sole prompt with --stream (GH-82)."""
    require_model()
    result = run_cli(
        ["-q", "-o", "json", "--stream"],
        input_text="What is 2+2? Reply with just the number.",
        timeout=90,
    )
    assert result.returncode == 0, f"stderr: {result.stderr}"
    payload = json.loads(result.stdout)
    assert payload["content"].strip()


@pytest.mark.model
def test_file_flag_with_stdin_and_stream():
    """apfel -f <file> --stream <prompt> with piped stdin should include all three (GH-82)."""
    require_model()
    tmp = pathlib.Path("/tmp/apfel_test_file_stdin_stream.txt")
    tmp.write_text("File content: The answer is 42.")
    try:
        result = run_cli(
            ["-q", "-o", "json", "-f", str(tmp), "--stream",
             "What number is mentioned? Reply with just the number."],
            input_text="Stdin content: ignore this.",
            timeout=90,
        )
        assert result.returncode == 0, f"stderr: {result.stderr}"
        payload = json.loads(result.stdout)
        assert "42" in payload["content"]
    finally:
        tmp.unlink(missing_ok=True)


@pytest.mark.model
def test_stdin_stream_with_system_prompt():
    """Piped stdin + --stream + system prompt should all combine (GH-82)."""
    require_model()
    result = run_cli(
        ["-q", "-o", "json", "--stream",
         "-s", "You are a helpful assistant. Always reply in uppercase.",
         "What city is mentioned?"],
        input_text="The capital of France is Paris.",
        timeout=90,
    )
    assert result.returncode == 0, f"stderr: {result.stderr}"
    payload = json.loads(result.stdout)
    assert "paris" in payload["content"].lower() or "PARIS" in payload["content"]


# --- Self-update tests (--update) ---


def test_update_flag_exits_success():
    """--update should exit 0 regardless of install method."""
    result = run_cli(["--update"])
    assert result.returncode == 0


def test_update_shows_version():
    """--update output should contain the current version."""
    result = run_cli(["--update"])
    assert "apfel v" in result.stdout


def test_update_detects_install_method():
    """--update should identify either 'Homebrew' or 'from source'."""
    result = run_cli(["--update"])
    assert "Homebrew" in result.stdout or "from source" in result.stdout


def test_update_in_help():
    """--update should appear in the help text."""
    result = run_cli(["--help"])
    assert "--update" in result.stdout


def test_update_non_interactive():
    """--update with piped stdin should not hang waiting for input."""
    result = run_cli(["--update"], input_text="", timeout=30)
    assert result.returncode == 0


# --- Empty-pipe stderr hint tests (GH-152) ---


def test_empty_pipe_no_args_shows_stderr_hint():
    """When stdin is a pipe but empty and no args given, hint about stderr redirection (#152)."""
    result = run_cli([], input_text="", timeout=10)
    assert result.returncode == 2
    assert "piped input was empty" in result.stderr
    assert "2>&1" in result.stderr


def test_empty_pipe_with_prompt_shows_stderr_hint():
    """When stdin is a pipe but empty with a prompt, hint about stderr redirection (#152)."""
    result = run_cli(["What went wrong?"], input_text="", timeout=30)
    # Hint appears regardless of whether model is available.
    assert "piped input was empty" in result.stderr
    assert "2>&1" in result.stderr


def test_empty_pipe_quiet_suppresses_hint():
    """--quiet should suppress the empty-pipe hint (#152)."""
    result = run_cli(["-q", "What went wrong?"], input_text="", timeout=30)
    assert "piped input was empty" not in result.stderr


def test_empty_file_redirect_no_hint(tmp_path):
    """Empty regular-file redirect (`apfel "q" < empty.txt`) should NOT emit the
    pipe hint - the hint is only useful for `command 2>&1 | apfel` (#152)."""
    empty_file = tmp_path / "empty.txt"
    empty_file.write_text("")
    merged_env = os.environ.copy()
    for key in ["NO_COLOR", "APFEL_SYSTEM_PROMPT", "APFEL_HOST", "APFEL_PORT",
                "APFEL_TEMPERATURE", "APFEL_MAX_TOKENS"]:
        merged_env.pop(key, None)
    with open(empty_file, "rb") as fh:
        result = subprocess.run(
            [str(BINARY), "What went wrong?"],
            stdin=fh,
            capture_output=True,
            text=True,
            env=merged_env,
            timeout=30,
        )
    assert "piped input was empty" not in result.stderr


# --- Piped text whitespace tests ---


@pytest.mark.parametrize("piped, expected", [
    ("    total = 0\n    return total\n", "    total = 0\n    return total"),
    ("\n  \n\ttotal = 0\n\treturn total\n\n", "\ttotal = 0\n\treturn total"),
    ("\r\n    total = 0\r\n    return total\r\n", "    total = 0\r\n    return total"),
    ("hi\n", "hi"),
])
def test_piped_text_keeps_first_line_indentation(piped, expected):
    """Only blank leading lines and trailing whitespace are dropped from piped
    text; the first line keeps its indentation (model-free via --count-tokens)."""
    result = run_cli_bytes(
        ["--debug", "--count-tokens", "Review this"], piped.encode(), timeout=30)
    stderr = result.stderr.decode()
    assert result.returncode == 0, stderr
    assert f"chars):\n{expected}\n\nReview this\n" in stderr


def test_whitespace_only_pipe_counts_as_empty():
    """Whitespace-only piped input still gets the empty-pipe hint."""
    result = run_cli([], input_text="  \n\t\n  ", timeout=10)
    assert result.returncode == 2
    assert "piped input was empty" in result.stderr


# --- Release info tests ---


def test_release_exits_success():
    """--release should exit 0."""
    result = run_cli(["--release"])
    assert result.returncode == 0


def test_release_shows_version_from_dotfile():
    """--release version must match the .version file (single source of truth)."""
    expected = (ROOT / ".version").read_text().strip()
    result = run_cli(["--release"])
    assert f"version:    {expected}" in result.stdout, \
        f"Expected version '{expected}' in output:\n{result.stdout}"


def test_release_shows_build_info_from_generated_file():
    """--release must display all fields from the auto-generated BuildInfo.swift."""
    build_info = (ROOT / "Sources" / "BuildInfo.swift").read_text()
    result = run_cli(["--release"])
    output = result.stdout

    # Extract values from BuildInfo.swift
    for field, label in [
        ("buildCommit", "commit:"),
        ("buildBranch", "branch:"),
        ("buildDate", "built:"),
        ("buildSwiftVersion", "swift:"),
        ("buildOS", "os:"),
    ]:
        # Parse: let buildFoo = "value"
        match = re.search(rf'let {field} = "(.+?)"', build_info)
        assert match, f"Missing {field} in BuildInfo.swift"
        value = match.group(1)
        assert value in output, \
            f"BuildInfo.swift has {field}={value!r} but --release output doesn't contain it"


def test_release_contains_no_hardcoded_token_count():
    """Context size must not be hardcoded - it changes with SDK versions."""
    result = run_cli(["--release"])
    assert "4096" not in result.stdout, \
        "--release should not hardcode token counts"


def test_release_mentions_mcp():
    """--release should mention MCP tool server support."""
    result = run_cli(["--release"])
    assert "mcp" in result.stdout.lower(), \
        "--release should mention MCP support"


def test_release_in_help():
    """--release should appear in the help text."""
    result = run_cli(["--help"])
    assert "--release" in result.stdout


def test_release_is_not_async():
    """--release must return instantly (no network, no model queries)."""
    import time
    start = time.time()
    result = run_cli(["--release"], timeout=5)
    elapsed = time.time() - start
    assert result.returncode == 0
    assert elapsed < 2, f"--release took {elapsed:.2f}s - should be instant"


# --- MCP CLI UNIX correctness tests ---

MCP_CALC = str(ROOT / "mcp" / "calculator" / "server.py")


@pytest.mark.model
def test_mcp_tool_info_goes_to_stderr():
    """MCP discovery and tool call info must go to stderr, not stdout."""
    require_model()
    # max_tokens defaults to "use the rest of the window" -- the small
    # on-device model can ramble before/after the tool call, so MCP test
    # timeouts are sized to the worst case rather than to a fixed cap.
    result = run_cli(["--mcp", MCP_CALC, "What is 2 + 2?"], timeout=120)
    assert result.returncode == 0
    assert "mcp:" not in result.stdout, \
        f"mcp: discovery line leaked to stdout: {result.stdout[:200]}"
    assert "tool:" not in result.stdout, \
        f"tool: call line leaked to stdout: {result.stdout[:200]}"
    assert "mcp:" in result.stderr, \
        "mcp: discovery line missing from stderr"


@pytest.mark.model
def test_mcp_stdout_only_has_answer():
    """When piping, stdout must contain only the model's answer."""
    require_model()
    result = run_cli(["--mcp", MCP_CALC, "Use the add tool to add 10 and 20. Reply with just the number."], timeout=120)
    assert result.returncode == 0
    stdout_stripped = result.stdout.strip()
    assert "mcp:" not in stdout_stripped
    assert "tool:" not in stdout_stripped
    assert len(stdout_stripped) > 0, "stdout should contain the answer"


@pytest.mark.model
def test_mcp_quiet_suppresses_tool_info():
    """--quiet must suppress both mcp: and tool: lines on stderr."""
    require_model()
    result = run_cli(["-q", "--mcp", MCP_CALC, "What is 3 times 3?"], timeout=120)
    assert result.returncode == 0
    assert "mcp:" not in result.stderr, \
        f"mcp: discovery line not suppressed by -q: {result.stderr[:200]}"
    assert "tool:" not in result.stderr, \
        f"tool: call line not suppressed by -q: {result.stderr[:200]}"


@pytest.mark.model
def test_mcp_json_output_is_clean():
    """JSON output must not contain MCP diagnostic lines."""
    require_model()
    from conftest import run_cli_rotating_seeds
    # Seed-rotated: this prompt drew an in-band guardrail block during the
    # #374 verification run - the property under test is JSON cleanliness,
    # not one seed's guardrail luck.
    result = run_cli_rotating_seeds(
        run_cli, ["-o", "json", "--mcp", MCP_CALC, "What is 5 plus 5?"], timeout=120)
    assert result.returncode == 0
    import json
    data = json.loads(result.stdout.strip())
    assert "content" in data
    assert "mcp:" not in data["content"]


# --- README CLI Reference completeness test ---


def test_readme_cli_reference_complete():
    """Every flag from --help must appear in BOTH the quick-reference block AND the examples block."""
    result = run_cli(["--help"])
    assert result.returncode == 0, f"--help failed: {result.stderr}"

    # Parse flags from OPTIONS, CONTEXT OPTIONS, and SERVER OPTIONS sections only.
    flag_sections = []
    in_flag_section = False
    for line in result.stdout.splitlines():
        stripped = line.strip()
        if stripped in ("OPTIONS:", "CONTEXT OPTIONS:", "SERVER OPTIONS:"):
            in_flag_section = True
            continue
        if stripped in ("ENVIRONMENT:", "EXIT CODES:", "EXAMPLES:", "USAGE:"):
            in_flag_section = False
            continue
        if in_flag_section:
            flag_sections.append(line)

    help_flags = set(re.findall(r"--[a-z][-a-z]+", "\n".join(flag_sections)))
    assert help_flags, "Failed to extract any flags from --help output"

    # Read CLI Reference from docs/cli-reference.md (moved from README.md)
    cli_ref_path = ROOT / "docs" / "cli-reference.md"
    assert cli_ref_path.exists(), "Could not find docs/cli-reference.md"
    cli_reference = cli_ref_path.read_text()

    # Split into the two code blocks: quick-reference (first) and examples (second)
    code_blocks = re.findall(r"```(?:text|bash)?\n(.*?)```", cli_reference, re.DOTALL)
    assert len(code_blocks) >= 2, (
        f"Expected at least 2 code blocks in CLI Reference (quick-ref + examples), found {len(code_blocks)}"
    )
    quick_ref = code_blocks[0]
    examples = code_blocks[1]

    # Every flag must appear in the quick-reference block
    missing_from_ref = sorted(flag for flag in help_flags if flag not in quick_ref)
    assert not missing_from_ref, (
        f"CLI Reference quick-reference block is missing {len(missing_from_ref)} flag(s):\n  "
        + "\n  ".join(missing_from_ref)
    )

    # Every flag must appear in the examples block
    missing_from_examples = sorted(flag for flag in help_flags if flag not in examples)
    assert not missing_from_examples, (
        f"CLI Reference examples block is missing {len(missing_from_examples)} flag(s):\n  "
        + "\n  ".join(missing_from_examples)
    )


@pytest.mark.model
def test_apfel_mcp_env_var():
    """APFEL_MCP env var should attach MCP servers (same as --mcp flag)."""
    require_model()
    mcp_path = str(ROOT / "mcp" / "calculator" / "server.py")
    result = run_cli(
        ["What is 3 + 4? Use the add tool."],
        env={"APFEL_MCP": mcp_path},
        timeout=90,
    )
    assert result.returncode == 0
    # stderr must show MCP tool discovery ("mcp: ... add, subtract, ...")
    assert "mcp:" in result.stderr.lower(), \
        f"APFEL_MCP env var not loading MCP server. stderr: {result.stderr[:300]}"


def test_homebrew_formula_has_service_block():
    """Homebrew formula must include a service do block for brew services."""
    formula_script = ROOT / "scripts" / "write-homebrew-formula.sh"
    content = formula_script.read_text()
    assert "service do" in content, "Formula missing 'service do' block"
    assert "keep_alive" in content, "Formula service block missing keep_alive"
    assert "log_path" in content, "Formula service block missing log_path"


def test_mcp_timeout_flag_in_help():
    """--mcp-timeout must appear in help output."""
    result = run_cli(["--help"])
    assert "--mcp-timeout" in result.stdout, \
        f"--mcp-timeout not in help: {result.stdout[:500]}"


def test_mcp_timeout_env_var_in_help():
    """APFEL_MCP_TIMEOUT must appear in help output."""
    result = run_cli(["--help"])
    assert "APFEL_MCP_TIMEOUT" in result.stdout, \
        f"APFEL_MCP_TIMEOUT not in help: {result.stdout[:500]}"


@pytest.mark.model  # needs an available model: the availability gate
# (exit 5, #222) fires before MCP init on ineligible hardware, so the
# MCP timeout path is unreachable on GitHub runners.
def test_mcp_timeout_short_causes_fast_failure():
    """--mcp-timeout 1 with a slow MCP server should fail within ~2 seconds."""
    require_model()
    slow_server = str(ROOT / "Tests" / "integration" / "fixtures" / "slow_startup_mcp_server.py")
    start = time.time()
    result = run_cli(
        ["--mcp-timeout", "1", "--mcp", slow_server, "hello"],
        timeout=10,
    )
    elapsed = time.time() - start
    assert result.returncode != 0, "Should have failed with timeout"
    assert "timed out" in result.stderr.lower(), \
        f"Expected timeout error, got: {result.stderr}"
    assert elapsed < 5, f"Timeout took {elapsed:.1f}s, expected <5s with --mcp-timeout 1"


@pytest.mark.model  # needs an available model: the availability gate
# (exit 5, #222) fires before MCP init on ineligible hardware, so the
# MCP timeout path is unreachable on GitHub runners.
def test_mcp_timeout_env_var_works():
    """APFEL_MCP_TIMEOUT=1 should timeout same as --mcp-timeout 1."""
    require_model()
    slow_server = str(ROOT / "Tests" / "integration" / "fixtures" / "slow_startup_mcp_server.py")
    start = time.time()
    result = run_cli(
        ["--mcp", slow_server, "hello"],
        env={"APFEL_MCP_TIMEOUT": "1"},
        timeout=10,
    )
    elapsed = time.time() - start
    assert result.returncode != 0
    assert "timed out" in result.stderr.lower()
    assert elapsed < 5, f"Env var timeout took {elapsed:.1f}s, expected <5s"


@pytest.mark.model
def test_mcp_timeout_default_unchanged():
    """Default MCP timeout (5s) should still work for normal fast servers."""
    require_model()
    mcp_path = str(ROOT / "mcp" / "calculator" / "server.py")
    result = run_cli(["--mcp", mcp_path, "What is 1+1?"], timeout=120)
    assert result.returncode == 0, f"Normal MCP should work with default timeout: {result.stderr}"


def test_mcp_child_reaped_on_exit_path():
    """MCP children are reaped on exit paths, not orphaned (#246).

    apfel with --mcp and empty stdin initializes the MCP server, then exits 2
    ("no prompt provided"). The eof-ignoring fixture never observes stdin EOF,
    so before the fix - which fired shutdown as a `defer { Task { ... } }` the
    exiting process never scheduled - the child was orphaned. The fix awaits MCP
    shutdown on every exit path (terminate + bounded waitUntilExit), so the child
    is reaped. Model-free: the exit-2 guard runs before any model call.
    """
    fixture = ROOT / "Tests" / "integration" / "fixtures" / "eof_ignoring_mcp_server.py"
    subprocess.run(["pkill", "-f", "eof_ignoring_mcp_server"], capture_output=True)
    time.sleep(0.5)
    result = run_cli(["--mcp", str(fixture)], input_text="", timeout=30)
    assert result.returncode == 2, f"expected exit 2, got {result.returncode}: {result.stderr}"
    # Any orphaned child would still be alive; the reap must have removed it.
    time.sleep(1)
    check = subprocess.run(
        ["pgrep", "-f", "eof_ignoring_mcp_server"], capture_output=True, text=True
    )
    orphans = [line for line in check.stdout.strip().split("\n") if line]
    if orphans:
        subprocess.run(["pkill", "-f", "eof_ignoring_mcp_server"], capture_output=True)
    assert not orphans, f"MCP child orphaned after exit (#246): pids {orphans}"


# ============================================================================
# --schema: guaranteed structured output on the CLI (#361)
# ============================================================================

VALID_PERSON_SCHEMA = (
    '{"type":"object","properties":{"name":{"type":"string"},'
    '"age":{"type":"integer"}},"required":["name","age"]}'
)


def test_schema_malformed_file_exits_2(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text("{not json")
    result = run_cli(["--schema", str(bad), "extract"], timeout=30)
    assert result.returncode == 2, f"expected exit 2, got {result.returncode}: {result.stderr}"
    assert "schema" in result.stderr.lower()


def test_schema_missing_file_exits_2(tmp_path):
    result = run_cli(["--schema", str(tmp_path / "missing.json"), "extract"], timeout=30)
    assert result.returncode == 2, f"expected exit 2, got {result.returncode}: {result.stderr}"
    assert "no such file" in result.stderr.lower()


def test_schema_with_chat_exits_2(tmp_path):
    schema = tmp_path / "s.json"
    schema.write_text(VALID_PERSON_SCHEMA)
    result = run_cli(["--schema", str(schema), "--chat"], timeout=30)
    assert result.returncode == 2, f"expected exit 2, got {result.returncode}: {result.stderr}"
    assert "--schema" in result.stderr and "--chat" in result.stderr


def test_schema_stdin_dash_exits_2():
    result = run_cli(["--schema", "-", "extract"], timeout=30)
    assert result.returncode == 2, f"expected exit 2, got {result.returncode}: {result.stderr}"
    assert "--schema" in result.stderr and "stdin" in result.stderr


def test_schema_listed_in_help():
    result = run_cli(["--help"], timeout=20)
    assert result.returncode == 0
    assert "--schema" in result.stdout


@pytest.mark.model
def test_schema_output_is_schema_valid_json(tmp_path):
    require_model()
    schema = tmp_path / "person.schema.json"
    schema.write_text(VALID_PERSON_SCHEMA)
    result = run_cli(
        ["--schema", str(schema), "Extract the person: Alice is 30 years old."],
        timeout=120,
    )
    assert result.returncode == 0, f"stderr: {result.stderr}"
    payload = json.loads(result.stdout)
    assert isinstance(payload, dict)
    assert isinstance(payload.get("name"), str) and payload["name"], payload
    assert isinstance(payload.get("age"), int), payload


@pytest.mark.model
def test_schema_with_json_output_wraps_content(tmp_path):
    require_model()
    schema = tmp_path / "person.schema.json"
    schema.write_text(VALID_PERSON_SCHEMA)
    result = run_cli(
        ["-o", "json", "--schema", str(schema),
         "Extract the person: Bob is 25 years old."],
        timeout=120,
    )
    assert result.returncode == 0, f"stderr: {result.stderr}"
    envelope = json.loads(result.stdout)
    assert envelope["metadata"]["on_device"] is True
    inner = json.loads(envelope["content"])
    assert isinstance(inner.get("name"), str), inner
    assert isinstance(inner.get("age"), int), inner


@pytest.mark.model
def test_schema_piped_stdin_prompt(tmp_path):
    require_model()
    schema = tmp_path / "person.schema.json"
    schema.write_text(VALID_PERSON_SCHEMA)
    result = run_cli(
        ["--schema", str(schema), "Extract the person described in the input."],
        input_text="Carla is a 41 year old engineer from Vienna.",
        timeout=120,
    )
    assert result.returncode == 0, f"stderr: {result.stderr}"
    payload = json.loads(result.stdout)
    assert isinstance(payload.get("age"), int), payload


# --schema: local $ref / $defs, bounds, and honest rejection (#479)

ORDER_SCHEMA = {
    "type": "object",
    "$defs": {
        "Address": {
            "type": "object",
            "properties": {"street": {"type": "string"}, "city": {"type": "string"}},
            "required": ["street", "city"],
            "additionalProperties": False,
        }
    },
    "properties": {
        "ship_to": {"$ref": "#/$defs/Address"},
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"name": {"type": "string"}, "qty": {"type": "integer", "minimum": 1}},
                "required": ["name", "qty"],
                "additionalProperties": False,
            },
            "minItems": 1,
            "maxItems": 3,
        },
    },
    "required": ["ship_to", "items"],
    "additionalProperties": False,
}


def test_schema_unsupported_constraint_exits_2_with_keyword_path_and_file(tmp_path):
    """A keyword the on-device model cannot enforce is a usage error naming
    the keyword, the JSON pointer, and the file - before any generation (#479)."""
    schema = tmp_path / "strict.schema.json"
    schema.write_text(json.dumps({
        "type": "object",
        "properties": {"code": {"type": "string", "pattern": "^[A-Z]{3}$"}},
    }))
    result = run_cli(["--schema", str(schema), "extract"], timeout=30)
    assert result.returncode == 2, result
    assert "pattern" in result.stderr and "#/properties/code" in result.stderr, result.stderr
    assert "strict.schema.json" in result.stderr, result.stderr


def test_schema_external_ref_exits_2_without_fetching(tmp_path):
    schema = tmp_path / "ext.schema.json"
    schema.write_text(json.dumps({
        "type": "object",
        "properties": {"a": {"$ref": "https://example.invalid/a.json"}},
    }))
    result = run_cli(["--schema", str(schema), "extract"], timeout=30)
    assert result.returncode == 2, result
    assert "https://example.invalid/a.json" in result.stderr, result.stderr
    assert "local" in result.stderr.lower(), result.stderr


@pytest.mark.model
def test_schema_with_defs_ref_and_bounds_output_validates_against_original_schema(tmp_path):
    """The issue's headline example: a nested Address definition and a bounded
    items array. The output must validate against the schema as written, not
    against apfel's intermediate representation (#479)."""
    from jsonschema import validate
    require_model()
    schema = tmp_path / "order.schema.json"
    schema.write_text(json.dumps(ORDER_SCHEMA))
    result = run_cli(
        ["--schema", str(schema), "Extract the order: ship two notebooks to 12 Main Street, Vienna."],
        timeout=120,
    )
    assert result.returncode == 0, f"stderr: {result.stderr}"
    payload = json.loads(result.stdout)
    validate(instance=payload, schema=ORDER_SCHEMA)
    assert payload["ship_to"]["city"], payload
    assert 1 <= len(payload["items"]) <= 3, payload


# ============================================================================
# --messages: one-shot multi-turn from OpenAI messages JSON (#363)
# ============================================================================

NAME_CONVERSATION = json.dumps([
    {"role": "user", "content": "My name is Zorbulax and I live in Vienna."},
    {"role": "assistant", "content": "Nice to meet you, Zorbulax!"},
    {"role": "user", "content": "What is my name? Reply with just the name."},
])


def test_messages_malformed_file_exits_2(tmp_path):
    bad = tmp_path / "conv.json"
    bad.write_text("{not json")
    result = run_cli(["--messages", str(bad)], timeout=30)
    assert result.returncode == 2, f"expected exit 2, got {result.returncode}: {result.stderr}"
    assert "--messages" in result.stderr


def test_messages_trailing_assistant_exits_2(tmp_path):
    conv = tmp_path / "conv.json"
    conv.write_text('[{"role":"user","content":"x"},{"role":"assistant","content":"y"}]')
    result = run_cli(["--messages", str(conv)], timeout=30)
    assert result.returncode == 2, f"expected exit 2, got {result.returncode}: {result.stderr}"
    assert "assistant" in result.stderr


def test_messages_with_positional_prompt_exits_2(tmp_path):
    conv = tmp_path / "conv.json"
    conv.write_text(NAME_CONVERSATION)
    result = run_cli(["--messages", str(conv), "extra prompt"], timeout=30)
    assert result.returncode == 2, f"expected exit 2, got {result.returncode}: {result.stderr}"
    assert "--messages" in result.stderr


def test_messages_with_chat_exits_2(tmp_path):
    conv = tmp_path / "conv.json"
    conv.write_text(NAME_CONVERSATION)
    result = run_cli(["--messages", str(conv), "--chat"], timeout=30)
    assert result.returncode == 2, f"expected exit 2, got {result.returncode}: {result.stderr}"
    assert "--messages" in result.stderr and "--chat" in result.stderr


def test_messages_stdin_empty_exits_2():
    result = run_cli(["--messages", "-"], input_text="", timeout=30)
    assert result.returncode == 2, f"expected exit 2, got {result.returncode}: {result.stderr}"
    assert "--messages" in result.stderr


def test_messages_listed_in_help():
    result = run_cli(["--help"], timeout=20)
    assert result.returncode == 0
    assert "--messages" in result.stdout


def test_messages_orphan_tool_result_exits_2(tmp_path):
    """--messages mirrors the server's 400: a tool result with no call is exit 2 with the message path (#482)."""
    conv = tmp_path / "conv.json"
    conv.write_text('[{"role":"user","content":"x"},{"role":"tool","tool_call_id":"c9","content":"42"}]')
    result = run_cli(["--messages", str(conv)], timeout=30)
    assert result.returncode == 2, f"expected exit 2, got {result.returncode}: {result.stderr}"
    assert "messages[1]" in result.stderr and "c9" in result.stderr, result.stderr


def _tool_exchange_conversation_with_filler(context_window):
    """Filler turns sized from the runtime context window so trimming is forced,
    followed by one complete two-call exchange whose results carry a nonce the
    final answer must repeat. The exchange is the trailing group (#482)."""
    pairs = context_window // 40  # ~100+ tokens per pair: comfortably over the window
    messages = []
    for i in range(pairs):
        messages.append({"role": "user", "content": f"Note number {i}: the quick brown fox jumps over the lazy dog again and again while the river runs quietly past the old mill."})
        messages.append({"role": "assistant", "content": f"Noted number {i}. The fox, the dog, the river and the mill are all recorded."})
    messages += [
        {"role": "user", "content": "What is the secret code? Use the lookup tools and reply with just the code."},
        {"role": "assistant", "content": None, "tool_calls": [
            {"id": "call_a", "type": "function", "function": {"name": "lookup_code", "arguments": "{\"part\": 1}"}},
            {"id": "call_b", "type": "function", "function": {"name": "lookup_code", "arguments": "{\"part\": 2}"}},
        ]},
        {"role": "tool", "tool_call_id": "call_b", "content": "second half of the secret code: 4127"},
        {"role": "tool", "tool_call_id": "call_a", "content": "first half of the secret code: 9385"},
    ]
    return messages


@pytest.mark.model
def test_messages_preserves_trailing_tool_exchange_under_oldest_first(tmp_path):
    """--messages parity for #482: with oldest-first and history far beyond the
    window, the trailing tool exchange (two calls, two results, no names) is
    pinned whole, so the answer can quote the tool results."""
    require_model()
    info = run_cli(["--model-info"], timeout=30)
    assert info.returncode == 0, info.stderr
    match = re.search(r"context:\s+(\d+) tokens", info.stdout)
    assert match, f"no context line in --model-info output: {info.stdout!r}"
    window = int(match.group(1))
    conv = tmp_path / "conv.json"
    conv.write_text(json.dumps(_tool_exchange_conversation_with_filler(window)))
    for seed in GUARDRAIL_SEEDS:
        result = run_cli(["--seed", str(seed), "--messages", str(conv), "--context-strategy", "oldest-first"], timeout=180)
        assert result.returncode == 0, f"stderr: {result.stderr}"
        if "9385" in result.stdout and "4127" in result.stdout:
            return
    pytest.fail(f"tool results not used on any seed {GUARDRAIL_SEEDS}; last stdout: {result.stdout!r}")


@pytest.mark.model
def test_messages_two_turn_conversation_threads_context(tmp_path):
    require_model()
    conv = tmp_path / "conv.json"
    conv.write_text(NAME_CONVERSATION)
    result = run_cli(["--messages", str(conv)], timeout=120)
    assert result.returncode == 0, f"stderr: {result.stderr}"
    assert "zorbulax" in result.stdout.lower(), result.stdout


@pytest.mark.model
def test_messages_from_stdin_pipe(tmp_path):
    require_model()
    result = run_cli(["--messages", "-"], input_text=NAME_CONVERSATION, timeout=120)
    assert result.returncode == 0, f"stderr: {result.stderr}"
    assert "zorbulax" in result.stdout.lower(), result.stdout


@pytest.mark.model
def test_messages_composes_with_schema(tmp_path):
    require_model()
    conv = tmp_path / "conv.json"
    conv.write_text(NAME_CONVERSATION)
    schema = tmp_path / "answer.schema.json"
    schema.write_text('{"type":"object","properties":{"name":{"type":"string"}},"required":["name"]}')
    result = run_cli(["--messages", str(conv), "--schema", str(schema)], timeout=120)
    assert result.returncode == 0, f"stderr: {result.stderr}"
    payload = json.loads(result.stdout)
    assert "zorbulax" in payload["name"].lower(), payload


@pytest.mark.model
def test_messages_composes_with_stream(tmp_path):
    require_model()
    conv = tmp_path / "conv.json"
    conv.write_text(NAME_CONVERSATION)
    result = run_cli(["--messages", str(conv), "--stream"], timeout=120)
    assert result.returncode == 0, f"stderr: {result.stderr}"
    assert "zorbulax" in result.stdout.lower(), result.stdout


# ============================================================================
# CLI prewarm overlap (#364): fire-and-forget model prewarm before input I/O
# ============================================================================


def test_prewarm_debug_breadcrumb_on_single_mode():
    """--debug shows the prewarm firing before input is read (model-free:
    the breadcrumb is logged before the availability gate, so it appears
    whether or not Apple Intelligence is enabled)."""
    result = run_cli(["--debug", "--count-tokens", "hi"], timeout=30)
    assert "prewarm" not in result.stderr.lower(), (
        "count-tokens never calls the model and must not prewarm"
    )
    result = run_cli(["--debug", "hi"], timeout=120)
    assert "prewarm" in result.stderr.lower(), result.stderr


def test_no_prewarm_breadcrumb_without_debug():
    """The prewarm is invisible in normal operation (zero output diffs)."""
    result = run_cli(["--count-tokens", "hi"], timeout=30)
    assert "prewarm" not in result.stderr.lower()
    assert "prewarm" not in result.stdout.lower()


# ============================================================================
# --code: crop the response to only the code (#373)
# ============================================================================
# Model tests assert STRUCTURAL properties only (no fence markers, parseable
# python, JSON envelope shape) - never phrase content, which flakes on
# unseeded runs (the v1.8.0 preflight lesson). The extraction policy itself
# is locked by the 30+ CodeCropper unit tests; these prove the wiring.


def test_code_stream_conflict_rejected():
    """--code --stream is a usage error (exit 2), #370 doctrine."""
    result = run_cli(["--code", "--stream", "hi"], timeout=30)
    assert result.returncode == 2
    assert "--code" in result.stderr


def test_code_chat_conflict_rejected():
    result = run_cli(["--code", "--chat"], timeout=30)
    assert result.returncode == 2
    assert "--code" in result.stderr


def test_code_serve_conflict_rejected():
    result = run_cli(["--code", "--serve"], timeout=30)
    assert result.returncode == 2
    assert "--code" in result.stderr


def test_code_schema_conflict_rejected(tmp_path):
    schema = tmp_path / "s.json"
    schema.write_text('{"type":"object","properties":{"a":{"type":"string"}}}')
    result = run_cli(["--code", "--schema", str(schema), "hi"], timeout=30)
    assert result.returncode == 2
    assert "--code" in result.stderr
    assert "--schema" in result.stderr


def test_code_flag_in_help_and_completions():
    """--code is documented in --help and present in all three completions."""
    result = run_cli(["--help"], timeout=30)
    assert result.returncode == 0
    assert "--code" in result.stdout
    for shell, token in (("bash", "--code"), ("zsh", "--code"), ("fish", "-l code")):
        comp = run_cli(["completions", shell], timeout=30)
        assert comp.returncode == 0
        assert token in comp.stdout, f"{shell} completions missing --code"


@pytest.mark.model
def test_code_python_output_is_bare_parseable_code():
    """The flagship use case: apfel --code "python function" > file.py must
    yield fence-free, syntactically valid Python. ast.parse is the objective,
    content-free correctness check."""
    import ast

    require_model()
    result = run_cli(
        ["--code", "write a python function that adds two numbers"],
        timeout=120,
    )
    assert result.returncode == 0, f"stderr: {result.stderr}"
    assert result.stdout.strip(), "expected code on stdout"
    assert "```" not in result.stdout, f"fence leaked: {result.stdout!r}"
    ast.parse(result.stdout)  # raises SyntaxError on prose/fences
    assert result.stdout.endswith("\n"), "output must be newline-terminated"
    assert not result.stdout.endswith("\n\n"), "exactly one trailing newline"


@pytest.mark.model
def test_code_shell_oneliner_is_compact():
    require_model()
    result = run_cli(
        ["--code", "a shell one-liner that prints the word hello"],
        timeout=120,
    )
    assert result.returncode == 0, f"stderr: {result.stderr}"
    assert result.stdout.strip()
    assert "```" not in result.stdout
    # a one-liner ask must not come back as a prose essay (loose bound)
    assert len(result.stdout.strip().splitlines()) <= 4, result.stdout


@pytest.mark.model
def test_code_json_envelope_has_content_and_language():
    require_model()
    from conftest import run_cli_rotating_seeds
    # Seed-rotated: macOS 26.1's guardrail blocks this prompt intermittently;
    # the property under test is the envelope, not one seed's guardrail luck.
    result = run_cli_rotating_seeds(
        run_cli, ["--code", "-o", "json", "Write a Python function that returns the number 42."],
        timeout=120)
    assert result.returncode == 0, f"stderr: {result.stderr}"
    payload = json.loads(result.stdout)
    assert payload["model"] == "apple-foundationmodel"
    assert payload["content"].strip()
    assert "```" not in payload["content"]
    # language is advisory and may be absent (bare pass-through); when present
    # it must be a lowercase token
    if "language" in payload and payload["language"] is not None:
        assert payload["language"] == payload["language"].lower()


@pytest.mark.model
def test_code_composes_with_system_prompt():
    """-s composes with --code: steering appends, does not replace."""
    require_model()
    result = run_cli(
        ["--code", "-s", "you are a python expert", "a function that doubles a number"],
        timeout=120,
    )
    assert result.returncode == 0, f"stderr: {result.stderr}"
    assert result.stdout.strip()
    assert "```" not in result.stdout


# One-liner battery: a compact integration version of the #373 20-prompt
# validation run. Each case is a realistic terminal ask; the asserts are
# structural (exit 0, non-empty, fence-free, compact) - never phrase content.
ONELINER_PROMPTS = [
    ("one-liner to find the 10 largest files in the current directory", 4),
    ("git command to undo the last commit but keep the changes", 4),
    # macOS 26's smaller context window makes the model expand awk asks into
    # multi-line scripts about half the time (#552); 8 accommodates that.
    ("awk one-liner to sum the second column of a csv", 8),
    ("curl command to POST json to an api with a bearer token", 4),
    ("jq command to extract the name field from every element of an array", 4),
    ("command to list all outdated homebrew packages", 4),
]


# Two fixed seeds per prompt (#552): on macOS 26.1 the model sometimes expands a
# one-liner into a multi-line script or returns an empty fenced block (exit 7,
# the honest no-code signal). Either seed meeting the structural contract
# passes; both failing is a real regression and fails with both outcomes.
ONELINER_SEEDS = (42, 7)


def _oneliner_problem(result, max_lines):
    if result.returncode != 0:
        return f"exit {result.returncode}, stderr: {result.stderr[:200]!r}"
    out = result.stdout.strip()
    if not out:
        return "expected a command on stdout"
    if "```" in result.stdout:
        return f"fence leaked: {result.stdout!r}"
    if len(out.splitlines()) > max_lines:
        return f"one-liner ask returned an essay: {result.stdout!r}"
    return None


@pytest.mark.model
@pytest.mark.parametrize("prompt,max_lines", ONELINER_PROMPTS,
                         ids=[p for p, _ in ONELINER_PROMPTS])
def test_code_oneliner_battery(prompt, max_lines):
    require_model()
    problems = []
    for seed in ONELINER_SEEDS:
        # --seed goes first: flags after the positional prompt join the prompt (#255).
        result = run_cli(["--seed", str(seed), "--code", prompt], timeout=120)
        problem = _oneliner_problem(result, max_lines)
        if problem is None:
            return
        problems.append(f"seed {seed}: {problem}")
    pytest.fail("no seed met the one-liner contract: " + "; ".join(problems))


@pytest.mark.model
def test_demo_cmd_and_oneliner_scripts_work(tmp_path):
    """The bundled cmd and oneliner demos (upgraded to --code in #373) run
    end-to-end: `apfel --demos` writes them, they execute, and they emit a
    fence-free command line."""
    require_model()
    result = run_cli(["--demos", str(tmp_path / "demos")], timeout=30)
    assert result.returncode == 0, f"stderr: {result.stderr}"
    for script, ask in (("cmd", "list files sorted by size"),
                        ("oneliner", "count lines in every text file")):
        path = tmp_path / "demos" / script
        assert path.exists(), f"--demos did not write {script}"
        proc = subprocess.run(
            [str(path), ask], capture_output=True, text=True, timeout=120,
            env={**os.environ, "PATH": f"{BINARY.parent}:{os.environ['PATH']}"},
        )
        assert proc.returncode == 0, f"{script} failed: {proc.stderr}"
        assert proc.stdout.strip(), f"{script} produced no output"
        assert "```" not in proc.stdout, f"{script} leaked a fence: {proc.stdout!r}"


# ---------------------------------------------------------------------------
# Broken stdout pipe (#389)
# ---------------------------------------------------------------------------


@pytest.mark.model
def test_streaming_to_closed_stdout_pipe_exits_141_without_crashing():
    """`apfel --stream ... | head -1` must finish like a UNIX filter.

    apfel ignores SIGPIPE process-wide (#215), so a vanished reader surfaces as
    EPIPE on the write instead of killing us by signal. The stream sink used the
    legacy non-throwing FileHandle.write(_:), which converts EPIPE into an
    Objective-C NSFileHandleOperationException that Swift cannot catch -- so the
    process aborted with SIGABRT and dumped a stack trace on the user's
    terminal. Exit 141 (128 + SIGPIPE) is what the signal would have produced.
    """
    read_fd, write_fd = os.pipe()
    os.close(read_fd)  # the consumer is already gone, as after `head -1`
    proc = subprocess.Popen(
        [str(BINARY), "--stream", "--max-tokens", "32", "List three fruits."],
        stdin=subprocess.DEVNULL,
        stdout=write_fd,
        stderr=subprocess.PIPE,
    )
    os.close(write_fd)
    _, err = proc.communicate(timeout=120)
    stderr = err.decode()

    assert proc.returncode == 141, (
        f"expected 141 (128 + SIGPIPE), got {proc.returncode}; stderr: {stderr[:400]}"
    )
    assert "NSFileHandleOperationException" not in stderr, (
        f"the uncatchable ObjC exception is back: {stderr[:400]}"
    )
    assert "Terminating app" not in stderr, (
        f"process aborted instead of exiting cleanly: {stderr[:400]}"
    )


@pytest.mark.model
def test_streaming_through_head_prints_first_line_cleanly():
    """The user-facing shape of #389: one clean line, no stack trace."""
    proc = subprocess.run(
        f"{BINARY} --stream --max-tokens 120 "
        "'Write a numbered list of 12 fruits, one per line.' | head -1",
        shell=True, capture_output=True, text=True, timeout=120,
    )
    assert proc.stdout.strip(), "head -1 should still receive the first line"
    assert "Terminating app" not in proc.stderr, proc.stderr[:400]
    assert "NSFileHandleOperationException" not in proc.stderr, proc.stderr[:400]


@pytest.mark.model
def test_context_overflow_exits_4_and_names_the_counts_on_macos_27():
    """#510/#197: a prompt far beyond any window exits 4. On macOS 27 the
    typed LanguageModelError payload puts the runtime's own token count and
    window size into the message; macOS 26 keeps the generic wording."""
    import platform
    require_model()
    result = run_cli(["x " * 40000], timeout=120)
    assert result.returncode == 4, f"expected exit 4, got {result.returncode}: {result.stderr}"
    assert "[context overflow]" in result.stderr, result.stderr
    mac_ver = tuple(int(x) for x in platform.mac_ver()[0].split(".")[:2])
    if mac_ver >= (27, 0):
        assert re.search(r"the input is \d+ tokens, the window is \d+ tokens", result.stderr), (
            f"macOS 27 overflow must name the counts: {result.stderr!r}"
        )
    else:
        assert "Input exceeds the model's context window." in result.stderr, result.stderr


# ============================================================================
# --require-complete + finish_reason in the JSON envelope (#484)
#
# The deterministic decision table (stop / explicit cap / context exhaustion)
# is locked by RequireCompleteTests on injected outcomes; these prove the
# wiring end to end with a deliberately capped live request. A 4-token cap on
# a counting prompt always ends with finish_reason=length; assertions are on
# exit codes, stdout emptiness and the finish_reason field, never on phrasing.
# ============================================================================

CAPPED_PROMPT = "Count from 1 to 200, separated by commas."
SHORT_PROMPT = "Reply with exactly one word: ok"
INCOMPLETE_EXIT = 8
USAGE_EXIT = 2

_EXACT_FINISH_SIGNAL = None


def exact_finish_signal():
    """Whether this Mac can tell an explicit --max-tokens cap from a natural
    stop (PR #551 review). Read from the binary's own #315 capability report:
    below macOS 26.4 there is no on-device tokenizer API, token counts are the
    chars/4 estimate, and `--count-tokens` says so naming macOS 26.4. Not an
    OS-version guess in the test: the same plumbing the CLI decides with."""
    global _EXACT_FINISH_SIGNAL
    if _EXACT_FINISH_SIGNAL is None:
        r = run_cli(["--count-tokens", "-o", "json", "hello"], timeout=30)
        assert r.returncode == 0, r.stderr
        _EXACT_FINISH_SIGNAL = "macOS 26.4" not in r.stderr
    return _EXACT_FINISH_SIGNAL


def assert_capped_require_complete(result, stream=False):
    """Capped --require-complete run: exit 8 where the cap is detectable,
    a fail-fast refusal (exit 2, nothing generated) where it is not."""
    if exact_finish_signal():
        assert result.returncode == INCOMPLETE_EXIT, f"stderr: {result.stderr}"
        assert "finish_reason=length" in result.stderr, result.stderr
        if not stream:
            assert result.stdout == "", f"incomplete output must not reach stdout: {result.stdout!r}"
    else:
        assert result.returncode == USAGE_EXIT, f"stderr: {result.stderr}"
        assert result.stdout == "", f"the refusal must happen before generating: {result.stdout!r}"
        assert "--require-complete" in result.stderr, result.stderr
        assert "--max-tokens" in result.stderr, result.stderr
        assert "macOS 26.4" in result.stderr, result.stderr


def test_require_complete_chat_conflict_rejected():
    result = run_cli(["--require-complete", "--chat"], timeout=30)
    assert result.returncode == 2
    assert "--require-complete" in result.stderr


def test_require_complete_serve_conflict_rejected():
    result = run_cli(["--require-complete", "--serve"], timeout=30)
    assert result.returncode == 2
    assert "--require-complete" in result.stderr


def test_require_complete_schema_conflict_rejected(tmp_path):
    schema = tmp_path / "s.json"
    schema.write_text('{"type":"object","properties":{"a":{"type":"string"}}}')
    result = run_cli(["--require-complete", "--schema", str(schema), "hi"], timeout=30)
    assert result.returncode == 2
    assert "--require-complete" in result.stderr
    assert "--schema" in result.stderr


def test_require_complete_mcp_conflict_rejected():
    result = run_cli(["--require-complete", "--mcp", "mcp/calculator/server.py", "hi"], timeout=30)
    assert result.returncode == 2
    assert "--require-complete" in result.stderr
    assert "MCP" in result.stderr


def test_require_complete_in_help_and_completions():
    result = run_cli(["--help"], timeout=30)
    assert result.returncode == 0
    assert "--require-complete" in result.stdout
    for shell, token in (("bash", "--require-complete"), ("zsh", "--require-complete"),
                         ("fish", "-l require-complete")):
        comp = run_cli(["completions", shell], timeout=30)
        assert comp.returncode == 0
        assert token in comp.stdout, f"{shell} completions missing --require-complete"


@pytest.mark.model
def test_require_complete_capped_single_prints_nothing_and_exits_8():
    require_model()
    result = run_cli(["--require-complete", "--max-tokens", "4", CAPPED_PROMPT], timeout=120)
    assert_capped_require_complete(result)


@pytest.mark.model
def test_require_complete_capped_stream_exits_8():
    """Streaming cannot retract emitted bytes; the nonzero exit is the contract."""
    require_model()
    result = run_cli(["--stream", "--require-complete", "--max-tokens", "4", CAPPED_PROMPT], timeout=120)
    assert_capped_require_complete(result, stream=True)


@pytest.mark.model
def test_require_complete_capped_json_prints_nothing_and_exits_8():
    require_model()
    result = run_cli(["--require-complete", "-o", "json", "--max-tokens", "4", CAPPED_PROMPT], timeout=120)
    assert_capped_require_complete(result)


@pytest.mark.model
def test_require_complete_capped_code_prints_nothing_and_exits_8():
    require_model()
    result = run_cli(
        ["--require-complete", "--code", "--max-tokens", "4", "Write a small Python CSV reader."],
        timeout=120,
    )
    assert_capped_require_complete(result)


@pytest.mark.model
def test_require_complete_capped_messages_exits_8(tmp_path):
    require_model()
    conv = tmp_path / "conv.json"
    conv.write_text(json.dumps([{"role": "user", "content": CAPPED_PROMPT}]))
    result = run_cli(["--require-complete", "--messages", str(conv), "--max-tokens", "4"], timeout=120)
    assert_capped_require_complete(result)


@pytest.mark.model
def test_require_complete_quiet_cannot_suppress_the_failure_exit():
    require_model()
    result = run_cli(["-q", "--require-complete", "--max-tokens", "4", CAPPED_PROMPT], timeout=120)
    assert_capped_require_complete(result)


@pytest.mark.model
def test_default_capped_output_still_exits_0_with_partial_text():
    """#128/#130 default preserved: without the flag a capped run prints the
    partial text and exits 0 (the stderr warning stays). Where the cap cannot
    be detected (no tokenizer API) the warning says the finish is unknown."""
    require_model()
    result = run_cli(["--max-tokens", "4", CAPPED_PROMPT], timeout=120)
    assert result.returncode == 0, f"stderr: {result.stderr}"
    assert result.stdout.strip(), "partial output must still be printed by default"
    if exact_finish_signal():
        assert "finish_reason=length" in result.stderr
    else:
        assert "macOS 26.4" in result.stderr and "--max-tokens 4" in result.stderr, result.stderr
        # Plain output has no envelope to explain (#564).
        assert "JSON envelope" not in result.stderr, result.stderr


@pytest.mark.model
def test_json_envelope_reports_finish_reason_length_when_capped():
    require_model()
    result = run_cli(["-o", "json", "--max-tokens", "4", CAPPED_PROMPT], timeout=120)
    assert result.returncode == 0, f"stderr: {result.stderr}"
    payload = json.loads(result.stdout)
    if exact_finish_signal():
        assert payload["finish_reason"] == "length"
    else:
        # Unknown is omitted, never reported as a guessed stop/length.
        assert "finish_reason" not in payload, payload
        assert "macOS 26.4" in result.stderr, result.stderr
        assert "finish_reason is left out of the JSON envelope" in result.stderr, result.stderr
    assert isinstance(payload["content"], str) and payload["content"]


@pytest.mark.model
def test_mcp_tool_reprompt_reports_finish_reason_length_when_capped():
    # #597: after an MCP tool ran, the re-prompt answer is the reply; a cap
    # that cuts it must show as length, not a hardcoded stop.
    require_model()
    result = run_cli(["-o", "json", "--max-tokens", "6", "--mcp", "mcp/calculator/server.py",
                      "What's 17 times 23? Then explain multiplication in five detailed paragraphs."],
                     timeout=180)
    assert result.returncode == 0, f"stderr: {result.stderr}"
    payload = json.loads(result.stdout)
    assert payload.get("tool_calls") or "tool" in result.stderr or payload["content"], payload
    if exact_finish_signal():
        assert payload["finish_reason"] == "length", payload
    else:
        assert payload.get("finish_reason") != "stop", payload


@pytest.mark.model
def test_require_complete_complete_json_reports_stop_and_exits_0():
    require_model()
    result = run_cli(["--require-complete", "-o", "json", SHORT_PROMPT], timeout=120)
    assert result.returncode == 0, f"stderr: {result.stderr}"
    payload = json.loads(result.stdout)
    assert payload["finish_reason"] == "stop"
    assert payload["content"].strip()


@pytest.mark.model
def test_require_complete_code_json_reports_stop():
    require_model()
    from conftest import run_cli_rotating_seeds
    # Seed-rotated: macOS 26.1's guardrail blocks this prompt intermittently;
    # the property under test is the envelope, not one seed's guardrail luck.
    result = run_cli_rotating_seeds(
        run_cli, ["--require-complete", "--code", "-o", "json", "Write a Python function that returns the number 42."],
        timeout=120)
    assert result.returncode == 0, f"stderr: {result.stderr}"
    payload = json.loads(result.stdout)
    assert payload["finish_reason"] == "stop"


@pytest.mark.model
def test_require_complete_max_tokens_env_is_an_explicit_cap_too():
    """APFEL_MAX_TOKENS is the same explicit cap as --max-tokens."""
    require_model()
    result = run_cli(["--require-complete", CAPPED_PROMPT],
                     env={"APFEL_MAX_TOKENS": "4"}, timeout=120)
    assert_capped_require_complete(result)


@pytest.mark.model
def test_require_complete_without_max_tokens_works_on_every_mac():
    """Context-window truncation is an exact signal on every OS, so the flag
    without an explicit cap is never refused (PR #551 review)."""
    require_model()
    result = run_cli(["--require-complete", SHORT_PROMPT], timeout=120)
    assert result.returncode == 0, f"stderr: {result.stderr}"
    assert result.stdout.strip()
    assert "macOS 26.4" not in result.stderr


@pytest.mark.model
def test_capped_warning_names_the_max_tokens_cap_not_the_context_window():
    """With an explicit --max-tokens the default truncation warning says the
    cap was hit; the context window is mentioned only when it was the cause."""
    require_model()
    result = run_cli(["--max-tokens", "4", CAPPED_PROMPT], timeout=120)
    assert result.returncode == 0, f"stderr: {result.stderr}"
    assert "context window" not in result.stderr, result.stderr
    if exact_finish_signal():
        assert "--max-tokens 4" in result.stderr, result.stderr


@pytest.mark.model
@pytest.mark.parametrize("cap", ["1", "2", "3", "4"])
def test_code_never_exits_0_with_empty_code(cap):
    """A capped --code run (often only the opening fence) must never be a
    silent empty success: empty extracted code is exit 7 (noCode)."""
    require_model()
    result = run_cli(["-o", "json", "--code", "--max-tokens", cap,
                      "Write a small Python CSV reader."], timeout=120)
    if result.returncode == 0:
        payload = json.loads(result.stdout)
        assert payload["content"].strip(), f"exit 0 with empty code: {result.stdout!r}"
    else:
        assert result.returncode == 7, f"stderr: {result.stderr}"
        assert result.stdout == ""
        assert "no code" in result.stderr, result.stderr
