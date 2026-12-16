# seerproto — 赛尔号客户端协议参考实现

把 [客户端背包与战斗接口分析报告](../../客户端背包与战斗接口分析报告.md) 的静态结论代码化。
**只做编解码，不含任何发包/联网逻辑。**

## 现状

| 模块 | 内容 | 验证状态 |
|---|---|---|
| `header.py` | 17 字节头、**两套**滚动校验字（游戏服/登录网关）、S2C result 语义 | 往返 + 公式自测通过；**未与真实包对照** |
| `framing.py` | 流式帧重组（BE32 长度，`[17, 8388608]`） | 9 条语料模板回归通过 |
| `commands.py` | 385 条 `CommandID` 常量 | 自动生成，带来源 SHA-256 |
| `bags.py` | PetInfo(**342+24n**，完整)、OtherPeoplePetInfo(**170 定长**)、PetStoragePetInfo(28+24n / 16)、PetEffectInfo(24B)、PetListInfo、PetTakeOutInfo、巅峰 BP 精灵快照 | 自造报文逐字段往返通过（含 complete 自检） |
| `peak.py` | 45144 PEAK_BP 8×BE32、45141/45143/45140/42282-84 回包、**专家模式 BP（41479 + 41478/41480，含 op_type 表）** | 往返自测通过；**未用真实包验证** |
| `kvalue.py` | KTool 多值查询（46046 / 41206 / 46057 / 42023 / 40002）+ BP 状态 ID 表 | 往返自测通过 |
| `battle.py` | **2505 `AttackValue`(53 项) / `UseSkillInfo`(2~4 段) / 2506 `FightOverInfo`(57B) / 2407 `ChangePetInfo` / 2406 `UsePetItemInfo`** | 自造报文往返全部逐字段通过 |
| `cli.py` | hex/bin 抓包切帧打印 | 已跑通 |

⚠️ **所有结论都是静态反编译来的**。P1 抓到真实包后必须做一次全量对照（把 `--peek` 解码结果和游戏内实际状态比对）。

## 快速开始

```powershell
$env:PYTHONPATH='E:\seer研究室\客户端协议分析-2026-11-15\tools'
$py='C:\pvp-train\venv\Scripts\python.exe'

# 回归测试（不需要游戏、不需要抓包）
& $py tools\seerproto\tests\test_templates.py

# 解析抓包（十六进制文本）
& $py -m seerproto.cli capture.hex --hex --peek

# 解析 P1 中继落盘的二进制流
& $py -m seerproto.cli capture.bin --peek

# 解析中继的带标签格式 [u64 ts][方向 'C'/'S'][帧]
& $py -m seerproto.cli capture.bin --tagged --peek
```

## 代码里怎么用

```python
from seerproto import framing, header as H, commands, bags, peak

# 1) 切帧
dec = framing.FrameDecoder()
dec.feed(tcp_chunk)
while (f := dec.next_frame()) is not None:
    print(f.header.cmd, commands.name_of(f.header.cmd), f.header.body_len)

# 2) 背包响应
if f.header.cmd == 43706:
    data = bags.decode_backpack_response(f.body)
    # data["groups"][0] = 第一背包, [1] = 第二背包；每只含 id/name/level/hp/maxHp...

# 3) 仓库响应（新协议 45873）
if f.header.cmd == 45873:
    page = bags.decode_storage_response(f.body, is_new=True)
    # page["items"][i]["catchTime"]  <- 精灵实例ID，换人/换位都用它

# 4) 构造请求（仅离线对照用；真发包还需要登录态 + 校验字状态）
body = peak.encode_peak_bp_pick(match_type=2, rival_user_id=1780028901,
                                pets=[111, 222, 333, 444, 555])
state = H.ChecksumState()          # 必须从登录握手的 result 初始化
pkt = H.build_packet(45144, user_id=0x376CB0E7, body=body, state=state)
```

## 关键约定（照抄客户端，别自己发明）

1. **全部大端**。`ByteConverter` 的 `littleEndian` 参数含义是反的，别被名字骗。
2. **正文里 `short`/`byte` 也占 4 字节**（`SerializeUtils.SerializeBinary` 一律 `WriteUnsignedInt`）。
   但**读取侧**结构体是手写的，`ReadUnsignedShort()` 确实只读 2 字节 —— 编解码不对称，以各结构体的 `SetData` 为准。
3. **第 5 字段双关**：C2S 是滚动校验字，S2C 是 result（`>1000` 才算错误，不是 `!=0`）。
4. **校验字有状态**，跨包递推；`cmdID<=1000` 写 0 且不推进；`1001/41463/42387` 的响应会重置它。
5. **`catchTime` 才是精灵实例ID**，`id` 是精灵目录ID；换人/换位/放生全用 catchTime。
6. **巅峰 BP 有两套协议**：3V3/6V6 用 `45144`（8×BE32）；**专家模式（battle_mode=107）用 `41479` + 41478/41480**，
   `op_type` 必须取自服务端下发的 `optype_type`（1=BAN自身 / 2=PICK出战 / 3=BAN对方 / 4=PICK首发）。
7. **BP 的对手阵容快照只有 `id + catchTime`**（`PeakJihadBanPickData`），要完整属性必须另调 41635。

## 已知缺口（对齐报告 §10）

- ~~`PetInfo` 只覆盖前 23 字段~~ → **已补齐为 342+24n 完整结构**（含 @104 丢弃项、5 个固定技能槽、@180 u16 effectCount、160 字节尾部）。
- ~~`OtherPeoplePetInfo` 变长尾部未解完~~ → **已确认为 170 字节定长**（evlist 6×u8 / skill 恒 5 条 / activated 6 / mintmarks 3，均无真正变长）。
- `UseSkillInfo` / `ChangePetInfo` 已实现（`battle.py`），但**尚未用真实包验证**。
- 登录握手动态区（1001 响应的 unlockBits / TeamInfo / 背包初始化）仍未逐字段解完。
- `cs_proto_pvpfight_game_play` 的 `op_type` 取值表未找到（task-8 正在清扫）。
- **巅峰 BP 的对手阵容不走 41635**：BP 快照只有 `id + catchTime`，要属性必须另调 41635。

## 长度公式速查（判断"字段表有无漏项"的唯一硬标准）

| 结构 | 长度 | 备注 |
|---|---|---|
| `PetInfo`（isG=true, isMark=true） | `342 + 24×effectCount` | 43706 / 2301 |
| `PetInfo`（false, false） | `334 + 24×effectCount` | 2503 / 2504 |
| `OtherPeoplePetInfo` | `170` | 41635；body = `8 + 170×count` |
| `PetStoragePetInfo`（新 / 旧） | `28 + 24×n` / `16` | 45873 / 45543 |
| `PetEffectInfo` | `24` | 16B args = 8×LE16 |
| `FightOverInfo` | `57` | 2506；整包 74 |
| `UsePetItemInfo` | `20` | 2406 |
| `ChangePetInfo` | 变长（见 battle.py） | 2407 下行 |

**解码后一定要检查 `complete` / `_len_ok`**：长度对不上就是字段表有漏项，不要静默接受。

## 版本追溯

`commands.py` 头部记录了生成时所用程序集的 SHA-256。客户端热更后如果命令码变了，
重新 dump 主程序集 → 重导 `out/cmdtable/CommandID-all.csv` → `python tools/_gen_commands.py`。
