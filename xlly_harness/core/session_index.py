# -*- coding: utf-8 -*-
"""会话索引只读视图：扁平记录 + 多条件查询（纯内存 / 纯标准库）。

[2026-11-10 新增] 任务诉求：「按 ``state`` / ``parent_id`` / ``project`` /
最近活跃时间做多条件查询；**不持有 Session 对象本体**，只存扁平记录，避免与
``session_manager`` 争写；支持增量 ``upsert`` / ``remove`` / ``snapshot``；
``snapshot()`` 返回深拷贝；查询无结果返回空列表；重复 ``upsert`` 是更新不是
追加；``remove`` 不存在的 id 返回 ``False``」。

与 ``core.session_manager`` 的边界
----------------------------------
本模块**只读不写**：不 import ``Session`` / ``SessionManager``，不读盘、不写盘，
也不做状态迁移校验（那是 ``Session.set_state`` 的唯一职责）。调用方把
``Session.stats()`` 一类**纯 JSON 友好**的扁平字典喂给 ``upsert`` 即可；
索引内部只保留标量，因此不存在「索引改了一个字段、会话本体看不见」的双写问题。
``state`` 只作为**索引键**保存小写字符串，不解释业务语义。

底层结构（dict + 有序索引）
---------------------------
  · ``_records``      ``session_id -> 扁平记录``（唯一事实源，值为标量）；
  · ``_by_state``     ``state -> {session_id}``；
  · ``_by_parent``    ``parent_id -> {session_id}``（空串表示无父会话）；
  · ``_by_project``   ``project -> {session_id}``（空串表示未归属项目）；
  · ``_by_active``    ``(last_active, session_id)`` 升序列表，时间窗查询用
    ``bisect`` 二分定位，避免每次全量扫描。

复杂度：倒排桶的增删是 O(1)；``_by_active`` 为保持有序，``bisect.insort``
需要 O(n) 的列表搬运（比较 O(log n)）。5000 条批量写入实测 0.06~0.07s，
对本模块的目标规模足够；若以后要支撑「10 万会话 + 高频写」，应改为时间分桶
或跳表，本批不做。带时间窗的查询按 ``limit`` 早停；不带时间窗的查询只对
候选集排序，不扫全表。

三条硬契约（写在代码里，不靠注释约定）
--------------------------------------
1. ``snapshot()`` 返回 ``copy.deepcopy`` 的新对象；调用方怎么改都不影响索引。
2. 查询无结果返回 ``[]``，**绝不返回 ``None``**。
3. 同 ``session_id`` 的重复 ``upsert`` 是**替换**；``remove`` 不存在的 id 返回
   ``False``，不抛异常。

线程模型：所有读写都在一把 ``threading.RLock`` 内完成。索引不启后台线程、不做
I/O，锁只保护内存结构，临界区里没有 ``await`` / 回调，不会死锁。

国际化：唯一用户可见文本是参数校验错误。模块内只留 i18n key + zh 兜底串
（``lesson_index._msg`` 同款过渡写法），key 已注册时自动走 ``xlly_harness.i18n``；
本批只交词条块，不改任何语种文件。无平台分支，Windows/Linux/macOS/Termux
同一份代码。
"""
from __future__ import annotations

import bisect
import copy
import math
import threading
from collections.abc import Iterable, Mapping

__all__ = ["SessionIndex", "normalize_record", "INDEX_FIELDS", "QUERY_ORDERS"]

#: 索引强制补齐并归一化的字段；其余字段原样保留（仍必须是标量）。
INDEX_FIELDS = ("session_id", "state", "parent_id", "project", "last_active")

#: 查询排序方式：最近活跃倒序 / 最早活跃正序 / 按 session_id 字典序。
QUERY_ORDERS = ("recent", "oldest", "id")

#: ``_by_active`` 的二元组上界哨兵（session_id 允许任意 Unicode）。
_MAX_ID = "\U0010ffff"
_SCALARS = (str, int, float, bool)
_MISSING = object()

#: key 是否已注册的探测缓存（``None`` = 未探测）。
_MSG_CACHE = {}

