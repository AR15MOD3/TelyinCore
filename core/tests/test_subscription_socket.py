import asyncio
import json
from contextlib import aclosing, asynccontextmanager
from unittest.mock import AsyncMock

import pytest
from websockets.protocol import State

from telyincore import subscription_socket as wire
from telyincore.transport import HttpxTransport, OwnerSubscriptionHeaders, PreOpenCancelled, TransportError


class Connection:
    state = State.OPEN

    def __init__(self):
        self.packets = []
        self.close = AsyncMock()

    async def send(self, frame):
        self.packets.append(json.loads(frame))

    async def recv(self):
        return json.dumps({'type':'response.completed', 'response':{'model':self.packets[-1]['model']}})


def body(model):
    return {'model':model, 'store':False, 'stream':True, 'input':[{'role':'user','content':'hello'}]}


SOL = 'gpt-6.2-sol'
TERRA = 'gpt-6.1-terra'
BASE = 'https://api.openai.com/v1'


async def request(client, model, headers, **kwargs):
    async with aclosing(client.stream_chat(BASE, body(model), frame_idle_ms=3000,
                                          request_headers=headers, **kwargs)) as frames:
        return [chunk async for chunk in frames]


def test_shared_full_requests_rebind_before_using_new_credentials(monkeypatch):
    async def run():
        first, second = Connection(), Connection()
        opener = AsyncMock(side_effect=[first,second])
        monkeypatch.setattr(wire,'OfficialConnection',opener)
        client = HttpxTransport()
        headers = OwnerSubscriptionHeaders(Authorization='Bearer test-one')
        try:
            for model in (SOL,TERRA,SOL):
                events = await request(client,model,headers)
                assert len(events)==1 and model.encode() in events[0]
            assert [p['model'] for p in first.packets] == [SOL,TERRA,SOL]
            assert all(p['input']==body(SOL)['input'] and 'previous_response_id' not in p and
                       'stream' not in p for p in first.packets)
            await request(client,SOL,OwnerSubscriptionHeaders(Authorization='Bearer test-two'))
            first.close.assert_awaited_once()
            assert opener.await_count==2 and len(second.packets)==1
        finally:
            await client.aclose()
        second.close.assert_awaited_once()
    asyncio.run(run())


def test_error_after_send_does_not_replay_and_signal_prevents_new_request(monkeypatch):
    async def run():
        connection = Connection()
        connection.recv = AsyncMock(side_effect=OSError())
        opener = AsyncMock(return_value=connection)
        monkeypatch.setattr(wire,'OfficialConnection',opener)
        client = HttpxTransport()
        headers = OwnerSubscriptionHeaders(Authorization='Bearer test')
        try:
            stopped = asyncio.Event()
            stopped.set()
            with pytest.raises(PreOpenCancelled):
                await request(client,SOL,headers,signal=stopped)
            opener.assert_not_awaited()
            with pytest.raises(TransportError) as error:
                await request(client,SOL,headers)
            assert not error.value.retryable and len(connection.packets)==1
            connection.close.assert_awaited_once()
        finally:
            await client.aclose()
    asyncio.run(run())


def test_handshake_fallback_and_plain_api_or_fenced_calls_keep_http(monkeypatch):
    async def run():
        class Response:
            status_code=200
            async def aiter_bytes(self):
                yield b'original-http'
        @asynccontextmanager
        async def http(*args):
            yield Response()
        opener=AsyncMock(side_effect=OSError())
        monkeypatch.setattr(wire,'OfficialConnection',opener)
        client=HttpxTransport()
        monkeypatch.setattr(client,'_response_stream',http)
        headers=OwnerSubscriptionHeaders(Authorization='Bearer fixture')
        try:
            for model, security in [(SOL,headers),(TERRA,dict(headers)),('other-model',headers)]:
                assert await request(client,model,security)==[b'original-http']
            client._send_fence=lambda unused: None
            assert await request(client,SOL,headers)==[b'original-http']
            opener.assert_awaited_once()
        finally:
            await client.aclose()
    asyncio.run(run())
