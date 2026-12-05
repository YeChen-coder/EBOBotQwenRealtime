"""视觉跟随：Frigate 检测到人 -> 按角度转向让人居中，太远就往前走一段。

“动一下、看一下”：每次转向/前进后（前进由 hold 到期自动停车），
之后必须收到移动结束后的新检测才会再动，避免按过时的 box 转过头。
不倒车（机器人没有后视），人太近时只停住。

自动回充：只在“跟随把机器人带离了充电座”之后才计时；连续 dock_after 秒
没看到人 -> 原地每次转 45° 转一圈找人 -> 仍没人就发回充命令。
"""
from __future__ import annotations
from dataclasses import dataclass
import json
import logging
import threading
import time
from typing import Callable
from urllib import request

import timers

LOG = logging.getLogger('ebo-person-tracker')

# 转向用“按角度转”（103001）：以前用摇杆小幅转（力度 20、0.6 秒）基本转不动，
# 一天多发了五千多次转向、人始终不在中间，所以几乎没往前走过
HFOV_DEG = 76            # 画面横向视角（实测：转 45° 画面平移约 60% 宽度）
MIN_ROTATE_DEG = 6       # 偏差小于这个角度不转，避免来回抖
MAX_ROTATE_DEG = 60
DEAD_ZONE = MIN_ROTATE_DEG / (HFOV_DEG / 2)
FORWARD_SPEED = 70
FAR_HOLD = 2.0           # 很远（框高 < VERY_FAR_HEIGHT）一次走 2 秒
NEAR_HOLD = 1.2          # 稍远一次走 1.2 秒
VERY_FAR_HEIGHT = 0.3
# 远近按人框高度判断（广角镜头贴地仰拍：面积会把远处站着的人算大；水平方向畸变也比垂直大）
FAR_HEIGHT = 0.5         # 头没被切掉、框高不到画面一半：远，往前走（实测隔壁房间站着的人约 0.29）
CLOSE_HEIGHT = 0.8       # 框高超过画面 80%：近，停住
EDGE = 0.03              # 框贴到画面上/下边缘（头或脚被切掉）
# 在充电座上原地转向会卡在座上：先笔直开出去（实测 70 x 2 秒能明显离开），再开始跟人
EXIT_SPEED = 70
EXIT_HOLD = 2.5
# 离开充电座后累计前进量（速度/60 x 秒）。没走远时在座旁转圈会卡在座上：不找了，直接回充
NEAR_DOCK_TRAVEL = 6.0
SETTLE = 0.4             # 停车后等画面稳定再采信新检测
DETECTION_MAX_AGE = 1.5  # 超过此时长的检测视为过时
SEARCH_STEP_DEGREES = 30 # 找人时每次原地转的角度（正值右转，实测 45° 约 2 秒转完）
SEARCH_STEPS = 24        # 24 x 30° = 转两圈
SEARCH_STEP_WAIT = 3.5   # 转完 + 画面稳定 + Frigate 出检测结果
DOCK_RETRY_SECONDS = 300
# 640x360 画面里小于这个面积的“人”不理（走廊远处真人约 4400 像素，窗外剪影约 1200）
MIN_PERSON_PIXELS = 2500
SCAN_CONFIRM_DELAY = 1.0  # 自识别看到人后隔这么久同一方向再看一次，两次都在才算 # 发了回充但还没充上电，这么久之后再试一次
# 回充连着失败这么多次就不再自己试，原地等人放回去（真充上电或看板“结束冷却”后恢复）。
# 平时最多连败 3 次、第 4 次能回去（11-30、12-01）；12-05 白天座被撞歪，它试了 41 次、
# 中间转圈找人 45 次，一直到 3% 的电。第一次失败后也不再转圈找人：找人不能帮它找到座
MAX_DOCK_ATTEMPTS = 5
# 早上播天气时跳的一段舞（约 16 秒，命令还有 1~2 秒延迟；天气录音约 20 秒，跳完她回话时履带已经停了）。
# ('drive', 速度, 秒) 往前冲；('turn', 角度) 按角度转（103001，正 = 右）。
# 实测（10-28 真机）：转圈、扭动都用按角度转——转得准、快（360° 实际转约 1 秒），贴着家具也转得开；
# 双摇杆连续转（move/vector 的 rx）buttons=1 时 0.3 秒只转约 15°，buttons=0 时会推着机身蹭到家具上卡住。
# 充电座出来右边十几厘米就是家具、正前方是椅子：刚出座就转圈会扫到家具卡住（实测撞上后怎么转都转不动），
# 所以先往左转向屋里的空地、再往前开一段，到中间再跳。左右扭对称、两圈方向相反，跳完还朝着屋里。
# 已经不在座上（之前跟着人出来了）就只原地跳，不做出座这段
DANCE_LEAVE_DOCK = (
    ('drive', EXIT_SPEED, EXIT_HOLD),            # 在座上不能原地转，先开出去
    ('turn', -70), ('drive', EXIT_SPEED, 1.5),   # 转向左边的空地，开到屋子中间
)
DANCE = (
    ('turn', 360),                               # 转一圈
    ('turn', 35), ('turn', -35), ('turn', 35), ('turn', -35),    # 扭一扭
    ('drive', 100, 0.3), ('drive', 100, 0.3),    # 蹦两下
    ('turn', -360),                              # 反着再转一圈
)
DANCE_GAP = 0.25          # 两个动作之间停一下，动作才分得开
TURN_BASE = 0.7           # 按角度转：起步 + 每度的时间（实测 35° 约 1 秒一下、360° 约 2 秒）
TURN_PER_DEGREE = 0.004


