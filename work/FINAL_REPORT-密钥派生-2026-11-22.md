# 赛尔号 Flash 协议 · 会话密钥派生破解与客户端打通（2026-11-22 最终报告）

> 本报告由 Lead 汇总：静态字节码证据（swf-static）+ 数据交叉验证（init-verify）+ 真实服务器 live 验证（Lead）。
> 结论级别：**密钥派生完全破解，且已在真实游戏服上 live 验证成功**。

---

## 0. 一句话结论

上一会话卡住的最后一环「从 init 数据派生 10 字符会话密钥」已彻底解决：

```
seed = S2C cmd=1001 响应 body 的最后 4 字节（大端 u32）
uid  = 同一 body 的前 4 字节（= 账号 uid）
key  = MD5( str( int32(seed) ^ int32(uid) ) )[0:10]     ← 10 个 ASCII 字符
```

并且由此解决了上一会话的两个阻塞点：
- 「密钥时机」：登录后 **<1 秒** 即算出密钥（无需等 18B 帧采样恢复）；
- 「C2S 帧被服务器拒绝」：根因是**协议模型错误**（不存在 2d31/2d3e 游戏层，全程 TMF）——修正后服务器逐帧 ACK。

**Live 验证结果（主号 919067599，2026-11-22 17:36~17:39）**：
- 登录 → 立即派生 key → 15s 内 49 个 S2C 帧全部用该 key 解码成功；
- 重放 8 个登录后命令帧 → 服务器**逐帧 ACK**（41301/41162/41921/2051/2052/46046/42399 等）；
- 重放至 45137（进巅峰）→ S2C 45137 `body=00000000` **成功**；
- 重放至 45139（开始匹配）→ S2C **45143** `body=000000016a1dadc36a2c50b300000000` **匹配成功通知**。
  （上一会话「45139 被密钥时机阻断」的问题已消失。）

---

## 1. 权威密钥派生算法

### 1.1 算法（最终版）

```python
import hashlib

def s32(v):
    v &= 0xFFFFFFFF
    return v - 0x100000000 if v >= 0x80000000 else v

def derive_session_key(init_body: bytes) -> bytes:
    """init_body = TMF S2C cmd=1001 响应 body（未加密前的 13 字节 TMF 头之后的部分）"""
    uid  = int.from_bytes(init_body[0:4], "big")      # = 919067599 (示例)
    seed = int.from_bytes(init_body[-4:], "big")      # 末尾 4 字节
    x    = s32(s32(seed) ^ s32(uid))                  # AS3 int 32 位异或
    return hashlib.md5(str(x).encode()).hexdigest()[:10].encode()   # 10 个 ASCII 字符
```

### 1.2 关键细节（为什么之前找不到）

1. `seed` **不是**固定偏移：`MainEntry.onLogin` 先调用 `MainManager.setup(param1.data, …)`，
   其中 `UserInfo.setForLoginInfo` 从**同一个 ByteArray** 顺序读取一大段用户信息（长度随账号数据变化），
   读完后 `param1.data` 的位置停在 `len(body)-4`；紧接着 `readUnsignedInt()` 读到的就是这最后 4 字节。
   → 所以 seed 永远 = **init body 的最后 4 字节**。
2. `MD5` 的输入是 **AS3 int 的十进制字符串**（`param1 + ""`，负数带 `-`），不是 hex、不是原始字节。
3. 密钥是 **MD5 前 10 个字符**（数组 10 项 × `"*"+char+"*"`，`SocketConnection.key` getter 逐项去 `*` 拼接 → 10 字符）。
4. 密钥在收到 S2C 1001 后立即生效；此后该连接上所有 TMF 帧（含游戏阶段帧）都用它。

### 1.3 字节码证据（不可辩驳）

`MainEntry.onLogin`（RobotAppDLL_dec.swf ABC，见 `work/swf_static/scan_out/onLogin_pcode.txt`）：

```
1516: getlex MainManager ; getlocal1 ; getproperty "data" ; … ; callpropvoid "setup", 3   ← 先解析用户信息（消耗 body）
1522: getlocal1 ; getproperty "data" ; getlex flash.utils.ByteArray ; astypelate ; coerce ByteArray
1528: getlocal3 ; callproperty "readUnsignedInt", 0 ; convert_i ; setlocal 4              ← 读接下来的 4 字节 = seed
1532: findpropstrict initKey ; getlocal 4 ; callpropvoid initKey, 1
```

