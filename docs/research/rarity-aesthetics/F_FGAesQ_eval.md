# F — FGAesQ 美学模型核实报告：必要性、许可与 Windows CPU 可行性

- 日期：2026-12-19
- 调查性质：只读核实 + `_tmpF` 隔离环境实测；未修改 BirdTrace 仓库、`D:\tmp2\_rc1_fix`、`D:\tmp2\birdtrace-win` 或任何项目文件；样片目录 `D:\tmp2\_rc1_fix_evidence\eval_aes\imgs\` 只读使用。
- 临时目录：`D:\tmp2\research_rarity_aesthetics\_tmpF\`（脚本在 `scripts\`，下载与仓库在 `models\`、`home\`、`FG-IAA\`，输出在 `out\`；所有 Python 运行带 `-I`）。
- 原始材料：本报告所引外部事实均附 URL；本机实测原始 JSON 位于 `_tmpF\out\`。
- **本报告不是法律意见**；许可结论按事实陈述 + 风险分析，最终分发决策需法务/维护者确认。
- 证据标签：**【已验证】**（直接抓取/实测原文或数据）、**【未实测】**（未做/无法本地验证）、**【推断】**（基于已核实事实的推论）、**【建议】**。

---

## 0. 一页结论

1. **论文与数据集本身属实**：CVPR 2026 收录（CVF OpenAccess 页码 145–155，arXiv:2603.03907，2026-03-04 提交）；作者来自西安电子科技大学；官方数据集名 **FGAesthetics**，32,217 张 / 10,028 组序列 / 44,863 对组内成对比较标注；论文方法是 CLIP ViT-B/16 视觉骨干 + DiffToken + CTAlign + RankReg，两阶段（粗粒度 AVA EMD + 细粒度相对排序）训练。**“Oral”仅见作者方（项目页/仓库 News/HF 卡）宣称，CVF 页面不标注 Oral，未由第三方独立核实。**【已验证/部分核实】
2. **三层许可全部缺失或存疑（阻断项）**：GitHub 仓库**无任何 LICENSE 文件**（当前树与完整历史均无）；HF 权重仓库**无 license 元数据/无 YAML**；CLIP 基础模型为 **OpenAI CLIP ViT-B/16**（不是 B/32、不是 L/14），CLIP **代码**为 MIT，但 **CLIP 权重**未单独声明开放许可，且 OpenAI model card 写明“研究输出、任何部署用途（商业或非商业）目前 out of scope”。按 L1–L4 框架：**L1 引用可行；L2 仅内部/本机展示可谨慎评估；L3 随包分发不可行；L4 转换/量化/裁剪后分发不可行**（“公开可下载 ≠ 授权再分发”）。【已验证/推断】
3. **Windows CPU 可以跑，但代价与坑都不小**：本机（i7-11700 / 16GB / 无 NVIDIA GPU）用 Python 3.12 + torch 2.6.0+cpu 实测成功。
   - 权重：`FGAesQ.pt` **599,232,198 B（571.5 MiB，fp32）**；OpenAI `ViT-B-16.pt` **350,837,078 B（334.6 MiB，fp16）**；另需 torch/torchvision/opencv/scikit-image 等环境（venv 1.6GB）。
   - Single 模式：5 张 1440×1920 真实鸟片各跑 3 次，**每张 0.89–1.17s（均值 ~1.02s，8 线程）**；分数 4.39–6.63（均值范围 5.04–6.57）。**但 Single 用随机 patch 选择，分数非确定**：同一张图 3 次最大极差达 **1.02 分**，两张图组内排序会在重复运行间翻转。
   - Series 模式：3 张同次拍摄鸟片（3 对）预处理+推理 **11.1–11.4s（batch=1）/ 18.1s（官方默认 batch=64 在本机反而更慢）**；单对约 3.8s（预处理 2.16s + 两次前向 0.74s）；重复运行结果完全一致（按 pair_id 固定随机种子）。3 张组总耗时（含热启动加载 3s）约 14.4s；按 O(n²) 外推 6 张组约 57s、10 张组约 2.9 分钟（推断）。
   - 对照现有 TOPIQ（ONNX fp16 140.5MB，app 现有路径）：同 5 张 **0.36–0.43s/张**、确定性、分数与既有 `scores.csv` 完全一致。
4. **必要性判断：有理论价值，但当前不构成刚需，且未被任何鸟片证据支持。** FGAesQ 的 Series 模式与“查重组内建议保留/同档排序”在任务形态上高度匹配（组内成对相对排序训练 + DiffToken 保差异），但：
   - 论文的 Natural 序列来自 SPS 手机连拍与 LSVQ 视频帧，**没有鸟类/野生动物数据**，且**论文对照表不含 TOPIQ**；
   - 在 BirdTrace 已测 659 张上，TOPIQ 与 NIMA 对用户星级 AUC 无显著差异（0.660 vs 0.663），说明用户星级不是换模型能提升的合适目标；真正该测的“查重组 pairwise / Top-1 建议保留”尚无任何模型（包括 TOPIQ）的基准数据；
   - 本地 1 个推断同组（同日/同种/同地区 3 张 r=3）实测：FGAesQ Series 排序 `01 > 03 > 02`（01 与 03 仅差 0.003，近乎并列），TOPIQ 为 `03 > 02 > 01`；无用户取舍真值，无法判定谁更好，但说明两者会给出不同“建议保留”，且 TOPIQ 全样本最高分的 r=4 图片（6.857）在 FGAesQ Single 中仅 6.49，低于该组 3 张 r=3 中的 2 张（6.54/6.57），高于 1 张（6.27）；
   - 部署成本高：Series 为 O(n²) 且 CPU 上 3 张组 11–14s；随包需 torch 级依赖（+1.6GB 环境）与 0.95GB 权重，或需要 L4 修改（无许可）转 ONNX/fp16。
5. **可行性分级：C（需更多材料）**——许可缺失是硬阻断，鸟片查重组实证为零，CPU/包体代价明确偏高。**建议：现阶段不引入**（不替换 TOPIQ、不加入安装包、不进近期路线图）；若维护者仍想保留候选，先做零成本门槛“书面许可询问”，再在获许可且维护者提供只读库导出后做最小实证（30 组 pilot → 100–200 组查重组，见 §5.2 协议）；不达标不引入。

---

## 1. 论文与数据集核实（含外部规划/GPT 说法逐项核对）

### 1.1 论文元数据【已验证】

| 项目 | 核实结果 | 证据 URL |
|---|---|---|
| 标题 | *Fine-grained Image Aesthetic Assessment: Learning Discriminative Scores from Relative Ranks*（完全一致） | https://arxiv.org/abs/2603.03907 |
| arXiv | **arXiv:2603.03907 [cs.CV]**，v1 提交 2026-03-04 10:13:27 UTC；DOI 10.48550/arXiv.2603.03907 | https://arxiv.org/abs/2603.03907 ；https://arxiv.org/html/2603.03907v1 |
| 作者 | Zhichao Yang†, Jianjie Wang†（共同一作）, Zhixianhe Zhang, Pangu Xie, Xiangfei Sheng, Pengfei Chen, Leida Li*（通讯） | 同上；https://yzc-ippl.github.io/FG-IAA/ |
| 单位 | 1. School of Artificial Intelligence, Xidian University（西安电子科技大学人工智能学院）；2. State Key Laboratory of EMIM, Xidian University | https://yzc-ippl.github.io/FG-IAA/ ；CVF 论文页 |
| 会议 | **CVPR 2026 已收录**：CVF OpenAccess CVPR 2026 论文列表可见；BibTeX `@InProceedings{Yang_2026_CVPR, ... month={June}, year={2026}, pages={145-155}}` | https://openaccess.thecvf.com/CVPR2026?day=all ；https://openaccess.thecvf.com/content/CVPR2026/html/Yang_Fine-grained_Image_Aesthetic_Assessment_Learning_Discriminative_Scores_from_Relative_Ranks_CVPR_2026_paper.html |
| Oral 是否属实 | **作者方多处宣称 Oral，未获第三方独立证实**：项目页标题栏写 “CVPR 2026 Oral 🎉”；GitHub README News 写 `[2026-04-09] ... accepted for an Oral Presentation at CVPR 2026`；HF 模型卡同文。CVF OpenAccess 页面只列论文/BibTeX，无 Oral 字段；本次未抓取到 CVPR 官方 Oral 节目单或奖项页。搜索引擎摘要称导师主页亦有发布，但未直接抓原页。→ 标注：**CVPR 收录已验证；Oral 为作者宣称，未独立核实**。 | https://yzc-ippl.github.io/FG-IAA/ ；https://github.com/yzc-ippl/FG-IAA ；https://huggingface.co/yzc002/FGAesQ |
| 项目页/仓库/HF | 均可访问；项目页https://yzc-ippl.github.io/FG-IAA/ ；代码 https://github.com/yzc-ippl/FG-IAA ；模型 https://huggingface.co/yzc002/FGAesQ ；数据集 https://huggingface.co/datasets/yzc002/FGAesthetics | 各 URL |

### 1.2 数据集核实：FGAesthetics（不是 “FG-IAA 数据集”）【已验证】

> 命名澄清：**FG-IAA** 是任务名 “Fine-grained Image Aesthetic Assessment” 的缩写，也是 GitHub 仓库名；官方数据集名是 **FGAesthetics**。外部规划称“FG-IAA 数据集”属于名称混用，实质数据对得上。

| 说法（外部规划/GPT） | 核实结果 | 证据 |
|---|---|---|
| 32,217 张图片 | **属实（精确一致）**：Table 6 总计 Rank Calibration 后 32,217 张（收集 106,632 → Series Refinement 后 32,588 → Rank Calibration 后 32,217） | arXiv HTML §3.4 与 §8.1 Table 6：https://arxiv.org/html/2603.03907v1 |
| 约 10,028 组序列 | **属实（精确一致）**：10,028 series；序列长度 2–10；总 44,863 对；平均 4.47 对/组 | 同上 §3.4、§8.1 |
| 组内成对比较排序标注 | **属实**：标注方式为 “pairwise comparisons within each series”，带 pair probability 与 rank（官方评估脚本解析 6 列：`series_id img1_idx img2_idx probability rank1 rank2`）；前置有 Series Refinement（Metrics-MLLMs-Human）与 Rank Calibration（过滤无法区分的对） | arXiv HTML §3.1–3.3、§8.2–8.3；https://github.com/yzc-ippl/FG-IAA 的 `FGAesQ_Inference/evaluate_fgaesthetics.py` |
| 三类来源 | **属实**：Natural（SPS 12,522 张/4,755 组；LSVQ 556 张/150 组）、AIGC（Pick-a-pic 3,719；Q-Eval-100K 372；Midjourney 2,599；NIGHTS 1,895）、Cropping（CPC 8,480；GAIC 2,074） | arXiv HTML §8.1 Table 6 |
| 数据集是否公开、许可 | 2026-09-29 创建 HF 数据集（最后修改 2026-12-07），gated=false，13 个 `.rar` 文件，占用 19,648,300,698 B（≈19.6GB）；README 称 2026-09-30 公开（HF + 百度网盘）；**HF API 无 license 字段、cardData 为空**（页面也显示 “Warning: empty or missing yaml metadata in repo card”）。本次未下载（只读核实，无许可且不需要）。 | https://huggingface.co/datasets/yzc002/FGAesthetics ；API https://huggingface.co/api/datasets/yzc002/FGAesthetics |

### 1.3 方法要点：如何从 relative ranks 学分数【已验证，据 arXiv HTML §4 与 Table 2】

- **骨干**：CLIP **ViT-B/16** 的视觉编码器（论文 §5.1 明确写 “visual encoder (ViT-B/16) of CLIP as the backbone”）；论文 Table 2 标 FGAesQ 参数量 **86.3M**（实测可训练参数 86,343,370，见 §3.2）。
- **DiffToken（Difference-preserved Tokenization）**：组内图片高度相似，只在有限区域有美学差异；用 32×32 patch 定位差异（相似度差异，p=0.5），差异区域保留 16×16 细粒度 token，其余区域下采样为粗 token（2 尺度 0.5/1.0），序列长度 511+1=512。
- **CTAlign（Comparative Text-assisted Alignment）**：用 GPT-4o 对组内成对图片生成“对比性文本描述”，提取 CLIP 文本 embedding，与两图视觉 embedding 之差做余弦对齐损失 `L_F_align = cos(E_v(x)-E_v(y1), E_t(T1))`；**文本只在训练用，推理只用图像编码器**。
- **RankReg（Rank-aware Regression）**：回归头输出 10 个 logits → softmax → 对 1..10 取期望得到绝对分；对组内每对用 Bradley-Terry 把分数差变成胜率 `P(x≻y1)=e^Sx/(e^Sx+e^Sy1)`，再用 **ListMLE** 对齐人工组内排序。
- **两阶段训练**：先粗粒度数据（AVA）用 EMD 损失预训练 3 epochs；再粗/细交替联合训练 7 epochs（细粒度 loss = λ L_F_align + L_F_RR，λ=10；粗粒度 loss = L_C_EMD），A800 GPU 训练。
- **论文报告结果（FGAesthetics，Table 2）**：
  - FGAesQ（w DiffToken）：Natural Pair Acc/F1 0.779/0.779，Series s-Acc/s-SRCC 0.753/0.729；AIGC 0.709/0.707，0.561/0.482；Cropping 0.774/0.773，0.488/0.590；AVA SRCC/PLCC 0.770/0.781。
  - FGAesQ（w/o DiffToken，推理时不作参考图对比）：Natural 0.773/0.773，0.720/0.664；AIGC 0.688/0.686，0.517/0.442；Cropping 0.764/0.763，0.483/0.537。
  - 对比基线为 NIMA、MLSP、MUSIQ、TANet、VILA、Charm、Q-Align、UNIAA、RealQA 等；**对照表中没有 TOPIQ-IAA**。
- **论文局限性（原文 §11）**：依赖人工细粒度标注（扩展性/主观偏差）；无法给出可操作的解释反馈。

---

## 2. 仓库 / 权重 / 许可核实

### 2.1 仓库与权重文件【已验证】

| 项目 | 核实结果 |
|---|---|
| 仓库 | https://github.com/yzc-ippl/FG-IAA ；latest commit `7ca11ef980237ad2bba4cffd78c6512834681b8f`（2026-12-07 12:18:22 +0800 “Update README.md”）；初始 commit 2026-02-24；tag `v1.0`。 |
| 仓库内容 | 7 个代码文件共 2,097 行（`inference_single.py` 218、`inference_series.py` 314、`evaluate_fgaesthetics.py` 505、`utils/FGAesQ.py` 122、`utils/DiffToken.py` 556、`utils/data_utils.py` 382、`requirements.txt`）；加 README 与 1 张图。无 LICENSE / COPYING 文件（当前树、完整 git 历史、raw URL 均 404）。 |
| 代码许可证 | **未声明**（无 LICENSE 文件；README 无 license 段落）。按著作权默认规则 = 保留所有权利（all rights reserved）；GitHub 公开可见/可 fork 仅受 GitHub ToS 平台内条款约束，**不构成随 BirdTrace 再分发或修改的授权**。 |
| HF 模型仓库 | https://huggingface.co/yzc002/FGAesQ ；创建 2026-04-10，gated=false；文件：`.gitattributes`、`FGAesQ.pt`（**599,232,198 B**）、`FGAesthetics+Q.png`、`README.md`；HF API `license: None`、`cardData: None`、tags 仅 `arxiv:2603.03907`、`region:us`；页面显示 “empty or missing yaml metadata in repo card”。 |
| 权重许可证 | **未声明**（无 license 字段、模型卡无许可声明）。代码没许可 + 权重也没许可，两层均不可再分发。 |
| FGAesQ.pt 内容与哈希 | SHA-256 `7249cd7066aae7067258cc28d13fef1a369693e557c2fd9ac172edfaebd1af65`；fp32；459 个 key，与 `FGAesQ` 模型定义 state_dict **完全对齐（missing=0, unexpected=0）**；**包含完整 OpenAI CLIP 权重**（文本塔 63,428,097 参数 + 视觉塔 86,192,640 参数 + iqa_head 148,426 + scale_embedding 1,536 + mask_token 768；去重后合计 149,771,467 参数）。推理实际只用视觉塔+头（可训练参数 86,343,370，与论文 86.3M 一致）。 |
| 权重体积含义 | 文件 571.5 MiB：其中约 63.4M 参数（文本塔，~42% 参数）推理时不用，但随权重一起分发（除非做裁剪/转换，属 L4 修改且目前无许可）。 |

### 2.2 CLIP 基础模型核实【已验证】

| 项目 | 核实结果 |
|---|---|
| 是哪个 CLIP | **OpenAI CLIP ViT-B/16**（`FGAesQ.py:17` 硬编码 `clip.load("ViT-B/16", device='cpu')`）；非 ViT-B/32，非 ViT-L/14。 |
| CLIP 代码许可 | OpenAI CLIP 仓库 LICENSE = **MIT License**（Copyright (c) 2021 OpenAI）→ 与 AGPL-3.0 兼容（保留版权与许可声明即可）。https://github.com/openai/CLIP/blob/main/LICENSE |
| CLIP 权重许可 | **未单独声明开放许可**：HF `openai/clip-vit-base-patch16` API `license=None`；OpenAI 官方 model card（https://github.com/openai/CLIP/blob/main/model-card.md ）写明：“The model is intended as a research output for research communities.” “Any deployed use case of the model - whether commercial or not - is currently out of scope.” 且训练数据不公开。→ 权重再分发/部署存在明确不确定性。 |
| CLIP 权重文件与体积 | 官方 `clip.load` 下载 `ViT-B-16.pt`：URL https://openaipublic.azureedge.net/clip/models/5806e77cd80f8b59890b7e101eabd078d9fb84e6937f9e85e4ecb61988df416f/ViT-B-16.pt ，**350,837,078 B（334.6 MiB，fp16）**；SHA-256 `5806e77c...416f`（与 URL 中哈希一致）。HF 同模型 `pytorch_model.bin` 为 fp32 598,641,023 B。 |
| 运行时是否必须下载 CLIP | 官方 `FGAesQ.__init__` 总会调用 `clip.load("ViT-B/16")`（默认缓存 `~/.cache/clip`），若本地无缓存会从 OpenAI CDN 下载 335MB；README 期望目录列了 `utils/clip_vit_base_16_224.pt`，但仓库里没有该文件、代码也未引用它。由于 FGAesQ.pt 已包含完整 CLIP 权重，理论上可离线构造（需改代码，属修改/再分发问题）。本次实测：预先把 `ViT-B-16.pt` 放到隔离 `HOME/.cache/clip/`，离线加载成功。 |

### 2.3 依赖与用法核实（官方代码/README）【已验证】

- **requirements.txt 固定版本**：`torch==2.6.0`、`torchvision==0.21.0`、`pillow==11.2.1`、`clip @ git+https://github.com/openai/CLIP.git@dcba3cb2e2827b402d2701e7e1c7d9fed8a20ef1`、`opencv-python==4.11.0.86`、`scikit-image==0.25.2`、`numpy==2.0.1`、`tqdm==4.67.1`、`matplotlib`。**不使用 transformers**。`evaluate_fgaesthetics.py` 另 import `scipy`、`sklearn`，但 requirements 未列（只影响自带评估脚本，不影响推理）。
- **Single 模式（`inference_single.py`）**：
  - 输入：单张图片路径或文件夹（支持 `jpg/jpeg/png/bmp/webp`；文件夹模式输出排序 txt）。
  - 输出：1–10 美学分（10 桶 softmax 期望）；示例格式 ` 1. photo_A.jpg  0.872314`。
  - 预处理：`DiffToken(patch_selection='random')`，**不做参考图对比**；大于 512 token 的图走多尺度随机 patch 选择，因此**每次运行有随机性**。
  - 配置：`DEVICE="cuda"`、`BATCH_SIZE=128`，但代码 `torch.device(device if torch.cuda.is_available() else 'cpu')` 自动回退 CPU，不是 CUDA-only。
