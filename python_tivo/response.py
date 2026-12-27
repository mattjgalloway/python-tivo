"""Helpers for replies from the network remote-control protocol."""

from typing import TypedDict

from .const import ResponseType


class Frame(TypedDict):
    raw: str
    type: str


class Response(Frame, total=False):
    channel: str
    subChannel: str | None
    reason: str


def IsChannelStatus(response: Response) -> bool:
    return response["type"] == ResponseType.CH_STATUS


def IsInvalidKey(response: Response) -> bool:
    return response["type"] == ResponseType.INVALID_KEY


def FullChannelName(response: Response) -> str | None:
    channel = response.get("channel")
    if not IsChannelStatus(response) or not channel:
        return None
    sub = response.get("subChannel")
    return f"{channel}-{sub}" if sub else channel