`MainEntry.initKey`（`work/swf_static/scan_out/initKey_pcode.txt`）：

```
1772: getlocal1 ; getlex MainManager.actorInfo.userID ; bitxor ; setlocal1      ← param1 ^= userID（int32）
1778: getlex com.adobe.crypto.MD5 ; getlocal1 ; pushstring "" ; add ; callproperty "hash" 1
1794: pushbyte 0 ; setlocal 7
1796: jump ofs00b5
ofs0097: getlocal6 ; getlocal7 ; pushstring "*" ; getlocal4 ; getlocal7 ; callproperty charAt 1 ; add ; pushstring "*" ; add ; setproperty …
         inclocal_i 7
ofs00b5: getlocal7 ; pushbyte 10 ; iflt ofs0097                                 ← 循环 10 次
1814: findpropstrict getDefinitionByName ; … getproperty "setEncryptKeyStringArr" ; call 1
```

即：`key = MD5(str(int32(seed) ^ int32(userID)))[0:10]`，与实测完全一致。

### 1.4 模块拓扑 / 两段密钥 / 1016 澄清（swf-static 字节码级补充）

1. **模块拓扑**：
   - 6.48MB `RobotAppDLL_dec.swf`（=`swf_26036_267b5020.swf`）只含 app 层（`com.robot.app.*`），**没有 socket/加密类**；
   - 游戏 socket = `com.robot.core.net.SocketEncryptImplNew`，在 **35MB `RobotCoreDLL_dec.swf`（即 core_swf.swf）**；
   - `MessageEncrypt` / `com.fcc.MEncrypt / MDecrypt / MSerial` / `TMF` / `HeadInfo` / `com.adobe.crypto.MD5` 全在 **`TaomeeLibraryDLL_dec.swf`**；MD5 是标准 as3corelib（初值 0x67452301…），实测 `MD5("1221494715")` 与 Python hashlib 完全一致。
   - `MEncrypt` 取 key 的方式：`CModule.mallocString(SocketConnection.key)` → ASCII/UTF-8 C 串，`klen = strlen(key)`（派生后 = 10）。
2. **两段密钥模型（实测）**：
   - 阶段 1（S2C 1001 响应之前）：默认 key `!crAckmE4nOthIng:-)`（19 字节）——C2S 1001 请求、S2C 8002×4 / 3452×6 / 1001 响应用它解；
   - 阶段 2（收到 S2C 1001 之后）：派生 key（10 字符），此后该连接**所有** C2S/S2C 帧都用它。
   - ver 字节：**0x31 = C2S，0x3E = S2C**（0x3e 不会出现在 C2S 方向）。
3. **帧合法性判定**（修正解码率统计口径）：不必要求 `ver==0x3e`（S2C 的该字节还可能是 0x01/0x13/0x16/0x19/0x00）；
   用 `uid == 1001 响应的 uid && 0 < cmd < 2^20` 判合法更准。按此口径：162953 会话 S2C 248/248、C2S 158/158；另一会话 1002/1002 帧全部通过。
4. **1016 GET_SESSION_KEY 与本密钥无关**：全工程唯一调用点 `com.robot.app.systems.VipSession.getSession()` → `sendByQueue(1016,[2])`，拿到 32 字符 H5 session 后放到 `MainManager.sessionKey`，只用于拼接 `http://seerh5.61.com/?sid=<uid hex><key>`（SessionManager / Email65 跳转）。
5. **setEncryptKeyStringArr 调用者穷举**：全项目仅 MainEntry 两处 —— `initKey()` 反射设置、`onSocketClose()` 置 null 回落默认 key；没有第二处密钥设置。
6. 命令名修正：`41162 = BATTERY_DORMANT_SWITCH`（不是 init 帧）；`42023 = BATCH_GET_BITSET`；`40001 = USER_SYSTEM_INFO`；上表「init 序列」实为登录后的一串真实命令帧（41301/41162/41921/2051/2052/46046/42399…）。

> 来源：`work/swf_static/REPORT.md`（含 23 个源码/pcode 文件、字符串扫描矩阵、复现脚本 `tools/verify_twokey_classic.py`）。

### 1.5 数据交叉验证（init-verify，33 会话 / 18,271 帧）

