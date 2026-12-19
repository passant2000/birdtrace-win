# BirdTrace（鸟迹）鸟种稀有度体系专项研究报告

- 研究日期：2026-12-19（UTC）
- 研究性质：独立研究、论证与产品设计；**未修改 BirdTrace 源码，未执行任何 git 命令，未运行 BirdTrace 构建/测试/打包**。
- 研究方式：外部资料检索 + 官方条款/文档阅读 + curl / WebFetch 实测；临时文件仅写入 `D:\tmp2\research_rarity_aesthetics\_tmpA\`。
- 证据标签约定：
  - **【已验证】** 本轮通过 curl/WebFetch 亲测或直接抓取原文核对；
  - **【未实测】** 仅阅读官方文档/二手资料，未亲测或未直接抓取原文；
  - **【推断】** 基于已验证事实的逻辑推演；
  - **【建议】** 产品/模型设计意见，不是事实声明。

---

## 0. 摘要（先给结论）

1. **稀有度不是物种的单一属性，而是「物种 × 区域 × 季节 × 观测努力」下的相对量。** 必须把「稀有度（频率/可遇见性）」与「居留型（留鸟/夏候鸟/冬候鸟/旅鸟/漂鸟/迷鸟）」拆成两个轴，把「全球/国家/省/本地」拆成四层；不应合成一个“稀有度总分”。【建议】【推断】
2. **在中国，覆盖度最高且明确可署名再利用的数据是 GBIF 上的 eBird EOD（CC BY 4.0，年度更新）。** 实测 GBIF 中国鸟类（Aves）记录 5,680,063 条，其中 eBird EOD 5,104,756 条（89.9%）；但 eBird EOD 不含观测努力/完整名录字段，且省份、城市、物种间努力度偏差极大，记录数不能直接当稀有度。【已验证】【推断】
3. **可直接支撑 BirdTrace 的“现成稀有度数据”目前不存在：** eBird API 需个人密钥、非商用、不得再分发；eBird Status & Trends 条款明确禁止“作为软件的一部分”再分发；IUCN 禁止再分发且 API 限制 app/可视化用途；birdreport.cn 无公开 API、禁止技术手段取数与商业利用；BirdLife 禁止转发和再发布。**因此 RC2 及之后短期内，最稳妥的产品形态是“静态权威标签（居留型/保护等级/IUCN/中国红色名录）+ 个人层统计（个人首次/个人低频）”，区域报告率须先获许可、拿到含分母的数据并回测阈值后再上；任何“数据不足”都不得标为稀有。**【已验证】【建议】

---

## 1. 稀有度定义与评价标准

### 1.1 两个不能混用的轴：稀有度 vs 居留型

**居留型（居留类型/居留状态）** 描述的是物种在某个地区与季节的“出现性质”，是定性、区域相关的。常见中文定义（以中国科学院沈阳应用生态研究所科普页为准）：

| 居留型 | 定义 | 备注 |
|---|---|---|
| 留鸟 | 一年四季都生活在同一地区、不进行季节性迁徙的鸟类 | 局部可作垂直移动，仍归留鸟 |
| 夏候鸟 | 在特定地区繁殖但不在该地越冬、秋季南迁的鸟类 | 春来秋走 |
| 冬候鸟 | 在某一地区越冬但不繁殖、次年春季北返繁殖地的鸟类 | 秋来春走 |
| 旅鸟 | 迁徙途中短暂停留、不在当地繁殖也不越冬的鸟类 | 通常在春秋迁徙季出现 |
| 漂鸟 | 非繁殖期离开繁殖地、在一定区域内不定向游荡的鸟类 | 中文用法不如前四类统一，部分文献与“迷鸟/游荡鸟”混用；本次抓取的两处科普来源未定义该词，此处为通说概述【未实测/推断】 |
| 迷鸟（流浪鸟） | 因气象等突发原因偏离正常分布区或迁徙路线、出现在异地的个体 | 偶发、非规律；不是频率档 |

来源：中国科学院沈阳应用生态研究所科普页（留鸟/夏候鸟/冬候鸟/旅鸟定义）<https://iae.cas.cn/sycsz/xwgg/kphd/202504/t20250429_7638511.html>；搜狐科普文（含留鸟、繁殖鸟、夏候鸟、冬候鸟、旅鸟、迷鸟的通俗定义）<https://www.sohu.com/a/556759632_121390812>。【已验证：页面内容已抓取】

**关键点：**

- 居留型是**区域相关**的。同一物种在 A 省是留鸟，在 B 省可能是夏候鸟或旅鸟；不能给物种只打一个全球居留型标签。【推断】
- **“迷鸟”不是“罕见”的同义词**，而是“出现在正常分布/迁徙路线之外”的定性判断，通常需要区域名录、稀有记录评审或专家/人工确认；不能仅凭报告率低自动判定。【建议】
- 因此产品上应当把“稀有度档”与“居留型标签”**并列显示、互不替代**：例如「居留型：旅鸟；本地稀有度：春季常见（数据足够时）/ 数据不足（数据不足时）」。

### 1.2 「常见 / 较常见 / 少见 / 罕见 / 迷鸟」的可操作定义框架

**判定依据：报告率（reporting rate / frequency），而不是原始记录数。** eBird 对 frequency 的官方定义是：在指定日期范围与区域内，**报告了该物种的完整名录（complete checklist）占全部完整名录的比例**；只有完整名录才能把“未列出”当作“未记录到”，从而提供有效的分母。eBird 的条形图（Bar Charts）即按此频率分档：≥0.6、0.4–0.6、0.3–0.4、0.2–0.3、0.1–0.2、0.05–0.1、0.01–0.05、0.003–0.01、0–0.003。来源：eBird Glossary <https://ebird.freshdesk.com/en/support/solutions/articles/48000948655>；eBird Bar Charts 说明 <https://ebird.freshdesk.com/en/support/solutions/articles/48001255130>。【未实测：官方帮助文档，经检索摘要核对】

**三类依据的分工（建议）：** ① **报告率/频率**——用于区域层的“常见/较常见/少见/罕见”分档（核心依据）；② **分布范围**——用于全球层的分布广度/特有性判断，以及辅助判断“迷鸟”（是否超出正常分布区），不替代区域报告率；③ **保护等级（IUCN/国家重点/中国红色名录）**——只作为独立状态标签，不参与稀有度分档。【建议】

**建议的可操作定义（需用真实数据回测，非既定标准）：**

| 标签 | 报告率 p（区域 × 4 周窗口，完整名录） | 直观含义 | 备注 |
|---|---|---|---|
| 常见 | p ≥ 20% | 每 5 份完整名录至少 1 份记录 | 近似 eBird 频率 0.2 以上档 |
| 较常见 | 5% ≤ p < 20% | 每 20 份名录约 1–4 份 | 近似 0.05–0.2 |
| 少见 | 1% ≤ p < 5% | 每 100 份名录约 1–5 份 | 近似 0.01–0.05 |
| 罕见 | p < 1% | 每 100 份名录不足 1 份 | 可内部再分“极罕见”（<0.1%），但不单独作为用户标签 |
| 迷鸟（流浪鸟） | 不作为频率档；**独立标记** | 出现在正常分布区/迁徙路线之外，经区域名录/稀有记录评审/人工确认 | 可与任一频率档并列；不得由低 p 自动推出 |

- 上述 20%/5%/1% 阈值与 eBird 频率档位大致对齐，便于解释；但是否适合中国各省、各季节，必须用真实数据回测后再定。【建议】
- **备选方案：区域内分位法**（如按区域物种年最大周报告率排序，前 20% 常见、20–45% 较常见等）。不推荐单独使用：区域物种数、季节、数据覆盖差异会让“分位”强制制造稀有物种；建议“绝对阈值为主、分位法仅用于校准”。【建议】
- **“罕见”不能只看 p**：当分母太小或阳性记录太少时，必须落到“数据不足”（见 1.5）。【建议】

### 1.3 全球稀有度与地区稀有度：为什么不能只用一个全球等级

**全球层、国家层、省级/市级层、本地/个人层回答的是不同问题：**

| 层 | 回答的问题 | 候选数据 | 现阶段可呈现 |
|---|---|---|---|
| 全球层 | 全球分布多广？是否狭域/特有种？全球受威胁程度？ | IUCN Red List、BirdLife 分布图、eBird Status & Trends（全球但不完整） | 静态标签：IUCN 等级（VU/EN 等）、中国特有种标记（若可用） |
| 国家层 | 在中国是否受保护？中国红色名录等级？中国居留型？ | 《国家重点保护野生动物名录》（2021）、《中国脊椎动物红色名录》（2016/2020）、《中国鸟类分类与分布名录》、中国鸟类名录 | 静态标签：国家一级/二级、中国红色名录等级、居留型 |
| 省级/市级层 | 在我省/市、这个季节多常见？ | eBird API/GBIF EOD/birdreport（均受限，见第 2 节） | 多数情况下只能给“居留型 + 数据不足”；有合格数据时给报告率档 |
| 本地/个人层 | 我/这个观鸟点见过几次？ | 本地 SQLite 照片/观察记录 | 个人首次、个人拍摄次数、个人低频标记 |

**为什么不能只用一个全球等级：**

1. **尺度错位：** 全球范围大小不等于局部可遇见性。以丹顶鹤（*Grus japonensis*）为例：iNaturalist API 返回其 IUCN 等级为 VU（易危）【已验证】；GBIF 全球记录 8,332 条，中国 1,242 条（占 14.9%），其中江苏 467 条、山东 231 条、黑龙江 149 条（合计 847 条，占中国记录 68.2%）【已验证】。这说明同一物种在不同省份的“局部可遇见性”差异极大，不能用一个全球等级代替。【推断：记录数受努力度影响，但空间集中趋势明确】
2. **评估目标不同：** IUCN Red List 的 Categories and Criteria 是**灭绝风险评估**，不是稀有度分类；页面明确说明 Red List 是对物种进行 extinction risk assessment 的清单，并未把“rarity”列为类别。来源：<https://www.iucnredlist.org/assessment/red-list-categories-and-criteria>。【未实测：页面内容已抓取】
3. **数据覆盖不同：** eBird Status & Trends 的 2025 版虽覆盖 2,974 个物种，但完整建模集中在北美（1,993 个候选种中 1,795 个，约 90%）、智利（301/313，96%）、新西兰（143/158，90%）；中国并不在“完整覆盖”之列。来源：eBird S&T FAQ <https://science.ebird.org/en/status-and-trends/faq>。【未实测：官方 FAQ，已抓取】
4. **保护等级 ≠ 稀有度：** 国家重点保护名录反映法律保护需求；IUCN 反映灭绝风险；两者都可能把“局部常见但全球受威胁”的物种列为高等级，也可能包含并不罕见的物种。把它们当“稀有度”会误导用户。【推断】

**「本地常见但全球稀有」与「全球常见但本地罕见」的呈现建议：**

- **本地常见但全球稀有**：全球层显示 IUCN 等级/全球范围；省级层显示“局部记录集中/迁徙期常见（数据足够时）”；并加注“局部常见不等于全球不稀有”。例如丹顶鹤在江苏/山东的停歇地记录高度集中，但 IUCN 为 VU——产品上应并列呈现，不能因为本地常见就降级全球等级。【已验证：IUCN VU、GBIF 省份分布；推断：局部可遇见性】
- **全球常见但本地罕见**：全球层显示“全球广布/无危”；省级层显示“本省罕见/未记录（数据不足）”；并解释“分布边缘/记录不足/季节不对”都可能导致本地罕见。没有省级数据时直接显示“数据不足”，不要用全球等级反推本地稀有。【建议】
- **呈现格式（示例）：**
  - 全球：IUCN 易危（VU，IUCN 2026-2）
  - 中国：国家重点保护等级 / 中国红色名录等级（按名录）
  - 江苏：迁徙期局部记录集中；本省周报告率：数据不足
  - 个人：首次记录（2026-xx-xx）
  
  每层都带来源/版本，**不求和、不加权、不出总分**。【建议】

### 1.4 季节与迁徙：同一物种在同一区域随季节/周变化

- 同一物种在同一区域可以是“春季迁徙期常见、夏季罕见/未记录、秋季较常见、冬季罕见”。年度平均值会把这种结构抹平，因此**稀有度至少要支持“区域 × 周”粒度**，或在没有周数据时只显示居留型/季节文字，不给年度单一稀有度。【推断】
- 候选数据能力：
  - eBird Status & Trends：相对丰度按 **52 周**、**3 km × 3 km** 建模；趋势为 27 km、单季（繁殖/非繁殖），且趋势数据止于 2022 年。来源：eBird S&T FAQ <https://science.ebird.org/en/status-and-trends/faq>。【未实测】
  - eBird 网站 Bar Charts：按周显示 frequency；但**没有公开 API 直接返回“物种 × 区域 × 周”的报告率**（见第 3 节）。【已验证：eBird API 无对应端点；未实测：网站功能】
  - 中国观鸟记录中心：年报以模型制作分布图（2023 年报更新 1,291 种分布图，据公开报道）；非机器可读 API。【未实测】
  - GBIF EOD：含 `eventID`（名录编号）但无 effort/complete checklist 字段（实测 `samplingProtocol`、`sampleSizeValue` 为空）；理论上可按 eventID 近似“报告该物种的名录数/总名录数”，但无法筛完整名录，只能做粗略近似。【已验证字段；推断可行性】
- **数据层建议：** 以 52 周为行、4 周环形滑动窗口平滑；每格存 `n_checklists`、`n_reported`、`reporting_rate`、置信区间、`data_status`；展示时可用“春季常见/冬季罕见”的文字摘要，不必在 UI 上画完整曲线（简洁优先）。【建议】
- **重要限制：** 在没有“完整名录分母”的情况下，不要从原始记录数推算周频率；GBIF EOD 的 eventID 近似也应在结果中标注“近似/非完整名录校正”。【建议】

### 1.5 「数据不足 ≠ 稀有」：最小样本量与呈现方式

**原则：没有足够的分母，就没有稀有度结论。** “没记录到”可能是稀有，也可能是没人去、没被看到、不在季节、物种难发现；必须区分“未记录（数据不足）”和“已评估为罕见”。【推断】

**建议的最小样本阈值（省级/4 周窗口；需回测校准）：**

| 区域级别 | 最小完整名录数 N | 最小阳性名录数 n_reported | 不满足时 |
|---|---|---|---|
| 省级（CN-XX） | ≥ 50 | ≥ 5 | 数据不足 |
| 国家级（CN） | ≥ 200 | ≥ 10 | 数据不足 |
| 市级（参考级） | ≥ 30 | ≥ 3 | 数据不足/仅参考 |

**补充条件：**
- N ≥ 50 但 n_reported = 0：标「未记录（有效名录 N 份）」；不要标「罕见」，更不要标「迷鸟」。
- 1 ≤ n_reported < 5：标「数据不足（记录过少）」；即使点估计 p < 1% 也不评级。
- 计算 95% 置信区间（Wilson）；若区间过宽（例如上界 > 20% 或宽度 > 15 个百分点）→「数据不足」。
- 年度标签建议至少覆盖 2–3 个年份或累计 N ≥ 100；否则只给“本年度数据不足”。【建议】

**eBird 的既有先例（说明“低频率”与“可建模”之间有很大门槛）：**
- eBird Status & Trends 候选物种需在任一国家达到年报告频率 ≥ 0.01%；基础模型要求每个 stixel 至少 50 份完整名录且至少 10 次物种探测；2023 版把每个 stixel 的最小名录数从 500 提高到 1,000。来源：eBird S&T FAQ <https://science.ebird.org/en/status-and-trends/faq> 与 ebirdst product changelog <https://ebird.github.io/ebirdst/articles/product-changelog.html>（经检索摘要核对）。【未实测】
- 这说明：连 eBird 这样的全球平台也要用高门槛才敢给“低频率”物种建模；BirdTrace 若只有小样本，必须更保守。【推断】

**呈现建议：**
- 不显示“稀有度：罕见”，而显示“数据不足：本区域本周仅 N 份完整名录（需 ≥ 50 份）”。【建议】
- 可以把“数据可信度”作为独立小标签（高/中/低/不足），但不要与稀有度混成一个分数。【建议】

---

## 2. 数据来源核查

### 2.1 数据来源核查表（覆盖、许可、API、更新、精度、偏差）

#### 表 2-1：覆盖与能力

| 来源 | 覆盖范围与粒度 | API / 密钥 / 配额 | 更新频率 | 地理精度 |
|---|---|---|---|---|
| **eBird API v2** | 全球；观测记录、区域最近观察、历史某日观察、区域物种列表、分类系统、区域按日统计；**无“物种 × 区域 × 周报告率”端点**；区域统计为按日 contributor/checklist/species 数 | 需个人 API Key（`X-eBirdApiToken` 请求头）；key 在 <https://ebird.org/api/keygen> 生成；**官方未公布数值配额**，仅禁止影响服务器稳定性/过度批量；实测无 key/无效 key 为 403 空响应；`/v2/ref/taxonomy/ebird` 无需 key 可 200（响应很大、本环境下载超时） | 观测近实时；区域统计按日；分类随 eBird 更新 | 点级经纬度；敏感种隐藏/脱敏；`locationPrivate` 等字段 |
| **eBird Status & Trends（含 st-download API）** | 2025 版 2,974 个物种；3 km 相对丰度、52 周；趋势 27 km、842 个物种（止于 2022）；全球但不完整（北美约 90%、智利 96%、新西兰 90%；中国不在完整覆盖内）；数据格式 GeoTIFF/GPKG/CSV，R 包 `ebirdst` | 需访问 key（`https://ebird.org/st/request`）；`st-download.ebird.org/v1/list-obj/{version_year}/{species_code}?key=...` 与 `/v1/fetch?objKey=...&key=...`；R 包 `ebirdst`；**未实测 key** | 年度/交错发布：2025 秋无新版；2026 Status、2027 Trends；当前趋势止于 2022 | 3 km 栅格；范围多边形 9/27 km |
| **GBIF Occurrence API + eBird EOD** | 全球；物种匹配、发生记录搜索、country/stateProvince/datasetKey/year 等 facet；`occurrence/search` 返回 count；eBird EOD（Dataset type SAMPLING_EVENT）与 iNat、Observation.org 等数据集 | 搜索无需认证；批量/下载用 `occurrence/download/request`（需认证）；无固定配额，服务器负载高时 429；官方建议脚本超 15 分钟改用下载 API | eBird EOD **年度**（pubDate 2026-10-01，modified 2026-10-27）；iNat 周更；各数据集不同 | 点级 lat/lng；`stateProvince`；部分数据集泛化/脱敏；eBird EOD 不含 effort |
| **IUCN Red List API + 空间数据** | 全球物种评估；v4 API；分类/栖息地/威胁/分布等；空间数据经高级搜索/下载入口；当前版本 2026-2 | v4 需 token（免费账户申请）；无 token 实测 403 `{"error":"Forbidden"}`；v3 无 token 实测 Cloudflare 403 挑战；无公开数值配额，滥用可限流/吊销 token；商业严格禁止 | 约半年一次（Red List 更新；版本 2026-2） | 全球范围/评估；空间多边形需登录/下载 |
| **BirdLife DataZone** | 全球 >11,000 种鸟类分布图（GIS geodatabase）；物种 fact sheets；敏感种省略 | 无公开 API；填写数据请求表；非商业；商业走 IBAT | 定期（具体周期未核实） | 范围多边形（较粗），非点级/非频率 |
| **中国观鸟记录中心 birdreport.cn** | 中国 1400+ 种；点记录；省/市统计；个人记录；年报/中国鸟类名录；自 2014 年起运行（据公开介绍，未实测） | **无公开 API**；前端调用私有 `api.birdreport.cn`，请求需 `sign`/`timestamp`/`requestId` 签名；实测未签名 POST 返回 200 但 `errorCode:400, msg:"无效请求，验证签名信息错误！"`；GET 返回 403；个人记录可导出 Excel；科研数据需经平台/BioONE 申请审核 | 用户记录近实时；年报/名录年度 | 点级（保护/敏感种处理未核实） |
| **iNaturalist** | 全球观测/物种/照片；中国鸟类观测 481,681 条（实测）；*Grus japonensis* 中国 293 条、*Grus monacha* 中国 156 条（实测） | 公开 API 读取无需 key（实测 `taxa`、`observations` 端点 200）；建议 ~60 次/分、上限 100 次/分、约 1 万次/日；大批量走导出或 GBIF；需自定义 User-Agent | 近实时；GBIF 周更 | 点级；敏感种 `geoprivacy=obscured`（实测 *Grus monacha* 为 obscured） |
| **中国鸟类分类与分布名录（郑光美，第四版 2023）** | 中国；26 目 115 科；论文口径 1,505 种（2574 种及亚种），出版社口径 1,507 种（2571 种及亚种）；含分布/居留型；ISBN 9787030754165 | 无 API；纸质书/版权；无开放数据许可 | 版次更新：2005/2011/2017/2023 | 省级分布（存在/居留型）；无坐标、无频率 |
| **《国家重点保护野生动物名录》（2021）** | 全国；共 980 种和 8 类；一级 234 种+1 类、二级 746 种+7 类；鸟类 394 种（一级 92+二级 302，官方/媒体口径）或 391 种（一级 90+二级 301，学术统计口径）；官方公告附 PDF | 政府公告可引用；无 API | 2021-01-04 施行（1989 年以来大修） | 全国 |
| **《中国脊椎动物红色名录》（2016；2020 版 2023 发布）** | 全国；2016 评估 4,357 种脊椎动物；鸟类 1,372 种：RE 3、CR 15、EN 51、VU 80、NT 190、LC 876、DD 157；2020 版评估 4,767 种，2023-05-22 发布 | 期刊论文/官方公告 PDF；无 API；再分发许可未核实 | 2016 论文；2020 评估 2023 发布 | 全国 |
| **中国观鸟年报** | 中国；基于 birdreport.cn 记录；2023 年报更新 1,291 种分布图；2020–2025 年报可下载；2023 年底累计 50,657 用户（据公开报道） | PDF 公开下载；数据使用受平台协议约束；无 API；不可机读 | 年度 | 全国/区域分布图（模型输出） |

