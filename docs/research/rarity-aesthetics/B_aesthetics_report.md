# BirdTrace 鸟类摄影美学评价体系研究报告

- 专项：B（鸟类摄影美学评价体系）
- 日期：2026-12-19
- 性质：外部资料研究 + 小规模离线实测 + 产品设计建议；**未修改任何 BirdTrace 源码，未执行 git / 构建 / 测试，不影响 RC2**
- 读者：主代理（用于与稀有度专项合并）；文中所有产品建议均标注「建议」，最终由维护者决定

> **证据标记约定**：`已验证` = 本轮亲自调通或实测；`未实测` = 仅查阅论文/仓库/模型卡；`推断` = 基于资料的逻辑推演；`建议` = 设计意见。外部事实均附来源编号，来源 URL 见文末「参考来源」；BirdTrace 内部数据用 `[I1]`、`[I2]` 标注。

---

## 摘要：最重要的 3 个结论

1. **评价对象必须是「照片」，不是「鸟种」；稀有度不进入美学分。** 国际鸟摄赛事的评审规则把技术质量、原创性、艺术性作为评分项，没有「稀有度」项；鸟种吸引力（如 iRateBirds）是物种层面的另一件事。常见鸟拍得好，理应得到高美学评价；稀有鸟的记录照，可以因记录/行为价值得到高星级，但不应因此被美学模型「加成」。[S22][S25][S26]
2. **现阶段没有任何通用美学模型能可靠替代人工判断「构图、光线、姿态、艺术表现力、整体感染力」；能自动化的主要是技术质量子项和「同场景相似照片」的相对排序。** 在 BirdTrace 的 659 张已发布样张上，现行 TOPIQ 与轻量 NIMA 对用户星级都只有弱区分力（AUC 均约 0.66），且 NIMA 并不比 TOPIQ 更好；任何把美学分当硬门档的做法都与数据不符。[I1] + 本轮实测
3. **产品上应坚持「AI 只做辅助、只做相对排序、绝不自动删除/淘汰」；当前不需要换模型，也不应新增 AI 页面/按钮/设置。** 如果未来因许可或成本需要替换，NIMA（6.4MB、Apache-2.0）是已验证可跑的许可安全兜底，但它不是精度升级；Q-ReAlign 若继续评估，建议先用 CPU 可跑的 Mini 0.8B 跑通协议，再在 RTX 5080 16GB 上用 Lite 4B（实际 5.17B，BF16 10.35GB）做小规模对照，不要在无 GPU 的开发机上跑 Lite 全量。[S3][S15][S16][S17][S35]

---

## 1. 评价对象与维度

### 1.1 评价对象：摄影作品，而非鸟种本身

BirdTrace 的美学评价对象应是**一张照片的画面**：构图、主体呈现、光线、背景、色彩、瞬间、平衡、艺术表达与整体感染力。它不是「这只鸟好不好看」，也不是「这个鸟种有多稀有」。

- **物种吸引力是另一层**：iRateBirds 让 6,212 名受访者对 11,319 个鸟类分类单元评分（40 万+ 次，1–10 分），并用统计模型控制照片质量、文化语言、系统发育等混杂，得到的是**物种/分类单元层面的视觉吸引力**，不是单张照片的美学分数。[S25]
- **鸟摄赛事不以稀有度打分**：Audubon Photography Awards 的评审权重为技术质量 33%、原创性 33%、艺术性 34%，规则中没有稀有度评分项；物种只在伦理合规判断（如巢区距离）中被考虑。Bird Photographer of the Year 的官方 FAQ 也明确表示「不以画面中的物种作为评判依据」。[S26][S28]
- **常见鸟可以得高分**：一只常见鸟的展翅、干净背景、良好光线，完全可能比一张稀有鸟的远景记录照更「好看」。反过来，稀有鸟的衔鱼、育雏、求偶等行为照，可能画面一般但记录价值极高——这正是用户星级与美学模型分歧的主要来源。[I1]

**原则（建议）**：BirdTrace 层面应把「稀有度/记录价值」与「照片美学」作为两个独立维度；前者可由稀有度专项处理，后者只描述画面。二者可以在排序/解释中并列展示，但**不得相乘、相加或互相折算**。

### 1.2 九个美学维度的自动评价可靠性

下表是「通用模型/传统方法在当前技术下能否自动评价」的判断。可靠性针对**鸟片场景**，不是针对「能否做一个 demo」。

| 维度 | 可自动评价的子项（如果有） | 可靠性 | 不能自动评价的部分 |
|---|---|---|---|
| 构图 | 水平线、主体位置/三分法、主体占比、视线/飞行前方留白、边缘裁切、双眼/翅膀是否被切 | **部分可靠**（仅子项） | 「打破三分法是否更好」、留白是否服务于故事、环境信息是否该保留 |
| 主体表现 | 眼部可见/对焦、头部朝向、羽毛细节、主体占画面比例、姿态清晰度 | **部分可靠** | 神态、气质、物种特征是否被准确呈现、主体的「故事感」 |
| 光线 | 高光/暗部裁切、直方图、动态范围、光向粗分类（顺/侧/逆/阴） | **部分可靠**（技术曝光） | 用光是否漂亮/恰当、逆光氛围、晨昏光质、明暗情绪 |
| 背景 | 背景虚化程度、边缘密度/杂乱度、主体-背景色彩分离、地平线/杂物 | **部分可靠** | 环境是否讲故事、自然伪装/生境是否应保留、杂乱是否反而真实 |
| 色彩 | 白平衡偏移、饱和度/明度统计、色彩和谐度模型、主体-背景色差 | **部分可靠** | 艺术调色、羽色是否自然、低饱和/高调的风格意图 |
| 姿态与瞬间 | 可检测「展翅/衔物/张嘴/互动/飞行」等行为标签 | **需人工为主** | 决定性瞬间、行为稀有性/趣味性、眼神与互动的情感质量 |
| 画面平衡 | 显著性分布、视觉重量、对称/重复、负空间比例 | **部分可靠** | 动态张力、非对称平衡是否成立、视觉引导是否自然 |
| 艺术表现力 | 几乎无可信自动指标；风格分类只能做辅助 | **需人工** | 意图、原创性、风格、文化语境、作者表达 |
| 整体视觉感染力 | 通用美学模型可给弱排序参考 | **需人工**（模型仅弱参考） | 情感冲击、记忆点、共鸣、观看者的个人经验 |

**关键判断**：在九个美学维度中，**没有一个是「可靠」到可以无人审查地自动定分的**；构图、主体、光线、背景、色彩、平衡最多做到「部分子项可计算」，姿态/瞬间、艺术表现力、整体感染力本质上依赖语义、意图和上下文，现阶段只能人工。AADB 把人类审美拆成 11 个属性（平衡元素、内容、色彩和谐、景深、光线、动态模糊、主体强调、三分法、鲜艳色彩、重复、对称），本身就说明「美学」是多属性、强主观的，单标量分数必然丢失信息。[S23]

### 1.3 技术质量：单独列出，与美学分离

技术质量描述「拍清楚了没有、曝光/色彩/文件是否有缺陷」，美学描述「画面是否动人」。两者必须分开，原因有三：

1. 技术完美但画面平淡的照片存在；
2. 技术有缺陷但情绪/行为价值极高的照片也存在（如高 ISO 的夜间行为记录、轻微失焦的稀有瞬间）；
3. 鸟片里「眼睛是否锐利」是关键技术指标，但它不等于「这张照片美」。

| 技术子维度 | 可用的自动指标 | 可靠性 | 说明/鸟片注意 |
|---|---|---|---|
| 清晰度/锐度 | 拉普拉斯方差、Tenengrad、Brenner、FFT 高频能量、深度清晰度模型 | **部分可靠** | 全局值高不等于「鸟眼清楚」；羽毛纹理、噪点、枝叶都会抬高值；必须区分「主体锐」与「全图高频多」 |
| 对焦（主体/眼睛） | 鸟体/眼部检测 + 局部清晰度 | **部分可靠**（依赖检测） | 小鸟眼在画面中只有几像素；遮挡、侧脸、逆光时检测不稳；人工仍必要 |
| 噪点 | 小波噪声估计（如 `skimage.restoration.estimate_sigma`，假设高斯噪声）、平坦区 patch 方差、NIMA technical | **部分可靠** | 高 ISO 噪点与羽毛细节/锐化互相混淆；暗部与高光噪点表现不同 |
| 曝光 | 高光/暗部裁切比例、亮度直方图、动态范围、平均亮度 | **可靠**（仅裁切/技术曝光） | 高调/低调、剪影、逆光可能是艺术选择，不能把「过曝/欠曝」当自动淘汰依据 |
| 白平衡 | 灰世界/白点法、色偏统计、色彩恒常性模型 | **部分可靠 / 需人工** | 日出、夕阳、林间色偏、艺术调色都会误判；没有中性参照就没有客观「正确」白平衡 |
| 伪影/压缩损失 | JPEG 块效应、振铃、BRISQUE、NIMA technical | **部分可靠** | 强压缩/严重块效应可检出；轻微压缩与纹理损失很难与人眼一致 |
| 分辨率/裁切 | 像素尺寸、主体有效像素数、裁切后像素 | **可靠** | 可自动提示「主体像素不足」，但「是否值得保留」需人工 |
| 运动模糊 | 局部清晰度、主体区域模糊估计 | **部分可靠** | 追随拍摄/慢门是艺术手法，不能一律判为废片 |
| 色彩准确度 | 色卡/中性灰参照 | **需人工**（无参照时） | 鸟类羽色准确性需要物种知识；普通照片没有色卡 |

