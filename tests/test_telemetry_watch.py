"""机器人不再上报状态时重启 bridge（engine/telemetry_watch.py）。

12-03、12-04：同一进程里重新登录 RTM（麦克风看门狗重连、会话关了又开）之后，机器人再也不发
状态上报（101026），视频和麦克风照常，Engine 一直给最后那份旧状态。新进程 2 秒内就有上报。
不需要 Agora SDK，本机直接跑：
  python tests/test_telemetry_watch.py
"""
import os
import sys
import tempfile
from pathlib import Path

for p in ('/app', str(Path(__file__).resolve().parents[1] / 'engine')):
    sys.path.insert(0, p)

from telemetry_watch import TelemetryWatch  # noqa: E402

d = tempfile.mkdtemp()
path = os.path.join(d, 'telemetry_restart.json')

# 1. 正常：每 2 秒一份，什么都不做
w = TelemetryWatch(path)
t = 1000.0
for i in range(60):
    t += 10
    assert w.tick(t, t - 2, awake=True) is None, i

# 2. 12-04 22:45 的样子：重连后上报停了，视频照常。30 秒先再问一次（只问一次），120 秒重启
last = t
t += 30
assert w.tick(t, last, awake=True) == 'requery'
t += 10
assert w.tick(t, last, awake=True) is None          # 已经问过了
t += 70
assert w.tick(t, last, awake=True) is None          # 110 秒，还不到
t += 10
assert w.tick(t, last, awake=True) == 'restart'
w.restarting(t)

# 3. 机器人睡着/不在频道：本来就没有上报，不算
w = TelemetryWatch(os.path.join(d, 'asleep.json'))
for i in range(100):
    assert w.tick(2000.0 + i * 10, 1000.0, awake=False) is None

# 4. 刚醒（视频刚回来）：从醒来那一刻算，不按几小时前的上报时间算
assert w.tick(3000.0, 1000.0, awake=True) is None
assert w.tick(3020.0, 1000.0, awake=True) is None
assert w.tick(3030.0, 1000.0, awake=True) == 'requery'
assert w.tick(3032.0, 3031.0, awake=True) is None  # 上报来了

# 5. 新进程还没收到过上报（None）也照样计时
w = TelemetryWatch(os.path.join(d, 'none.json'))
assert w.tick(100.0, None, awake=True) is None
assert w.tick(130.0, None, awake=True) == 'requery'
assert w.tick(220.0, None, awake=True) == 'restart'

# 6. 退避跨进程保留：重启后的新进程马上又没上报，10 分钟内不再重启
w = TelemetryWatch(path)
assert w.streak == 1
t0 = t
assert w.tick(t0 + 10, None, awake=True) is None
assert w.tick(t0 + 40, None, awake=True) == 'requery'
assert w.tick(t0 + 300, None, awake=True) is None     # 120 秒过了，但退避要 600 秒
assert w.tick(t0 + 600, None, awake=True) == 'restart'
w.restarting(t0 + 600)
w = TelemetryWatch(path)
assert w.streak == 2
assert w.tick(t0 + 700, None, awake=True) is None
assert w.tick(t0 + 600 + 1700, None, awake=True) is None   # 第 3 次要等 30 分钟
assert w.tick(t0 + 600 + 1800, None, awake=True) == 'restart'

# 7. 重启后上报正常 5 分钟：连续计数清零，下次又能马上重启
w = TelemetryWatch(os.path.join(d, 'reset.json'))
w.restarting(5000.0)
w = TelemetryWatch(os.path.join(d, 'reset.json'))
assert w.streak == 1
for i in range(1, 30):
    w.tick(5000.0 + i * 10, 5000.0 + i * 10 - 2, awake=True)
assert w.streak == 1                                  # 290 秒，还不到
w.tick(5300.0, 5298.0, awake=True)
assert w.streak == 0
assert TelemetryWatch(os.path.join(d, 'reset.json')).streak == 0

print('telemetry watch ok')
