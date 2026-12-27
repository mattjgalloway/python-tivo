# python-tivo

[![Test](https://github.com/mattjgalloway/python-tivo/actions/workflows/test.yml/badge.svg)](https://github.com/mattjgalloway/python-tivo/actions/workflows/test.yml) · [MIT license](LICENSE)

Control a TiVo DVR over your local network from Python 3.10 or newer. The client uses only the Python standard library. Enable network remote control on the DVR, then run `python -m pip install .` in this repository.

## Install from source

The examples use the current checkout. Create an isolated environment so you can test it independently of any installed release.

```sh
git clone https://github.com/mattjgalloway/python-tivo.git
cd python-tivo
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
```

To try it without hardware, start the [node-tivo simulator](https://github.com/mattjgalloway/node-tivo#simulator) in another terminal and use `127.0.0.1` below. A fresh simulator starts on channel 101. Its playback controls only record commands.

## Connect

```python
from python_tivo import TiVoConnection, TiVoSocketError, IRCodeCommand

dvr = TiVoConnection("192.168.1.100")  # Default TCP port 31339
try:
    print(dvr.fetchCurrentChannel())
    if dvr.setChannel("101"):
        dvr.sendIRCode(IRCodeCommand.PLAY)
except TiVoSocketError as exc:
    print(exc, exc.__cause__)
```

Use one client per DVR to serialize commands. Each batch opens a new connection. The optional keyword arguments `timeout=10`, `response_wait=1` and `command_delay=0.1` set the connection/write timeout, reply collection window and command pacing in seconds. Device and firmware timing may vary.

- `fetchCurrentChannel()` returns the latest reported channel, including any subchannel, or `None`. Leading zeroes are preserved.
- `setChannel("7-2")` and `forceChannel(101)` return a boolean indicating whether the final response confirms the channel.
- `sendIRCode`, `sendKeyboard` and `sendTeleport` return a list of reply dictionaries. Each includes `type` and `raw`. Channel replies also include `channel`, `subChannel` and `reason`.
- `fetchOnState()` treats channel status as on and a silent connection as standby. A network error raises `TiVoSocketError`. Unexpected status raises `TiVoError`.
- `setOnState(False)` checks the current state, sends a single standby toggle if needed, then checks again. It raises `TiVoError` if the result cannot be confirmed. This replaces the previous double toggle. Verify this behaviour on your model before automating power changes.

## Send a batch

Pass one command per string to `sendCommands`. The client adds carriage returns and rejects embedded line breaks. `WAIT` pauses locally. A command can succeed without a reply.

```python
from python_tivo import SpecialCommand

replies = dvr.sendCommands(["IRCODE PAUSE", SpecialCommand.WAIT(1), "IRCODE PLAY"])
```

Within an async function use `await dvr.send_commands_async(["SETCH 101"])`. It offloads the same serialized batch to an asyncio worker thread. Cancelling the await does not stop a batch already in progress.

## Troubleshooting

If the connection is refused, check that network remote control is enabled, the host and TCP port are correct and no other client is holding the connection. For a slow device, increase `response_wait` before retrying a read. Verify the current state before repeating a power toggle. Keep the DVR port on a trusted LAN.

## Testing

Run `python -m unittest discover -s tests -v`. Local fixtures listen on loopback only. To include the end-to-end test, install Node.js and clone [node-tivo](https://github.com/mattjgalloway/node-tivo) beside this repository.

```sh
TIVO_SIMULATOR=../node-tivo/test/simulator.js python -m unittest discover -s tests -v
```

CI runs both sets of tests. The simulator models channel changes and standby. It cannot confirm physical hardware behaviour.

To download a tested wheel, run the **Test** workflow manually in GitHub Actions, or push a version tag starting with `v`. Download the **python-tivo-wheel** artifact after all Python versions pass. The workflow does not publish to PyPI.
