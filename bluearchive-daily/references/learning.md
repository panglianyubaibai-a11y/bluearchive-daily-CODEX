# V5 如何在自己的设备上积累经验

## 不连游戏就能试

在技能根目录用同一个 Python 运行下面的命令。第一条用临时合成数据演示两次读取与一次回退，退出后自动清理。第二条测试完整包，包括模拟 ADB 的账本和观察步骤。第三条演示虚构的战斗失误定位。

```sh
python -B scripts/learning.py demo
python -B -m unittest discover -s scripts
python -B scripts/raid_coach.py review presets/raid-axis.example.json
```

演示中原等待为 1500 毫秒。3 个校准样本提出 675 毫秒，另 3 个样本核对结果。查看 `evaluation.passed`、`promoted`、`next_run` 是否指向通过的版本，反馈后 `active_after` 应为空。这些数值不能用来预测你的设备会快多少。不要从演示提取默认参数。

## 每次执行时的约定

1. 接收者按[设备接入](adapter.md)建立自己的配置，并按周期核验绑定。每次先运行 `python -B scripts/ba_daily.py status`，查看 `learning`、未决动作和旧账。同一账号可以换 Codex 对话，继续用同一配置、外部数据目录和场景名。离线演示不需要账号。
2. 为常用导航设稳定英文场景名，例如 `cn-v1-home-to-cafe`。区域、入口、镜头、分辨率、游戏版本、战斗难度、倍速或目标机制变更就换名。执行者负责核对这些条件。账号、设备、实例、截图尺寸、配置中的可选 `learning_revision` 和脚本摘要参与隔离。更新游戏后可改私有配置中的 `learning_revision` 让旧策略整体失效。
3. 保留每次 `act` 的前后画面，按实际结果 `resolve`。结束一段操作后运行 `python -B scripts/learning.py diagnose`。它按场景统计已核实次数、设置的等待毫秒、从建账到输入返回的耗时，以及使用另一张截图核实的次数。另列失败和未决动作。耗时包含本机开销，不能直接当技能延迟。若某处重复等待或失败，先检查画面、目标、到账和网络，每次只尝试改一个可测量的参数。
4. 需要历史周期时，在 `diagnose` 或 `record` 后加 `--cycle YYYY-MM-DD`。自定义配置用 `python -B scripts/learning.py --config CONFIG 命令`。`learning.py` 只读本地证据、写本地经验，不连接设备。每次复盘报告真实样本数、漏判、候选、启用状态和未解决的问题。没有证据时保留原做法。

## 示例一，缩短每天进咖啡厅的等待

先按[设备接入](adapter.md)获得新截图和正确的按钮区域。仅对**当前获准的普通导航**进行采样。把以下示例中的大写变量换成实读值。第一行只发送一次点击，之后最多观察 5 次。不能为凑训练数据重开、重打或多次领取。

```sh
python -B scripts/ba_daily.py act --action-id open-cafe-1 --effect navigation --action tap --point X Y --snapshot SNAPSHOT --expected-screen-sha256 HASH --guard L T R B --learn-scene cn-v1-home-to-cafe --settle-ms 1500 --probe-ready
python -B scripts/ba_daily.py resolve --action-id open-cafe-1 --outcome verified --evidence FIRST_READY_JSON --note "已进入一号厅，名单按钮可见"
python -B scripts/learning.py record daily cn-v1-home-to-cafe --action open-cafe-1 --run DAY1 --split train --baseline-ms 1500 --note "首张可操作的咖啡厅画面"
```

