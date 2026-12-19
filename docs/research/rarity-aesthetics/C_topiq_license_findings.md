# C — TOPIQ 美学模型许可与 BirdTrace AGPL-3.0 分发冲突核实

- 调查日期：2026-12-19
- 调查性质：只读核实；未修改 `D:\tmp2\birdtrace-win`、`D:\tmp2\_rc1_fix` 及任何 worktree；未执行任何 git 写操作。
- 网络临时文件目录：`D:\tmp2\research_rarity_aesthetics\_tmpC\`
- **本报告不是法律意见**；下文逐条标注【已验证】/【未实测】/【推断】/【建议】。

## 0. 基线信息与一页结论

### 0.1 仓库基线【已验证】

| 项目 | 值 |
|---|---|
| 主仓库 | `D:\tmp2\birdtrace-win`，分支 `b1-review`，HEAD `d87dee395f4b1242fbf06182945cb086f1d35247`（2026-12-17 17:20:15 +0800） |
| worktree | `D:\tmp2\_rc1_fix`，分支 `fix/rc1-feedback`，HEAD `874d9ca857900d7cc6822f8b343bc708809f4730`（2026-12-19 13:45:11 +0800） |
| RC1 tag | `v1.0.0-rc.1` → `13c2b0901ebda217202fb6d963d55e0f599f8fcd`（2026-12-18 09:46:22 +0800，`docs(release): finalize BirdTrace 1.0 public release documentation`） |
| 关键文件与 RC1 tag 是否一致 | `git -C D:\tmp2\_rc1_fix diff --stat v1.0.0-rc.1 -- NOTICE.md app/ai/aesthetic.py packaging/make_release.py requirements.txt packaging/runtime_resources.json` 输出为空 → 这些文件在 worktree 与 RC1 tag 完全一致【已验证】 |
| 公开仓库 | `https://github.com/passant2000/birdtrace-win` |

### 0.2 五问速览【已验证（调查结论）；许可分级为分析结论】

1. **模型在哪、怎么分发**：源码仓库**不跟踪**任何 `.onnx/.pt/.pth` 模型（`.gitignore` 明确排除）；但打包脚本白名单把 `AestheticTOPIQ_fp16.onnx`（140,472,297 字节）复制进发布包，公开 RC1 Release 的唯一 zip 资产内确实包含该文件（本地对应 zip 的 SHA-256 与 Release 公布值完全一致）。
2. **代码依赖链路**：运行时只用 `onnxruntime` 加载 `.onnx`；应用与 `requirements.txt` 均无 `pyiqa`/`torch`/`onnxconverter_common`。仅源码仓库内的开发期一次性工具 `tools/export_aesthetic_onnx.py` 使用 `torch`/`pyiqa` 做 PyTorch→ONNX(fp16) 转换，该工具不在发布包内；包内无任何 `.py`/`pyiqa`/`torch` 文件。
3. **仓库现有第三方声明**：`NOTICE.md`、`关于`页、`licenses/`、`packaging/license_exceptions.json`、发布说明中**完全没有** TOPIQ / IQA-PyTorch / 美学模型的署名或 CC BY-NC-SA 许可声明（唯一出现的 "CC BY-NC-SA 4.0" 是《中国观鸟年报》条目，与美学模型无关）。
4. **上游许可原文**：IQA-PyTorch 代码 = **PolyForm Noncommercial 1.0.0**（版权人 Chaofeng Chen，README 另声明 NTU S-Lab License 适用于 applicable components）；HF 权重仓库 = **CC BY-NC-SA 4.0**（API 元数据 + README frontmatter）；本地 `.pth` 的 SHA-256 与 HF 上 `cfanet_iaa_ava_res50-3cd62bb3.pth` 的 LFS oid 完全一致；本地 `.onnx` 由该 `.pth` 机械转换而来。
5. **冲突分析与分级**：见 §5。总体分级：**违规（可整改；高置信）**——公开分发包内含 CC BY-NC-SA 4.0 权重但未履行其 §3(a) 署名/许可声明义务；BirdTrace 自身非商业分发本身**不违反** NC；PyTorch→ONNX 机械转换**不触发** ShareAlike；整包只宣称 AGPL 而未对模型许可做切割，构成**存疑/冲突点**，并可能误导下游以为模型可商用。最小整改 = 随包补齐权重署名、许可全文/URI、修改说明并明确 AGPL 不覆盖模型（详见 §5.6 选项 A）。

---

## 1. 问题 1：模型文件在哪、怎么分发

### 1.1 源码仓库不跟踪 topiq 模型文件【已验证】

执行的只读命令与输出（`D:\tmp2\birdtrace-win`，分支 `b1-review`；`D:\tmp2\_rc1_fix` 结果相同）：

- `git ls-files | grep -Ei '(onnx|\.pt$|\.pth$|\.bin$|\.safetensors$|topiq|model)'`
  - 主仓库只返回：`tools/dml_fix_model.py`、`tools/export_aesthetic_onnx.py`、`tools/ios_model_eval.py`（均为脚本，不是模型文件）。
  - worktree 还返回 `docs/impl_41/...` 中的 png/txt 证据文件，同样无模型文件。
- `git ls-tree -r -l HEAD | grep -Ei '\.(onnx|pt|pth|bin|safetensors)$'` → 无输出（当前树中没有模型文件）。
- `git log --all --oneline -- '*.onnx' '*.pth'` → 无输出（本克隆全部历史中未跟踪过 `.onnx`/`.pth`）。
- `.gitignore`：
  - 主仓库 `D:\tmp2\birdtrace-win\.gitignore:33-39`；
  - worktree `D:\tmp2\_rc1_fix\.gitignore:35-41`；
  - 两者均有 `assets/*` 与 `*.onnx`、`*.pth`、`*.safetensors`（"大二进制一律防误提交"）。

本地**未跟踪**工作区中的模型文件（两处 worktree 的 `assets/models/` 内容、大小、mtime 相同）：

| 本地路径（worktree） | 大小（字节） | 说明 |
|---|---:|---|
| `D:\tmp2\_rc1_fix\assets\models\AestheticTOPIQ_fp16.onnx` | 140,472,297 | 本次调查对象；SHA-256 `305b6c8be5efb22916bfb31e7e315c19edd9cd21affeb30d8945a3d23866adb1`（与主仓库同名文件哈希一致） |
| `...\BirdTraceBirdDetector_YOLO11lSeg.onnx` | 111,156,308 | 检测（l-seg） |
| `...\BirdTraceBirdDetector_FP32.onnx` | 10,564,959 | 检测（CPU 回退） |
| `...\BirdTraceBirdDetector_YOLO11m.onnx` | 80,622,620 | 旧回退件；`make_release.py` 白名单不打包 |
| `...\BirdTraceRecognitionModel.onnx` | 224,887,731 | 鸟种识别（FastViT-MA36） |
| `...\cub200_keypoint.onnx` + `.onnx.data` | 267,739 + 98,654,976 | 关键点（SuperPicky 作者模型） |

原始权重来源文件（主仓库本地实验目录，未跟踪）：

- `D:\tmp2\birdtrace-win\data\model_experiments\cfanet_iaa_ava_res50-3cd62bb3.pth`：293,931,049 字节，SHA-256 `3cd62bb33f9933ed7c6e3d5e79129e81c898eba78b7a2af516a0b0b974616975`【已验证】。
- 同目录还有 `aesthetic_topiq_fp32.onnx`（279,796,260 B + `.data` 278,645,248 B）与 `aesthetic_export_report.json`【已验证】。

### 1.2 打包脚本确认会包含 TOPIQ 模型【已验证】

- `D:\tmp2\_rc1_fix\packaging\make_release.py:320-336`：创建 `DIST/assets/models` 后按**白名单**逐个 `shutil.copy2`，第 329 行为 `"AestheticTOPIQ_fp16.onnx"`；第 334-336 行复制并打印 `copy AestheticTOPIQ_fp16.onnx`。
- `D:\tmp2\_rc1_fix\packaging\runtime_resources.json:4-10`：第 8 行
  `{"path": "assets/models/AestheticTOPIQ_fp16.onnx", "min_real_bytes": 50000000, "required": true}`。
