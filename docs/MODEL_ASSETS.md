# 模型资产准备与校验（从源码构建）

本页说明 BirdTrace Windows 运行/打包所需的全部模型资产：从哪里获取、
怎么转换、依赖什么、产出哪些文件、如何校验完整性与运行时加载，以及
哪些资产进入发布包。发布包（portable zip）已经包含这些模型；**只有从
源码构建或重新出包时才需要按本页准备**。

> 模型二进制较大，按 `.gitignore` 不入库。机器可读的单一清单见
> [`tools/model_assets.json`](../tools/model_assets.json)（路径、大小、
> SHA-256、运行时输入输出契约、是否打包）；本页与各导出脚本均与其对齐。

## 0. 一键检查

准备完成后运行：

```bash
.venv/Scripts/python.exe -X utf8 tools/verify_model_assets.py
```

它会逐项检查：

1. 每个运行时文件存在、大小与 SHA-256 命中参考/兼容哈希；
2. 用 **onnxruntime CPU** 实际加载 `assets/models/*.onnx` 并按清单中的
   `probe` 输入/输出契约跑一次最小推理（形状与有限值）；
3. `packaged=true` 的模型集合与 `packaging/runtime_resources.json` 的
   `models[].path` 完全一致，且 `packaging/make_release.py` 的拷贝清单
   覆盖全部打包模型；
4. 若本地 `assets/models/` 下存在源权重（如
   `cub200_keypoint_resnet50_slim.pth`），校验其源 SHA-256。

常用选项：`--allow-missing`（缺必需模型只报告不失败）、
`--no-runtime`（跳过 onnxruntime 推理）。

## 1. 资产总表

| 运行时文件（`assets/models/`） | 作用 | 来源 / 获取方式 | 转换脚本与依赖 | 大小与参考 SHA-256 | 打包 |
|---|---|---|---|---|---|
| `BirdTraceRecognitionModel.onnx` | 鸟种识别主模型（FastViT-MA36，10480 类） | `birdtrace.apk` 内 `assets/recognition/BirdTraceRecognitionModel.onnx`（E11；APK 清单 SHA-256 `f768913b…`） | `tools/extract_assets.py`：复制并校验 APK 清单后做 DML 兼容修正（Reshape `allowzero=1→0`，26 处；等价于 `tools/dml_fix_model.py A`）。依赖：`onnx` | `224,887,731`；APK 提取+修正后 `318745e9f442012e72ff2747a57af7233ddd491fdd2a268a7143e07718afd090`（见下方说明） | 是 |
| `BirdTraceBirdDetector_FP32.onnx` | YOLO11n 鸟类检测（nano/CPU 回退） | `birdtrace.apk` 内 `assets/detection/BirdTraceBirdDetector_FP32.onnx` | `tools/extract_assets.py`：复制并校验 SHA-256。依赖：无 | `10,564,959`；`ee0c68cbfc36e7f1df9c6567d9a26b951bbc1781b70c1804be854881e4a6dc2a` | 是 |
| `BirdTraceBirdDetector_YOLO11lSeg.onnx` | YOLO11l-seg 鸟体检测+分割（运行时默认检测） | `yolo11l-seg.pt`，Hugging Face `Ultralytics/YOLO11`（`https://huggingface.co/Ultralytics/YOLO11`），源 SHA-256 `cabe90049795dfc9a370b7934d6dec7f6b9e44a20e573b0ff81b7e205512c872` | `tools/export_yolo_models.py --model yolo11l-seg`：`ultralytics` 导出 `imgsz=1024, opset=18, dynamic=False, simplify=False, half=False, batch=1`。依赖：`torch`、`ultralytics`、`onnx`、`onnxruntime`、`numpy` | `111,156,308`；`758f961efff4c9e51e025fc3218e7158347f8ee14dfefec94eb449f96ac26cab`（与 SuperPicky 的 `models/yolo11l-seg.onnx` 字节一致） | 是 |
| `AestheticTOPIQ_fp16.onnx` | TOPIQ-IAA 美学评分（1–10 MOS） | `cfanet_iaa_ava_res50-3cd62bb3.pth`，Hugging Face `chaofengc/IQA-PyTorch-Weights`，源 SHA-256 `3cd62bb33f9933ed7c6e3d5e79129e81c898eba78b7a2af516a0b0b974616975` | `tools/export_aesthetic_onnx.py`：pyiqa `topiq_iaa_res50` → ONNX opset 17（fp32）→ `onnxconverter_common.float16`（`keep_io_types=True`）。依赖：`torch`、`pyiqa`、`onnx`、`onnxconverter_common`、`onnxruntime`、`numpy`、`Pillow` | `140,472,297`；`305b6c8be5efb22916bfb31e7e315c19edd9cd21affeb30d8945a3d23866adb1` | 是 |
| `cub200_keypoint.onnx` + `cub200_keypoint.onnx.data` | CUB-200 眼点/喙关键点（眼锚定取景、自动评星头部锐度） | `cub200_keypoint_resnet50_slim.pth`，Hugging Face `jamesphotography/SuperPicky-models`（上游架构 `PartLocalizer` 见 SuperPicky `core/keypoint_detector.py`），源 SHA-256 `25bee11a4846e9065185bf22512e0ce4f81a62da79aece8f1683209f375904a6` | `tools/export_keypoint_onnx.py`：`PartLocalizer` eval → ONNX opset 18（输入 `input`，输出 `coords`/`vis`）→ `onnx.save_model(..., save_as_external_data=True, location='cub200_keypoint.onnx.data', size_threshold=1024)`；**`.onnx` 与 `.data` 必须成对使用**。依赖：`torch`、`torchvision`、`onnx`、`onnxruntime`、`numpy` | `.onnx` `267,739`；`ff30ec10fe7d99ddfb91f3f09948dbe89d79ee9cf0167daf634b7e59995a4454`；`.onnx.data` `98,654,976`；`985060179ab0b7eeea6b3d350a9cee8b591c1c32c8996a6b0103ec249e66ba36` | 是（两个文件） |
| `BirdTraceBirdDetector_YOLO11m.onnx` | 旧包回退/对照（`app/ai/detector_seg.py` 的 `FALLBACK_MODEL`） | `yolo11m.pt`，Hugging Face `Ultralytics/YOLO11`，源 SHA-256 `d5ffc1a674953a08e11a8d21e022781b1b23a19b730afc309290bd9fb5305b95` | `tools/export_yolo_models.py --model yolo11m`：`imgsz=640` 导出后 Slice/Concat 保留 4 框 + COCO 类 14（鸟）→ `[1,5,8400]`。依赖同上 | `80,622,620`；`215f8544ce581693a462efa66634e8c3f66c08b5365ff842fc08d833c9eacbe6` | 否（可选） |

