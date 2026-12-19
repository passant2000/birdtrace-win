# BirdTrace 稀有度静态标签：候选数据来源许可边界核实

- **核实日期**：2026-12-19
- **任务性质**：纯调查，不改代码。网络抓取与工作底稿位于 `D:\tmp2\research_rarity_aesthetics\_tmpD\`。
- **动作分层**：
  - **L1 引用**：在文档/说明中引用来源，附出处。
  - **L2 显示**：在软件 UI 中向用户展示标签值，如「IUCN VU」「国家二级」。
  - **L3 随包分发**：把数据作为文件/表随软件安装包或开源仓库分发。
  - **L4 修改转换后分发**：提取、重新组织、转换格式后随包分发，如生成「全物种×等级」映射表/JSON。
- **声明**：本报告是资料核实与风险分析，**不构成法律意见**，也不构成任何许可承诺。正式发布、商业化或大规模使用前，建议由法务或专业律师复核。所有「可行」均默认以注明出处、不歪曲原意、不暗示官方或 IUCN 背书为前提。

---

## 0. 结论矩阵

| 编号 | 来源 | L1 引用 | L2 UI 显示 | L3 随包分发 | L4 修改转换后分发 |
|---|---|---|---|---|---|
| 1 | 《国家重点保护野生动物名录》（国家林草局、农业农村部公告 2021 年第 3 号） | 可行 | 可行 | 可行 | 可行 |
| 2 | IUCN Red List Categories（等级标签，2026-2） | 可行 | 可行（仅单物种标签，注明版本） | 不可行（未经书面许可） | 边界模糊，保守按不可行/需书面许可 |
| 3a | 2016《中国脊椎动物红色名录》期刊论文（蒋志刚等；鸟类卷张雁云等） | 可行 | 有限可行（仅单条事实标签，不批量照搬） | 不可行 | 不可行（需编辑部许可） |
| 3b | 2020《中国生物多样性红色名录—脊椎动物卷（2020）》（生态环境部、中国科学院公告 2023 年第 15 号附件） | 可行 | 可行 | 可行（非商业；商业原版原式转载注意网站声明） | 可行（注明来源、不歪曲；商业场景建议确认） |
| 4 | 郑光美主编《中国鸟类分类与分布名录》第四版（科学出版社，2023，ISBN 9787030754165） | 可行 | 有限可行（仅人工整理少量事实性引用） | 不可行 | 不可行（需出版社/作者授权） |

**读表说明**：

- **可行**：在所述动作范围内，依据当前核实无需另行取得著作权许可；仍需遵守署名、完整性、不侵权等一般义务。
- **不可行**：除非另行取得书面许可，不要做。
- **有限可行**：只适合少量事实、单条标签或人工整理；不能批量复制表格或整库提取。
- **边界模糊，保守按不可行**：条款存在两种以上合理解释，按最保守方式处理，先取得书面许可。

**核心建议**：

1. 静态标签组合优先用 **来源 1（国家保护级别）+ 来源 3b（2020 红色名录）**，两者均为官方公告/官方附件路径，L3/L4 最干净。
2. **IUCN 只做 L2 单物种 UI 展示**；不要把「全部鸟种×IUCN 等级」映射表随包分发。确需打包，先向 IUCN Red List Unit 申请书面许可/Waiver；商业场景可了解 IBAT。
3. **2016 期刊论文和 2023 图书只做 L1 引用**；图书中的居留型/省级分布仅建议人工整理少量事实并注明出处，整表使用需另行取得许可。

---

## 1. 《国家重点保护野生动物名录》（2021 年第 3 号公告）

### 1.1 核实信息

- **文件名称**：国家林业和草原局 农业农村部公告（2021 年第 3 号）（国家重点保护野生动物名录）
- **发布机关**：国家林业和草原局、农业农村部
- **文号**：2021 年第 3 号
- **落款日期**：2021 年 2 月 1 日；官网发布时间：2021 年 2 月 5 日
- **公告原文**（[已验证]）：
  > 《国家重点保护野生动物名录》（见附件）于2021年1月4日经国务院批准，现予以公布，自公布之日起施行。
- **附件**：《国家重点保护野生动物名录》PDF，共 38 页；本次抓取为扫描件，未逐页 OCR（[已验证附件存在并可下载；附件内文未OCR]）。
- **官方页面**：https://www.forestry.gov.cn/main/5461/20210205/122418860831352.html
- **附件 PDF**：https://www.forestry.gov.cn/html/main/main_5461/20210205122418860831352/file/20210205151950336764982.pdf

### 1.2 法律依据原文

《中华人民共和国著作权法》（2020 年 11 月 11 日第三次修正）第五条（[已验证]）：

> 第五条　本法不适用于：
>
> （一）法律、法规，国家机关的决议、决定、命令和其他具有立法、行政、司法性质的文件，及其官方正式译文；
>
> （二）单纯事实消息；
>
> （三）历法、通用数表、通用表格和公式。

来源：

- 中国政府网：https://www.gov.cn/guoqing/2021-10/29/content_5647633.htm
- 中国人大网：http://www.npc.gov.cn/npc/c2/c30834/202011/t20201119_308796.html

### 1.3 分析与分级结论

**性质判断（[推断]）**：该公告由国家林草局、农业农村部联合发布，名录于 2021 年 1 月 4 日经国务院批准，并以公告附件形式整体公布。公告本身属于国家机关发布的具有行政性质的文件；名录是公告不可分割的附件，应随公告一并适用《著作权法》第五条第（一）项。因此，**该公告及名录附件不适用《著作权法》**，不属于著作权保护对象。

需要区分：

- 「本法不适用于」意味着著作权法不赋予排他性复制/发行权，官方文件可以被自由复制、转载、分发；但这不等于官方的「开放许可」，也不代表可以歪曲内容、删改保护级别或暗示官方背书。
- 公告页面、网站版式、徽标、第三方图片等，如果存在，可能另有网站条款或第三方权利；本报告只针对公告文本和名录表格。
- 名录中的物种名、保护级别本身也是事实性信息；官方文件属性是更直接、更干净的依据。

**逐层结论**：

| 层级 | 结论 | 说明 |
|---|---|---|
| L1 引用 | **可行** | 在文档中引用公告文号、发布日期、附件名称和链接即可；建议同时写明「2021 年第 3 号公告」。 |
| L2 UI 显示 | **可行** | 显示「国家一级/国家二级」等标签；建议在详情页注明「来源：国家林草局、农业农村部公告 2021 年第 3 号」。 |
| L3 随包分发 | **可行** | 可以直接随包放入官方 PDF 或完整名录表格；建议保留公告文号、附件名称、版本日期，不要改变保护级别。 |
| L4 修改转换后分发 | **可行** | 可以提取鸟类子集，生成「物种×保护级别」表/JSON；建议保留原始限定语（如「仅限野外种群」）、备注和来源版本，避免语义丢失。 |

**操作建议（[建议]）**：

- 以官方 PDF 为准做 OCR/人工校对；扫描件识别错误可能导致保护级别错配，法律许可不等于数据准确。
- 如果官方后续发布新版名录，应在数据中保留版本号与生效日期，不要静默覆盖旧版标签。
- 不建议使用「官方认证」「国家林草局推荐」等表述。

---

## 2. IUCN Red List Categories（等级标签）

### 2.1 条款原文与版本

IUCN 官网当前页面显示 Red List 数据版本 **2026-2**，Terms 页面标题为 **The IUCN Red List Terms and Conditions of Use (version 3.1, June 2024)**。需要注意：用户提到的「第 3 条 places no restrictions...」位于 **第 3 条「No Commercial Use」的最后一句**，不是单独的「Categories」条款；**第 4 条**标题为 **「No Reposting and/or Redistribution」**。

以下为关键原文（[已验证]，已抓取页面文本）：

**第 1 条（定义「IUCN Red List Data」）**：

> For the purposes of this Agreement, IUCN Red List Data comprise all tabular, and all spatial and associated attribute data, contained within The IUCN Red List.

**第 3 条（No Commercial Use）**：

> Neither (a) IUCN Red List Data nor (b) any work derived from or based upon IUCN Red List Data (i.e., “Derivative Works”) may be put to Commercial Use without the prior written permission of IUCN.

> However, IUCN warrants that you are free to view and query The IUCN Red List, and places no restrictions on use of the IUCN Red List Categories associated with each named taxonomic entity. (See section 15 for Definitions of Terms).

**第 4 条（No Reposting and/or Redistribution）**：

> All forms of reposting, and any sub-licensing, reselling, or other forms of redistribution of IUCN Red List Data in their original format, either whole or in part, alone or combined with other data, including within Derivative Works, are strictly prohibited without the prior written permission of IUCN.

**第 15 条（Definitions of Terms）**：

> Reposting involves publishing IUCN Red List Data in a largely unmodified form, in whole or in part, alone or combined with other data, by any means including (but not limited to) electronic formats such as a website or internet posting. If the data reposted are also made available for download, then the act of downloading falls under Redistribution.

> Redistribution involves distributing or transmitting IUCN Red List Data to any third party, in whole or in part, by any means including (but not limited to) electronic formats such as web downloads, through web services such as APIs, through interactive web maps that grant users download access, KML files or file transfer protocols, electronic mailing, redistributing via a computer newtork, digital storage, memory stick, or any other electronic media or device. Sub-licensing and reselling are forms of Redistribution.

> A Derivative Work is a new work that is based upon all, or part, of the IUCN Red List Data. To be considered a Derivative Work, the new work must be transformative and include originality on the part of the creator, otherwise it may simply be considered Reposting or Redistribution, depending on the way the new work is made available.

来源：

- IUCN Terms of Use：https://www.iucnredlist.org/terms/terms-of-use
- IUCN Red List API 页面：https://api.iucnredlist.org/

**API 页面的补充原文**（[已验证]）：

> The use of the API falls under the same Terms of Use as the Red List.

> ...it is recommended that you cache the data within your systems (please check for permissions first by contacting the Red List)...

> Use of the Red List API for commercial purposes is strictly forbidden.

> We may need to restrict access if the API is being used for purposes that do not align with our mission, such as mobile app development, inclusion in computing courses, or visualization projects unrelated to conservation.

### 2.2 边界分析：「IUCN Red List Data」与「Categories」

#### （1）Categories 是否属于 Red List Data

第 1 条把 Data 定义为「all tabular, and all spatial and associated attribute data」。等级（VU/EN 等）是附着于分类实体的属性数据，**按文义表面上属于 Data**。但第 3 条最后一句又明确对「IUCN Red List Categories associated with each named taxonomic entity」的 **use** 不作限制。因此 Categories 处于「原则上是 Data，但有专门豁免」的位置。第 15 条的定义清单只定义了 Reposting、Redistribution、Commercial Use、Derivative Works，没有单独定义「IUCN Red List Categories」，这也是边界不清的原因之一。

#### （2）L2 单物种 UI 显示

**结论：可行**（[推断]，但依据较强）。

第 3 条最后一句明确：「places no restrictions on use of the IUCN Red List Categories associated with each named taxonomic entity」。在 App 中对一个已命名物种显示「IUCN VU」或「IUCN EN（2026-2）」属于对与该物种关联的 Category 的使用，落在该句范围内。该句位于第 3 条「No Commercial Use」中，是对商业使用限制的明确例外；因此即使 App 有商业化场景，单物种等级标签的使用也有较强依据不受第 3 条限制。

但应注意：

- 仍建议在第 6 条意义上注明来源与数据版本，例如 `IUCN 2026. The IUCN Red List of Threatened Species. Version 2026-2. https://www.iucnredlist.org`；单物种详情页写「IUCN Red List 2026-2」更清晰。
- 这条豁免的措辞是「use」，不是「redistribute / repost / sublicense」。把它扩展为「可以把全库 Categories 打包再分发」并不自然。
- 如果 UI 同时展示几百/上千个物种的等级，实质上已接近批量提取，风险会从 L2 滑向 L3/L4，而不只是「显示单物种标签」。