#### 表 2-2：许可、偏差与对 BirdTrace 的结论

| 来源 | 许可 / 商用 / 署名 / 再分发 / 打包 | 「记录数 ≠ 稀有度」偏差风险 | 对 BirdTrace 的结论 |
|---|---|---|---|
| **eBird API v2** | 非独占、不可转让、不可再许可、可撤销；**仅非商业**（明确包括网站/平台/移动 app/决策支持工具）；商业（含营利实体使用、非营利实体创收）须事先书面许可（ebird@cornell.edu）；必须署名 eBird.org；API key 绑定个人账号，**不得分享**；不得镜像/框架化；离线副本仅限标记可下载内容且单份个人非商业；原始数据另受 eBird Data Access Terms 约束（不得公开分发原始格式） | 极高：观察者努力度、城市公园/热点富集、观鸟者技能、天气/假期；`recent` 是最近观察不是频率；`notable` 是 eBird 内部稀有过滤器，不是稀有度分级；无完整名录分母 | **不能把 API 数据打包/缓存进软件**；仅可在用户自带 key、运行时单次查询、署名 eBird、限速退避的前提下考虑（且需法务确认 AGPL 免费软件是否满足非商业）；不适合自动稀有度引擎；RC2 不接 |
| **eBird Status & Trends（含 st-download API）** | 仅非商业；**明确禁止** “redistribute ... in electronic or tangible form through websites, documents, APIs, as part of software or visualization tools, or via any other means” without prior written permission；网站/App/工具类仅允许最多 250 张未修改可视化，**不得使用 Data Products**；修改/衍生产品限制更严；需引用 DOI + 声明 | 模型已校正努力度/探测率，但中国覆盖不完整；物种不齐；趋势止于 2022；全球模型不等于本地可遇见性 | **不可打包进 BirdTrace，也不可把衍生的周丰度层放进软件**（除非 Cornell 书面许可）；RC2 不接；只能作为方法论参考 |
| **GBIF（Occurrence API + eBird EOD）** | 按数据集许可：eBird EOD 为 **CC BY 4.0**（DOI 10.15468/aomfnb，要求署名）；iNaturalist RG 为 CC BY-NC 4.0；Observation.org 为 CC BY-NC 4.0；使用需遵守各数据集许可与 GBIF 引用规范 | 极高：中国鸟类 89.9% 来自 eBird EOD；省份极度不均（北京/上海/浙江/江苏/山东靠前）；eBird EOD 无 effort/complete checklist 字段（实测为空）；记录数受观鸟热度、物种魅力、可达性影响 | **中国覆盖度最高的可署名再利用来源**，适合离线预计算“粗粒度区域统计”并署名 CC BY 4.0；但必须做努力度/完整名录校正或只做定性参考；年度更新有滞后；不能把原始记录数直接当稀有度 |
| **IUCN Red List API + 空间数据** | 非商业；商业严格禁止（走 IBAT）；**禁止再分发**（包括通过 API、web map、KML 等，原创格式或衍生物）；API 条款还提醒可能限制“mobile app development ... visualization projects unrelated to conservation”；但**对“与每个命名分类实体关联的 IUCN Red List Categories”不设使用限制**；token 申请需接受条款；空间数据另有条款 | 评估的是灭绝风险而非稀有度；全球范围图/评估滞后；DD 物种多；全球等级不能代表本地频率 | **可静态显示 IUCN 等级标签**（带版本/引用，如 “IUCN 2026-2”），这属于“categories associated with named taxa”；**不得抓取/打包完整评估数据或范围图**；不要用 API 自动刷 BirdTrace；不要把 IUCN 等级叫“稀有度” |
| **BirdLife DataZone** | 非商业；不得用于商业；**不得转交第三方、不得再发布**；需完整致谢；商业走 IBAT；请求表下载 geodatabase；敏感种省略 | 范围图是“分布范围”不是丰度/频率；大范围物种不代表常见；全球粗粒度 | **不可打包/再发布**；不适合做本地稀有度；最多作为方法论/全球范围参考（需许可） |
| **birdreport.cn** | 平台协议：内容知识产权归记录中心；**未经许可不得通过技术手段获取/使用平台内容**；**未经书面同意不得商业性利用**（复制、传播等）；用户上传内容默认 CC BY-NC-SA 4.0（除非另有说明）；科研数据经平台/BioONE 申请审核，仅限科研、不得向第三方扩散；年报/名录 PDF/XLS 公开下载但版权保留 | 高：公民科学努力度偏差、城市/东部富集；观鸟比赛数据可能被隔离；AI+志愿者审核；年报只对 1,291 种做分布图；原始点记录未公开 | **无公开 API、禁止爬取/逆向**；RC2 及以后不应集成；若确需使用，联系 birdreport@163.com 取得书面许可，并只使用公开年报/名录（带引用/版本），不做自动同步 |
| **iNaturalist** | 观测/照片/声音默认 CC BY-NC（用户可改 CC0/CC BY/CC BY-NC/CC BY-SA/CC BY-ND/保留所有权利）；GBIF 仅接收 CC0/CC BY/CC BY-NC 的 Research Grade；媒体与观测数据分别授权；API 推荐实践/条款（未完整抓取） | 高：照片/城市/可达性偏差；中国观测仅 481,681 条（相对 eBird 很小）；敏感种坐标 obscured；非系统调查 | 不作为主要稀有度来源；不打包；不建议为稀有度接入 iNat（增加外部依赖与许可复杂度）；如需可仅做“外部照片/链接”但不符合简洁优先 |
| **中国鸟类分类与分布名录（郑光美，第四版 2023）** | 纸质书版权；无开放许可/API；引用需规范；不可整表再分发（保守处理） | 省级“有/无”分布与居留型，无频率；分类滞后于 IOC/eBird；存在亚种/拆分差异 | 可作为中文名/居留型/省级分布的权威参考（需取得许可或仅做事实性引用）；**不能提供稀有度频率**；与 BirdTrace 的 eBird 分类需做 crosswalk |
| **国家重点保护野生动物名录（2021）** | 政府公告/公开文件；可引用与静态内置（事实性名录）；无 API；注意以官方公告 PDF 为准 | 保护等级不是稀有度；部分常见物种也可能入列；统计口径有 394/391 差异 | **最适合静态内置的标签之一**（国家一级/二级），带公告号/日期；不参与稀有度计算；不新增 UI 页面 |
| **中国脊椎动物红色名录（2016；2020 版 2023 发布）** | 期刊论文/生态环境部公告 PDF；无 API；再分发许可未明确（需核实期刊许可）；引用张雁云等 2016 / 生态环境部 2023 公告 | 灭绝风险/区域评估，不是频率；2016 数据较旧；2020 版更新了评估 | 可做静态“中国红色名录等级”标签（优先 2023 发布的 2020 版），带引用/版本；不参与稀有度计算；分发前确认许可 |
| **中国观鸟年报** | PDF 公开下载；数据受平台协议与版权约束；不可批量再分发；引用规范 | 公民科学偏差；模型输出非原始频率；仅部分物种有图 | 仅作背景参考/引用；不作数据层；不集成 |