- **Series 模式（`inference_series.py`）**：
  - 输入：根目录下每个子目录一组，文件名格式 `{series_id}-{index}.jpg`（有效扩展名仅 `.jpg/.jpeg/.png`，**不含 `.webp`**，需要转格式）；也可单目录作为一组。
  - 输出：每组一个 `{series_id}_result.txt`，含 `Ranking`、`Scores`、`Order`（从高到低）。
  - 流程：对组内所有 `C(n,2)` 对做 `process_similarity_pair`（两图对齐、SSIM 逐 patch 差异定位、细/粗 token 选择，按 `pair_id` 固定随机种子）；每对分别前向得到两图分数；每图取所有涉及它的对的平均分；**组内 ≥4 张时再做启发式收缩**（count==1: 0.3×raw+0.7×组均值；count==2: 0.7×raw+0.3×组均值；否则 0.9×raw+0.1×组均值）；按调整后分数排序。该收缩规则 README 未说明，属官方推理脚本工程启发式。
  - 配置：`DEVICE="cuda:0"`、`BATCH_SIZE=64`、`MAX_SIZE=2048`（README 注释），但代码里**未使用 MAX_SIZE**；CPU 自动回退。
- **官方评估脚本 `evaluate_fgaesthetics.py`**：解析 6 列配对标注，复用官方 `inference_series` 的预处理/推理/聚合/置信调整，算 pair Acc/F1、series best accuracy、series SRCC；默认测试文件路径是作者机器 `/workspace/wjj/...`（需自行替换）。

