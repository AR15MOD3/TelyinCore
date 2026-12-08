"""One serial Responses WebSocket per console, sending the full current input on each call."""
import asyncio
import hashlib
import json

import httpx
from websockets.asyncio.client import connect
from websockets.exceptions import InvalidHandshake, WebSocketException
from websockets.protocol import State

from .transport import OpenStreamCancelled, PreOpenCancelled, TransportError, USER_AGENT, _to_llm_error, stream_failure

SOCKET = 'wss://api.openai.com/v1/responses'



class HandshakeUnavailable(Exception):
    """No response.create frame was sent. The normal HTTP path may be used."""


class OfficialConnection(connect):
    def process_redirect(self, exc):
        # Credentials are valid only for the selected official origin.
        return exc


class SubscriptionSocket:
    def __init__(self):
        self.connection = None
        self.binding = None
        self.busy = False

    async def close(self):
        connection, self.connection = self.connection, None
        self.binding = None
        if connection is not None:
            await connection.close()

    async def stream(self, body, headers, proxy, check, signal, idle_seconds):
        self.busy = True
        completed = False
        try:
            binding = (proxy, hashlib.sha256(json.dumps(sorted(headers.items())).encode()).digest())
            if signal is not None and signal.is_set():
                raise PreOpenCancelled('request cancelled before subscription connection')
            if self.connection is None or self.connection.state is not State.OPEN or self.binding != binding:
                await self.close()
                if check is not None:
                    check()
                try:
                    self.connection = await OfficialConnection(
                        SOCKET, proxy=proxy, additional_headers=headers, user_agent_header=USER_AGENT,
                        open_timeout=min(15, idle_seconds), close_timeout=2, max_size=8*1024*1024,
                    )
                except (OSError, TimeoutError, InvalidHandshake) as exc:
                    raise HandshakeUnavailable from exc
                self.binding = binding

            if signal is not None and signal.is_set():
                raise PreOpenCancelled('request cancelled before subscription send')
            payload = {k:v for k,v in body.items() if k != 'stream'}
            frame = json.dumps({**payload, 'type':'response.create'}, ensure_ascii=False, allow_nan=False)
            if check is not None:
                check()
            # A failure after send starts cannot safely be replayed as an HTTP request.
            try:
                await self.connection.send(frame)
                while True:
                    raw = await asyncio.wait_for(self.connection.recv(), idle_seconds)
                    if signal is not None and signal.is_set():
                        raise OpenStreamCancelled('request cancelled during subscription stream')
                    event = json.loads(raw)
                    kind = event['type']
                    if kind in ('codex.response.metadata', 'response.metadata', 'responsesapi.websocket_timing'):
                        continue
                    if kind == 'error':
                        status = event.get('status')
                        if type(status) is not int or not 400 <= status <= 599:
                            raise stream_failure(event.get('error', event))
                        raise _to_llm_error(httpx.Response(status, json={'error':event.get('error')}),
                                            secrets=headers.values())
                    completed = kind == 'response.completed'
                    yield ('data: ' + json.dumps(event, ensure_ascii=False) + '\n\n').encode()
                    if completed or kind in ('response.failed','response.incomplete'):
                        return
            except (OSError, TimeoutError, WebSocketException, ValueError, KeyError, TypeError):
                raise TransportError('subscription stream ended without a confirmed response', retryable=False) from None
        finally:
            try:
                if not completed:
                    await self.close()
            finally:
                self.busy = False
