"""GDB Controller - PTY-based GDB session manager over SSH."""

import logging
import re
import time

import paramiko

logger = logging.getLogger(__name__)

# Custom prompt to detect GDB readiness after startup.
GDB_PROMPT = "(GDB-CTF)>>> "

# Common initial prompts before the custom prompt is installed.  Many CTF
# machines auto-load pwndbg/gef/peda, so waiting only for "(gdb)" incorrectly
# times out even though GDB is ready.
DEFAULT_GDB_PROMPTS = ("(gdb)", "pwndbg>", "gef>", "peda>")

# Regex to strip ANSI escape codes (including CSI private modes like ?2004h and OSC sequences)
ANSI_ESCAPE_RE = re.compile(
    r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|[()][A-Za-z0-9])"
)
GDB_PROMPT_RE = re.compile(r"(?:^|\n)\(GDB-CTF\)>>>[ \t]*$")


class GDBController:
    """Singleton GDB session controller via SSH PTY Channel.

    Manages a GDB process running on a remote host through a PTY channel,
    providing both high-level convenience methods and raw command passthrough.
    """

    _instance: "GDBController | None" = None

    def __new__(cls) -> "GDBController":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self) -> None:
        if self._initialized:
            return
        self._initialized = True
        self.channel: paramiko.Channel | None = None
        self.is_running: bool = False
        self._buffer: str = ""

    @staticmethod
    def _strip_ansi(text: str) -> str:
        """Remove ANSI escape sequences from text."""
        return ANSI_ESCAPE_RE.sub("", text)

    def start(
        self,
        transport: paramiko.Transport,
        binary_path: str,
        plugin_path: str | None = None,
    ) -> str:
        """Start a GDB session over a new PTY channel.

        Args:
            transport: Active paramiko Transport from SSHManager.
            binary_path: Absolute path to target binary on remote host.
            plugin_path: Optional path to a GDB Python plugin script.

        Returns:
            GDB startup output.

        Raises:
            RuntimeError: If GDB is already running or channel creation fails.
        """
        if self.is_running:
            raise RuntimeError("GDB session is already running. Stop it first.")

        try:
            # Open a new session channel
            self.channel = transport.open_session()
            # Allocate PTY with large width to avoid line wrapping
            self.channel.get_pty(width=200, height=50)
            self.channel.settimeout(0.1)

            # Build GDB command
            cmd = f"gdb -q"
            if plugin_path:
                cmd += f" -x {plugin_path}"
            cmd += f" {binary_path}"

            logger.info(f"Starting GDB with command: {cmd}")
            self.channel.exec_command(cmd)
            self.is_running = True

            # Wait for initial GDB prompt (plain GDB or common CTF plugins).
            initial_output = self._read_until_default_prompt(timeout=15)

            # Disable pagination/confirm and override pwndbg prompt_hook so prompt detection is deterministic
            self.channel.send("set pagination off\n")
            self.channel.send("set confirm off\n")
            self.channel.send("python gdb.prompt_hook = None\n")
            time.sleep(0.2)
            # Drain previous echoes before setting custom prompt marker
            self._drain()
            self.channel.send("set prompt (GDB-CTF)>>> \n")
            self._read_until_prompt(timeout=10)

            # Clean up the output
            startup_text = self._strip_ansi(initial_output)
            return startup_text.strip()

        except Exception as e:
            self.stop()
            raise RuntimeError(f"Failed to start GDB: {e}") from e

    def send_command(self, cmd: str, timeout: int = 10) -> str:
        """Send a GDB command and wait for the prompt to return.

        Args:
            cmd: GDB command string to execute.
            timeout: Maximum seconds to wait for prompt.

        Returns:
            Command output (text before the prompt).

        Raises:
            RuntimeError: If GDB is not running.
            TimeoutError: If prompt not received within timeout.
        """
        if not self.is_running or self.channel is None:
            raise RuntimeError("GDB is not running. Use gdb_start first.")

        self.channel.send(cmd + "\n")
        output = self._read_until_prompt(timeout=timeout)
        # Strip the echoed command from the beginning if present
        cleaned = self._strip_ansi(output).replace("\r\n", "\n").replace("\r", "\n")
        # Remove the echoed command line
        lines = cleaned.split("\n")
        if lines and cmd in lines[0]:
            lines = lines[1:]
        return "\n".join(lines).strip()

    def interrupt(self, timeout: int = 5) -> str:
        """Send Ctrl-C to interrupt the running program.

        Args:
            timeout: Maximum seconds to wait for prompt after interrupt.

        Returns:
            Output after interrupt.

        Raises:
            RuntimeError: If GDB is not running.
        """
        if not self.is_running or self.channel is None:
            raise RuntimeError("GDB is not running. Use gdb_start first.")

        self.channel.send("\x03")
        output = self._read_until_prompt(timeout=timeout)
        return self._strip_ansi(output).strip()

    def run(self) -> str:
        """Execute the 'run' command in GDB.

        Returns:
            Output from the run command.
        """
        return self.send_command("run", timeout=15)

    def continue_exec(self) -> str:
        """Execute the 'continue' command in GDB.

        Returns:
            Output from the continue command.
        """
        return self.send_command("continue", timeout=15)

    def restart(self) -> str:
        """Restart the program (kill + run).

        Returns:
            Output from the restart sequence.
        """
        # Kill the current process - may need 'y' confirmation
        self.channel.send("kill\n")
        time.sleep(0.5)
        # Send 'y' in case GDB asks for confirmation
        self.channel.send("y\n")
        self._read_until_prompt(timeout=5)
        # Run again
        return self.send_command("run", timeout=15)

    def stop(self) -> None:
        """Quit GDB and close the channel."""
        if self.channel:
            try:
                if self.is_running:
                    self.channel.send("quit\n")
                    time.sleep(0.3)
                    # Send 'y' in case it asks to confirm quitting
                    self.channel.send("y\n")
                    time.sleep(0.3)
            except Exception:
                pass
            try:
                self.channel.close()
            except Exception:
                pass
            self.channel = None
        self.is_running = False
        self._buffer = ""

    def read_output(self, timeout: float = 2.0) -> str:
        """Read currently available output without waiting for prompt.

        Args:
            timeout: Maximum seconds to wait for any output.

        Returns:
            Available output text.
        """
        if not self.is_running or self.channel is None:
            raise RuntimeError("GDB is not running. Use gdb_start first.")

        output = ""
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                if self.channel.recv_ready():
                    chunk = self.channel.recv(4096).decode("utf-8", errors="replace")
                    output += chunk
                else:
                    if output:
                        # Got some output already, wait a bit for more
                        time.sleep(0.1)
                        if not self.channel.recv_ready():
                            break
                    else:
                        time.sleep(0.1)
            except Exception:
                break

        return self._strip_ansi(output).strip()

    def _drain(self) -> None:
        while self.channel and self.channel.recv_ready():
            try:
                self.channel.recv(65536)
            except Exception:
                break
        self._buffer = ""

    def _read_until_prompt(self, timeout: int = 10) -> str:
        """Read channel output until the custom GDB prompt is detected.

        Args:
            timeout: Maximum seconds to wait.

        Returns:
            All output before the prompt.

        Raises:
            TimeoutError: If prompt not received within timeout.
        """
        if self.channel is None:
            raise RuntimeError("No active channel.")

        output = self._buffer
        self._buffer = ""
        deadline = time.time() + timeout

        while time.time() < deadline:
            try:
                if self.channel.recv_ready():
                    chunk = self.channel.recv(4096).decode("utf-8", errors="replace")
                    output += chunk

                    # Check for prompt in the accumulated output (strip ANSI for detection)
                    cleaned = self._strip_ansi(output).replace("\r\n", "\n").replace("\r", "\n")
                    # Match prompt on its own line at end of buffer to avoid false matches on echoed commands
                    m = GDB_PROMPT_RE.search(cleaned)
                    if m:
                        before_prompt = cleaned[: m.start()]
                        self._buffer = ""
                        return before_prompt
                else:
                    time.sleep(0.05)
            except Exception as e:
                if "timed out" in str(e).lower():
                    time.sleep(0.05)
                    continue
                raise

        raise TimeoutError(
            f"Timed out waiting for GDB prompt after {timeout}s. "
            f"Partial output: {self._strip_ansi(output)[-200:]}"
        )

    def _read_until_default_prompt(self, timeout: int = 15) -> str:
        """Read until an initial GDB prompt is detected.

        Used during initial startup before custom prompt is set.

        Args:
            timeout: Maximum seconds to wait.

        Returns:
            All output before the default prompt.

        Raises:
            TimeoutError: If prompt not received within timeout.
        """
        if self.channel is None:
            raise RuntimeError("No active channel.")

        output = ""
        deadline = time.time() + timeout

        while time.time() < deadline:
            try:
                if self.channel.recv_ready():
                    chunk = self.channel.recv(4096).decode("utf-8", errors="replace")
                    output += chunk

                    # Check for plain GDB or common plugin prompts.
                    cleaned = self._strip_ansi(output)
                    if any(prompt in cleaned for prompt in DEFAULT_GDB_PROMPTS):
                        return cleaned
                else:
                    time.sleep(0.05)
            except Exception as e:
                if "timed out" in str(e).lower():
                    time.sleep(0.05)
                    continue
                raise

        raise TimeoutError(
            f"Timed out waiting for initial GDB prompt after {timeout}s. "
            f"Partial output: {self._strip_ansi(output)[-200:]}"
        )


# Global singleton instance
gdb_controller = GDBController()
