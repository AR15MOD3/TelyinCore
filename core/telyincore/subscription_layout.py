"""Project an already-authorized owner console request on the official subscription wire."""
from .evidence_contract import EVIDENCE_CONTRACT, HostEvidenceText

MODELS = frozenset((
    'gpt-6-astra', 'gpt-6.1-sol', 'gpt-6-luna', 'gpt-6.1-terra', 'gpt-6.2-astra',
    'gpt-6.2-sol', 'gpt-6-sol', 'gpt-5.6-luna', 'gpt-5.6-sol', 'gpt-5.6-terra',
))
NOTE_MODELS = frozenset(('gpt-6.1-terra', 'gpt-6.2-sol'))


class OwnerRule(HostEvidenceText):
    """In-memory provenance on the current host evidence rule. JSON carries only its text."""


class OwnerTail(list):
    def __init__(self, rows, boundary, model, stable_guidance, guard, recognized):
        super().__init__(rows)
        self.boundary = boundary
        self.model = model
        self.stable_guidance = stable_guidance
        self.guard = guard
        self.recognized = recognized

    def attest(self, rows, head):
        from .session import ActivePersona

        pos = len(rows) - len(self)
        if pos < 0 or rows[pos] is not self[0]:
            return rows
        rule = OwnerRule(EVIDENCE_CONTRACT)
        rule.model = self.model
        rule.known_tail = self.recognized
        rule.guard = self.guard
        rule.context = None
        if (self.recognized and len(head) == 2 and pos > 2
                and isinstance(head[0], ActivePersona) and rows[0] is head[0] and rows[1] is head[1]
                and self.stable_guidance and head[1].get('content') == self.stable_guidance
                and all(isinstance(r, dict) and r.get('role') == 'system'
                        and isinstance(r.get('content'), str) for r in [*head, *self])
                and _boundary(rows[2:pos], self.model, self.guard) is not None):
            # Reference only strings that are already present in this one assembled view.
            rule.context = tuple(r['content'] for r in self[1:])
            rule.head = tuple(r['content'] for r in head)
        rows[pos] = {**rows[pos], 'content': rule}
        return rows


def owner_rule(items, model):
    if model not in MODELS or not isinstance(items, list):
        return None
    found = [r['content'] for r in items if isinstance(r, dict) and r.get('role') == 'system'
             and type(r.get('content')) is OwnerRule]
    if len(found) == 1 and found[0].model == model:
        return found[0]
    return None


def _boundary(history, model, guard):
    """Count immutable rows through the last completed self_note assistant turn."""
    from .subscription_catalog import READ_MODELS
    expected = 'user'
    tool_name = None
    pending = None
    ids = set()
    names = set()
    cut = 0
    for i, row in enumerate(history):
        if not isinstance(row, dict):
            return None
        if set(row) == {'role', 'content'} and isinstance(row['content'], str):
            if row['role'] == 'user' and expected == 'user':
                expected = 'response'
            elif row['role'] == 'assistant' and expected == 'response':
                if tool_name == 'self_note':
                    cut = i + 1
                tool_name = None
                expected = 'user'
            else:
                return None
        elif set(row) == {'type', 'name', 'arguments', 'call_id'} and row['type'] == 'function_call':
            name, call_id = row['name'], row['call_id']
            if (expected != 'response' or not isinstance(call_id, str) or not call_id or call_id in ids
                    or not isinstance(row['arguments'], str) or not isinstance(name, str)):
                return None
            if not (name == 'tool_guide' or name == 'read_events' and model in READ_MODELS
                    or name == 'self_note' and model in NOTE_MODELS):
                return None
            ids.add(call_id)
            names.add(name)
            pending, tool_name, expected = call_id, name, 'receipt'
        elif (expected == 'receipt' and set(row) == {'type', 'call_id', 'output'}
              and row['type'] == 'function_call_output' and row['call_id'] == pending
              and isinstance(row['output'], str)):
            expected = 'response'
        else:
            return None
    if not history or expected != 'response':
        return None
    if 'self_note' in names:
        if names != {'self_note'} or guard or not cut or tool_name or history[-1].get('role') != 'user':
            return None
    return cut


def project(items, rule):
    """Preserve unknown shapes. Rebuild the live clock and facts from this request only."""
    if rule.context is None:
        return items
    pos = len(items) - 1 - len(rule.context)
    if pos <= 2 or not all(isinstance(r, dict) for r in items) or items[pos].get('content') is not rule:
        return items
    if any(r.get('role') != 'developer' or r.get('content') != text
           for r, text in zip([*items[:2], *items[pos+1:]], [*rule.head, *rule.context])):
        return items
    history = items[2:pos]
    cut = _boundary(history, rule.model, rule.guard)
    if cut is None:
        return items
    context = items[pos+1:]
    facts = context[-2]
    parts = facts['content'].split('\n', 2)
    if len(parts) != 3 or parts[0] != '〔给你的事实〕' or not parts[1].startswith('现在是 ') or not parts[2]:
        return items
    header, clock, rest = parts
    # A current receipt remains after the dialogue. Fresh facts remain after all closed writes.
    trailing_guard = context[2:-3]
    static = [*context[:2], context[-3], {**facts, 'content': header+'\n'+rest}, context[-1]]
    return [*items[:2], items[pos], *history[:cut], *static, *history[cut:],
            *trailing_guard, {**facts, 'content': header+'\n'+clock}]
