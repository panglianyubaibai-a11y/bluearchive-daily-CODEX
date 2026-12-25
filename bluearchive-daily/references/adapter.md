# 朋友电脑上的接入步骤

## 先检查，当前会话即可使用

全程由接收者的本地 Codex 操作。收到单文件时按文件开头的解包步骤做。收到 ZIP 时先检查条目路径，解压到新目录。进入含 SKILL.md 的 bluearchive-daily 文件夹，检查源码和清单后执行。首条命令只读取包与本机环境，不访问设备。第二条用模拟输入自测。

```text
python -B scripts/setup_skill.py
python -B -m unittest discover -s scripts
```

以下的 python 指同一个 Python 3.10+ 解释器，可以换成 Codex 自带的解释器。优先找已有 Pillow 10+ 的环境。缺少它时按本机规则建私有虚拟环境并用其中的解释器执行 `python -m pip install -r requirements.txt`。无需游戏时钟和视觉操作的纯文字复盘可跳过依赖。仅在玩家要长期安装时运行 `python -B scripts/setup_skill.py --install`。默认目录为 `$CODEX_HOME/skills`，未设置则用 `~/.codex/skills`。同名目录不覆盖，也不同时装到两个技能根。发现旧版时本次直接用刚解开的新版。以后可通过 `$bluearchive-daily` 调用，未发现时重新打开会话。当前对话可直接读 SKILL.md 执行。

## 初次连接和以后接续

仅在玩家授权实机任务后使用。需启动 MuMu，登录国服官服，先显示**本人资料页**，让 Codex 能同时看到角色名与 UID。绑定前没有发送手势的权限。如果游戏已在别的页面且只能用本包，请玩家打开资料页即可，不索取密码和验证码。只要求安装时不要连接。

1. 默认私有配置是 `~/.bluearchive-agent/config.json`。多账号需分别指定不同 `--config`，保留相应的外部数据目录。先检查是否已有配置。已有时直接读配置，执行下节的 status、doctor 和 observe。勿重建当天记录。首次按玩家选择运行下例，三种方案只选一个。

```text
python -B scripts/first_run.py --profile shared
```

- `shared` 使用[共享每日](../presets/shared-routine.example.json)，包括全选合规金币商品和用完票本对应的普通体力。禁买战术体力及刷新。玩家另有限额时在绑定前调整。
- `basic` 只开邮箱、小组、两厅互动与收益、任务领奖，适合只领免费奖励的玩家。仍须按当次请求裁剪。
- `raid` 关闭所有每日项。战斗权限来自玩家当次要求。以后加每日只更新本人配置的 daily、budgets、finish，保留身份、设备和账本。

2. 首次接入时脚本检查候选安装和本地实例，查询实际端口、前台与横屏尺寸。多实例或管理器无法列举时用已核对的 `--instance N`。多安装或非标准位置可显式补充 `--adb "绝对路径/adb.exe" --manager "同一安装/MuMuManager.exe" --instance N`。不要选错设备。也可单独指定已确认的本机 `--adb "绝对路径/adb.exe" --serial "127.0.0.1:实际端口"`，不用 --manager 与 --instance。若只想离线建配置，使用 `python -B scripts/init_profile.py --profile custom --output "PRIVATE_DIR/config.json"`，手填设备。仅接入授权的本地设备，不提升系统权限。
3. `first_run.py` 新建未绑定配置，输出 `observed.path` 图片和 `observed.snapshot` 旁证。用视觉工具看 PNG，核实本人资料页与玩家意图。UID 按原样保留前导零、去掉分组空格。再次比对配置中的方案和预算。不是本人资料或图已过期，就到本人页用 `python -B scripts/ba_daily.py observe --label own-profile` 重新截取。新建空身份配置只绑定一次。用刚看过的 snapshot 路径、sha256 和实读姓名、UID 替换下面的大写变量，资料留在本机。

```text
python -B scripts/first_run.py --bind-own-profile --snapshot "SNAPSHOT" --sha256 HASH --player-name "NAME" --uid "UID"
```

4. 已绑定账号换刷新周期、切换账号或玩家接管后，重新核对资料和身份，使用下面的 bind。当天同一控制者连续操作时可复用有效绑定。状态不明时先观察。自选配置手填资料时确认设备、姓名、UID、方案和预算后再设 `profile_confirmed` 为 true。下文的 `--config CONFIG` 用私有配置路径替换，在默认路径可整个省略。所有命令由 Codex 执行。

以下把 CONFIG、SNAPSHOT、HASH 等换为本次实际值。有空格的文件路径请加引号。

```text
python scripts/ba_daily.py --config CONFIG doctor
python scripts/ba_daily.py --config CONFIG status
python scripts/ba_daily.py --config CONFIG observe --label own-profile
python scripts/ba_daily.py --config CONFIG bind --snapshot SNAPSHOT --expected-screen-sha256 HASH --player-name "画面上的玩家名" --uid "画面上的UID"
```

`observe` 返回的 `path` 是 PNG、`snapshot` 是旁证 JSON，`sha256` 是 PNG 摘要。先让视觉 agent 读取 PNG，再把亲眼读到的两个字段提交给 bind。绑定检查配置、摘要、截图新鲜度、前台、实例和当前游戏日，把核验结果记入本地。账号文字与页面归属由监督者判断。其他进程或用户切换账号后，应先返回本人资料重新绑定。