**传统无参考指标的现实定位**：BRISQUE（0–100，越低越好）和 NIQE（0–∞，越低越好）是自然场景统计指标，不测「美」，且在现代 in-the-wild 数据集上与人评相关性弱——IQA-PyTorch 在 KonIQ-10k 上报告 BRISQUE SRCC 0.23、NIQE SRCC 0.38。[S11][S29][S30] 拉普拉斯方差则是「高频能量」的粗略代理：纹理丰富、噪点高、分辨率高的图天然更高，不能作为跨场景清晰度绝对阈值，只能在同一场景/同一主体/同一镜头的相对比较中当辅助。[S29]（推断）

**原则（建议）**：技术质量可以做「提示/告警」（如高光溢出、严重欠曝、分辨率不足、明显噪点），但**不做自动淘汰**；更不能把技术分与美学分加权成一个「质量总分」后对外宣称客观。

### 1.4 评价原则

- **P1 对象原则**：评照片，不评鸟种；稀有度不进入美学分。
- **P2 分离原则**：技术质量与美学分开存储/解释；不混成一个「好照片」真值。
- **P3 主观原则**：用户星级是个人偏好，不是客观美学真值；AI 分只是参考信号。
- **P4 场景原则**：只在同一语境（同一查重组/同物种/同场景/同次拍摄）内做相对比较，不跨物种/跨场景排名。
- **P5 克制原则**：AI 不自动删除、不自动淘汰、不设硬阈值；与「过片自动预选 v2」的「查重分组 + 建议保留」一致。
- **P6 简洁原则**：不新增 AI 页面、按钮、设置项、标签或独立分数；优先复用现有星级、作品集、年鉴、查重建议。
- **P7 可追溯原则**：若未来换模型，分数必须带模型/版本/预处理信息并整体重算，不能新旧混用。

---

## 2. 现有 AI 方法调查（横向比较）

### 2.1 四条技术路线

1. **端到端美学回归/分布预测**：NIMA、LAION/CLIP 线性探针、MUSIQ（AVA checkpoint）、TOPIQ-IAA；输入整图，输出标量或 10 桶分布。
2. **VLM 评委**：Q-Align、Q-ReAlign、Qwen-VL/GPT-4V 等，用「excellent/good/fair/poor/bad」等离散词或自然语言打分；前者是专用微调，后者是通用大模型。
3. **技术质量 IQA**：NIMA technical、MUSIQ（SPAQ/KonIQ）、TOPIQ-NR、BRISQUE/NIQE；只描述清晰度/噪点/压缩/曝光等技术退化。
4. **传统手工指标**：拉普拉斯方差、直方图、裁切比例、噪声估计等；极轻量、可解释，但只适合做辅助诊断。

### 2.2 候选模型总表（工程与许可）

下表「CPU 单张耗时」优先用 IQA-PyTorch 官方 benchmark（1080×800 输入，不同 CPU 型号）[S12]；NIMA 一行是本轮在开发机 CPU 上的实测（4 线程，224×224，纯推理，不含解码）。

| 候选 | 论文/仓库 | 许可 | 参数量/权重体积 | 本地 pip 部署 | CPU 单张耗时 |
|---|---|---|---|---|---|
| **NIMA (MobileNet, idealo)** | [S1][S2][S3] | **Apache-2.0** | 3.22M；6.45MB FP16 TFLite（已验证文件） | `pip install ai-edge-litert`（已验证）；上游 TF/Keras 较老 | **纯推理 4.2–5.7ms**；含 WebP 解码/缩放约 100ms（659 张实测） |
| NIMA technical (TID2013) | [S2][S3] | Apache-2.0 | 6.45MB FP16 | 同上（已验证） | 4.5–5.7ms（4 张样片） |
| **LAION / improved-aesthetic-predictor** | [S4][S5] | **Apache-2.0**（代码/头）；CLIP 为 MIT | CLIP ViT-L/14 427.6M（含文本塔；视觉塔约 304M）+ 回归头约 0.93M；1.71GB + 3.7MB | `pip install torch open_clip_torch` 或 `clip` | 0.46–1.26s（官方 benchmark） |
| **MUSIQ-ava** | [S6][S7][S12] | **Apache-2.0** | 约 27M；PyTorch 权重 109MB | `pip install pyiqa` / TF Hub | 0.60–1.66s |
| **TOPIQ-IAA Res50** | [S8][S9][S10] | 代码 PolyForm Noncommercial 1.0.0；权重 **CC BY-NC-SA 4.0** | ResNet50；权重 294MB（未独立计参） | `pip install pyiqa`；BirdTrace 现用 ONNX | 0.25–0.55s |
| TOPIQ-IAA Swin | [S8][S9][S10] | 同上 | Swin-Base；权重 508MB | `pip install pyiqa` | 0.43–1.09s |
| TOPIQ-NR | [S8][S9][S10] | 同上 | ResNet50；权重 181MB | `pip install pyiqa` | 1.12–2.78s |
| **Q-Align** | [S13][S14] | 代码 S-Lab License 1.0（非商用）；HF 卡写 MIT，存在冲突 | 约 7B 级；权重 16.4GB | `transformers==4.36.1`，信任远程代码 | CPU 不实用；GPU 峰值 15.4GB |
| **Q-ReAlign Mini 0.8B** | [S15][S16][S12] | 权重 **Apache-2.0**；GitHub 仓库未声明顶层许可 | 1.107B；2.21GB | `transformers>=5.2` | 官方称 CPU 可跑；CPU 时延未公布（未实测） |
| **Q-ReAlign Lite 4B**（实际 5.17B） | [S15][S17][S12] | 同上 | 5.175B；10.35GB | `transformers>=5.2` | CPU 不实用；GPU 峰值 10.27GB |
| Q-ReAlign Pro 9B | [S15][S18][S12] | 同上 | 9.41B；18.82GB | `transformers>=5.2` | 不适合 16GB 笔记本；GPU 峰值 18.07GB |
| Qwen3.5-VL 原始模型 | [S19] | Apache-2.0 | 0.8B 约 1.75GB；4B/9B 更大 | `transformers` | 可跑，但非专用评分器，未校准（未实测） |
| GPT-4V / 通用云端 VLM | [S20][S21][S34] | 服务条款 | 无本地权重 | 仅 API | 无（网络；按图像 token 计费） |
| BRISQUE | [S29][S11] | 实现许可随 OpenCV/PyIQA | 传统特征 + SVR，无大模型 | `opencv-contrib-python` / `pyiqa` | 0.13–0.14s |
| NIQE | [S30][S11] | 同上 | 无需训练权重 | `opencv-contrib-python` / `pyiqa` | 0.21–0.43s |
| 拉普拉斯方差 | [S29] | 通用算法 | 无权重 | `opencv-python` / numpy | <1ms–数 ms |

> 注：Q-Align 的 HF 模型卡写 MIT，但 GitHub 仓库根许可证是 S-Lab License 1.0（仅非商业）；两处不一致，按更保守的非商用处理。[S13][S14] Q-ReAlign 的 HF 权重卡写 Apache-2.0，但 GitHub 仓库 API 显示无顶层 license；若只用 transformers 加载权重、不使用其仓库代码，可减少代码许可不确定性；`pyiqa` 本身是 PolyForm NC，若经它调用会重新带入 NC 约束。[S9][S15][S16][S17]

### 2.3 候选模型总表（分数、稳定性、可解释性、鸟片适用性）

| 候选 | 输出范围 | AVA SRCC（各自口径） | 分布稳定性/敏感项 | 可解释性 | 对鸟类摄影的适用性 |
|---|---|---|---|---|---|
| **NIMA (MobileNet)** | 1–10（10 桶分布均值） | 0.609（idealo 官方）；0.713（PyIQA 重训版，非同一权重） | BirdTrace 659 张仅 **3.87–5.82**；256 压缩档平均 **−0.60**；224×224 直接拉伸，丢失宽高比 | 只能看 10 桶分布（均值±分布宽度），无语言理由 | 轻、便宜、许可友好；只能做粗排；小主体/行为照容易低估；无鸟种/场景特异能力 |
| **LAION / CLIP 探针** | 名义约 1–10；线性头**无夹断，可越界** | 0.665 | CLIP 224 中心裁剪，边缘/小主体可能被裁；1.71GB 权重（视觉塔约 304M 参数）；对风格/语义敏感 | 线性权重不可读；无理由 | 语义比 NIMA 强，但仍是通用 AVA 偏好；对棚拍/高饱和/浅景深可能偏爱（推断）；部署太重 |
| **MUSIQ-ava** | 1–10（AVA）；SPAQ/PaQ2PiQ 版为 0–100，随 checkpoint 变 | 0.726 | 原生分辨率+多尺度，对长宽比/高分辨率更友好；CPU 慢 | 可做注意力可视化（研究），产品无理由 | 技术质量强；美学头仍是 AVA 通用偏好；对鸟片无专门优化 |
| **TOPIQ-IAA Res50** | 1–10 | 0.736（Res50）/ 0.791（Swin） | BirdTrace 659 张 **4.83–6.86**；256 压缩档 **−1.43**；384×384 直接拉伸 | 只有分数；注意力图仅研究可用 | BirdTrace 现用；便宜；AUC 0.66 弱；行为/小主体照低估；**权重非商用** |
| **TOPIQ-NR** | 约 0–1（KonIQ 归一化） | KonIQ SRCC 0.93（技术质量，不是美学） | 技术 IQA；对压缩/噪点/模糊敏感；不做美学 | 只有分数 | 适合做技术告警，不适合美学排序 |
| **Q-Align** | 1–5（五级离散词） | 0.822（IQA-PyTorch）/ 0.823（原模型卡 OneAlign） | 7B 级、16.4GB；VLM 对提示/图像尺寸/顺序敏感；分数分布未在鸟片验证 | 可看五级概率；可追问理由（事后解释，未必忠实） | 太重、非商用、CPU 不实用；不建议作为本地默认 |
| **Q-ReAlign Mini** | 0–1（五级期望） | 0.797（AVA，Q-ReAlign 表） | 1.1B/2.2GB；CPU 可跑但慢；提示/任务切换敏感（quality vs aesthetic） | 五级概率；VLM 可给描述 | 目前最有希望的「Apache 权重 + 轻量 VLM」候选；但未在鸟片/用户数据验证 |
| **Q-ReAlign Lite** | 0–1 | 0.814（AVA） | 实际 5.17B/10.35GB；RTX 5080 16GB 可加载，但余量紧；CPU 不实用 | 同上 | 适合在 5080 上做小规模对照；不宜在开发机全量跑；换模型成本高 |
| **Q-ReAlign Pro** | 0–1 | 0.832（AVA） | 9.4B/18.8GB；不适合 16GB 笔记本 | 同上 | 超出目标硬件；不推荐 |
| **Qwen3.5-VL 原始模型** | 自由文本/自定分数 | 无专用美学基准 | 未校准；提示敏感；小模型（0.8B）判断力有限 | 可解释，但可能「说得合理」而非真实依据 | 仅作为研究/对比；不建议直接当评分器 |
| **GPT-4V / 云端 VLM** | 自由文本/自定分数 | 无统一美学基准 | 网络、模型版本漂移、提示/顺序敏感；图像离开本机 | 解释性强但不可复现 | 违反本地优先/隐私；按 token 计费；不建议作为默认 |
| **BRISQUE** | 0–100，越低越好 | KonIQ SRCC 0.23（技术） | 自然场景统计，跨域弱；不测美学 | 特征可解释性有限 | 只可做技术辅助，不可做美学 |
| **NIQE** | 0–∞，越低越好 | KonIQ SRCC 0.38（技术） | 完全盲，但对浅景深/低照度/不同纹理敏感 | 同上 | 同上；鸟片浅景深可能被误判 |
| **拉普拉斯方差** | 无固定范围，越高高频越多 | 无 | 受纹理/噪点/分辨率/对比度强烈影响 | 直观（高频能量） | 仅同场景相对对焦辅助；不能跨图当「清晰度分数」 |