### 2.4 对照 v1.1 的 L1–L4 框架（许可分析）【推断，非法律意见】

> v1.1 原始 L1-L4（`D_label_license_matrix.md:6-9`）：L1 引用；L2 在软件 UI 中展示标签值；L3 把数据作为文件/表随安装包或开源仓库分发；L4 提取/重组/转换格式后随包分发。本报告把模型代码/权重/CLIP 权重视为同类“第三方资产”套用该框架。

| 层级 | 具体落点（FGAesQ） | 结论 |
|---|---|---|
| **L1 引用** | 在文档/说明中引用论文（arXiv:2603.03907）、CVPR 2026、项目页/仓库链接、作者单位 | **可行**；学术引用与链接不需要授权。 |
| **L2 UI 显示 / 内部评估** | 仅在内部开发机（不随包、不公开仓库）下载权重跑推理，算分用于研究/报告；或在本地软件 UI 显示由用户自行获取的模型输出 | **内部评估：实际风险较低但非零**（下载受 HF/OpenAI 站点条款及模型卡“研究/research output、deployment out of scope”约束；权重无许可，严谨做法是先向作者与 OpenAI 条款确认）。**若产品要随包内置权重**，则直接落入 L3/L4，不适用 L2。 |
| **L3 随包分发** | 把 `FGAesQ_Inference/*` 代码 + `FGAesQ.pt` 原样复制进安装包/开源仓库（类似当前 TOPIQ 的打包模式） | **不可行**：代码无许可（保留所有权利）；FGAesQ.pt 无许可；FGAesQ.pt 内含 OpenAI CLIP 派生权重（CLIP 权重无明确许可 + model card 称部署 out of scope）。公开 GitHub/HF 可下载不等于授权复制进 BirdTrace 分发包或开源仓库。 |
| **L4 修改转换后分发** | 转为 ONNX/fp16、裁剪掉文本塔（599MB→约 173MB fp16）、改写 DiffToken 预处理/复现、重新打包后分发 | **不可行**：无许可时连修改/演绎都无授权；转换格式、量化、裁剪不消除版权；若将来代码获 MIT/Apache，仍需权重许可覆盖衍生格式与 CLIP 权重再分发。 |