## 发送一个已观察的动作

```text
python scripts/ba_daily.py --config CONFIG observe --label next
python scripts/ba_daily.py --config CONFIG act --effect navigation --action-id open-cafe-1 --action tap --point X Y --snapshot SNAPSHOT --expected-screen-sha256 HASH --guard LEFT TOP RIGHT BOTTOM
```

- 在原始截图中定位点位和辨认区域。可加第二个独立区域 `--context-guard L T R B`，例如第一框圈目标按钮，第二框圈票数、商品或价格。用 `--settle-ms 650` 这样的短等待让结果可见，再检查返回图片。同时检查页面、选项和弹窗是否属于这一步。工具重新截图并比较 guard 的 RGB 平均差，默认阈值为 8。对于消费确认，选择能区分目标、票数或币种与金额的稳定区域。只框标题或通用“确认”不足以区分操作。
- 常规翻页用 `--action swipe --point X1 Y1 --end X2 Y2 --duration-ms 350`。离开允许返回的页面用 `--action back`，省去坐标，保留截图和 guard。好感升级页按游戏提示点击空白处关闭。
- 最小化咖啡厅相机时，要先确认可见的咖啡厅标题和正常 HUD。将该稳定区域作为 guard，使用 `--effect navigation --action pinch-in`，省去 point 和 end。此手势仅实现已验证的横屏 1600×900 MuMu 触屏映射。它会检查 getevent 的直接触屏、槽、轴范围，以及 dumpsys 的显示方向和逻辑边界。兼容设备执行一次双指收拢，比较前后人物大小和地板可见范围。其他设备若不能缩放，通过相机平移逐边核对名单，并报告实际覆盖。
- 显示暴击、爱心或弹窗时直接看短时间内的结果帧。不要用旧画面的坐标追移动角色。截图默认在 45 秒后失效，按本次识别速度在配置中设为 1～60 秒，过期则重新 observe。

| 实际操作 | effect |
|---|---|
| 浏览、调整扫荡数量、选商品、无资源访客互动 | navigation |
| 邮件最终领取、进入小组触发签到、咖啡厅收益确认 | mail、club、cafe_profit |
| 用券开始日程 | lessons |
| 悬赏确认、学院交流会确认 | bounty、scrimmage，均必须加 `--ap-cost N` 表示画面整批实际体力，免费填 0 |
| 金币购买最终确认 | normal_credit_shop，加 `--credits-cost N` |
| 一场战术对抗赛最终出击、时间或排名奖励领取 | arena、arena_rewards |
| 每日、每周、阶段奖励领取 | task_rewards |

总力战、大决战单独参阅 [进场、接力、出牌命令](raid.md)，不能用 arena 或 navigation 代替扣券。

涉及金币、日程、悬赏、交流会、战术出击、正式开房和单独借人确认时，要求 `--action tap`。第一个 guard 完整包含点击点，第二个不同的 `--context-guard` 框住目标与报价或消耗。视图不稳时不提交。

金币总价 N 取自刚核实币种、选中商品和报价的购买框。工具按监督者提供的整数累计本周期已记账总价，超过数字额度会拒绝。只有 `selection: "all_current_credit_goods"` 且 `max_credits_spend: null` 时，接受用户明确批准的当日金币全选报价。青辉石预算固定为 0。战术体力购买与刷新不属于可选效果。任务开关和报价核验依赖监督者如实选择 effect 并从画面读数。

## 接续和异常

对相同入口的导航，可随 act 加 `--learn-scene cn-v1-home-to-cafe` 复用[本机计时策略](learning.md)。只给相同动作沿用相同场景键。青辉石、券和其他资源操作不使用学习参数。

普通导航也使用唯一编号，查看返回的 after 图，若仍在加载再 observe。确认到达后可同样用 resolve 标记导航完成，方便接手者读账。未决导航不会封锁新的资源动作。每次 act 都用唯一且有含义的 action-id，如 `bounty-railway07-all`。工具先落盘 pending，再输入并立即保存 after 截图。核对到账、券减少或结果层后登记。

```text
python scripts/ba_daily.py --config CONFIG observe --label confirmed-outcome
python scripts/ba_daily.py --config CONFIG resolve --action-id ID --outcome verified --evidence RESULT_SNAPSHOT --note "写明目标、确认前后数量以及结果层"
```

如果游戏明确拒绝且证明资源未扣，可将结果标为 failed。结果尚不清楚时保持未决。加载期间继续 observe。必要的无消费导航可用于查库存和领取记录。相同 action-id 不可重发，未核销的资源动作会拦住本账号的新资源输入。跨刷新日对上一笔核对完毕时在 resolve 上附 `--ledger-cycle YYYY-MM-DD`。仅看到新周期票券回满，不能核销上一笔。

每个账号的记录按服务器及 UID 哈希和游戏周期分目录。status 为离线查询。不同 agent 接续同一账号时共享配置和输出目录，同时只运行一个实例控制者。证据目录、含真实账号的配置和 ADB 连接资料均留在接收者本机。离线自测命令为 `python -B -m unittest discover -s scripts`。所有测试用模拟输入或离线样例。
