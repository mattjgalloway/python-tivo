import asyncio
import socket
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from python_tivo import TiVoConnection, TiVoError, TiVoSocketError


class ConnectionTests(unittest.TestCase):
    def box(self, respond):
        server = socket.create_server(("127.0.0.1", 0))
        server.settimeout(3)
        self.addCleanup(server.close)

        def run():
            with server.accept()[0] as client:
                client.settimeout(2)
                respond(client)

        pool = ThreadPoolExecutor(max_workers=1)
        self.addCleanup(pool.shutdown)
        future = pool.submit(run)
        self.addCleanup(future.result, timeout=4)
        return TiVoConnection(*server.getsockname(), response_wait=0.2, command_delay=0.01)

    def test_split_frames_and_last_channel(self):
        def respond(sock):
            sock.sendall(b"CH_STATUS 0001 LOCAL\r\nCH_STA")
            sock.sendall(b"TUS 0101 2 REMOTE\r")

        self.assertEqual(self.box(respond).fetchCurrentChannel(), "0101-2")

    def test_tune(self):
        def respond(sock):
            self.assertEqual(sock.makefile("rb").read(10), b"SETCH 101\r")
            sock.sendall(b"CH_STATUS 0101 REMOTE\r")

        self.assertTrue(self.box(respond).setChannel("101"))

    def test_force_rejected(self):
        def respond(sock):
            self.assertEqual(sock.makefile("rb").read(12), b"FORCECH 202\r")
            sock.sendall(b"CH_FAILED NO_LIVE\r")

        self.assertFalse(self.box(respond).forceChannel("202"))

    def test_empty_eof(self):
        self.assertFalse(self.box(lambda sock: None).fetchOnState())

    def test_invalid_and_incomplete_frames(self):
        box = self.box(lambda s: s.sendall(b"CH_STATUS\rOTHER\rCH_STA"))
        self.assertEqual([r["raw"] for r in box.sendCommands([])], ["CH_STATUS", "OTHER"])

    def test_async_and_local_wait(self):
        def respond(sock):
            self.assertEqual(sock.makefile("rb").read(12), b"IRCODE PLAY\r")
            sock.sendall(b"INVALID_KEY\r")

        replies = asyncio.run(self.box(respond).send_commands_async(["WAIT 0", "IRCODE PLAY"]))
        self.assertEqual(replies[0]["type"], "INVALID_KEY")

    def test_transport_failure_preserves_cause_and_releases_lock(self):
        box = TiVoConnection("127.0.0.1")
        with patch("socket.create_connection", side_effect=ConnectionRefusedError):
            for _ in range(2):
                with self.assertRaises(TiVoSocketError) as error:
                    box.fetchOnState()
                self.assertIsInstance(error.exception.__cause__, ConnectionRefusedError)

    def test_reject_line_breaks(self):
        with self.assertRaises(ValueError):
            TiVoConnection("127.0.0.1").setChannel("1\rIRCODE PLAY")

    def test_power_change_is_idempotent(self):
        box = TiVoConnection("127.0.0.1")
        with patch.object(box, "sendCommands", return_value=[]) as send:
            box.setOnState(False)
            send.assert_called_once_with([])

    def test_silent_connected_device(self):
        # The server stays open until our client's deadline closes the socket.
        box = self.box(lambda sock: self.assertEqual(sock.recv(1), b""))
        self.assertFalse(box.fetchOnState())

    def test_wait_rejected_before_sending_any_commands(self):
        for delay in ["NaN", "-1", "inf", "oops"]:
            with self.subTest(delay=delay), self.assertRaises(ValueError):
                TiVoConnection("127.0.0.1").sendCommands(["SETCH 202", f"WAIT {delay}"])

    def test_channel_confirmation_including_subchannel(self):
        box = TiVoConnection("127.0.0.1")
        with patch.object(box, "sendCommands") as send:
            send.return_value = [box._parseResponse("CH_STATUS 007 2 LOCAL")]
            self.assertTrue(box.setChannel("7-2"))
            send.assert_called_once_with(["SETCH 7 2"])
            self.assertFalse(box.setChannel("7-3"))

    def test_key_helpers(self):
        box = TiVoConnection("127.0.0.1")
        with patch.object(box, "sendCommands") as send:
            box.sendIRCode("PLAY")
            send.assert_called_with(["IRCODE PLAY"])
            box.sendKeyboard("KBDENTER")
            send.assert_called_with(["KEYBOARD KBDENTER"])
            box.sendTeleport("GUIDE")
            send.assert_called_with(["TELEPORT GUIDE"])

    def test_standby_toggles_once_and_verifies(self):
        box = TiVoConnection("127.0.0.1")
        status = box._parseResponse("CH_STATUS 101 LOCAL")
        with patch.object(box, "sendCommands", side_effect=[[status], [], []]) as send:
            box.setOnState(False)
            self.assertEqual(
                [item.args[0] for item in send.call_args_list], [[], ["IRCODE STANDBY"], []]
            )

    def test_invalid_duration(self):
        for settings in [
            {"timeout": 0},
            {"response_wait": -1},
            {"response_wait": 0},
            {"command_delay": float("nan")},
        ]:
            with self.subTest(settings=settings), self.assertRaises(ValueError):
                TiVoConnection("127.0.0.1", **settings)

    def test_unexpected_reply_does_not_trigger_standby(self):
        box = TiVoConnection("127.0.0.1")
        with patch.object(box, "sendCommands", return_value=[box._parseResponse("OTHER")]) as send:
            with self.assertRaises(TiVoError):
                box.setOnState(False)
            send.assert_called_once_with([])

    def test_unconfirmed_power_change_is_not_replayed(self):
        box = TiVoConnection("127.0.0.1")
        with patch.object(box, "sendCommands", return_value=[]) as send:
            with self.assertRaises(TiVoError):
                box.setOnState(True)
            self.assertEqual(
                [item.args[0] for item in send.call_args_list], [[], ["IRCODE STANDBY"], []]
            )

    def test_invalid_utf8_is_a_transport_error(self):
        box = self.box(lambda sock: sock.sendall(b"\xff\r"))
        with self.assertRaises(TiVoSocketError) as error:
            box.sendCommands([])
        self.assertIsInstance(error.exception.__cause__, UnicodeDecodeError)

    def test_missing_subchannel_never_confirms_zero(self):
        box = TiVoConnection("127.0.0.1")
        with patch.object(
            box, "sendCommands", return_value=[box._parseResponse("CH_STATUS 7 LOCAL")]
        ):
            self.assertFalse(box.setChannel("7-0"))
