# 用自己的画面学习固定窗口

适合反复遇到的固定弹窗。以“重新开始”确认为例，选择能区分“重新开始”和“放弃”的**标题和相邻特征**。单独的确认按钮往往长得一样。判断结果只能提示监督者查看，不触发任何点击，不计入通关证据。卡牌、移动角色和倒计时请用对应工具。

## 采集与冻结

1. 用接收者自己的已核实截图，在技能外的私有目录保存 PNG 原图。按设备、版本、语言、分辨率和窗口分别命名场景。单一控制者写入。留出图必须来自独立轮次，包含最容易误认的状态。每个轮次只取一帧，不能将同局视频拆帧充数。
2. 在私有目录内新建 `cases-v1.json`。下方是格式示例。坐标按实际截图填写，依次为左、上、右、下，右下不包含。路径相对私有目录。每类校准图各一张，另留出至少两张正例和两张反例。合计至少六轮。人工核对 `match`。不能确认的帧不入库。
3. 锁定清单后再评测。不要反复看着留出图调参数。再次训练需新清单名和新的独立留出轮次，旧文件保留以便回退。脚本会在单次评测中拒绝重复轮次、重复整图及完全相同的区域像素。无法凑齐独立样本就继续人工核对，勿改图造样本。

```json
{
  "scene": "cn-v1-restart",
  "rect": [540, 220, 1060, 310],
  "samples": [
    {"path":"restart-a.png","run":"a","match":true, "split":"calibrate"},
    {"path":"abandon-b.png","run":"b","match":false,"split":"calibrate"},
    {"path":"restart-c.png","run":"c","match":true, "split":"holdout"},
    {"path":"restart-d.png","run":"d","match":true, "split":"holdout"},
    {"path":"abandon-e.png","run":"e","match":false,"split":"holdout"},
    {"path":"pause-f.png",  "run":"f","match":false,"split":"holdout"}
  ]
}
```

## 训练、复用与回退

将 `PRIVATE_DIR` 换为同一个实际私有目录。最后一行仅在需要时执行。检查现场的 PNG 路径可直接用刚保存的截图绝对路径。

```text
python -B scripts/vision_lesson.py --store PRIVATE_DIR --scene cn-v1-restart fit cases-v1.json
python -B scripts/vision_lesson.py --store PRIVATE_DIR --scene cn-v1-restart status
python -B scripts/vision_lesson.py --store PRIVATE_DIR --scene cn-v1-restart check PRIVATE_DIR/current.png
python -B scripts/vision_lesson.py --store PRIVATE_DIR --scene cn-v1-restart rollback
```

模板使用固定区域缩至 32×16 后的 RGB 平均绝对差。正反样本差值至少 12。阈值取差值的三分之一，上限 15。所有留出正例都须在阈值以内，所有反例都须超过阈值 3 以上。通过才写入本场景的版本记录。检查 `passed` 和 `active`，未通过时沿用上一版。小样本通过不代表未知窗口也能判对。

下次 `check` 自动读取同场景版本，复核引擎、模型、清单与原图摘要，并检查尺寸。返回 `review` 意味着画面相似，请再核对完整文案、前台和当前任务。`hold`、异常、无版本或证据变化时暂停使用该提示。发现误判可回退到上一份仍能核验的版本，首次启用后回退会停用。私有目录及其证据不随技能转发。