### 识别模型 E11/E15 说明

- 按本页流程从 `birdtrace.apk` 提取得到的是 **E11**，经 `allowzero` 修正后
  SHA-256 为 `318745e9…`（也就是历史上的 `BirdTraceRecognitionModel_v060_backup.onnx`）。
- 当前发布构建机 `assets/models/` 中另有一个 **E15** 变体（`FastViT-MA36 E15`，
  来源不属于 APK；同样经过 `allowzero` 修正），SHA-256
  `a5b8366301e1c55b5a24f848412e7dcc3669a65e601c689a3249e41da52ce692`。
  两者输入输出契约与 10480 类标签一致，`tools/model_assets.json` 两个哈希都接受。
  新用户只需按 APK 流程得到 `318745e9…` 即可运行；`verify_model_assets.py`
  会打印实际命中的变体哈希。
- APK 原始（未修正）模型 SHA-256 为 `f768913b…`，与 APK 内
  `model_manifest.properties` 一致；`extract_assets.py` 会在修正前先校验它。

## 2. 从零准备（按步骤）

### 2.1 前置

```bash
python -m venv .venv
.venv/Scripts/python.exe -X utf8 -m pip install -r requirements.txt
# 仅模型准备需要（extract_assets 的识别模型 allowzero 修正）
.venv/Scripts/python.exe -m pip install onnx
```

转换脚本（YOLO / 美学 / 关键点）的 `torch`、`torchvision`、`ultralytics`、
`pyiqa`、`onnxconverter_common` 等**不加入应用 requirements**，请在独立的
工具环境（Python 3.12+）安装对应依赖后运行；脚本会列出缺包和安装命令。
建议把源权重与中间产物放在已 gitignore 的 `data/model_experiments/` 下。
国内网络可设置 `HF_ENDPOINT=https://hf-mirror.com` 让 `--download` 走镜像。

### 2.2 APK 内资产（识别主模型 / FP32 检测 / 标签与数据）

