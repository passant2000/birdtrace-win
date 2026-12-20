# 视频视觉 V3 demo（阶段一：只出效果图/短视频预览，未改正式实现）

基准：**上一版的左下文字块样式**；只做两处改动：

1. 文字块整体上移到平台左下遮挡区（头像/账号/发布时间那一行）上方：
   拟定位 y = 1426–1588（1080×1920 画布），遮挡区上沿 1600，留 12px 缝；
   仍左下对齐、橄榄竖条、底部柔和渐变，字号/样式沿用上一版。
   遮挡区上沿 1600 按维护者发来的实际截图量得（截图 1320×2868，9:16 满屏
   缩放 ≈1.494，账号/头像区顶部 ≈2390px → 画布 1600；比模板参考的 1488
   低 112px，所以之前那版提得偏高）。
2. 文字块加第三行「**鸟点**」（与分享卡同源，如「上海 · 南汇魔术林」）。

其余全部不变：全屏摄影氛围、模糊延展背景、主体尺度与构图（**不动鸟、不裁切**）。

---

## 三个样例

### 01 横图 3:2 —— 斑文鸟 2026-11-07 · 浙江 · 西溪湿地

拟定版式（V3 proposed）：

![01_landscape_v3_proposed](01_landscape_v3_proposed.png)

叠加平台遮挡层 + 安全区参考线（确认文字在遮挡区上方）：

![01_landscape_v3_proposed_overlay](01_landscape_v3_proposed_overlay.png)

对照：当前 rc.4 实现（文字被移到中上 y≈715）：

![01_landscape_current_rc4](01_landscape_current_rc4.png)

短视频预览：[01_landscape_v3_proposed.mp4](01_landscape_v3_proposed.mp4)

### 02 竖图 3:4 —— 普通翠鸟 2026-12-10 · 北京 · 圆明园

![02_portrait_v3_proposed](02_portrait_v3_proposed.png)

![02_portrait_v3_proposed_overlay](02_portrait_v3_proposed_overlay.png)

对照 rc.4：![02_portrait_current_rc4](02_portrait_current_rc4.png)

短视频预览：[02_portrait_v3_proposed.mp4](02_portrait_v3_proposed.mp4)

### 03 方图 1:1（样片中心裁方）—— 黄腰太阳鸟 2026-10-17 · 上海 · 南汇魔术林

![03_square_v3_proposed](03_square_v3_proposed.png)

![03_square_v3_proposed_overlay](03_square_v3_proposed_overlay.png)

对照 rc.4：![03_square_current_rc4](03_square_current_rc4.png)

短视频预览：[03_square_v3_proposed.mp4](03_square_v3_proposed.mp4)

---

## 说明

- 样例图片来自作品站样片（`eval_aes`，都是本人照片）；**草鸮原图不在本机**，
  未纳入本次 demo；提供原图后 `--owl` 重跑同一脚本即可。
- 鸟点文字为演示占位；正式实现时接 `share_video_materials` 的鸟点字段。
- 本 demo 只出效果图，**未改正式实现**；确认版式后再进第二阶段改代码。

脚本：`_video_v3_demo.py`（`python -X utf8 _video_v3_demo.py [--owl 草鸮原图路径]`）
