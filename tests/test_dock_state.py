"""机器人状态太旧时别当真；回充连败要停（robot_state.py、person_tracker.py、runtime.dock_and_rest）。

12-03 到 12-05：Engine 收不到机器人的上报，一直给几小时前的状态。
- 一直写“在充电”：机器人在屋里乱跑，跟随当它在座上，“笔直出座”133 次，从不自动回充；
  看板“回充电座并冷却”只冷却、不发回充。
- 座被撞歪后：回充试了 41 次、中间转圈找人 45 次，直到 3% 的电。
本机直接跑：python tests/test_dock_state.py
（最后一段要 runtime 的依赖，本机没有就跳过；在助手容器里跑：
  MSYS_NO_PATHCONV=1 docker cp tests/test_dock_state.py ebo-qwen-assistant:/tmp/
  MSYS_NO_PATHCONV=1 docker exec -w /app ebo-qwen-assistant python /tmp/test_dock_state.py）
"""
import sys
import time
import types
from pathlib import Path

for p in ('/app', str(Path(__file__).resolve().parents[1])):
    sys.path.insert(0, p)

import person_tracker  # noqa: E402
import robot_state  # noqa: E402
from person_tracker import MAX_DOCK_ATTEMPTS, DOCK_RETRY_SECONDS, PersonTracker  # noqa: E402

# ---------------- robot_state ----------------
now = 10_000.0
fresh = {'state_at': now - 2, 'charging': 'true', 'docked': 'true'}
old = {'state_at': now - 3600, 'charging': 'true', 'docked': 'true'}
assert robot_state.charging(fresh, now) is True and robot_state.docked(fresh, now) is True
assert robot_state.charging({**fresh, 'charging': 'false'}, now) is False
assert robot_state.is_stale(old, now) and robot_state.charging(old, now) is None
assert robot_state.docked(old, now) is None
assert robot_state.report_age(old, now) == 3600
# Engine 带了 state_at 但还没收到过上报：不知道
assert robot_state.is_stale({'state_at': None, 'charging': 'true'}, now)
assert robot_state.charging({'state_at': None, 'charging': 'true'}, now) is None
# 旧版 Engine（没有 state_at）：照旧相信
assert not robot_state.is_stale({'charging': 'true'}, now)
assert robot_state.charging({'charging': 'true'}, now) is True


# ---------------- PersonTracker ----------------
class State:
    def __init__(self, **values):
        self.data = dict(values)

    def update(self, **values):
        self.data.update(values)

    def snapshot(self):
        return dict(self.data)


def make_tracker(**state):
    config = types.SimpleNamespace(tracking_dock_after_seconds=300, timers_path='', frigate_url='',
                                   camera_name='ebo')
    sent = []
    st = State(**state)
    t = PersonTracker(config, st, lambda suffix, payload: sent.append((suffix, payload)),
                      allowed=lambda: True, frame_size=lambda: (640, 360))
    return t, st, sent


def person(t, now, box=(400, 0, 560, 300)):
    t.observe({'type': 'update', 'after': {'camera': 'ebo', 'label': 'person', 'id': 'p1',
                                           'box': list(box)}}, now)


# 1. 状态太旧（12-03 那样一直“在充电”）：看到人也不动，不发任何命令
t, st, sent = make_tracker(robot_charging=None, robot_state_stale=True,
                           robot_state_at=time.time() - 3600, robot_state_checked_at=time.time())
t.last_person_at = 0.0
for i in range(50):
    now = 1000.0 + i
    person(t, now)
    assert t.step(now) is None
assert sent == [], sent
assert st.data['tracking_status'] == 'robot_state_unknown'
assert t.last_person_at == now      # 看到人照样记着，状态恢复后不会以为很久没人

# 2. “动过之后的新状态”看机器人上报的时间，不看查询时间（查询一直新、内容是旧的）
t, st, sent = make_tracker(robot_charging=True, robot_state_stale=False)
t.last_move_wall = time.time()
st.update(robot_state_checked_at=time.time() + 30, robot_state_at=time.time() - 60)
assert not t._on_dock(st.snapshot())
st.update(robot_state_at=time.time() + 10)
assert t._on_dock(st.snapshot())
# 旧数据里没有 robot_state_at：按查询时间（以前的行为）
t2, st2, _ = make_tracker(robot_charging=True)
st2.update(robot_state_checked_at=time.time() + 30)
assert t2._on_dock(st2.snapshot())

