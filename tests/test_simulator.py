"""Optional end-to-end test using the node-tivo loopback simulator."""

import asyncio
import os
import subprocess
import unittest

from python_tivo import TiVoConnection

SIMULATOR = os.environ.get("TIVO_SIMULATOR")


@unittest.skipUnless(SIMULATOR, "Set TIVO_SIMULATOR to node-tivo/test/simulator.js")
class SimulatorTests(unittest.TestCase):
    def test_live_sequence(self):
        with subprocess.Popen(
            ["node", SIMULATOR, "0"], stdout=subprocess.PIPE, text=True
        ) as simulator:
            try:
                address = simulator.stdout.readline().strip().split()[-1]
                host, port = address.split(":")
                self.assertEqual(host, "127.0.0.1")
                client = TiVoConnection(host, int(port), command_delay=0.01, response_wait=0.2)
                self.assertEqual(client.fetchCurrentChannel(), "101")
                self.assertTrue(client.setChannel("202"))
                self.assertEqual(client.fetchCurrentChannel(), "202")
                client.setOnState(False)
                self.assertFalse(client.fetchOnState())
                client.setOnState(True)
                replies = asyncio.run(client.send_commands_async([]))
                self.assertEqual(replies[0]["channel"], "202")
            finally:
                simulator.terminate()
