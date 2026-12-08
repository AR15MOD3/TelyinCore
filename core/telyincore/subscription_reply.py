"""Delivery guidance for an attested owner console using the Luna subscription."""
FIRST = (
    '当前回答发往本机控制台。先读用户这次要你做的事。'
    '若只要求确认、复述或原样回复，直接输出所要的普通正文即可。'
    '用户给出的物品属性、临时标记或引用不等于本人的偏好。'
    '若还明确要求记住本人偏好、保存做法或查询原文，则照常使用对应工具，再按指定格式回复。'
)
AFTER = (
    '现在处理刚返回的工具结果。若回执已经给出用户要的原文、字段或校验码，'
    '请在本机控制台的普通助手正文直接写出所要的内容，写完即完成本轮。'
    'finish_turn 会静默结束，QQ 发送工具会发往其他渠道。'
    '若还有未完成的步骤或确实缺少依据，继续所需的操作；若执行失败，按回执如实处理。'
)

def guide_request(body):
    items = body.get('input')
    if not isinstance(items, list) or not all(isinstance(row, dict) for row in items):
        return body
    latest_user = next((i for i in reversed(range(len(items))) if items[i].get('role') == 'user'), None)
    if latest_user is None or not isinstance(items[latest_user].get('content'), str):
        return body
    tail = [row for row in items[latest_user + 1:] if row.get('role') != 'developer']
    if not tail:
        hint = FIRST
    else:
        if tail[-1].get('type') != 'function_call_output':
            return body
        pending = set()
        seen = set()
        for row in tail:
            if row.get('role') == 'assistant':
                continue
            kind = row.get('type')
            call_id = row.get('call_id')
            if not isinstance(call_id, str) or not call_id:
                return body
            if kind == 'function_call' and call_id not in seen:
                seen.add(call_id)
                pending.add(call_id)
            elif kind == 'function_call_output' and call_id in pending:
                pending.remove(call_id)
            else:
                return body
        if pending:
            return body
        hint = AFTER
    instruction = {'role': 'developer', 'content': hint}
    if items[-1] == instruction:
        return body
    return {**body, 'input': [*items, instruction]}