#: 词条兜底：key 未合并进语种文件时按 zh 输出，避免用户看到点号串。
_ZH = {
    "session_index.err.record_type":
        "会话索引记录必须是映射（Mapping），实际是 {kind}",
    "session_index.err.field_name":
        "会话索引记录的字段名不能为空",
    "session_index.err.scalar":
        "会话索引字段 {field} 必须是标量（str/int/float/bool/None），"
        "实际是 {kind}",
    "session_index.err.session_id":
        "session_id 不能为空",
    "session_index.err.number":
        "字段 {name} 必须是有限数值，实际是 {value!r}",
    "session_index.err.range":
        "since 不能大于 until（since={since}, until={until}）",
    "session_index.err.limit":
        "limit 必须是非负整数，实际是 {value!r}",
    "session_index.err.order":
        "不支持的排序方式：{value!r}（可选 recent/oldest/id）",
}


def _msg(key, **kw):
    """取文案：key 已注册走 ``i18n.t``，未注册回落本模块 zh 兜底串。

    只探测一次注册状态（与 ``core/lesson_index._msg`` 同一套过渡写法），
    避免每次参数报错都触发 ``i18n.t`` 的缺 key 告警。本批只交词条块，
    不改 ``xlly_harness/i18n.py`` 与 ``i18n_data/*.py``。
    """
    default = _ZH.get(key, key)
    known = _MSG_CACHE.get(key)
    if known is None:
        known = False
        try:
            from ..i18n import t as _i18n_t
            probe = _i18n_t(key)
            known = bool(probe) and probe != key
        except Exception:                                    # noqa: BLE001
            known = False
        _MSG_CACHE[key] = known
    if not known:
        return _format(default, kw)
    try:
        from ..i18n import t as _i18n_t
        return _i18n_t(key, **kw) or _format(default, kw)
    except Exception:                                        # noqa: BLE001
        return _format(default, kw)


def _format(text, kw):
    """按关键字格式化兜底串；占位符不匹配时原样返回（不二次抛错）。"""
    if not kw:
        return text
    try:
        return text.format(**kw)
    except (KeyError, IndexError, ValueError):
        return text


def _text(value):
    """把任意值收敛成字符串；``None`` -> 空串（不产生 ``"None"``）。"""
    if value is None:
        return ""
    return value if isinstance(value, str) else str(value)


def _state(value):
    """状态归一：枚举取 ``.value``，统一小写去空白；``None`` -> 空串。"""
    raw = getattr(value, "value", value)
    return "" if raw is None else str(raw).strip().lower()


def _scalar(value, field):
    """校验并返回标量；嵌套容器 / 任意对象直接报错（不偷偷 ``str()``）。"""
    if value is None or isinstance(value, _SCALARS):
        return value
    inner = getattr(value, "value", _MISSING)
    if inner is not _MISSING and (inner is None or isinstance(inner, _SCALARS)):
        return inner
    raise ValueError(_msg("session_index.err.scalar",
                          field=field, kind=type(value).__name__)) from None


def _number(value, name):
    """有限浮点数校验：拒绝 NaN / inf，也拒绝不可转数值的类型。"""
    try:
        out = float(value)
    except (TypeError, ValueError):
        raise ValueError(_msg("session_index.err.number",
                              name=name, value=value)) from None
    if not math.isfinite(out):
        raise ValueError(_msg("session_index.err.number",
                              name=name, value=value)) from None
    return out


def _bound(value, name):
    """时间窗边界：``None`` 表示不限；其余必须是有限数值。"""
    if value is None:
        return None
    return _number(value, name)


def _limit(value):
    """``limit``：``None`` 表示不限；否则必须是非负整数（布尔不算整数）。"""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(_msg("session_index.err.limit", value=value)) from None
    return value


def _order(value):
    """排序方式归一；``None`` 按 ``recent``，未知值显式报错。"""
    text = "recent" if value is None else str(value).strip().lower()
    if text not in QUERY_ORDERS:
        raise ValueError(_msg("session_index.err.order", value=value)) from None
    return text


def _state_values(value):
    """把 ``state`` 条件展开成全小写字符串列表（字符串按单值处理）。"""
    if isinstance(value, (str, bytes)) or not isinstance(value, Iterable):
        return [_state(value)]
    out = []
    for item in value:
        text = _state(item)
        if text and text not in out:
            out.append(text)
    return out


