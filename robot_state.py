"""机器人状态还新不新。

Engine 只转发机器人自己上报的状态（电量、充电），正常每 2 秒一次，Engine 自己从不去问。
12-03 到 12-05 上报停了好几个小时，Engine 一直给最后那份：机器人在屋里乱跑，看板还写
“在充电座上充电”，跟随也一直当它在座上；“回充电座并冷却”因此只冷却、不发回充。

Engine 现在在状态里带 state_at（最后一次上报的时间）。太旧的状态当“不知道”，不当真。
"""
from __future__ import annotations

import time

# 正常 2 秒一份；Engine 30 秒收不到会再问一次，120 秒还没有就重启自己
STALE_SECONDS = 30.0


def report_at(state: dict) -> float | None:
    """最后一次上报的时间；Engine 没说（旧版 Engine，或这个进程还没收到过）就是 None。"""
    try:
        stamp = float(state.get('state_at'))
    except (TypeError, ValueError):
        return None
    return stamp if stamp > 0 else None


def report_age(state: dict, now: float | None = None) -> float | None:
    stamp = report_at(state)
    if stamp is None:
        return None
    return max(0.0, (time.time() if now is None else now) - stamp)


def is_stale(state: dict, now: float | None = None) -> bool:
    """状态不能信：太旧，或者 Engine 带了 state_at 但还没收到过上报。
    完全不带 state_at 的旧版 Engine 照旧相信（没法判断）。"""
    if 'state_at' not in state:
        return False
    age = report_age(state, now)
    return age is None or age > STALE_SECONDS


def _flag(state: dict, key: str, now: float | None) -> bool | None:
    if is_stale(state, now):
        return None
    return str(state.get(key)).lower() == 'true'


def charging(state: dict, now: float | None = None) -> bool | None:
    """在充电：True / False；状态太旧时 None（不知道）。"""
    return _flag(state, 'charging', now)


def docked(state: dict, now: float | None = None) -> bool | None:
    return _flag(state, 'docked', now)