#### （3）L3 原始格式随包分发

**结论：不可行**（未经 IUCN 事先书面许可）。

第 4 条明确禁止「any sub-licensing, reselling, or other forms of redistribution of IUCN Red List Data in their original format, either whole or in part, alone or combined with other data, including within Derivative Works」，并列举了电子格式、网站下载、API、Web map、KML、FTP、邮件、公共数据归档、计算机存储、U 盘等。把 IUCN 的原始 CSV/表格/API 导出文件随安装包或开源仓库分发，属于典型的「original format」再分发，不能依赖第 3 条的 Categories 豁免。即使是非商业、教育或科研用途，第 5 条只授予 use/download/print 的有限许可，不包含再分发。

#### （4）L4 全物种×等级映射表（batch extract 后转换格式）

**结论：边界模糊，保守处理为不可行/需 IUCN 事先书面许可**（[推断]）。

这是本报告最需要谨慎的地方，存在两种可辩护的读法：

- **对使用者较有利的读法**：第 3 条说对「Categories associated with each named taxonomic entity」的 use 不设限制；一张「物种名→等级」映射表在信息内容上就是这些 Categories + 物种名，且经过了格式转换，不是第 4 条所说的「in their original format”。按此读法，L4 可能可行（至少非商业）。
- **对 IUCN 较有利的读法**：Categories 是「associated attribute data」，属于第 1 条的 Data；第 3 条只豁免「use」（查看、查询、展示），第 4 条另行禁止「reposting/redistribution in whole or in part, alone or combined with other data, including within Derivative Works」。第 15 条把「Reposting」定义为「publishing IUCN Red List Data in a largely unmodified form, in whole or in part, alone or combined with other data」；把全部鸟种的等级批量提取成表，内容上是对 Data 的「part」的「largely unmodified」复制，且与物种名等数据组合，符合 Reposting/Redistribution 的外观。第 15 条还要求 Derivative Work 必须「transformative and include originality」；机械的批量抽取、改列名、换 JSON 格式通常不构成这种意义上的 Derivative Work，因此不能靠「我转换了格式」当然排除第 4 条。第 4 条又特意写了「including within Derivative Works」，表明即使包装成衍生作品，也不能未经许可再分发其中的 Data。