### 2.2 重点来源逐项说明

#### 2.2.1 eBird API v2

- **端点与能力：** 官方文档在 Postman Documenter <https://documenter.getpostman.com/view/664302/S1ENwy59>。常用：`/v2/data/obs/{regionCode}/recent`、`/v2/data/obs/{regionCode}/recent/notable`、`/v2/data/obs/{regionCode}/recent/{speciesCode}`、`/v2/data/obs/{regionCode}/historic/{y}/{m}/{d}`、`/v2/data/obs/geo/recent`、`/v2/product/spplist/{regionCode}`、`/v2/product/stats/{regionCode}/{y}/{m}/{d}`、`/v2/ref/taxonomy/ebird`、`/v2/ref/region/list/...`。**没有**“物种在某区域按周的报告率”端点；区域统计只返回某日的 contributor/checklist/species 计数。【未实测：端点清单来自官方文档/第三方绑定；已验证：多个端点无 key 的 403 与 `product/stats` 缺日期路径的 404】
- **密钥：** `X-eBirdApiToken` 请求头；key 在 <https://ebird.org/api/keygen> 生成。实测无 key 和无效 key 均返回 `HTTP/1.1 403 Forbidden` + `Content-Length: 0`（Cloudflare/网关层，没有 JSON 错误说明）；`/v2/ref/taxonomy/ebird?fmt=json` 无需 key 返回 200，但响应体很大（>2 MB，本环境 150 秒未下完，故未解析）。【已验证】
- **配额：** 官方条款没有数值配额；eBird API Terms 禁止“adversely impacts the stability of the ebird.org servers”以及过度批量（例如下载全球所有名录）；超限通常 429 + `Retry-After`（社区经验，官方未公布固定数值；有客户端按 100 次/分节流，但这不是官方数字）。【未实测：官方条款已抓取；社区经验来自检索摘要】
- **许可边界：** 见 2.1 表 2-2。关键原文：
  - 许可为 “non-exclusive, non-transferable, non-sublicensable, revocable”，仅限 non-commercial use；允许的用途包括 “websites, web platforms, mobile apps, and decision-support tools”。
  - “You will not use the API or API Content, either whole or in part, for commercial purposes whatsoever.” 商业用途包括 “any use by, on behalf of, or to inform or assist the activities of, a commercial entity” 以及 “use by any non-profit entity for the purposes of revenue generation”。
  - “You will not share your API key(s) with any third party.”
  - “You agree to attribute eBird.org as the source of the data accessed via the API wherever it is used or displayed.”
  - 离线副本：仅限 Lab 标记为可下载的内容，“a single copy of such API Content for personal and non-commercial use only”。
  - 来源：eBird API Terms of Use <https://www.birds.cornell.edu/home/ebird-api-terms-of-use/>（页面最后编辑 2021-10-19）；eBird Data Access Terms <https://www.birds.cornell.edu/home/ebird-data-access-terms-of-use/>（禁止公开分发原始格式数据）。【已验证：条款页面已抓取】
- **对 BirdTrace 的判断：** BirdTrace 是 AGPL-3.0 免费开源软件（按主代理提供背景），若**不产生收入**且不作为营利实体活动的一部分，运行时由**用户自己的 eBird key** 发起少量请求、署名 eBird、做限速/退避、不缓存/不分发 API 内容，按条款文义“non-commercial app/decision-support tool”有一定空间；但“商业用途”定义很宽（包括非营利创收、代表营利实体使用），且 API 是个人 key 绑定，**不应把 key 内置或共享**；若未来有赞助/收费/商业发行，需事先取得 Cornell 书面许可。建议法务复核后再定；**RC2 不接**。【推断】【建议】
- **不能做的事：** 内置开发者 key；把 API 结果批量落库随安装包分发；定时全量抓中国所有区域；把“recent observations”当稀有度；用 `notable` 当稀有度分级（`notable` 取决于 eBird 内部过滤器与审核）。【建议】

#### 2.2.2 eBird Status & Trends（含 st-download API / Science API）

- **数据产品：** 2025 版 2,974 个物种；相对丰度 3 km、52 周；趋势 27 km、842 个物种（估计止于 2022）；范围多边形 GeoPackage；区域统计 CSV；数据产品需接受 Terms 并申请访问 key；R 包 `ebirdst`。来源：<https://science.ebird.org/en/status-and-trends/faq>、<https://science.ebird.org/en/status-and-trends/download-data>。【未实测】
- **“Science API”：** 没有面向公众的免鉴权 REST API 提供周相对丰度；实际可编程入口是 `https://st-download.ebird.org/v1/list-obj/{version_year}/{species_code}?key={access_key}` 与 `https://st-download.ebird.org/v1/fetch?objKey={object_path}&key={access_key}`，全部需要 access key（`https://ebird.org/st/request`）。来源：ebirdst API vignette <https://github.com/ebird/ebirdst/blob/main/docs/articles/api.md>。【未实测】
- **许可（最关键）：** eBird Status and Trends Products Terms of Use（2023-10-30，<https://ebird.org/about/products-access-terms-of-use>）：
  - 仅非商业；商业用途需 Cornell 书面许可。
  - 网站/App/工具类：最多 250 张未修改 Visualization，**不得使用 Data Products**（除非同意/许可）。
  - “You shall not ... redistribute eBird Status and Trends Data Products in electronic or tangible form through websites, documents, APIs, **as part of software** or visualization tools, or via any other means without the prior written permission of the Cornell Lab of Ornithology.”
  - 修改/衍生产品（Modified Data Products）在网站/App 类中同样受限；需引用 DOI + 指定免责声明。
  - 【已验证：条款页面已抓取】
- **对 BirdTrace 的判断：** **不能打包、不能把派生的周丰度/趋势层放进软件**；即使 BirdTrace 非商业，也需要 Cornell 书面许可才可分发 Data Products。RC2 及后续短期不接；只能作为方法论参考（例如“相对丰度/报告率”思想）。【建议】

#### 2.2.3 GBIF（Occurrence API 与 eBird 在 GBIF 的数据集）

- **API：** `https://api.gbif.org/v1/species/match?name=...`；`/v1/occurrence/search?taxonKey=...&country=CN&limit=0&facet=stateProvince&facet=datasetKey&facet=year`；搜索无需认证；批量下载 `POST /v1/occurrence/download/request` 需认证；无固定速率，429 时降速或改下载 API；建议设置 User-Agent。来源：GBIF API docs <https://techdocs.gbif.org/en/openapi/>。【已验证：搜索/facet 实测；未实测：下载 API】
- **eBird EOD：** 数据集 key `4fa7b334-ce0d-4e88-aaae-2e0c138d049e`；“EOD – eBird Observation Dataset”；publishing org Cornell Lab；DOI `10.15468/aomfnb`；license `http://creativecommons.org/licenses/by/4.0/legalcode`；type `SAMPLING_EVENT`；pubDate 2026-10-01，modified 2026-10-27；更新频率为**年度**（eBird 支持页：EOD annually；EBD monthly 15th；EOD 不含 effort/sampling event metadata）。来源：GBIF API 返回；eBird 支持页 <https://support.ebird.org/en/support/solutions/articles/48000838205>。【已验证：GBIF 元数据；未实测：eBird 支持页已抓取】
- **中国覆盖实测：**
  - 中国 Aves（classKey=212）GBIF 记录 5,680,063 条；其中 eBird EOD 5,104,756 条（89.9%），iNaturalist RG 320,792 条（5.6%），Yancheng 数据集 27,077 条等。【已验证】
  - *Grus japonensis*：中国 1,242 条 / 全球 8,332 条（中国占 14.9%）；中国省域：江苏 467、山东 231、黑龙江 149、河北 79、吉林 75、辽宁 67、内蒙古 60、上海 10、北京 9、福建 8；eBird EOD 882 条（占中国 71.0%），iNat 166，Observation.org 66，Yancheng 52，INSDC 42。【已验证】
  - *Grus monacha*：中国 1,861 条 / 全球 6,701 条（中国占 27.8%）；省域：江西 700、上海 411、浙江 183、江苏 174、山东 115、河北 83、北京 68、安徽 35、辽宁 17、吉林 13；eBird EOD 1,621 条（87.1%），iNat 124，Observation.org 84。【已验证】
  - *Passer montanus*（麻雀）：中国 128,381 条 / 全球 4,539,274 条；北京 32,260、上海 15,074、浙江 11,492、江苏 9,394、广东 5,361、河北 5,321、四川 4,438、天津 4,318、云南 4,238、青海 3,340、辽宁 3,234、山东 3,168；eBird EOD 118,430 条（92.2%），iNat 6,316，Observation.org 1,511，Yancheng 290。【已验证】
  - *Grus japonensis* 中国记录年度：2025 年 317、2024 年 201、2023 年 108、2019 年 70、2026 年 53（截至测试日）、2012 年 45、2016 年 44……说明近年记录量剧增（与 eBird 使用增长同步），不是物种突然变多。【已验证】【推断】
- **记录数 ≠ 稀有度：**
  - 同属两个“稀有鹤”：*Grus monacha* 中国 1,861 条 > *Grus japonensis* 1,242 条；但 *Grus japonensis* 全球 IUCN VU，且两者都是受胁物种（iNat 返回二者均 VU）；记录多寡受停歇地、观鸟热度与可达性影响，不能反推谁更稀有。【已验证：GBIF 计数、iNat 状态；推断：不可直接比较】
  - 麻雀 128,381 条 vs 丹顶鹤 1,242 条，差 100 倍；但麻雀是“全球广布 + 高可探测性 + 城市适配”的极端，记录数不能作为频率百分比。【已验证】【推断】
  - 实测一条 eBird EOD 记录：`eventID=S208081507`、`individualCount=3`、`occurrenceStatus=DETECTED`、`samplingProtocol=null`、`sampleSizeValue=null`、`coordinateUncertaintyInMeters=null`，`institutionCode=CLO`，`license=CC BY 4.0`。说明：有 eventID 可近似“名录”分组，但没有 effort/完整名录标记；且一条记录只代表被观察到的物种（无“未观察到”的物种行）。【已验证】