对每个真实抓包连接：S2C 1001 body → 派生 key → 用该 key 解密该连接后续全部帧（合法性按 `uid==1001响应uid && 0<cmd<2^20` 判定，不硬卡 ver 字节）：

| 抓包 | 服务器 | init_body | seed | 派生 key | 解码（ok/bad） |
|---|---|---|---|---|---|
| sniff_20261122_162953 | 101.35.207.167:1233 | 7182 | 0x7E095C74 | `5aefff0dcb` | S2C 248/0，C2S 158/0 |
| sniff_20261122_162953 | 101.43.19.60:1240 | 6846 | 0x72560C21 | `7e768a6ecf` | S2C 695/0，C2S 307/0 |
| sniff_20261122_141511 | 101.35.207.167:1284 | 6440 | 0x5CAC9C01 | `daadc8b6d8` | S2C 342/0，C2S 331/0 |
| 旧客户端 4442B body 会话 | — | 4442 | — | `cba9b12932` | 通过 |
| **合计** | **33 个登录会话 / 17 个抓包文件 / 2 个账号（2 种 uid）/ 5 种 body 长度** | — | — | — | **18,271 帧；31/33 会话 100% 干净**（另 2 个旧会话仅 5 个异常段，是抓包边缘截断，非密钥问题）|

**位置模拟器**（按 `UserInfo.setForLoginInfo` 完整复刻，含 PetInfo/PetEffectInfo/PetResistanceInfo/TeamInfo/TeamPKInfo）：
**33/33 会话满足「解析终点 == len(body)-4」**，直接证明 seed 就是 body 最后 4 字节。

> 复现：`work/init_verify/verify.py`（输入 sniff 文件或目录，输出每连接 body/uid/seed/key/位置模拟/解码统计）、`work/verify_seed_tail.py`。
> 报告：`work/init_verify/REPORT.md`、`work/swf_static/REPORT.md`、`work/bin_rev/REPORT.md`。

### 1.6 历史脚本 crypto10.py 的 bug（重要更正）

上一会话的 `C:\pktcap\semantics\crypto10.py`（及 v14 系列）中 MDecrypt 的 key 循环写成了 `key[i % klen]`，
而 TaomeeLibraryDLL 里 C 编译的 MDecrypt 实际是「索引 0..klen-1 之后、**连续两次 key[0]**」的口径（等效周期 klen+1）。
后果：当明文长度 > klen 后，第 klen 字节起的明文字节全部错误（但头部 ver/cmd/uid 仍对，所以一直没被发现）。

**这一个 bug 解释了全部历史异常**：
1. 所谓「2d31/2d3e 游戏层」不存在 —— 是错误明文字节被当成新协议魔数；
2. v14 「11 字节密钥」= `b'5' + 真实10字符密钥`（`0x35` 是模型伪影）；
3. 「游戏层密钥总以 5 开头」= 伪密钥假象；
4. 「密钥长度 11」「逐长度实测 off」等结论作废。

→ **统一使用 `C:\pktcap\flash_crypto.py` 的 `m_encrypt/m_decrypt`（本次所有验证与 live 客户端均用它）。**

---

## 2. 协议模型的重大更正（推翻上一会话的错误结论）

| 上一会话结论 | 本次更正 |
|---|---|
| 存在独立「游戏层」，明文头 `2d31`(C2S)/`2d3e`(S2C) 魔数 + 2B 0000 + … | **不存在**；那是错误密钥模型解出的假象 |
| 游戏层密钥 11 字节，首字节恒 0x35，块旋转 off 需逐长度实测 | 真实：**10 字符** MD5 密钥；**全程标准 TMF**，off 公式由 key 直接算出 |
| v14 恢复的 11 字节「密钥」 | = `b'5' + 真实10字符密钥`（`0x35` 是模型伪影）|
| C2S 帧被服务器 13ms FIN，原因未知 | 根因 = 帧格式/密钥/序列号全错；改用正确 TMF 后**服务器逐帧 ACK** |

### 2.1 正确的 TMF 帧格式（登录 + 游戏全程一致）

```
线上帧 = [4B BE 总长][密文]
明文   = [1B ver: 0x31=C2S / 0x3E=S2C][4B BE cmd][4B BE uid][4B BE serial][body]
密文   = MEncrypt(明文, key)            # 密文长 = 明文长 + 1
总长   = 4 + 密文长
解密   = MDecrypt(密文, key)            # off = (key[(m-1)%klen]*13)%m；逐字节 XOR key[i%klen]
```

