"""从抓包中提取官方客户端的最新登录 token（免 refresh_token 冲突）。

用法：
    python seed_token_from_capture.py            # 扫描 C:\\pktail\\out 与 old_segs
    python seed_token_from_capture.py --dir D:\cap
"""

import argparse
import glob
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

from parse_pcapng import (LINKTYPE_ETHERNET, local_ips, parse_epb,  # noqa: E402
                          parse_interfaces, parse_tcp)
from relay_checksum import split_frames                             # noqa: E402


def find_login_frames(dirs):
    myips = set(local_ips())
    seen = set()
    best = None
    for d in dirs:
        for f in sorted(glob.glob(os.path.join(d, "seg_*.pcapng"))):
            try:
                data = open(f, "rb").read()
                ifaces = parse_interfaces(data)
            except Exception:                        # noqa: BLE001
                continue
            for ts, iface, pkt in parse_epb(data, ifaces):
                got = parse_tcp(pkt, ifaces.get(iface, LINKTYPE_ETHERNET))
                if not got:
                    continue
                src, sport, dst, dport, seq, payload = got
                if not payload or src not in myips:
                    continue
                m = (str(dst), dport, seq, len(payload))
                if m in seen:
                    continue
                seen.add(m)
                for (off, total, _v, cmd, _c) in split_frames(payload)[0]:
                    if cmd != 1001 or total <= 400:
                        continue
                    if best is None or ts > best[0]:
                        best = (ts, bytes(payload[off:off + total]))
    return best


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default="")
    a = ap.parse_args()
    dirs = [a.dir] if a.dir else [r"C:\pkttail\out", r"C:\pkttail\old_segs"]
    best = find_login_frames(dirs)
    if not best:
        print("未找到登录帧（1001）")
        return 1
    ts, fr = best
    token = fr[17:33].hex()
    uid = int.from_bytes(fr[9:13], "big")
    print("找到登录帧: uid=%d token=%s" % (uid, token))

    import seer_client
    cfg = seer_client.load_cfg()
    if not cfg:
        cfg = {"duid": "tsm4pPVjY6KnJ7d2AAPMXE43OTQnN5kk", "appid": "20210906002"}
    cfg["uid"] = str(uid)
    cfg["token"] = token
    cfg["token_ts"] = int(time.time())
    seer_client.save_cfg(cfg)
    print("已保存 token（有效期约 2 小时）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