- **对 BirdTrace 的判断：** GBIF 是**中国覆盖最高且许可最清晰的再利用途径**（eBird EOD CC BY 4.0，署名即可；iNat/Observation.org 为 NC，需谨慎）。但必须：1）只做离线/年度预计算的聚合统计；2）用 eventID 近似分母或仅作定性参考，不把原始记录数当稀有度；3）标注“eBird EOD 年度快照 + 未校正观测努力”；4）署名与引用 DOI。年度更新（约每年 10 月）与 BirdTrace 的年度重算节奏匹配。【建议】

#### 2.2.4 IUCN Red List API 与空间数据

- **API 实测：**
  - v4：`GET https://api.iucnredlist.org/api/v4/taxa/scientific_name?genus_name=Grus&species_name=japonensis` 无 token → `HTTP/1.1 403 Forbidden`，`Content-Type: application/json`，`Content-Length: 21`，body `{"error":"Forbidden"}`。【已验证】
  - v3：`GET https://apiv3.iucnredlist.org/api/v3/species/Grus%20japonica?token=` → 403 Cloudflare “Just a moment...” challenge；加浏览器 UA 后变为 404（路径/版本可能已弃用或需 token）；`Grus japonensis` 无 token 同样 Cloudflare 403。【已验证】
  - 结论：**必须 token**；无 token 实测均失败；本环境未能验证带 token 的成功响应与字段（未实测）。【已验证：无 token 行为；未实测：带 token】
- **API 条款：** API 页面 <https://api.iucnredlist.org/> 说明需要 token（免费账户申请）；无公开数值配额；滥用（scraping/token extraction）可被限流/吊销；商业用途严格禁止（走 IBAT）；“mobile app development, inclusion in computing courses, or visualization projects unrelated to conservation” 可能被限制；缓存需查授权。【未实测：官方页面，已抓取】
- **Terms of Use：** <https://www.iucnredlist.org/terms/terms-of-use>（version 3.1, June 2024）：
  - 第 3 条：禁止 Commercial Use；Commercial Use 定义包括任何营利实体使用、或代表/协助其活动、或非营利实体创收。
  - **但**：“IUCN warrants that you are free to view and query The IUCN Red List, and places no restrictions on use of the IUCN Red List Categories associated with each named taxonomic entity.”
  - 第 4 条：禁止以原始格式再发布/再分发（包括通过 IUCN API、web map、KML 等），除非书面许可/正式豁免。
  - 第 5 条：允许为保护/教育、科学分析、研究而使用、下载、打印，无需事先许可（但受上述限制约束）。
  - 【已验证：条款页面已抓取】
- **空间数据：** <https://www.iucnredlist.org/resources/spatial-data-download> 指向高级搜索页下载，受 Terms 约束；未实测具体文件/格式/频率。【未实测】
- **对 BirdTrace 的判断：** 可以静态显示“IUCN 等级”标签（属于 categories associated with named taxa 的例外），但必须带版本（如 “IUCN 2026-2”）和引用；**不要**自动调用 API、不要打包完整评估/范围图；不要把 IUCN 等级当稀有度。若未来要批量使用，需向 IUCN 申请许可/走 IBAT（商业）或遵循非商业条款。【建议】

#### 2.2.5 BirdLife DataZone 分布范围图

- **内容：** BirdLife 与 HBW 编制的 >11,000 种鸟类分布图（GIS geodatabase）；敏感种与 Liverpool Pigeon 省略；通过 <https://datazone.birdlife.org/species/requestdis> 申请；非商业；不得转交第三方、不得再发布；须致谢；商业走 IBAT。来源：BirdLife 请求页与条款页（<https://datazone.birdlife.org/terms-and-conditions>）。【未实测：直接抓取被 429/Vercel checkpoint 拦截；信息来自官方页面检索摘要】
- **限制：** 范围多边形是“分布范围”，不是丰度/频率；全球尺度粗；不能打包。
- **对 BirdTrace：** 不可用；不建议集成。【建议】

#### 2.2.6 中国观鸟记录中心（birdreport.cn）

- **平台：** 昆明市朱雀鸟类研究所（朱雀会）运营；中国观鸟数据平台；官网首页 meta 描述“1400多种鸟数据查询”；服务协议 <https://www.birdreport.cn/home/terms/page.html>；文件下载页 <https://www.birdreport.cn/home/files/download.html>。【已验证：页面可访问】
- **服务协议关键条款（原文摘录）：**
  - 第 4 条使用规则：禁止“未经许可，通过技术手段获取、使用记录中心平台内的任何内容”；禁止“对记录中心站上的任何数据作商业性利用，包括但不限于在未经记录中心事先书面同意的情况下，以复制、传播等任何方式使用记录中心站上展示的资料”。
  - 第 6 条知识产权：平台内容（软件、小程序、网页、文字、图片、音频、视频、数据、信息等）知识产权归记录中心所有；用户上传内容除非另有说明，按 CC BY-NC-SA 4.0 授权。
  - 【已验证：条款页文本】
- **API 实测：**
  - 首页 `site.js` 显示 `site.domain = 'https://api.birdreport.cn/'`。
  - `POST https://api.birdreport.cn/front/files/download`（page=1&limit=10，未签名）→ HTTP 200，JSON `{"code":null,"msg":"无效请求，验证签名信息错误！","count":null,"data":null,...,"success":false,"errorCode":400,...}`；响应头 `Access-Control-Allow-Headers: access-control-allow-origin, sign, content-type, timestamp, requestId,X-Captcha-Ticket`。
  - `GET` 同路径 → HTTP 403 `{"data":null,"msg":"Bad request, the server has rejected it!","code":403}`。
  - 结论：**没有公开 API**；前端使用带 `sign`/`timestamp`/`requestId` 的私有签名接口；不应逆向/爬取。【已验证】
- **数据出口：** 官网“文件下载”页可下载《中国鸟类观察年报》（PDF/ZIP）、《中国观鸟年报-中国鸟类名录》（XLS）等；个人记录可导出 Excel；科研数据需经平台/BioONE 申请审核，仅限科研、不得向第三方扩散（据公开资料/检索摘要，未实测申请流程）。【未实测】
- **名录/年报：**
  - 中国鸟类名录 v12.0（2024-12-19 上传，据下载页/公开报道）：1,598 个物种及种下单元，其中 1,545 个物种、53 个种下单元，24 目 107 科 436 属；以 IOC 14.1/14.2 为基础；新增 42 种、修订分类地位 37 个、新增中国新记录 7 种（据公开报道，**未直接读取 XLS**）。【未实测】
  - 2023 年报：更新 1,291 种鸟类分布图；截至 2023 年底 50,657 用户（据公开报道）。【未实测】
- **对 BirdTrace：** **无公开 API、禁止技术取数、禁止商业利用**；不能抓取/逆向。若需使用，联系 `birdreport@163.com` 取得书面许可，仅用公开年报/名录并规范引用；RC2 不接。【建议】

#### 2.2.7 iNaturalist

- **API 实测：**
  - `GET https://api.inaturalist.org/v1/taxa?q=Grus%20japonensis&per_page=1` → 200；id 39，`observations_count=1863`，`conservation_status.status=vu`（authority: IUCN Red List）。【已验证】
  - `GET https://api.inaturalist.org/v1/observations?taxon_name=Grus%20japonensis&place_id=6903&per_page=1` → `total_results=293`；*Grus monacha* 中国 156；中国鸟类（taxon_id=3，place_id=6903）481,681。【已验证】
  - 无需 token；响应正常。限流（100 次/分硬上限、建议 60 次/分、约 1 万次/日、批量走导出/GBIF、需 User-Agent）来自官方 API Recommended Practices 的检索摘要（直接抓取被 Cloudflare 拦）。【未实测：限流数值；已验证：基础 API 可用】
- **许可：** 观测/照片/声音默认 CC BY-NC；用户可改 CC0/CC BY/CC BY-NC/CC BY-SA/CC BY-ND/保留所有权利；GBIF 仅接收 CC0/CC BY/CC BY-NC 的 Research Grade；媒体与观测数据分别授权。来源：iNaturalist 帮助/条款（<https://www.inaturalist.org/pages/terms>；检索摘要）。【未实测】
- **偏差：** 照片/城市/可达性偏差；中国观测 481,681 条，约为 GBIF 中国鸟类记录的 8.5%（481,681/5,680,063），远小于 eBird；敏感种坐标 obscured（*Grus monacha* 实测 obscured）。【已验证数字；推断偏差】
- **对 BirdTrace：** 不作为主要稀有度来源；不打包；不建议为稀有度接入（增加外部依赖与许可复杂度）。可作为“外部物种页/照片链接”的候选，但不符合简洁优先，建议不做。【建议】

#### 2.2.8 中国鸟类名录（郑光美《中国鸟类分类与分布名录》）

- **版本：** 第四版，郑光美主编，科学出版社，2023 年 6 月，ISBN 9787030754165；26 目 115 科；论文口径 1,505 种（2574 种及亚种），出版社口径 1,507 种（2571 种及亚种）。历版：2005 第一版 1,331 种、2011 第二版 1,371 种、2017 第三版 1,445 种、2023 第四版 1,505 种（《动物学杂志》2024, 59(5) 综述）。【未实测：据出版社/图书馆书目与检索摘要，未直接抓取原文】
- **内容：** 中国鸟类分类、中文名/学名、分布（省级）、居留型等；是中文鸟类名录的权威参考之一。
- **许可/API：** 纸质书，无开放数据/API；版权保留；不可整表再分发；引用需规范。【推断/建议】
- **局限：** 省级“有/无”分布 + 居留型，无频率/坐标；分类体系与 eBird/Clements、IOC 有差异（BirdTrace 的 sp_regions 基于 eBird 现行清单，需 crosswalk）。【推断】
- **对 BirdTrace：** 可作为“居留型/省级分布/中文名”的静态参考（需许可或仅作事实性引用）；不能提供稀有度频率；不建议为此新增数据同步。【建议】

#### 2.2.9 《国家重点保护野生动物名录》（2021）

- **官方公告：** 国家林业和草原局、农业农村部公告 2021 年第 3 号；2021-01-04 国务院批准；2021-02-05 公布施行；官方页面附 PDF：<https://www.forestry.gov.cn/main/5461/20210205/122418860831352.html>。【已验证：公告页面】
- **规模：** 共 980 种和 8 类；国家一级 234 种+1 类；国家二级 746 种+7 类（蓬莱区政府转载页 <https://www.penglai.gov.cn/art/2021/9/16/art_13634_2919703.html>）。【已验证】
- **鸟类：** 官方/媒体口径 394 种（一级 92、二级 302，据公开报道/检索摘要，未直接抓取该解读页）；学术统计口径 391 种（一级 90、二级 301，见《生物多样性》2023 年论文表 2：<https://www.biodiversity-science.net/article/2023/1005-0094/1005-0094-31-8-23045/T2.html>）。差异来自“所有种/合并计项”等统计口径，引用时应注明口径；内置时应以官方公告 PDF 逐条核对。【已验证：学术表 2；未实测：394 口径与 PDF 逐条计数】
- **许可：** 政府公开公告，可引用/内置；无 API；不涉及商业许可问题（但需确保准确）。【建议】
- **对 BirdTrace：** 最适合静态内置的标签（国家一级/二级），带公告号与日期；不参与稀有度计算；不新增页面/设置项，只在现有物种详情/筛选中出现。【建议】

#### 2.2.10 《中国脊椎动物红色名录》（2016；2020 版 2023 发布）

- **2016：** 蒋志刚等，生物多样性 2016, 24(5): 500–551，DOI 10.17520/biods.2016076，<https://www.biodiversity-science.net/CN/10.17520/biods.2016076>；覆盖 4,357 种脊椎动物（除海洋鱼类）。【已验证：题录页；未实测：全文表】
- **鸟类评估：** 张雁云等，生物多样性 2016, 24(5): 568–577，DOI 10.17520/biods.2015294，<https://www.biodiversity-science.net/CN/10.17520/biods.2015294>：中国鸟类 1,372 种（特有种 77）；RE 3、CR 15、EN 51、VU 80、NT 190、LC 876、DD 157；受胁（CR+EN+VU）146 种，占 10.6%。【已验证：摘要页】
- **2020 版（2023 发布）：** 生态环境部、中国科学院公告 2023 年第 15 号（2023-05-18），发布《中国生物多样性红色名录—脊椎动物卷（2020）》；评估 4,767 种脊椎动物（据公开报道/检索摘要）；PDF 可下载：<https://www.mee.gov.cn/xxgk2018/xxgk/xxgk01/202305/t20230522_1030745.html>。【已验证：公告页面；未实测：4,767 数字与 PDF 内容】
- **许可：** 期刊论文/政府公告；无 API；再分发许可未核实（期刊是否 CC 许可需确认）。【未实测】
- **对 BirdTrace：** 可做静态“中国红色名录等级”标签（建议优先 2023 发布的 2020 版，并注明评估基准年）；带引用；不参与稀有度计算；不要自动抓取。若内置整表，先确认期刊/公告再分发许可。【建议】