> **不要把不同表的 AVA SRCC 当精确横比**：各论文的 split、预处理、是否重训、是否用集成/裁剪都不同。Q-ReAlign 的 README 表把 Q-Align 列为 0.798，而 Q-Align 原模型卡写 0.823；这说明同一模型在不同评测口径下会差 0.02–0.03。可比较的结论是「Q-Align/Q-ReAlign > TOPIQ-IAA Swin > TOPIQ-IAA Res50 ≈ MUSIQ > NIMA/CLIP 探针」这个**粗略层级**，而不是小数点后第三位。[S11][S14][S15]

### 2.4 逐候选要点

#### 2.4.1 NIMA（AVA）

- 论文：Talebi & Milanfar, *NIMA: Neural Image Assessment*, IEEE TIP 2018（arXiv:1709.05424）。核心是让 CNN 输出 1–10 的**评分分布**（10 桶），用 EMD 损失训练；均值作为分数，分布宽度可表示「争议/非传统」程度。[S1]
- 模型：idealo 的 MobileNet 版本在 AVA 上 EMD 0.071、LCC 0.626、SRCC 0.609；另有 TID2013 训练的 technical 版本。[S2]
- 规模：MobileNet 3.22M 参数、1.29 GFLOPs；论文在 Xeon 3.5GHz 上约 30ms/张（224×224）。[S1] 本轮用 LiteRT 端口实测纯推理 4–6ms（现代 CPU，4 线程），见第 3 节。
- 输入：224×224，直接 resize（会改变宽高比），`/127.5 - 1` 归一化。[S3]
- 许可：idealo 代码 Apache-2.0；LiteRT 端口也标 Apache-2.0，并称与原 Keras 权重评分一致性 0.999998（未独立复核）。[S2][S3]
- 局限：通用 AVA 偏好；无解释；1–10 但实际分布很窄（BirdTrace 上 3.87–5.82）；对压缩/尺寸/裁剪敏感；鸟片的小主体、行为、环境叙事不在训练目标里。

#### 2.4.2 LAION / improved-aesthetic-predictor（CLIP 线性探针）

- 仓库：`christophschuhmann/improved-aesthetic-predictor`，Apache-2.0。结构是 CLIP ViT-L/14 图像 embedding（L2 归一化）→ 若干全连接层 → 1 个标量；虽然 README 称 MLP，但代码中隐藏层**没有启用激活函数**，本质是线性探针（含 dropout，仅训练时）。[S4]
- 规模：CLIP ViT-L/14 总参数 427.6M（含文本塔；视觉塔约 304M），权重 1.71GB；回归头 checkpoint 3.7MB。[S5]
- 输出：名义 1–10，但最后一层线性、无夹断，可能越界；训练混合 AVA、SAC、LAION-Logos（2026 年审计的描述是 AVA 为主、SAC 次之、Logos 少量，具体比例各来源不完全一致）。[S33]
- 性能：IQA-PyTorch 的 `laion_aes` 在 AVA 上 SRCC 0.665；CPU 0.46–1.26s/张（1080×800），GPU 峰值 1.64GB。[S11][S12]
- 局限：CLIP 预处理为 resize 最短边 + 中心裁剪 224，鸟在边缘/小主体时可能被裁掉；1.71GB 权重对便携软件过重；通用偏好受训练数据影响明显。FAccT 2026 审计发现 LAION-Aesthetics 偏向写实摄影、西方/日本写实绘画，并存在人口/文化偏差；它更像「照片写实/干净/讨喜」的测量，而不是多元美学。[S33]

#### 2.4.3 MUSIQ

- 论文：Ke et al., *MUSIQ: Multi-scale Image Quality Transformer*, ICCV 2021。用原生分辨率 + 多尺度（native、224、384）patch token，避免固定 resize/裁剪；在 PaQ-2-PiQ、KonIQ-10k、SPAQ 上技术质量强，在 AVA 上美学 SRCC 0.726。[S6][S7]
- 规模：约 27M 参数，PyTorch 权重 109MB；`musiq-ava` 的 CPU 时间 0.60–1.66s/张（1080×800），GPU 峰值 0.41GB。[S12]
- 输出：**随 checkpoint 变**：SPAQ/PaQ2PiQ 版常为 0–100；IQA-PyTorch 的 `musiq-ava` 配置为 1–10；使用前必须固定 checkpoint 与量表。[S12]
- 局限：CPU 比 NIMA/TOPIQ 重；AVA head 仍是通用美学；没有鸟种语义；技术质量强不等于美学强。
- 许可：Apache-2.0（Google Research 仓库）。

#### 2.4.4 TOPIQ-IAA / TOPIQ-NR（IQA-PyTorch）及许可风险

- 论文：Chen et al., *TOPIQ: A Top-down Approach from Semantics to Distortions for Image Quality Assessment*, IEEE TIP 2024（arXiv:2308.03060）。CFANet 用高层语义引导低层失真区域；ResNet50 版本计算量很小；作者报告在多个 FR/NR 基准上「与 ViT 类方法相当或更好，但 FLOPs 仅约 13%」。[S8]
- 两个用途要分清：
  - **TOPIQ-IAA**：在 AVA 上训练的美学评估；Res50 版 SRCC 0.736，Swin 版 0.791（IQA-PyTorch 统一评测）。[S11]
  - **TOPIQ-NR**：在 KonIQ 上训练的技术质量（NR-IQA），不是美学；KonIQ SRCC 约 0.93。[S11]
- 规模：Res50 IAA 权重 294MB；Swin IAA 权重 508MB；Res50 NR 权重 181MB（Hugging Face 文件实测列表）。[S10] 参数量未独立计数，不建议引用二手「25M/88M」作为确定值。
- 现状：BirdTrace 当前使用 `topiq_iaa_res50`（ONNX，384×384 直接拉伸，1–10 输出）；在 659 张已发布样张上 AUC 0.660，分数 4.83–6.86，256 压缩档平均 −1.43。[I1]
- **许可（重要）**：IQA-PyTorch 代码为 **PolyForm Noncommercial 1.0.0** + NTU S-Lab License；权重卡为 **CC BY-NC-SA 4.0**；PyPI 分类器不能替代仓库 LICENSE 与权重卡，以上述两处为准。[S9][S10] BirdTrace 是 AGPL-3.0 开源项目；AGPL 本身允许商业使用，而 NC 权重禁止商业使用，二者组合存在**潜在许可冲突**。这不是法律结论，但**建议在 RC2 之后单独做法务确认**：若 BirdTrace 以 AGPL 分发并内置这些权重，需明确是否构成商业使用/是否需替换。[S9][S10]

#### 2.4.5 Q-Align

- 论文：Wu et al., *Q-Align: Teaching LMMs for Visual Scoring via Discrete Text-Defined Levels*, ICML 2024（arXiv:2312.17090）。把「excellent/good/fair/poor/bad」五个词的 logits 做 softmax，再按权重求期望，得到 1–5 分；覆盖 IQA/IAA/VQA。不是直接回归，减少量化偏差。[S13][S14]
- 骨干：**mPLUG-Owl2（LLaMA-2 系）**，不是 Qwen-VL；约 7B 级，权重 16.4GB（两个 shard）。[S13][S14]
- 性能：AVA SRCC 0.822（IQA-PyTorch）/ 0.823（原模型卡 OneAlign）；Q-ReAlign 表复测为 0.798，口径差异见上。[S11][S14][S15]
- 许可：GitHub 仓库 S-Lab License 1.0（非商业）；HF 模型卡标 MIT；不一致，按保守处理。[S13][S14]
- 适用性：精度高，但 7B/16GB、CPU 不实用、非商用；对本地便携软件不现实。仅作研究对照。