```bash
.venv/Scripts/python.exe -X utf8 tools/extract_assets.py <birdtrace.apk路径>
```

- 只提取 APK **内含**的：`BirdTraceRecognitionModel.onnx`、`BirdTraceBirdDetector_FP32.onnx`、
  `labels.json`、`species_catalog.json`、`geo_prior.sqlite`、`regions.json`、
  `iucn_status.json`、`details_v2.btd`、`details_index_v2.bin`、`bird_culture.sqlite`、
  `model_manifest.properties`。
- `birdtrace.apk` 不在本仓库；它来自 **BirdTrace Android 版**（来源与授权见
  [NOTICE.md](../NOTICE.md)「BirdTrace（Android 版，by WarDen）」），由构建者
  自行取得后把路径传给脚本。
- 脚本会校验 APK 识别模型/检测模型的 SHA-256，并对识别模型做 `allowzero=1→0`
  修正（`onnx`），修正后再次校验哈希；任何不符都会失败并给出期望值。
- **APK 不包含** YOLO11lSeg、AestheticTOPIQ、CUB-200 关键点；继续执行下面三步。

### 2.3 YOLO11l-seg 检测模型（打包必需）

```bash
# 工具环境（示例）
python -m pip install torch ultralytics onnx onnxruntime numpy
python tools/export_yolo_models.py --model yolo11l-seg --download
# 或使用已下载的 .pt：
python tools/export_yolo_models.py --model yolo11l-seg --pt path/to/yolo11l-seg.pt
```

- 源：`https://huggingface.co/Ultralytics/YOLO11` 的 `yolo11l-seg.pt`
  （SHA-256 见上表/清单；脚本会校验）。
- 输出：`assets/models/BirdTraceBirdDetector_YOLO11lSeg.onnx`；参考哈希
  `758f961e…`。若重新导出的哈希因 metadata 时间戳不同而变化，只要
  `tools/verify_model_assets.py` 的运行时契约检查通过即可。
- 如已有 SuperPicky 发行版中的 `models/yolo11l-seg.onnx`（同哈希
  `758f961e…`），也可直接复制到 `assets/models/` 并重命名为
  `BirdTraceBirdDetector_YOLO11lSeg.onnx`。

### 2.4 TOPIQ 美学模型

```bash
python -m pip install torch pyiqa onnx onnxconverter_common onnxruntime numpy pillow
python tools/export_aesthetic_onnx.py --download
# 或：python tools/export_aesthetic_onnx.py --pth path/to/cfanet_iaa_ava_res50-3cd62bb3.pth
```

- 源：`https://huggingface.co/chaofengc/IQA-PyTorch-Weights` 的
  `cfanet_iaa_ava_res50-3cd62bb3.pth`（SHA-256 上表；脚本会校验）。
- 输出：`assets/models/AestheticTOPIQ_fp16.onnx`；参考哈希 `305b6c8b…`；
  中间产物 `data/model_experiments/aesthetic_topiq_fp32.onnx`（不入库）。
- 没有 `data/test_images/*.jpg` 时脚本会自动生成确定性合成图做 fp32/fp16/
  PyTorch 数值等价验证；若目录存在则用真实测试图。
- 许可：权重 **CC BY-NC-SA 4.0**；详见 [NOTICE.md](../NOTICE.md) 与打包门禁
  `packaging/make_release.py::verify_model_attributions`。

### 2.5 CUB-200 关键点模型

```bash
python -m pip install torch torchvision onnx onnxruntime numpy
python tools/export_keypoint_onnx.py --download
# 或：python tools/export_keypoint_onnx.py --pth path/to/cub200_keypoint_resnet50_slim.pth
```

- 源：`https://huggingface.co/jamesphotography/SuperPicky-models` 的
  `cub200_keypoint_resnet50_slim.pth`（源 SHA-256 `25bee11a…`；脚本会校验）。
- 架构来自 SuperPicky `core/keypoint_detector.py` 的 `PartLocalizer`
  （ResNet-50 + MLP head）；脚本在 `eval()` 下导出 ONNX opset 18，输入
  `input` 形状 `[batch,3,416,416]`，输出 `coords` `[batch,3,2]` 与
  `vis` `[batch,3]`（均为 sigmoid）。
- 输出：`assets/models/cub200_keypoint.onnx`（`267,739` 字节，
  `ff30ec10…`）与 `assets/models/cub200_keypoint.onnx.data`
  （`98,654,976` 字节，`98506017…`），两文件必须同目录、同名前缀一起使用。