- `D:\tmp2\_rc1_fix\tools\verify_b6_pkg_001.py:105-106, 209-217`：断言运行时资源清单覆盖全部 6 个模型文件（含 `assets/models/AestheticTOPIQ_fp16.onnx`）。
- `D:\tmp2\_rc1_fix\app\main.py:74-85`：美学/眼点模型在应用内被列为 `OPTIONAL_MODEL_FILES`（缺文件仅降级提示），但打包清单里它是 `required: true` 且随包携带。
- 构建证据：`D:\tmp2\_rc1_fix\docs\final_1_0_evidence\raw\build_public.log:155-160` 记录 `copy BirdTraceBirdDetector_YOLO11lSeg.onnx`、`copy BirdTraceBirdDetector_FP32.onnx`、`copy BirdTraceRecognitionModel.onnx`、`copy AestheticTOPIQ_fp16.onnx`、`copy cub200_keypoint.onnx`、`copy cub200_keypoint.onnx.data`。
- 包内容证据：`D:\tmp2\_rc1_fix\docs\final_1_0_evidence\raw\verify_b6_zip_e2e_release_zip.json:35-40` 的 `checked_keys` 含 `assets/models/AestheticTOPIQ_fp16.onnx`。
- 附注：`tools/assert_pkg_100.py:36-41` 的显式文件检查列表没有列出 `AestheticTOPIQ_fp16.onnx`（只列 `cub200_keypoint`、YOLO l-seg、`BirdTraceRecognitionModel` 等），但它会走运行时资源清单，且该脚本**不做模型许可检查**（见 §3）。

### 1.3 公开 GitHub Release 资产核实【已验证】

**GitHub API 尝试（未成功）**：按任务要求调用
`curl -sS --max-time 60 -x http://127.0.0.1:7897 -H 'Accept: application/vnd.github+json' 'https://api.github.com/repos/passant2000/birdtrace-win/releases?per_page=100'`
→ 返回 **HTTP 403**，`{"message":"API rate limit exceeded for 212.135.214.5..."}`（原始响应保存在 `_tmpC\releases.json`）。【未实测：API JSON 未取得】

**改用 GitHub Releases HTML 与 expanded_assets 端点核实**（代理同前，文件保存在 `_tmpC\releases.html`、`_tmpC\expanded_rc1.html`、`_tmpC\tag_rc1.html`）：

- Releases 页面（含第 2 页 `_tmpC\releases_p2.html` 无任何 release 锚点）**只有一个公开 Release**：
  - Tag：`v1.0.0-rc.1`；标题：`BirdTrace 1.0.0 RC1`；Release id：`487284442`（页面数据 `"id":"487284442","anchorId":"release-v1.0.0-rc.1"`）；Pre-release；发布时间 2026-12-18T01:58:41Z。
  - **没有更早的公开 Release**（第 1 页仅此 1 条，第 2 页为空）。本地仓库虽有旧 tag（`v0.7.0-final`、`v0.8.1`、`v0.8.5`、`v0.8.6`、`v1.0.0-test12`、`v1.0.0-test13`），但它们在 GitHub Releases 页面没有公开记录。
- RC1 的资产（`expanded_rc1.html` 解析）：
  - `BirdTrace-1.0.0-rc2-public-portable-win64.zip`，725 MB，SHA-256 `294aa1d9474002820cd7c5a108e8fe952de569d932e1c9f1181d1453aa9fe525`
  - `Source code (zip)`
  - `Source code (tar.gz)`
- Release 正文（`tag_rc1.html`）写明：
  - "附件：`BirdTrace-1.0.0-rc2-public-portable-win64.zip`；大小：759,895,501 字节；SHA-256：`294aa1d9474002820cd7c5a108e8fe952de569d932e1c9f1181d1453aa9fe525`；标签：`v1.0.0-rc.1`..."
  - "**许可与反馈** 本项目源码以 **AGPL-3.0** 许可发布；第三方数据、模型与组件的来源/许可说明见包根 `NOTICE.md` 与包内 `licenses/`。"
  - 并说明该附件是既有 RC2 构建产物原样上传，文件名中的 rc2 是历史名称。

**本地同 SHA zip 的包内容核实**：

- 本地文件 `D:\tmp2\_impl_41\releases\BirdTrace-1.0.0-rc2-public-portable-win64.zip`：
  - 大小 759,895,501 字节；实测 SHA-256 = `294aa1d9474002820cd7c5a108e8fe952de569d932e1c9f1181d1453aa9fe525`，**与 GitHub Release 公布值逐字一致** → 可确认公开资产内容与该本地 zip 相同【已验证】。
  - `zipfile` 列表：297 个条目，根目录 `BirdTrace-1.0.0-rc2-public/`；模型条目：
    | zip 内路径 | 大小（字节） |
    |---|---:|
    | `BirdTrace-1.0.0-rc2-public/assets/models/AestheticTOPIQ_fp16.onnx` | 140,472,297 |
    | `.../BirdTraceBirdDetector_FP32.onnx` | 10,564,959 |
    | `.../BirdTraceBirdDetector_YOLO11lSeg.onnx` | 111,156,308 |
    | `.../BirdTraceRecognitionModel.onnx` | 224,887,731 |
    | `.../cub200_keypoint.onnx` | 267,739 |
    | `.../cub200_keypoint.onnx.data` | 98,654,976 |
  - 包根文件：`LICENSE.txt`（34,523 B，AGPL-3.0 全文）、`NOTICE.md`（17,735 B）、`使用说明.txt`、`更新记录.txt`、`鸟迹BirdTrace.exe`；另有 `licenses/`（GPL-3.0/LGPL-3.0 + pip 依赖许可 + `_components.json` + `README.txt`）。
  - 包内**无** `.py` 文件、无 `export_aesthetic_onnx`、无 `pyiqa`/`torch` 条目（检查确认）【已验证】。
  - 包内 `NOTICE.md`：17,735 字节，SHA-256 `05cc4b3f88bffa86f8f311ae2e509b848eb2e9f6157e90c56f83772467ff1de2`，与 `D:\tmp2\_rc1_fix\NOTICE.md` 逐字节一致；内容中 `TOPIQ` 出现 0 次、`IQA` 出现 0 次【已验证】。
  - 包内 `licenses/_components.json`：只列 10 个 pip 组件（PySide6、onnxruntime-directml、numpy、pillow、pillow-heif、pypinyin、babel、rawpy、blake3、PyInstaller）及 2 个例外（`amap:keyless-tiles`、`assets/map/china_provinces.json`），**无任何模型组件**；`licenses/` 下没有 CC BY-NC-SA 文本【已验证】。

