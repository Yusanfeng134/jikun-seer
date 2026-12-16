"""BP 自动驾驶：在 BP 阶段改写 `45144` 的三次提交（禁选/首发/出战）。

默认 **dry-run**：只把"本该改成什么"打印出来，一个字节都不改。
加 `--live` 才真正改写（改写后用接管层重算校验字）。

依赖已全部验证过的地基：
  * 服务端强校验 → 我们必须自己维护滚动校验字链（relay_checksum）
  * 同长度改正文 → 服务端接受（test_rewrite 已验证）
  * 45144 正文固定 32 字节 = 8×BE32 → 只换精灵槽位，长度不变

用法（管理员，在游戏内）：
    # 空跑：打一局，只记录建议，不改包
    python bp_autopilot.py --dry-run --seconds 900 --log C:\\pktcap\\bp_auto.log

    # 真正启用（只接管禁选，首发/出战仍由客户端决定）
    python bp_autopilot.py --live --actions 1 --seconds 900 --log C:\\pktcap\\bp_auto.log
"""

from __future__ import annotations

import argparse
import os
import sys
import threading
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)
sys.path.insert(0, os.path.dirname(_HERE))

try:
    import pydivert
except ImportError:                                   # pragma: no cover
    print("缺少 pydivert")
    sys.exit(2)

from relay_checksum import detect_game_ports, next_checksum, split_frames  # noqa: E402

try:
    from seerproto import bags
except ImportError:                                   # pragma: no cover
    bags = None

try:
    sys.path.insert(0, os.path.join(os.path.dirname(_HERE), "report"))
    import bp_advisor as bpa
except ImportError:                                   # pragma: no cover
    bpa = None

LINES = []
LOG = ""


def out(msg):
    print(msg, flush=True)
    LINES.append(msg)
    try:
        flush_log()          # 每条事件即时落盘，方便外部实时读
    except Exception:                             # noqa: BLE001
        pass


def flush_log():
    if LOG:
        try:
            with open(LOG, "a", encoding="utf-8") as fh:
                fh.write("\n".join(LINES) + "\n")
            LINES.clear()
        except OSError:
            pass


class Session:
    def __init__(self):
        self.opp = []            # 41635：对手 12 只
        self.mine = []           # 43706：我方精灵
        self.rival_banned = []   # 45143：对手禁掉的我方 catchTime
        self.first_ct = None     # 首发 catchTime（action=2 时记录，action=3 要排除）
        self.conn_state = {}
        self.carry = {}
        self.carry_s2c = {}
        self.seq_seen = {}       # 每连接已处理过的 TCP 序号，防重传重复推进状态
        self.diverged = set()    # 已改写过、校验字链由我们接管的连接
        self.fixed_checksums = 0
        self.unfixable = 0
        self.rewritten_seqs = set()
        self.rewrites = 0
        self.skips = 0


def bp_package_ini():
    """读用户方案包里的 BP.ini / banpick.ini -> {"禁用": [id..], "首发": [id..], "出战": [id..]}

    优先用脚本策略选中的方案（覆盖率最高那个），保证 BP 与出招用同一套配置。
    """
    out = {"禁用": [], "首发": [], "出战": []}
    try:
        sys.path.insert(0, _HERE.replace(os.sep + "collect", os.sep + "report"))
        from script_policy import default_package
        pkg = default_package()
    except Exception:                                    # noqa: BLE001
        return out
    if not pkg:
        return out
    # 名字 -> id（banpick.ini 用名字）
    name2id = {}
    try:
        from petmeta import pets as _pets
        for pid, m in _pets().items():
            if m.get("name"):
                name2id.setdefault(m["name"], pid)
    except Exception:                                    # noqa: BLE001
        pass

    def to_ids(values):
        ids = []
        for v in values:
            if isinstance(v, int) and v > 0:
                ids.append(v)
            elif isinstance(v, str):
                v = v.strip()
                if not v:
                    continue
                if v.isdigit():                      # BP.ini 用数字ID
                    ids.append(int(v))
                else:                                # banpick.ini 用名字
                    hit = name2id.get(v)
                    if hit:
                        ids.append(hit)
        return ids

    for fn in ("BP.ini", "banpick.ini"):
        path = os.path.join(pkg, fn)
        if not os.path.exists(path):
            continue
        try:
            txt = open(path, "rb").read().decode("gbk", "ignore")
        except OSError:
            continue
        for line in txt.splitlines():
            line = line.strip()
            if "=" not in line:
                continue
            k, _, v = line.partition("=")
            k = k.strip()
            if k not in ("禁用", "首发", "出战", "ban"):
                continue
            key = "禁用" if k in ("禁用", "ban") else k
            toks = [t for t in v.split() if t]
            ids = to_ids(toks)
            if ids and not out[key]:
                out[key] = ids
    return out


