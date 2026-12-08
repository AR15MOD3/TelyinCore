import asyncio
import copy
from types import SimpleNamespace

import pytest

from telyincore.chatgpt_subscription import API_BASE, subscription_body
from telyincore.evidence_contract import EVIDENCE_CONTRACT, HostEvidenceText
from telyincore.generate import build_body
from telyincore.note import Record
from telyincore.owner_tick import OWNER_SCOPE
from telyincore.protocol import ChatTransport, shape
from telyincore.session import ActivePersona, Session
from telyincore.session_view import ScopedSession
from telyincore.subscription_layout import OwnerTail, OwnerRule, owner_rule

MODEL = 'gpt-6.2-sol'
TOOL = {'type': 'function', 'name': 'self_note', 'description': 'custom original', 'parameters': {}}
FACTS = '〔给你的事实〕\n现在是 12月8日。\n本轮事实'


def msg(role, content):
    return {'role': role, 'content': content}


def prepare(history, model=MODEL, guard=False):
    head = [ActivePersona(msg('system', 'current persona')), msg('system', 'stable')]
    tail = OwnerTail([msg('system', HostEvidenceText(EVIDENCE_CONTRACT)), msg('system', 'channel'),
                      msg('system', 'scene'), *([msg('system', 'receipt guard')] if guard else []),
                      msg('system', 'identity'), msg('system', FACTS), msg('system', 'nav')],
                     None, model, 'stable', guard, True)
    rows = tail.attest([*head, *history, *tail], head)
    config = SimpleNamespace(model=model, tools=[TOOL], thinking=True, max_tokens=256)
    return build_body(config, rows)


def wire(body):
    return subscription_body(shape('responses', copy.deepcopy(body), base_url=API_BASE), API_BASE)


def test_scoped_session_only_attests_visible_current_record(tmp_path):
    session = Session(tmp_path/'session.jsonl')
    record = Record(text='hello', scope=OWNER_SCOPE)
    session.append(record)
    actual = session.records()[-1]
    scoped = ScopedSession(session, lambda: OWNER_SCOPE, lambda _: ())
    head = [ActivePersona(msg('system', 'current persona')), msg('system', 'stable')]
    tail = OwnerTail([msg('system', HostEvidenceText(EVIDENCE_CONTRACT)), msg('system','channel'),
                      msg('system','scene'), msg('system','identity'), msg('system',FACTS),
                      msg('system','nav')], session.latest_history_boundary(), MODEL, 'stable', False, True)
    rows = scoped.outbound(head, tail)
    assert isinstance(owner_rule(rows, MODEL), OwnerRule)
    tail.boundary = (1, Record(text='hello', scope=OWNER_SCOPE))
    assert owner_rule(scoped.outbound(head, tail), MODEL) is None
    assert owner_rule(scoped.outbound(head, list(tail)), MODEL) is None


def test_current_clock_and_closed_write_order():
    call = {'type':'function_call','call_id':'abc','name':'self_note','arguments':'{"note":"一"}'}
    receipt = {'type':'function_call_output','call_id':'abc','output':'precise handler receipt'}
    history = [msg('user','first'), call, receipt, msg('assistant','closed'), msg('user','second')]
    body = prepare(history)
    body['instructions'] = 'base instructions'
    original = copy.deepcopy(body)
    projected = wire(body)
    assert body == original and projected['instructions'] == 'base instructions'
    items = projected['input']
    assert items[0]['type'] == 'additional_tools' and items[0]['tools'] == [TOOL]
    assert items[4:8] == history[:4]
    assert [i['content'] for i in items[8:]] == [
        'channel','scene','identity','〔给你的事实〕\n本轮事实','nav','second','〔给你的事实〕\n现在是 12月8日。']
    assert wire(prepare(history, model='gpt-6-astra'))['input'][-1]['type'] == 'additional_tools'
    for bad in (
        [*history[:2], {**receipt, 'call_id':'unknown'}, *history[3:]],
        [history[0], {**call,'name':'profile_add'}, *history[2:]],
        [*history[:3], history[-1]], history[:3],
        [*history[:4], msg('system','old priority rule'), history[-1]],
    ):
        assert wire(prepare(bad))['input'][-1]['type'] == 'additional_tools'
    assert wire(prepare(history, guard=True))['input'][-1]['type'] == 'additional_tools'


def test_only_generated_evidence_can_authorize_projection():
    body = prepare([msg('user','hello')])
    marker = owner_rule(body['input'], MODEL)
    assert marker is not None
    assert wire(body)['input'][0]['type'] == 'additional_tools'
    stale = {**body, 'model':'gpt-6.1-terra'}
    assert wire(stale)['input'][-1]['type'] == 'additional_tools'
    plain = [dict(r, content=str(r['content'])) for r in body['input']]
    assert wire({**body, 'input':plain})['input'][-1]['type'] == 'additional_tools'
    with pytest.raises(Exception, match='官方'):
        subscription_body(body, 'https://other.invalid/v1')


