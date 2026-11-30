"""机器人麦克风卡死时，重连救不回来就重启 bridge 进程（engine/media_restart.py）。

11-25、11-29 两次：机器人在频道里，让它开麦 5 次都 0 字节，进程内重连 600 次没用，
整个进程重启一次就好了。不需要 Agora SDK，本机直接跑：
  python tests/test_media_restart.py
"""
import os
import sys
import tempfile
from pathlib import Path

for p in ('/app', str(Path(__file__).resolve().parents[1] / 'engine')):
    sys.path.insert(0, p)

from media_restart import MediaRestart  # noqa: E402

d = tempfile.mkdtemp()
path = os.path.join(d, 'media_restart.json')

# 1. 11-29 的样子：每 90 秒一次重连，每次都是 exhausted。第 3 次以后才重启，不是第 1 次。
m = MediaRestart(path)
t = 1000.0
for i in range(2):
    m.rejoin_result('exhausted')
    t += 90
    assert m.tick(t, mic_ok=False) is None, i
m.rejoin_result('exhausted')
t += 90
why = m.tick(t, mic_ok=False)
assert why and '3 rejoins' in why, why

# 2. 正在说话 / 官方 APP 在看：先不重启
assert m.tick(t, mic_ok=False, busy=True) is None
m.restarting(t)

# 3. 退避跨进程保留：新进程马上又卡住，10 分钟内不再重启
m = MediaRestart(path)
assert m.streak == 1
for _ in range(3):
    m.rejoin_result('exhausted')
assert m.tick(t + 300, mic_ok=False) is None
assert m.tick(t + 600, mic_ok=False)
m.restarting(t + 600)
m = MediaRestart(path)
for _ in range(3):
    m.rejoin_result('exhausted')
assert m.tick(t + 600 + 1700, mic_ok=False) is None      # 第 3 次要等 30 分钟
assert m.tick(t + 600 + 1800, mic_ok=False)

# 4. 重连只是暂时没声音、后来有了：计数清零
m = MediaRestart(path)
m.rejoin_result('exhausted')
m.rejoin_result('exhausted')
m.rejoin_result('receiving')
m.rejoin_result('exhausted')
assert m.failed == 1
# 被下一次重连打断的（stale）不算
m.rejoin_result('stale')
assert m.failed == 1

# 5. 声音正常 2 分钟，连续重启的计数清零（写回文件）
m = MediaRestart(path)
assert m.streak == 2
assert m.tick(5000, mic_ok=True) is None
assert m.tick(5100, mic_ok=True) is None and m.streak == 2
assert m.tick(5120, mic_ok=True) is None and m.streak == 0
assert MediaRestart(path).streak == 0

# 6. 文件坏了就当没有
with open(path, 'w') as f:
    f.write('{oops')
assert MediaRestart(path).streak == 0

print('test_media_restart ok')