@dataclass
class Detection:
    object_id: str
    box: tuple[float, float, float, float]
    received_at: float
    stationary: bool = False


def _contains(outer, inner) -> bool:
    """outer 是否（几乎）整个包住另一个更小的 inner 框"""
    ix = max(0.0, min(outer[2], inner[2]) - max(outer[0], inner[0]))
    iy = max(0.0, min(outer[3], inner[3]) - max(outer[1], inner[1]))
    inner_area = (inner[2] - inner[0]) * (inner[3] - inner[1])
    outer_area = (outer[2] - outer[0]) * (outer[3] - outer[1])
    return inner_area > 0 and outer_area > inner_area * 1.5 and ix * iy >= 0.9 * inner_area


def _iou(a, b) -> float:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def person_distance(box, width: float, height: float) -> str:
    """'far' / 'ok' / 'close'。机器人贴地仰拍：离得近时头先被切掉，再近腿就占满整个画面。"""
    x1, y1, x2, y2 = box
    h = (y2 - y1) / height
    cut_top = y1 / height < EDGE
    cut_bottom = y2 / height > 1 - EDGE
    if (cut_top and cut_bottom) or h >= CLOSE_HEIGHT:
        return 'close'
    if h < FAR_HEIGHT and not cut_top:
        return 'far'
    return 'ok'


def fetch_detect_size(frigate_url: str, camera: str) -> tuple[int, int]:
    with request.urlopen(frigate_url.rstrip('/') + '/api/config', timeout=5) as response:
        detect = json.load(response)['cameras'][camera]['detect']
    return int(detect['width']), int(detect['height'])


