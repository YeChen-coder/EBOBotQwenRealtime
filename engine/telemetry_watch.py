"""When to restart the bridge because the robot stopped reporting its state.

The robot reports battery and charging (telemetry, 101026) every 2 s while we are in its
session, and the bridge never asks for it. On 12-03 and 12-04 the reports stopped for hours
while video and mic still worked, and the bridge kept serving the last state it had. First the
dashboard showed "charging" while the robot drove around the room; then, after a restart,
"3 %, not charging" that never changed again until the next restart.

What stopped them: nothing on the robot side. After a second RTM login in the same process
(the mic watchdog's rejoins, or switching the session off and on) the robot's messages kept
arriving on the retired, logged-out client, and a check added on 11-23 dropped them as late
messages. 12-04 23:01 Toronto: 56 messages in 35 s. The bridge now handles them (RtmH in
ebo_bridge.py), and this watch stays as the safety net for any other way the reports stop.

So: when the robot is clearly in the session (video or mic arriving) but no report has come
for a while, ask again once (handshake + queries); if still nothing, exit the process and let
run.sh start a fresh one. Restarts in a row back off, and the back-off survives the restart
(small JSON file), so a robot that never reports cannot cause a restart loop.
"""
import json
import os
import time

# No report for this long while the robot is in the session: ask again.
STALE_S = 30
# Still no report: restart the process.
RESTART_S = 120
# Wait before the 1st, 2nd, 3rd and every later restart in a row.
BACKOFF_S = (0, 600, 1800, 3600)
# Reports flowing this long after a restart end the streak.
HEALTHY_RESET_S = 300


class TelemetryWatch:
    def __init__(self, path, stale_s=STALE_S, restart_s=RESTART_S, backoff=BACKOFF_S,
                 healthy_reset=HEALTHY_RESET_S):
        self.path = path
        self.stale_s = stale_s
        self.restart_s = restart_s
        self.backoff = backoff
        self.healthy_reset = healthy_reset
        self._awake_since = None     # when the robot was last seen joining the session
        self._requeried = False      # asked again during the current silence
        state = self._load()
        self.streak = int(state.get("streak", 0))       # restarts in a row, across processes
        self.last_at = float(state.get("last_at", 0.0))

    def silent_for(self, now, telemetry_at):
        """Seconds without a report since the robot was in the session, or 0."""
        if self._awake_since is None:
            return 0.0
        return now - max(telemetry_at or 0.0, self._awake_since)

    def tick(self, now, telemetry_at, awake):
        """Called from the watchdog. Returns "requery", "restart" or None.

        telemetry_at: wall time of the last report (None = none yet in this process).
        awake: the robot is in the session right now (video frames or mic audio arriving).
        """
        if not awake:
            # Asleep or gone: no reports are expected. Start counting again when it is back.
            self._awake_since = None
            self._requeried = False
            return None
        if self._awake_since is None:
            self._awake_since = now
        silent = self.silent_for(now, telemetry_at)
        if silent < self.stale_s:
            self._requeried = False
            if self.streak and now - self.last_at >= self.healthy_reset:
                self.streak = 0
                self._save()
            return None
        if silent < self.restart_s:
            if self._requeried:
                return None
            self._requeried = True
            return "requery"
        wait = self.backoff[min(self.streak, len(self.backoff) - 1)]
        if self.streak and now - self.last_at < wait:
            return None
        return "restart"

    def restarting(self, now=None):
        self.streak += 1
        self.last_at = time.time() if now is None else now
        self._save()

    def _load(self):
        try:
            with open(self.path) as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def _save(self):
        try:
            tmp = self.path + ".tmp"
            with open(tmp, "w") as f:
                json.dump({"streak": self.streak, "last_at": self.last_at}, f)
            os.replace(tmp, self.path)
        except OSError:
            pass
