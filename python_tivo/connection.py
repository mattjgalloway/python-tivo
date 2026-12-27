"""Synchronous and async access to the TiVo network remote protocol."""

import asyncio
import math
import re
import socket
import threading
import time
from collections.abc import Iterable

from .const import ResponseType
from .response import FullChannelName, Response


class TiVoError(Exception):
    """A TiVo operation failed."""


class TiVoSocketError(TiVoError):
    """The TCP connection failed or returned an unreadable response."""


def _duration(seconds: float) -> float:
    if not math.isfinite(seconds) or seconds < 0:
        raise ValueError("Expected a finite, non-negative duration")
    return seconds


def _prepare(command: str) -> bytes | float:
    if not command.strip() or "\r" in command or "\n" in command:
        raise ValueError("Expected a single command without line breaks")
    if command.startswith("WAIT "):
        return _duration(float(command[5:]))
    return (command + "\r").encode("utf-8")


class TiVoConnection:
    """One serialized command queue per device, one TCP connection per batch."""

    def __init__(
        self,
        host: str,
        port: int = 31339,
        *,
        timeout: float = 10,
        response_wait: float = 1,
        command_delay: float = 0.1,
    ) -> None:
        self._host = host
        self._port = port
        self._timeout = _duration(timeout)
        self._response_wait = _duration(response_wait)
        if not self._timeout or not self._response_wait:
            raise ValueError("Connection timeout and response window must be positive")
        self._command_delay = _duration(command_delay)
        self._lock = threading.RLock()

    def sendCommands(self, commands: Iterable[str]) -> list[Response]:
        """Validate the entire batch, send in order, then read complete replies."""
        if isinstance(commands, str):
            raise TypeError("Expected an iterable of commands, not a single string")
        batch = [_prepare(command) for command in commands]
        with self._lock:
            try:
                with socket.create_connection((self._host, self._port), self._timeout) as sock:
                    if batch:
                        time.sleep(self._command_delay)
                    for item in batch:
                        if isinstance(item, float):
                            time.sleep(item)
                        else:
                            sock.sendall(item)
                            time.sleep(self._command_delay)
                    return self._read(sock)
            except (OSError, UnicodeDecodeError) as error:
                raise TiVoSocketError(
                    f"TiVo connection failed on {self._host}:{self._port}"
                ) from error

    async def send_commands_async(self, commands: Iterable[str]) -> list[Response]:
        """Run a batch off the event loop, sharing the synchronous client's lock."""
        return await asyncio.to_thread(self.sendCommands, commands)

    def _read(self, sock: socket.socket) -> list[Response]:
        # A stream of unsolicited events must not extend the response window.
        deadline = time.monotonic() + self._response_wait
        data = bytearray()
        while (remaining := deadline - time.monotonic()) > 0:
            sock.settimeout(remaining)
            try:
                chunk = sock.recv(4096)
            except TimeoutError:
                break
            if not chunk:
                break
            data.extend(chunk)
            if len(data) > 1024 * 1024:
                raise TiVoSocketError("Response exceeded 1 MiB")
        # Discard partial final frames, even if the peer closed mid-character.
        return [
            self._parseResponse(frame.decode("utf-8"))
            for raw in data.split(b"\r")[:-1]
            if (frame := raw.lstrip(b"\n")).strip()
        ]

    def fetchOnState(self) -> bool:
        replies = self.sendCommands([])
        if not replies:
            return False
        if any(reply.get("channel") for reply in replies):
            return True
        raise TiVoError("Unexpected response when reading power state")

    def setOnState(self, state: bool) -> None:
        """Toggle once if needed. Never retry a potentially successful toggle."""
        with self._lock:
            if self.fetchOnState() == state:
                return
            self.sendCommands(["IRCODE STANDBY"])
            if self.fetchOnState() != state:
                raise TiVoError("Power change was not confirmed")

    def fetchCurrentChannel(self) -> str | None:
        for reply in reversed(self.sendCommands([])):
            channel = FullChannelName(reply)
            if channel:
                return channel
        return None

    def _tune(self, command: str, channel: str | int) -> bool:
        match = re.fullmatch(r"([0-9]{1,5})(?:[- ]([0-9]{1,5}))?", str(channel))
        if not match:
            raise ValueError("Expected a numeric channel or channel-subchannel")
        major, minor = match.groups()
        target = f"{major} {minor}" if minor else major
        replies = self.sendCommands([f"{command} {target}"])
        if not replies or not replies[-1].get("channel"):
            return False
        last = replies[-1]
        if last["channel"].zfill(5) != major.zfill(5):
            return False
        sub = last.get("subChannel")
        return minor is None or (sub is not None and sub.zfill(5) == minor.zfill(5))

    def setChannel(self, channel: str | int) -> bool:
        return self._tune("SETCH", channel)

    def forceChannel(self, channel: str | int) -> bool:
        return self._tune("FORCECH", channel)

    def sendIRCode(self, code: str) -> list[Response]:
        return self.sendCommands(["IRCODE " + code])

    def sendKeyboard(self, code: str) -> list[Response]:
        return self.sendCommands(["KEYBOARD " + code])

    def sendTeleport(self, code: str) -> list[Response]:
        return self.sendCommands(["TELEPORT " + code])

    @staticmethod
    def _parseResponse(message: str) -> Response:
        fields = message.split()
        kind = fields[0] if fields else ""
        reply: Response = {"raw": message, "type": kind}
        if kind == ResponseType.CH_STATUS and len(fields) >= 3:
            reply["channel"] = fields[1]
            reply["reason"] = fields[-1]
            reply["subChannel"] = fields[2] if len(fields) == 4 else None
        elif kind == ResponseType.CH_FAILED and len(fields) >= 2:
            reply["reason"] = fields[1]
        return reply