- 从 `ready_samples` 依次看图，选择**第一次已经可操作**的 `snapshot` JSON 作证据。记录的毫秒数包括抓图耗时，是偏保守的就绪时间。若均未就绪，另行观察并核实，不能将最后一张强行记作成功。采样只限日常导航，窗口为 200 至 3000 毫秒，不作为每次默认步骤。
- 预先划分独立轮次，至少 3 轮 `train` 和 3 轮 `test`，每轮只取 1 个该场景样本。每日只进一次时可跨日逐步积累。每轮替换 `--run` 为真实唯一编号。脚本拒绝重复动作、重复轮次及重用的图像摘要，操作者仍须保证独立性。不准把一局拆多帧当多局。
- 每次 `record` 根据真实账本和图像哈希重新评测。也可运行下方第一行重查。日常选择训练集最大就绪时间加 75 毫秒，上限 8000 毫秒。必须在留出集上无提前采样、平均绝对误差至少降低 10 毫秒、最大误差不增大。三项同时满足才会出现 `eligible`。样本不足为 `pending`，退步为 `rejected`。
- 监督者复核后才运行 `promote`。启动新会话时，在同类导航的 `act` 继续带上 `--learn-scene cn-v1-home-to-cafe`，去掉 `--probe-ready` 与 `--settle-ms`，就会自动使用已验证的等待时间，结果和账本均写入 `applied_policy`。显式等待参数始终优先。未启用时使用原有观测流程。截图或脚本被修改会阻止使用旧策略，先复核并回退。

```sh
python -B scripts/learning.py fit daily cn-v1-home-to-cafe --baseline-ms 1500
python -B scripts/learning.py promote CANDIDATE_ID
python -B scripts/learning.py status
```

## 示例二，战斗与移动访客

它们只优化时间建议，绝不改变预算、扣券、目标、放弃、重开和暂停权限。先用[逐手复盘](raid-coach.md)区分错牌、时机、目标、费用与存活问题。固定窗口的正反例训练和回退见[识别学习](vision-lesson.md)。

| 模式 | 动作带的参数 | 由监督者实测的毫秒量 |
|---|---|---|
| 总力战练习 | `--effect raid_cast --learn-kind raid --learn-scene cn-v1-yesod-tm-p1-1x` | 相同倍速，从观察时刻到确认出招的游戏倒计时差。限 0 至 1500 毫秒。必须有独立模拟战实测，禁止由参考轴输入时间猜出。 |
| [移动访客](cafe-motion.md) | `--effect navigation --learn-kind cafe --learn-scene cn-v1-cafe1-train` | 固定基准延迟以外的额外时间修正，限正负 250 毫秒。相同直道、视角和延迟定义下才能合并。 |

以下参数只展示命令格式。使用自己的真实动作、分组、数值与证据。战斗 `--baseline-ms` 是原总延迟估计，移动访客是原追加量。模型取校准组中位数，误差门槛与日常相同，允许正负方向残差。失败、未决或正式战动作不能作为练习训练样本。用 `advise` 读取已启用的版本并调用相应判断器。无版本时仍走既有核验。时钟不明、费用不足、牌型不符、画面过期或目标混淆均不能硬放。

```sh
python -B scripts/learning.py record raid cn-v1-yesod-tm-p1-1x --action CAST_ID --run MOCK_RUN --split train --baseline-ms BASE --observed-ms MEASURED --note "写明两帧倒计时与生效证据"
python -B scripts/learning.py advise raid cn-v1-yesod-tm-p1-1x FRAME.json --axis AXIS.json
python -B scripts/learning.py advise cafe cn-v1-cafe1-train MOTION.json
```

若确实采用建议，在对应动作上带 `--used-policy CANDIDATE_ID` 记录监督者确认的版本。该参数只作归因，执行器会验证版本仍有效。它不会替你自动拖动、等费或猜测牌槽。移动目标及卡牌的实时性必须重新核验。全部输入仍由监督者通过原有双重检查完成。

## 失败、回退与共享

- 仅当已使用版本的动作被 `resolve` 记为 `failed`，且重看证据能明确归因到该参数时，才用同场景 `record`，传 `--split feedback --fault`、真实测量 `--observed-ms`、该次基线和归因说明。程序核验版本后回退。明确需要手动停用时运行 `python -B scripts/learning.py rollback daily cn-v1-home-to-cafe CANDIDATE_ID --reason "说明原因"`。前一版仍有效就恢复，否则清空。证据不明、未决和一般战败不能直接归因或重试。
- 所有经验保存在私有输出目录的账号子目录内。操作账本、候选、评测、版本历史和截图均留在本机。新玩家从空状态开始，只继承方法、代码及脱敏案例。更新包前保留私人目录，程序不能凭旧版的同名场景绕过新代码校验。固定弹窗另用独立模板库。
- 这里学习的是可解释的计时参数和局部图像特征。识别、账本和策略评测均有边界。没有训练通用模型、自动看懂任意视频或无人值守刷关的承诺。
