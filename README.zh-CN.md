# PrismKE

<div align="center">
  <img src="assets/branding/prismke-logo-4k.png" alt="PrismKE 标志" width="520">
  <p><strong>基于证据的多 Agent 多模态知识抽取系统</strong></p>
  <p>
    <a href="README.md">English</a> |
    <a href="README.zh-CN.md">简体中文</a> |
    <a href="vedio/demo.mp4">演示视频</a>
  </p>
</div>

<!-- Demo 占位：后续将实际视频上传至 vedio/demo.mp4。 -->

PrismKE 面向异构文档进行知识抽取，并构建具有可追溯证据的知识图谱。系统将 Schema
引导抽取、实体治理、冲突检测、人工审核和版本化图提交组织在同一流程中，提供 CLI、
HTTP API 和中英文 Web 工作台。

## 目录

- [项目概览](#项目概览)
- [核心能力](#核心能力)
- [快速开始与环境配置](#快速开始与环境配置)
- [进阶使用](#进阶使用)
- [实验与结果](#实验与结果)
- [致谢](#致谢)

## 项目概览

PrismKE 通过三个协作 Agent 组织知识抽取流程：**抽取 Agent** 融合文本、视觉与 OCR
证据；**治理 Agent** 检查 Schema 约束、解析实体并规范化事实；**审核 Agent** 检索案例、
支持受限 Reflection，并将不确定结果交由人工审核。确定性校验约束图谱提交，检查点和
审计记录保留每次运行的处理历史。

![PrismKE 系统架构](docs/images/prismke-architecture.png)

## 核心能力

| 能力 | 说明 |
| --- | --- |
| 多模态输入 | 处理文本、Markdown、HTML、JSON、Office 文档、PDF 和图片。 |
| Schema 引导 | 定义实体和关系类型、别名、domain/range 约束、基数、对称关系及逆关系。 |
| 证据溯源 | 将抽取结果关联至源文件哈希、文本片段、页码、图片区域和派生资产。 |
| 实体治理 | 将 Mention 链接至规范实体，管理别名，审核实体合并与拆分建议。 |
| 审核与修正 | 检测冲突、评估风险、检索案例，支持受限 Reflection 和人工决策。 |
| 媒体知识 | 保留媒体内容与出现位置、图片与实体的关联，以及审核后的视觉断言。 |
| 运行管理 | 恢复检查点运行，管理文档批次、复用请求，记录图谱版本和审计事件。 |
| 评测与导出 | 支持基准评测、组件消融和 Agent 递进实验，导出结构化结果与证据。 |
| 存储与接口 | 通过 CLI、HTTP API 和中英文 Web 工作台使用本地 JSON 或 Neo4j 存储。 |

## 快速开始与环境配置

以下步骤适用于已安装 Conda 和 Git 的 Linux 或 WSL2 环境，使用 Python **3.11**。
本地 BGE-M3 向量编码和 GPU OCR 推荐使用具有兼容驱动的 NVIDIA GPU。文本与视觉生成
通过 `.env` 中配置的模型接口完成。

### 1. 克隆仓库

```bash
git clone https://github.com/wanqian-bjtu/PrismKE.git
cd PrismKE
```

后续命令均在仓库根目录执行。

### 2. 创建 Conda 环境

```bash
conda create -n prismke python=3.11 pip -y
conda activate prismke
```

### 3. 安装 uv 和项目依赖

```bash
python -m pip install --upgrade pip
python -m pip install uv

export UV_PROJECT_ENVIRONMENT="$CONDA_PREFIX"
export PRISMKE_RUNTIME_DIR="$PWD/runtime"
export PRISMKE_PYTHON_BIN="$CONDA_PREFIX/bin/python"
export PRISMKE_CLI_BIN="$CONDA_PREFIX/bin/prismke"

if [ ! -e .venv ] && [ ! -L .venv ]; then
  ln -s "$CONDA_PREFIX" .venv
fi

uv sync --inexact \
  --extra dev \
  --extra evaluation \
  --extra web \
  --extra neo4j \
  --extra ocr \
  --extra embedding
```

uv 将依赖安装至当前 Conda 环境，`--inexact` 保留 pip、uv 等额外工具。兼容链接用于
支持使用 `.venv` 的脚本；已有 `.venv` 会保留，显式指定的 Python/CLI 变量让脚本使用
当前 Conda 环境。

重新打开终端后，激活 `prismke`，并在仓库根目录重新执行上述四条 `export` 命令。

### 4. 安装系统组件

Ubuntu/Debian 使用以下命令，需要管理员权限；以 root 运行时省略 `sudo`。

```bash
sudo apt-get update
sudo apt-get install -y \
  build-essential ca-certificates curl git \
  openjdk-17-jre-headless libreoffice-writer fonts-noto-cjk \
  libgl1 libglib2.0-0 openssl tar tmux util-linux nano
```

Java 用于运行 Neo4j，LibreOffice 用于转换旧版 `.doc`，tmux 用于保持 Web 工作台后台
运行，CJK 字体用于支持中文 Office 文档。

### 5. 配置模型接口和组件

创建 `.env`，已有文件会保留。分别生成 Neo4j 密码和 API Token，然后编辑配置：

```bash
test -f .env || cp .env.example .env
openssl rand -hex 32
openssl rand -hex 32
nano .env
```

在模板中修改对应项目，同一个配置键保留一行。将所有凭据和模型名称占位符替换为服务商
提供的实际值；视觉接口需要支持通过 OpenAI-compatible 格式接收图片。

```dotenv
PRISMKE_LLM_BASE_URL=https://your-text-endpoint.example/v1
PRISMKE_LLM_API_KEY=your-text-api-key
PRISMKE_LLM_MODEL=your-text-model
PRISMKE_VLM_BASE_URL=https://your-vision-endpoint.example/v1
PRISMKE_VLM_API_KEY=your-vision-api-key
PRISMKE_VLM_MODEL=your-vision-model
PRISMKE_VLM_TIMEOUT=120
PRISMKE_REQUEST_TIMEOUT=120

PRISMKE_RUNTIME_DIR=runtime
PRISMKE_GRAPH_STORE=neo4j
PRISMKE_NEO4J_URI=bolt://127.0.0.1:7687
PRISMKE_NEO4J_USER=neo4j
PRISMKE_NEO4J_PASSWORD=replace-with-first-random-value
PRISMKE_NEO4J_DATABASE=neo4j

PRISMKE_API_HOST=127.0.0.1
PRISMKE_API_PORT=8000
PRISMKE_API_TOKEN=replace-with-second-random-value

PRISMKE_EMBEDDING_PROVIDER=bge-m3
PRISMKE_EMBEDDING_MODEL=BAAI/bge-m3
PRISMKE_EMBEDDING_MODEL_REVISION=5617a9f61b028005a4858fdac845db406aefb181
PRISMKE_EMBEDDING_DEVICE=cuda:0
PRISMKE_EMBEDDING_USE_FP16=true
PRISMKE_EMBEDDING_BATCH_SIZE=32
PRISMKE_EMBEDDING_MODEL_CACHE=runtime/models/huggingface
PRISMKE_EMBEDDING_MAX_TOKENS=512

PRISMKE_OCR_DEVICE=auto
PRISMKE_OCR_LANG=mixed
PRISMKE_OCR_MODEL=PP-OCRv5

PRISMKE_PDF_PARSE_MODE=auto
PRISMKE_MINERU_BASE_URL=http://127.0.0.1:18020
PRISMKE_MINERU_VERSION=4.0.12
PRISMKE_MINERU_TIER=standard

PRISMKE_LIBREOFFICE_BIN=/usr/bin/libreoffice
PRISMKE_DOCUMENT_CONVERSION_TIMEOUT_SECONDS=120
```

模板中的其他配置保留原值。nano 保存方法为 `Ctrl+O`、回车、`Ctrl+X`。PrismKE 会自行
读取 `.env`；不要执行 `source .env`，也不要提交真实凭据。

### 6. 安装 Neo4j Community

安装脚本使用 **Neo4j Community 5.26.30**：

```bash
bash scripts/install_neo4j.sh
bash scripts/start_neo4j.sh --prepare
```

如果脚本无法下载安装包，可从 [Neo4j 官方下载中心](https://neo4j.com/deployment-center/)
获取 Linux 安装包，放到 `runtime/neo4j/neo4j-community-5.26.30-unix.tar.gz` 后重新执行
安装脚本，脚本会复用该安装包。数据库在第 10 步统一启动。

### 7. 准备 BGE-M3 实体链接

上述配置启用 BGE-M3，固定模型 revision 并使用本地缓存。开始抽取之前准备模型：

```bash
prismke prepare-model --embedding BAAI/bge-m3
```

如使用 CPU 编码，先将 `PRISMKE_EMBEDDING_DEVICE` 设为 `cpu`，并将
`PRISMKE_EMBEDDING_USE_FP16` 设为 `false`。实体索引操作见[实体链接与审核](#实体链接与审核)。

### 8. 配置 PaddleOCR PP-OCRv5

`ocr` extra 会安装 PaddleOCR 和 CPU 版 PaddlePaddle。如使用 GPU OCR，先移除 CPU 包，
再在同一个 Conda 环境中安装 GPU 包：

```bash
python -m pip uninstall -y paddlepaddle
python -m pip install paddlepaddle-gpu==3.3.1 \
  -i https://www.paddlepaddle.org.cn/packages/stable/cu126/
```

该 GPU 包面向 CUDA 12.6，需要兼容的 NVIDIA 驱动。其他构建方式见
[Paddle 官方安装说明](https://www.paddlepaddle.org.cn/install/quick)。
`PRISMKE_OCR_DEVICE=auto` 使用可用的 Paddle GPU 或 CPU；`PRISMKE_OCR_LANG=mixed`
使用 PP-OCRv5 进行中英文 OCR，首次使用时下载模型。

项目的 `ocr` extra 声明了 CPU 包，后续如果重新同步依赖，需要再次执行上述 GPU 替换。
后文直接使用已安装的 `prismke` 命令，避免自动触发依赖同步。

### 9. 安装 MinerU Standard

MinerU **4.0.12 Standard** 使用独立的 Python 环境。安装脚本会下载本地 ONNX 和
llama-cpp 模型，安装前至少需要 10 GiB 可用磁盘空间。

```bash
PRISMKE_MINERU_PYTHON="$CONDA_PREFIX/bin/python" \
  bash scripts/install_mineru.sh
```

环境和模型保存在 `runtime/mineru` 下。`.env` 中的远程 LLM/VLM 配置用于 PrismKE
知识抽取，MinerU 单独管理自己的 PDF 解析模型。

<details>
<summary>MinerU / DocVortex 兼容说明</summary>

如因 DocVortex 版本不兼容而出现 `private_ranges` 类型错误，在 MinerU 独立环境中
固定依赖：

```bash
"$PRISMKE_RUNTIME_DIR/mineru/venv/bin/python" -m pip install "docvortex==0.5.16"
```

在启动 MinerU 前执行。如 MinerU 已经运行，先执行 `bash scripts/stop_mineru.sh`，
固定依赖后再启动。

</details>

### 10. 启动 Neo4j、MinerU 和 Web 工作台

在已完成配置的 Conda 终端中依次执行：

```bash
bash scripts/start_neo4j.sh
bash scripts/start_mineru.sh

tmux new-session -d -s prismke-web -c "$PWD" \
  -e "PRISMKE_RUNTIME_DIR=$PRISMKE_RUNTIME_DIR" \
  -e "PRISMKE_CLI_BIN=$PRISMKE_CLI_BIN" \
  'exec bash scripts/start_web.sh'
```

浏览器打开 [Web 工作台](http://127.0.0.1:8000/ui)，上传文档和 Schema，选择任务模式，
将文本和视觉 Provider 设为 `openai-compatible`，OCR Provider 设为 `paddle`。开始运行后，
按工作台提示处理实体、证据及事实审核。

HTTP API 位于 `http://127.0.0.1:8000/api/v1`。配置 Token 后，API 请求需携带
`Authorization: Bearer YOUR_API_TOKEN`。

进入 Web 进程所在的 tmux 会话：

```bash
tmux attach -t prismke-web
```

按 `Ctrl+B` 后按 `D` 可退出会话并保持进程运行。修改 `.env` 后，在该 tmux 会话中
重新启动 Web 进程以加载配置。如需前台运行，直接执行 `bash scripts/start_web.sh`，
无需创建 tmux 会话。

## 进阶使用

### 任务模式与模型调用

| 任务模式 | 用途 | 写入图谱 |
| --- | --- | :---: |
| `entity_extraction` | 抽取带类型的实体 Mention。 | 否 |
| `relation_extraction` | 使用给定或自动识别的实体抽取关系。 | 否 |
| `schema_information_extraction` | 抽取 Schema 定义的属性和事件。 | 否 |
| `joint_entity_relation_extraction` | 联合抽取实体和关系。 | 否 |
| `joint_entity_relation_disambiguation` | 联合抽取并解析规范实体。 | 否 |
| `knowledge_graph_construction` | 执行抽取、治理、审核与图谱构建流程。 | 是 |

使用 CLI 抽取时，将 `INPUT.pdf` 和示例 Schema 替换为自己的文件。以下示例使用独立的
CLI 运行目录，可与 Web Worker 同时运行：

```bash
PRISMKE_RUNTIME_DIR="$PWD/runtime/cli" prismke run INPUT.pdf \
  --schema configs/schemas/example.yaml \
  --provider openai-compatible \
  --ocr-provider paddle \
  --vlm-provider openai-compatible \
  --task-mode knowledge_graph_construction \
  --output runtime/results/extraction.json
```

后续 CLI 审核和恢复需使用相同的运行目录。每个运行目录由一个执行 Worker 管理，Web
任务通过工作台提交。多文档任务使用 `prismke run-batch` 或 Web 批量上传入口。
视觉 Provider 需要支持图片输入，文本和视觉接口可以使用不同模型。

### 输入格式

| 输入 | 处理方式 |
| --- | --- |
| TXT / Markdown | 保留文本结构和本地图片引用。 |
| HTML | 提取正文及本地图片上下文。 |
| JSON / DocumentIR JSON | 保留 JSONPath 证据，或载入可移植中间表示。 |
| DOCX | 提取段落、内嵌图片及邻近上下文。 |
| DOC | 使用 LibreOffice headless 转换为 DOCX。 |
| PDF | 根据文档复杂度在 PyMuPDF 与 MinerU 之间路由。 |
| PNG / JPEG / WebP / TIFF / BMP | 通过 OCR 和视觉模型处理图片证据。 |

HTML/Markdown 文件需与其引用的本地图片资产一同保留。获取远程图片需显式使用
`--allow-remote-assets` 选项。

### 实体链接与审核

BGE-M3 为规范实体检索提供向量。添加实体后，可创建或更新 Neo4j 实体索引：

```bash
prismke rebuild-entity-index --backend neo4j --batch-size 32
```

Web 工作台提供实体、校验、视觉和事实审核队列，审核决定保留审核人、原因、证据和
运行历史。对于上述 CLI 运行目录中的事实审核：

```bash
PRISMKE_RUNTIME_DIR="$PWD/runtime/cli" prismke review RUN_ID \
  --claim-id CLAIM_ID --decision approve
PRISMKE_RUNTIME_DIR="$PWD/runtime/cli" prismke resume RUN_ID
```

### 评测与结果导出

CLI 提供 `prismke twitter2017`、`prismke mnre-v2`、`prismke component-ablation` 和
`prismke agent-progression` 命令组。数据准备、许可、本地数据路径和划分约定见
[数据说明](data/README.md)，基准原始数据需遵循其适用许可获取。

完成的运行可以导出实体、关系、属性、事件、媒体、证据和审核记录。通过 API 下载导出包时，
替换运行 ID 和自己的 API Token：

```bash
mkdir -p runtime/results
curl --fail \
  -H "Authorization: Bearer YOUR_API_TOKEN" \
  "http://127.0.0.1:8000/api/v1/runs/RUN_ID/export" \
  --output runtime/results/run-export.zip
```

只有显式指定 `include_source=true` 才会将源文档加入导出包。图谱变更保留版本历史，
支持通过补偿操作回滚。

## 实验与结果

在 **Twitter-2017** 上评估多模态命名实体识别，在 **MNRE-V2** 上评估多模态关系抽取。
下表数值单位均为百分比，F1 为 **Micro-F1**。MNRE-V2 按正关系计算指标，
`NoRelation` 作为负类。

### 组件消融实验

该实验从 Vanilla 基线出发，逐步加入 Schema 引导和多模态抽取，随后评估 Full PrismKE
配置的表现。

**Twitter-2017**

| 模型 | Precision | Recall | F1 |
| --- | ---: | ---: | ---: |
| Vanilla | 74.58 | 76.24 | 75.40 |
| + Schema Guidance | 75.35 | 76.46 | 75.90 |
| + Multimodal Extraction | 75.95 | 76.68 | 76.32 |
| Full PrismKE | **81.57** | **81.57** | **81.57** |

**MNRE-V2**

| 模型 | Precision | Recall | F1 |
| --- | ---: | ---: | ---: |
| Vanilla | 22.66 | 27.19 | 24.72 |
| + Schema Guidance | 49.66 | 22.97 | 31.41 |
| + Multimodal Extraction | 49.19 | 23.59 | 31.89 |
| Full PrismKE | **58.01** | **40.16** | **47.46** |

Full PrismKE 在 Twitter-2017 和 MNRE-V2 上的 F1 分别达到 **81.57%** 和 **47.46%**，
相对 Vanilla 分别提升 **6.17** 和 **22.74 个百分点**。

### Agent 递进实验

该实验从 Vanilla 基线和单独的抽取 Agent 开始，逐步加入治理及融合/审核阶段，考察各阶段
的增量贡献。下表阶段名称和结果对应这组 Agent 递进实验。

**Twitter-2017**

| 阶段 | Precision | Recall | F1 |
| --- | ---: | ---: | ---: |
| Vanilla | 74.58 | 76.24 | 75.40 |
| Extraction Agent Only | 75.33 | 76.39 | 75.85 |
| + Governance | 76.71 | 75.57 | 76.14 |
| + Fusion/Review | **77.86** | **77.57** | **77.72** |

**MNRE-V2**

| 阶段 | Precision | Recall | F1 |
| --- | ---: | ---: | ---: |
| Vanilla | 22.66 | 27.19 | 24.72 |
| Extraction Agent Only | **49.34** | 23.28 | 31.63 |
| + Governance | 37.25 | **47.03** | 41.57 |
| + Fusion/Review | 46.35 | 43.59 | **44.93** |

融合/审核阶段最终分别达到 **77.72%** 和 **44.93%** 的 F1。在 MNRE-V2 上，治理阶段
达到最高 Recall（**47.03%**）；加入融合/审核后，Precision 从 **37.25%** 提升至
**46.35%**，Recall 从 **47.03%** 变为 **43.59%**，获得该组实验中的最高 F1。

## 致谢

PrismKE 基于以下开源生态构建：
[LangGraph](https://github.com/langchain-ai/langgraph)、
[PyMuPDF](https://github.com/pymupdf/PyMuPDF)、
[MinerU](https://github.com/opendatalab/MinerU)、
[PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR)、
[Neo4j](https://neo4j.com/) 和
[BGE-M3](https://huggingface.co/BAAI/bge-m3)。

项目元数据在 [`pyproject.toml`](pyproject.toml) 中声明采用 Apache License 2.0。