#### 2.4.6 Q-ReAlign（2026-06，Qwen3.5-VL 骨干）

- 定位：Q-Align 的现代重训版，官方称「同性能、参数约减半」；三种规模：Mini 0.8B、Lite 4B、Pro 9B；训练混合六个公开数据集（KonIQ、SPAQ、KADID、AGIQA-20K、AVA、LSVQ），并在含 LIVE 的七个基准上评测；AVA SRCC 分别为 0.797 / 0.814 / 0.832，Q-Align 在表内为 0.798（复测口径）。[S15]
- 规模（HF API 实测）：Mini 1.107B / 2.21GB；Lite 5.175B / 10.35GB；Pro 9.409B / 18.82GB（均 BF16）。[S16][S17][S18]
- 显存（IQA-PyTorch 效率表）：Mini 2.62GB、Lite 10.27GB、Pro 18.07GB；Lite 在 16GB 的 RTX 5080 Laptop 上理论上可加载，但需给视觉 token/KV cache/显示留余量，batch=1、短提示最稳。[S12][S35]（推断）
- 输出：0–1，五级权重 `[1.0, 0.75, 0.5, 0.25, 0.0]`；**默认 prompt 是质量（quality），做美学必须改用 "How would you rate the aesthetics of this image?" 与对应 stem**。[S16][S17]
- 许可：HF 权重 Apache-2.0；GitHub 仓库无顶层 LICENSE；`pyiqa` 调用路径是 PolyForm NC。若重视许可，应直接用 `transformers` 加载权重、自行实现 5 个 level token 的概率求和，避免依赖 `pyiqa` 代码。[S9][S15]
- 适用性：目前最有希望的「Apache 权重 + 现代 VLM」候选；但仍是通用 AVA/多数据集训练，没有鸟片专门验证；Lite 对开发机 CPU 不现实，Mini 才是 CPU 起点。

#### 2.4.7 Qwen-VL / GPT-4V 等通用 VLM 评委

- **本地 Qwen3.5-VL**：Qwen3.5 系列原生多模态，0.8B 权重约 1.75GB，Apache-2.0；可在本地跑，但它不是美学评分器，零样本打分未校准、提示敏感、小模型判断力有限。[S19]（推断）
- **GPT-4V**：2023 年系统卡明确列出空间关系、颜色识别、细粒度小物体、图像顺序敏感等限制；它是云端 API/ChatGPT 路线（不是本地权重），图片需上传到第三方，按图像 token 计费（低/高 detail 不同），模型版本会漂移。[S20][S21][S34]
- **LLM-as-a-judge 的通病**：位置偏差、冗长偏差、自我增强偏差、提示敏感，在主观任务上更明显；强模型可达到与人类相当的一致性，但不等于「客观美学真值」。[S31][S32]（推断：多模态美学同样受影响）
- **结论**：通用 VLM 适合做「解释/对话」，不适合做本地默认的标量评分；若用，必须做逐张对比、交换顺序、固定 prompt/版本、盲评，并接受成本/隐私代价。BirdTrace 的「本地优先 + 简洁」原则下，不建议默认集成。

### 2.5 鸟类摄影领域的数据集/工作调查

| 资源 | 内容 | 是否「逐张鸟片美学」 | 对 BirdTrace 的意义/限制 |
|---|---|---|---|
| **AVA** | 约 25.5 万张 DPChallenge 照片，60+ 语义标签（含 animal），14 种摄影风格标签；评分 1–10，来自网络摄影社区。[S22] | 否（通用摄影；鸟片只是动物标签下的一部分） | 通用美学模型的主要训练集；没有单独 bird 子基准；评分带挑战主题的相对性，不是绝对美学量表。[S33] |
| **AADB** | 10,000 张 Flickr 照片，5 人评整体美学 + 11 个属性（平衡、色彩和谐、景深、光线、三分法、主体强调等）。[S23] | 否 | 证明美学是多属性、强主观的；属性可启发维度设计，但不能直接当自动评分器。 |
| **iRateBirds** | 6,212 人、11,319 个鸟类分类单元、40 万+ 评分（1–10）；照片来自 Macaulay Library；用 Bayesian 模型控制照片质量、语言文化、系统发育等。[S25] | **否**（物种层面吸引力） | 可用于「鸟种吸引力」研究，但不能训练「单张照片美学」；也提醒不要把物种吸引力与照片质量混为一谈。 |
| 鸟摄赛事（Audubon / BPOTY） | 人工评审：技术、原创性、艺术性；伦理合规是资格门；不以稀有度评分。[S26][S28] | 否（无公开逐张数据集） | 提供「鸟片好照片」的领域标准：眼锐、眼神光、背景分离、平视、留白、行为/故事；这些正是通用模型最弱的部分。[S27] |

**关于 AVA 的鸟片偏差（关键）**：Hou, Yang & Lin 在 ACM MM 2020 的 *Object-level Attention for Aesthetic Rating Distribution Prediction* 中指出：AVA 训练集约含 **2,317 张鸟类特写**，其中 **1,885 张平均分 >5**；模型会记住「鸟特写 = 高美学」，甚至把注意力放在鸟脚上作为捷径。这说明 AVA **有鸟片，但鸟片分布本身有偏**，不能把「AVA 高分」等同于「鸟片拍得好」。[S24]

**截至 2026-12-19，未检索到公开的「逐张鸟片美学」基准数据集**（区别于 iRateBirds 的物种吸引力和 AVA 的通用摄影评分）。因此，BirdTrace 若要做领域验证，最可行的是**用用户自己的查重组 + 星级/取舍构建内部 pairwise 基准**，而不是指望公开基准。

### 2.6 通用美学模型用于鸟片的风险与偏见

以下为基于资料与上述数据的**推断/风险提示**：

1. **风格偏见**：通用模型偏向「干净背景、主体大、色彩鲜明、浅景深、顺光/柔光、写实」的讨喜照片；对暗调、逆光、雨雾、环境鸟片（small bird in habitat）、自然伪装、复杂生境可能低估。[S24][S33]
2. **主体占比/裁切偏见**：NIMA 224×224、TOPIQ 384×384 都直接拉伸；CLIP 中心裁剪 224；鸟在画面中太小或靠边时，细节与构图被破坏，分数可能下降。[S3][S5]
3. **背景复杂度偏见**：AVA 特写鸟 bias 表明模型可能把「干净虚化背景」当高美学捷径；而鸟摄领域重视环境/生境故事，二者可能相反。[S24][S27]
4. **行为/记录价值看不见**：衔鱼、育雏、求偶、争斗、飞行等瞬间，往往主体小、背景乱、光线难；模型的「美」分数低，但用户星级高（本轮样张中的 5 星衔鱼照即典型）。[I1]
5. **压缩/尺寸敏感**：256 档 WebP 使 TOPIQ 平均掉 1.43 分、NIMA 掉 0.60 分；640/1920 之间约 0.1 分；跨来源（原图 vs 网站图）不可直接比。[I1] + 本轮实测
6. **分数压缩/量表不可迁移**：AVA 评分集中在中间，模型输出也集中在窄区间；TOPIQ 4.83–6.86，NIMA 3.87–5.82。不同模型的 5 分/6 分不可互译；绝对阈值没有跨模型/跨库意义。[I1] + 本轮实测
7. **不可解释**：NIMA/CLIP/MUSIQ/TOPIQ 只给分数或分布，不能说明「因为构图/光线/背景」；VLM 的 explanation 可能是事后合理化，不等于真实依据。[S31]（推断）
8. **训练数据偏差**：AVA 来自 DPChallenge 主题挑战，LAION 预测器混合了 AVA/SAC/Logos，且审计发现写实/西方艺术/人口文化偏差；把它当「普遍美学」会复制特定人群的品味。[S33]
9. **数据污染/泄漏**：若用户照片已发布在公网，可能被 LAION 类训练集爬取；用已发布图评估会高估模型与用户的一致性；验证应优先用**未公开的本地原图**。[S33]（推断）
10. **伦理/真实性**：棚拍、诱拍、人工背景、摆拍可能得高分，但不代表野外拍摄伦理；伦理应是独立资格/元数据，不是美学分。[S26]（建议）

---

## 3. 可行性实测（时间可控）

### 3.1 选择与理由

本轮只实测 **NIMA MobileNet（aesthetic + technical）**，理由：

- 候选中最轻：6.45MB FP16 TFLite、3.22M 参数、Apache-2.0；`ai-edge-litert` 在 Python 3.14 可直接安装（已验证）。[S1][S3]
- 可以代表「极轻量端到端美学模型」的基线；CLIP 探针需要 PyTorch + 1.71GB ViT-L/14，Q-ReAlign Lite 需要 10GB+ 权重且开发机无 GPU，均不适合本轮时间盒。
- CLIP 探针、MUSIQ、TOPIQ、Q-Align、Q-ReAlign 在本报告中均标为「未实测」，只做资料核查。

**未实测说明**：CLIP 探针（1.71GB+torch）、Q-ReAlign（2.2/10.3GB+transformers 5.2）未跑；不是不可行，而是本轮优先保证「轻量候选完整跑通 + 659 张相关性验证」的时间可控。若主代理需要，可在 _tmpB 继续做 Mini 0.8B 的 CPU 对比。

### 3.2 验证环境

