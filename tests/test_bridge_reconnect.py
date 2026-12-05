"""bridge 重连不能再段错误（docs/incident-2026-11-23-bridge-segfault.md）。

37 次 rc=139 全出在“重建 Agora 会话”：
- 同一进程里第二次 initialize Agora 服务（续期后又重连）→ 崩在 agora_service_initialize；
- 换下来的 RTM 客户端只 logout 不留引用，回调表被 Python 回收后原生层再回调 → 崩在 RTM 回调。

要用 Agora SDK，所以在 engine 镜像里跑（stderr 输出，ebo_log 会吞掉 stdout）：
  docker run --rm -v "$PWD/tests:/t" --entrypoint python ebo-qwen-realtime-ebo-engine /t/test_bridge_reconnect.py
"""
import sys
import threading
from pathlib import Path

for p in ('/app', str(Path(__file__).resolve().parents[1] / 'engine')):
    sys.path.insert(0, p)

import ebo_bridge  # noqa: E402

calls = []


class FakeSvc:
    def __init__(self):
        calls.append('svc.new')

    def initialize(self, cfg):
        calls.append('svc.initialize')
        return 0

    def release(self):
        calls.append('svc.release')


class FakeRtc:
    def __init__(self, name):
        self.name = name

    def disconnect(self):
        calls.append(f'{self.name}.disconnect')

    def release(self):
        calls.append(f'{self.name}.release')


class FakeRtm:
    def __init__(self, name):
        self.name = name

    def logout(self):
        calls.append(f'{self.name}.logout')
        return 0, 1

    def release(self):
        calls.append(f'{self.name}.release')


ebo_bridge.AgoraService = FakeSvc
b = object.__new__(ebo_bridge.Bridge)
b.s = {'app_id': 'x'}
b.svc = None
b.video_enabled = False
b.agora_apm_enabled = False
b.agora_aec_enabled = b.agora_noise_suppression_enabled = b.agora_agc_enabled = False
b._retired_rtm = []
b._rtm_gen = None

# 1. 服务每个进程只初始化一次
svc = b._agora_service()
assert b._agora_service() is svc
assert calls.count('svc.initialize') == 1, calls

# 2. 重连：旧 RTC 断开并释放，服务不动，旧 RTM 登出且一直留着引用
b.rtc, b.rtm, b.rtc_state, b._observers_registered = FakeRtc('rtc1'), FakeRtm('rtm1'), 'connected', True
b._last_rejoin = 0
b._rejoin_lock = threading.Lock()
b.provider = None
b.robot_uid, b.other_viewers, b.connected, b.account = '1', set(), True, 'me'
b._stop_audio_tx = lambda: calls.append('tx.stop')
b.send = lambda *a, **k: None
reconnects = []


def fake_connect():
    reconnects.append(b._agora_service())
    b.rtc, b.rtm = FakeRtc('rtc2'), FakeRtm('rtm2')


b.connect_agora = fake_connect
calls.clear()
b._force_rejoin()
assert 'svc.release' not in calls and 'svc.initialize' not in calls, calls
assert calls.index('rtc1.disconnect') < calls.index('rtc1.release'), calls
assert 'rtm1.logout' in calls and 'rtm1.release' not in calls, calls
assert [r.name for r in b._retired_rtm] == ['rtm1']
assert reconnects == [svc] and b.rtc_state is None and not b._observers_registered

# 3. 待机断开（set_connected(False)）也一样：释放 RTC，RTM 留引用
b.video = None
b.mqtt = None
b._publish_camera_state = lambda: None
calls.clear()
b.set_connected(False)
assert calls[-3:] == ['rtc2.disconnect', 'rtc2.release', 'rtm2.logout'], calls
assert [r.name for r in b._retired_rtm] == ['rtm1', 'rtm2'] and b.rtm is None and b.rtc is None

# 4. 麦克风卡死：机器人在、开麦 5 次 0 字节 → exhausted 计数；3 次以后要求重启进程
#    （engine/media_restart.py，11-25 / 11-29 重连 600 次都没用）
import tempfile  # noqa: E402
from media_restart import MediaRestart  # noqa: E402


class Obs:
    def __init__(self):
        self._n = [0]


b.stop = threading.Event()
b.media_restart = MediaRestart(tempfile.mkdtemp() + '/media_restart.json')
b.audio_enabled = b.listen_on = b.connected = True
b._pcm_stream, b._tx_queue, b.other_viewers = None, [], set()
obs = Obs()
b.rtc, b._audio_obs, b.robot_uid = FakeRtc('rtc3'), obs, '210010683'
args = ('210010683', b.rtc, obs, lambda note: None, (0, 0, 0))
for _ in range(3):
    b._recover_robot_audio_and_count(*args)
assert b.media_restart.failed == 3
b._microphone_healthy = lambda: False
assert b._media_restart_reason(1000.0)
b.listen_on = False                               # 麦克风被关掉：不算故障
assert b._media_restart_reason(1000.0) is None
b.listen_on = True
b._tx_queue = ['clip']                             # 正在往机器人播话：先不重启
assert b._media_restart_reason(1000.0) is None
b._tx_queue = []
obs._n[0] = 5                                      # 有声音了 → receiving，计数清零
b._recover_robot_audio_and_count(*args)
assert b.media_restart.failed == 0
b._audio_obs = Obs()                               # 已经换了一次连接 → stale，不算
b._recover_robot_audio_and_count(*args)
assert b.media_restart.failed == 0

