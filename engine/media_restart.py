"""When to restart the bridge process because in-process rejoins can't bring the robot mic back.

Since 11-23 (fe9ca8c) a rejoin keeps the process's one AgoraService: re-initializing it in the
same process crashed the native SDK (rc=139). Twice since then (11-25 02:49 to 17:44, 11-29 03:46
to 18:55 Toronto) the robot's audio dropped mid-session and about 600 rejoins in a row never got a
byte back, while a fresh process got audio within a second both times. Before 11-23 every rejoin
built a new service, and those always got audio straight away.

So: after a few rejoins in a row where the robot was in the channel, was asked to open its mic,
and still sent nothing, exit the process and let run.sh start a fresh one. If the robot itself is
broken a restart won't help either, so restarts in a row back off, and the back-off survives the
restart (it is kept in a small JSON file).
"""
import json
import os
import time

# Rejoins in a row that ended in "robot present, asked for its mic 5 times, 0 bytes".
# The watchdog rejoins at most every 90 s, so 3 is about 5 minutes of silence.
FAILED_REJOINS = 3
# Wait before the 1st, 2nd, 3rd and every later restart in a row.
BACKOFF_S = (0, 600, 1800, 3600)
# Audio flowing this long ends the streak.
HEALTHY_RESET_S = 120


class MediaRestart:
    def __init__(self, path, failed_rejoins=FAILED_REJOINS, backoff=BACKOFF_S,
                 healthy_reset=HEALTHY_RESET_S):
        self.path = path
        self.failed_rejoins = failed_rejoins
        self.backoff = backoff
        self.healthy_reset = healthy_reset
        self.failed = 0             # rejoins in a row that got no audio, this process
        self._healthy_since = None
        state = self._load()
        self.streak = int(state.get("streak", 0))       # restarts in a row, across processes
        self.last_at = float(state.get("last_at", 0.0))

    def rejoin_result(self, result):
        """Outcome of one rejoin's mic recovery ("receiving", "exhausted", "stale", ...)."""
        if result == "exhausted":
            self.failed += 1
        elif result == "receiving":
            self.failed = 0

    def tick(self, now, mic_ok, busy=False):
        """Called from the watchdog. Returns why to restart now, or None."""
        if mic_ok:
            self.failed = 0
            if self._healthy_since is None:
                self._healthy_since = now
            if self.streak and now - self._healthy_since >= self.healthy_reset:
                self.streak = 0
                self._save()
            return None
        self._healthy_since = None
        if self.failed < self.failed_rejoins or busy:
            return None
        wait = self.backoff[min(self.streak, len(self.backoff) - 1)]
        if self.streak and now - self.last_at < wait:
            return None
        return ("robot mic sent nothing after %d rejoins in a row (restart %d in a row)"
                % (self.failed, self.streak + 1))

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