- 目录：`D:\tmp2\research_rarity_aesthetics\_tmpB\`（隔离 venv：`.venv`；脚本：`scripts/`；模型：`models/nima/`；输出：`out/`）
- 系统：Windows，开发机**无 NVIDIA GPU**；Python 3.14.6
- 依赖：`ai-edge-litert 2.5.0`、`Pillow 13.0.0`、`numpy 2.5.5`（venv 内）
- 模型：
  - `nima_aesthetic_fp16.tflite` 6,448,632 bytes
  - `nima_technical_fp16.tflite` 6,449,632 bytes
  - 来源：`litert-community/NIMA-LiteRT`（Apache-2.0，base model 标 `idealo/image-quality-assessment`）[S3]
- 预处理：Pillow 打开 → EXIF 方向校正 → RGB → 直接 resize 224×224（LANCZOS）→ `/127.5 - 1` → NHWC float32；与模型卡一致。[S3]
- 线程：Interpreter `num_threads=4`
- 样片：`D:\tmp2\_rc1_fix_evidence\eval_aes\imgs\`（只读；未修改/删除）

### 3.3 四张样片结果（已验证）

四张样片覆盖「行为记录/经典肖像/飞版/未加星」四类，均来自 659 张已发布样张：

| 样片（哈希前缀） | 画面（人工看） | 星级 r | TOPIQ（1–10） | NIMA aesthetic | NIMA technical | NIMA 纯推理中位耗时 |
|---|---|---|---:|---:|---:|---:|
| `14c26189…` | 水鸟衔鱼游动；主体小、水面碎高光/波纹多 | 5 | 4.902（r≥4 最低） | **4.195** | 4.478 | 4.23ms |
| `5328299a…` | 绣眼鸟在枝叶间展翅；绿色背景柔和、色彩鲜明 | 0 | 6.624（r=0 最高） | **5.169** | 5.109 | 4.63ms |
| `be1d0aa6…` | 橙褐色鸣禽在枝头张口鸣叫；背景干净、主体大 | 5 | 6.739（全样最高） | **5.457** | 5.334 | 4.41ms |
| `b5af0f5e…` | 猛禽在橙色天空中飞行；主体很小、极简构图 | 0 | 4.829 | **4.414** | 4.865 | 4.53ms |

补充观察：

- NIMA aesthetic 的四张分数为 4.19 / 5.17 / 5.46 / 4.41；纯推理中位数 4.2–4.6ms，范围 4.14–5.09ms（7 次重复）。
- NIMA 的 10 桶分布很宽：四张的预测分布标准差 1.28–1.46，最高桶概率只有 0.28–0.33——模型自己也不认为分数是「精确」的。
- NIMA technical 四张为 4.48–5.33，最高桶落在 1–2，分布标准差 2.7–3.0；说明它的量表与 aesthetic 不同、未校准，不能拿来当绝对阈值；本轮仅作技术模型可跑性的演示。
- 同一张 `be1d0aa6…` 的 256 档压缩图：TOPIQ 6.739 → 5.103（−1.64），NIMA 5.457 → 4.786（−0.67）；两者都被激进压缩显著拉低。[I1] + 本轮实测

### 3.4 659 张已发布样张的探索性对比（已验证）

为了判断 NIMA 是否比现行 TOPIQ 更贴近用户星级，本轮用同一批 659 张样张（[I1] 的分层抽样；r=0:200 / r=3:150 / r=4:159 / r=5:150）跑 NIMA，结果如下。**注意：这是已发布作品的选择性样本，不是完整照片库；且使用的是站上 1920/640 档 WebP（非原图），分数可能受压缩影响；只能作探索，不可当定论。**

| 指标 | TOPIQ（现行） | NIMA（本轮） |
|---|---:|---:|
| 分数范围 | 4.83–6.86 | 3.87–5.82 |
| 均值 / 标准差 | 5.999 / 0.419 | 4.935 / 0.378 |
| 各星级均值（0 / 3 / 4 / 5） | 5.92 / 5.85 / 6.14 / 6.10 | 4.82 / 4.86 / 5.02 / 5.07 |
| AUC（r≥4 vs r≤3，n=309/350；与 [I1] 同口径，0 星含在负类） | 0.660 [0.618, 0.703] | 0.663 [0.621, 0.702] |
| AUC 配对差（NIMA − TOPIQ） | — | **+0.003 [−0.039, +0.043]**（2000 次 bootstrap） |
| 与对方分数的 SRCC | — | 0.544 |
| 256 档压缩相对 1920 的平均分差 | −1.43（60 张） | **−0.60**（60 张） |
| 640 档相对 1920 的平均分差 | +0.09（n=5） | +0.10（n=5） |
| 659 张总耗时（含 WebP 解码/缩放） | — | 66.0s（约 100ms/张，0 失败） |

解读：

1. **NIMA 并没有比 TOPIQ 更贴近用户星级**：AUC 差异 +0.003，95% CI 跨 0；两者与用户星级的区分力都是「弱」。NIMA 的优势在体积/速度/许可（6.4MB、Apache-2.0、4–6ms 纯推理），不在精度。
2. **星级本身不是纯美学标签**：r=5 的均值并不高于 r=4（TOPIQ 6.10 vs 6.14；NIMA 5.07 vs 5.02）；5 星衔鱼照在两者都低分。星级混合了稀有度、记录价值、个人情感与拍摄难度。
3. **分数区间很窄**：TOPIQ 2.03 分宽、NIMA 1.95 分宽；任何「低于 X 就淘汰」的绝对阈值都不可靠。NIMA 的 3.87 最低分也高于常见的 3.5 门档（该门档零触发）；若把阈值设到 4.5，会误杀 **7.8%** 的 r≥4 照片，却只拦下 **16.5%** 的 r=0 照片（本轮实测，阈值后果随样本变化）。与 [I1] 对 TOPIQ 的结论一致。
4. **压缩会让分数移动**：256 档下 TOPIQ −1.43、NIMA −0.60；同一算法在不同压缩程度下分数不同，跨来源比较必须固定输入规格（建议只用原图）。
5. **NIMA 可作为「许可安全兜底」而非「精度升级」**：如果因 TOPIQ 的 CC BY-NC-SA 许可风险必须替换，NIMA 是已验证可跑、Apache-2.0、极轻的候选；但在切换前必须用完整库（含未发布/废片）重新验证，并重新校准相对排序；不建议在 RC2 期间切换。

---

## 4. 用 BirdTrace 现有数据验证的方法设计

### 4.1 目标与假设

**目标**：验证「AI 美学分是否能在 BirdTrace 的真实使用场景中提供增量价值」，而不是证明「模型能预测美学」。

**建议的假设（按产品场景拆）**：

- H1 **查重组内排序**：在同一重复组中，AI 分能否把用户最终保留的照片排在用户淘汰的照片之前？（最有价值）
- H2 **星级相关性**：在有 1–5 星的照片中，AI 分与星级是否单调相关？（弱标签验证）
- H3 **分层稳定性**：在飞行、林鸟、水鸟、弱光、小主体等分层中，H1/H2 是否同样成立？
- H4 **增量价值**：在现有规则（星级优先、清晰度、时间）之上，加 AI 分是否提高 H1，而不是只重复星级？
- H5 **鲁棒性**：同一照片的原图/1920/640/256 档，分数是否稳定到不改变排序？

**不建议的目标**：用 AI 分建立「客观美学真值」；用 659 张已发布图训练/微调模型；用全局阈值做自动淘汰。

### 4.2 数据与标签

**标签来源（按可靠性从高到低）**：

1. **重复组内的用户取舍（pairwise，强标签）**：同一查重组中，用户保留/加星/选入作品集的照片 vs 被淘汰/未选的照片。它直接对应产品场景，且同组内物种、场景、光线相近，能减少跨场景不可比。
2. **用户星级 1–5（ordinal，弱标签）**：适合 H2/H3；1–2 星在现有公开站样本中缺失（站上只有 0/3/4/5），必须用本地库；0 星是「未加星」而非「不喜欢」，应作为缺失或单独分析，不能当负类。
3. **作品集/年鉴入选（binary，弱标签）**：受主题/叙事影响，可作辅助。
4. **用户盲评（可选，成本高）**：从分层样本中抽 100–200 组，组内随机左右显示，用户选「更喜欢」；这是最干净但需要用户时间，不强制。

**数据字段（建议导出为只读 CSV，不写入 BirdTrace 数据库）**：

`photo_id, star(1-5/0), duplicate_group_id, species, bird_type, scene, light, subject_ratio, mode(perched/flight/behavior), width, height, image_variant(original/1920/640/256), published(bool), year, focal_length, iso, shutter, aperture, selected_for_portfolio(bool)`

**清洗规则**：

- 排除非鸟片、截图、拼图、严重后期合成、明显重复文件（按哈希/感知哈希）；保留同一重复组的多张用于 pairwise。
- 只用有 1–5 星的记录做 star 分析；0 星单独统计「未加星率」，不混入负类。
- 用**原图**做主评估；若只能用站上 webp，记录 variant，并单独做压缩对照。
- 记录拍摄年份；星级可能随时间变化，按年份分层或只用近 2–3 年。
- 若用户照片曾在公网发布，优先选**未公开原图**做验证，降低训练集污染风险。[S33]（推断）

### 4.3 样本量与分层

**样本量（SRCC 95% CI 半宽，Fisher z 近似，仅作规划）**：

| 目标 | 建议 n | 说明 |
|---|---:|---|
| 总体 SRCC，CI 约 ±0.10 | **≥400** | 约 400 张有星照片；若只有 659 张公开样本，CI 约 ±0.08，但仍有选择偏差 |
| 总体 SRCC，CI 约 ±0.15 | ≥175 | 只能算「粗看方向」 |
| 关键分层（林鸟/水鸟/飞版/弱光），CI 约 ±0.20 | **每层 ≥100** | 少于 100 只能描述，不能下分层结论 |
| 稀有分层，探索性 | 30–50 | CI 约 ±0.28–0.36，仅列个案/趋势 |
| 重复组 pairwise，AUC/配对准确率 | **≥100 组（200+ 张）** | 组内比较更稳；30 组只能当 pilot |
| 模型间配对比较 | 同一批 ≥300 张 | 用配对 bootstrap 比较 ΔSRCC/ΔAUC，不要只看两个独立 CI 是否重叠 |

**分层维度（建议预先固定 4–6 个，避免事后挑）**：

- **鸟种类群**：林鸟/鸣禽、猛禽、水鸟、涉禽、其他。
- **场景**：林间、芦苇/灌丛、水面/湿地、空中/飞版、人工环境/棚拍/动物园。
- **光线**：顺光、侧光、逆光、阴天、弱光。
- **主体占比**：<5%、5–15%、>15%（若无法检测，可人工抽样标注或用主体框）。
- **拍摄模式**：静态栖止、飞行、行为/互动、环境/群像。
- **来源**：原图 vs 压缩档；已发布 vs 未发布。

**分层原则**：每层单独报告 SRCC/PLCC/AUC/pairwise accuracy 与 n；小层合并或标「探索性」；**不跨层比较分数高低**。

### 4.4 指标与统计

**主指标**：

- **SRCC（Spearman）**：星级是有序的，主指标；对非线性单调关系稳健。
- **PLCC（Pearson）**：辅助；星级当等距有争议，仅作参考。
- **AUC（r≥4 vs r=3，排除 0 星）**：二分类「明显喜欢 vs 一般」的区分力；比把 0 星当负类更干净。另可报 **AUC（r≥4 vs r≤3，含 0 星）** 仅用于与 [I1] 可比，并明确 0 星是「未加星」而非「不喜欢」。
- **Pairwise accuracy（查重组内）**：对每个重复组，随机抽「用户保留 vs 用户淘汰」一对，看模型是否把保留的排更高；这是最贴近产品的指标。
- **Top-1 suggestion accuracy**：若组内按模型分取最高作为「建议保留」，用户实际保留是否就是它；比 pairwise 更严格。
- **Δ vs 现有规则**：在同一组上，比较「仅星级/清晰度/时间」与「加入 AI 分」的 pairwise accuracy；如果提升 < 3–5 个百分点或 CI 跨 0，不值得增加复杂度。[建议]

**不推荐作为主指标**：

- 「星级分类准确率」/「5 级一致率」：星级不是模型输出的同一量表，且 5 星与 4 星可能因记录价值反转；容易误导。
- 「阈值精确率/召回率」：产品不设硬阈值；只在讨论技术告警时使用。
- 跨数据集/跨模型直接比较绝对分数：量表不同，无意义。

**统计报告**：

- 2000 次 bootstrap（分层于星级/场景），报告 95% CI；模型间用**同一重采样**的配对 bootstrap 报告 Δ 的 CI。
- 预注册 1 个总体 + 4–6 个分层；分层结果多重比较需谨慎，标「探索性」。
- 报告 n、缺失、排除原因；不要把 r=0 当负类。

### 4.5 必须写清的样本偏差

1. **已发布作品 ≠ 完整照片库**：公开站 4,008 张已发布照片中，r=0 2,985 / r=3 395 / r=4 159 / r=5 469；这是用户筛选后的结果，低分尾部（废片、失焦、重复）被截断。用公开样本只能验证「已发布区间」，不能验证「自动预选是否会误杀废片/高星」。[I1][I2]
2. **星级是个人偏好，不是客观美学真值**：同一张照片的「美」与「记录价值/稀有度/情感」纠缠；5 星不必然比 4 星「更美」。模型与星级不一致，不等于模型错，也不等于用户错。
3. **不同鸟种/环境/风格不可公平比较**：林鸟暗部高 ISO、水鸟水面反光、飞版高速快门、棚拍/动物园干净背景，难度与审美惯例不同；全局 SRCC 会被构成比例影响。必须分层或在重复组内比较。
4. **r=0 是「未加星」不是「负类」**：0 星包含没来得及评、没兴趣、留着参考等；把它当负类会低估模型、也会误读 AUC。
5. **公开样本缺 1/2 星**：无法验证「非常差」的尾部；必须用本地库。
6. **来源/压缩偏差**：站上多为 1920 WebP，原图 vs WebP 的差异未知；256 档会系统性拉低分数。[I1] + 本轮
7. **单用户/单时期**：结论只对这位用户、这段时间的偏好成立，不能外推为「普遍鸟类美学」。
8. **数据污染**：已发布照片可能被网络训练集抓取；优先用未公开原图。[S33]（推断）
9. **标注者疲劳/顺序**：若做人工盲评，需随机左右/顺序、控制每组数量；否则会有位置偏差。

### 4.6 使用边界（硬约束）

- **只作辅助信息**：排序、推荐、回看、展示（展示场景只体现由 AI 辅助的次序，不显示未校准分数；结果需用户确认）；**绝不自动决定删除/淘汰**。
- **不做硬阈值**：不设「美学分 < X 就不要」；与「过片自动预选 v2 只分组 + 建议保留、不设质量硬阈值」一致。[I1]
- **只在同语境比较**：查重组内、同一次拍摄、同物种/同场景；不做全库跨物种排行。
- **用户星级优先**：星级 > 用户明确收藏/作品集 > 技术清晰度/美学相对排序；AI 不覆盖用户显式选择。
- **不对外宣称「客观美学分」**：界面用语应为「参考排序」「相似照片建议」，不显示未经校准的 1–10 小数。
- **模型版本可追溯**：若换模型，旧分数不混用；要么重算，要么在数据中附 model_version；不要在 RC2 静默切换。
- **技术质量只做提示**：高光溢出、严重欠曝、分辨率不足、明显噪点/压缩可作为提示，但不自动淘汰；慢门/追随/高 ISO 可能是艺术选择。
- **人工确认优先**：任何 AI 建议都需用户一键确认；默认不替用户做最终取舍。

### 4.7 建议的判定标准（不是硬性科学阈值）

- **值得继续研究**：查重组 pairwise accuracy 的 95% CI 下限 > 0.55，且相对现有规则的 Δ 下限 > 0（或至少 +3pp 的实用提升）；分层方向一致。
- **可作为弱辅助**：总体 SRCC ≥ 0.5 且 CI 下限 > 0.4；只能在同场景内展示，不做全局。
- **不值得产品化**：SRCC < 0.4，或相对现有规则无增量，或只在个别分层有效；此时保留现有简单规则。
- **绝对红线**：任何方案若在 r≥4 照片上产生 >2% 的「自动淘汰」误杀，直接否决；任何跨物种/跨场景的全局阈值，直接否决。[建议]

---

## 5. 应用场景建议

### 5.1 场景逐项建议

| 场景 | 建议 | 做到什么程度（简洁优先） | 数据依赖 | 主要风险 |
|---|---|---|---|---|
| **相似照片比较（查重组内）** | **建议做（已有）**，这是最匹配的场景 | 只在一个查重组内做相对排序；沿用「星级 > 美学 > 时间」的现有建议保留逻辑；**不设阈值、不自动删**；AI 分只在组内当排序键，不单独展示 | 查重组、星级、现有美学分、清晰度；同一组内物种/场景天然接近 | 模型偏爱干净背景/大主体，可能低估行为照；组内若混入不同场景/曝光，排序仍可能偏；需保留用户最终选择 |
| **优秀作品推荐** | **谨慎/低优先**；不建议做全局「AI 精选」 | 最多做「同次拍摄/同物种的回看候选」：在现有作品集/星级基础上，用 AI 分做同组内次序；不新增页面/徽章，不自动加入作品集 | 星级、作品集、同次拍摄分组；需要足够多的高星样本 | 推荐会强化模型偏好（干净、浅景深、鲜艳），让作品风格同质化；记录照/环境照被埋没；用户可能反感「AI 教我选片」 |
| **年度摄影年鉴** | **不建议 AI 自动选片** | 沿用用户星级/作品集/叙事主线；AI 最多在查重组内帮助排除近乎重复的备选，最终由用户定；不新增「AI 年度精选」 | 年度子集、星级、作品集、重复组 | 年鉴是个人记忆与叙事，不是美学排序；自动选片会丢「有故事但画面一般」的照片；跨场景比较不公平 |
| **个人摄影统计** | **建议做描述性统计，不建议 AI 美学均分排行** | 统计星级分布、焦段/光圈/ISO/快门偏好、鸟种/日期/地点、入选作品集比例；AI 分只可做「同场景分布」参考，不做「你今年美学 6.2 分」这类伪精确指标 | EXIF、星级、鸟种、时间、作品集 | 美学模型跨设备/光线/压缩漂移；均分会把「拍得难」与「拍得美」混为一谈；用户会把它当成绩单 |
| **照片排序与筛选** | **现有排序为主；不建议新增全局 AI 分排序/筛选** | 保留星级/时间/鸟种/地点排序；AI 分只在查重组内或同场景内可用；不新增「美学分 ≥ X」筛选器，不新增独立排序项 | 现有 metadata、星级、重复组 | 跨物种/跨场景排序不公平；阈值会误杀记录照；新增控件违背简洁原则；用户可能依赖伪精确分数 |
| **作品展示** | **不建议展示 AI 分/标签/徽章** | 展示由用户星级/作品集/手动策展决定；最多在后台用 AI 做同组去重，不改变展示顺序的可见逻辑；不显示 1–10 小数 | 用户策展、星级、作品集 | AI 分数把「讨喜」当「好」，会抹平个人风格；展示分数会引发比较焦虑；跨场景分数不可比；审美单一化 |

### 5.2 现阶段不建议自动化的维度

- **构图**：只可做水平线、主体占比、边缘裁切等「几何提示」，不可给「构图分」。
- **主体表现**：眼部对焦、头部朝向可辅助；神态/表现力不可自动打分。
- **光线**：曝光裁切/直方图可提示；用光美学、逆光/晨昏氛围不可自动打分。
- **背景**：虚化/杂乱度可提示；环境叙事、生境价值不可自动打分。
- **色彩**：白平衡/饱和度可提示；艺术调色、羽色自然性不可自动打分。
- **姿态与瞬间**：可做行为标签检测（如展翅、衔物），但「决定性瞬间」的 quality 不可自动打分。
- **画面平衡**：显著性/负空间可计算，但平衡是否成立需上下文。
- **艺术表现力 / 整体感染力**：不可自动化；只能作为人工策展/用户星级。

### 5.3 「不建议做」清单

1. **不建议**用 AI 美学分做全局排行榜/「年度最佳」自动评选。
2. **不建议**用任何绝对阈值做自动删除、自动淘汰、自动降级；包括「aesthetic < 3.5/4.5/5.0」。
3. **不建议**在跨物种、跨场景、跨光线条件的照片之间比较 AI 美学分。
4. **不建议**输出「构图/光线/背景/色彩」分维度 AI 分数或雷达图；现有模型无法可靠归因。
5. **不建议**新增「AI 美学」独立页面、按钮、筛选器、设置项、标签或徽章（违背简洁优先）。
6. **不建议**在 RC2 期间切换模型或重算美学分；任何替换都应作为独立后续任务。
7. **不建议**把用户 659 张已发布作品当作训练集微调模型；选择偏差 + 小样本 + 标签混合，会过拟合个人偏好。
8. **不建议**把稀有度/鸟种价值折进美学分，或把美学分折进稀有度分；两者独立。
9. **不建议**默认用云端 VLM（GPT-4V 等）；本地优先与隐私是硬约束；如需解释/对话，应作为用户主动触发的可选实验，不是默认功能。
10. **不建议**对用户展示未经校准的 1–10 小数、百分位或「超过 90% 用户」之类伪精确表述。
11. **不建议**用技术质量指标（拉普拉斯/BRISQUE/NIQE）自动判定废片；只可做提示。
12. **不建议**把「棚拍/动物园/诱拍」的美学高分当作野外摄影价值；伦理/真实性应独立。

### 5.4 与现有产品原则的衔接（建议）

- **复用现有 `photos.aesthetic` 字段**：不新增第二套分数；如果未来换模型，必须整体重算并记录版本，避免同一库中两种量表混用。
- **查重组内排序是唯一天然合适的 AI 使用点**：查重组内物种/场景相近，且已有「建议保留」交互；AI 只影响组内顺序，不改变「是否保留」的最终决定权。
- **不把 AI 分数写进 `.birdtrace.json` 作为查询源**：SQLite 是唯一查询源；镜像只做同步/恢复；AI 分数如需同步，仍以 SQLite 为准。
- **年鉴/作品集保持用户主权**：AI 最多做「去重/同组备选」，不做「自动入选」。
- **统计页只展示可解释的描述性统计**：星级、焦段、光圈、ISO、鸟种、时间；不要展示「AI 美学均分」作为成绩。
- **模型许可先于模型精度**：若 BirdTrace 继续以 AGPL 分发，TOPIQ 的 NC 权重是实际风险；在法务结论前，不要在 RC2 扩大对它的依赖（如新增字段/训练/展示）。

---

## 6. 结论与下一步建议

### 6.1 结论

1. **对象与边界**：BirdTrace 评的是照片，不是鸟种；稀有度、记录价值、伦理合规都不应进入美学分。常见鸟拍得好，应得高美学评价；稀有鸟记录照可以高星但美学分不必高。赛事规则与 iRateBirds 都支持这一分离。[S25][S26]
2. **维度可靠性**：九个美学维度里没有「可无人审查自动定分」的；构图/主体/光线/背景/色彩/平衡只有部分子项可计算；姿态/瞬间、艺术表现力、整体感染力必须人工。技术质量可以独立做告警（裁切、严重噪点、分辨率、全局模糊），但不能与美学混成一个总分。
3. **方法选择**：通用端到端模型（NIMA/CLIP/MUSIQ/TOPIQ）在 AVA 上的 SRCC 0.61–0.79，VLM（Q-Align/Q-ReAlign）0.80–0.83，但都是「与平均人类评分排名相关」，不是「鸟片美学准确率」；Q-Align/Q-ReAlign 更重、更贵、许可/代码更复杂。BirdTrace 现阶段最实用的是现有 TOPIQ 的组内相对排序，不是换更大模型。
4. **实测结论**：NIMA 6.4MB / Apache-2.0 / 4–6ms 纯推理，已验证可跑；在 659 张已发布样张上 AUC 0.663，与 TOPIQ 的 0.660 无显著差异；256 压缩档掉 0.60（TOPIQ 掉 1.43）；NIMA 是许可安全的轻量兜底，但不是精度升级。两者都无法解决「行为/记录价值看不见」和「绝对阈值不可靠」。
5. **产品结论**：AI 只做辅助排序/展示，绝不自动删除；只在查重组内/同场景内比较；不新增 AI 页面/按钮/设置/分维度评分；年鉴与作品展示由用户主权决定；RC2 不应被本专项影响。

### 6.2 下一步建议（研究，不是 RC2 改动）

1. **先补完整库验证，而不是换模型**：用本地库（含未发布/废片/0 星）导出只读 CSV，按第 4 节协议做分层 + 查重组 pairwise；这是回答「AI 是否有用」的唯一可靠路径。
2. **建立内部 pairwise 基准**：从查重组抽 100–200 组「用户保留 vs 淘汰」；这比 659 张星级 SRCC 更贴近产品，也能直接评估「建议保留」。
3. **NIMA vs TOPIQ 的许可/精度对照**：若法务认为 TOPIQ 的 NC 权重不可接受，在同一完整库上对比 NIMA 与 TOPIQ 的组内 pairwise；只有 NIMA 不劣化（Δ 下限 > 0）才考虑替换，并整体重算分数。
4. **Q-ReAlign 分两步评估**：先在无 GPU 开发机用 CPU 跑 **Mini 0.8B（2.2GB）**，在 100–200 张分层子集 + 50–100 个查重组上验证协议；再在 RTX 5080 16GB 上用 **Lite 4B（10.35GB BF16，峰值约 10.27GB）** 跑同一子集，batch=1、短 prompt、aesthetic 任务；不要跑全量 659 张 CPU 版。重点看「同组排序是否更好」，而不是只看 AVA SRCC。[S15][S16][S17][S35]
5. **技术质量独立试点**：只在导入/查重提示中试验「高光溢出、严重欠曝、分辨率不足、明显噪点」等可解释告警；不进入美学评分，不自动淘汰。
6. **许可梳理（RC2 后）**：确认 TOPIQ 权重 CC BY-NC-SA 4.0 与 BirdTrace AGPL-3.0 分发的兼容性；如风险成立，NIMA（Apache-2.0）或 Q-ReAlign 权重（Apache-2.0，但仓库代码许可待确认）是备选；本报告不构成法律意见。
7. **产品语言**：若未来展示任何 AI 排序，用「参考排序/相似照片建议」而非「美学评分」；不显示无校准的小数；不跨场景比较。

### 6.3 本报告局限

- 仅使用 659 张**已发布**样张，存在选择偏差；无完整库、无 1/2 星、无未发布废片。
- 只实测 NIMA（LiteRT 端口），未与 idealo 原始 Keras 权重逐张对齐；CLIP 探针、MUSIQ、TOPIQ、Q-Align、Q-ReAlign 均未实测。
- 维度可靠性判断基于文献 + 鸟摄实践 + 小样本观察，不是大规模用户研究。
- 模型许可信息以 2026-12-19 的仓库/模型卡为准，可能随上游变化；不构成法律意见。
- 未检索到公开的逐张鸟片美学基准；若后续出现，应重新评估。

---

## 附录 A：模型比较速查表

| 候选 | 许可 | 体积 | CPU | 分数 | 一句话定位 |
|---|---|---:|---:|---|---|
| NIMA MobileNet | Apache-2.0 | 6.4MB | 4–6ms 纯推理 | 1–10 | 最轻、许可安全；通用粗排；无解释 |
| LAION/CLIP 探针 | Apache-2.0（CLIP MIT） | 1.71GB+3.7MB | 0.5–1.3s | ~1–10 | 语义强但部署重；风格/写实偏好 |
| MUSIQ-ava | Apache-2.0 | 109MB | 0.6–1.7s | 1–10 / 0–100 随 checkpoint | 多尺度技术强；美学通用 |
| TOPIQ-IAA Res50 | 代码 NC + 权重 CC BY-NC-SA | 294MB | 0.25–0.55s | 1–10 | BirdTrace 现用；轻；弱相关；许可风险 |
| TOPIQ-NR | 同上 | 181MB | 1.1–2.8s | ~0–1 | 技术质量，不是美学 |
| Q-Align | S-Lab NC / HF MIT 冲突 | 16.4GB | CPU 不实用 | 1–5 | 7B 级高精度但重、非商用 |
| Q-ReAlign Mini | 权重 Apache-2.0；代码待确认 | 2.2GB | CPU 可跑（未实测） | 0–1 | 最值得试的轻量 VLM |
| Q-ReAlign Lite | 同上 | 10.35GB | CPU 不实用 | 0–1 | 5080 16GB 可小规模对照；实际 5.17B |
| Q-ReAlign Pro | 同上 | 18.82GB | 不可行 | 0–1 | 超 16GB，不推荐 |
| GPT-4V/云端 VLM | 服务条款 | — | 网络 | 文本/自定 | 隐私/成本/漂移；不默认 |
| BRISQUE/NIQE | 随实现 | 小 | 0.1–0.4s | 0–100 / 0–∞ | 技术指标，不测美学 |
| 拉普拉斯方差 | 算法 | — | <ms | 无范围 | 对焦辅助，受纹理/噪点影响 |

## 附录 B：复现材料（均在 `_tmpB`，未触碰 BirdTrace 目录）

- venv：`D:\tmp2\research_rarity_aesthetics\_tmpB\.venv`
- 脚本：
  - `D:\tmp2\research_rarity_aesthetics\_tmpB\scripts\nima_eval.py`（4 样片 + 659 张 + 指标/TopIQ 对比）
  - `D:\tmp2\research_rarity_aesthetics\_tmpB\scripts\nima_comp.py`（60 张压缩子集）
- 模型：
  - `D:\tmp2\research_rarity_aesthetics\_tmpB\models\nima\nima_aesthetic_fp16.tflite`
  - `D:\tmp2\research_rarity_aesthetics\_tmpB\models\nima\nima_technical_fp16.tflite`
- 输出：
  - `D:\tmp2\research_rarity_aesthetics\_tmpB\out\nima_4samples.json`
  - `D:\tmp2\research_rarity_aesthetics\_tmpB\out\nima_659.json`
  - `D:\tmp2\research_rarity_aesthetics\_tmpB\out\nima_comp.json`
  - `D:\tmp2\research_rarity_aesthetics\_tmpB\out\nima_tech_4samples.json`
- 样片目录（只读）：`D:\tmp2\_rc1_fix_evidence\eval_aes\imgs`
- 现行基线报告（内部）：`D:\tmp2\_rc1_fix_evidence\eval_aes\AES_THRESHOLD_EVAL.md`

---

## 参考来源

### BirdTrace 内部资料

- [I1] BirdTrace 美学阈值评估报告（内部，2026-12-19）：`D:\tmp2\_rc1_fix_evidence\eval_aes\AES_THRESHOLD_EVAL.md`；含 659 张抽样、TOPIQ 分数、AUC、压缩差异、r≥4 低分个案。
- [I2] 样本元数据（内部）：`D:\tmp2\_rc1_fix_evidence\eval_aes\sample_meta.json`；4,008 张全库星级分布、659 张抽样计划。

### 外部来源

- [S1] Talebi & Milanfar, *NIMA: Neural Image Assessment*, IEEE TIP 2018. https://arxiv.org/abs/1709.05424
- [S2] idealo/image-quality-assessment（NIMA MobileNet，Apache-2.0；AVA/TID2013 权重与指标）. https://github.com/idealo/image-quality-assessment
- [S3] litert-community/NIMA-LiteRT（NIMA FP16 TFLite 端口，Apache-2.0；模型卡与输入/输出说明）. https://huggingface.co/litert-community/NIMA-LiteRT
- [S4] christophschuhmann/improved-aesthetic-predictor（CLIP+MLP 美学预测，Apache-2.0；`simple_inference.py`/`train_predictor.py`）. https://github.com/christophschuhmann/improved-aesthetic-predictor
- [S5] openai/clip-vit-large-patch14（CLIP ViT-L/14 模型卡与权重体积）. https://huggingface.co/openai/clip-vit-large-patch14
- [S6] Ke et al., *MUSIQ: Multi-scale Image Quality Transformer*, ICCV 2021. https://arxiv.org/abs/2108.05997
- [S7] google-research/musiq（官方 checkpoint 与推理说明，Apache-2.0）. https://github.com/google-research/google-research/tree/master/musiq
- [S8] Chen et al., *TOPIQ: A Top-down Approach from Semantics to Distortions for Image Quality Assessment*, IEEE TIP 2024. https://arxiv.org/abs/2308.03060
- [S9] chaofengc/IQA-PyTorch（PolyForm Noncommercial 1.0.0 + NTU S-Lab；README/LICENSE/模型配置）. https://github.com/chaofengc/IQA-PyTorch
- [S10] chaofengc/IQA-PyTorch-Weights（权重列表与 CC BY-NC-SA 4.0 许可）. https://huggingface.co/chaofengc/IQA-PyTorch-Weights
- [S11] IQA-PyTorch Benchmark（AVA/KonIQ 等结果，含 topiq_iaa_res50、qalign、laion_aes、brisque、niqe）. https://iqa-pytorch.readthedocs.io/en/latest/benchmark.html
- [S12] IQA-PyTorch Efficiency Benchmark（CPU/GPU 耗时与 GPU 峰值显存 CSV）. https://github.com/chaofengc/IQA-PyTorch/blob/main/tests/Efficiency_benchmark.csv
- [S13] Q-Future/Q-Align（Q-Align/OneAlign，mPLUG-Owl2 骨干；S-Lab License 1.0）. https://github.com/Q-Future/Q-Align
- [S14] q-future/one-align（模型卡；MIT；1–5 分；AVA IAA 0.823）. https://huggingface.co/q-future/one-align
- [S15] Q-Future/Q-ReAlign（Q-ReAlign 0.8B/4B/9B；Qwen3.5-VL；AVA 结果表；用法）. https://github.com/Q-Future/Q-ReAlign
- [S16] q-future/Q-ReAlign-Mini-0.8B（模型卡；Apache-2.0；1.107B；2.21GB；[0,1] 分）. https://huggingface.co/q-future/Q-ReAlign-Mini-0.8B
- [S17] q-future/Q-ReAlign-Lite-4B（模型卡；Apache-2.0；5.175B；10.35GB）. https://huggingface.co/q-future/Q-ReAlign-Lite-4B
- [S18] q-future/Q-ReAlign-Pro-9B（模型卡；Apache-2.0；9.41B；18.82GB）. https://huggingface.co/q-future/Q-ReAlign-Pro-9B
- [S19] Qwen/Qwen3.5-0.8B（Qwen3.5 原生多模态模型卡；Apache-2.0；0.8B）. https://huggingface.co/Qwen/Qwen3.5-0.8B
- [S20] OpenAI, *GPT-4V(ision) System Card*（2023；视觉能力/局限）. https://cdn.openai.com/papers/GPTV_System_Card.pdf
- [S21] OpenAI, Vision guide（图像输入、detail 计费）. https://platform.openai.com/docs/guides/vision
- [S22] Murray, Marchesotti & Perronnin, *AVA: A Large-Scale Database for Aesthetic Visual Analysis*, CVPR 2012. https://doi.org/10.1109/CVPR.2012.6247954
- [S23] Kong et al., *Photo Aesthetics Ranking Network with Attributes and Content Adaptation*, ECCV 2016（AADB）. https://arxiv.org/abs/1606.01621
- [S24] Hou, Yang & Lin, *Object-level Attention for Aesthetic Rating Distribution Prediction*, ACM MM 2020（AVA 鸟特写 2,317 张/1,885 张 >5 的偏差）. https://doi.org/10.1145/3394171.3413695 ；PDF：https://dr.ntu.edu.sg/server/api/core/bitstreams/dbc52736-3d1c-4141-8cf6-a9fa241c5bf7/content
- [S25] Haukka et al., *The iratebirds Citizen Science Project: a Dataset on Birds' Visual Aesthetic Attractiveness to Humans*, Scientific Data 2023. https://www.nature.com/articles/s41597-023-02169-0 （PMC：https://pmc.ncbi.nlm.nih.gov/articles/PMC10198970/）
- [S26] Audubon Photography Awards Official Contest Rules（技术 33%/原创 33%/艺术 34%；无稀有度评分；伦理门）. https://www.audubon.org/photography/awards/official-contest-rules
- [S27] Cornell Lab Bird Academy, *Bird Photography with Melissa Groo*（眼锐、眼神光、背景、平视、头部朝向、均匀光线）. https://academy.allaboutbirds.org/free-preview-bird-photography-with-melissa-groo/
- [S28] Bird Photographer of the Year, *Judging Bird POTY: How we decide the winners*（不按物种/稀有度评判；搜索摘要，站点本轮直接抓取超时）. https://bpoty.squarespace.com/news/judging-bird-poty-how-we-decide-the-winners
- [S29] Mittal, Moorthy & Bovik, *No-Reference Image Quality Assessment in the Spatial Domain*（BRISQUE）, IEEE TIP 2012. https://doi.org/10.1109/TIP.2012.2214050
- [S30] Mittal, Soundararajan & Bovik, *Making a "Completely Blind" Image Quality Analyzer*（NIQE）, IEEE SPL 2013. https://doi.org/10.1109/LSP.2012.2227726
- [S31] Gu et al., *A Survey on LLM-as-a-Judge*（LLM 评委的可靠性/偏差综述）. https://arxiv.org/abs/2411.15594
- [S32] Zheng et al., *Judging LLM-as-a-Judge with MT-Bench and Chatbot Arena*（位置/冗长/自我增强偏差）. https://arxiv.org/abs/2306.05685
- [S33] Taylor et al., *The Algorithmic Gaze of Image Quality Assessment: An Audit and Trace Ethnography of the LAION-Aesthetics Predictor*, FAccT 2026. https://arxiv.org/abs/2601.09896
- [S34] OpenAI Help Center, *Sharing feedback, evaluation and fine-tuning data, and API inputs and outputs with OpenAI*（API 数据默认不训练、保留/共享设置）. https://help.openai.com/en/articles/10306912
- [S35] NVIDIA, *GeForce Laptop GPU Compare*（RTX 5080 Laptop 16GB GDDR7）. https://www.nvidia.com/en-us/geforce/laptops/compare/

---

*报告完。以上产品建议均为「建议」，不改变 RC2；所有外部数字与许可请以来源链接的当前版本为准。*