def test_protocol_keeps_normal_observers_and_forwards_only_trusted_headers():
    from telyincore.transport import OwnerSubscriptionHeaders
    class Probe(Exception):
        pass
    class Wire:
        async def stream_chat(self, base_url, body, **options):
            captured.append((body, options.get('request_headers')))
            raise Probe()
            yield
    class Manager:
        def access_token(self):
            return 'test-only'
    captured = []
    async def execute(auth, body):
        adapter = ChatTransport(Wire(), kind_of=lambda:'responses',
              values_of=lambda:{'auth':auth, '_subscription':Manager()})
        with pytest.raises(Probe):
            async for _ in adapter.stream_chat(API_BASE, body, frame_idle_ms=1000):
                pass
    body = prepare([msg('user','hello')])
    asyncio.run(execute('chatgpt', body))
    assert captured[-1][0]['input'][0]['type'] == 'additional_tools'
    assert type(captured[-1][1]) is OwnerSubscriptionHeaders
    assert captured[-1][1] == {'Authorization':'Bearer test-only'}
    public = {**body, 'input':[msg('user','hello')]}
    asyncio.run(execute('chatgpt', public))
    assert type(captured[-1][1]) is dict
    asyncio.run(execute('api_key', body))
    assert captured[-1][1] is None and 'tools' in captured[-1][0]


def test_admitted_activity_is_kept_after_current_user_and_before_clock():
    head = [ActivePersona(msg('system', 'persona')), msg('system', 'stable')]
    tail = OwnerTail([msg('system', HostEvidenceText(EVIDENCE_CONTRACT)), msg('system','channel'),
                      msg('system','scene'), msg('system','fresh activity'), msg('system','receipt guard'),
                      msg('system','identity'), msg('system',FACTS), msg('system','nav')],
                     None, MODEL, 'stable', True, True)
    rows = tail.attest([*head,msg('user','latest'),*tail],head)
    result = wire(build_body(SimpleNamespace(model=MODEL, tools=[TOOL], thinking=True, max_tokens=256),rows))
    assert [r['content'] for r in result['input'][-4:]] == [
        'latest', 'fresh activity', 'receipt guard','〔给你的事实〕\n现在是 12月8日。']


def test_short_receipts_have_bounded_budget_and_luna_only_uses_its_own_console_guidance():
    from telyincore.protocol import _fold_old_outputs, FOLDED_TOOL_OUTPUT
    from telyincore.subscription_reply import FIRST, AFTER
    receipts = [{'type':'function_call_output', 'call_id':str(i), 'output':'x'*256} for i in range(50)]
    assert sum(r['output']==FOLDED_TOOL_OUTPUT for r in _fold_old_outputs(receipts, retain_small=True)) == 10
    assert sum(r['output']==FOLDED_TOOL_OUTPUT for r in _fold_old_outputs(receipts)) == 42
    body = prepare([msg('user','repeat')], model='gpt-6-luna')
    assert wire(body)['input'][-1] == msg('developer',FIRST)
    assert wire({**body, 'input':[msg('user','repeat')]})['input'][-1]['type'] == 'additional_tools'
    call = {'type':'function_call','name':'tool_guide','call_id':'1','arguments':'{}'}
    receipt = {'type':'function_call_output','call_id':'1','output':'tool result'}
    result = wire(prepare([msg('user','find'),call,receipt],model='gpt-6-luna'))
    assert result['input'][-1] == msg('developer',AFTER)
    assert receipt in result['input']


def test_local_input_journal_is_required_by_real_console(tmp_path, monkeypatch):
    from telyincore import console as cm
    from telyincore.config import Config
    from telyincore.local_observations import bind

    class Subscribed(Config):
        kind = 'responses'

    def facts():
        return '现在是 12月8日。\n本轮事实'
    facts.stable_prefix = 'stable'
    facts.clock_first = True
    monkeypatch.setattr(cm, '_the_prefix_head', lambda *a, **kw:[ActivePersona(msg('system','persona'))])
    monkeypatch.setattr(cm, '_current_channel_rows', lambda *a:[msg('system','channel'),msg('system','scene')])

    async def trial():
        c = cm.Console(write=lambda s:None)
        config = Subscribed(API_BASE, MODEL, 256, True, tools=(TOOL,))
        c.assemble(root=tmp_path, config=config, transport=object(), persona_root=tmp_path, read=lambda:c.read_observations(asyncio.Event().wait),
                   channel=lambda:'console', channel_at_tail=True, facts=facts,
                   identity_hint=lambda:'identity', linked_accounts=lambda _:())
        c.memory_navigation_hint = lambda:'nav'
        bind(c, tmp_path/'delivery')
        c.observe_line('first')
        batch = await asyncio.wait_for(c._take_a_batch(), 3)
        assert batch is c._owner_prompt_batch
        c._active_batch = batch
        tail = c.session.the_tail()
        assert isinstance(tail, OwnerTail) and tail.recognized
        assert any('宿主调度' in r['content'] for r in tail)
        scoped = ScopedSession(c.session, lambda:OWNER_SCOPE, lambda _:())
        body = build_body(config, scoped.outbound(c._head_cell(), tail))
        sent = wire(body)['input']
        assert sent[0]['type'] == 'additional_tools'
        assert '宿主调度' in sent[-2]['content'] and '现在是' in sent[-1]['content']
        del c._owner_prompt_batch
        assert type(c.session.the_tail()) is list

    asyncio.run(trial())