**为什么保守处理**：

1. 第 4 条的「either whole or in part」没有给出数量门槛；「全部鸟种×等级」很难主张是微量。
2. 第 15 条的「Reposting」强调「largely unmodified form」，批量提取的等级值和物种名基本原样保留，只是重新排表；「转换格式」本身不等于「transformative/original」。
3. IUCN API 页面明确说缓存要「check for permissions first」，并禁止 scraping、商业使用，且可能限制 mobile app development 等用途；这说明 IUCN 对批量获取/再分发持保守态度。
4. 「original format」确实存在文义空隙：新生成的 JSON 不是 IUCN 原始表格格式；但第 4 条同时覆盖「including within Derivative Works」和「in part」，把「换格式」当作规避路径说服力不足。

**因此**：

- 若只是 **L2 单物种 UI 展示**，直接适用第 3 条 Categories 豁免，不必依赖这个争议点。
- 若要做 **L3/L4 全物种映射表随包分发**，应视为「边界模糊，保守按需书面许可处理」：先联系 IUCN Red List Unit（redlist@iucn.org）说明用途、分发范围、是否商业、是否开源，申请书面许可/Waiver。
- 若拿不到许可，替代方案是运行时按单物种查询 API（不缓存全库、不批量抓取）；但 API 对 mobile app、商业用途、缓存和 scraping 均有限制，需逐项核对，商业场景可了解 IBAT（https://www.ibat-alliance.org/）。