# 3. 座被挪走：机器人报告没在充电，一直没人。最多试 MAX_DOCK_ATTEMPTS 次，第一次失败后不再转圈找人，
#    然后原地等。12-05 是 41 次 + 45 次转圈
t, st, sent = make_tracker(robot_charging=False, robot_state_stale=False, robot_state_at=time.time() + 3600)
t.travel = 20.0                       # 跟着人走远了：第一次回充前会先转圈找人
t.last_person_at = 0.0
now = 400.0
for i in range(20000):
    t.step(now)
    now += 1.0
docks = [s for s in sent if s[0] == 'dock']
turns = [s for s in sent if s[0] == 'cmd']
assert len(docks) == MAX_DOCK_ATTEMPTS, len(docks)
assert len(turns) == person_tracker.SEARCH_STEPS, len(turns)   # 只有第一次之前转了两圈
assert t.dock_gave_up and st.data['tracking_status'] == 'dock_failed'
# 放弃后看到人也不跟着跑
before = len(sent)
person(t, now)
assert t.step(now) is None and len(sent) == before

# 4. 人把它放回座上（新状态：在充电）：恢复，计数清零
st.update(robot_charging=True)
t.step(now + 1)
assert not t.dock_gave_up and t.dock_failures == 0

# 5. 看板“结束冷却”也能让它恢复
t.dock_gave_up, t.dock_failures = True, MAX_DOCK_ATTEMPTS
assert t.end_rest() is True
assert not t.dock_gave_up and t.dock_failures == 0

# 6. 平时：失败 3 次、第 4 次回去了（11-30、12-01 实际发生过），不能提前放弃
t, st, sent = make_tracker(robot_charging=False, robot_state_stale=False, robot_state_at=time.time() + 3600)
t.left_dock = True
t.last_person_at = 0.0
now = 400.0
while len([s for s in sent if s[0] == 'dock']) < 4:
    t.step(now)
    now += 1.0
assert not t.dock_gave_up and t.dock_failures == 3
st.update(robot_charging=True)
t.step(now + DOCK_RETRY_SECONDS)
assert t.dock_failures == 0 and not t.dock_gave_up

# 7. 状态不明时不跳舞（在座上原地转会卡住）
t, st, sent = make_tracker(robot_charging=None, robot_state_stale=True)
assert t.dance() is False

# ---------------- 看板“回充电座并冷却” ----------------
try:
    import runtime  # noqa: E402
except ImportError as exc:
    print('dock state ok (skipped dashboard button: %s)' % exc)
    raise SystemExit(0)


def press(robot):
    commands, rests = [], []
    ebo = types.SimpleNamespace(robot_state=lambda: robot, command=lambda suffix: commands.append(suffix))
    fake = types.SimpleNamespace(
        speaker=types.SimpleNamespace(ebo=ebo), config=types.SimpleNamespace(dock_rest_seconds=1080),
        tracker=types.SimpleNamespace(last_move_wall=0.0, rest=rests.append))
    result = runtime.Supervisor.dock_and_rest(fake)
    return result, commands, rests


# 12-05 01:35：Engine 给的是几小时前的“在充电”。以前只冷却不回充，现在照发回充
result, commands, rests = press({'state_at': time.time() - 6 * 3600, 'charging': 'true'})
assert commands == ['dock'] and result['docking'] and rests == [1080], (result, commands)
# 确定（新状态）在充电：只冷却
result, commands, rests = press({'state_at': time.time() - 1, 'charging': 'true'})
assert commands == [] and not result['docking'] and rests == [1080]
# 新状态没在充电：回充
result, commands, _ = press({'state_at': time.time() - 1, 'charging': 'false'})
assert commands == ['dock'] and result['docking']


def broken():
    raise OSError('engine down')


fake_ebo = types.SimpleNamespace(robot_state=broken, command=lambda s: sent_dock.append(s))
sent_dock = []
runtime.Supervisor.dock_and_rest(types.SimpleNamespace(
    speaker=types.SimpleNamespace(ebo=fake_ebo), config=types.SimpleNamespace(dock_rest_seconds=1080),
    tracker=None))
assert sent_dock == ['dock']      # 读不到状态也照发

print('dock state ok')