**历史本地包旁证**（非公开 GitHub Release）：`D:\tmp2\birdtrace-win\releases\BirdTrace-1.0.0-test12-portable-win64.zip`、`...test13-portable-win64.zip` 与 `releases\public\` 下同名副本均含 `assets/models/AestheticTOPIQ_fp16.onnx`（140,472,297 字节）【已验证】。说明该模型至少从 test12 起就随本地构建包分发。

### 1.4 公开分发包里的识别模型/美学模型各是什么【已验证/推断】

| 模型文件 | 大小（字节） | 是什么 | 来源/说明 |
|---|---:|---|---|
| `AestheticTOPIQ_fp16.onnx` | 140,472,297 | **美学模型**：TOPIQ IAA（`topiq_iaa_res50` / `cfanet_iaa_ava_res50`，CFANet Res50 骨干，AVA 10 档美学分数） | `app/ai/aesthetic.py:2-8` 注释：cfanet_iaa_ava_res50 → ONNX fp16，模型出自 IQA-PyTorch，权重仅个人非商业使用；`tools/export_aesthetic_onnx.py:9-13, 29-31`；ONNX 实测：producer `pytorch 2.14.1+cpu`，opset 18，691 nodes / 320 initializers，输入 `input [0,3,384,384]`，输出 `mos`，`metadata_props=[]`、`doc_string=""`（未内嵌任何署名/许可元数据，**推断**为 PyTorch 导出结果） |
| `BirdTraceRecognitionModel.onnx` | 224,887,731 | **鸟种识别模型**：FastViT-MA36，10480 类 | `assets/data/model_manifest.properties`（`model_id=birdtrace-fastvit-ma36`、`model_version=BirdTraceFastViTMA36_E11_FP32`、`output_shape=1,10480`）；`tools/extract_assets.py:130-146` 从 Android 版 APK 提取；`NOTICE.md:27-34` 称经 BirdTrace（Android，WarDen）作者同意公开再分发 |
| `BirdTraceBirdDetector_YOLO11lSeg.onnx` / `..._FP32.onnx` | 111,156,308 / 10,564,959 | 鸟体检测（YOLO11 l-seg / FP32 CPU 回退） | `app/ai/detector.py:2, 18-19`；`app/ai/detector_seg.py:4, 22-26`；`NOTICE.md:27-34` 归入 BirdTrace Android 作者同意的模型/数据 |
| `cub200_keypoint.onnx` + `.data` | 267,739 + 98,654,976 | 眼点/关键点模型 | `app/ai/keypoints.py:2-4, 19`（SuperPicky 作者 cub200 模型 ONNX 移植）；`NOTICE.md:15-25` 称来自 SuperPicky 作者 |

**文档不一致（供参考，非本调查主问题）**：`README.md:184-187` 把 `assets/models/**`（含"美学"）统一描述为通过 `tools/extract_assets.py <birdtrace.apk>` 从 Android APK 提取；但 `tools/extract_assets.py:130-146` 只提取 `BirdTraceRecognitionModel.onnx` 与 `BirdTraceBirdDetector_FP32.onnx`，**不提取**美学/关键点模型；美学模型实际来自 `tools/export_aesthetic_onnx.py` + HF 权重【已验证】。

---

## 2. 问题 2：代码依赖链路（PyTorch → ONNX、pyiqa、onnxruntime）

### 2.1 有 PyTorch→ONNX 转换脚本，且在源码仓库中【已验证】

- 文件：`D:\tmp2\_rc1_fix\tools\export_aesthetic_onnx.py`（主仓库 `D:\tmp2\birdtrace-win\tools\export_aesthetic_onnx.py` 同样存在，git 跟踪）。
- 关键行：
  - `:2-7` 文档字符串："TOPIQ美学模型导出ONNX fp16 + 等价验证(一次性工具, 临时环境运行)。运行: data/py312x/python.exe tools/export_aesthetic_onnx.py；前置: data/model_experiments/cfanet_iaa_ava_res50-3cd62bb3.pth（hf-mirror下载, 与pyiqa官方发布字节一致）；产出: assets/models/AestheticTOPIQ_fp16.onnx"。
  - `:29-31` 输入 `.pth`、中间 fp32 ONNX、最终 fp16 ONNX 路径。
  - `:34-43` `place_weight_in_cache()`：把 `.pth` 复制到 `torch.hub` 的 `pyiqa` 缓存目录，避免 pyiqa 重新下载。
  - `:48` `import torch`；`:51` `metric = pyiqa_create()`；`:52` `net = metric.net.eval()`。
  - `:59-63` `torch.onnx.export(net, dummy, str(OUT_FP32), input_names=["input"], output_names=["mos"], opset_version=17, do_constant_folding=True, dynamic_axes=...)`。
  - `:70-74` `from onnxconverter_common import float16`，`float16.convert_float_to_float16(...)` 后保存 fp16 ONNX。
  - `:77-123` 用 `onnxruntime` + `pyiqa` 完整管线做等价验证；`:126-128` `import pyiqa; pyiqa.create_metric("topiq_iaa_res50", device="cpu")`。
- **运行期不在发布包内**：RC2/RC1 zip 中无 `.py` 文件、无 `export_aesthetic_onnx` 条目（已检查）【已验证】。
- 未解释的小差异：ONNX 实测 opset 为 18，而当前脚本写 `opset_version=17`（`export_aesthetic_onnx.py:62`）。可能是导出时使用的脚本/环境版本与当前仓库文字不同；**未核实**，不影响许可结论【未实测/推断】。

### 2.2 运行时仅用 onnxruntime 加载 .onnx，不 import pyiqa/torch【已验证】

- `D:\tmp2\_rc1_fix\app\ai\aesthetic.py`：
  - `:2-8` 注释说明模型来源、输入 384×384、0~1、图内含 ImageNet 归一化、输出 MOS；
  - `:14` `MODEL_FILENAME = "AestheticTOPIQ_fp16.onnx"`；
  - `:23-32` `__init__` 内 `import numpy as np`、`import onnxruntime as ort`，`ort.InferenceSession(str(model_path), so, providers=["CPUExecutionProvider"])`；
  - `:39-51` 仅 `from PIL import Image, ImageOps` 做解码/resize；`score_chw` 仅 `self.sess.run(...)`；
  - 整个文件无 `torch`、`pyiqa`、`timm` 等导入。
- `D:\tmp2\_rc1_fix\app\core\aesthetic_worker.py:1-40`：后台线程调用 `AestheticScorer`，无 pyiqa。
- 全仓库 `git grep -n -E '^\s*(import|from)\s+(torch|pyiqa|onnxconverter|onnx)\b' -- '*.py'` 结果：
  - `tools/export_aesthetic_onnx.py:37,48,65,127`（`torch.hub`、`torch`、`onnx`、`pyiqa`）；
  - `tools/dml_fix_model.py:23,38,39,74`（仅 `onnx`）；
  - `tools/fix_ios_classifier.py:10`（仅 `onnx`）；
  - **应用运行时代码无任何 torch/pyiqa/onnxconverter 导入**。
- `git grep -n -i -E 'topiq|IQA-PyTorch|pyiqa|CFANet|Chaofeng|S-Lab|PolyForm'`（排除 `.md`）只命中 `app/ai/aesthetic.py` 的注释字符串、`packaging/make_release.py` 的 `AestheticTOPIQ_fp16.onnx` 文件名、`tools/export_aesthetic_onnx.py`、`tools/make_intro_poster_060.py`（宣传文案）；没有发现复制的 pyiqa/IQA-PyTorch 源码。

### 2.3 requirements / 打包清单不含 pyiqa、torch【已验证】

- `D:\tmp2\_rc1_fix\requirements.txt:1-9`：`PySide6>=6.6`、`onnxruntime-directml>=1.17`、`numpy`、`pillow`、`pillow-heif`、`pypinyin`、`babel`、`rawpy>=0.27`、`blake3>=1.0`。**无 pyiqa、无 torch、无 torchvision、无 onnxconverter-common**。
- `D:\tmp2\_rc1_fix\packaging\birdtrace.spec:18-20`：`hiddenimports = collect_submodules("pypinyin")`、`+= ["rawpy"]`、`+= ["PySide6.QtMultimedia", ...]`；无 torch/pyiqa/onnx。
- `D:\tmp2\_rc1_fix\packaging\make_release.py:95-111`：依赖许可收集仅来自 `requirements.txt` + `PyInstaller`；`collect_dependency_licenses`（`:114-204`）不涉及模型。
- 构包日志 `docs/final_1_0_evidence/raw/build_public.log:92` 仅有 `hook-onnxruntime.py` 钩子记录（未出现 torch/pyiqa 钩子）。
- RC2 zip 内容检查：`pyiqa`/`torch` 条目 0 个、`.py` 条目 0 个【已验证】。

### 2.4 结论【已验证事实 + 推断】

- **运行时**（发布包内）：只依赖 `onnxruntime-directml` + `numpy` + `Pillow` 加载 ONNX；不 import pyiqa，也不分发 IQA-PyTorch 的 Python 代码。
- **导出期**（开发机）：`tools/export_aesthetic_onnx.py` 导入 `torch`、`pyiqa`、`onnxconverter_common`，用 `pyiqa.create_metric("topiq_iaa_res50")` 的网络导出 ONNX；该脚本本身是 BirdTrace 自有代码（AGPL 仓库内），不是 pyiqa 源码的复制。
- **推断**：ONNX 文件是把 pyiqa 的 `topiq_arch.py`（`https://raw.githubusercontent.com/chaofengc/IQA-PyTorch/main/pyiqa/archs/topiq_arch.py`，文件头署名 Chaofeng Chen 等，TIP 2024）定义的网络结构与 HF 权重经 `torch.onnx.export` 序列化而来，因此 ONNX 的图结构可被视为源自 pyiqa 代码的"新作品/输出"，但它不含 pyiqa 源代码文本。这一点对 PolyForm 的 Notices 义务是否触发有影响（见 §5.5，存疑项）。

---

## 3. 问题 3：仓库是否已有第三方许可声明（尤其 TOPIQ）

### 3.1 仓库中的许可/声明文件清单【已验证】

`git -C D:\tmp2\_rc1_fix ls-files | grep -i -E '(^|/)(notice|third|licen[cs]e|copying|authors)'` 只返回：

- `LICENSE`（AGPL-3.0 全文，34,523 字节）
- `NOTICE.md`（worktree 17,735 字节；主仓库 b1-review 为 15,848 字节）
- `packaging/license_exceptions.json`
- `packaging/licenses/GPL-3.0.txt`
- `packaging/licenses/LGPL-3.0.txt`

没有 `THIRD_PARTY*`、`LICENSES/`（只有供打包用的 `packaging/licenses/`）、也没有独立模型许可文件。

### 3.2 NOTICE.md 完全没有 TOPIQ / IQA-PyTorch / 美学模型条目【已验证】

- `D:\tmp2\_rc1_fix\NOTICE.md`（与 RC1 zip 内 `NOTICE.md` 逐字节相同）：
  - 全文检索：`TOPIQ` 0 次、`IQA` 0 次、`pyiqa` 0 次、`美学` 0 次；`git show v1.0.0-rc.1:NOTICE.md | grep -c -i -E 'topiq|IQA-PyTorch|pyiqa'` = 0。
  - 唯一出现的 `CC BY-NC-SA 4.0` 在 `NOTICE.md:71-80`，是《中国观鸟年报》中文名条目（"用户贡献数据以 CC BY-NC-SA 4.0 授权"），**与美学模型无关**，反而可能掩盖/混淆真正的模型许可缺失。
  - `NOTICE.md:3-7`："本项目（鸟迹 BirdTrace for Windows）的**源码**以 **AGPL-3.0**...许可。软件免费、开源、非商业；本文件各条目均核对过官方条款（2026-12-13），未能核实的已如实标注..."
  - `NOTICE.md:9-11`："软件是便携版整体分发的：第三方**代码库**随包分发（下表标"随包分发"）；**模型与数据**在发布包里外置于 `assets/`（本源码仓库不含...）..."
  - `NOTICE.md:231-237` 甚至把 `assets/models/**` 放在"## 未随包分发的内容"标题下，后半句又说"由构建者自备（见 README「从源码构建」），发布包外置于 `assets/`"——与打包脚本和 zip 实际内容（模型随包在 `assets/models`）不一致，术语混乱。
  - 条目中有 SuperPicky、BirdTrace（Android，WarDen）、eBird、S&T、《中国观鸟年报》、IUCN、AviList、高德、DataV、pip 依赖、MapLibre、PyInstaller、示例照片、字体等；**没有任何关于美学模型/TOPIQ/IQA-PyTorch 的条目**。

### 3.3 关于页、README、发布说明也未声明美学模型许可【已验证】

- `D:\tmp2\_rc1_fix\app\ui\about_page.py:367-389`："第三方/致谢"文字只列：
  - 鸟类识别模型 BirdTrace FastViT-MA36（10480类）· 鸟体检测模型 —— BirdTrace（by WarDen）
  - eBird/Clements v2025 · eBird Status & Trends
  - IUCN（含版本/引用）
  - 《中国观鸟年报》
  - MapLibre GL JS · 高德 · PySide6/Qt · ONNX Runtime
  - 灵感与生态伙伴：BirdTrace（Android）· 慧眼观鸟（iOS）· SuperPicky · SuperBirdTools
  - **无任何"美学模型/TOPIQ/IQA-PyTorch/CC BY-NC-SA"字样**；`grep -n -i -E 'Third|第三方|许可|license|模型|model|TOPIQ|IQA|美学' app/ui/about_page.py` 也确认如此。
- `D:\tmp2\_rc1_fix\README.md:223-233`「许可证与致谢」：
  - "本项目以 AGPL-3.0 许可发布..."
  - "识别 / 检测模型与名录数据来自 BirdTrace 安卓版，经其作者同意随本软件公开分发。"（只提识别/检测，未提美学模型）
  - "第三方组件与数据来源（SuperPicky、BirdTrace 模型、eBird...的许可与署名要求逐项列在 NOTICE.md）"
- `D:\tmp2\_rc1_fix\README_EN.md:286-298` 同义；`packaging/使用说明.txt:225-244`、`packaging/使用指南.txt:225-245` 的"来源/许可"段落只提 IUCN/AviList/NOTICE，无 TOPIQ。
- `D:\tmp2\_rc1_fix\packaging\发布说明-1.0.0-rc-公开版.md:181-183`、`:391`：声称"本项目以 AGPL-3.0 许可发布：许可证全文见包内 LICENSE.txt，第三方数据与在线服务的条款说明见包内 NOTICE.md，随包分发的第三方组件许可全文在包内 licenses/"——但对美学模型而言，三处都没有内容。
- GitHub Release 正文（`_tmpC\tag_rc1.html`）也重复同样指引："第三方数据、模型与组件的来源/许可说明见包根 NOTICE.md 与包内 licenses/"——实际缺失美学模型。

### 3.4 源码内部注释不是许可声明【已验证】

- `D:\tmp2\_rc1_fix\app\ai\aesthetic.py:2-4`：
  `"""TOPIQ美学评分器(cfanet_iaa_ava_res50 → ONNX fp16): 整图1~10分。`
  `模型出自IQA-PyTorch(AVA美学数据集训练, 权重仅个人非商业使用),`
  这是仓库中**唯一**与美学模型许可相关的文字，但它：
  1. 没写作者/版权人、没写许可名称（CC BY-NC-SA 4.0 / PolyForm）、没写许可 URI/来源 URL、没写"修改"说明；
  2. 仅存在于 .py 源码注释中（虽会被 PyInstaller 打进 .pyc，但不是面向用户的 NOTICE/license 文件）；
  3. "仅个人非商业使用"的表述比 CC BY-NC-SA 4.0 的 NC 定义更窄（见 §4.2、§5.3）。

### 3.5 许可门禁与例外清单也未覆盖模型【已验证】

- `D:\tmp2\_rc1_fix\packaging\license_exceptions.json:1-20`：只有 `amap:keyless-tiles` 与 `assets/map/china_provinces.json` 两条内部接受风险记录；无 TOPIQ/美学模型条目。
- `packaging/make_release.py:207-248` 的 `enforce_build_license_policy` → `packaging/runtime_manifest.py` 的 `verify_dist_license_components` 只针对 `requirements.txt` 的 pip 组件与 `runtime_resources.json` 的 `licenses`/`services`/`data_exception_resources`；`tools/verify_release_licenses.py:61-63, 122-137, 215` 也围绕 pip 依赖与例外清单；**不会检查模型文件的许可/署名**。
- RC2 zip 的 `licenses/_components.json`（已解析）：只有 10 个 pip 组件 + 2 个例外；无模型。
- `D:\tmp2\_rc1_fix\packaging\make_release.py:375-393`：`licenses/README.txt` 写"其余组件的许可文本按 <组件名-版本>/ 子目录存放...完整清单与各数据来源的条款说明见包根 NOTICE.md；本软件以 AGPL-3.0 许可发布"——没有模型许可文本/说明。

---

## 4. 问题 4：上游许可原文分析

### 4.1 上游事实核验（代码、权重、文件身份）【已验证】

- **IQA-PyTorch LICENSE**（`https://raw.githubusercontent.com/chaofengc/IQA-PyTorch/main/LICENSE`，保存于 `_tmpC\iqa_pytorch_LICENSE`，4,659 B）：
  - 首部：
    ```
    IQA-PyTorch
    Copyright (c) 2022 Chaofeng Chen
    Required Notice: Copyright (c) 2022 Chaofeng Chen

    # PolyForm Noncommercial License 1.0.0
    <https://polyformproject.org/licenses/noncommercial/1.0.0>
    ```
  - 全文为 PolyForm Noncommercial 1.0.0 官方文本（含 Acceptance、Copyright License、Distribution License、Notices、Changes and New Works License、Patent License、Noncommercial Purposes、Personal Uses、Noncommercial Organizations、Fair Use、... Definitions）。
- **IQA-PyTorch README**（`https://raw.githubusercontent.com/chaofengc/IQA-PyTorch/main/README.md`，保存于 `_tmpC\iqa_pytorch_README.md`）：License 节原文：
  `This work is licensed under the [PolyForm Noncommercial License 1.0.0](https://polyformproject.org/licenses/noncommercial/1.0.0/) (see [LICENSE](LICENSE)) and the [NTU S-Lab License](https://github.com/chaofengc/IQA-PyTorch/blob/main/LICENSE-S-Lab) for applicable components.`
- **NTU S-Lab License 1.0**（`https://raw.githubusercontent.com/chaofengc/IQA-PyTorch/main/LICENSE-S-Lab`，保存于 `_tmpC\iqa_LICENSE-S-Lab`）：
  - "Redistribution and use for non-commercial purpose in source and binary forms, with or without modification, are permitted provided that the following conditions are met: 1. Redistributions of source code must retain the above copyright notice... 2. Redistributions in binary form must reproduce the above copyright notice... 3. Neither the name of the copyright holder nor the names of its contributors may be used to endorse or promote products..."; 末段："In the event that redistribution and/or use for commercial purpose in source or binary forms... please contact the contributor(s) of the work."
  - **未核实**：哪些组件属于 README 所称 "applicable components"；TOPIQ/CFANet 是否在 S-Lab 列表内未能从上游列表确认（`_tmpC\pyiqa_archs_topiq_arch.py` 文件头无 S-Lab 声明，仅列论文作者：Chaofeng Chen, Jiadi Mo, Jingwen Hou, Haoning Wu, Liang Liao, Wenxiu Sun, Qiong Yan, Weisi Lin, TIP 2024）【未实测/推断】。
- **HF 权重仓库**（`https://huggingface.co/chaofengc/IQA-PyTorch-Weights`）：
  - API `https://huggingface.co/api/models/chaofengc/IQA-PyTorch-Weights`（保存于 `_tmpC\hf_model_api.json`）：`id=chaofengc/IQA-PyTorch-Weights`，`tags: ["license:cc-by-nc-sa-4.0", "region:us"]`，`cardData: {"license": "cc-by-nc-sa-4.0"}`，`gated: false`。
  - README raw（`_tmpC\hf_weights_README.md`）frontmatter：`license: cc-by-nc-sa-4.0`；正文："This repo contains model weights used in IQA-PyTorch..."；"The weights included in this repository come from two sources: 1. Models trained and validated by our team 2. Official weights collected from original model repositories"；"Please respect the original licenses and cite the appropriate papers when using these weights"。
  - 文件树 API（`https://huggingface.co/api/models/chaofengc/IQA-PyTorch-Weights/tree/main`，保存于 `_tmpC\hf_tree.json`，99 个条目）：
    - `cfanet_iaa_ava_res50-3cd62bb3.pth`，size 293,931,049，LFS oid `3cd62bb33f9933ed7c6e3d5e79129e81c898eba78b7a2af516a0b0b974616975`；
    - 与本地 `D:\tmp2\birdtrace-win\data\model_experiments\cfanet_iaa_ava_res50-3cd62bb3.pth` 的 SHA-256 **完全一致** → 本地导出来源权重就是 HF 仓库中的该文件【已验证】。
- **转换关系**：`app/ai/aesthetic.py:2-8`、`tools/export_aesthetic_onnx.py:5-13,29-31,46-75` 证实 `AestheticTOPIQ_fp16.onnx` 由上述 `.pth` 经 `pyiqa.create_metric("topiq_iaa_res50")` + `torch.onnx.export` + fp16 转换产生；本地 `data/model_experiments/aesthetic_export_report.json` 记录同输入下 `net`（PyTorch）vs `fp32`/`fp16`（ONNX）及 `pyiqa_full` 的对比（如 Upupa_epops: net=6.381393, fp32=6.381392, fp16=6.381487, pyiqa_full=6.137097）【已验证】。

### 4.2 CC BY-NC-SA 4.0 法律文本（英文官方文本）【已验证】

来源：`https://creativecommons.org/licenses/by-nc-sa/4.0/legalcode.en`（下载于 `_tmpC\cc_by_nc_sa_4.0_legalcode.html`，纯文本提取 `_tmpC\cc_by_nc_sa_4.0_legalcode.txt`；Canonical URL: `https://creativecommons.org/licenses/by-nc-sa/4.0/`）。

#### a) NonCommercial 定义（Section 1 – Definitions）原文

> **NonCommercial** means not primarily intended for or directed towards commercial advantage or monetary compensation. For purposes of this Public License, the exchange of the Licensed Material for other material subject to Copyright and Similar Rights by digital file-sharing or similar means is NonCommercial provided there is no payment of monetary compensation in connection with the exchange.

配套授权范围 Section 2(a)(1)-(2)：

> Subject to the terms and conditions of this Public License, the Licensor hereby grants You a worldwide, royalty-free, non-sublicensable, non-exclusive, irrevocable license to exercise the Licensed Rights in the Licensed Material to:
> A. reproduce and Share the Licensed Material, in whole or in part, **for NonCommercial purposes only**; and
> B. produce, reproduce, and Share Adapted Material **for NonCommercial purposes only**.

#### b) 署名义务（Section 3(a) – Attribution）原文

> **Attribution.**
> 1. If You Share the Licensed Material (including in modified form), You must:
>    A. retain the following if it is supplied by the Licensor with the Licensed Material:
>       i. identification of the creator(s) of the Licensed Material and any others designated to receive attribution, in any reasonable manner requested by the Licensor (including by pseudonym if designated);
>       ii. a copyright notice;
>       iii. a notice that refers to this Public License;
>       iv. a notice that refers to the disclaimer of warranties;
>       v. a URI or hyperlink to the Licensed Material to the extent reasonably practicable;
>    B. **indicate if You modified the Licensed Material and retain an indication of any previous modifications**; and
>    C. **indicate the Licensed Material is licensed under this Public License, and include the text of, or the URI or hyperlink to, this Public License.**
> 2. You may satisfy the conditions in Section 3(a)(1) in any reasonable manner based on the medium, means, and context in which You Share the Licensed Material. For example, it may be reasonable to satisfy the conditions by providing a URI or hyperlink to a resource that includes the required information.
> 3. If requested by the Licensor, You must remove any of the information required by Section 3(a)(1)(A) to the extent reasonably practicable.

#### c) ShareAlike 义务范围（Section 3(b) – ShareAlike）原文

> **ShareAlike.**
> 1. In addition to the conditions in Section 3(a), **if You Share Adapted Material You produce**, the following conditions also apply.
>    A. The Adapter's License You apply must be a Creative Commons license with the same License Elements, this version or later, or a BY-NC-SA Compatible License.
>    B. You must include the text of, or the URI or hyperlink to, the Adapter's License You apply. You may satisfy this condition in any reasonable manner based on the medium, means, and context in which You Share Adapted Material.
>    C. You may not offer or impose any additional or different terms or conditions on, or apply any Effective Technological Measures to, Adapted Material that restrict exercise of the rights granted under the Adapter's License You apply.

**Adapted Material 定义（Section 1）**：

> **Adapted Material** means material subject to Copyright and Similar Rights that is derived from or based upon the Licensed Material and in which the Licensed Material is translated, altered, arranged, transformed, or otherwise modified in a manner requiring permission under the Copyright and Similar Rights held by the Licensor. For purposes of this Public License, where the Licensed Material is a musical work, performance, or sound recording, Adapted Material is always produced where the Licensed Material is synched in timed relation with a moving image.

**关键技术修改条款（Section 2(a)(4)）**：

> **Media and formats; technical modifications allowed.** The Licensor authorizes You to exercise the Licensed Rights in all media and formats whether now known or hereafter created, and to make technical modifications necessary to do so. The Licensor waives and/or agrees not to assert any right or authority to forbid You from making technical modifications necessary to exercise the Licensed Rights, including technical modifications necessary to circumvent Effective Technological Measures. **For purposes of this Public License, simply making modifications authorized by this Section 2(a)(4) never produces Adapted Material.**

**对下游不得附加限制（Section 2(a)(5)(C)）**：

> **No downstream restrictions.** You may not offer or impose any additional or different terms or conditions on, or apply any Effective Technological Measures to, the Licensed Material if doing so restricts exercise of the Licensed Rights by any recipient of the Licensed Material.

**终止与补救（Section 6(a)-(b)）**：

> This Public License applies for the term of the Copyright and Similar Rights licensed here. However, **if You fail to comply with this Public License, then Your rights under this Public License terminate automatically.**
> Where Your right to use the Licensed Material has terminated under Section 6(a), it reinstates: a. automatically as of the date the violation is cured, **provided it is cured within 30 days of Your discovery of the violation**; or b. upon express reinstatement by the Licensor.

### 4.3 CC 官方 FAQ 对「格式转换是否构成 Adaptation」的立场【已验证】

来源：`https://creativecommons.org/faq/`（保存于 `_tmpC\cc_faq.html`，纯文本 `_tmpC\cc_faq.txt`）。FAQ 是官方解释性材料、非法律文本；权威条款仍是上述 legal code §2(a)(4)。

- 锚点 `#can-i-take-a-cc-licensed-work-and-use-it-in-a-different-format`：
  > **Can I take a CC-licensed work and use it in a different format?** Yes. When any of the six CC licenses is applied to material, licensees are granted permission to use the material as the license allows, whatever the media or format chosen by the user when it is used or distributed further. This is true even in our NoDerivatives licenses. This is one of a very few default rules established in our licenses, to harmonize what may be different outcomes depending on where CC-licensed material is reused and what jurisdiction's copyright law applies.
- 锚点 `#when-is-my-use-considered-an-adaptation`：
  > ... Generally, a modification rises to the level of an adaptation under copyright law when the modified work is based on the prior work but manifests sufficient new creativity to be copyrightable, such as a translation of a novel from one language to another, or the creation of a screenplay based on a novel. ...
  > **Note that all CC licenses allow the user to exercise the rights permitted under the license in any format or medium. Those changes are not considered adaptations even if applicable law would suggest otherwise.** For example, you may redistribute a book that uses the CC BY-NC-ND license in print form when it was originally distributed online, even if you have had to make formatting changes to do so, as long as you do so in compliance with the other terms of the license.
- 锚点 `#how-do-i-know-if-a-low-resolution-photo-and-a-high-resolution-photo-are-the-same-work`：
  > ... Under U.S. copyright law, for example, **mechanical reproduction of a work into a different format is unlikely to create a separate, new work**. Consequently, digitally enhancing or changing the format of a work *absent some originality*, such as expressive choices made in the enhancement, ... (后文省略)
- 锚点 `#can-i-combine-material-under-different-creative-commons-licenses-in-my-work`：
  > It depends. The first question to ask is whether doing so constitutes an adaptation. **If the combination does not create an adaptation, then you may combine any CC-licensed content so long as you provide attribution and comply with the NonCommercial restriction if it applies.** ...

### 4.4 PolyForm Noncommercial 1.0.0 原文关键条款【已验证】

来源：`https://polyformproject.org/licenses/noncommercial/1.0.0`（保存于 `_tmpC\polyform_nc_1.0.0.html` / `.txt`；页面标注 "Official Plain Text of NonCommercial 1.0.0"）。

**关于 Noncommercial 的定义/操作条款原文**（该 1.0.0 文本**没有**像 CC 那样写 "Noncommercial means ..." 的定义句，而是在 "Noncommercial Purposes" 一节下作如下规定）：

> **Noncommercial Purposes**
> Any noncommercial purpose is a permitted purpose.
>
> **Personal Uses**
> Personal use for research, experiment, and testing for the benefit of public knowledge, personal study, private entertainment, hobby projects, amateur pursuits, or religious observance, without any anticipated commercial application, is use for a permitted purpose.
>
> **Noncommercial Organizations**
> Use by any charitable organization, educational institution, public research organization, public safety or health organization, environmental protection organization, or government institution is use for a permitted purpose regardless of the source of funding or obligations resulting from the funding.

**与分发相关的关键条款**：

> **Distribution License**
> The licensor grants you an additional copyright license to distribute copies of the software. Your license to distribute covers distributing the software with changes and new works permitted by Changes and New Works License.
>
> **Notices**
> You must ensure that anyone who gets a copy of any part of the software from you also gets a copy of these terms or the URL for them above, as well as copies of any plain-text lines beginning with **Required Notice:** that the licensor provided with the software. For example:
> `Required Notice: Copyright Yoyodyne, Inc. (http://example.com)`
>
> **Changes and New Works License**
> The licensor grants you an additional copyright license to make changes and new works based on the software for any permitted purpose.

（IQA-PyTorch 的 LICENSE 首部即提供 `Required Notice: Copyright (c) 2022 Chaofeng Chen`。）

---

## 5. 问题 5：冲突分析（事实与推断分开；不构成法律意见）

### 5.1 已确立的事实基线（全部【已验证】）

1. 公开 RC1 Release 的唯一 zip 资产（SHA-256 `294aa1d9...`）内含 `AestheticTOPIQ_fp16.onnx`（140,472,297 B）。
2. 该 ONNX 的源 `.pth` 与 HF `chaofengc/IQA-PyTorch-Weights` 中 `cfanet_iaa_ava_res50-3cd62bb3.pth` 的 SHA-256 完全一致；HF 仓库元数据与 README frontmatter 声明 **CC BY-NC-SA 4.0**。
3. 本地 ONNX 由该 `.pth` 经 `tools/export_aesthetic_onnx.py` 用 `pyiqa.create_metric("topiq_iaa_res50")` + `torch.onnx.export`（及 fp16 转换）生成；ONNX 内无任何署名/许可元数据。
4. 公开包及其 `NOTICE.md`、`about` 页、`licenses/`、发布说明、README 中**没有**该模型的版权人/作者署名、CC BY-NC-SA 4.0 许可名称/全文/URI、原始来源链接、修改说明；`NOTICE.md` 中仅有两个与之无关的 `CC BY-NC-SA 4.0` 字样（《中国观鸟年报》）。
5. 包根 `LICENSE.txt` 为 AGPL-3.0；包内第三方许可文件只有 GPL-3.0/LGPL-3.0 与 pip 依赖许可；许可门禁只检查 pip 依赖；例外清单只有高德瓦片与省界数据。
6. 运行时只用 `onnxruntime` 加载 ONNX，无 pyiqa/torch 代码或依赖；发布包不含 `tools/export_aesthetic_onnx.py` 或任何 `.py`。
7. BirdTrace 的公开材料声明自己"免费、开源、非商业"；关于页明确"无偿使用：不收费、不订阅、不弹窗升级专业版"（`app/ui/about_page.py:290`）；未发现收费/广告/赞助渠道。

### 5.2 若权重随包分发：AGPL + CC BY-NC-SA 对使用者/再分发者的实际约束

**分组件约束矩阵**（【推断，基于两份许可文本】）：

| 主体/行为 | AGPL-3.0 代码（BirdTrace 程序） | CC BY-NC-SA 4.0 权重（ONNX） |
|---|---|---|
| 个人/非商业使用 | 允许，按 AGPL | 允许（NonCommercial：非主要指向商业利益或金钱报酬） |
| 商业使用（以商业利益/报酬为主要目的） | 允许（AGPL 不限制商业使用） | **不允许**（CC §2(a)(1)-(2) 仅限 NonCommercial；须另行取得上游许可） |
| 免费公开再分发 | 允许；须提供对应源码、保留 AGPL 许可与声明等 | 允许（NC 范围）；须满足 §3(a) 署名/许可声明/修改说明，且不得附加限制（§2(a)(5)(C)） |
| 商业再分发（卖整包） | 允许（须履行 AGPL） | **不允许**用其中的模型（除非取得单独商业授权） |
| 修改程序 | 允许（AGPL，衍生程序同 AGPL 等） | 不涉及/或按 CC 技术修改规则；若产生 Adapted Material 须同许可 |

**要点**：

- 这两份许可**不能合并成单一许可**：AGPL-3.0 允许商业使用且要求 copyleft；CC BY-NC-SA 4.0 禁止主要在商业利益/金钱报酬意义上的使用，并要求 Adapted Material 用相同许可。若把 app + 模型视为"单一结合作品"，两者条款相互冲突、无法同时满足【推断】。
- 但本项目的实际结构是"聚合分发（aggregate/collection）"：模型是独立数据文件，经 onnxruntime 加载，不是与 AGPL 代码链接的衍生程序；发布包把两者放在同一 zip 中。CC FAQ（`#can-i-combine-material-under-different-creative-commons-licenses-in-my-work`）也指出：组合如果不构成 adaptation，可与其他内容组合，前提是遵守署名与 NC 限制。故**聚合本身可以成立，前提是包内清楚标明模型适用 CC BY-NC-SA、代码适用 AGPL**。
- **当前问题**：包根 `LICENSE.txt` 只放 AGPL-3.0，`NOTICE.md` 没有任何模型条目、没有任何说明"AGPL 不覆盖该模型"的例外，Release 正文却让用户"见 NOTICE.md 与 licenses/ 查模型来源/许可"。这会导致：
  1. 直接违反 CC BY-NC-SA §3(a)(1)(B)(C)（未注明修改、未注明模型适用该许可、未给许可文本/URI）以及 (A) 的署名/来源/通知保留义务（在 HF 仓库 README/元数据已提供许可与来源信息的情况下）；
  2. 下游接收者无法知道模型的 NC 限制，可能基于"整包 AGPL"的表述将模型用于商业用途 → 下游侵权风险 + BirdTrace 可能被认为误导/违反 §2(a)(5)(C)（不得对 Licensed Material 附加限制其许可权利的条款；虽然 AGPL 并非更严格，但"整包 AGPL"的声明与 CC 的许可通知相冲突，至少构成许可信息冲突/存疑）【推断】；
  3. CC §6(a)：未遵守条件时权利自动终止；§6(b) 允许在发现违规后 30 天内纠正而自动恢复（这支持"尽快整改可修复"的判断，但不改变当前已处于不合规状态）。

**关于 BirdTrace 自身目前非商业分发是否在 CC 的 NC 允许范围内**：

- CC 的 NC 是目的测试，不是主体测试："not primarily intended for or directed towards commercial advantage or monetary compensation"（§4.2 a）。
- 事实：BirdTrace 免费、开源，声明非商业；关于页明确不收费、不订阅、无升级付费；未发现广告、赞助、付费功能或捐赠入口；公开包不含凭据（个人包才可能含本机凭据且注明只能自用，`packaging/make_release.py:437-438`、`NOTICE.md:210-215`）。
- 结论：**【推断/高置信】BirdTrace 自身的公开非商业分发与使用，是在 CC BY-NC-SA 的 NC 允许范围内**（"非商业"事实来自公开文档，实际运营意图未独立审计【未实测】）。注意：`app/ai/aesthetic.py:4` 写的"权重仅个人非商业使用"比 CC 的 NC 更窄；按 CC 文本，公开、免费、非商业的开源分发不必局限于"个人使用"。若未来引入广告、赞助、付费服务/商业公司背书等，需按"是否主要为商业利益或金钱报酬"重新评估。

### 5.3 ONNX 转换是否触发 ShareAlike？

- 事实：转换路径只有 `torch.onnx.export`（导出计算图）+ `float16.convert_float_to_float16`（精度转换），无再训练/微调/结构调整；等价验证记录（`aesthetic_export_report.json`）显示数值等价；ONNX metadata 只有 pytorch producer，无人工创作性改动【已验证】。
- 法律：CC 4.0 §2(a)(4) 授权"in all media and formats"并允许"technical modifications necessary to do so"，且明确"simply making modifications authorized by this Section 2(a)(4) **never produces Adapted Material**"；§3(b) 的 ShareAlike 只在"if You Share **Adapted Material** You produce"时触发；CC FAQ 两处明确"any format or medium"的变更不视为 adaptation，且美国法例下"mechanical reproduction ... into a different format is unlikely to create a separate, new work"。
- 结论：**【推断，中高置信】PyTorch `.pth` → ONNX(fp16) 的机械转换不构成 Adapted Material，ShareAlike 不触发**；BirdTrace **不需要**把自身应用/整个包以 CC BY-NC-SA 4.0 许可（AGPL-3.0 可以继续用于代码）。
- 但有两个边界：
  1. 这**不等于**"模型不受 CC 约束"：ONNX 仍是 CC BY-NC-SA 的 Licensed Material（或其格式转换副本），分发 ONNX 时必须满足 §3(a) 署名/许可声明/修改说明/来源 URI，且 NC 限制随模型传递；BirdTrace 目前没有声明该模型以 CC BY-NC-SA 分发 → 这才是当前不符之处（不是 SA 要求整包变 CC）。
  2. 若未来对权重做再训练、蒸馏、剪枝导致有新表达/创造性修改，可能构成 Adapted Material，从而触发 §3(b)（模型的改编版本须以 CC BY-NC-SA 4.0 或兼容许可分发）。当前证据只显示机械导出与 fp16 转换。
  3. 法域差异：CC 文本的 §2(a)(4) 试图统一规则（"even if applicable law would suggest otherwise"），但各地对"technical modification/necessary"的解释仍可能有差异（例如 fp16 精度缩减是否属于"necessary"）；因此置信度写"中高"而非绝对【推断】。

### 5.4 PolyForm 代码许可是否传导到 BirdTrace / ONNX？

- **运行时代码**：发布包没有 pyiqa/IQA-PyTorch 任何源代码或文件；`app/ai/aesthetic.py` 只用 onnxruntime 加载 ONNX。故 PolyForm 1.0.0 对"分发软件副本"的直接义务（Notices 等）在运行时不因 pyiqa 代码而触发【已验证事实 + 推断】。
- **导出期**：`tools/export_aesthetic_onnx.py` 在开发机上 `import pyiqa` 并把 pyiqa 构造的 net 导出；该使用是 BirdTrace 的非商业开发用途，落在 PolyForm "Noncommercial Purposes"（"Any noncommercial purpose is a permitted purpose"）+ Changes and New Works License 范围内（假定 BirdTrace 开发/分发为非商业）【推断】。
- **ONNX 是否构成"based on the software"的新作品**：ONNX 内嵌了由 pyiqa `topiq_arch.py` 定义的网络计算图（+ 权重）；这可被论证为对 pyiqa 软件的修改/新作品（PolyForm "Changes and New Works License"）的产物。若按此严格解释，PolyForm 的 **Notices** 条款要求：任何从 BirdTrace 获得"any part of the software"副本的人，也应获得 PolyForm 条款或 URL，以及 `Required Notice: Copyright (c) 2022 Chaofeng Chen`。当前发布包没有这些内容 → 构成**存疑的第二重合规缺口**（不如 CC BY-NC-SA 明确，因为 ONNX 是否属于 PolyForm 定义的 software/new work 存在解释空间；且 IQA-PyTorch README 还提到 S-Lab License 适用于 applicable components，TOPIQ 是否属于该范围未核实）。
- **风险定位**：PolyForm 违规风险为"低-中/存疑"（因为未分发 pyiqa 源代码；仅在把 ONNX 视为衍生新作品时触发 Notices）；但整改成本极低（在 NOTICE 增加 PolyForm NC 1.0.0 URL + Required Notice + S-Lab 声明（如适用）），建议与 CC 声明一并补上【建议】。

### 5.5 分级结论

| 维度 | 分级 | 依据/置信度 |
|---|---|---|
| **CC BY-NC-SA 4.0 第 3(a) 条署名/许可声明义务** | **违规（可整改）** | 公开包内含模型但 NOTICE/关于页/包根/licenses 均无署名、许可名称/文本/URI、来源链接、修改说明；违反 §3(a)(1)(B)(C) 及 (A) 的通知/来源义务；【已验证】事实 + 直接适用法律文本；高置信 |
| **自身非商业使用/分发 vs NC** | **合规（低风险）** | 免费、开源、无收费/广告/订阅证据，不"primarily intended for commercial advantage or monetary compensation"；【推断，基于公开文档/未独立审计实际运营】 |
| **ONNX 转换 vs ShareAlike** | **不触发（合规）** | §2(a)(4) 技术修改不产生 Adapted Material；FAQ 格式转换非 adaptation；转换系机械导出+fp16；【推断，中高置信】 |
| **AGPL 整包声明 vs CC 模型许可的组合** | **存疑（冲突点）** | 未在 LICENSE/NOTICE 切割模型；Release 正文引导用户去 NOTICE 找模型许可但实际缺失；下游可能误以为模型可随 AGPL 商用；可能触及 §2(a)(5)(C) 与 §6(a)；需明确组件例外与许可声明【推断】 |
| **PolyForm NC 1.0.0（代码）** | **不触发/存疑** | 运行时无 pyiqa 代码；导出工具使用属非商业；若 ONNX 被视为 based-on-software 新作品 → Notices 未满足（存疑/低-中风险）【推断】 |
| **总体分级** | **违规（可整改；高置信）** | 核心违规点：CC BY-NC-SA §3(a) 署名与许可声明缺失；NC 本身合规、SA 不触发；AGPL 组合声明与 PolyForm 通知为叠加风险，整改后可降为低风险 |

> 说明：本报告不排除 BirdTrace 与上游作者之间存在未公开的线下授权/同意；仓库与公开文档中**未发现**任何此类证据【未实测】。若存在单独授权，应以书面证据为准并写入 NOTICE。另：本报告不构成法律意见，正式发布前建议由法务复核。

### 5.6 最小整改动作选项（含证据依赖）【建议】

#### 选项 A（最小改动，推荐立即执行）：随包补齐 CC BY-NC-SA 署名/许可声明，并切割 AGPL 与模型许可

具体动作（全部改在 `D:\tmp2\_rc1_fix` 的打包文档/脚本与模板，不改上游）：

1. **`NOTICE.md` 新增独立条目（如 "TOPIQ 美学模型（IQA-PyTorch）"）**，至少包含：
   - 作品：TOPIQ IAA 美学权重（`topiq_iaa_res50` / `cfanet_iaa_ava_res50`，HF 文件 `cfanet_iaa_ava_res50-3cd62bb3.pth`）；
   - 作者/版权：Chaofeng Chen, Jiadi Mo, Jingwen Hou, Haoning Wu, Liang Liao, Wenxiu Sun, Qiong Yan, Weisi Lin（TOPIQ, IEEE TIP 2024）；IQA-PyTorch（Copyright (c) 2022 Chaofeng Chen）；
   - 来源 URL：`https://huggingface.co/chaofengc/IQA-PyTorch-Weights`、`https://github.com/chaofengc/IQA-PyTorch`；原始文件 URI；
   - 许可：**CC BY-NC-SA 4.0**（`https://creativecommons.org/licenses/by-nc-sa/4.0/`），并随包附全文；
   - 修改说明：由 `tools/export_aesthetic_onnx.py` 以 `pyiqa.create_metric("topiq_iaa_res50")` 导出并转 ONNX fp16，无其他修改（满足 §3(a)(1)(B)）；
   - 使用限制：仅 NonCommercial；不得将本模型用于商业目的；**AGPL-3.0 的商业使用许可不适用于本模型**；
   - 保守兜底：因 ONNX 图源自 pyiqa 代码，同时列出 **PolyForm Noncommercial 1.0.0** URL 与 `Required Notice: Copyright (c) 2022 Chaofeng Chen`；如确认 TOPIQ 属于 README 所称 applicable components，再附 NTU S-Lab License 1.0 文本/声明（先向上游核实）。
2. **包根 `LICENSE.txt` / `licenses/README.txt` 增加例外说明**：AGPL-3.0 仅适用于 BirdTrace 程序与源码；`assets/models/AestheticTOPIQ_fp16.onnx`（以及其他第三方模型/数据，按 NOTICE 各条目）为独立第三方资产，不适用 AGPL 的商业使用授权，按各自许可分发。
3. **包内 `licenses/` 增加 CC BY-NC-SA 4.0 文本**（如 `licenses/cc-by-nc-sa-4.0.txt`），在 `packaging/make_release.py` 复制（可放入 `packaging/licenses/` 使其经 `:377-379` 自动复制）；在 `packaging/runtime_resources.json:67-78` 的 `licenses.required_files` 增加该文件，确保缺失时公开构建失败（沿用 LIC-002 严格模式）；将模型作为第三方组件写入 `licenses/_components.json` 生成逻辑/测试。
4. **更新所有对外声明**：
   - `app/ui/about_page.py:367-389` 增加"美学评分模型 TOPIQ（IQA-PyTorch，CC BY-NC-SA 4.0）"署名与链接；
   - `README.md:184-187` 修正"所有模型从 APK 提取"的表述，补充美学模型来源/许可；`README.md:223-233` 增加模型许可说明；`README_EN.md` 同步；
   - `app/ai/aesthetic.py:2-4` 更新来源/许可注释（写明 "CC BY-NC-SA 4.0"、"来源 HF/IQA-PyTorch"、修改说明），避免"仅个人非商业使用"的窄化误述；
   - 发布说明/Release 正文已有指向 NOTICE 的表述，修正 NOTICE 后即自动成立（无需额外改 Release 文本）。
5. **测试/门禁**：更新 `tools/verify_b6_pkg_001.py`（或新增检查）验证包内 NOTICE 含 `TOPIQ`/`CC BY-NC-SA` 且 `licenses/` 含对应文本；跑一次 `make_release.py --public` + `tools/assert_pkg_100.py --public` + `tools/verify_b6_pkg_001.py` + `tools/verify_release_licenses.py` 验证（本次未执行，纯建议）。
6. **证据依赖**：HF 权重元数据（CC BY-NC-SA 4.0）与哈希匹配（已核实）；CC 4.0 §3(a) 文本（已核实）；IQA-PyTorch LICENSE/README（已核实）；PolyForm Notices 是否适用于 ONNX 取决于"ONNX 是否属软件新作品"（存疑，保守一并声明即可覆盖）；如上游另有单独授权/许可证据，应优先采用并记录。
7. **局限**：此选项保留模型，且完全满足当前非商业分发场景；但它**不**赋予任何人商业使用模型的权利；如未来 BirdTrace 要商业化，需走选项 C/D。

#### 选项 B：把权重移出发布包，改为运行时按需下载或用户自备

- 做法：从 `packaging/make_release.py:326-336` 白名单移除 `AestheticTOPIQ_fp16.onnx`；`packaging/runtime_resources.json:8` 改为 `required: false` 或移除；`app/core/aesthetic_worker.py` 已有缺模型降级逻辑（`missing_model: true`，`app/main.py:82-85` 已按可选模型处理）；验证脚本相应调整。
- 但依赖链问题：HF 官方只有 `.pth`，本应用加载 `.onnx`。若由 BirdTrace 服务器/Release 分发转换后的 `.onnx`，仍是 BirdTrace 在分发 → 仍须做选项 A；若只让用户在本地运行 `tools/export_aesthetic_onnx.py`（需要自装 torch/pyiqa 或临时环境），则是"用户自行转换、自行使用"——用户对 pyiqa 的使用属个人非商业用途（PolyForm 允许），BirdTrace 不"Share"权重；但仍应在脚本/文档保留上游许可与来源声明，且会牺牲开箱即用与离线体验。
- 证据依赖：HF 下载可访问性/条款；用户本地环境的 pyiqa 许可状态（用户是否商业主体/商业用途）；"提供自动下载器是否构成分发/诱导侵权"需法务判断（推断）；包体/首次启动降级测试。
- 适合场景：未来想把 AGPL 代码单独商业化、彻底隔离 NC 权重时；对当前问题不是最小改动（工程与 UX 成本大于选项 A）。

#### 选项 C：换成许可宽松的替代美学模型（Apache-2.0/MIT/BSD 等）

- 做法：评估并核实替代权重许可（要求明确允许商业使用与再分发），导出 ONNX；替换 `AestheticTOPIQ_fp16.onnx`（保持输入 384×384、输出 1~10 或重新标定），更新 `app/ai/aesthetic.py`、`tools/verify_aesthetic.py`、`app/core/auto_cull.py` 的 `GATE_TOPIQ` 等阈值；运行端到端验证与排序对比。
- 证据依赖：候选模型的官方许可原文与权重来源核验；与 TOPIQ 的评分相关性/排序一致性（现有 `aesthetic_export_report.json` 可作为基线）；包体大小与性能；重新跑 `verify_aesthetic.py` 等。
- 成本最大，但可从根本上消除 CC BY-NC-SA / PolyForm 的约束，长期最干净（尤其若要商业化）。

#### 选项 D：向上游取得单独授权/商业许可（或书面豁免）

- 做法：联系 IQA-PyTorch / HF 仓库权利人（Chaofeng Chen 等），请求允许以 AGPL-3.0 兼容条款再分发权重/ONNX，或取得商业授权；将授权文本/邮件写入 `NOTICE.md`/仓库证据。
- 证据依赖：上游实际权利人身份与授权范围（PolyForm 中版权人明确；HF 仓库 README 称权重含团队训练与官方收集两部分，个别权重可能还有原始条款，需确认 `cfanet_iaa_ava_res50` 权属）；授权是否覆盖商业使用/再分发/修改。
- 如拿到授权，可保留当前模型且消除 NC/SA 冲突；否则仍需至少选项 A。

#### 推荐优先级

1. **立即（RC 阶段）**：选项 A（补齐 NOTICE/关于页/licenses 声明 + AGPL 例外条款 + 许可门禁），成本最小、直接修复当前公开包的 CC BY-NC-SA §3(a) 违规与声明冲突；保守同时附上 PolyForm Required Notice。
2. **若计划商业版**：选项 C 或 D（换宽松许可模型 / 取得书面授权），不要尝试用 AGPL 覆盖 CC 权重。
3. **若坚持"完全不分发权重"**：选项 B，但需先解决 ONNX 获取路径与用户许可合规，且当前降级体验受影响。

---

## 6. 证据边界与未实测事项

- GitHub REST API `releases` 端点因共享 IP 限流返回 403；Release 列表/资产名/SHA 来自 GitHub Releases HTML 与 `expanded_assets` 页面，并由本地同 SHA zip 的包内容交叉核实【已验证（HTML+本地同哈希）】；API JSON 未取得【未实测】。
- 未运行 BirdTrace 应用或重新执行打包/验证脚本（纯只读调查）；包内容通过 `zipfile` 只读解析【未实测运行】。
- 未逐字复核所有平台/中文翻译版本 CC 法律文本；以 `legalcode.en` 与官方 FAQ 英文版为准【已验证英文版】。
- 未核实 IQA-PyTorch 全部历史版本及各权重的原始来源条款（HF README 自述含"团队训练"与"官方仓库收集"两类）；TOPIQ 权重对应 `cfanet_iaa_ava_res50-3cd62bb3.pth`，仓库级许可为 CC BY-NC-SA 4.0【已验证仓库元数据；权属细节未深挖】。
- 未核实 NTU S-Lab License 适用于哪些组件，及 TOPIQ 是否在内【未核实】；已按"保守附上"列入整改建议。
- 未发现 BirdTrace 与 IQA-PyTorch 作者/权利人之间的任何授权、豁免或许可协议记录（仓库 docs、NOTICE、README、release 说明均无）【未发现 ≠ 不存在；未实测】。
- 未独立审计 BirdTrace 的运营收入/捐赠/赞助情况；仅依据仓库与公开文档中的"免费、非商业、不收费、不订阅"声明【已验证文档陈述；实际运营未实测】。
- ONNX 实测 opset 18 与 `tools/export_aesthetic_onnx.py:62` 写 `opset_version=17` 不一致，原因未核实【未实测】；不影响许可分析。

## 7. 临时文件清单（`D:\tmp2\research_rarity_aesthetics\_tmpC\`）

| 文件 | 说明 |
|---|---|
| `releases.json` | GitHub API 403 响应 |
| `releases.html`、`releases_p2.html` | GitHub Releases 页面（HTML） |
| `tag_rc1.html` | v1.0.0-rc.1 Release 详情页（含正文/资产/说明） |
| `expanded_rc1.html` | RC1 资产列表（资产名/大小/SHA） |
| `cc_by_nc_sa_4.0_legalcode.html` / `.txt` | CC BY-NC-SA 4.0 英文法律文本 |
| `cc_faq.html` / `cc_faq.txt` | CC 官方 FAQ |
| `polyform_nc_1.0.0.html` / `.txt` | PolyForm Noncommercial 1.0.0 官方文本 |
| `iqa_pytorch_LICENSE`、`iqa_pytorch_README.md`、`iqa_LICENSE-S-Lab` | IQA-PyTorch 许可证、README、S-Lab 许可证 |
| `hf_model_api.json`、`hf_weights_README.md`、`hf_tree.json` | HF 权重仓库 API/README/文件树 |
| `pyiqa_archs_topiq_arch.py` | IQA-PyTorch TOPIQ 架构源码（仅取头部核对作者/许可声明） |