**状态标注**：

- [已验证] Terms 3.1 原文、API 页面原文、版本号 2026-2。
- [推断] 第 3 条豁免与第 4 条限制的边界、L4 的法律定性。
- [未实测] 未联系 IUCN，未测试 Waiver 是否/如何获批。
- [建议] 不将全物种×等级映射表随包分发；如确需，先取得书面许可。

---

## 3. 《中国脊椎动物红色名录》：2016 期刊版与 2020 官方公告版

### 3.1 2016 期刊论文版

#### 3.1.1 文献信息（[已验证]）

- **总论/数据论文**：蒋志刚等，2016，中国脊椎动物红色名录，*生物多样性*，24(5): 500–551，DOI: 10.17520/biods.2016076。
  - 文章页：https://www.biodiversity-science.net/CN/10.17520/biods.2016076
- **鸟类卷**：张雁云等，2016，中国鸟类红色名录评估，*生物多样性*，24(5): 568–577，DOI: 10.17520/biods.2015294。
  - 文章页：https://www.biodiversity-science.net/CN/Y2016/V24/I5/568
  - PDF：https://www.biodiversity-science.net/fileup/PDF/w2015-294.pdf

2016 数据论文正文明确说：

> 本数据论文列出了《中国脊椎动物红色名录》, 按哺乳纲、鸟纲、爬行纲、两栖纲和内陆鱼类排序。