#### 2.2.11 中国观鸟年报

- **内容：** 基于 birdreport.cn 记录制作；2023 年报更新 1,291 种分布图；2020–2025 年报在记录中心文件下载页提供；2023 年底累计 50,657 用户（据公开报道）。【未实测：年报内容/统计；已验证：下载页存在】
- **许可：** PDF 公开下载；数据使用受平台协议与版权约束；不可批量再分发；引用需按平台要求。【未实测】
- **对 BirdTrace：** 仅作背景参考/引用；非机器可读；不集成；不爬取。【建议】

### 2.3 许可合规小结（对 BirdTrace 的直接含义）

| 用途 | 是否可行（现阶段） | 依据 |
|---|---|---|
| 运行时调用 eBird API（用户自带 key、少量请求、署名、不缓存/不分发） | 有条件可行；需法务确认非商业定性；RC2 不做 | eBird API Terms 非商业许可；key 不得分享；禁止过度/影响服务器 |
| 打包 eBird API 结果/预取中国全量数据 | 不可行 | 禁止再分发/离线副本限制；Data Access Terms |
| 打包 eBird Status & Trends 数据或派生层 | 不可行（需书面许可） | S&T Products Terms 明确禁止 as part of software/API |
| 打包 GBIF 上 eBird EOD 聚合统计 | 可行（CC BY 4.0，需署名/引用；建议仅离线聚合） | GBIF 数据集 license 字段；EOD DOI 10.15468/aomfnb |
| 打包 iNaturalist 数据 | 需逐条遵守 CC 许可（多数 NC）；不建议 | iNat 默认 CC BY-NC；GBIF iNat 数据集 CC BY-NC |
| 静态显示 IUCN 等级标签 | 可行（仅类别标签，带版本/引用）；不得抓取/打包完整评估 | IUCN Terms 第 3 条例外；第 4 条禁止再分发 |
| 静态内置《国家重点保护野生动物名录》 | 可行（以官方公告为准） | 政府公开公告 |
| 静态内置中国红色名录/中国鸟类名录 | 需确认许可；至少可引用；不可整表再分发（保守） | 期刊/书籍版权；无开放许可 |
| 抓取 birdreport.cn | 不可行 | 服务协议禁止技术手段取数与商业利用 |
| 使用 BirdLife 分布图 | 不可行（不得转交/再发布） | BirdLife 请求页/条款 |

**关于“随开源仓库分发”的补充说明：** GBIF 上的 eBird EOD 以 CC BY 4.0 发布，按该许可可在保留署名/许可链接的前提下再分发（包括随开源仓库分发聚合表或原始数据）；但 eBird 官方 API Terms / Data Access Terms 对原始数据再分发有更严格限制，二者对同一批数据的关系属于法律解释问题，建议法务确认。**保守做法：** 只随软件/仓库分发“聚合统计结果”（如省×周报告率，带来源与版本），不分发 eBird 原始记录行；同时保留 CC BY 4.0 署名与 DOI。iNaturalist/Observation.org 的 GBIF 数据为 CC BY-NC 4.0，不能用于商业发行；国家重点保护名录为政府公开文件；IUCN 仅类别标签可用，完整评估/范围图不可再分发。【推断/建议】

---

## 3. 实测验证

测试时间：2026-12-19 05:14–05:25 GMT（UTC）。所有命令均在普通 Bash 环境执行；未使用任何 BirdTrace key 或账号。

### 3.1 eBird API v2

| 请求 | 实测结果 | 结论 |
|---|---|---|
| `GET https://api.ebird.org/v2/ref/region/list/country/world`（无 key） | `HTTP/1.1 403 Forbidden`；`Content-Length: 0`；无响应体 | 无 key 被拒 |
| 同上，带 `X-eBirdApiToken: invalidtestkey` | `HTTP/1.1 403 Forbidden`；`Content-Length: 0` | 无效 key 被拒，无错误 JSON |
| `GET https://api.ebird.org/v2/data/obs/CN-11/recent?back=7&maxResults=3`（无 key） | `HTTP/1.1 403 Forbidden`；`Content-Length: 0` | 北京最近观察端点需 key |
| `GET https://api.ebird.org/v2/product/spplist/CN-11`（无 key） | 403；0 字节 | 物种列表需 key |
| `GET https://api.ebird.org/v2/ref/region/info/CN-11`（无 key） | 403；0 字节 | 区域信息需 key |
| `GET https://api.ebird.org/v2/product/stats/CN-11`（无 key，缺日期路径） | `HTTP/1.1 404 Not Found`；JSON：`{"errors":[{"status":"404","code":"http.status.404","title":"No endpoint GET /v2/product/stats/CN-11."}]}` | 端点需要 `/{year}/{month}/{day}` 路径；404 与鉴权无关 |
| `GET https://api.ebird.org/v2/ref/taxonomy/ebird?fmt=json`（无 key） | `HTTP 200`；响应 >1.2 MB，20 秒/90 秒均未下完（超时）；未解析 | 分类端点**可无 key 访问**，但响应大、慢 |
| `GET .../taxonomy/ebird?fmt=json&key=invalidtestkey` | 200；响应 >380 KB 后 20 秒超时 | `key` 查询参数对分类端点也不拒绝（但数据端点未测） |

**结论：** eBird API 的观察/区域/物种列表端点无 key 或无效 key 返回 403 空 body；分类端点公开但体积大；`product/stats` 需要日期路径。因无有效 key，本报告**未实测**成功响应结构、速率限制头（429/Retry-After）与配额数字；按官方条款，配额无公开数值，只有“不影响服务器稳定性/不过度批量”的约束。【已验证：无 key 行为；未实测：带 key 成功响应】

### 3.2 GBIF 物种匹配与 Occurrence API

**命令要点：**

```bash
curl -sS "https://api.gbif.org/v1/species/match?name=Grus%20japonensis"
curl -sS "https://api.gbif.org/v1/occurrence/search?taxonKey=2474944&country=CN&limit=0&facet=stateProvince&facetLimit=40&facet=datasetKey&facetLimit=8"
curl -sS "https://api.gbif.org/v1/occurrence/search?taxonKey=5231198&country=CN&limit=0"
curl -sS "https://api.gbif.org/v1/occurrence/search?classKey=212&country=CN&limit=0&facet=datasetKey&facetLimit=6"
```

**返回摘要：**

- 物种匹配：
  - `Grus japonica`（错误拼写）→ `matchType: HIGHERRANK`，退回 `Grus` 属（usageKey 2474940，confidence 92）——提醒：学名拼写/异名会导致错误匹配；应用 `Grus japonensis`。
  - `Grus japonensis` → usageKey `2474944`，`matchType: EXACT`，confidence 99。
  - `Grus monacha` → usageKey `2474943`，EXACT，confidence 99。
  - `Passer montanus` → usageKey `5231198`，EXACT。
- 中国记录数 / 全球记录数：
  - *Grus japonensis*：1,242 / 8,332。
  - *Grus monacha*：1,861 / 6,701。
  - *Passer montanus*：128,381 / 4,539,274。
  - 中国 Aves：5,680,063。
- 省份分布（中国）：
  - *Grus japonensis*：江苏 467、山东 231、黑龙江 149、河北 79、吉林 75、辽宁 67、内蒙古 60、上海 10、北京 9、福建 8。
  - *Grus monacha*：江西 700、上海 411、浙江 183、江苏 174、山东 115、河北 83、北京 68、安徽 35、辽宁 17、吉林 13。
  - *Passer montanus*：北京 32,260、上海 15,074、浙江 11,492、江苏 9,394、广东 5,361、河北 5,321、四川 4,438、天津 4,318、云南 4,238、青海 3,340、辽宁 3,234、山东 3,168。
- 数据集构成（中国）：
  - Aves：eBird EOD 5,104,756（89.9%）、iNat RG 320,792（5.6%）、Yancheng 27,077、另一个数据集 20,516、Observation.org 20,372、另一个 16,444。
  - *Grus japonensis*：eBird EOD 882（71.0%）、iNat 166、Observation.org 66、Yancheng 52、INSDC 42。
  - *Grus monacha*：eBird EOD 1,621（87.1%）、iNat 124、Observation.org 84。
  - *Passer montanus*：eBird EOD 118,430（92.2%）、iNat 6,316、Observation.org 1,511。
- 年度 facet（*Grus japonensis* 中国）：2025=317、2024=201、2023=108、2019=70、2026=53、2012=45、2016=44、2017=41、2022=38、2018=32、2021=30……（2026 为截至测试日的部分年度）。

**结论：** GBIF API 可无需认证稳定返回 count/facet；中国鸟类记录高度依赖 eBird EOD（89.9%）；省份与物种间覆盖极不均匀；记录数受努力度/可达性/观鸟热度影响，不能直接当稀有度。【已验证】

### 3.3 IUCN Red List API

| 请求 | 实测结果 |
|---|---|
| `GET https://api.iucnredlist.org/api/v4/taxa/scientific_name?genus_name=Grus&species_name=japonensis`（无 token） | `HTTP/1.1 403 Forbidden`；`Content-Type: application/json`；body `{"error":"Forbidden"}`（21 字节） |
| `GET https://apiv3.iucnredlist.org/api/v3/species/Grus%20japonica?token=`（无 token） | `HTTP/1.1 403 Forbidden`；Cloudflare challenge 页面（`CF-Mitigated: challenge`，标题 “Just a moment...”） |
| `GET https://apiv3.iucnredlist.org/api/v3/species/Grus%20japonensis`（无 token） | 同样 Cloudflare 403 challenge |
| v3 加浏览器 UA | 变为 404 HTML（路径/版本可能已弃用或仍被拦截） |

**结论：** IUCN API 必须 token；无 token 时 v4 返回 JSON 403，v3 被 Cloudflare 挑战拦截；本环境**未实测**带 token 的成功响应、速率限制与配额数字；结合条款，不应在 BirdTrace 中自动调用。【已验证：无 token 行为；未实测：带 token】

### 3.4 birdreport.cn

| 请求 | 实测结果 |
|---|---|
| `GET https://www.birdreport.cn/` | HTTP 200；16,850 字节；标题“首页 - 中国观鸟记录中心”；meta 描述“1400多种鸟数据查询、鸟类分布查询、统计…” |
| `GET https://www.birdreport.cn/assets/js/site.js` | `var site={domain:'https://api.birdreport.cn/', login:'/member/login.html'}` |
| `POST https://api.birdreport.cn/front/files/download`，body `page=1&limit=10`，未签名 | HTTP 200；JSON `{"code":null,"msg":"无效请求，验证签名信息错误！","success":false,"errorCode":400,...}`；响应头允许 `sign, content-type, timestamp, requestId, X-Captcha-Ticket` |
| `GET https://api.birdreport.cn/front/files/download?page=1&limit=5` | HTTP 403；`{"data":null,"msg":"Bad request, the server has rejected it!","code":403}` |
| `GET https://www.birdreport.cn/home/terms/page.html` | HTTP 200；可读到第 4 条“未经许可，通过技术手段获取、使用记录中心平台内的任何内容”及商业利用禁止；第 6 条用户内容 CC BY-NC-SA 4.0 |
| `GET https://www.birdreport.cn/home/files/download.html` | HTTP 200；页面通过 `POST front/files/download` 动态加载文件列表；无法在不签名的情况下取列表 |

**结论：** birdreport.cn **没有公开 API**；前端使用带签名的私有接口（`sign`/`timestamp`/`requestId`），未签名请求被拒；服务协议禁止技术取数与商业利用。没有发现公开的批量数据出口；只有网站文件下载（年报/名录 PDF/XLS）与个人记录导出。**不建议**任何形式的逆向/爬取；如需数据，联系 `birdreport@163.com` 取得书面许可。【已验证】

### 3.5 iNaturalist

| 请求 | 实测结果 |
|---|---|
| `GET https://api.inaturalist.org/v1/taxa?q=Grus%20japonensis&per_page=1` | HTTP 200；`id=39`，`observations_count=1863`，`conservation_status.status=vu`，`authority=IUCN Red List` |
| `GET https://api.inaturalist.org/v1/taxa?q=Grus%20monacha&per_page=1` | HTTP 200；`id=26`，`observations_count=3330`，`status=vu`，`geoprivacy=obscured` |
| `GET https://api.inaturalist.org/v1/observations?taxon_name=Grus%20japonensis&place_id=6903&per_page=1` | HTTP 200；`total_results=293` |
| `...taxon_name=Grus%20monacha&place_id=6903...` | `total_results=156` |
| `...taxon_id=3&place_id=6903...`（中国鸟类） | `total_results=481,681` |

