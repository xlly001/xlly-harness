# -*- coding: utf-8 -*-
r"""agent's lang —— 让**不同设备上的 agent 互相说话、一起干活**。

[2026-10-11 新增] 主人原话：
    「开发一个 xllyagent 新模块，叫做 agent`s lang。作用是通过不同设备上的 agent
      共同完成工作，在设置中有 agents 组，里面可以添加 agent 的运行设备 IP
      （公网内网等等），功能是设计一个 agent 互相沟通的模块，让 agent 互联」

一句话：**这是 agent 之间的"普通话"**（所以叫 agent's lang）——一台设备上的 agent
可以把活委托给另一台，也可以只发个通知；每台设备都有自己的**名册**（agents 组），
名册里写对方的名字 + IP/端口（内网、公网都行）。

四个部件（都在本包内，纯标准库）：

    protocol.py   信封格式 + 群口令签名（HMAC-SHA256）-> 先验签，再动手
    registry.py   名册（agents 组）：config 的紧凑写法 + data/agents_lang.json
    transport.py  怎么把信送出去（urllib，HTTP）
    service.py    别人发到我这台时怎么处理（hello/status/notify/task/reply）

对外三件事（CLI / 设置 / 工具都调它们）：

    list_peers()                     看名册
    ask(peer, kind, text)            问一句（ping/status/hello）
    delegate(peer, text)             把活委托过去，等它回结果

安全口径（照本项目铁律：宁可保守）：
  · 没配群口令 -> 一律拒收外来消息（fail-closed），不"默认放行"；
  · 只认自己名册里的名字 + 签名正确才处理；
  · 收到 task 也只是一段普通用户输入，**照旧走审批/权限门**，不给自己开后门；
  · 不做中继转发（免成放大器）。
"""
from __future__ import annotations

__version__ = "0.1.0"

from . import protocol, registry, service, transport  # noqa: E402,F401
from .protocol import PROTO, BadEnvelope, make, load, dump, sign, verify  # noqa: E402,F401
from .registry import (  # noqa: E402,F401
    list_peers, get, upsert, remove, enable, self_name, store_path,
    read_inbox, push_inbox, parse_target, parse_config_peers,
)
from .transport import ask, broadcast, delegate, hello, send  # noqa: E402,F401
from .service import handle_message, status_payload, enabled  # noqa: E402,F401

__all__ = [
    "PROTO", "BadEnvelope", "make", "load", "dump", "sign", "verify",
    "list_peers", "get", "upsert", "remove", "enable", "self_name", "store_path",
    "read_inbox", "push_inbox", "parse_target", "parse_config_peers",
    "ask", "broadcast", "delegate", "hello", "send",
    "handle_message", "status_payload", "enabled",
    "protocol", "registry", "service", "transport",
]