- 登录 1001 帧：uid=账号uid，key=默认 `!crAckmE4nOthIng:-)`，serial=0 起算。
- 收到 S2C 1001 后：用其 `result` 字段作为 serial 初值，并切换到派生密钥。
- 之后所有 C2S 帧 serial 滚动链：
  `new = prev + xor(body) + int(prev/‑3) + (len(body)+17)%17 + cmd%23 + 120`（int32）。
- 游戏阶段帧的 uid 字段 = 账号 uid（示例 919067599 = 0x36C7DBCF），不再有 2d31 等前缀。
- 命令表（雷小伊 2914 条）可佐证：1001="login in", 1011="get session", 1016="get session key",
  2051="get sim userinfo", 2052="get more userinfo", 2404="ready to fight", 2405="use skill",
  2407="change pet", 45137=进巅峰, 45139=开始匹配, 45144=BP …

> 1016 GET_SESSION_KEY 与本会话密钥**无关**（derive 完全由 1001 body 决定，已 live 验证）。

---

## 3. 真实服务器 Live 验证（决定性证据）

账号：主号 919067599（0x36C7DBCF）。工具：`work/tmf_client.py`（本次新写，纯 TMF 实现）。
每次跑都 HTTP refresh token（一次性 token，服务器列表从 1863 网关实时获取）。

### 3.1 只读登录 + 密钥派生（不发送任何 C2S）

```
17:36:06 token 刷新 → 网关 124.220.171.66:1863
17:36:06 ✅ login ok 101.35.207.167:1266  init_body=7182 uid=919067599 key=b'f257f90df6' init_ck=0x34
17:36:21 session end: s2c=49  cmds={2001:23, 2604:17, 2002:4, 3404:2, 8015:1, 9019:1, 41928:1}
         （49/49 帧用派生 key 解码成功，中文昵称等字段完整可读）
```

### 3.2 重放登录后命令序列（前 8 帧）—— 服务器逐帧 ACK

```
17:36:39 ✅ login ok 101.43.19.60:1240 key=b'fd58f64e12'
17:36:40 -> C2S 41301×2, 41162, 41921, 2051, 2052, 46046, 42399
17:36:40 <- S2C 41301×2 / 41162 / 41921(1816B) / 2051 / 2052 / 46046 / 42399 / 8015 …
连接保持 20s 无断开。
```

### 3.3 进巅峰 45137

```
17:38:24 -> C2S #13 cmd=45137 body=0000000100000001
17:38:24 <- S2C cmd=45137 body=00000000        ← 进巅峰成功
```

### 3.4 开始匹配 45139 → 匹配成功

```
17:39:14 -> C2S #14 cmd=45139 body=000000010000000100000000
17:39:14 <- S2C cmd=45143 body=000000016a1dadc36a2c50b300000000   ← 匹配成功通知
```
上一会话「匹配 45139 被密钥时机阻断」的问题**彻底解决**（密钥即时派生 + 正确 TMF 帧）。

> ⚠ 透明说明：17:39 的匹配测试中，服务器在 1 秒内返回匹配成功（对手 uid 6a1dadc3 等）；
> 因本次客户端未实现 BP/战斗交互，30 秒后主动断开，主号该局可能计为弃权/判负。
> 这验证的是协议通道，不代表最终对战体验；后续实现 BP/出招即可正常打完。

> 日志：`work/runtime_logs/tmf_20261122_173605.log`（只读）、`tmf_20261122_173638.log`（8帧）、
> `tmf_20261122_173817.log`（45137）、`tmf_20261122_173907.log`（45139→45143）。

---

## 4. 交付物清单（全部在 E:\seer研究室\work\）

### 4.1 代码
| 文件 | 说明 |
|---|---|
| `tmf_client.py` | **修正版协议客户端**：token 刷新→网关→1001 登录→密钥派生→S2C 解码→C2S 重放（含 serial 链） |
| `verify_seed_tail.py` | 离线复现脚本：抓包→派生 key→解码率统计 |
| `extract_replay.py` | 从真实抓包自动提取 C2S 重放模板（含相对时序） |
| `probe_login.py` | 单服务器登录探针（打印所有 S2C TMF 帧） |
| `try_refresh.py` / `cred_fresh.json` | token 刷新工具与当前可用凭证（refresh_token 7b6ba78b…） |
| `replay_template.json` | **真实 3v3 完整对局 C2S 模板（307 帧，含时间线）**：init → 进巅峰 → 匹配 → BP → 2404 开战 → 2405 技能 → 2407 换宠 → 多回合 |