论文还说明该名录于 2015 年 5 月 23 日以「环境保护部、中国科学院 2015 年第 32 号公告」形式发布（[已验证，2016 年 PDF 第 501 页]）。2015 年公告确实存在，官方页面为 https://www.mee.gov.cn/xxgk2018/xxgk/xzgfxwj/202301/t20230117_1013371.html；但其附件是 55 页的《评估报告》，而 2016 年期刊数据论文是期刊版权载体。当前应优先使用 2020 官方版（见 3.2）。

#### 3.1.2 期刊版权政策（[已验证]）

《生物多样性》官网「版权转让协议」页面（页面显示发布日期 2010-12-17）第 6、9 条原文：

> 6. 稿件接受发表后，作者将稿件的各种版权（包括但不限于复制权、发行权、信息网络传播权、广播权、汇编权、改编权等）转让给《生物多样性》编辑部。

> 9. 稿件发表后，作者有权将文章PDF格式的全文链接到个人或本单位网页上，或发送给相关人员。编辑部提供免费下载服务。网址： http://www.biodiversity-science.net

来源：

- 中文：https://www.biodiversity-science.net/CN/column/column51.shtml
- 英文：https://www.biodiversity-science.net/EN/column/column51.shtml

**核实要点**：

- 该协议是**版权转让**模式，不是作者保留版权的 CC 开放许可模式；全文未出现 Creative Commons 或 CC BY 等许可声明。
- 期刊提供**免费在线下载**（期刊介绍称 1999 年起全文上网供读者免费浏览下载），但「免费下载」不等于「允许再分发/改编/随包分发」。
- 作者保留的权利主要是把 PDF 链接到个人/单位网页或发送给相关人员；没有授予第三方批量再分发或商业再利用的权利。
- 2016 年论文页面和 PDF 中未发现 CC 许可声明；结合期刊标准协议，[推断] 2016 年论文的复制、发行、信息网络传播、汇编、改编等权利已按协议转让给编辑部，至少不存在开放再分发许可。

#### 3.1.3 逐层结论

| 层级 | 结论 | 说明 |
|---|---|---|
| L1 引用 | **可行** | 引用论文、DOI、页码；若使用 2015 公告背景，可同时注明 2015 年第 32 号公告。 |
| L2 UI 显示 | **有限可行** | 单个物种的「VU/EN」是事实性标签，风险低；可注明「2016 中国脊椎动物红色名录」。但不要从论文表格批量抓取后整表展示；批量复刻表格的选编/表达可能构成实质性复制。 |
| L3 随包分发 | **不可行** | 不能把 2016 论文 PDF 或论文中的名录表格随安装包/开源仓库分发；免费下载不等于再分发许可。需《生物多样性》编辑部书面许可。 |
| L4 修改转换后分发 | **不可行** | 从 2016 数据论文提取「全物种×等级」映射表并随包分发，属于对论文/汇编的实质性复制与再分发，需编辑部许可；无 CC 或其他开放许可支撑。 |

**建议**：2016 论文适合作为历史版本和学术引用；如果 BirdTrace 需要的是「当前中国红色名录」标签，直接使用 3.2 的 2020 官方公告附件，既更新，也避免期刊版权问题。[建议]

---

### 3.2 2020 官方公告版（推荐）

#### 3.2.1 公告与附件（[已验证]）

- **标题**：关于发布《中国生物多样性红色名录—脊椎动物卷（2020）》和《中国生物多样性红色名录—高等植物卷（2020）》的公告
- **发布机关**：生态环境部、中国科学院
- **文号**：公告 2023 年 第 15 号
- **落款日期**：2023 年 5 月 18 日；生态环境部办公厅 2023 年 5 月 19 日印发
- **公告原文**：
  > 为掌握生物多样性受威胁状况，加强生物多样性保护，生态环境部和中国科学院联合更新了《中国生物多样性红色名录—脊椎动物卷（2020）》和《中国生物多样性红色名录—高等植物卷（2020）》，现予公布。具体名录可在生态环境部政府网站（www.mee.gov.cn）查询。
- **附件 1**：中国生物多样性红色名录—脊椎动物卷（2020），PDF 共 265 页；封面署「生态环境部 中国科学院」，目录列哺乳类、鸟类、爬行类、两栖类、淡水鱼类；鸟类表从第 39 页开始，表头包括序号、科、Family、中文名、学名、濒危等级、评估依据、特有种。
- **官方页面**：https://www.mee.gov.cn/xxgk2018/xxgk/xxgk01/202305/t20230522_1030745.html
- **附件 1 PDF**：https://www.mee.gov.cn/xxgk2018/xxgk/xxgk01/202305/W020230522536559098623.pdf