**与 BirdTrace AGPL-3.0 分发的关系【推断/建议】**

1. **AGPL-3.0 不“覆盖”也不“治愈”第三方权重**：BirdTrace 以 AGPL-3.0 发布自身代码时，随包内置的第三方模型必须有明确可再分发许可，并在 `NOTICE.md`/licenses 中切割声明（不宣称模型也受 AGPL）。当前 TOPIQ 是 CC BY-NC-SA 4.0（见 C 报告）；FGAesQ **连许可都没有**，比 TOPIQ 更糟。
2. **兼容性判断**：
   - FGAesQ 代码/权重当前无许可 → **与任何开源分发（包括 AGPL）不兼容**（无权分发）。
   - 若作者未来给出 **MIT / Apache-2.0 / CC BY 4.0**（代码+权重均明确覆盖，且确认 CLIP 权重再分发）→ 与 AGPL-3.0 兼容，可做 L3/L4（保留署名与许可文本，模型作为独立组件声明）。
   - 若像 TOPIQ 那样给 **CC BY-NC-SA 4.0** → 非商业条款与 AGPL 允许商业使用不兼容；BirdTrace 自身非商业免费分发勉强满足 NC，但下游用户商业使用受限，不能称作纯 AGPL 开源组合，需法务确认 + 随包声明；若 BirdTrace 未来商业化则不可用。
   - **CLIP 权重**：代码 MIT ≠ 权重 MIT；OpenAI model card 把任何部署用途（含非商业）列为 out of scope，且训练数据未公开。即便作者授权，CLIP 权重再分发与“部署”条款仍是残余风险，需在许可询问中一并确认（或改问 OpenAI/法务）。
3. **“公开下载 ≠ 授权再分发”的具体落点**：
   - arXiv/CVF 论文许可只覆盖论文文本/图表，**不覆盖代码与权重**；CVPR 版权归 IEEE/CVF。
   - GitHub 仓库无 LICENSE：公开可 clone/fork（GitHub ToS 平台内）≠ 可复制进 BirdTrace 源码仓库或安装包。
   - HF 模型 `gated=false`、单文件可直接下载：下载动作本身不代表获得版权许可；HF 页面明确缺 YAML/license 元数据（`license: None`）。
   - HF 数据集 FGAesthetics 同样无 license；本次未下载其 19.6GB 文件；若未来想用来微调/建验证集，需另行解决数据许可。

---

## 3. 本机实测结果

### 3.1 环境与下载清单【已验证】