### 4.2 证据与报告
| 文件 | 说明 |
|---|---|
| `work/swf_static/scan_out/initKey_pcode.txt` | initKey 的 ABC 字节码（MD5/循环10/反射调用） |
| `work/swf_static/scan_out/onLogin_pcode.txt` | onLogin 字节码（setup 之后 readUnsignedInt） |
| `work/swf_static/REPORT.md` | 静态分析链路报告 |
| `work/init_verify/REPORT.md` + `verify.py` | 数据侧交叉验证报告 |
| `work/bin_rev/REPORT.md` | 第三方客户端旁证（TMF 1001 模板/默认密钥/命令表） |
| `work/initKey_pcode` 相关原始文件 | `E:\seer研究室\客户端协议分析-2026-11-15\capture\flash\` 下的已解密 SWF |

### 4.3 关键数据
- S2C 1001 body 大小随账号变化（本例 7182 / 6846 / 6440），seed 始终为末尾 4 字节。
- 命令名表：`work/bin_rev/artifacts/leixiaoyi_cmd_table.json`（2914 条 TMF 命令名）。

---

## 5. 复现步骤

```bat
:: 1) 刷新 token（refresh_token 见 work/cred_fresh.json；若失效需重新登录获取）
C:\py312\python.exe -X utf8 E:\seer研究室\work\try_refresh.py

:: 2) 只读验证（推荐先跑这个，不发送任何 C2S）
C:\py312\python.exe -X utf8 E:\seer研究室\work\tmf_client.py --read-only --seconds 15

:: 3) 重放登录后命令帧（前 8 帧；HTTP 一次性 token 注意：每换服务器要重新刷新）
C:\py312\python.exe -X utf8 E:\seer研究室\work\tmf_client.py --replay --max-frames 8 --seconds 20