**结论：** iNaturalist 公共读取 API 无需 token 可用；中国鸟类观测 481,681 条，远小于 GBIF/eBird；敏感种坐标 obscured；限流与许可按其官方文档/条款执行（本报告未实测限流阈值）。【已验证：API 响应；未实测：限流】

### 3.6 实测结论汇总

1. **能免密钥调通的：** GBIF 搜索/facet、iNaturalist 读取、eBird 分类端点（但大而慢）、birdreport 首页/条款页（数据接口不行）。
2. **必须密钥的：** eBird 观察/区域/物种列表/统计（无 key 403 空 body）；eBird S&T（access key）；IUCN v4（token）；IUCN v3（token + Cloudflare）。
3. **没有公开 API/批量出口的：** birdreport.cn（私有签名接口，且条款禁止技术取数）；BirdLife（请求表，非 API）。
4. **中国数据覆盖：** GBIF 中 89.9% 的中国鸟类记录来自 eBird EOD；iNat 约 5.6%；birdreport 数据不在 GBIF 中（GBIF 检索未发现“China Bird Report”数据集）。【已验证：GBIF 检索与 facet】

---

## 4. 评价模型设计

### 4.1 多维稀有度框架（不合成单一总分）

**建议采用“分层 + 分维”展示，不做加权总分。** 各维度回答不同问题，合成会带来权重任意、不可解释、法律/声誉风险，以及把保护等级误当稀有度的问题。【建议】

| 维度 | 指标 / 候选数据 | 现状 | 缺口 | 现阶段是否自动化 |
|---|---|---|---|---|
| A. 全球分布范围/特有性 | 全球分布区大小、是否中国特有种、IUCN/BirdLife 范围 | IUCN/BirdLife 有全球范围图；IUCN 等级可静态显示 | 范围图许可限制；范围 ≠ 丰度/频率；无开放 API；中国特有种名单需另找权威来源 | 否（仅静态 IUCN 等级可人工维护） |
| B. 区域报告率/周频率分位 | 物种 × 省 × 周的报告率 p 及分位 | eBird API 无报告率端点；eBird S&T 有周丰度但许可禁止随软件分发；birdreport 无 API；GBIF EOD 可近似但无完整名录/努力度 | **没有“可公开、可署名、可打包、覆盖中国、按省按周”的报告率数据** | 否（现阶段不自动化；将来有许可数据后再做） |
| C. 季节匹配 | 周曲线/居留型；观测日期与迁徙季匹配 | 中国鸟类名录/郑光美有居留型（省级）；eBird S&T 周丰度（许可受限）；eBird bar charts（无 API） | 中国周频率数据缺口；居留型需 crosswalk/许可 | 居留型可静态内置；周频率不自动化 |
| D. 保护等级 | IUCN（2026-2）、国家重点保护（2021）、中国脊椎动物红色名录（2016/2020） | 可获取文本/PDF；IUCN 类别标签可用；国家重点名录公开 | 分类交叉、版本更新、再分发许可（红色名录/名录） | 可静态内置（带版本/引用）；不自动抓取 |
| E. 数据可信度 | N 完整名录、阳性数、置信区间、年份跨度、来源 | GBIF 可给记录数/年份/省；eBird API 给最近记录；无完整名录分母 | 无法可靠计算报告率置信区间（缺分母）；鸟种识别/审核质量不一 | 部分（记录数/年份可算；置信区间仅在获得分母后） |
| F. 时间趋势 | 年际报告率/丰度变化 | eBird S&T trends（27 km、842 种、止于 2022）；GBIF 年度记录 | 中国覆盖不足、稀有物种样本少、许可限制 | 否（稀有物种尤其不做） |
| G. 居留型/迷鸟 | 留鸟/夏候鸟/冬候鸟/旅鸟/漂鸟/迷鸟 | 中国鸟类名录/郑光美有居留型；迷鸟需人工/评审 | 省级差异、术语不统一、迷鸟无公开结构化记录 | 静态居留型可维护；迷鸟仅人工标记 |

**分层呈现示例（不填未核实等级，只示结构）：**

```
全球：IUCN 易危（VU，IUCN 2026-2）
中国：国家重点保护（以 2021 名录为准）/ 中国红色名录（以 2020 卷为准）
江苏：迁徙期局部记录集中；省级周报告率：数据不足（有效名录 N 份，需 ≥ 50）
个人：首次记录（2026-xx-xx）；个人拍摄次数：1
数据可信度：记录数中；报告率不可用（缺完整名录分母）
```

### 4.2 「常见/较常见/少见/罕见/迷鸟」阈值与「数据不足」条件

**建议规则（省级 × 4 周窗口；先回测再定）：**

1. **数据门槛：**
   - 省级：`n_checklists ≥ 50` 且 `n_reported ≥ 5`；否则 `data_status = insufficient`。
   - 国家级：`n_checklists ≥ 200` 且 `n_reported ≥ 10`。
   - 市级：`n_checklists ≥ 30` 且 `n_reported ≥ 3`，但标签注明“参考级”。
   - 若 `n_checklists ≥ 50` 且 `n_reported = 0`：标「未记录」；不标「罕见」，不标「迷鸟」。
   - 若 `1 ≤ n_reported < 5`：标「数据不足（记录过少）」。
2. **频率分档（仅当 data_status = ok）：**
   - 常见：`p ≥ 0.20`
   - 较常见：`0.05 ≤ p < 0.20`
   - 少见：`0.01 ≤ p < 0.05`
   - 罕见：`p < 0.01`（内部可再分 `<0.001` 为极罕见，不单独展示）
3. **置信区间：** 用 Wilson 95% CI；若区间宽度 > 15 个百分点，或上界 > 0.20 而点估计 < 0.01，则降级为「数据不足」。【建议】
4. **迷鸟：**
   - 仅当满足以下之一时打标：区域权威名录/稀有记录评审确认；专家/用户人工确认并在 UI 标注“待确认/已确认”；该物种不在该区域常规名录且出现时间/地点明显偏离。
   - 迷鸟标签与频率档并列；**不得**由 `p < 0.01` 自动推出。
5. **年度摘要：**
   - 对 52 周数据取“最佳季节/年度档”，但同时保留季节说明（如“春季常见、冬季罕见”）；若任何季节数据不足，年度档只能标“部分季节数据不足”。【建议】
6. **阈值来源与校准：**
   - 20%/5%/1% 参考 eBird 频率档（0.2–0.3、0.05–0.1、0.01–0.05）的直觉分界；不是官方标准，必须用中国实际数据（如授权的 birdreport 数据或 GBIF EOD 聚合）回测校准后再定稿。【建议】

### 4.3 年度重算与时间趋势

- **年度版本化：** 每年生成一个 `rarity_dataset_version`（如 `2026.1`），记录数据年份范围、生成日期、来源与版本（GBIF EOD 发布日期、IUCN 版本、名录版本）；UI 显示“数据版本”，不静默改历史标签。【建议】
- **滚动窗口：** 建议用最近 5 年（如 2021–2025）完整名录/观测聚合，降低单年波动；稀有物种可延长到 10 年，但标注样本不足。【建议】
- **时间趋势：**
  - 仅对 `n_checklists ≥ 阈值` 且覆盖 ≥ 3 个年份的物种/区域计算；
  - 指标：年报告率（或年最大周报告率）；
  - 展示条件：相对变化 ≥ 30% 且 95% CI 不重叠，或变化幅度达到事先设定阈值；否则显示“稳定”或“数据不足”；
  - 稀有物种（n_reported < 5/年）不做趋势；不做“趋势箭头”除非满足条件。【建议】
- **重算节奏：** GBIF EOD 通常每年 10 月发布（本次实测 pubDate 2026-10-01）；BirdTrace 可在每年 EOD 更新后重算一次；eBird API 实时数据不作为批量重算来源；eBird S&T 因许可不进入重算管线。【已验证：EOD 发布日期；建议：年度重算】

### 4.4 现阶段数据不可靠、不应自动化的维度

| 维度/做法 | 原因 | 结论 |
|---|---|---|
| 全球范围分位自动计算 | BirdLife/IUCN 再分发受限；范围图粗；不等于频率 | 不自动化；最多静态 IUCN 等级 |
| IUCN API 自动抓取/定时刷库 | token/条款限制；商业禁止；可能限制 app/可视化；禁止再分发 | 不自动化；静态标签人工维护/版本化 |
| eBird S&T 周丰度用于中国 | 中国覆盖不完整；条款禁止随软件分发/修改衍生物 | 不自动化；不打包 |
| eBird API recent/notable 当稀有度 | 观察者偏差；无分母；notable 取决于 eBird 内部过滤 | 不自动化 |
| GBIF 原始记录数当稀有度 | eBird EOD 89.9% 且省份/物种偏差极大；无 effort/完整名录 | 不自动化；仅聚合参考 |
| birdreport 原始记录/接口 | 无公开 API；协议禁止技术取数与商业利用 | 不自动化；不爬取 |
| iNaturalist 观测数当稀有度 | 照片/城市偏差；中国样本小；NC 许可 | 不自动化 |
| 自动判定“迷鸟” | 需专家/评审；低频率不等于迷鸟；逃逸鸟混淆 | 仅人工标记 |
| 稀有物种趋势 | 样本太少；CI 宽；年际波动大 | 不做趋势 |
| 合成“稀有度总分/星级” | 权重任意、不可解释、跨维度不可比 | 不做 |

### 4.5 落地所需的数据粒度建议（不设计完整架构，仅字段需求）

**核心事实表：`fact_species_region_week`（物种 × 区域 × 周）**

| 字段 | 说明 |
|---|---|
| `taxon_id` | 内部稳定 ID（建议以 eBird speciesCode 为主键，附 GBIF usageKey、IOC/中国鸟类名录 ID 映射） |
| `scientific_name` / `chinese_name` | 学名/中文名（含异名映射） |
| `region_code` | `CN`、`CN-XX`（省）、可选 `CN-XX-XXX`（市） |
| `region_level` | country / province / city |
| `week` | 1–52（ISO 周）；或 `week_start` |
| `window_weeks` | 平滑窗口（建议 4） |
| `n_checklists` | 该区域该窗口的完整名录数（分母） |
| `n_reported` | 报告该物种的完整名录数（分子） |
| `reporting_rate` | `n_reported / n_checklists` |
| `ci_low` / `ci_high` | Wilson 95% CI |
| `data_status` | ok / limited / insufficient / no_record |
| `years_covered` | 覆盖年份范围（如 2021–2025） |
| `source` | ebird_api / gbif_eod / birdreport / expert |
| `source_version` | 数据版本/快照日期 |
| `computed_at` | 计算时间 |

**汇总表：`fact_species_region_annual`**

| 字段 | 说明 |
|---|---|
| `taxon_id`、`region_code`、`year_window` | 主键维度 |
| `rarity_class` | 常见/较常见/少见/罕见/数据不足/未记录 |
| `rarity_week_profile` | 可选 JSON：按周/季的档位摘要（如 `{"spring":"常见","winter":"罕见"}`） |
| `residency_type` | 留鸟/夏候鸟/冬候鸟/旅鸟/漂鸟/迷鸟/未知（省级） |
| `is_vagrant` | 人工/评审标记（布尔 + 来源） |
| `trend` / `trend_ci` | 上升/下降/稳定/数据不足（仅有足够数据时） |
| `data_confidence` | high / medium / low / insufficient |

**静态表：`dim_species_status`**

| 字段 | 说明 |
|---|---|
| `taxon_id` | 内部 ID |
| `iucn_category`、`iucn_version` | 如 VU、2026-2 |
| `national_protection_level`、`national_protection_version` | 一级/二级、2021 |
| `china_redlist_category`、`china_redlist_version` | 如 VU、2020 卷（2023 发布） |
| `china_endemic` | 是否中国特有（需权威来源） |
| `source_urls` / `citation` | 来源与引用 |

**关键现实约束：** 目前拿不到合格的 `n_checklists`（完整名录分母）→ 无法产出可信的 `reporting_rate`。若将来只能用 GBIF EOD，可用 `eventID` 去重近似名单数，但无法筛完整名录/努力度（实测无 `samplingProtocol`/`sampleSizeValue`），应在 `data_status` 标 `limited/approximate`，并只用于“粗粒度参考”。【已验证：字段为空；推断：eventID 近似】

### 4.6 与 BirdTrace 现有架构的衔接（简述）

- BirdTrace 以 SQLite 为唯一工作存储/查询来源；`.birdtrace.json` 仅是同步/恢复镜像，不参与查询（主代理背景）。因此任何静态标签/预计算稀有度表都应落在 SQLite（或随版本分发的只读 seed 数据），不要从 `.birdtrace.json` 查询。【建议】
- 本地优先、低外部依赖、人工确认优先：**默认不联网**；如未来做 eBird API，必须显式用户开关/用户自己的 key，并且不把外部结果写入同步镜像（避免再分发）。【建议】
- 简洁优先：不新增独立“稀有度”页面/设置页；标签只在现有物种详情/筛选/统计中出现；不做评分/排行榜/曲线大图。【建议】