| 项目 | 值 |
|---|---|
| 机器 | Windows 11 (10.0.26200) x64；CPU 11th Gen Intel Core i7-11700 @ 2.50GHz（8 核 16 线程）；RAM 15.7GB；**无 NVIDIA GPU**（`nvidia-smi` 不存在） |
| Python 环境 | dev 机默认 Python 3.14.6 无 torch 2.6 轮子；用 uv 0.12.3 装 Python 3.12.12 建 venv 于 `_tmpF\venv`（1.6GB）；`torch 2.6.0+cpu`、`torchvision 0.21.0+cpu`（从 `download.pytorch.org/whl/cpu` 装 CPU 轮子，未装 CUDA 版）、`pillow 11.2.1`、`numpy 2.0.1`、`opencv-python 4.11.0.86`、`scikit-image 0.25.2`、`scipy 1.18.1`、`matplotlib 3.11.2`、`tqdm 4.67.1`、`clip 1.0`（openai/CLIP commit `dcba3cb`，用 `--no-deps` 安装避免 uv 重解析 numpy）。`torch.cuda.is_available()==False`。 |
| 网络/下载 | 全部走代理 `-x http://127.0.0.1:7897`；`FGAesQ.pt` 599,232,198 B + `ViT-B-16.pt` 350,837,078 B = **950,069,276 B（906 MiB）**；加 Python 轮子约数百 MB，**总下载约 1.3GB，远低于 5GB 中止线**。`_tmpF` 总占用 2.5GB（venv 1.6GB、models 572MiB、home 335MiB、仓库 4MB、测试输入 6.5MB）。 |
| 运行方式 | 所有 Python 以 `-I` 运行；`HOME`/`USERPROFILE` 重定向到 `_tmpF\home` 使 CLIP 缓存落盘在隔离目录；`TORCH_THREADS=8`。官方 `FGAesQ_Inference` 代码与 `utils` 原样 import（未改仓库文件）。 |
| 隔离文件 | 权重：`_tmpF\models\FGAesQ.pt`、`_tmpF\home\.cache\clip\ViT-B-16.pt`；脚本：`_tmpF\scripts\{inspect_ckpt,inspect_ckpt2,run_single,run_series,prepare_series,topiq_score,bench_breakdown}.py`；结果：`_tmpF\out\{single_results,series_results,series_results_run2,series_results_b64,topiq_results,ckpt_breakdown,breakdown,series_mapping}.json`；Series 输入由只读 webp 无损失转 PNG 到 `_tmpF\series_input\900001\`。 |

### 3.2 权重/模型核实实测【已验证】

- `FGAesQ.pt` 加载：459 个 tensor key，全部 `torch.float32`；unique storage 310 个，unique 参数 149,771,467；与 `FGAesQ` 模型 state_dict 完全匹配（missing=0, unexpected=0）；`requires_grad=True` 的可训练参数 **86,343,370（86.34M）**，与论文 86.3M 一致。构成：CLIP 视觉塔 85,799,424 + proj 393,216 + 文本塔等 63,428,097 + iqa_head 148,426 + scale_embedding 1,536 + mask_token 768。
- 实测冷加载（首次，磁盘冷+OS 缓存冷）**35.3s**；热加载 **3.0–3.5s**（`clip.load`+`torch.load` 599MB）。

### 3.3 Single 模式实测（5 张真实鸟片，各 3 次）【已验证】

样本：3 张来自同一次拍摄的推断同组（见 3.4），另加 TOPIQ 最高分 r=4 一张与最低分 r=0 一张。每次调用官方 `predict_single_image`（随机 patch 选择）。

| 标签 | 文件（`eval_aes\imgs`） | 用户星级 | TOPIQ 分 | FGAesQ 3 次分数 | 均值 | 极差（max-min） | 单张耗时均值 |
|---|---|---|---|---|---|---|---|
| series_1a5d | `1a5d...e8b.1920.webp` | 3 | 6.245510 | 6.632 / 6.501 / 6.485 | **6.5394** | 0.1468 | 0.917s |
| series_59da | `59daf2...5d07.1920.webp` | 3 | 6.409109 | 6.243 / 6.337 / 6.232 | **6.2708** | 0.1045 | 1.111s |
| series_962c | `962cd5...46cd.1920.webp` | 3 | 6.702102 | 6.581 / 6.504 / 6.631 | **6.5721** | 0.1267 | 0.994s |
| high_0ecc_r4 | `0eccfe...c583.1920.webp` | 4 | 6.857251 | 6.512 / 6.511 / 6.453 | **6.4917** | 0.0594 | 1.015s |
| low_b5af_r0 | `b5af0f...65df.1920.webp` | 0 | 4.829086 | 5.317 / 4.386 / 5.406 | **5.0362** | **1.0198** | 1.044s |

- 耗时：模型加载后 warmup 4.87s（首次 kernel 初始化）；稳态 **0.89–1.17s/张**（均值 1.02s，含解码+预处理+前向）；拆分单次：预处理 0.437s + 前向 0.358s（512 token，8 线程）。
- 分数范围：全部 15 次运行 4.386–6.632；均值范围 5.04–6.57（1–10 量表，实测鸟片落在窄区间）。
- **非确定性**：同一张图重复运行分数可变；低分 r=0 图极差 1.02 分；三张同组图的单次排序会在运行间翻转（1a5d 与 962c 三次结果分别为 01>03、03>01、03>01）。**Single 模式不适合作为稳定排序键或对照模型直接使用**（若用需多次平均并报告方差）。
- 与 TOPIQ 对比：TOPIQ 最高分 r=4（6.857）在 FGAesQ Single 6.49，低于 3 张 r=3 图的 6.54/6.57；TOPIQ 最低分 r=0（4.829）在 FGAesQ 5.04 仍最低（方向一致）。说明若替换 Single 绝对分，同档排序会明显重排；无用户星级证据支持这种重排更好。

### 3.4 Series 模式实测（同一推断查重组 3 张）【已验证】

- **分组说明**：`eval_aes` 样片目录无查重组/连拍组标签（`sample.csv` 只有 h,r；`gallery.js.live` 无 group 字段）；本报告从 sample 中按 `日期+鸟种code+地区` 元数据找到真实同次拍摄候选，取 3 张同组图片：`2026-12-10 / comkin1 / 中国·北京`，均为 r=3、1440×1920（文件名见上表）。这是**推断的连拍/同次组**，不是 App 查重组的真值（无用户保留/淘汰标签）。
- 为绕过 Series 只接受 `.jpg/.jpeg/.png` 的限制，将 3 张 webp 无损失转 PNG 到 `_tmpF\series_input\900001\900001-01/02/03.png`（像素不变）。
- **输出（两次独立运行完全一致，确定性）**：
  - `Ranking: 900001-01.png  900001-03.png  900001-02.png`
  - `Scores: 6.5527  6.5497  6.2972`
  - `Order: 900001-01.png > 900001-03.png > 900001-02.png`
  - 原始配对分数：img1 `[6.54223, 6.56307]` 均值 6.55265；img2 `[6.21306, 6.38144]` 均值 6.29725；img3 `[6.59592, 6.50343]` 均值 6.54967。（3 张组不触发 ≥4 张的置信调整；`01` 与 `03` 仅差 0.003，实质接近并列。）
- **耗时**：模型热加载 3.0–3.5s；3 对评估 **11.4s（batch=1，首次）/ 11.1s（重复）**；按官方默认 `BATCH_SIZE=64` 反而 **18.1s**（本机 CPU 上大 batch 无收益且更慢）；总墙钟（含加载）约 14.4s。拆分单对：**预处理 2.157s + 两次前向 0.741s ≈ 2.9s**，端到端每对 3.7–3.8s。
- **扩展性（推断）**：Series 需对组内所有两两组合做差异预处理+两次前向：3 张 3 对 11–14s；6 张 15 对约 57s；10 张 45 对约 2.9 分钟（按每对 3.8s 线性外推）。对交互式“建议保留”弹窗来说偏慢；只能后台异步或限制组大小。

### 3.5 TOPIQ 对照（现有 ONNX 路径，同 5 张）【已验证】

- 用 `D:\tmp2\_impl_41\.venv`（onnxruntime CPU）只读调用 `D:\tmp2\_rc1_fix\app\ai\aesthetic.py` 的 `AestheticScorer.score_file`（模型 `assets/models/AestheticTOPIQ_fp16.onnx`，140,472,297 B，SHA-256 见 C 报告 `305b6c8b...6adb1`），每张 3 次：
  - 1a5d **6.245510**（0.433s）、59da **6.409109**（0.384s）、962c **6.702102**（0.377s）、0ecc **6.857251**（0.389s）、b5af **4.829086**（0.365s）；3 次结果逐位相同（与 `scores.csv` 完全一致），确定性。
  - 3 张同组排序：**962c(03) > 59da(02) > 1a5d(01)**；FGAesQ Series 为 **1a5d(01) > 962c(03) > 59da(02)**。两者都把 59da 排在 962c 之后，但 01 与 03 相对顺序相反、59da 与 01 位置相反；无真值不能判优。

### 3.6 实测中发现的工程/兼容性坑【已验证】

1. **Python 版本**：requirements 固定 `torch==2.6.0`，无 Python 3.14 轮子（开发机默认 3.14）；需另装 Python ≤3.13（本次用 Python 3.12.12）。
2. **OpenAI CLIP 下载**：`FGAesQ.__init__` 无论是否需要都会 `clip.load("ViT-B/16")`；离线/便携环境必须先预置 `~/.cache/clip/ViT-B-16.pt`（335MB）或改代码；README 期望的 `utils/clip_vit_base_16_224.pt` 在仓库中不存在且代码不引用。
3. **依赖体积**：官方 `pip install -r requirements.txt` 未限定 CPU 版 torch；在无 GPU 的 Windows 上用默认 PyPI 会拉 CUDA 版 torch + NVIDIA 库（数 GB 级），本次显式用 PyTorch CPU index 才把 wheel 压到 196.9MiB / venv 1.6GB。
4. **Series 输入限制**：`valid_extensions` 仅 jpg/jpeg/png，不认 `.webp`；Single 认 webp。
5. **README 与代码不一致**：Series 的 `MAX_SIZE=2048` 未在代码中使用；README 目录列出的 `clip_vit_base_16_224.pt` 不存在；`weighted=True` 参数未参与 `apply_confidence_adjustment`；≥4 张组的置信收缩规则未文档化。
6. **加载/健壮性**：`load_model` 用 `strict=False`（本权重实测 key 完全匹配）；推理脚本 `get_image_files` 异常时 `return self.__getitem__(0)` 会把失败图片静默换成第一张，存在数据污染风险（仅代码审阅，未触发）。
7. **评估脚本依赖不全**：`evaluate_fgaesthetics.py` 需要 `scipy`、`scikit-learn`，不在 requirements.txt。
8. **Single 随机性**：见 3.3；不适合作为可复现指标，除非固定种子或多次平均。

---

## 4. 必要性论证

### 4.1 产品边界与现状基线（来自现有已核实研究）

- **已拍板边界**：美学分只作为「星级同档内排序键」（`mark_tier_sql` 等）、连拍封面=组内美学最高、查重/连拍对话框「建议保留」按 星级→美学→时间 排序；**不新增全库美学排序/筛选 UI、不设硬阈值、不自动淘汰**（`ROADMAP_INTEGRATED_V1.md:12,24,57-59`；`P_product_design.md:93-95,138-146`；`B_aesthetics_report.md:399-410`）。
- **现有 TOPIQ 表现**：659 张已发布样片（r≥4 vs r≤3）AUC = **0.660** [0.618, 0.703]；轻量 NIMA AUC = **0.663** [0.621, 0.702]，配对差 +0.003，95% CI 跨 0 → **用户星级区分力弱且两模型无显著差异**；TOPIQ 在鸟片上 4.83–6.86，256 压缩档掉 1.43 分；行为/记录照（如 5 星衔鱼照）被排到 r≥4 末尾（`AES_THRESHOLD_EVAL.md`；`B_aesthetics_report.md:284-293`）。
- **既有结论**：换模型以提高“用户星级 AUC”缺乏依据；连拍组 pairwise 验证仍待补（需要维护者提供含未发布/废片的完整库只读导出）；门槛为「查重组 pairwise 95% CI 下限 >0.55 且相对现有规则 Δ>0（或至少 +3–5pp）」，若 ≈0.5 应讨论减少美学使用面而非换模型（`B_aesthetics_report.md:348,369-371,410,479-481`；`ROADMAP_INTEGRATED_V1.md:58`）。

### 4.2 Series 模式与查重组场景的匹配度

**匹配点（理论优势明确）【已验证/推断】**

1. **训练目标与产品场景同构**：FGAesthetics 是组内成对相对排序标注（44,863 对），FGAesQ 用 Bradley-Terry + ListMLE 直接优化组内排序；Series 推理对组内所有两两对算分并平均，输出就是组内排序/最高分“建议保留”。这正是 BirdTrace 查重组“建议保留”和同档排序要的信号，而 TOPIQ-IAA 是在 AVA 绝对 MOS 上训练的粗粒度评分器，组内排序只能由两张绝对分相减得到。
2. **DiffToken 针对“相似图中的细微差异”**：保留差异区域高分辨率 token、压缩相同区域，天然对应连拍/微调构图组；论文 Natural 序列来自 SPS 连拍与 LSVQ 视频帧，论文报告 Natural pair Acc 0.779、series s-Acc 0.753、s-SRCC 0.729，显著高于 NIMA（pair Acc 0.589、s-SRCC 0.137）、MUSIQ、Charm 等；“w/o DiffToken” 也有 s-Acc 0.720 / s-SRCC 0.664。
3. **本地实测证明可运行、Series 输出可复现**：Series 按 pair_id 固定种子，两次运行完全一致（3.4 节）；输出结构直接对应“组内排序 + 最高分建议保留”。

**不匹配/风险点【已验证/推断】**

1. **领域不匹配**：训练数据为手机/通用自然连拍（SPS/LSVQ）、AIGC（约 30% 图片）与 Cropping（约 33% 图片）；**无鸟类/野生动物长焦、小主体、浅景深、行为照数据**。论文 Limitations 也承认依赖人工细粒度标注、存在主观偏差、无解释反馈。
2. **论文没有 TOPIQ 基线**：Table 2 的对照方法不含 TOPIQ-IAA；不能把 FGAesQ 对 NIMA 的大幅领先外推为对 TOPIQ 的领先（TOPIQ 在通用 IAA 上比 NIMA 强很多，AVA SRCC 0.736 vs 0.609）。跨论文口径不可直接比较。
3. **产品关注的“保持/淘汰”不等于纯美学**：BirdTrace 用户星级/取舍含记录价值、鸟种/行为、清晰度/姿态等；TOPIQ 已证实看不见记录价值；FGAesQ 训练目标是通用美学排序，同样没有鸟种/行为语义，且没有证据表明它的组内排序与用户“建议保留”一致。本地 5 张实测中，TOPIQ 全样本最高分的 r=4 图（6.857）在 FGAesQ Single 为 6.49，低于该组 r=3 中的 2 张（6.54/6.57）、高于 1 张（6.27）；虽然 n 太小不能下结论，但说明排序差异确实存在且未必更贴用户。
4. **效率/部署不匹配**：
   - 耗时：TOPIQ app 路径 0.36–0.43s/张、单模型 140MB ONNX + onnxruntime，全库 659 张可秒级/分钟级批量；FGAesQ Series 单对 3.8s、3 张组 11–14s、6 张组约 57s、10 张组约 2.9min（推断）；Single 1s/张但随机不稳定。
   - 体积/依赖：FGAesQ.pt 599MB + CLIP ViT-B/16 335MB + torch/torchvision/opencv/skimage 环境 1.6GB（CPU 轮子；若按 requirements 默认安装 CUDA 版更大），且当前 BirdTrace 美学栈只依赖 onnxruntime；直接随包是量级跳变。
   - 若为减小体积转 ONNX/fp16/裁文本塔：一方面属 L4 修改（当前无许可），另一方面 DiffToken 预处理用 PIL/torchvision/skimage+numpy 动态选 patch，ONNX 化仍保留 Python 预处理（预处理占 Single 0.44s / Series 单对 2.16s），不能一键消除复杂度。
5. **数值行为风险**：Single 非确定（同图极差可达 1.02）；Series 的每图分数依赖“与谁配对”（pair reference 不同分数不同，见 raw_values 01 在 01-02 对 6.542 与 01-03 对 6.563 不同），且只有 ≥4 张才做未文档化的置信收缩，可能引入额外排序偏差；01 与 03 仅差 0.003，处于数值噪声量级。
6. **绝对分不可迁移**：FGAesQ 输出 1–10 期望分，但鸟片实测均值 5.04–6.57，与 TOPIQ 4.83–6.86 不同标尺；若替换 TOPIQ，所有既有 `aesthetic` 值需整体重算（ROADMAP 要求 model_version 迁移），且有已有 TOPIQ 用户数据/阈值逻辑受影响。

### 4.3 相对现有 TOPIQ 同档排序的理论增益

- **理论上**：TOPIQ 为 AVA 粗粒度绝对评分，训练目标不含“同组细粒度相对顺序”，其组内排序是绝对分的副产品，且 384×384 直接拉伸会丢失细节；FGAesQ 用组内相对排序（ListMLE/Bradley-Terry）+ DiffToken 显式保留相似图差异，理论上对“同一次拍摄、仅姿态/清晰度/构图微差”的组内排序应有增益；论文在通用 Natural 连拍/视频序列上相对 NIMA 等粗粒度模型的大幅提升支持这个机制假设（【推断】）。
- **但可预期幅度未知且可能被抵消**：鸟片与训练域差异、TOPIQ 本身不是 NIMA 弱基线、用户保留标准含非美学因素、Series 的参考依赖与启发式收缩；在没有任何鸟片查重组 pairwise 数据前，无法量化增益，也无法判断是否超过简单规则（星级→清晰度→时间）或 TOPIQ。现有研究反复强调：如果 AI 排序相对简单规则 Δ≈0，应减少美学使用面而非换模型（`B_aesthetics_report.md:410,481`）。

### 4.4 证据缺口清单（影响决策的）

| 缺口 | 现状 | 对必要性的影响 |
|---|---|---|
| ① 许可（代码/权重/CLIP 权重） | 全部未声明/存疑 | **硬阻断**：不能 L3/L4 随包；不能进公开仓库/发布包；只能内部研究。 |
| ② 真实鸟片查重组 pairwise / Top-1 vs TOPIQ | **零**（本次仅 1 个推断 3 张组，无用户保留/淘汰标签；因 webp 转 PNG 且无分组真值，仅作 smoke test） | 无法证明比现状好；不能立项。 |
| ③ 鸟类领域泛化 | 无鸟/野生动物评测；论文无 TOPIQ 对照 | 论文优势不能直接移植。 |
| ④ CPU 时延与包体可接受度 | 本机测：Series 3 张组 11–14s、6 张组外推 ~57s；Single ~1s/张；权重 0.95GB、环境 1.6GB | 即使精度好，交互体验/便携包体需产品取舍；需确认目标机器与后台运行策略。 |
| ⑤ 离线打包/改代码必要性 | 需改代码/预置 CLIP 缓存、Python 3.12、限制 webp、可能 ONNX 化 | 增加维护成本，且改代码/转换当前无许可。 |
| ⑥ 稳定性 | Single 非确定（极差 1.02）；Series 参考依赖 | 若不做多次平均/固定候选对策略，评分不可复现。 |

---

## 5. 可行性分级与明确建议

### 5.1 分级

- A 现有证据可引入
- B 需最小补充实证
- C 需更多材料
- D 不建议

**本项目分级：C（需更多材料；当前不引入）【建议】**

理由（按权重排序）：

1. **许可材料缺失（一票否决级）**：代码、FGAesQ 权重均无任何 LICENSE；CLIP 权重无明确开放许可且 model card 把部署排除在 intended use 外 → 无法合规随包/开源分发（L3/L4 不可行）；无书面授权前连内部使用也应限制在隔离研究目录。
2. **必要性证据缺失**：没有真实鸟片查重组 pairwise/Top-1 实证；论文无 TOPIQ 对照且无鸟类数据；本地 1 组 smoke test 显示与 TOPIQ 排序有分歧但无真值，且 Single 不稳定。
3. **工程代价明确偏高**：CPU 单张 ~1s、Series 3 张组 ~11–14s、6 张组外推 ~57s；权重 0.95GB + 依赖 1.6GB，远超现有 140MB ONNX/onnxruntime 栈；若考虑 ONNX/fp16/裁剪则落入无许可的 L4 修改。
4. 不直接判 D 的原因：Series 与查重组场景任务同构、论文经 CVPR 2026 同行评审且方法可信，如果许可解决且鸟片查重组实证显著优于 TOPIQ/简单规则，它仍是合理的候选（尤其“组内相对排序”思路）；但当前阶段它达不到实施门槛。

### 5.2 明确建议【建议】

**决策：现阶段不引入 FGAesQ。** 不替换 TOPIQ、不将任何代码/权重放入 BirdTrace 仓库或安装包、不新增 UI/排序/筛选；已签 FINAL 的 T1/T2 不受影响；路线图中 FGAesQ 保持“候选—待核实”，不进入下一重大更新实施。

若维护者仍希望保留/推进该候选，按以下**最小前置顺序**（两步都通过才谈引入）：

#### 第 1 步（零代码、零分发）：书面许可询问

- 对象：通讯作者 Leida Li（西安电子科技大学人工智能学院）/ 一作 Zhichao Yang、Jianjie Wang（可通过 GitHub Issue、HF 模型讨论区、项目页联系；论文/页面未公开邮箱，本次未抓取到）。
- 询问清单：
  1. 推理代码（GitHub 仓库）能否以 **MIT / Apache-2.0** 或至少允许随非商业开源软件分发的许可发布？
  2. `FGAesQ.pt` 权重能否以明确许可（首选 MIT/Apache-2.0/CC BY 4.0；若仅 CC BY-NC-SA 4.0 请明确）再分发及用于本地推理？
  3. 权重包含 OpenAI CLIP ViT-B/16 全部参数（文本+视觉），作者是否已获 CLIP 权重再分发/衍生许可？是否允许转为 ONNX/fp16/裁剪文本塔（L4）？
  4. 是否允许内部基准评估（不公开权重）？若不允，立即停止一切下载/测试。
- 在获得**书面答复且明确允许**前：不向 BirdTrace 仓库/安装包/CI 添加任何 FGAesQ 文件；不公开分享 `_tmpF` 权重；对外只做 L1 引用。若答复为“无许可/仅研究不可再分发”→ 结论直接改为 **D 不建议**，后续不再投入。

#### 第 2 步（仅在许可通过且维护者提供只读库导出后）：最小鸟片实证

- **目的**：只回答一个问题——在真实鸟片查重组内，FGAesQ Series 的排序/建议保留是否显著优于现有 TOPIQ 和简单规则（而不是重复论文通用 benchmark）。
- **样本协议**：
  - 从维护者提供的**完整库只读导出**（含废片/未发布/0 星）抽取 **30 组 pilot**（若初步信号正向且维护者愿意，再扩到 **100–200 组**）；每组 2–6 张（建议 3–5 张，避免 O(n²) 太慢），优先选有明确用户取舍（pick=keep vs reject、星级差、作品集入选 vs 未入选）的组；无明确取舍的组不纳入主指标，可单独做探索性。
  - 覆盖与分层：不同鸟种/拍摄场景/组大小/是否有行为照；同组图片统一转 PNG（Series 不支持 webp）；记录每组哈希、用户标签来源、原星级、TOPIQ 分、清晰度（如 Laplacian 方差）与时间。
  - 基线：现有 TOPIQ（app 当前 `AestheticScorer.score_file` ONNX，逐张排序）+ 简单规则 2–3 个（星级→TOPIQ→时间；仅清晰度→TOPIQ；仅星级/时间）。
  - 待测：FGAesQ Series 官方 `inference_series.py`（CPU，`batch_size` 实测用 1 更优；记录每组耗时/峰值内存）；**不要用 Single 随机分做评估**，如必须测 Single 则每图 5 次取均值并报告极差。
- **指标与判定门槛（沿用 v1.1/ROADMAP）**：
  - 主指标：组内 **pairwise accuracy**（每组随机抽 keep vs reject 对，重复 1000 次取平均）、**Top-1 建议保留命中率**（模型最高分是否=用户保留）；若有人工完整排序，加 **s-SRCC/s-Acc（按组长加权）**。
  - 统计：配对 bootstrap 95% CI；报告 FGAesQ − TOPIQ 与 FGAesQ − 简单规则的 Δ 及 CI；分层报告（每组/来源/组大小）。
  - 门槛：**FGAesQ 相对 TOPIQ 的 pairwise 95% CI 下限 >0.55 且 Δ>0（或实用提升 ≥+3–5pp）**；若提升不显著或 ≈0.5，不引入（并按既有研究讨论减少美学使用面）。
  - 工程门槛：CPU 耗时（本机 3 张组 11–14s、6 张组 ~57s、10 张组 ~2.9min 推断）需满足产品可接受方式（后台异步/仅选片对话框触发/限制组大小）；随包增量若不能通过 ONNX/fp16/裁剪显著降低（且需 L4 许可），则不进入便携包。
- **预期产出**：`_tmpF` 外只读脚本 + 可复现 CSV/JSON + 结论（不修改项目文件）；只有“许可通过 + 鸟片查重组实证达标 + 工程可接受”三项同时满足，才另立规格讨论在查重组内接入，且仍遵守“不新增全库排序/筛选 UI”。

---

## 6. 外部事实 URL 清单

- arXiv 摘要：https://arxiv.org/abs/2603.03907
- arXiv HTML 全文（方法/数据统计/Table 2/Table 6/§11 局限）：https://arxiv.org/html/2603.03907v1
- CVPR 2026 OpenAccess 论文列表：https://openaccess.thecvf.com/CVPR2026?day=all
- CVPR 2026 论文页（BibTeX，pages 145–155）：https://openaccess.thecvf.com/content/CVPR2026/html/Yang_Fine-grained_Image_Aesthetic_Assessment_Learning_Discriminative_Scores_from_Relative_Ranks_CVPR_2026_paper.html
- 项目页（含 “CVPR 2026 Oral” 宣称）：https://yzc-ippl.github.io/FG-IAA/
- GitHub 仓库：https://github.com/yzc-ippl/FG-IAA
- Hugging Face 模型：https://huggingface.co/yzc002/FGAesQ ；API：https://huggingface.co/api/models/yzc002/FGAesQ
- Hugging Face 数据集：https://huggingface.co/datasets/yzc002/FGAesthetics ；API：https://huggingface.co/api/datasets/yzc002/FGAesthetics
- OpenAI CLIP 仓库：https://github.com/openai/CLIP
- OpenAI CLIP LICENSE（MIT）：https://github.com/openai/CLIP/blob/main/LICENSE
- OpenAI CLIP model card（research output / deployment out of scope）：https://github.com/openai/CLIP/blob/main/model-card.md
- OpenAI CLIP ViT-B/16 权重（350,837,078 B）：https://openaipublic.azureedge.net/clip/models/5806e77cd80f8b59890b7e101eabd078d9fb84e6937f9e85e4ecb61988df416f/ViT-B-16.pt
- HF openai/clip-vit-base-patch16（无 license 元数据）：https://huggingface.co/openai/clip-vit-base-patch16

### 本地证据与产物路径

- 基线研究：
  - `D:\tmp2\research_rarity_aesthetics\ROADMAP_INTEGRATED_V1.md`（决策门槛 §2、待核实清单 §4）
  - `D:\tmp2\research_rarity_aesthetics\B_aesthetics_report.md`（659 张 AUC、候选模型表、pairwise 协议）
  - `D:\tmp2\research_rarity_aesthetics\C_topiq_license_findings.md`（TOPIQ 三层许可/整改背景）
  - `D:\tmp2\research_rarity_aesthetics\D_label_license_matrix.md`（L1–L4 定义）
  - `D:\tmp2\research_rarity_aesthetics\P_product_design.md`（美学使用边界：同档排序/连拍/建议保留）
- 样片与 TOPIQ 基线：
  - `D:\tmp2\_rc1_fix_evidence\eval_aes\scores.csv`（659 张 TOPIQ 分）
  - `D:\tmp2\_rc1_fix_evidence\eval_aes\AES_THRESHOLD_EVAL.md`
  - `D:\tmp2\_rc1_fix_evidence\eval_aes\README_SAMPLES.md`
- 本次实测产物（全部在 `_tmpF`，未写入项目）：
  - `D:\tmp2\research_rarity_aesthetics\_tmpF\out\ckpt_breakdown.json`（149,771,467 唯一参数；86,343,370 可训练）
  - `D:\tmp2\research_rarity_aesthetics\_tmpF\out\single_results.json`（5 图×3 次 Single）
  - `D:\tmp2\research_rarity_aesthetics\_tmpF\out\series_results.json`、`series_results_run2.json`（确定性验证）、`series_results_b64.json`（batch=64）、`series_result\900001_result.txt`
  - `D:\tmp2\research_rarity_aesthetics\_tmpF\out\topiq_results.json`（同 5 图 TOPIQ 3 次）
  - `D:\tmp2\research_rarity_aesthetics\_tmpF\out\breakdown.json`（预处理/前向拆分）
  - `D:\tmp2\research_rarity_aesthetics\_tmpF\scripts\`（全部脚本，`python -I` 可复跑；权重/缓存保留在 `_tmpF\models`、`_tmpF\home`）

*报告完。*
