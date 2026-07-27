% Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
% 业务规则知识库 - Prolog 规则引擎示例
%
% 此文件展示如何用一阶逻辑表达复杂业务规则。
% 规则通过 matches/1 谓词返回匹配结果。
%
% 使用方式:
%   engine.load("business.pl")
%   engine.query("matches(X)", {"text": "我想下单购买"})

% ============ 意图识别规则 ============

% 订单意图识别
% 当文本包含订单相关关键词时，匹配订单意图
matches('intent:order') :-
    env(text, Text),
    contains_any(Text, ['订单', '下单', '购买', '买', '订购']).

% 投诉意图识别
% 当文本包含投诉相关关键词时，匹配投诉意图
matches('intent:complaint') :-
    env(text, Text),
    contains_any(Text, ['投诉', '不满', '差评', '退款', '退货']).

% 咨询意图识别
% 当文本包含咨询相关关键词时，匹配咨询意图
matches('intent:inquiry') :-
    env(text, Text),
    contains_any(Text, ['请问', '咨询', '问一下', '怎么', '如何', '多少']).

% 问候意图识别
% 当文本包含问候关键词时，匹配问候意图
matches('intent:greeting') :-
    env(text, Text),
    contains_any(Text, ['你好', '您好', '早上好', '下午好', '晚上好', 'hi', 'hello']).

% ============ 优先级规则 ============

% 高优先级: VIP 用户 + 紧急问题
priority(high) :-
    env(user_tier, vip),
    (   env(urgency, high)
    ;   env(text, Text),
        contains_any(Text, ['紧急', '急', '马上', '立刻'])
    ).

% 中优先级: VIP 用户
priority(medium) :-
    env(user_tier, vip).

% 低优先级: 普通用户
priority(low) :-
    \+ priority(high),
    \+ priority(medium).

% ============ 升级规则 ============

% 需要升级到人工客服
escalate(human) :-
    matches('intent:complaint'),
    env(amount, Amount),
    Amount > 5000.

escalate(human) :-
    env(text, Text),
    contains_any(Text, ['人工', '客服', '投诉电话']).

% ============ 辅助谓词 ============

% 检查文本是否包含任意关键词
contains_any(Text, Keywords) :-
    member(Keyword, Keywords),
    sub_string(Text, Keyword).

% 检查文本是否包含所有关键词
contains_all(Text, Keywords) :-
    \+ (
        member(Keyword, Keywords),
        \+ sub_string(Text, Keyword)
    ).

% 子串匹配 (不区分大小写)
sub_string(Text, SubStr) :-
    to_lower(Text, LowerText),
    to_lower(SubStr, LowerSubStr),
    string_contains(LowerText, LowerSubStr).

% 字符串转小写
to_lower(String, Lower) :-
    string_lower(String, Lower).

% ============ 来源过滤规则 ============

% 仅限钉钉来源
from_dingtalk :-
    env(source_kind, Kind),
    string_lower(Kind, 'dingtalk').

% 仅限 ERP 来源
from_erp :-
    env(source_kind, Kind),
    string_lower(Kind, 'erp').

% ============ 复合规则示例 ============

% VIP 用户的订单意图 = 高优先级订单
matches('priority:high_order') :-
    matches('intent:order'),
    priority(high).

% VIP 用户的投诉意图 = 需要立即处理
matches('priority:urgent_complaint') :-
    matches('intent:complaint'),
    priority(high).

% ============ 消息类型规则 ============

% 文本消息处理
matches('msg_type:text') :-
    env(msg_kind, Kind),
    string_equal(Kind, 'text').

% 图片消息处理
matches('msg_type:image') :-
    env(msg_kind, Kind),
    string_equal(Kind, 'image').

% ============ 时间规则 ============

% 工作时间判断 (9:00 - 18:00)
is_working_hours :-
    env(received_at, Timestamp),
    timestamp_to_hour(Timestamp, Hour),
    Hour >= 9,
    Hour =< 18.

% ============ 统计规则 ============

% 用户发送频率过高 (超过 10 次/分钟)
high_frequency :-
    env(user_id, UserId),
    env(frequency, Freq),
    Freq > 10.

% ============ 知识库元信息 ============

% 版本
kb_version('1.0.0').

% 最后更新时间
kb_updated('2026-07-27').
