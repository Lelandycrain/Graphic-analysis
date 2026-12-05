# -*- coding: utf-8 -*-
"""统一降级门面：按 source_priority.FIELDS 的 prefer→allow 顺序逐源尝试。

用法：
    from src.data import dispatch
    dispatch.register_source("涨停池", "ths", lambda d: hithink.pools.limit_up_pool(d))
    dispatch.register_source("涨停池", "em",  lambda d: fetch_em_pool(d))
    data, used = dispatch.fetch_field("涨停池", "20261128")   # 首选失败自动降级
"""
from __future__ import annotations

from typing import Any, Callable, Dict, Tuple

from . import source_priority as SP

_FETCHERS: Dict[str, Dict[str, Callable]] = {}


def register_source(field: str, source: str, fn: Callable) -> None:
    """为某字段登记某个数据源的取数函数。"""
    _FETCHERS.setdefault(field, {})[source] = fn


def registered_fields() -> Dict[str, list]:
    return {f: list(m.keys()) for f, m in _FETCHERS.items()}


def fetch_field(field: str, *args, **kwargs) -> Tuple[Any, str]:
    """按 FIELDS 优先级逐源取数；成功即 record() 并返回 (data, used_source)。"""
    spec = SP.FIELDS.get(field)
    if not spec:
        raise KeyError("未登记字段：%s（先加 source_priority.FIELDS）" % field)
    order = list(spec["prefer"]) + [s for s in spec["allow"] if s not in spec["prefer"]]
    last: Any = None
    for src in order:
        fn = _FETCHERS.get(field, {}).get(src)
        if not fn:
            continue
        try:
            data = fn(*args, **kwargs)
            if data is None or (hasattr(data, "__len__") and len(data) == 0):
                last = ValueError("empty")
                continue
            reason = "" if src == spec["prefer"][0] else "自动降级"
            SP.record(field, src, reason if spec["need_reason"] else "")
            return data, src
        except Exception as e:  # noqa: BLE001
            last = e
            continue
    raise RuntimeError("字段 %s 所有源均失败: %r" % (field, last))
