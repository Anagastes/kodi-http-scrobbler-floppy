from __future__ import annotations

import json
import xbmc

from typing import Any


def jsonrpc_request(method: str, params: Any = None) -> Any:
    request = {"jsonrpc": "2.0", "method": method, "id": 1}
    if params is not None:
        request["params"] = params
    request_json = json.dumps(request)
    log_message(f"Sending JSON-RPC request: {request_json}", level=xbmc.LOGDEBUG)
    response_json = xbmc.executeJSONRPC(request_json)
    log_message(f"Response from JSON-RPC request: {response_json}", level=xbmc.LOGDEBUG)
    return json.loads(response_json).get("result")


def show_message(message: str) -> None:
    jsonrpc_request("GUI.ShowNotification", {"title": "HTTP Scrobbler for Floppy", "message": message})


def log_message(message: str, level: int) -> None:
    xbmc.log(msg=f"HTTP Scrobbler for Floppy: {message}", level=level)