# 5. 该重启时，看门狗真的退出主循环并走正常的收尾（run.sh 随后起新进程）
for name in ('_install_signals', 'connect_mqtt', 'connect_agora', '_start_pcm_server',
             '_sender_loop', 'control_loop', '_check_talk_path', '_publish_audio_health',
             '_publish_video_health'):
    setattr(b, name, lambda *a, **k: None)
b._routes_query_ts = 1
b.stop = threading.Event()
b.restart_reason = None
b._media_restart_reason = lambda now: 'stuck'
b._teardown = lambda: calls.append('teardown')
b.media_restart = MediaRestart(tempfile.mkdtemp() + '/media_restart.json')
calls.clear()
t = threading.Thread(target=b.run, daemon=True)
t.start()
t.join(15)
assert not t.is_alive(), 'run() did not return'
assert b.restart_reason == 'stuck' and calls == ['teardown'], (b.restart_reason, calls)
assert b.media_restart.streak == 1

# 6. 机器人的消息（12-04 23:01：重新登录后 35 秒里 56 条落在换下来的 RTM 客户端上）照常处理，
#    同一条消息两边都收到只算一次。以前被当成“迟到消息”扔掉，状态上报冻住好几个小时
import collections  # noqa: E402
import json  # noqa: E402
import types  # noqa: E402

b._rtm_seen, b._rtm_seen_lock = collections.deque(maxlen=32), threading.Lock()
b._telemetry_at, b._battery_logged, b.sid, b.telemetry = None, None, None, {}
published = []
b._publish_telemetry = lambda: published.append(dict(b.telemetry))
b._check_sleep_on_dock = lambda: None
report = {'id': ebo_bridge.OP_TELEMETRY, 'timestamp': 1, 'data': {'battery': {
    'adapterStatus': 0, 'chargeStatus': 1, 'percentage': 16}}}
msg = types.SimpleNamespace(message=json.dumps(report).encode())
b._on_rtm(msg)
assert b._telemetry_at and published[-1]['battery']['percentage'] == 16
b._on_rtm(msg)                                     # 同一条又从另一个客户端来了
assert len(published) == 1
report['timestamp'], report['data']['battery']['chargeStatus'] = 3, 0
b._on_rtm(types.SimpleNamespace(message=json.dumps(report).encode()))
assert len(published) == 2 and published[-1]['battery']['chargeStatus'] == 0
# 一模一样的上报隔 2 秒再来（充满了、状态没变）：是新上报，要刷新上报时间，不能当重复扔掉
b._rtm_seen = collections.deque([(r, t - 2.0) for r, t in b._rtm_seen], maxlen=32)
before = b._telemetry_at
b._on_rtm(types.SimpleNamespace(message=json.dumps(report).encode()))
assert len(published) == 3 and b._telemetry_at > before

# 7. 机器人在频道里（有画面/声音）但一直没有状态上报：30 秒再问一次，120 秒重启进程；
#    正在往机器人播话时先不重启（engine/telemetry_watch.py）
from telemetry_watch import TelemetryWatch  # noqa: E402

b2 = object.__new__(ebo_bridge.Bridge)
b2.telemetry_watch = TelemetryWatch(tempfile.mkdtemp() + '/telemetry_restart.json')
b2._telemetry_at, b2._rtm_retired_msgs = 1000.0, 0
b2._robot_in_session = lambda: True
b2._pcm_stream, b2._tx_queue, b2.other_viewers = None, [], set()
asked = []
b2._query_robot_state = lambda: asked.append(1)
assert b2._telemetry_restart_reason(1010.0) is None
assert b2._telemetry_restart_reason(1040.0) is None   # 再问一次（后台线程）
import time  # noqa: E402
time.sleep(0.3)
assert asked == [1], asked
b2._tx_queue = ['clip']
assert b2._telemetry_restart_reason(1130.0) is None
b2._tx_queue = []
why = b2._telemetry_restart_reason(1130.0)
assert why and 'no state report' in why, why
b2._robot_in_session = lambda: False               # 睡着了：本来就不会有上报
assert b2._telemetry_restart_reason(5000.0) is None

# 8. 该重启时看门狗退出主循环，走正常收尾
b._media_restart_reason = lambda now: None
b._media_rejoin_reason = lambda now: None
b._telemetry_restart_reason = lambda now: 'no reports'
b.telemetry_watch = TelemetryWatch(tempfile.mkdtemp() + '/telemetry_restart.json')
b.stop = threading.Event()
b.restart_reason = None
calls.clear()
t = threading.Thread(target=b.run, daemon=True)
t.start()
t.join(15)
assert not t.is_alive(), 'run() did not return'
assert b.restart_reason == 'no reports' and calls == ['teardown'], (b.restart_reason, calls)
assert b.telemetry_watch.streak == 1

print('test_bridge_reconnect ok', file=sys.stderr)