# ---------------------------------------------------------------- 决策
def _available_mine(sess):
    banned = set(sess.rival_banned or [])
    return [p for p in sess.mine if p.get("catchTime") not in banned]


def decide(sess, action: int):
    """返回 (新的 5 个槽位 int 列表, 说明)。失败返回 (None, 原因)。"""
    if not bpa or not sess.opp or not sess.mine:
        return None, "缺少玩家/对手数据（需要 41635 和 43706）"

    try:
        adv = bpa.advise(sess.opp, sess.mine)
    except Exception as e:                            # noqa: BLE001
        return None, "建议引擎异常: %s" % e
    if adv.get("error"):
        return None, adv["error"]

    if action == 1:
        # 优先用用户 BP.ini 的「禁用」优先表（用户自己的策略）
        ini = bp_package_ini()
        order = ini.get("禁用") or []
        if order:
            rank = {pid: i for i, pid in enumerate(order)}
            opp_pets = [p for p in sess.opp if p.get("catchTime")]
            opp_sorted = sorted(opp_pets, key=lambda p: rank.get(p["id"], 999))
            picks = [p["catchTime"] for p in opp_sorted][:3]
            if len(picks) >= 3:
                return picks + [0, 0], "BP.ini 禁用优先表"
        picks = [b["catchTime"] for b in adv["bans"]][:3]
        if len(picks) < 3:                            # 补齐：用对手阵容里还没被选的
            have = set(picks)
            for p in sess.opp:
                if p["catchTime"] not in have and p.get("hp", 1) > 0:
                    picks.append(p["catchTime"])
                    if len(picks) == 3:
                        break
        if len(picks) < 3:
            return None, "凑不满 3 只禁选"
        return picks + [0, 0], "按历史风险表"

    if action == 2:
        avail = _available_mine(sess)
        if not avail:
            return None, "我方没有可用精灵"
        try:
            sig = bpa.start_signals(sess.opp, sess.mine,
                                    [p for p in sess.rival_banned or []])
        except Exception:                             # noqa: BLE001
            sig = {}
        # 优先用 BP.ini 的首发，其次历史最常，最后启发式
        by_name = {}
        for p in avail:
            nm = bpa.pet_meta(p["id"])["name"]
            by_name.setdefault(nm, p["catchTime"])
        pkg_ini = bp_package_ini()
        _pid2name = {}
        _ct_by_pid = {p["id"]: p["catchTime"] for p in avail}
        for _pid in pkg_ini.get("首发") or []:
            if _pid in _ct_by_pid:
                return [_ct_by_pid[_pid], 0, 0, 0, 0], "方案包 BP.ini 首发"
        for key in ("bpini",):
            nm = (sig.get(key) or "").split("（")[0]
            if nm in by_name:
                return [by_name[nm], 0, 0, 0, 0], "历史 BP.ini 首发"
        for h in sig.get("history") or []:
            if h["name"] in by_name:
                return [by_name[h["name"]], 0, 0, 0, 0], "历史最常首发"
        return [avail[0]["catchTime"], 0, 0, 0, 0], "兜底（我方第一只可用）"

    if action == 3:
        avail = _available_mine(sess)
        # action=3 的 5 个槽位是"除首发外的另外 5 只"，必须排除首发
        first = getattr(sess, "first_ct", None)
        if first:
            avail = [p for p in avail if p["catchTime"] != first]
        if len(avail) < 5:
            return None, "可用精灵不足 5 只（已排除首发）"
        ini = bp_package_ini()
        order = ini.get("出战") or []
        rank = {pid: i for i, pid in enumerate(order)}
        avail_sorted = sorted(avail, key=lambda p: rank.get(p["id"], 999))
        return [p["catchTime"] for p in avail_sorted[:5]], "方案包 BP.ini 出战表（已排除首发）"

    return None, "未知 action"


# ---------------------------------------------------------------- 主循环
DIVERGE_TEST = 0


