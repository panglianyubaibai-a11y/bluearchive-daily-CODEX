# 用 Codex 玩《蔚蓝档案》｜每日、总力战与操作学习 V5

把一个 Markdown 文件发给本机 Codex，就能让它按你的偏好处理国服每日、复盘总力战，并用本机实测数据调整后续操作。

**[下载 Codex 单文件完整版](https://github.com/panglianyubaibai-a11y/bluearchive-daily-CODEX/raw/refs/heads/main/dist/BlueArchive-Codex-V5.md)** · **[下载 ZIP](https://github.com/panglianyubaibai-a11y/bluearchive-daily-CODEX/raw/refs/heads/main/dist/bluearchive-daily-v5.zip)** · [中文使用教程](docs/USAGE.md) · [12 段可复制提示词](PROMPTS.zh-CN.md)

## 第一次用，直接发这段

下载上面的 **MD 原文件**，拖进能运行本地命令、查看截图的 Codex 对话，附上下面这段话。只想试用时无需装进技能目录。

```text
请检查附件，按文件开头的说明还原蔚蓝档案 V5 Skill。
读 SKILL.md，检查依赖，运行离线测试和 learning.py demo。
告诉我能否复用已验证的策略、失败后能否回退。暂时不要连接游戏。
```

实机需要 Windows、MuMu 模拟器和国服官服。先自行登录游戏，停在**本人资料页**，再发下面这段。日常使用 Python 3.10+ 和 Pillow 10+，让 Codex 检查环境即可。

```text
用刚才的 V5 帮我做今天的每日。第一次先按 basic 方案，只领邮箱、小组和任务奖励，
把两个咖啡厅缩到最远，核对当前访客、逐个互动并收收益。
不花金币、体力、青辉石或券。完成后告诉我漏了谁、还剩多少体力邮件。
```

想长期安装、改偏好，或用现有券做完整每日，见[提示词合集](PROMPTS.zh-CN.md)。不想下载附件，也可以把这段交给本地 Codex。

```text
请把 https://github.com/panglianyubaibai-a11y/bluearchive-daily-CODEX.git 克隆到新目录。
阅读 README.md 和 bluearchive-daily/SKILL.md，检查源码与依赖，跑离线测试。
通过后安装 bluearchive-daily。同名旧版先保留，不覆盖配置，不连接游戏。
```

## 能做什么

| 想做的事 | V5 会怎样处理 |
|---|---|
| [完整每日](bluearchive-daily/references/bluearchive.md) | 选用 shared 后，用完现有日程券，优先崔尼蒂广场区和泳装未花。悬赏只打沙漠铁路 07，学院交流会余券尽量均分三院。买常规金币商品，沿用现有队伍打一场战术赛并领奖。 |
| [咖啡厅](bluearchive-daily/references/cafe-motion.md) | 两厅分别核对到访名单，检查边缘和遮挡。镜头稳定且访客走直线时，可根据连续画面估计短时落点。 |
| [总力战与大决战](bluearchive-daily/references/raid.md) | 按攻略拆阵容和技能轴，核对倒计时、手牌、费用及目标。先模拟，再按明确授权决定是否用正式券。 |
| [学习与回退](bluearchive-daily/references/learning.md) | 从本机账本定位耗时，比较候选等待时间与旧方案。经复核启用后按场景复用，发生可归因的失败时回退。另支持[固定窗口的图像识别](bluearchive-daily/references/vision-lesson.md)。 |

**资源边界**　shared 会花常规商品所需的金币和交流会所需的普通体力。青辉石预算为零，不买战术体力，不主动扫活动。单次每日不包含正式战或定时执行。你说“停，我来”，Codex 就应停止输入并报告未核实的操作。

## 看一个真实例子

耶索德 Torment 的一次正式通关用了 **1 张券、4 支队伍、9 次房内重开**，结算 **38,717,760 分**。正式战首队和临近一次模拟战的前 91 手角色顺序相同，其中 88 手的牌槽换了位置。所以每次出牌都要重新认卡。

| 随包样本 | 出手记录 | 适合看什么 |
|---|---:|---|
| [模拟练习](bluearchive-daily/references/yesod-tm.md) · [逐手表](bluearchive-daily/presets/yesod-tm.csv) | 190 | 阵容、起手、阶段转换 |
| [正式通关](bluearchive-daily/references/yesod-live.md) · [逐手表](bluearchive-daily/presets/yesod-live.csv) | 189 | 牌槽、倒计时、可核实的部分落点 |

表中时间取自拖动前的画面，不能当作命中时间。随包的模拟表来自较早的一场练习。上面 88 手变位的对照来自另一次临近模拟。实战案例用于复盘，不保证其他账号或赛季通关。

## 源码与检查

- [Skill 入口](bluearchive-daily/SKILL.md) · [接入 MuMu](bluearchive-daily/references/adapter.md) · [SHA-256 校验值](dist/SHA256SUMS.txt)
- 在仓库根目录运行 `python -B verify_release.py` 比对源码、MD 与 ZIP。然后进入 `bluearchive-daily` 运行 `python -B -m unittest discover -s scripts`。V5 共 44 个技能文件、91 项离线测试。
- 每次操作仍由 Codex 观察并核验。时间校准至少需要 3 轮校准和另 3 轮检查。学习结果保留在接收者本机，不会训练通用模型权重。
- 这是非官方工具。请自行核对游戏规则并监督操作。发行包不含登录信息、账号绑定或原始游戏截图。不要把自己的配置、账本和截图提交到公开仓库。[样例与素材说明](docs/USAGE.md#样例与素材说明)
