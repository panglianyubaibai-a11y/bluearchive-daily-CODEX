# 用 Codex 上手《蔚蓝档案》V5

[返回首页](../README.md) · [复制提示词](../PROMPTS.zh-CN.md) · [查看 Skill 的完整规则](../bluearchive-daily/SKILL.md)

## 1. 先选一种用法

| 想怎么用 | 操作 |
|---|---|
| 发给朋友，当前对话直接用 | 在首页下载原始 MD，保留扩展名，连同提示词一起拖进本地 Codex。文件头有还原脚本和每个文件的校验值。不要从网页预览中复制一部分。 |
| 想先读源码 | 下载 [ZIP](../dist/bluearchive-daily-v5.zip)，解压到新目录，在 Codex 打开含 `SKILL.md` 的文件夹。 |
| 想改脚本或跟随仓库更新 | 克隆仓库后，进入仓库下的 `bluearchive-daily/` 子目录。仓库顶层有 README，技能目录有 SKILL.md。 |

实机流程以 Windows、MuMu 模拟器和《蔚蓝档案》国服官服为目标。需要能读取本地文件、运行 Python 和看截图的 Codex。普通网页对话若没有这些权限，只能做文字分析。脚本通过模拟器自带 ADB 观察与操作游戏。

## 2. 不开游戏，先试一下

不会写命令可以把这段话发给 Codex。

```text
请从 V5 附件或当前仓库找到 bluearchive-daily/SKILL.md。
先检查源码与依赖，运行全部离线测试和 learning.py demo。
告诉我测试结果、候选策略是否被下一轮读到、回退后还剩什么。不要连接模拟器。
```

手动运行时，在有 `SKILL.md` 的目录执行。需要 Python 3.10 或更高版本。读图和完整测试需要 Pillow 10 或更高版本，缺少时可在项目虚拟环境中执行 `python -m pip install -r requirements.txt`。

```sh
python -B scripts/setup_skill.py
python -B -m unittest discover -s scripts
python -B scripts/learning.py demo
```

检查结果中应有 `files: 44` 和 `device_accessed: false`。V5 包含 91 项离线测试。演示中的 `promoted` 应与 `next_run.candidate` 相同，归因失败后 `active_after` 为空。演示数据只存于临时目录。

想长期使用时再运行 `python -B scripts/setup_skill.py --install`，安装后用 `$bluearchive-daily` 调用。默认安装至 `$CODEX_HOME/skills`，未设置时使用 `~/.codex/skills`。遇到同名旧版会停止覆盖。先从新目录试用，确定升级再用[升级提示词](../PROMPTS.zh-CN.md)保留旧版备份。切换版本后不要自动沿用过期计时策略。

## 3. 连接自己的模拟器

1. 打开 MuMu，自己登录国服官服，停在能同时看到玩家名和 UID 的**本人资料页**。不要把密码、验证码或资料页截图发到 GitHub。
2. 告诉 Codex 使用哪个方案和实例。初次体验建议选 basic。只有一个实例时可让 Codex 自动识别，多开时说清对应编号。首次接入会核对前台、分辨率和账号。遇到不一致就停止。
3. Codex 应先读[接入步骤](../bluearchive-daily/references/adapter.md)，核对实际画面，再建立本机绑定。默认配置在 `~/.bluearchive-agent/config.json`。使用已有配置时先查当日账本，不要重新创建。
4. 同时只保留一个操作者。要自己操作时说“停，我来”。归还控制后，先核实画面和未决操作，再继续。

| 方案 | 本次范围 |
|---|---|
| `basic` | 邮箱、小组、两个咖啡厅互动和收益、任务领奖。不花体力、金币或券。 |
| `shared` | 加做现有日程券、沙漠铁路 07、学院交流会、常规商店金币商品和一场战术赛。会消耗对应普通体力和金币，详见[共享偏好](../bluearchive-daily/presets/shared-routine.example.json)。 |
| `raid` | 不做每日。由本次消息指定研究、练习或正式战范围。 |

每日不花青辉石，不买战术体力或刷新战术商店，不擅自扫活动。体力接近上限时，检查未领邮件的数量和到期时间。任务若仅达 7/8，先看授权范围内是否还有可完成项。看到“已发送输入”不代表奖励已经到账。

## 4. 从攻略到练习

从[总力战流程](../bluearchive-daily/references/raid.md)开始。给 Codex 首领、难度、场地和攻略链接，大决战补充装甲。让它列出实际看到的视频、简介或文字轴。读不到视频时，不要把简介推测当成逐帧观察。

练习时先确认模拟战入口和不扣券，再对照[逐手核验](../bluearchive-daily/references/raid-coach.md)。读右上角游戏倒计时、右下角手牌、费用及目标。手牌槽位会变，上一局点的位置不能直接照搬。实战前另行给出明确的用券范围。

以下命令离线查找耶索德示例中与指定时间最接近的一手，或用虚构样例定位首次偏差。

```sh
python -B scripts/yesod_check.py --source official --team 1 --clock 02:00.233
python -B scripts/yesod_check.py --source mock --team 1 --clock 02:00.233
python -B scripts/raid_coach.py review presets/raid-axis.example.json
```

第一条会查到正式战第一队第 51 手，未花（泳装）在中间槽，目标提示为右下红柱。记录取自拖动前，不证明命中时间。阵容、机制、练度变化时请从模拟战重新验证。

## 5. 让下一次操作用上本机经验

用 `python -B scripts/learning.py diagnose` 检查当天动作。日常导航在相同入口上采集第一张已就绪的画面。计时评测至少要 3 轮校准和另外 3 轮检验，采样要来自独立轮次。达到标准并经复核启用后，再次使用同一场景名会读取已验证的等待时间。总力战和移动访客使用经过核实的延迟建议。图像模板单独学习固定弹窗的正反例。

- [计时校准、对照、启用和回退](../bluearchive-daily/references/learning.md)
- [固定窗口识别](../bluearchive-daily/references/vision-lesson.md)
- [咖啡厅移动访客](../bluearchive-daily/references/cafe-motion.md)
- [通用游戏日常核验方法](../bluearchive-daily/references/game-daily-method.md)

## 常见问题

| 现象 | 下一步 |
|---|---|
| Codex 找不到技能 | 先直接读本地 SKILL.md。长期安装后可重开对话。 |
| 模拟器识别错误 | 核对实例号与自带 ADB 路径。按接入步骤指定实例，避免试点其他设备。 |
| 识别器提示尺寸不符 | 部分工具只支持 1600×900 原图。不要强行缩放套坐标。 |
| 点击后卡住或断连 | 重新观察，核对账本、票数和到账记录。不要换编号重发消费。 |
| 没有看到速度改善 | 检查样本数、场景名、`applied_policy` 和代码版本。等待、输入和人工核验是不同耗时。 |

本包不附真实设备配置、个人截图或账号绑定。游戏操作仍需监督。更新版本时保留自己的外部数据目录，避免将其提交到公开仓库。

## 样例与素材说明

本项目由玩家整理，与游戏运营方无隶属关系。[时钟识别](../bluearchive-daily/references/clock.md)使用从实战画面提取的 53 个 24×24 二值数字掩码。随包战斗表保留用于核验的真实分数、阵容和操作时间，未包含玩家名和 UID。公开战绩仍可能与榜单对应。游戏名称、画面及文中链接所指的第三方攻略归各自权利人所有。本仓库没有附带第三方视频、音乐或模型权重。