#### 3.2.2 性质与网站声明

**性质判断（[推断]）**：公告由生态环境部、中国科学院联合发布，并以公告附件形式整体公布《脊椎动物卷（2020）》。公告本身属于国家机关发布的具有行政性质的文件；附件是公告明确列明的组成部分，按整体解释，应落入《著作权法》第五条第（一）项，不适用《著作权法》。与 2016 期刊版相比，这是更干净的官方文件路径。

但要注意两点：

1. 附件内容是一部科学评估报告/数据表，不是典型「法规条文」；是否属于「其他具有行政性质的文件」在极端争议中可能存在解释空间。非商业、转化性使用风险低；商业性原版原式使用建议更谨慎。
2. 生态环境部网站有单独的《网站声明》（[已验证]）：
   > 任何媒体、互联网站和商业机构不得利用本网站发布的内容进行商业性的原版原式地转载，也不得歪曲和篡改本网站所发布的内容。
   >
   > 本网站所涉及到的版权归本网站所属，所提供的资料如与相关纸质文本不符，以纸质文本为准。
   - 来源：https://www.mee.gov.cn/home/wzsm/
   - 该声明不是开放许可，而是网站使用条款。它禁止「商业性的原版原式转载」和「歪曲、篡改」；非商业的转换、摘录、生成映射表不在其明确禁止范围内，但商业场景下单凭《著作权法》第五条可能不足以完全排除该网站条款的适用争议。

#### 3.2.3 逐层结论

| 层级 | 结论 | 说明 |
|---|---|---|
| L1 引用 | **可行** | 引用公告文号（2023 年第 15 号）、附件名称、页码/表名；建议注明「生态环境部、中国科学院，2023」。 |
| L2 UI 显示 | **可行** | 显示「中国红色名录 CR/EN/VU」等；建议在详情页注明来源和「2020 版」。 |
| L3 随包分发 | **可行（推断）** | 非商业随包分发官方 PDF 或表格，风险低；若为商业性「原版原式」转载，注意 MEE 网站声明，建议取得许可或改为转换后的数据表。 |
| L4 修改转换后分发 | **可行（推断）** | 提取鸟类子集、生成「物种×等级」JSON/表，属于对官方文件的转换利用；建议保留来源、版本、表头含义，不要改变等级或删改限定语。商业场景建议法务确认网站声明的影响。 |

**建议**：把 3.2 作为 BirdTrace 的中国红色名录静态标签来源；不要用 2016 期刊版做批量提取。[建议]

---

## 4. 郑光美主编《中国鸟类分类与分布名录》第四版

### 4.1 核实信息（[已验证]）

- **书名**：中国鸟类分类与分布名录（第四版）
- **英文名**：A Checklist on the Classification and Distribution of the Birds of China (Fourth Edition)
- **主编**：郑光美
- **出版社**：科学出版社（中国科技出版传媒股份有限公司）
- **出版时间**：2023 年 6 月（科学出版社页面标注 2023-06-01；部分馆藏著录为 2023.5/2023.7）
- **ISBN**：978-7-03-075416-5 / 9787030754165
- **定价**：268.00 元
- **形态**：平装，16 开，496 页，769,000 字
- **内容简介**（科学出版社页面原文）：
  > 本书是一部介绍中国鸟类分类系统以及种和种下分类与分布的专著，在编写中参考了鸟类分类学研究的昀新进展。全书共收录中国鸟类1507种（2571种及亚种），隶属于26目115科506属。书中给出了每个种的中文名和英文名，以及种和亚种的拉丁名、分布区（包括动物地理亚区和省级行政区）和国家重点保护野生动物级别。
- **出版社页面**：https://www.ecsponline.com/goods.php?id=221504
- **豆瓣书目页**：https://book.douban.com/subject/36378740/

### 4.2 版权性质