def normalize_record(record):
    """把一条外部记录收敛成**扁平标量** dict。

    强制补齐 ``session_id`` / ``state`` / ``parent_id`` / ``project`` /
    ``last_active`` 五个索引字段；额外字段必须也是标量，否则报错。
    返回值是新 dict，与入参不共享引用 —— 调用方之后改原 dict 不会影响索引。
    """
    if not isinstance(record, Mapping):
        raise ValueError(_msg("session_index.err.record_type",
                              kind=type(record).__name__)) from None
    out = {}
    for raw_key, raw_value in record.items():
        key = str(raw_key)
        if not key:
            raise ValueError(_msg("session_index.err.field_name")) from None
        out[key] = _scalar(raw_value, key)
    sid = _text(out.get("session_id")).strip()
    if not sid:
        raise ValueError(_msg("session_index.err.session_id")) from None
    out["session_id"] = sid
    out["state"] = _state(out.get("state"))
    out["parent_id"] = _text(out.get("parent_id"))
    out["project"] = _text(out.get("project"))
    out["last_active"] = _number(out.get("last_active") or 0.0, "last_active")
    return out


class SessionIndex:
    """会话扁平记录的只读索引；支持增量更新、多条件查询与深拷贝快照。

    用法::

        idx = SessionIndex()
        idx.upsert({"session_id": "s-1", "state": "running",
                    "parent_id": "", "project": "demo", "last_active": 1.0})
        rows = idx.query(state="running", project="demo", limit=20)
        snap = idx.snapshot()          # 深拷贝，改返回值不影响索引

    查询条件全部为 ``None`` 时表示「不限制」；``parent_id=""`` / ``project=""``
    是**真实取值**（无父会话 / 未归属项目），与 ``None`` 语义不同。
    时间窗为闭区间：``since <= last_active <= until``。
    """

    def __init__(self, records=None):
        self._lock = threading.RLock()
        self._records = {}
        self._by_state = {}
        self._by_parent = {}
        self._by_project = {}
        self._by_active = []
        if records:
            for record in records:
                self.upsert(record)

    # -- 增量写入 ---------------------------------------------------

    def upsert(self, record):
        """新增或替换一条记录（同 ``session_id`` 是更新，不是追加）。

        返回入库记录的浅拷贝（值均为标量，等价于深拷贝）；入参不合法时
        抛 ``ValueError``，索引保持原样（先校验、后落桶）。
        """
        rec = normalize_record(record)
        sid = rec["session_id"]
        with self._lock:
            old = self._records.get(sid)
            if old is not None:
                self._unindex(old)
            self._records[sid] = rec
            self._index(rec)
            return dict(rec)

    def remove(self, session_id):
        """按 id 删除；存在并删除返回 ``True``，不存在返回 ``False``（不抛错）。"""
        sid = _text(session_id).strip()
        if not sid:
            return False
        with self._lock:
            rec = self._records.pop(sid, None)
            if rec is None:
                return False
            self._unindex(rec)
            return True

    def get(self, session_id):
        """取单条记录副本；不存在返回 ``None``（批量查询才保证返回 ``[]``）。"""
        sid = _text(session_id).strip()
        with self._lock:
            rec = self._records.get(sid)
            return dict(rec) if rec is not None else None

    # -- 索引维护 ---------------------------------------------------

    def _index(self, rec):
        sid = rec["session_id"]
        self._bucket_add(self._by_state, rec["state"], sid)
        self._bucket_add(self._by_parent, rec["parent_id"], sid)
        self._bucket_add(self._by_project, rec["project"], sid)
        bisect.insort(self._by_active, (rec["last_active"], sid))

    def _unindex(self, rec):
        sid = rec["session_id"]
        self._bucket_discard(self._by_state, rec["state"], sid)
        self._bucket_discard(self._by_parent, rec["parent_id"], sid)
        self._bucket_discard(self._by_project, rec["project"], sid)
        pair = (rec["last_active"], sid)
        pos = bisect.bisect_left(self._by_active, pair)
        if pos < len(self._by_active) and self._by_active[pos] == pair:
            del self._by_active[pos]

    @staticmethod
    def _bucket_add(buckets, key, sid):
        bucket = buckets.get(key)
        if bucket is None:
            buckets[key] = bucket = set()
        bucket.add(sid)

    @staticmethod
    def _bucket_discard(buckets, key, sid):
        bucket = buckets.get(key)
        if bucket is None:
            return
        bucket.discard(sid)
        if not bucket:
            del buckets[key]

    # -- 查询 -------------------------------------------------------

    def query(self, *, state=None, parent_id=None, project=None,
              since=None, until=None, order="recent", limit=None):
        """多条件查询，返回记录副本列表；无命中返回 ``[]``。

        :param state: 单个状态或状态集合（str / 枚举 / 可迭代对象）。
        :param parent_id: 父会话 id；``""`` 查无父会话的根会话。
        :param project: 项目名；``""`` 查未归属项目的会话。
        :param since: 活跃时间下界（含），``None`` 不限。
        :param until: 活跃时间上界（含），``None`` 不限。
        :param order: ``recent``（默认，最近优先）/ ``oldest`` / ``id``。
        :param limit: 最多返回条数；``None`` 不限，``0`` 直接返回 ``[]``。
        """
        order = _order(order)
        limit = _limit(limit)
        lower = _bound(since, "since")
        upper = _bound(until, "until")
        if lower is not None and upper is not None and lower > upper:
            raise ValueError(_msg("session_index.err.range",
                                  since=lower, until=upper)) from None
        if limit == 0:
            return []
        with self._lock:
            candidates = self._intersect(state, parent_id, project)
            if candidates is not None and not candidates:
                return []
            if lower is not None or upper is not None:
                return self._query_window(candidates, lower, upper, order, limit)
            return self._query_sorted(candidates, order, limit)

    def _intersect(self, state, parent_id, project):
        """三个倒排桶求交；全为 ``None`` 时返回 ``None``（表示无候选限制）。

        先按桶大小升序再求交：从最小的桶开始复制，避免「状态桶 1000 条、
        父会话桶 4 条」时白复制 1000 个 id。
        """
        buckets = [bucket for bucket in (self._state_ids(state),
                                         self._parent_ids(parent_id),
                                         self._project_ids(project))
                   if bucket is not None]
        if not buckets:
            return None
        buckets.sort(key=len)
        picked = set(buckets[0])
        if not picked:
            return set()
        for bucket in buckets[1:]:
            picked &= bucket
            if not picked:
                return set()
        return picked

    def _state_ids(self, value):
        if value is None:
            return None
        values = _state_values(value)
        if not values:
            return set()
        if len(values) == 1:
            return self._by_state.get(values[0], frozenset())
        out = set()
        for item in values:
            out |= self._by_state.get(item, frozenset())
        return out

    def _parent_ids(self, value):
        if value is None:
            return None
        return self._by_parent.get(_text(value), frozenset())

    def _project_ids(self, value):
        if value is None:
            return None
        return self._by_project.get(_text(value), frozenset())

    def _bounds(self, lower, upper):
        """在 ``_by_active`` 上二分出闭区间 ``[lo, hi)``。"""
        lo = (0 if lower is None
              else bisect.bisect_left(self._by_active, (lower, "")))
        hi = (len(self._by_active) if upper is None
              else bisect.bisect_right(self._by_active, (upper, _MAX_ID)))
        return lo, hi

    def _query_window(self, candidates, lower, upper, order, limit):
        """时间窗查询：沿有序索引走，``limit`` 满足即早停，不复制整个窗口。"""
        lo, hi = self._bounds(lower, upper)
        if order == "id":
            ids = [self._by_active[pos][1] for pos in range(lo, hi)
                   if candidates is None
                   or self._by_active[pos][1] in candidates]
            ids.sort()
            if limit is not None:
                ids = ids[:limit]
            return [dict(self._records[sid]) for sid in ids]
        positions = (range(hi - 1, lo - 1, -1) if order == "recent"
                     else range(lo, hi))
        out = []
        for pos in positions:
            sid = self._by_active[pos][1]
            if candidates is not None and sid not in candidates:
                continue
            out.append(dict(self._records[sid]))
            if limit is not None and len(out) >= limit:
                break
        return out

    def _query_sorted(self, candidates, order, limit):
        """无时间窗：只对候选集排序（候选集为空时调用方已提前返回）。"""
        ids = list(self._records if candidates is None else candidates)
        if order == "recent":
            ids.sort(key=lambda sid: (-self._records[sid]["last_active"], sid))
        elif order == "oldest":
            ids.sort(key=lambda sid: (self._records[sid]["last_active"], sid))
        else:
            ids.sort()
        if limit is not None:
            ids = ids[:limit]
        return [dict(self._records[sid]) for sid in ids]

    # -- 快照 / 容器协议 --------------------------------------------

    def snapshot(self):
        """全部记录的深拷贝列表，按最近活跃倒序（同活跃时间按 id 倒序）。

        返回的是**独立副本**：增删元素、改字段都不会回写索引。
        """
        with self._lock:
            return [copy.deepcopy(self._records[sid])
                    for _stamp, sid in reversed(self._by_active)]

    def __len__(self):
        with self._lock:
            return len(self._records)

    def __contains__(self, session_id):
        sid = _text(session_id).strip()
        with self._lock:
            return sid in self._records
