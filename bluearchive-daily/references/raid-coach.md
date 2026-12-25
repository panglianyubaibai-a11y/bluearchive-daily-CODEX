# 总力战逐手复盘与出牌核对

在技能目录运行。两个命令都只读 JSON，不接设备、不自动点击、不批准开房或扣券。可由其他 Python 程序直接调用 `review(data, tolerance_ms=150)` 和 `check(data, frame, latency_ms=None)`。图像识别、目标和槽位证据由上游提供，工具无法验证手填标记是否属实。

```sh
python -B scripts/raid_coach.py review presets/raid-axis.example.json
python -B scripts/test_raid_coach.py
```

## 复盘与下一次练习

按[对轴格式](axis.md)记录。每次独立尝试使用唯一 `room`，重开也换编号。每个房间可加 `mode`（`mock` 模拟或 `official` 正式）、`result`（`clear`、`not_clear` 或 `unverified`）和 `result_evidence`（明确的结算帧编号）。示例、缺少模式、缺少结算证据都只报 `unverified`。血量与结算冲突会报错，先核实房间。不要用分队打完的截图代替整房结算。

- 按房看 `teams` 与 `remaining_hp`。同一房中相邻两次总血量之差才算分队伤害。缺失时保留空值。跨房、跨模式不汇总。
- 从 `first_issue` 找第一处疑点，按 `next_action` 选择下一次检查。每一步的 `issues` 保留更多线索。参考比实际多 200 毫秒表示晚了 200 毫秒。默认超过 150 毫秒或 0.25 费才标记偏差。`--tolerance-ms 200` 仅调整复盘容差。示例调整后首房的首个疑点变成第二手只有输入记录。
- `unrecorded` 只表示缺证据。提前击杀、转场、倒人或读图失败都可能造成后续空白。结算胜利与逐手复现是两项独立结论。
- 例子见[耶索德记录](yesod-tm.md)。同一角色可能换到不同牌位。先核对手牌身份与目标，别把换槽误认为技能轴本身变化。若怀疑延迟，保持阵容、速度、轴和分支不变，下一次只改一项并在模拟中复测。按同条件样本比较偏差、分队剩余血量和结算，保留旧版以便回退。

## 出牌前检查

`check` 可接收只带 `plan` 的文件，也可接收完整记录。实测数据需自行重新标注。示例轴带 `demo: true` 时固定返回 `hold`。命令示意中的文件名替换成自己的记录。

```sh
python -B scripts/raid_coach.py check axis.json frame.json --latency-ms 200
```

下面用虚构数据展示字段，对应首手 `id=p1-01`、`branch=*`、原牌、4 费、参考倒计时 `03:41.100`。勿用于真实出击。`hand` 按画面从左到右，`slot` 由 1 开始。

```json
{
  "room": "practice-01", "mode": "mock", "team": "main", "branch": "A",
  "phase": "P1", "step": "p1-01", "confirmed_steps": [],
  "evidence": "frame-17", "active": true, "verified": true,
  "target": "本体", "target_verified": true, "already_released": false,
  "frame_age_ms": 45, "time": "03:41.300", "clock_confidence": 0.97,
  "latency_verified": true, "latency_ms": 200,
  "cost": 4, "cost_confidence": 0.96,
  "hand": [
    {"skill": "输出甲", "card": "copy", "confidence": 0.93, "price": 3, "source_verified": true},
    {"skill": "输出甲", "card": "original", "confidence": 0.95, "price": 4},
    {"skill": "控制丙", "card": "original", "confidence": 0.98, "price": 3}
  ]
}
```

1. `verified` 表示已核对当前房间、队伍、阶段、分支与画面证据。`active` 仅用于正在战斗的有效画面。暂停、转场、结算、用户正在操作、上次是否已出牌存疑，一律停手。`confirmed_steps` 填本次已确认的全部前序步骤 ID，不能跳步。若轴文件含当前房间，记录需同步到上一手。可用轴顶层的 `boss/difficulty/raid_kind/mode` 及步骤的 `team` 进一步约束对应帧。
2. 逐张确认技能与原牌或复制牌，候选必须唯一。复制牌还要有来源证据 `source_verified`。技能存在多个模式时把模式写进 `skill`，例如治疗和攻击分开。`target_verified` 需确认本帧真实目标。复制某角色与复制后攻击某部位应分为两手，分别核对两个目标。当前费用要同时满足参考阈值与实际牌价，不支持负费或透支。
3. `frame_age_ms` 是采帧距核对时的实际毫秒数，上限 600。时刻型步骤需要 `latency_verified` 和同一设备、倍率、操作方式下实测的从采帧到技能放出的**游戏内总毫秒差**。取多个同条件有效样本，剔除暂停、变速和转场。仅测到点击耗时不能填写。参数和帧内值二选一，同时传入须一致。工具只减一次总延迟，不再叠加帧龄。纯费用步骤仍需有效倒计时。
4. 示例按总延迟 200 毫秒预测恰在 `03:41.100` 施放。预测早于窗口或费用不足会 `wait`，必须采新帧再判断。预测晚于窗口、身份或证据存疑会 `hold`。`ready` 只表示这张帧满足核对条件。窗口为参考时刻前后 150 毫秒，手牌、费用、时钟置信度下限分别为 0.85、0.75、0.90，均为初始筛选参数。不能从这些数字推断设备精度。可用[时钟工具](clock.md)辅助读数，拒识或缺置信度时不要编造数值。
5. 返回后画面可能已变，过期结果直接丢弃。调用方必须读取 `decision`，进程退出码为零只表示已生成报告。按[总力战流程](raid.md)核对操作权限、技能实际选中态、扣费和命中证据，切勿依据离线报告直接执行。