- **书籍是受著作权保护的文字/科学作品**：中国出版业通行规则下，图书版权页通常载明「版权所有，侵权必究」，作者/出版社享有复制、发行、信息网络传播等权利；出版社页面底部也载明「中国科技出版传媒股份有限公司 版权所有」。
- **未直接抓取版权页扫描**（[未实测]）：出版社样张试读链接返回「文件不存在」，因此本报告未逐字核对版权页原文；但 ISBN、版次、出版社页面和图书属性已验证。书籍受著作权保护、整表复制需许可，属于 [推断] 的通行规则结论。
- 本书包含 1507 种鸟类的分类、分布区（含动物地理亚区和省级行政区）、居留型/保护级别等信息；其对物种的选择、编排、体例、地名/分布表述等构成汇编/表达性内容。即使单项事实（如某物种分布于某省）不受著作权保护，**整表或实质性部分**的复制、改编、再分发风险很高。

### 4.3 逐层结论

| 层级 | 结论 | 说明 |
|---|---|---|
| L1 引用 | **可行** | 按学术规范引用：郑光美主编，2023，《中国鸟类分类与分布名录》第四版，科学出版社，ISBN 9787030754165。 |
| L2 UI 显示 | **有限可行** | 仅建议人工整理少量事实性引用（如某物种的居留型、某省分布），并注明「据郑光美（2023）」；不要批量复制表格或把整书数据结构化后展示。 |
| L3 随包分发 | **不可行** | 不能把 PDF、整表或大部内容随安装包/开源仓库分发；需科学出版社/著作权人许可。 |
| L4 修改转换后分发 | **不可行** | 生成「全物种×居留型/省级分布」映射表并随包分发，属于对汇编/图书的实质性提取与再分发，需另行取得许可。 |

**关于居留型/省级分布数据的建议（[建议]）**：

- 若 BirdTrace 只需要极少量物种的居留型或省级分布，可由编辑/研究人员依据正版图书**人工整理少量事实**，逐条标注出处和页码；不要用 OCR/爬取方式整表导入。
- 若需要覆盖全部鸟种或大量物种，应按商业/非商业使用范围联系科学出版社或作者团队，取得书面许可或数据授权；不要以「事实不受著作权保护」为由整体复制。
- 注意区分「事实性引用」和「汇编性复制」：少量事实 + 独立表述风险低；大量事实按原书体例和选择编排复制，风险高。

---

## 5. 给 BirdTrace 的实施建议

| 标签类型 | 推荐来源 | 推荐做法 | 注意点 |
|---|---|---|---|
| 国家一级/二级保护 | 来源 1（2021 年第 3 号公告） | 静态表随包分发；UI 显示「国家一级/二级」 | 保留公告文号、版本；注意「仅限野外种群」等限定语。 |
| 中国红色名录等级（CR/EN/VU…） | 来源 3b（2020 官方公告附件） | 静态表随包分发；UI 显示「中国红色名录 EN（2020）」 | 非商业风险低；商业性原版原式转载注意 MEE 网站声明。 |
| IUCN 等级（VU/EN…） | 来源 2（IUCN 2026-2） | 仅单物种 UI 展示；注明版本；不要打包全物种映射表 | L2 明确可行；L3/L4 保守需书面许可；API 商业使用受限。 |
| 居留型/省级分布 | 来源 4（2023 图书） | 仅少量人工整理事实并注明出处；全量需授权 | 不要整表提取；不要 OCR 后分发。 |
| 2016 红色名录 | 来源 3a（期刊论文） | 仅 L1 引用；历史版本说明 | 不接受整表提取/随包分发。 |

**署名模板（[建议]）**：

- 国家保护级别：`来源：国家林业和草原局、农业农村部公告 2021 年第 3 号《国家重点保护野生动物名录》。`
- 中国红色名录：`来源：生态环境部、中国科学院公告 2023 年第 15 号《中国生物多样性红色名录—脊椎动物卷（2020）》。`
- IUCN：`IUCN 2026. The IUCN Red List of Threatened Species. Version 2026-2. https://www.iucnredlist.org`
- 图书：`郑光美主编，2023，《中国鸟类分类与分布名录》第四版，科学出版社，ISBN 9787030754165。`

---

## 6. 证据索引与 URL