---

## 5. BirdTrace 应用场景建议

### 5.1 场景总表

| 场景 | 建议 | 做到什么程度（简洁优先） | 数据依赖 | 主要风险 |
|---|---|---|---|---|
| **鸟种信息展示** | **建议做（静态、低风险）** | 在现有物种详情显示一行状态标签：居留型（本省/中国）、国家重点保护（一级/二级）、IUCN 等级（带版本）、中国红色名录（可选）；标签可点开看来源/版本；**不做动态稀有度、不做评分、不做周曲线** | 静态表：国家重点名录（公开）、IUCN 类别标签（带版本）、居留型/红色名录（需许可或引用）；分类 crosswalk | 分类口径差异；版本过时；用户把 IUCN/保护等级误当稀有度；标签过多 |
| **照片筛选与检索** | **建议做“个人向”筛选；不做区域稀有度筛选** | 只加少量高价值筛选：个人首次、个人未确认/待确认、保护等级、居留型、年份/月份/省份；若已有筛选器，最多加 1–2 项，不新建页面 | 本地 SQLite（个人记录）+ 静态标签 | 若加入“稀有度”筛选会误导；筛选器膨胀；个人新种在数据少时不稳定 |
| **地图与观鸟点** | **不建议做稀有度/推荐；只保留个人拍摄地图** | 只显示“我的拍摄点/我的观鸟点”（基于本地照片 GPS）；不叠加 GBIF/birdreport/eBird 分布图层；不做稀有度热力图、观鸟点推荐、导航 | 本地 GPS；无需外部数据 | 外部数据许可/偏差；敏感物种位置泄露；产品范围膨胀 |
| **摄影成果统计** | **建议做基础统计** | 个人鸟种数、目/科覆盖、年度/省份分布、保护物种数、个人新种数；**不显示稀有度总分/星级/排名** | 本地 SQLite；静态保护标签 | 统计口径（亚种/逃逸鸟/未确认）；“保护物种数”需版本化 |
| **年度摄影年鉴** | **建议做（个人叙事）** | 年度新增鸟种、年度代表照片、个人首次/个人低频记录、年度保护物种；文案限定“个人记录中”；不声称物种客观稀有 | 本地 SQLite；可选静态标签 | 用户误读为物种稀有；年份边界（拍摄日期 vs 导入日期）；隐私 |
| **个人稀有鸟种展示** | **建议做（最有价值、零外部许可风险）** | 定义“我的稀有鸟种”=个人首次 + 个人拍摄次数少（如 ≤2 次）+ 与个人历史季节性偏离 + 保护等级高 + 待确认；文案用“个人罕见记录/我的新种/待确认”；不叫“该物种稀有” | 本地 SQLite（个人历史）；可选静态标签 | 新手样本少导致“人人稀有”；需明确“基于个人记录”；避免社交比较/榜单 |

### 5.2 分场景说明

1. **鸟种信息展示：**
   - 建议把“保护等级”和“居留型”分成两个独立小标签，并明确标注“保护等级不是稀有度”。IUCN 标签需带版本（如 “IUCN 2026-2”）与引用；国家重点保护带公告号（2021 年第 3 号）；中国红色名录带版本（优先 2020 卷/2023 发布）。
   - 若标签来源未获再分发许可（如郑光美/中国鸟类名录整表），先只上公开名录（国家重点 + IUCN 类别标签 + 可选中国红色名录），其余等许可。不要为了展示而引入整表数据。【建议】
   - UI：不新增页面；在现有详情面板加一行/可折叠小区域；标签数量控制在 3–4 个，避免“标签墙”。【建议】

2. **照片筛选与检索：**
   - 个人首次/个人新种是最可靠、零外部依赖的筛选；保护等级/居留型依赖静态表；区域稀有度筛选在数据不足时坚决不做。【建议】
   - 如果用户手动标记“迷鸟/待确认”，可作为一个用户标签筛选，但 UI 标明“个人标记”，不等于权威结论。【建议】

3. **地图与观鸟点：**
   - 鸟点推荐需要“物种出现概率/稀有度”数据，且外部数据许可/偏差/隐私问题严重；与“简洁优先、克制新增页面”冲突。建议只做个人拍摄地图；如果已有地图，不加外部图层。【建议】
   - 若未来做“观鸟点”，也应基于用户自己的记录/收藏点，而不是外部稀有度热力图。【建议】

4. **摄影成果统计：**
   - 统计应回答“我拍了多少/覆盖多少科/今年新增多少”，而不是“我拍了多少稀有鸟”。保护物种数可用静态标签，但需注明依据版本；个人首次/个人低频比“稀有度”更客观且完全本地。【建议】
   - 不建议做“稀有度平均分/稀有度排行”；不做跨用户比较。【建议】

5. **年度摄影年鉴：**
   - 用“本年度个人新种”“本年度首次记录”“本年度拍摄次数最少的鸟种”替代“稀有鸟种”；如果显示保护物种，注明“依据《国家重点保护野生动物名录》（2021）”。【建议】
   - 年鉴是叙事产品，应避免法律/事实风险：不使用“全球稀有/中国稀有”等未经数据支撑的措辞；所有“稀有”限定为“个人记录中”。【建议】

6. **个人稀有鸟种展示：**
   - 最符合 BirdTrace 本地优先、人工确认优先、简洁优先：完全基于本地 SQLite 的个人历史，不需要任何外部 API/许可；可结合静态保护标签增强叙事；可加“待专家确认”状态（人工确认优先）。【建议】
   - 建议显示“个人第 1 次记录 / 个人第 2 次记录 / 个人拍摄次数 1 / 上次记录 3 年前”等可核查事实，而不是给物种贴“稀有”标签。【建议】
   - 风险控制：新手用户样本少时，“个人罕见”会很多，需要说明“基于你的个人记录，不代表物种客观稀有度”；不要做用户间排行榜/社交比较。【建议】

### 5.3 「不建议做」清单

- 稀有度总分、星级、综合指数、加权排名、用户间稀有度排行榜。【建议】
- 在物种详情中显示“全球稀有/中国稀有/本省稀有”的强断言，尤其没有数据版本与样本量的情况。【建议】
- 运行时自动抓取/刷新 eBird API、IUCN API、iNaturalist API、birdreport API 作为稀有度来源。【建议】
- 打包 eBird Status & Trends 栅格/模型、IUCN 空间数据、BirdLife 分布图、birdreport 数据。【建议】
- 逆向/爬取 birdreport.cn 的私有签名接口（协议禁止，且技术不稳定）。【建议】
- 用 GBIF 原始记录数自动分级（记录数 ≠ 稀有度）。【建议】
- 自动判定“迷鸟/逃逸鸟”；自动给稀有物种打趋势箭头。【建议】
- 在 UI 中画复杂周频率曲线/热力图/大屏；新增“稀有度”独立页面或设置页。【建议】
- 为了数据源新增账号体系/在线服务/后端；破坏本地优先与简洁原则。【建议】
- 把 `.birdtrace.json` 作为查询来源或把外部稀有度数据写入同步镜像（会造成再分发/同步污染）。【建议】

### 5.4 RC2 约束下的建议

- **RC2 不做任何改动**：不新增字段、不改 SQLite schema、不接任何外部 API。【建议】
- RC2 后若要小步落地，优先级：
  1. 静态《国家重点保护野生动物名录》（2021）标签（公开、低风险）；
  2. IUCN 等级标签（仅类别，带版本/引用；法务确认后）；
  3. 居留型/省级分布（需取得中国鸟类名录/郑光美许可或仅做事实性引用）；
  4. 个人层“我的稀有记录/个人新种”（零外部依赖，最有价值）；
  5. 区域报告率（最后做；先取得含完整名录分母的许可数据并回测阈值）。【建议】

---

## 6. 输出与结论

### 6.1 三个最重要的结论

1. **“稀有度”只能分层、分维呈现，不能合成总分，也不能混同居留型。** 全球层用 IUCN/分布范围，国家层用保护名录/中国红色名录/居留型，省级层才谈报告率，本地/个人层用个人记录；“迷鸟”是独立的人工/评审标记，不是低频率档。【建议】【推断】
2. **中国没有现成的、可公开打包的“物种 × 省 × 周报告率”数据。** eBird API 需个人密钥且非商用、仅能覆盖有限需求；eBird S&T 明确禁止随软件分发；birdreport.cn 无公开 API 且条款禁止技术取数与商业利用；IUCN/BirdLife 禁止再分发。GBIF 上的 eBird EOD（CC BY 4.0，年度更新）是中国覆盖最高（CN 鸟类记录 89.9%）且可署名再利用的替代，但无 effort/完整名录字段、偏差大，只能做离线聚合/参考。【已验证】
3. **在最严格的“数据不足 ≠ 稀有”原则下，BirdTrace 现阶段最合适的产品形态是静态权威标签 + 个人层统计。** 区域报告率需满足最小样本（如省级 N≥50、阳性≥5）、写清数据版本与来源、每年重算，并对数据不足/未记录单独呈现；不应把 GBIF 记录数、iNat 观测数、eBird recent/notable 或 IUCN 等级直接包装成“稀有度”。【建议】

### 6.2 交付物与未完成验证

- 本报告：`D:\tmp2\research_rarity_aesthetics\A_rarity_report.md`
- 未实测/待补充：
  - 用有效 eBird API key 验证最近观察/区域统计成功响应结构、429/Retry-After 与配额提示（本轮无 key）。
  - 用有效 IUCN token 验证 v4 响应与字段（本轮无 token；按条款也不建议在 app 中自动调用）。
  - 访问 BirdLife DataZone 请求页/条款页（本轮被 429/Vercel checkpoint 拦截，信息来自官方页面检索摘要）。
  - 读取 birdreport.cn 的《中国鸟类名录》v12.0 XLS 与 2023/2024/2025 年报原文（本轮未取得签名接口/未下载文件）。
  - 获取中国鸟类名录/郑光美/中国红色名录的再分发许可条款（本轮仅核实题录/版权存在，未获书面许可）。
  - 用授权的中国报告率数据回测 20%/5%/1% 阈值与最小样本阈值（本轮为设计建议，未回测）。
- 本轮未触碰 BirdTrace 相关目录；未执行 git/构建/测试。

---

## 附录 A：数据来源核查表（汇总版）

> 与 2.1 表一致，便于单独引用；每格均附证据标签缩写：验=已验证，未=未实测，推=推断，建=建议。

