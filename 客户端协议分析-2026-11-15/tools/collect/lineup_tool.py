"""一键换精灵：读取背包 → 计算交换 → 发 41467 调整出战队。

用法：
    python lineup_tool.py --list                     # 列出当前背包/仓库
    python lineup_tool.py --want 帝录天锋,冰魄·柯尔德,...   # 设为目标阵容
    python lineup_tool.py --want ... --apply          # 真正发送交换
"""

from __future__ import annotations

import argparse
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__)) if False else None
import os

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(_HERE))
sys.path.insert(0, _HERE)

from names import get_names                      # noqa: E402
from seer_client import SeerClient, load_cfg     # noqa: E402
from seerproto import bags                       # noqa: E402

C_QUERY_BAG = 43706
C_SWAP = 41467


class LineupTool:
    def __init__(self, log=print):
        self.log = log
        self.client = None
        self.bag1 = []       # 出战：[(catchTime, petId, slot)]
        self.pet_detail = {}  # catchTime -> {name, level, hp, skills}
        self.bag2 = []       # 仓库

    # ---------------------------------------------------------------- 连接
    def connect(self):
        self.client = SeerClient(load_cfg(), log=self.log)
        ok, err = self.client.login()
        if not ok:
            return False, err
        time.sleep(1.5)
        # 读包直到稳定
        last = time.time()
        t0 = time.time()
        while time.time() - t0 < 15:
            try:
                items = self.client.poll(0.2)
            except Exception:                        # noqa: BLE001
                break
            if items:
                last = time.time()
                for cmd, body, _chk in items:
                    if cmd == C_QUERY_BAG:
                        self._parse_bag(body)
            if time.time() - last > 1.5:
                break
        # 主动查询背包
        try:
            self.client.send(C_QUERY_BAG)
            t1 = time.time()
            while time.time() - t1 < 10:
                for cmd, body, _c in self.client.poll(0.3):
                    if cmd == C_QUERY_BAG:
                        self._parse_bag(body)
                        return True, None
        except Exception as e:                       # noqa: BLE001
            return False, str(e)
        return True, None

    # ---------------------------------------------------------------- 解析
    def _parse_bag(self, body):
        try:
            info = bags.decode_backpack_response(body)
        except Exception as e:                       # noqa: BLE001
            self.log("背包解码失败: %s" % e)
            return
        nm = get_names()
        self.bag1, self.bag2 = [], []
        for g in (info.get("groups") or []):
            which = (g.get("which") or "").lower()
            target = self.bag1 if "bag1" in which else self.bag2
            for i, p in enumerate(g.get("pets") or []):
                ct, pid = p.get("catchTime"), p.get("id")
                if ct and pid:
                    target.append((int(ct), int(pid), i, nm.pet(pid)))
                    self.pet_detail[int(ct)] = {
                        "pid": int(pid),
                        "name": nm.pet(pid),
                        "level": p.get("level") or 0,
                        "hp": p.get("maxHp") or p.get("hp") or 0,
                        "skills": len([x for x in (p.get("skillSlots") or [])
                                       if x.get("skillId")]),
                    }
        self.log("背包解析：出战 %d 只 / 仓库 %d 只" % (len(self.bag1), len(self.bag2)))
        for ct, pid, slot, name in self.bag1:
            self.log("  出战[%d] %s (catchTime=%d)" % (slot + 1, name, ct))

    # ---------------------------------------------------------------- 计划
    def plan(self, want_names):
        """计算交换序列：返回 [(bag1_ct, bag2_ct, 说明)]"""
        nm = get_names()
        want_ids = []
        for n in want_names:
            pid = None
            for k, v in nm.pets.items():
                if v == n:
                    pid = k
                    break
            if pid:
                want_ids.append(pid)
            else:
                self.log("  警告：找不到精灵名 %s" % n)
        want_ids = want_ids[:6]
        cur_ids = [pid for _ct, pid, _s, _n in self.bag1]
        swaps = []
        # 逐位置比对：位置 i 想要的精灵不在当前位置，就去仓库找一个或和后面位置交换
        for i in range(min(6, len(want_ids))):
            want = want_ids[i]
            if i < len(cur_ids) and cur_ids[i] == want:
                continue
            # 仓库里有没有
            have = [x for x in self.bag2 if x[1] == want]
            if have:
                swaps.append((self.bag1[i][0], have[0][0],
                              "仓库→出战[%d]：%s" % (i + 1, nm.pet(want))))
                continue
            # 出战里有但位置不对：交换位置
            for j, pid in enumerate(cur_ids):
                if pid == want and j != i:
                    swaps.append((self.bag1[i][0], self.bag1[j][0],
                                  "交换位置 %d <-> %d：%s" % (i + 1, j + 1, nm.pet(want))))
                    cur_ids[i], cur_ids[j] = cur_ids[j], cur_ids[i]
                    break
        return swaps

    # ---------------------------------------------------------------- 执行
    def apply(self, swaps):
        for a, b, desc in swaps:
            body = ((1).to_bytes(4, "big") + int(a).to_bytes(4, "big")
                    + int(b).to_bytes(4, "big"))
            try:
                self.client.send(C_SWAP, body)
                self.log("  → 交换：%s" % desc)
                time.sleep(0.35)
            except Exception as e:                   # noqa: BLE001
                self.log("  交换失败(%s): %s" % (desc, e))
                return False
        return True

    def close(self):
        try:
            if self.client:
                self.client.close()
        except Exception:                            # noqa: BLE001
            pass


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--want", default="")
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args(argv)

    t = LineupTool(log=print)
    ok, err = t.connect()
    print("连接:", ok, err)
    if not ok:
        return 1
    try:
        if args.list or not args.want:
            for ct, pid, slot, name in t.bag1:
                print("  出战[%d] %s ct=%d" % (slot + 1, name, ct))
            for ct, pid, slot, name in t.bag2[:20]:
                print("  仓库[%d] %s ct=%d" % (slot + 1, name, ct))
            return 0
        want = [x.strip() for x in args.want.replace("，", ",").split(",") if x.strip()]
        swaps = t.plan(want)
        if not swaps:
            print("无需交换（目标阵容已是当前阵容）")
            return 0
        print("计划交换 %d 次：" % len(swaps))
        for a, b, d in swaps:
            print("   %s" % d)
        if not args.apply:
            print("（预览模式，加 --apply 才会真正发送）")
            return 0
        ok = t.apply(swaps)
        print("执行结果:", "成功" if ok else "部分失败")
        time.sleep(1.0)
        t.client.send(C_QUERY_BAG)
        time.sleep(1.5)
        for cmd, body, _c in t.client.poll(1.0):
            if cmd == C_QUERY_BAG:
                t._parse_bag(body)
        return 0
    finally:
        t.close()


if __name__ == "__main__":
    sys.exit(main())
