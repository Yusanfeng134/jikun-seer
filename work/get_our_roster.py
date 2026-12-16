# -*- coding: utf-8 -*-
"""拉取一个真实账号的出战宠物清单（含 species/skills），保存供 BP 离线评估。

用法：python get_our_roster.py <uid>
输出：E:\\seer研究室\\work\\our_roster_<uid>.json
"""
import json
import sys

sys.path.insert(0, r"C:\pktcap")
sys.path.insert(0, r"E:\seer研究室\work")

import tmf_client as C  # noqa: E402
from pets_from_init import parse_pet_segments  # noqa: E402

WORK = r"E:\seer研究室\work"


def main():
    uid = int(sys.argv[1]) if len(sys.argv) > 1 else 918384667
    cred = json.load(open("%s\\cred_%d_fresh.json" % (WORK, uid), encoding="utf-8"))
    res, err = C.refresh_token(str(uid), cred["refresh_token"], cred["duid"], "20210906002")
    if not res:
        print("refresh fail:", err)
        return 1
    if res.get("refresh_token"):
        cred["refresh_token"] = res["refresh_token"]
    json.dump(cred, open("%s\\cred_%d_fresh.json" % (WORK, uid), "w",
                         encoding="utf-8"), ensure_ascii=False, indent=1)
    tok = res["token"]
    gw = C.gateway_handshake(tok, uid=uid)
    cands = [(str(s[0]), int(s[1])) for s in (list(gw[1]) if gw and gw[1] else [])]
    last = None
    for ip, port in cands[:4]:
        try:
            sess, _e = C.game_login(tok, (ip, port), uid=uid, timeout=10.0)
        except Exception as e:  # noqa: BLE001
            last = e
            continue
        _end, pets = parse_pet_segments(sess.init_body)
        if len(pets) >= 5:
            out = []
            for p in pets:
                out.append({"id": p.get("id"), "catchTime": p.get("catchTime"),
                            "level": p.get("level"), "skills": p.get("skills") or [],
                            "skill_levels": p.get("skill_levels") or []})
            path = "%s\\our_roster_%d.json" % (WORK, uid)
            json.dump(out, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
            print("保存 %d 只宠物 → %s（%s:%d）" % (len(out), path, ip, port))
            for p in out[:5]:
                print("  id=%-5s catchTime=%08X skills=%s"
                      % (p["id"], p["catchTime"] or 0, len(p["skills"])))
            try:
                sess.sock.close()
            except OSError:
                pass
            return 0
        try:
            sess.sock.close()
        except OSError:
            pass
    print("拉取失败:", repr(last)[:120])
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