| 来源 | 关键证据 | URL | 核实状态 |
|---|---|---|---|
| 著作权法 | 第五条全文（2020 年第三次修正） | https://www.gov.cn/guoqing/2021-10/29/content_5647633.htm ；http://www.npc.gov.cn/npc/c2/c30834/202011/t20201119_308796.html | 已验证 |
| 2021 年第 3 号公告 | 公告原文、发布机关、附件链接 | https://www.forestry.gov.cn/main/5461/20210205/122418860831352.html | 已验证 |
| 2021 年名录附件 | 38 页官方 PDF（扫描件） | https://www.forestry.gov.cn/html/main/main_5461/20210205122418860831352/file/20210205151950336764982.pdf | 已验证可下载；内文未 OCR |
| IUCN Terms | 第 1、3、4、15 条原文；版本 3.1 / 页面 2026-2 | https://www.iucnredlist.org/terms/terms-of-use | 已验证 |
| IUCN API | API 受 Terms 约束、缓存需许可、商业禁止、移动应用可能受限 | https://api.iucnredlist.org/ | 已验证 |
| 2016 总论论文 | 500–551 页、数据论文说明、2015 公告说明 | https://www.biodiversity-science.net/CN/10.17520/biods.2016076 | 已验证 |
| 2016 鸟类论文 | 568–577 页、DOI、PDF | https://www.biodiversity-science.net/CN/Y2016/V24/I5/568 ；https://www.biodiversity-science.net/fileup/PDF/w2015-294.pdf | 已验证 |
| 期刊版权协议 | 第 6 条版权转让、第 9 条作者保留权利；无 CC 声明 | https://www.biodiversity-science.net/CN/column/column51.shtml ；https://www.biodiversity-science.net/EN/column/column51.shtml | 已验证 |
| 期刊介绍 | 全文上网免费下载（非许可声明） | https://www.biodiversity-science.net/CN/column/column46.shtml | 已验证 |
| 2023 年第 15 号公告 | 公告原文、文号、日期、附件 | https://www.mee.gov.cn/xxgk2018/xxgk/xxgk01/202305/t20230522_1030745.html | 已验证 |
| 2020 脊椎动物卷 | 265 页 PDF；鸟类表 pp.39–115 | https://www.mee.gov.cn/xxgk2018/xxgk/xxgk01/202305/W020230522536559098623.pdf | 已验证 |
| 生态环境部网站声明 | 商业性原版原式转载限制、版权归网站 | https://www.mee.gov.cn/home/wzsm/ | 已验证 |
| 2015 年第 32 号公告 | 2015 官方公告（2016 论文提及） | https://www.mee.gov.cn/xxgk2018/xxgk/xzgfxwj/202301/t20230117_1013371.html | 已验证 |
| 图书出版社页 | 书名、作者、ISBN、出版时间、内容简介 | https://www.ecsponline.com/goods.php?id=221504 | 已验证 |
| 图书豆瓣页 | 第四版、出版时间、定价、简介 | https://book.douban.com/subject/36378740/ | 已验证（辅助） |

**工作底稿（`D:\tmp2\research_rarity_aesthetics\_tmpD\`）**：包括 `iucn_terms.txt`、`iucn_api.txt`、`bs_copyright_cn.html.txt`、`bs_copyright_en.html.txt`、`nfga_2021_3.html`、`nfga_list_2021.pdf`、`mee_2023_15.html`、`mee_vertebrates_2020.pdf`、`bs_2016_birds_pdf.txt`、`bs_2016_vertebrates_pdf.txt`、`ecsp_book.txt` 等。

---

## 7. 未实测与限制

- [未实测] 未向国家林草局、生态环境部、中国科学院、《生物多样性》编辑部、科学出版社或 IUCN 发出许可/确认请求；所有「可行/不可行」均为基于公开条款和文本的分析。
- [未实测] IUCN Waiver 的审批标准、周期、费用（如有）未测试；商业场景通过 IBAT 的授权条件未核实。
- [未实测] 2021 年名录 PDF 为扫描件，未逐页 OCR 核对全部鸟类条目；实际入库时需人工/OCR 校对。
- [未实测] 2023 图书版权页扫描未直接取得；版权页原文仅按出版通行规则推断。
- [推断] 官方文件属性、Categories 豁免边界、图书汇编保护范围等法律定性均可能需要专业律师结合具体使用场景复核；本报告不构成法律意见。
- **时效提醒**：IUCN 条款可能更新（页面显示 2026-2 数据版本、Terms 3.1 June 2024）；中国红色名录/保护名录也可能更新。上线前应复核最新条款与最新版本。