def run_with_handle(ports, sess, deadline, live, actions):
    """开一个 WinDivert 句柄跑内层循环；端口变化或到点时返回。

    为什么要在外面套一层：**游戏服端口每次重连都会变**（实测见过 1201/1211/1212），
    而 WinDivert 的过滤器一旦 open 就不能改，所以必须"关掉重开"。
    """
    flt = " or ".join("tcp.SrcPort == %d or tcp.DstPort == %d" % (p, p) for p in ports)
    out("打开句柄，端口 %s" % sorted(ports))
    try:
        w = pydivert.WinDivert(flt, recalculate_checksums=True)
        w.open()
    except OSError as e:
        out("WinDivert 打开失败: %s（需要管理员）" % e)
        return "error"

    reason = {"v": None}

    def controller():
        cur = set(ports)
        while reason["v"] is None:
            time.sleep(2)
            if time.time() > deadline:
                reason["v"] = "timeout"
                break
            new = set(detect_game_ports())
            if new and new != cur:
                reason["v"] = "ports"
                out("端口变化 %s -> %s，重开句柄" % (sorted(cur), sorted(new)))
                break
        try:
            w.close()          # 把 recv 从阻塞里踢出来
        except Exception:                             # noqa: BLE001
            pass

    threading.Thread(target=controller, daemon=True).start()

    try:
        while reason["v"] is None:
            pkt = w.recv()
            if pkt is None:
                break
            payload = bytes(pkt.payload or b"")
            is_c2s = pkt.dst_port in ports
            if not payload:
                w.send(pkt)
                continue

            if not is_c2s:
                # S2C 也要做跨包重组：41635(2048B)/43706(4952B) 这种大响应必然跨包
                skey = (pkt.src_addr, pkt.src_port, pkt.dst_addr, pkt.dst_port)
                scarry = sess.carry_s2c.get(skey, b"")
                sbuf = scarry + payload
                frames, stail = split_frames(sbuf)
                sess.carry_s2c[skey] = stail if len(stail) <= 262144 else b""
                for (off, total, ver, cmd, chk) in frames:
                    body = sbuf[off + 17:off + total]
                    try:
                        if cmd == 41635 and bags:
                            d = bags.decode_other_pet_response(body)
                            if d.get("pets"):
                                sess.opp = d["pets"]
                                out("收到对手阵容: %d 只" % len(d["pets"]))
                        elif cmd == 43706 and bags:
                            d = bags.decode_backpack_response(body)
                            mine = []
                            for g in d.get("groups", []):
                                mine += g.get("pets", [])
                            if mine:
                                sess.mine = mine
                                out("收到我方背包: %d 只" % len(mine))
                        elif cmd == 45143 and len(body) == 16:
                            sess.rival_banned = [int.from_bytes(body[4 + i * 4:8 + i * 4], "big")
                                                 for i in range(3)]
                            out("对手禁掉我方: %s" % sess.rival_banned)
                        elif cmd == 45144:
                            out("BP 回包: %d 字节" % len(body))
                    except Exception as e:            # noqa: BLE001
                        out("解析 S2C %d 失败: %s" % (cmd, e))
                w.send(pkt)
                continue

            key = (pkt.src_addr, pkt.src_port, pkt.dst_addr, pkt.dst_port)
            # 重传保护：同一个 TCP 序号只处理一次，否则校验字链会和服务器错位
            seen = sess.seq_seen.setdefault(key, set())
            if pkt.tcp and pkt.tcp.seq_num in seen:
                w.send(pkt)
                continue
            if pkt.tcp:
                seen.add(pkt.tcp.seq_num)
                if len(seen) > 800:
                    seen.clear()
            carry = sess.carry.get(key, b"")
            buf = carry + payload
            frames, tail = split_frames(buf)
            sess.carry[key] = tail if len(tail) <= 65536 else b""
            if not frames:
                w.send(pkt)
                continue
            newbuf = bytearray(payload)
            base = len(carry)
            changed = False
            for (off, total, ver, cmd, chk) in frames:
                if cmd <= 1000:
                    continue
                body = buf[off + 17:off + total]
                state = sess.conn_state.get(key)
                if state is None:
                    sess.conn_state[key] = chk
                    continue
                start = off - base
                in_pkt = 0 <= start and start + total <= len(newbuf)
                expect = next_checksum(state, cmd, body)
                # ---- 安全验证模式：改一个无害命令的末字节，强制进入接管模式 ----
                if (DIVERGE_TEST and cmd == DIVERGE_TEST and in_pkt
                        and key not in sess.diverged and total - 17 >= 4):
                    newbody = bytearray(body)
                    newbody[-1] ^= 0x01
                    newbuf[start + 17:start + total] = bytes(newbody)
                    expect = next_checksum(state, cmd, bytes(newbody))
                    newbuf[start + 13:start + 17] = expect.to_bytes(4, "big")
                    changed = True
                    sess.diverged.add(key)
                    out(">>> 验证：改 cmd=%d 正文末字节 -> 校验字 %d，转入接管模式"
                        % (cmd, expect))
                if cmd == 45144 and total - 17 == 32:
                    v = [int.from_bytes(body[i * 4:i * 4 + 4], "big") for i in range(8)]
                    act, mt, rival, slots = v[0], v[1], v[2], v[3:8]
                    if act in actions and in_pkt:
                        pick, why = decide(sess, act)
                        if pick is None:
                            sess.skips += 1
                            out("BP action=%d 跳过改写: %s" % (act, why))
                        else:
                            same = (pick == slots)
                            out("BP action=%d: 原=%s 建议=%s (%s) %s"
                                % (act, slots, pick, why,
                                   "（本来就一致）" if same else
                                   ("→ 已改写" if live else "→ [dry-run 未改]")))
                            if live and not same:
                                newbody = (act.to_bytes(4, "big")
                                           + mt.to_bytes(4, "big")
                                           + rival.to_bytes(4, "big")
                                           + b"".join(int(x).to_bytes(4, "big") for x in pick))
                                newbuf[start + 17:start + total] = newbody
                                expect = next_checksum(state, cmd, newbody)
                                newbuf[start + 13:start + 17] = expect.to_bytes(4, "big")
                                changed = True
                                sess.rewrites += 1
                                # 关键：从此这条连接的校验字链由我们接管，
                                # 后续每一帧都必须替换成我们算的值，否则服务器看到跳变直接断
                                sess.diverged.add(key)
                                out("   -> 已改写并重算校验字: %d（该连接转入接管模式）" % expect)

                # ---- 分叉后：必须把后续每一帧的校验字同步成我们的值 ----
                if live and key in sess.diverged and in_pkt and expect != chk:
                    newbuf[start + 13:start + 17] = expect.to_bytes(4, "big")
                    changed = True
                    sess.fixed_checksums += 1
                elif live and key in sess.diverged and not in_pkt:
                    sess.unfixable += 1
                    out("⚠️ 分叉后有一帧跨包、无法替换校验字（cmd=%d），可能掉线" % cmd)

                sess.conn_state[key] = expect
            if changed:
                pkt.payload = bytes(newbuf)
            w.send(pkt)
    except (OSError, AttributeError) as e:
        out("内层循环结束: %s" % type(e).__name__)
    finally:
        try:
            w.close()
        except Exception:                             # noqa: BLE001
            pass
    return reason["v"] or "closed"