| # | 来源 | 覆盖/粒度 | 许可（商用/署名/再分发/打包） | API/密钥/配额 | 更新 | 地理精度 | 记录数≠稀有度偏差 | 对 BirdTrace |
|---|---|---|---|---|---|---|---|---|
| 1 | eBird API v2 | 全球；观测/区域/分类；无物种×区域×周报告率 | 非商用；署名 eBird.org；不得分享 key；不得再分发/打包；商业需书面许可【验】 | 需 `X-eBirdApiToken`；无公开数值配额；无 key 403 空 body；taxonomy 可无 key【验】 | 近实时/按日【未】 | 点级；敏感种隐藏【未】 | 极高：努力度/城市/热点；recent/notable 非频率【推】 | 不能打包；仅用户自带 key 运行时少量调用（需法务）；RC2 不接【建】 |
| 2 | eBird Status & Trends（st-download API） | 2025 版 2,974 种；3 km、52 周；趋势 27 km、842 种（止 2022）；中国覆盖不完整【未】 | 非商用；**禁止 as part of software/API 再分发**；网站/App 仅 250 张未修改可视化；需引用/声明【验】 | 需 access key；`st-download.ebird.org/v1/list-obj`、`/v1/fetch`；R 包 ebirdst【未】 | 年度/交错（2026 Status、2027 Trends）【未】 | 3 km 栅格【未】 | 模型校正努力度，但中国不完整、物种不齐【推】 | 不可打包/不可派生进软件；不接【建】 |
| 3 | GBIF Occurrence API + eBird EOD | 全球；count/facet（country/stateProvince/datasetKey/year）；CN Aves 5,680,063 条，eBird EOD 5,104,756（89.9%）【验】 | 按数据集：eBird EOD CC BY 4.0（DOI 10.15468/aomfnb）；iNat/Observation.org CC BY-NC 4.0；需署名【验】 | 搜索无需认证；下载 API 需认证；无固定配额，429 限流【验/未】 | eBird EOD 年度（pubDate 2026-10-01）；iNat 周更【验/未】 | 点级；省字段；部分泛化【验】 | 极高：89.9% 来自 eBird；北京/上海/江苏等富集；无 effort/完整名录（实测字段为空）【验】 | 中国覆盖最高、可署名再利用；仅离线聚合/参考；不直接当稀有度【建】 |
| 4 | IUCN Red List API + 空间数据 | 全球评估；v4；版本 2026-2；空间数据需登录下载【验/未】 | 非商业；商业禁止；禁止再分发（含 API/web map/KML）；但 categories associated with named taxa 不限制；商业走 IBAT【验】 | v4 需 token；无 token 403 `{"error":"Forbidden"}`；v3 Cloudflare 403；无公开数值配额；滥用限流/吊销【验/未】 | 约半年一次【未】 | 全球范围/评估【未】 | 评估灭绝风险非稀有度；全球≠本地；DD 多【推】 | 可静态显示 IUCN 等级标签（带版本/引用）；不得抓取/打包；不自动化【建】 |
| 5 | BirdLife DataZone | 全球 >11,000 种分布图；敏感种省略【未】 | 非商业；不得转交第三方、不得再发布；须致谢；商业走 IBAT【未】 | 无公开 API；请求表；无配额信息【未】 | 定期（周期未核实）【未】 | 范围多边形（粗）【未】 | 范围≠丰度；全球粗粒度【推】 | 不可打包/再发布；不接【建】 |
| 6 | 中国观鸟记录中心 birdreport.cn | 中国 1400+ 种；点记录；省/市统计；年报/名录【验】 | 平台内容归记录中心；禁止技术手段取数；禁止商业利用；用户内容 CC BY-NC-SA 4.0；科研需申请审核【验/未】 | 无公开 API；私有 `api.birdreport.cn` 需 sign/timestamp/requestId；未签名实测 400/403；个人记录可导出 Excel【验】 | 实时记录；年报/名录年度【未】 | 点级（敏感种处理未核实）【未】 | 高：公民科学努力度/城市富集；比赛数据可能隔离；年报仅 1,291 种图【未】 | 无公开 API、禁止爬取；RC2 不接；需书面许可【建】 |
| 7 | iNaturalist | 全球；中国鸟类 481,681 条；*Grus japonensis* 中国 293；*Grus monacha* 中国 156【验】 | 默认 CC BY-NC；用户可改 CC0/CC BY/CC BY-NC/CC BY-SA/CC BY-ND/保留；GBIF 仅 CC0/CC BY/CC BY-NC 的 RG；媒体单独授权【未】 | 读取无需 key（实测）；建议 60/分、上限 100/分、约 1 万/日；批量走导出/GBIF【未】 | 近实时；GBIF 周更【未】 | 点级；敏感种 obscured（实测）【验】 | 高：照片/城市/可达性；中国样本远小于 eBird【验/推】 | 非主要来源；不打包；不建议接入【建】 |
| 8 | 中国鸟类分类与分布名录（郑光美，第四版 2023） | 中国；26 目 115 科；1,505（论文）/1,507（出版社）种；含分布/居留型；ISBN 9787030754165【未】 | 纸质书版权；无开放许可/API；不可整表再分发【推】 | 无 API【未】 | 版次更新（2005/2011/2017/2023）【未】 | 省级有/无 + 居留型；无坐标/频率【未】 | 存在/居留型，无频率；分类滞后【推】 | 可作静态参考（需许可/引用）；不提供稀有度；需 crosswalk【建】 |
| 9 | 国家重点保护野生动物名录（2021） | 全国；980 种+8 类；一级 234 种+1 类、二级 746 种+7 类；鸟类 394（92+302）或 391（90+301）【验/未】 | 政府公告可引用/静态内置；无 API【验】 | 无 API；PDF【验】 | 2021-01-04 施行【验】 | 全国【验】 | 保护等级≠稀有度；统计口径差异【验/推】 | 最适合静态内置；不参与稀有度【建】 |
| 10 | 中国脊椎动物红色名录（2016；2020 卷 2023 发布） | 全国；2016 评估 4,357 种；鸟类 1,372 种（RE3/CR15/EN51/VU80/NT190/LC876/DD157）；2020 卷 4,767 种、2023-05-22 发布【验/未】 | 期刊/公告 PDF；无 API；再分发许可未核实【未】 | 无 API【未】 | 2016；2020 评估 2023 发布【验】 | 全国【验】 | 灭绝风险非频率；2016 较旧【推】 | 静态“中国红色名录”标签（优先 2020 卷）；不参与稀有度；先确认许可【建】 |
| 11 | 中国观鸟年报 | 中国；基于 birdreport；2023 年报 1,291 种分布图；2020–2025 可下载【未】 | PDF 公开下载；受平台协议/版权约束；不可批量再分发【未】 | 无 API；不可机读【未】 | 年度【未】 | 全国/区域分布图【未】 | 公民科学偏差；模型输出【推】 | 仅背景参考/引用；不集成【建】 |

---

## 附录 B：参考来源清单

### 官方条款、API 与数据页

1. eBird API Terms of Use — <https://www.birds.cornell.edu/home/ebird-api-terms-of-use/>
2. eBird Data Access Terms of Use — <https://www.birds.cornell.edu/home/ebird-data-access-terms-of-use/>
3. eBird API 2.0 文档（Postman）— <https://documenter.getpostman.com/view/664302/S1ENwy59>
4. eBird API key 生成 — <https://ebird.org/api/keygen>
5. eBird Status & Trends — <https://science.ebird.org/status-and-trends>
6. eBird Status & Trends FAQ — <https://science.ebird.org/en/status-and-trends/faq>
7. eBird Status & Trends Products Terms of Use — <https://ebird.org/about/products-access-terms-of-use>
8. eBird Status & Trends 下载数据 — <https://science.ebird.org/en/status-and-trends/download-data>
9. eBird Status & Trends 访问申请 — <https://ebird.org/st/request>
10. ebirdst API vignette — <https://github.com/ebird/ebirdst/blob/main/docs/articles/api.md>
11. ebirdst product changelog — <https://ebird.github.io/ebirdst/articles/product-changelog.html>
12. eBird 支持页：EBD/EOD/Status & Trends — <https://support.ebird.org/en/support/solutions/articles/48000838205>
13. eBird Glossary（Frequency 定义）— <https://ebird.freshdesk.com/en/support/solutions/articles/48000948655>
14. eBird Bar Charts 说明（频率分档）— <https://ebird.freshdesk.com/en/support/solutions/articles/48001255130>
15. GBIF API 文档 — <https://techdocs.gbif.org/en/openapi/>
16. GBIF 引用指南 — <https://www.gbif.org/citation-guidelines>
17. GBIF 服务条款 — <https://www.gbif.org/terms>
18. GBIF eBird EOD 数据集 — <https://www.gbif.org/dataset/4fa7b334-ce0d-4e88-aaae-2e0c138d049e>（DOI: 10.15468/aomfnb）
19. GBIF iNaturalist Research-grade Observations 数据集 — <https://www.gbif.org/dataset/50c9509d-22c7-4a22-a47d-8c48425ef4a7>
20. IUCN Red List API — <https://api.iucnredlist.org/>
21. IUCN Red List Terms of Use — <https://www.iucnredlist.org/terms/terms-of-use>
22. IUCN Red List Categories and Criteria — <https://www.iucnredlist.org/assessment/red-list-categories-and-criteria>
23. IUCN Red List 空间数据下载 — <https://www.iucnredlist.org/resources/spatial-data-download>
24. BirdLife DataZone — <https://datazone.birdlife.org/>
25. BirdLife 分布数据请求 — <https://datazone.birdlife.org/species/requestdis>
26. BirdLife 条款 — <https://datazone.birdlife.org/terms-and-conditions>
27. 中国观鸟记录中心首页 — <https://www.birdreport.cn/>
28. 中国观鸟记录中心服务协议 — <https://www.birdreport.cn/home/terms/page.html>
29. 中国观鸟记录中心文件下载 — <https://www.birdreport.cn/home/files/download.html>
30. iNaturalist API — <https://api.inaturalist.org/v1/>
31. iNaturalist API Recommended Practices — <https://www.inaturalist.org/pages/api+recommended+practices>
32. iNaturalist Terms — <https://www.inaturalist.org/pages/terms>

### 中国名录、保护名录与红色名录

33. 国家林业和草原局、农业农村部公告 2021 年第 3 号《国家重点保护野生动物名录》— <https://www.forestry.gov.cn/main/5461/20210205/122418860831352.html>
34. 蓬莱区政府转载《国家重点保护野生动物名录》（总规模/级别统计）— <https://www.penglai.gov.cn/art/2021/9/16/art_13634_2919703.html>
35. 《生物多样性》2023 年论文表 2（鸟类 391 种：一级 90、二级 301）— <https://www.biodiversity-science.net/article/2023/1005-0094/1005-0094-31-8-23045/T2.html>
36. 蒋志刚等（2016）《中国脊椎动物红色名录》，生物多样性 24(5): 500–551，DOI 10.17520/biods.2016076 — <https://www.biodiversity-science.net/CN/10.17520/biods.2016076>
37. 张雁云等（2016）《中国鸟类红色名录评估》，生物多样性 24(5): 568–577，DOI 10.17520/biods.2015294 — <https://www.biodiversity-science.net/CN/10.17520/biods.2015294>
38. 生态环境部、中国科学院公告 2023 年第 15 号《中国生物多样性红色名录—脊椎动物卷（2020）》— <https://www.mee.gov.cn/xxgk2018/xxgk/xxgk01/202305/t20230522_1030745.html>
39. 中国科学院：2023 年红色名录发布 — <https://www.cas.cn/sygz/202305/t20230522_4888693.shtml>
40. 科学出版社（《中国鸟类分类与分布名录（第四版）》出版信息，ISBN 9787030754165）— <https://www.sciencep.com/>（具体书目页未直接抓取；种数/版次数据来自检索摘要与《动物学杂志》2024, 59(5) 综述）
41. 中国科学院沈阳应用生态研究所：留鸟/夏候鸟/冬候鸟/旅鸟定义 — <https://iae.cas.cn/sycsz/xwgg/kphd/202504/t20250429_7638511.html>
42. 搜狐科普：留鸟、繁殖鸟、夏候鸟、冬候鸟、旅鸟、迷鸟定义 — <https://www.sohu.com/a/556759632_121390812>

### 本轮实测命令（可复现；无密钥）

```bash
# eBird API v2（无 key / 无效 key）
curl -sS -m 30 -i "https://api.ebird.org/v2/ref/region/list/country/world"
curl -sS -m 30 -i -H "X-eBirdApiToken: invalidtestkey" "https://api.ebird.org/v2/ref/region/list/country/world?fmt=json"
curl -sS -m 30 -i "https://api.ebird.org/v2/data/obs/CN-11/recent?back=7&maxResults=3"
curl -sS -m 30 -i "https://api.ebird.org/v2/product/stats/CN-11"
curl -sS -m 90 "https://api.ebird.org/v2/ref/taxonomy/ebird?fmt=json&locale=zh_SIM"

# GBIF
curl -sS "https://api.gbif.org/v1/species/match?name=Grus%20japonensis"
curl -sS "https://api.gbif.org/v1/occurrence/search?taxonKey=2474944&country=CN&limit=0&facet=stateProvince&facetLimit=40&facet=datasetKey&facetLimit=8"
curl -sS "https://api.gbif.org/v1/occurrence/search?taxonKey=2474943&country=CN&limit=0&facet=stateProvince&facetLimit=40"
curl -sS "https://api.gbif.org/v1/occurrence/search?taxonKey=5231198&country=CN&limit=0&facet=stateProvince&facetLimit=12&facet=datasetKey&facetLimit=5"
curl -sS "https://api.gbif.org/v1/occurrence/search?classKey=212&country=CN&limit=0&facet=datasetKey&facetLimit=6"
curl -sS "https://api.gbif.org/v1/dataset/4fa7b334-ce0d-4e88-aaae-2e0c138d049e"

# IUCN
curl -sS -m 30 -i "https://apiv3.iucnredlist.org/api/v3/species/Grus%20japonica?token="
curl -sS -m 30 -i "https://apiv3.iucnredlist.org/api/v3/species/Grus%20japonensis"
curl -sS -m 30 -i "https://api.iucnredlist.org/api/v4/taxa/scientific_name?genus_name=Grus&species_name=japonensis"

# birdreport.cn
curl -sS -m 30 -i "https://www.birdreport.cn/"
curl -sS -m 30 "https://www.birdreport.cn/assets/js/site.js"
curl -sS -m 30 -X POST "https://api.birdreport.cn/front/files/download" -H "Content-Type: application/x-www-form-urlencoded; charset=UTF-8" --data "page=1&limit=10" -i
curl -sS -m 30 "https://api.birdreport.cn/front/files/download?page=1&limit=5" -i

# iNaturalist
curl -sS "https://api.inaturalist.org/v1/taxa?q=Grus%20japonensis&per_page=1"
curl -sS "https://api.inaturalist.org/v1/observations?taxon_name=Grus%20japonensis&place_id=6903&per_page=1"
curl -sS "https://api.inaturalist.org/v1/observations?taxon_name=Grus%20monacha&place_id=6903&per_page=1"
curl -sS "https://api.inaturalist.org/v1/observations?taxon_id=3&place_id=6903&per_page=1"
```

---

**报告完。**