- 脚本会用 onnxruntime CPU 加载产物并与 PyTorch 参考输出比对（`max|Δ|<1e-4`）。
- 许可与分发注意事项（含 CUB-200 数据集与上游权重许可的不确定性）：见
  [NOTICE.md](../NOTICE.md)「CUB-200 关键点模型」。发布包只带 `.onnx` 与
  `.data`，不带 `.pth` 源权重。

### 2.6 可选：YOLO11m 回退模型

```bash
python tools/export_yolo_models.py --model yolo11m --download
```

- 源：`Ultralytics/YOLO11` 的 `yolo11m.pt`（SHA-256 `d5ffc1a6…`）。
- 输出：`assets/models/BirdTraceBirdDetector_YOLO11m.onnx`（`215f8544…`）。
- 仅旧包回退/对照使用：`packaging/make_release.py` **不拷贝**该文件，
  `packaging/runtime_resources.json` 也不要求；准备打包时无需它。

## 3. 运行时加载验证

`tools/verify_model_assets.py` 的 `[2]` 对每个主 `.onnx` 用
`onnxruntime.InferenceSession(..., providers=["CPUExecutionProvider"])`
加载并跑一次随机输入，断言：

| 模型 | 输入 | 输出 | 应用侧加载点 |
|---|---|---|---|
| `BirdTraceRecognitionModel.onnx` | `image` `[1,3,384,384]` float32 | `visual_logits` `[1,10480]` | `app/ai/classifier.py` |
| `BirdTraceBirdDetector_FP32.onnx` | `images` `[1,3,640,640]` float32 | `output0` `[1,5,8400]` | `app/ai/detector.py` |
| `BirdTraceBirdDetector_YOLO11lSeg.onnx` | `images` `[1,3,1024,1024]` float32 | `output0` `[1,116,21504]`, `output1` `[1,32,256,256]` | `app/ai/detector_seg.py` |
| `AestheticTOPIQ_fp16.onnx` | `input` `[1,3,384,384]` float32 (0–1) | `mos` `[1,1]` | `app/ai/aesthetic.py` |
| `cub200_keypoint.onnx` (+ `.data`) | `input` `[1,3,416,416]` float32 (ImageNet 归一化) | `coords` `[1,3,2]`, `vis` `[1,3]` | `app/ai/keypoints.py`（固定 CPU） |
| `BirdTraceBirdDetector_YOLO11m.onnx`（可选） | `images` `[1,3,640,640]` float32 | `sliced_out` `[1,5,8400]` | `app/ai/detector_seg.py` 回退 |

说明：识别/关键点/美学的输入 batch 轴为动态维（美学输出 `mos` 为静态
`[1,1]`）；上表按 `verify_model_assets.py` 的 `probe` 以 batch=1 推理校验。

## 4. 打包所需资产

`packaging/make_release.py` 实际拷贝、且 `packaging/runtime_resources.json`
标记 `required: true` 的模型文件共 6 个：

1. `assets/models/BirdTraceBirdDetector_YOLO11lSeg.onnx`
2. `assets/models/BirdTraceBirdDetector_FP32.onnx`
3. `assets/models/BirdTraceRecognitionModel.onnx`
4. `assets/models/AestheticTOPIQ_fp16.onnx`
5. `assets/models/cub200_keypoint.onnx`
6. `assets/models/cub200_keypoint.onnx.data`

`app/main.py` 启动检查的要求：识别主模型必须存在；检测模型至少具备
`YOLO11lSeg / YOLO11m / FP32` 之一；`cub200_keypoint` 与 `AestheticTOPIQ`
在应用侧属可选降级模型，但**发布包按运行时清单要求二者齐全**。源权重
（`cub200_keypoint_resnet50_slim.pth`、`yolo11l-seg.pt`、`cfanet_...pth`）
以及 `YOLO11m` 不进入发布包。

## 5. 许可提醒

- 本页只说明获取与转换；各模型的许可/条款以 [NOTICE.md](../NOTICE.md) 为准。
- `AestheticTOPIQ_fp16.onnx`：CC BY-NC-SA 4.0（非商业、署名、相同方式共享）。
- `cub200_keypoint.onnx` / `.data`：上游权重与训练数据（CUB-200）许可存在
  不确定性，本页不构成任何权利保证；详见 NOTICE.md。
