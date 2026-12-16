"""Per-action settlement evidence. No network access and no raw packet/identity storage."""
from __future__ import annotations

import os
import uuid


def _ack_grace_limit():
    try:
        v = float(os.environ.get("FLASH_SETTLE_ACK_GRACE", "36") or 36)
    except (TypeError, ValueError):
        v = 36.0
    return max(24.0, min(45.0, v))


class SettlementWatch:
    """One pending action per turn. Re-sends never move the original clock."""

    def __init__(self, mode, emit, ack_grace_s=None):
        self.mode = mode
        self._emit = emit
        self.battle_id = uuid.uuid4().hex[:12]
        self.ack_grace_s = _ack_grace_limit() if ack_grace_s is None else max(24.0, min(45.0, float(ack_grace_s)))
        self.seq = 0
        self.active = False
        self.stats = dict(actions=0, retries=0, slow=0, resumed=0, aborts=0,
                          zero_skill=0, unexpected_skill=0, decode_failed=0, closed=0)

    def emit(self, kind, **fields):
        try:
            self._emit(kind, **fields)
        except Exception:
            pass  # Diagnostic sinks must not change the battle loop.

    def start(self, now, turn, actor, skill, path="normal"):
        if self.active and self.turn == turn:
            self.repeats += 1
            self.stats["retries"] += 1
            self.changed |= skill != self.skill or actor != self.actor
            self.last_path = path
            return
        self.seq += 1
        self.stats["actions"] += 1
        self.active = True
        self.start_ts = now
        self.turn = turn
        self.actor = actor
        self.skill = skill
        self.last_path = path
        self.changed = False
        self.repeats = self.frames = self.acks = self.duplicates = 0
        self.raw_bytes = self.transport_errors = self.parse_errors = 0
        self.last_rx = self.last_progress = self.first_progress = self.first_ack = None
        self.last_cmd = 0
        self.checks = 0
        self.aborted = False
        self.other_battle = False
        self.last_bad_log = None

    def transport(self, nbytes, errors, malformed):
        if self.active:
            self.raw_bytes += nbytes
            self.transport_errors += errors
            self.parse_errors += malformed

    def packet(self, now, cmd):
        if not self.active:
            return
        self.last_rx = now
        self.frames += 1
        self.last_cmd = cmd
        if cmd not in (2405, 2394, 1002, 2477):
            self.other_battle = True
        if cmd == 2405:
            self.acks += 1
            if self.first_ack is None:
                self.first_ack = now
        elif cmd == 2394:  # Only the observed countdown qualified in the historical windows.
            self.last_progress = now
            if self.first_progress is None:
                self.first_progress = now

    def signal(self):
        if self.last_progress is not None:
            return "battle_update"
        if self.acks:
            return "ack_only" if self.frames == self.acks else "ack_and_other"
        if self.parse_errors:
            return "unreadable"
        if self.frames:
            return "other_frames"
        if self.raw_bytes:
            return "bytes_only"
        if self.transport_errors:
            return "read_error"
        return "no_observed_frames"

    def fields(self, now):
        return dict(battle_id=self.battle_id, action=self.seq, turn=self.turn,
                    mode=self.mode, wait_s=round(max(0, now-self.start_ts), 3),
                    signal=self.signal(), frames=self.frames, ack_count=self.acks,
                    first_ack_s=None if self.first_ack is None else round(self.first_ack-self.start_ts, 3),
                    last_rx_age_s=None if self.last_rx is None else round(now-self.last_rx, 3),
                    progress_age_s=None if self.last_progress is None else round(now-self.last_progress, 3),
                    last_cmd=self.last_cmd, rx_bytes=self.raw_bytes, read_errors=self.transport_errors,
                    parse_errors=self.parse_errors, duplicates=self.duplicates,
                    resend=self.repeats, changed_skill=self.changed, path=self.last_path)

    def checkpoint(self, now, index, decision):
        if not self.active or index <= self.checks:
            return
        if not self.checks:
            self.stats["slow"] += 1
        self.checks = index
        self.emit("settle_miss", miss=index, decision=decision, **self.fields(now))

    def timeout_reason(self):
        # A receipt is evidence of transport only. Do not claim the server
        # rejected a skill, or label this case a disconnected socket.
        if (self.mode in (1, 2) and self.acks and self.last_progress is None
                and not self.other_battle and not self.parse_errors and not self.transport_errors):
            return "action_unconfirmed"
        return "battle_stall"

    def abort(self, now):
        if not self.active or self.aborted:
            return
        self.aborted = True
        self.stats["aborts"] += 1
        self.emit("settle_abort", miss=self.checks, reason=self.timeout_reason(), **self.fields(now))

    def undecodable(self, now):
        """Incomplete 2505 is evidence of traffic, not a new round."""
        if not self.active:
            return
        self.packet(now, 2505)
        self.parse_errors += 1
        self.stats["decode_failed"] += 1
        if self.last_bad_log is None or now - self.last_bad_log >= 8:
            self.last_bad_log = now
            self.emit("settle_unreadable", **self.fields(now))

    def poll(self, now, allow_retry=True):
        """Choose once per interval.

        v1.9.25: When 2405 ack is confirmed and transport is healthy, grant grace up to
        ack_grace_s (default 36s) to cover the opponent's 30s turn-selection timer +
        settlement RTT; unacked silence still aborts at 24s, and unacked 2394 grace stays 30s.
        """
        if self.mode not in (1, 2) or not self.active or self.aborted:
            return "hold"
        elapsed = now - self.start_ts
        if elapsed < 8:
            return "hold"
        ack_healthy = bool(self.acks and not self.parse_errors and not self.transport_errors)
        grace_cap = self.ack_grace_s if ack_healthy else 30.0
        # v1.9.31: ack 已确认且等待期收到新 S2C 2394 倒计时时，按首次 2394 时刻+33s 覆盖完整 30s 倒计时（上限 50s，不因重复 2394 无限续期）
        if ack_healthy and self.first_progress is not None:
            _fp_off = max(0.0, self.first_progress - self.start_ts)
            grace_cap = min(50.0, max(grace_cap, _fp_off + 33.0))
        index = min(3, int(elapsed // 8))
        if self.checks >= 3:
            if elapsed < grace_cap:
                return "hold"
            self.abort(now)
            return "abort"
        if index <= self.checks:
            return "hold"
        if index == 3:
            # Evidence is anchored to the 24s boundary even on a slow UI tick.
            recent = (self.last_progress is not None
                      and self.last_progress - self.start_ts >= 16)
            decision = "grace" if ((recent or ack_healthy) and elapsed < grace_cap) else "abort"
        elif (index == 1 and allow_retry and not self.repeats and not self.duplicates
              and self.signal() == "no_observed_frames"):
            decision = "retry_once"
        else:
            decision = "wait"
        self.checkpoint(now, index, decision)
        if decision == "abort":
            self.abort(now)
        return decision

    def settled(self, now, segments, uid):
        if not self.active:
            return
        mine = [s for s in segments if s.get("userID") == uid and s.get("petcatchtime")]
        actors = [s for s in mine if s["petcatchtime"] == self.actor]
        skills = {s.get("skillID") for s in actors if s.get("skillID")}
        if not mine:
            result = "decode_failed" if not segments else "missing_self"
            self.stats["decode_failed"] += 1
        elif not actors:
            result = "actor_changed"
        elif not skills:
            result = "zero_skill"
            self.stats["zero_skill"] += 1
        elif self.skill not in skills:
            result = "unexpected_skill"
            self.stats["unexpected_skill"] += 1
        else:
            result = "matched"
        if self.checks and mine and not self.aborted:
            self.stats["resumed"] += 1
        if self.checks or result != "matched" or self.repeats or now - self.start_ts >= 8:
            self.emit("settle_result", result=result, after_abort=self.aborted,
                      hp_unknown=any(s.get("remainHp")==0 and s.get("maxHp")==0 for s in actors),
                      forced_switch=any(bool(s.get("requireSwitchCatchTime")) for s in actors),
                      **self.fields(now))
        self.active = False

    def finish(self, now, reason):
        if self.active:
            if reason == "closed":
                self.stats["closed"] += 1
            self.emit("settle_interrupted", reason=reason, after_abort=self.aborted, **self.fields(now))
            self.active = False