def main(argv=None) -> int:
    global LOG, DIVERGE_TEST
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", default=False)
    ap.add_argument("--live", action="store_true", help="真正改写（默认 dry-run）")
    ap.add_argument("--actions", default="1,2,3", help="要接管的 action，逗号分隔")
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--seconds", type=float, default=900.0)
    ap.add_argument("--log", default="")
    ap.add_argument("--diverge-test", type=int, default=0,
                    help="安全验证：改这条命令正文末尾 1 字节并同步后续校验字，用以确认不会掉线")
    args = ap.parse_args(argv)
    LOG = args.log
    DIVERGE_TEST = args.diverge_test
    live = args.live and not args.dry_run
    actions = {int(x) for x in args.actions.split(",") if x.strip()}

    mode = "LIVE 改写" if live else "dry-run(只记录)"
    out("模式: %s  接管 action: %s" % (mode, sorted(actions)))
    out("时长: %.0fs（端口会随客户端重连自动跟随）" % args.seconds)

    sess = Session()
    deadline = time.time() + args.seconds
    idle_logged = False
    while time.time() < deadline:
        ports = [args.port] if args.port else detect_game_ports()
        if not ports:
            if not idle_logged:
                out("当前没有游戏服连接，等待客户端进入游戏…")
                idle_logged = True
            time.sleep(3)
            continue
        idle_logged = False
        why = run_with_handle(ports, sess, deadline, live, actions)
        if why == "error":
            flush_log()
            return 3
        if why == "timeout":
            break
        time.sleep(1)

    out("")
    out("统计: 改写 %d 次, 跳过 %d 次, 同步校验字 %d 帧, 无法同步 %d 帧"
        % (sess.rewrites, sess.skips, sess.fixed_checksums, sess.unfixable))
    if live and sess.rewrites:
        out("注意：已改过包，客户端与服务器校验字链可能不同步，建议重连一次游戏")
    flush_log()
    return 0


if __name__ == "__main__":
    sys.exit(main())
