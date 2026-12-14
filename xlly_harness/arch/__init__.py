"""架构层（arch）：与 modes/ 正交的"怎么想"层。

[2026-10-11 新增] 十二个架构，名字即契约：
  react         默认 = 现有 run_agent（逐字节一致，本层只转发）
  plan_execute  先出完整计划，再逐步执行，过程中不重规划
  reflexion     每轮执行后强制自评，不过关带批评重来（轮次/token 闸）
  debate        多角色独立作答 + critic 收敛（team_engine 的三件套）
  union         切 lane 分工推进 -> 接缝检查（纯代码硬闸）-> 合成
                （v2 M4 起可开分布式派活：ARCH_UNION_DISTRIBUTE=1 时 lane 可派给编队设备）
  probe         取证式：列未知项 -> 按影响/成本排序实测 -> 代码判停机 -> 带证据表交付
  port          跨平台：勘察宿主能力 -> 按平台分支规划 -> 本机验证 -> 交付附平台矩阵
  frugal        节用：按上下文余量决定步数与是否补轮，每步记账，余量紧就如实早停
  cascade       分层升级：先用最省档 -> **代码校验**判通过 -> 不通过才升档
  tournament    多角度尝试：换不同做法分别试 -> **代码校验**裁定 -> 一命中立刻停
                （没有可用校验器时只试一次，不假装能选优）
  xlly          XLLY 专属**融合架构**：代码按目标特征挑形态（取证/分工/多角度/跨平台/自评）
                -> 逐段跑 -> 代码闸命中即停 -> 交付附『形态收据』与成本账单
                （它是**编排层**：其余形态是"怎么想"的答案，它是"这次用哪几种、什么时候停"）
  fleet         编队协作（v2 M4）：本机出简报 -> 同一目标发多台设备独立作答 -> 本机汇判
                -> 署名台账（跨设备多现实；ARCH_FLEET_PEERS 为空时如实报「编队不可用」）

与 modes/ 的关系：模式先拦截（写权限/审批/提示扩展），架构再决定怎么跑。
默认架构来自 config.ARCHITECTURE（读不到或非法 -> react），
因此**未显式选择时行为与升级前完全一致**。

入口：
    from xlly_harness.arch import run_arch, ArchContext, list_archs
    res = run_arch("plan_execute", "把 README 的死链修掉",
                   ctx=ArchContext(history=[]))
"""

from .base import (  # noqa: F401
    ARCH_DEFAULT,
    ARCH_MAX_ROUNDS,
    ARCH_MAX_TOKENS,
    ArchBase,
    ArchContext,
    ArchRegistry,
    REGISTRY,
    available,
    clear_sticky,
    current_name,
    get_arch,
    make_result,
    parse_arch_prefix,
    register_defaults,
    run_arch,
    set_sticky,
    token_delta,
    token_snapshot,
)

__version__ = "0.7.0"


def list_archs() -> list:
    """所有可用架构的描述（供 /arch、接口端与测试用）。"""
    return available()


__all__ = [
    "ArchBase", "ArchContext", "ArchRegistry", "REGISTRY", "ARCH_DEFAULT",
    "ARCH_MAX_ROUNDS", "ARCH_MAX_TOKENS",
    "available", "get_arch", "list_archs", "make_result", "parse_arch_prefix",
    "register_defaults", "run_arch", "current_name", "clear_sticky",
    "set_sticky", "token_delta", "token_snapshot",
]