class PersonTracker:
    def __init__(self, config, state, command: Callable[[str, str], None],
                 allowed: Callable[[], bool], frame_size: Callable[[], tuple[int, int]] | None = None,
                 in_conversation: Callable[[], bool] = lambda: False):
        self.config = config
        self.state = state
        self.command = command
        self.allowed = allowed
        self.in_conversation = in_conversation
        self._frame_size = frame_size or (lambda: fetch_detect_size(config.frigate_url, config.camera_name))
        self.size: tuple[int, int] | None = None
        self._size_retry_at = 0.0
        self.lock = threading.Lock()
        self.tracks: dict[str, Detection] = {}
        self.target: str | None = None
        self.settled: str | None = None  # 已对准、距离合适的那个人
        # 找人转圈时用的直接识别（ScanDetector.people），由 runtime 注入；None 表示只靠 Frigate
        self.scan = None
        self.next_look_at = 0.0  # 此时间之前收到的检测不采信
        self.dock_after = config.tracking_dock_after_seconds
        self.last_person_at = time.monotonic()
        self.left_dock = False   # 是否由跟随把机器人带离了充电座
        self.searching = False
        self.search_steps_left = 0
        self.travel = 0.0        # 离开充电座后累计前进量，用来判断是否还在座旁
        self.dock_requested_at: float | None = None
        self.dock_failures = 0      # 连着几次回充没充上电（真充上电才清零）
        self.dock_gave_up = False   # 连败 MAX_DOCK_ATTEMPTS 次：原地等人放回去
        self.last_move_wall = 0.0
        self.rest_until = 0.0     # 用户让它回去充电后，这段时间内不追人
        left = timers.remaining(config.timers_path, 'dock_rest')
        if left > 0:
            self.rest_until = time.monotonic() + left
            LOG.info('Restored dock rest after restart: %.0f s left', left)
        self.off_dock_reported = False
        self.dancing = False
        self.last_seen_wall = 0.0   # 最近一次 Frigate 报告画面里有人（墙上时间）；早上播报据此判断妈妈起来没有
        self.hold_on_dock: Callable[[], bool] = lambda: False   # 由 runtime 注入：早上播报在等人时不自己出座
        self.stopping = threading.Event()
        self.client = None
        state.update(tracking_enabled=True, tracking_status='idle',
                     tracking_dock_after_seconds=self.dock_after)

    def frame_size(self, now: float) -> tuple[int, int]:
        if self.size is None and now >= self._size_retry_at:
            try:
                self.size = self._frame_size()
                LOG.info('Frigate detect size for %s: %dx%d', self.config.camera_name, *self.size)
            except Exception as exc:
                self._size_retry_at = now + 60
                LOG.warning('Cannot read Frigate detect size (%s); assuming 1280x720', type(exc).__name__)
        return self.size or (1280, 720)

    def observe(self, payload: dict, now: float | None = None):
        """处理一条 frigate/events 消息（MQTT 线程调用）。"""
        now = time.monotonic() if now is None else now
        event = payload.get('after')
        if not isinstance(event, dict):
            return
        if event.get('camera') != self.config.camera_name or event.get('label') != 'person':
            return
        object_id = event.get('id')
        if not isinstance(object_id, str):
            return
        with self.lock:
            if payload.get('type') == 'new':
                LOG.info('Frigate person %s: score %.2f box %s', object_id, float(event.get('score') or 0),
                         [round(float(v)) for v in event.get('box') or []])
            if payload.get('type') == 'end' or event.get('end_time') is not None:
                if object_id in self.tracks:
                    LOG.info('Frigate person %s gone (top score %.2f)', object_id, float(event.get('top_score') or 0))
                self.tracks.pop(object_id, None)
                if self.target == object_id:
                    self.target = None
                return
            box = event.get('box')
            if not (isinstance(box, (list, tuple)) and len(box) == 4):
                return
            try:
                box = tuple(float(v) for v in box)
            except (TypeError, ValueError):
                return
            if (box[2] - box[0]) * (box[3] - box[1]) < MIN_PERSON_PIXELS:
                return  # 太小：实测窗户上的剪影（18x69 像素）被认成人，把回充打断了
            self.tracks[object_id] = Detection(object_id, box, now, bool(event.get('stationary')))
            self.last_seen_wall = time.time()

    def person_seen_within(self, seconds: float) -> bool:
        return time.time() - self.last_seen_wall <= seconds

    def _fresh_state(self, snapshot: dict) -> bool:
        # 充电状态定期刷新；只采信最后一次移动之后机器人上报的状态，
        # 否则刚驶离充电座时的旧状态会被当成还在座上。看的是机器人上报的时间，不是查询时间：
        # 12-03 查询一直是新的，内容却是几小时前的“在充电”，它被当成还在座上，连着“出座”133 次
        stamp = snapshot.get('robot_state_at')
        if stamp is None:
            stamp = snapshot.get('robot_state_checked_at', 0)
        return (stamp or 0) > self.last_move_wall + 5

    def _on_dock(self, snapshot: dict) -> bool:
        return snapshot.get('robot_charging') is True and self._fresh_state(snapshot)

    def decide(self, now: float) -> dict | None:
        """返回本步要发的移动向量，或 None（不动）。"""
        with self.lock:
            for object_id in [k for k, d in self.tracks.items() if now - d.received_at > 30]:
                del self.tracks[object_id]
            if any(now - d.received_at <= DETECTION_MAX_AGE for d in self.tracks.values()):
                self.last_person_at = now
            fresh = [d for d in self.tracks.values()
                     if d.received_at >= self.next_look_at and now - d.received_at <= DETECTION_MAX_AGE]
            if not fresh:
                return None
            # Frigate 偶尔留下包住真人的大“幽灵框”（实测：真人框被另一个大框整个包住），去掉外层那个
            fresh = [d for d in fresh if not any(o is not d and _contains(d.box, o.box) for o in fresh)] or fresh
            # 继续跟当前目标；目标丢失时换成画面里最大（最近）的人
            current = next((d for d in fresh if d.object_id == self.target), None)
            width, height = self.frame_size(now)
            target = current or max(fresh, key=lambda d: (d.box[2] - d.box[0]) * (d.box[3] - d.box[1]))
            self.target = target.object_id

        x1, y1, x2, y2 = target.box
        offset = ((x1 + x2) / 2 / width) * 2 - 1  # -1 左 .. 1 右
        distance = person_distance(target.box, width, height)
        height_ratio = (y2 - y1) / height
        self.state.update(tracking_offset=round(offset, 2), tracking_distance=distance,
                          tracking_height_ratio=round(height_ratio, 2))

        # 已经对准过、一直没动的人（睡觉、坐着看电视）：不再反复调整，夜里电机就不会一直响
        if target.stationary and target.object_id == self.settled:
            self.state.update(tracking_status='centered')
            return None

        move = None
        if abs(offset) > DEAD_ZONE:
            # 先对准再走：正角度右转（实测 +45° 右转约 2 秒）
            angle = max(-MAX_ROTATE_DEG, min(MAX_ROTATE_DEG, round(offset * HFOV_DEG / 2)))
            move = {'rotate': angle}
        elif distance == 'far':
            move = {'forward': FAR_HOLD if height_ratio < VERY_FAR_HEIGHT else NEAR_HOLD}

        if move is None:
            self.settled = target.object_id
            self.state.update(tracking_status='too_close' if distance == 'close' else 'centered')
        else:
            self.settled = None
            self.state.update(tracking_status='following')
        return move

    def _drive(self, speed: int, hold: float, what: str) -> bool:
        ok = self._send('move/vector', json.dumps({'lx': 0, 'ly': -speed, 'rx': 0, 'ry': 0,
                                                   'hold': hold, 'buttons': 1}), what)
        if ok:
            self.left_dock = True
            self.travel += speed / 60 * hold
        return ok

    def _send(self, suffix: str, payload: str, what: str) -> bool:
        try:
            self.command(suffix, payload)
            if suffix != 'dock':
                self.last_move_wall = time.time()
            return True
        except Exception as exc:
            self.state.update(tracking_last_error=type(exc).__name__)
            LOG.warning('%s failed: %s', what, exc)
            return False

    def step(self, now: float | None = None) -> dict | None:
        now = time.monotonic() if now is None else now
        if self.in_conversation():
            # 正在聊天就说明人在旁边，只是摄像头没拍到（实测妈妈坐着聊天时它自己回充，
            # Engine 回充时断开声音和视频，一句回答没播出来）。聊完再从头计时。
            # 要放在最前面：聊天中“有人在说话”时 allowed() 为假、直接返回，放后面就不刷新（实测
            # 10-28 早上播报后的对话里一直没刷新，对话一结束马上按“5 分钟没人”回充）
            self.last_person_at = now
        if self.dancing:
            return None
        if not self.allowed():
            self.state.update(tracking_status='paused')
            return None
        if now < self.rest_until:
            self.state.update(tracking_status='resting', tracking_rest_seconds=round(self.rest_until - now))
            return None
        snapshot = self.state.snapshot()
        if snapshot.get('robot_state_stale'):
            # 机器人的上报停了，不知道它在不在座上：不跟人也不回充。当成在座上会一直“笔直出座”
            # 往前冲（12-03），当成不在座上会在座上原地转、卡住。Engine 收不到上报会自己重启恢复
            with self.lock:
                if any(now - d.received_at <= DETECTION_MAX_AGE for d in self.tracks.values()):
                    self.last_person_at = now
            self.state.update(tracking_status='robot_state_unknown')
            return None
        on_dock = self._on_dock(snapshot)
        # “被跟随带离”只记在内存里，程序重启就丢了（实测：重启后机器人在外面待了 46 分钟没回去）。
        # 机器人自己报告“没在充电”也算不在座上；位置不明，所以这种情况不转圈找人、直接回充
        self.off_dock_reported = snapshot.get('robot_charging') is False and self._fresh_state(snapshot)
        if on_dock:
            # 回到充电座（不论谁送回去的）：停止计时，直到下次被跟随带离
            self.left_dock = self.searching = False
            self.search_steps_left = 0
            self.travel = 0.0
            self.dock_requested_at = None
            if self.dock_gave_up:
                LOG.info('Robot is charging again; automatic docking resumes')
            self.dock_failures = 0
            self.dock_gave_up = False
        if self.dock_gave_up:
            # 回充连着失败（座被挪了/卡住了）：原地等人放回去，不再跟人跑、不再试
            self.state.update(tracking_status='dock_failed')
            return None
        move = self.decide(now)
        if now - self.last_person_at <= DETECTION_MAX_AGE:
            if self.searching or self.dock_requested_at:
                LOG.info('Person found again; cancelling search / return to dock')
            self.searching = False
            self.search_steps_left = 0
            self.dock_requested_at = None
            if move is None:
                return None
            if on_dock and self.hold_on_dock():
                # 早上播报在等人起来：出座留给播报时的舞，自己先别开出去
                self.state.update(tracking_status='waiting_for_brief')
                return None
            if on_dock:
                # 在座上不能原地转（会卡住），先笔直开出去，下一轮再按人的位置调整
                if self._drive(EXIT_SPEED, EXIT_HOLD, 'Leave dock'):
                    LOG.info('Person seen; driving straight off the dock first')
                self.next_look_at = now + EXIT_HOLD + SETTLE
                self.state.update(tracking_status='leaving_dock')
                return {'forward': EXIT_HOLD, 'exit': True}
            if 'rotate' in move:
                angle = move['rotate']
                if self._send('cmd', json.dumps({'id': 103001, 'data': {'angle': angle}}), 'Turn command'):
                    LOG.info('Turning %+d deg toward person', angle)
                    self.left_dock = True
                # 转完（约 2 秒/45°）+ 画面稳定 + Frigate 出新检测，之前的框都不采信
                self.next_look_at = now + 0.8 + abs(angle) / 45 * 1.6 + SETTLE
            else:
                if self._drive(FORWARD_SPEED, move['forward'], 'Approach'):
                    LOG.info('Approaching person for %.1fs', move['forward'])
                self.next_look_at = now + move['forward'] + SETTLE
            return move
        return self._absent_step(now)

    def _absent_step(self, now: float) -> dict | None:
        absent = now - self.last_person_at
        self.state.update(tracking_absent_seconds=round(absent))
        if not self.left_dock and not self.off_dock_reported:
            self.state.update(tracking_status='idle')
            return None
        if self.dock_requested_at is not None:
            if now - self.dock_requested_at < DOCK_RETRY_SECONDS:
                self.state.update(tracking_status='returning_to_dock')
                return None
            self.dock_requested_at = None
            self.dock_failures += 1
            if self.dock_failures >= MAX_DOCK_ATTEMPTS:
                LOG.warning('Robot still not charging after %d dock attempts; giving up until it is back '
                            'on the charger', self.dock_failures)
                self.dock_gave_up = True
                self.searching = False
                self.search_steps_left = 0
                self.state.update(tracking_status='dock_failed')
                return None
            LOG.warning('Robot not charging %ds after dock command (attempt %d of %d); retrying',
                        DOCK_RETRY_SECONDS, self.dock_failures, MAX_DOCK_ATTEMPTS)
        if absent < self.dock_after:
            self.state.update(tracking_status='waiting')
            return None
        if now < self.next_look_at:
            return None
        if not self.searching:
            self.searching = True
            if self.dock_failures:
                LOG.info('No person for %.0f min; docking again without a search (attempt %d of %d)',
                         absent / 60, self.dock_failures + 1, MAX_DOCK_ATTEMPTS)
                self.search_steps_left = 0
            elif self.travel < NEAR_DOCK_TRAVEL:
                LOG.info('No person for %.0f min and still near the dock (travel %.1f); docking without a search',
                         absent / 60, self.travel)
                self.search_steps_left = 0
            else:
                LOG.info('No person for %.0f min; turning around twice to look before returning to dock',
                         absent / 60)
                self.search_steps_left = SEARCH_STEPS
        if self.search_steps_left > 0 and self.scan is not None:
            # 每停稳一个方向先自己看一眼：沙发上趴着/坐着/半身的人 Frigate 常常认不出
            found = self._scan_for_person(now)
            if found is not None:
                return found
        if self.search_steps_left > 0:
            self.search_steps_left -= 1
            self._send('cmd', json.dumps({'id': 103001, 'data': {'angle': SEARCH_STEP_DEGREES}}),
                       'Search rotation')
            self.next_look_at = now + SEARCH_STEP_WAIT
            self.state.update(tracking_status='searching')
            return {'rotate': SEARCH_STEP_DEGREES}
        self.searching = False
        if self._send('dock', '', 'Dock command'):
            LOG.info('Returning to dock (no person for %.0f min)', absent / 60)
        self.dock_requested_at = now
        self.state.update(tracking_status='returning_to_dock')
        return {'dock': True}

    def _scan_once(self):
        try:
            people, (scan_w, scan_h) = self.scan()
        except Exception as exc:
            LOG.warning('Search scan failed: %s', exc)
            return [], (1, 1)
        area_scale = (640 * 360) / (scan_w * scan_h)
        people = [(s, b) for s, b in people if (b[2] - b[0]) * (b[3] - b[1]) * area_scale >= MIN_PERSON_PIXELS]
        return people, (scan_w, scan_h)

    def _scan_for_person(self, now: float) -> dict | None:
        people, (scan_w, scan_h) = self._scan_once()
        if not people:
            return None
        # 暗处噪点偶尔会被认成人（实测 0.36 分、画面里根本没人）：同一方向再看一次，两次都在才算
        time.sleep(SCAN_CONFIRM_DELAY)
        again, _ = self._scan_once()
        people = [(s, b) for s, b in people if any(_iou(b, b2) > 0.3 for _, b2 in again)]
        if not people:
            LOG.info('Search scan saw a person once but not on the second look; ignoring')
            return None
        width, height = self.frame_size(now)
        score, box = max(people, key=lambda p: (p[1][2] - p[1][0]) * (p[1][3] - p[1][1]))
        score = float(score)
        box = tuple(float(v) for v in (box[0] * width / scan_w, box[1] * height / scan_h,
                                       box[2] * width / scan_w, box[3] * height / scan_h))
        with self.lock:
            self.tracks['scan'] = Detection('scan', box, now)
            self.target = 'scan'
        self.last_person_at = now
        self.searching = False
        self.search_steps_left = 0
        LOG.info('Search found a person (score %.2f); following', score)
        self.state.update(tracking_status='following')
        return {'found': round(score, 2)}

    def dance(self) -> bool:
        """早上播天气时开心地跳一段（后台跑，不等）。跳的时候不跟人；跳完照常跟人，
        没人就按老规矩 dock_after 秒后回充。冷却中（刚让它回去充电）不跳。"""
        # 不知道在不在座上（上报停了）就不跳：在座上原地转会卡住；回充连败等人时也不跳
        if self.state.snapshot().get('robot_state_stale') or self.dock_gave_up:
            return False
        with self.lock:
            if self.dancing or time.monotonic() < self.rest_until or not self.allowed():
                return False
            self.dancing = True
        on_dock = self._on_dock(self.state.snapshot())
        self.state.update(tracking_status='dancing')
        threading.Thread(target=self._dance, args=(DANCE_LEAVE_DOCK + DANCE if on_dock else DANCE,),
                         name='tracker-dance', daemon=True).start()
        return True

    def _dance(self, moves):
        LOG.info('Dancing for the morning brief (%s)', 'from the dock' if len(moves) > len(DANCE) else 'in place')
        try:
            for move in moves:
                if self.stopping.is_set():
                    break
                if move[0] == 'drive':
                    self._drive(move[1], move[2], 'Dance step')
                    wait = move[2]
                else:
                    self._send('cmd', json.dumps({'id': 103001, 'data': {'angle': move[1]}}), 'Dance turn')
                    wait = TURN_BASE + abs(move[1]) * TURN_PER_DEGREE
                self.stopping.wait(wait + DANCE_GAP)
        finally:
            now = time.monotonic()
            # 跳完人多半就在旁边：从现在起重新计“多久没见到人”，画面稳了再采信检测
            self.left_dock = True
            self.last_person_at = now
            self.next_look_at = now + SETTLE
            self.dancing = False
            self.state.update(tracking_status='waiting', tracking_absent_seconds=0)
            LOG.info('Dance finished; following as usual')

    def rest(self, seconds: float):
        """已经发了回充命令：一段时间内不追人，也不再自己转圈找人/重复回充。"""
        now = time.monotonic()
        self.rest_until = now + seconds
        timers.save(self.config.timers_path, 'dock_rest', time.time() + seconds)
        self.searching = False
        self.search_steps_left = 0
        self.dock_requested_at = now
        self.state.update(tracking_status='resting', tracking_rest_seconds=round(seconds))
        LOG.info('Resting on the dock for %.0f min; not following people', seconds / 60)

    def end_rest(self) -> bool:
        """看板“结束冷却”：马上恢复正常跟随（调试时改完要立刻看效果）。返回之前是否在冷却。"""
        was_resting = time.monotonic() < self.rest_until
        self.rest_until = 0.0
        self.dock_requested_at = None
        # 回充连败后原地等着的，也从这里恢复（比如人已经放回去了，但状态还没更新）
        was_resting = was_resting or self.dock_gave_up
        self.dock_failures = 0
        self.dock_gave_up = False
        timers.save(self.config.timers_path, 'dock_rest', 0)
        self.state.update(tracking_status='idle', tracking_rest_seconds=0)
        LOG.info('Cooldown ended from the dashboard; following resumes')
        return was_resting

    def run(self):
        while not self.stopping.wait(0.2):
            self.step()

    def start_mqtt(self):
        import paho.mqtt.client as mqtt

        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id='ebo-qwen-tracker')

        def on_connect(c, _userdata, _flags, reason, _properties):
            connected = not reason.is_failure
            self.state.update(mqtt_connected=connected)
            if connected:
                c.subscribe('frigate/events', 0)

        def on_disconnect(_c, _userdata, _flags, _reason, _properties):
            self.state.update(mqtt_connected=False)

        def on_message(_c, _userdata, message):
            if message.retain:
                return
            try:
                payload = json.loads(message.payload)
                if isinstance(payload, dict):
                    self.observe(payload)
            except ValueError:
                LOG.warning('Ignored malformed Frigate event')

        client.on_connect, client.on_disconnect, client.on_message = on_connect, on_disconnect, on_message
        client.connect_async(self.config.mqtt_host, self.config.mqtt_port)
        client.loop_start()  # 断线自动重连
        self.client = client

    def stop(self):
        self.stopping.set()
        if self.client:
            self.client.loop_stop()
            self.client.disconnect()
        try:
            self.command('move/vector', json.dumps({'lx': 0, 'ly': 0, 'rx': 0, 'ry': 0, 'hold': 0, 'buttons': 0}))
        except Exception:
            pass
