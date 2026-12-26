# BirdTrace 文档导航

本页是仓库 `docs/` 的总入口，用于区分面向用户的当前文档与历史开发归档。

## 用户入口

- [README.md](../README.md)（中文主文档）
- [README_EN.md](../README_EN.md)（English README）
- [使用说明（包内手册，即《使用指南》）](../packaging/使用说明.txt) · [使用指南](../packaging/使用指南.txt)
- [BirdTrace 1.1.0 公开版发布说明](../packaging/发布说明-1.1.0-公开版.md)
- [BirdTrace 1.0.0 RC1 公开版发布说明](../packaging/发布说明-1.0.0-rc-公开版.md)
- [BirdTrace 1.0.0-test13 公开版发布说明（历史）](../packaging/发布说明-1.0.0-test13-公开版.md)
- [更新记录](../packaging/更新记录.txt)
- [隐私说明](PRIVACY.md)
- [模型资产准备与校验（从源码构建）](MODEL_ASSETS.md)
- [参与贡献](../CONTRIBUTING.md) · [安全策略](../SECURITY.md) · [许可证](../LICENSE) · [第三方声明](../NOTICE.md)

## 项目治理

- [项目治理规范](PROJECT_GOVERNANCE.md)：项目定位、最高产品原则、架构红线、需求准入、风险分级与执行原则。
- [发布流程（维护者）](RELEASING.md)：版本号规则、发布检查与发布后处理。

## 1.0 RC1 发布与验收材料

- [BirdTrace 1.0.0 RC1（GitHub Pre-release）](https://github.com/passant2000/birdtrace-win/releases/tag/v1.0.0-rc.1)：当前公开候选版，**不是正式稳定版**；附件为 `BirdTrace-1.0.0-rc2-public-portable-win64.zip`（`rc2` 为沿用历史构建标识）。
- [BirdTrace 1.0.0 RC1 公开版发布说明](../packaging/发布说明-1.0.0-rc-公开版.md)：下载校验值、使用前备份提醒、验收范围与已知限制。
- [1.0 最终收尾与 RC 准备报告](FINAL_1_0_RELEASE_REPORT.md)：2026-12-17 的 1.0 收尾、集成与 RC 准备记录（历史阶段报告）。
- [1.0 验收与打包原始证据归档](final_1_0_evidence/)：自动化回归、构建与包体核验输出的归档；其中 `raw/` 含打包校验与界面运行记录。
- [Sidecar 持久化一致性整改复核报告](impl_41/sidecar_consistency_fix/REVIEW_REPORT.md)：最终业务代码 `639d368` 对应整改与验证记录。

## 历史审查、整改与验收归档

这些目录和文件是开发过程中的阶段材料，主要用于追溯当时的改动、决策与验证结果，**不是当前执行任务、操作指引或现行结论**。历史报告中的提交哈希、分支名与阶段结论应结合其生成时的仓库基线理解（例如部分报告写于 1.0 收尾前后，仓库之后已继续提交并发布 RC1）。

- 阶段报告：[FINAL_POST_AUDIT_REMEDIATION_REPORT.md](FINAL_POST_AUDIT_REMEDIATION_REPORT.md)、[FINAL_CROSSCHECK_REMEDIATION_REPORT.md](FINAL_CROSSCHECK_REMEDIATION_REPORT.md)、[R1_R2_REMEDIATION_REPORT.md](R1_R2_REMEDIATION_REPORT.md)
- 产品决策记录：[PRODUCT_DECISIONS_1_0.md](PRODUCT_DECISIONS_1_0.md)、[CROSSCHECK_PRODUCT_DECISIONS.md](CROSSCHECK_PRODUCT_DECISIONS.md)、[POST_AUDIT_PRODUCT_DECISIONS.md](POST_AUDIT_PRODUCT_DECISIONS.md)
- 历史执行规格：[执行规格-41轮审查整改-2026-12-15.md](执行规格-41轮审查整改-2026-12-15.md)、[执行规格-41轮整体整改-总问题台账与整改方案-2026-12-16.md](执行规格-41轮整体整改-总问题台账与整改方案-2026-12-16.md)
- 历史审查记录：[BirdTrace-v1.0.0-test13-source-review-records.md](reviews/BirdTrace-v1.0.0-test13-source-review-records.md)
- 证据与实施归档：`impl_41/`、`post_audit_evidence/`、`post_audit_crosscheck_evidence/`、`r1r2_evidence/`、`b1/`、`prechecks/`
- README 截图：[images/](images/)

## 新文档的放置与索引规则

- 面向用户的现行文档放在仓库根目录或 `docs/` 顶层，并在本页「用户入口」或现行章节登记索引。
- 新的开发、审查、整改或验收材料按阶段归入对应历史归档目录（或新建清晰命名的子目录），不要覆盖既有证据。
- 历史证据原则上保留用于追溯；整理目录时不要为了整洁而搬移、重命名或删除历史材料。
- 本索引只登记仓库中实际存在的路径；新增或移动文档时同步更新本页。
