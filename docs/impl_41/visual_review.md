# 界面真窗口截图复核记录（lead，2026-12-16）

依据用户界面验收规则（改前改后、100%/150% 缩放、浅/深主题、横竖图），lead 用图像查看工具实际查看了 B5/B6 截图（并生成缩略联系表辅助逐张核对；联系表只是在临时目录，不替代原始 PNG）。

## B5（`docs/impl_41/B5/shots/`，共 132 张：before/after 各 66 张；合成夹具）

- 已逐张查看全部 after 截图（6 张 4×3 联系表覆盖 72 张：burst_confirm、compare cmp001/cmp002 land/port、life_stats、media_thumb_heal、rev_batch_modal 1/2、share_priv land/port 与 spot_on、species_sp001、tag_dialog、timeline select001/tl001、viewer med001/view001）；并查看 12 组 before/after 1.0/1.5 浅深对比。
- 观察：各窗口控件无可见裁字/重叠/错位；对比模式浅/深主题与横/竖图占位说明清晰（单张原尺寸复核 `after_compare_cmp002_land_light_1.0.png` 文字清晰）；分享卡默认地点城市级与开启精确鸟点状态切换可见；批量标注成功/失败对话框、标签对话框、查看器解码失败占位、时间线选择栏与生命周期页统计均正常渲染。
- 限制：均为合成夹具与脚本触发的真实 Qt 窗口截图，不代表真实用户大库/真实照片的视觉验收；B5 未单独生成每个 toast/无截图状态。

## B6（`docs/impl_41/B6/raw/shots/`，12 张：settings_library / settings_creds / diagnostics × 浅深 × 100/150）

- 已逐张查看：设置页照片库卡（含数据库完整性按钮/需人工项/重试视频缩略图入口）、设置页凭据卡（本地凭据与授权残余风险说明行、高德/CF 字段与说明）、数据库诊断对话框（完整性/外键/恢复报告/非 NTFS 指引导出按钮）。浅/深与 100/150 布局均无可见截断/重叠。
- 限制：合成/临时库数据；未在真实冻结 exe 上重新截图；B4 本批为真平台自动化运行与真实模态按钮点击，未产出截图（其子报告已如实记录）。
