"""Shorten only reviewed subscription wire descriptions. Keep the registered catalog intact."""
from hashlib import sha256
import json

DESCRIPTIONS = {
    'profile_add': '只记本轮对应作者有原话依据、值得独立保留的一件事实或计划。保留时间、否定、程度、条件及尚未决定/完成；单次经历不推长期性格。近期自述和明确自报的称呼无需重复或实名证明；玩笑和引语不作长期称呼。单人省 who，多人只填本轮实际作者账号；旧群史仅帮助理解去重，他人的话或图片不作本人证据。猜测或归属不明不记，不因画像为空补写。预测可用 experience_note 分记原话与推断；等结果用 attention_update 的 changes.waiting_for，另有独立事实或明确要求才分记。交流反馈用 communication_preference；情绪或关系影响用 emotion_update。审核后分类，未知参数整次拒绝，standing/favor 不受理；weight 仅表事实轻重。不可转存自述、观察更正或做法绕过审核。',
    'read_events': '查当前授权范围内的原始事件、旧对话和工具回执；私聊不含别人的私聊或群聊，可用会话历史工具补查本会话。事件 event:N 按 cursor=N 读；旧对话或工具回执用 store=records，可跨交接、按时间查，旧记录同样相关。核对约定先筛 user，核对旧回复或执行结果再查 assistant/tools；all 可能包含本轮检索引用。已标完整的正文可直接作证据；翻页沿用筛选和 before，不要只改 limit。逐字复制 record_ref 读原文，offset 续读；参数错误仅修正该项。证据够用即停，无新线索不重复检索或穷举同义词。回答保留覆盖、未完成和降级限制，未查到不能证明不存在。',
    'kb_search': '查知识库中的地点、角色事实、词语释义及已收录资料。被问是否收录某项或某文件有哪些条目时先查。k 是文件数（默认5）；默认返回命中摘录，命中文件名且有小节时返回目录和前几节。指定行窗用 lines/from_line，按文件名续读用 kb_read。',
    'experience_note': '保存待验证经验或补充支持、反驳、更正；首次 pending。观察和解释分填。人物预测须以 current（本轮唯一作者）或发言账号为 subject，observation 逐字引本人本轮原话，interpretation 写具体推断；无原话先搁置。可引可读事件或工具回执。人物观察不进入已确认画像，无需另写画像。',
    'skill_note': '记录可复用的沟通做法或操作流程，填 kind、适用条件、步骤及何时调整。名称作文件名，写触发情景；引语放正文。可引用 [[知识ID]]、[[sk-0001]] 或 [[event:123]]。已有待分类做法用 overwrite 和 kind 归类，保留旧版。交流偏好用 communication_preference，设定或宪法用 propose_change。勿代存人物事实、计划、失败回执或知识正文。',
}

def fingerprint(tool):
    return sha256(json.dumps(tool,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()

def compact_catalog(tools):
    result = []
    for tool in tools:
        name = tool.get('name')
        if name in DESCRIPTIONS and fingerprint(tool) == REVIEWED[name]:
            tool = {**tool, 'description': DESCRIPTIONS[name]}
        result.append(tool)
    return result

# A changed declaration keeps its current complete text until reviewed.
REVIEWED = {
    'profile_add': '40dd60b88f029010971b6fba0119d740aa33034e140b22aa667669117a989512',
    'experience_note': '9449f19fc03ab263e28f33c1c4225a1e986129eb0026f0e3b8e6d756a49c2918',
    'kb_search': 'd13a4ffc939ca65a391ffae4f839f44023804b223c94a465186fd6ed159cecfb',
    'read_events': '3204abb5768312775566821d41892f957e585494e9ead074ab6cf51e48b0194e',
    'skill_note': '52d13a93439390cc12ba616b1cb7939d5ee2f5d8cf81c7d65832e710014a03e0',
}

READ_SCHEMAS = {
    'read_events': REVIEWED['read_events'],
    'tool_guide': 'febe8d9e4cf546082655a97705fd99d2d83f311ea5c6397e8a90a9d83ec11e15',
}
READ_MODELS = frozenset((
    'gpt-6-astra','gpt-6.1-sol','gpt-6-luna',
    'gpt-6.1-terra','gpt-6.2-astra','gpt-6.2-sol',
))

def wire_catalog(tools, model):
    if model not in READ_MODELS:
        return tools
    revised = compact_catalog(tools) if model == 'gpt-6.2-sol' else list(tools)
    for i, tool in enumerate(tools):
        expected = READ_SCHEMAS.get(tool.get('name'))
        if expected and fingerprint(tool) == expected:
            revised[i] = {**revised[i], 'strict': False}
    return revised