:: 4) 进巅峰 + 匹配（自行评估账号风险）
C:\py312\python.exe -X utf8 E:\seer研究室\work\tmf_client.py --replay --max-frames 14 --seconds 30
```

离线验证（无需联网）：
```bat
C:\py312\python.exe -X utf8 E:\seer研究室\work\verify_seed_tail.py
```

---

## 6. 剩余工作（下一会话可直接继续）

1. **BP + 战斗实时交互**（最后一块）：
   - 45144（BP 三轮：服务端提示后发送，payload = [stage][mode][token][槽位…]）；
   - 2404 ready、2405 use_skill、2407 change_pet；需按 S2C 事件驱动（不能纯盲重放）；
   - `replay_template.json` 里已有整套真实 3v3 对局 C2S 时序可作对照。
2. **6v6 模式**：45137 body 第二字段/45139 的 mode 需要改为 6v6（模板为 3v3：`00000001 00000001`），
   并确认当前 6v6 是否开放；双账号互配方案（mutual6v6）可复用。
3. **登录后命令序列精简**：当前直接重放真实命令帧（含账户宠物/物品 ID），可进一步最小化到必需帧。
4. **稳定性**：断线重连（41983 RELOGIN_IN）、心跳（41080/2707 等，模板里每 0.7s 有 46046）。

---

## 7. 备忘：给下一会话的「不要踩的坑」

- 不要再使用 `2d31/2d3e`、11 字节密钥、逐长度 off 实测模型（均基于错误密钥）。
- 旧 `key_recovery_v14_fix.py` 的结果 = `b'5' + 真实密钥`，只能当近似参考。
- 1001 的 init body **不要**假设固定长度；seed 取 `body[-4:]`。
- token 一次性：每次登录尝试前先 refresh。refresh 后会返回新的 refresh_token（本次链路里返回值与旧值相同）。
- 匹配成功后服务器会等待 BP；不要像本次测试那样直接断开（会判弃权）。

---

## 8. 追加进展（第 2 轮，2026-11-22 17:45~18:00）：巅峰对战全流程还原 + 对战机器人

密钥链路早已打通，本轮把「匹配之后」的对战流程也还原到帧级，详见
[BATTLE_PROTOCOL-2026-11-22.md](BATTLE_PROTOCOL-2026-11-22.md)：

- **匹配**：C2S 45137 进巅峰 → 45139 匹配；对手 uid 来源：S2C 45139 body、S2C 45141 body[4:8]、或 S2C 46046 多值查询响应 u32@24；
- **查对手**：C2S 41635[对手uid] → S2C 41635 2048B 用户信息（含对手 6 只宠物 catchTime，已按结构解析）；
- **BP**（45144，32B=8×u32）：[stage][mode][对手uid][id…]，stage1 禁对手 mode+1 只，stage2 选首发 1 只，stage3 选 2 只；S2C 45143 = 对手已禁我方 2/3 只；
- **开战/回合**：2401 → 2404 → 2504 → 2405 出招 → 2505 回合结算 →（宠物倒下）2407 换宠 → 2506 结束；
- **机器人**：work/battle_bot.py（事件驱动，含对手宠物解析、BP 生成、出招/换宠）；
- **live 验证（主号，4 次）**：
  - #1 17:53 匹配成功，未查 41635 → BP 无禁宠，未开战；
  - #2 17:57 **完整走通**：得对手 uid=00292E19 → 查 41635 解析 6 只对手 100 级宠 → 收到 45143 → 用真实对手宠做禁宠 BP → **3×45144 ACK** → 2401 → 2404 ready 握手（未等到 2504 开战，66s 后 2506）；
  - #3 18:00 加发 40001/1022 触发断线，已回退为可选参数（--full-init）；
  - #4 18:03 从 46046 匹配信息拿到对手 uid=0623C9E1 → 41635 取到其 6 只宠 → 按其宠物发 stage1 禁宠，但**始终未收到 45143**；约 2 分钟后只收到 2404（对手 ready，当时阶段判断漏回），4s 后 2506。
  - **修正后的判断**：45143 很可能是「对手完成 BP / 服务器确认双方 BP」后才下发；只在收到 45143 后发 BP 才稳妥，且收到 2404 必须回。

剩余：开战帧 2504 未下发（怀疑 init 序列不完整 / 对手侧状态 / 2404 时机），
下一轮用 init_full_templates.json 的完整 init 序列（真实客户端 38 帧）尝试即可。

---

## 9. 第 4 轮补记（18:17~18:28）：找到开战前缺失的「进场加载握手」

对比真实完整对局抓包发现：S2C 2401/2502/2503（对战邀请+配置）之后、S2C 2504 开战之前，客户端必须发送：
9414×2 → 40002[对手uid] → 43706 → 2051[对手uid] → 2441(加载进度 0x0a→0x3d→0x64) → 2404，
服务器再推 S2C 2441（双方加载进度），完成后再下发 2394+2504 开战。
此前机器人在 BP 后只发 2404、从未发 9414/2441 → 服务器一直停在等待加载，最后超时 2506。**这就是 2504 迟迟不来的根因**，已实装进 attle_bot.py:battle_load()。
当前：全链路（登录→密钥→进巅峰→匹配→BP→加载→开战→出招→回合结算）帧序已完整还原并代码就绪；18:19 后实测匹配队列为空（mode1/mode2 均 140s 无对手），18:08~18:18 匹配到的对手均挂机不准备。只差一个会正常准备的对手即可完成 live 对战验证。

---

## 10. 当前状态（第 5 轮结束）

- ✅ 密钥派生：完全破解（AS3 字节码 + 33 会话/18,271 帧交叉验证 + live 验证）
- ✅ 协议全链路帧序：登录→密钥→进巅峰 45137→匹配 45139→BP 45144→进场加载（9414/2441）→开战 2504→出招 2405→回合 2505→结束 2506，全部从真实抓包还原
- ✅ 机器人 attle_bot.py 全链路实现，	est_load_offline.py 离线自检通过（帧序与真实抓包一致）
- ✅ live 已验证：进巅峰、匹配成功、真实对手 BP（3×ACK）、2501 邀请、2404 ready 握手
- ⏳ 唯一未完成：live 验证「出招 2405」——需要服务器实际下发 2504 开战帧，而 18:19 之后匹配队列连续为空；18:08~18:18 匹配到的对手全部挂机不准备
- 🔑 解锁条件：用雷小伊/官方客户端登录小号（916411792）一次以刷新 token（现有两条 refresh_token 均 20011 失效），或提供新 token；随后即可双账号互配完成完整对局
