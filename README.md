# paper_pipeline

论文数据处理系统原型。当前已实现 Web 版论文下载入口：上传包含 `doi` 列的 CSV/XLSX 文件，后台按 DOI 批量下载 PDF，页面展示进度、成功/失败状态，并支持成功 PDF 在线预览。

## 功能

- 上传 `.csv` 或 `.xlsx`，自动解析表头为 `doi` 的列
- 上传时选择知识库（疫苗载体、抗原抗体检测）和语言（中文、英文），下载 PDF 会按分类分目录保存
- DOI 去重与基础格式清洗，支持 `https://doi.org/...` 和 `doi:...`
- 后台并发下载 PDF
- SQLite 保存任务、阶段进度、单篇论文最终状态和渠道尝试历史
- 页面轮询展示下载进度、成功数、失败数、损坏数、超时数
- 页面展示 Sci-Hub、PDF 校验、OpenAlex/OA 的独立阶段进度
- 支持可选的渠道 3：用 Playwright 正常浏览器会话打开 DOI/出版社页面，解析 PDF 下载入口
- 支持按渠道重试失败/损坏论文
- 成功下载的 PDF 可在浏览器内预览
- 每次下载任务收尾后自动生成失败详情 Word，集中保存失败、损坏、超时和跳过论文的原因说明
- 下载任务收尾后在独立后台队列中生成论文元数据 Excel；关闭浏览器不会中断任务

## 下载模型

下载任务按阶段流水线执行：

1. `scihub`：渠道 1，尝试为 CSV 中的全部有效 DOI 下载 PDF。
2. `validation`：重新校验已成功 PDF，并核对 PDF DOI/标题身份。
3. `openalex`：渠道 2，只处理渠道 1 和校验后剩余的失败/损坏集合。
4. `library`：渠道 3，可选阶段，只处理渠道 2 后剩余的失败/损坏集合；通过正常浏览器会话访问 DOI/出版社页面，遇到人机验证或访问控制会记录原因，不做验证码绕过。

系统不再执行下载前质量预检。所有有效 DOI 先完成下载尝试；当数据库中不再存在排队或运行中的下载任务后，后台才自动启动新增 PDF 的质量审核。

`paper_items` 保存每篇 DOI 的最终状态；`job_phases` 保存每个阶段的独立进度；`channel_attempts` 保存每篇 DOI 在每个渠道的尝试历史。后续新增渠道 3、渠道 4 时，应继续追加阶段，而不是把不同渠道混在一个状态字段里。

## 启动

先进入项目目录并激活虚拟环境：

```bash
cd /home/ubuntu/50T/LYT/paper_pipeline
source .venv/bin/activate
```

常规启动：

```bash
python web_app.py --host 127.0.0.1 --port 8000
```

然后访问：

```text
http://127.0.0.1:8000
```

如果要让局域网其他机器访问，可以使用：

```bash
python web_app.py --host 0.0.0.0 --port 8000
```

当前推荐的无代理测试启动方式：

```bash
PAPER_PIPELINE_USE_PROXY=0 \
PAPER_PIPELINE_DOWNLOAD_TIMEOUT=20 \
PAPER_PIPELINE_DIRECT_GET_ATTEMPTS=2 \
PAPER_PIPELINE_SCIHUB_MIRROR_LIMIT=5 \
PAPER_PIPELINE_MAX_SCIHUB_URLS=0 \
PAPER_PIPELINE_USE_SCIDOWNL_FALLBACK=0 \
python web_app.py --host 127.0.0.1 --port 8000
```

`PAPER_PIPELINE_USE_SCIDOWNL_FALLBACK=0` 会跳过较慢的 `scidownl` 兜底，只使用直接 GET PDF 链接的快速路径。`PAPER_PIPELINE_MAX_SCIHUB_URLS=0` 表示不截断默认 Sci-Hub 镜像池。程序会记录每个镜像的尝试次数和成功次数：当前镜像成功数为 0 且达到 `PAPER_PIPELINE_SCIHUB_SWITCH_MIN_ATTEMPTS` 后，会自动把下一个镜像作为优先镜像；一旦某个镜像成功数不为 0，后续 DOI 会继续优先使用该镜像，避免频繁切换。

如果某个任务因为服务中断或网络错误停住，可以在页面点击“继续下载”，或调用：

```bash
curl --noproxy '*' -X POST http://127.0.0.1:8000/api/jobs/<job_id>/resume
```

如果需要按渠道重试失败/损坏论文：

```bash
curl --noproxy '*' -X POST http://127.0.0.1:8000/api/jobs/<job_id>/retry/scihub
curl --noproxy '*' -X POST http://127.0.0.1:8000/api/jobs/<job_id>/retry/openalex
curl --noproxy '*' -X POST http://127.0.0.1:8000/api/jobs/<job_id>/retry/library
```

如果需要把所有成功 PDF 打包导出，可以在页面点击“导出成功PDF”。后台会生成 zip，完成后页面显示“下载ZIP”。也可以直接调用 API：

```bash
curl --noproxy '*' -X POST http://127.0.0.1:8000/api/jobs/<job_id>/export/success
curl --noproxy '*' http://127.0.0.1:8000/api/jobs/<job_id>/export/success
curl --noproxy '*' -o success-pdfs.zip http://127.0.0.1:8000/api/exports/<job_id>/success-pdfs.zip
```

压缩包里包含 `manifest.csv`，记录 DOI、数据库 item id、zip 内路径和跳过原因。PDF 本身通常已经压缩过，服务会使用不二次压缩的 zip 存储方式，避免导出一万篇 PDF 时 CPU 开销过高。

## 下载依赖

Web 服务本身只使用 Python 标准库。默认快速下载路径不强制依赖 `scidownl`；只有设置 `PAPER_PIPELINE_USE_SCIDOWNL_FALLBACK=1` 启用兜底下载时，才需要系统里有 `scidownl` 命令。

原始下载脚本依赖的运行环境仍然适用，例如 `scidownl`、代理服务访问权限等。Web 版复用了原脚本里的 Sci-Hub URL 和 IPIDEA 代理获取逻辑：

- `https://www.sci-hub.jp/`
- `https://sci-hub.ru/`
- `https://sci-hub.st/`
- `https://sci-hub.se/`
- `https://sci-hub.wf/`
- `https://sci-hub.ee/`
- `https://sci-hub.shop/`
- `https://sci-hub.mksa.top/`
- `https://sci-hub.ren/`
- `https://sci-hub.red/`
- `https://sci-hub.box/`
- `https://sci-hub.sg/`
- `https://www.sci-hub.st/`
- `https://www.sci-hub.su/`
- `https://www.sci-hub.ru/`
- `https://www.sci-hub.box/`
- `https://www.sci-hub.red/`
- `https://www.sci-hub.in/`
- `https://www.sci-hub.ren/`
- `https://www.sci-hub.ee/`
- `https://www.sci-hub.vg/`
- `https://www.sci-hub.al/`
- `https://www.pismin.com/`
- `https://www.tesble.com/`
- `https://www.wellesu.com/`
- `https://sci-hub.usualwant.com/`
- `https://sci-hub.sidesgame.com/`
- `http://api.proxy.ipidea.io/getProxyIp?...`

可通过环境变量覆盖代理地址模板：

```bash
IPIDEA_PROXY_URL='http://api.proxy.ipidea.io/getProxyIp?num={num}&tag=static_balance&return_type=txt&lb=1&sb=0&flow=1&protocol=http' \
python web_app.py
```

并发数默认是 32，可通过环境变量调整：

```bash
PAPER_PIPELINE_WORKERS=16 \
PAPER_PIPELINE_OPENALEX_WORKERS=16 \
PAPER_PIPELINE_LIBRARY_WORKERS=1 \
python web_app.py
```

PDF 校验默认要求至少 3 页，少于 3 页会标记为“损坏”：

```bash
PAPER_PIPELINE_MIN_VALID_PDF_PAGES=3 python web_app.py
```

下载流程按渠道分阶段执行：先用渠道 1（Sci-Hub）跑完整个任务，再重新校验已成功 PDF；随后把失败和损坏集合交给渠道 2（OpenAlex/OA）补充下载。可以关闭 OA 补充：

```bash
PAPER_PIPELINE_USE_OPENALEX_FALLBACK=0 python web_app.py
```

渠道 2 不是镜像站下载模型，而是开放获取来源聚合：会同时利用 OpenAlex、Unpaywall、Crossref、Semantic Scholar、Europe PMC/PMC OA，以及 DOI 官方落地页暴露的 PDF 链接。对于 CNKI 或非开放获取论文，这些来源可能只返回元数据或完全没有记录。渠道 3 默认不自动执行；安装 Playwright 后可以手动点击“重试渠道 3”，或者启用自动补充：

```bash
python -m pip install playwright
python -m playwright install chromium
PAPER_PIPELINE_USE_LIBRARY_FALLBACK=1 python web_app.py
```

渠道 3 的浏览器会话数据默认放在 `data/browser_profile/`，可以通过环境变量调整：

```bash
PAPER_PIPELINE_BROWSER_PROFILE_DIR=/path/to/profile \
PAPER_PIPELINE_LIBRARY_WORKERS=1 \
python web_app.py
```

服务器如果没有图形界面，无法直接弹出 Chromium 登录页面。可以在本地浏览器完成学校/出版社认证后，用 Cookie-Editor、cookies.txt 等工具导出 cookies，再导入为渠道 3 可用的 Playwright storage state：

```bash
python manage_library_profile.py import-cookies --input /path/to/cookies.json
python manage_library_profile.py status
```

导入结果会保存到：

```text
data/browser_profile/storage_state.json
```

渠道 3 每次运行都会自动加载这个文件里的 cookies。导入后建议先小样本试跑：

```bash
python try_library_channel.py --job-id <job_id> --limit 40 --output-dir data/library_trial/pdfs --csv data/library_trial/results_40.csv
```

如果运行环境有可见图形界面，也可以直接打开持久化 profile 做认证：

```bash
PAPER_PIPELINE_PLAYWRIGHT_HEADLESS=0 python manage_library_profile.py open --url https://doi.org/
```

也可以用逗号分隔的环境变量覆盖 Sci-Hub 域名顺序：

```bash
PAPER_PIPELINE_SCIHUB_URLS='https://www.sci-hub.st/,https://www.sci-hub.ru/' python web_app.py
```

默认不截断 Sci-Hub 镜像池。如果只想尝试前几个域名，可以按需要调整：

```bash
PAPER_PIPELINE_MAX_SCIHUB_URLS=10 python web_app.py
```

自动切换镜像的最小失败尝试次数默认为 3，可以按需要调整：

```bash
PAPER_PIPELINE_SCIHUB_SWITCH_MIN_ATTEMPTS=5 python web_app.py
```

单个 Sci-Hub 域名的下载超时时间默认是 60 秒，可在测试时调小：

```bash
PAPER_PIPELINE_DOWNLOAD_TIMEOUT=20 python web_app.py
```

如果要先不使用代理做连通性测试，可以关闭代理：

```bash
PAPER_PIPELINE_USE_PROXY=0 python web_app.py
```

原始脚本同样支持：

```bash
PAPER_PIPELINE_USE_PROXY=0 python stp2_down_ipidea_multi.py
```

## 第一阶段：论文元数据 Excel

元数据任务运行在服务器后台，不依赖前端页面。后端每次启动都会自动检查历史下载任务：对应 Excel 缺失、处理未完成、有效 PDF 数量变化或 PDF 比 Excel 更新时，自动加入补录队列；新下载任务收尾后也会自动排队。同一时间只处理一个 DOI CSV，单个任务默认使用 4 个论文解析线程并分批提交，避免多个大任务同时占用网络和内存。处理进度、单篇结果和 DOI 元数据缓存保存在 `data/paper_pipeline.sqlite3`，服务重启后会恢复未完成任务。

历史数据按数据库中的原始 DOI CSV 任务批量补录：

```bash
python generate_paper_metadata.py --all
```

只测试一个任务：

```bash
python generate_paper_metadata.py --job-id antigen_antibody_detection_WOS_英文_20260708_1
```

忽略已有断点记录并重新解析：

```bash
python generate_paper_metadata.py --job-id <job_id> --force
```

程序把元数据分成两层：`data/audit_metadata/` 保存所有下载成功、文件真实存在且能正常打开的 PDF 元数据，供质量审核使用；`data/paper_metadata/` 只保存最新审核状态为 `passed` 或 `confirmed_relevant`，且身份不是 `mismatch`/`broken`、PDF 仍真实存在、未进入隔离区的最终收录论文。每个 Excel 固定包含以下 11 列：论文标题、作者、年份、期刊/会议、DOI、文献来源、下载链接、摘要/简短综述、关键词、APA 引用、GB/T 7714 引用。原始 CSV 字段优先，其次使用 Crossref/OpenAlex 元数据，缺失内容再从 PDF 元数据和前几页文本补充；无法可靠确定的内容留空。

可设置 `PAPER_PIPELINE_AUTO_METADATA=0` 关闭全部自动生成，或者设置 `PAPER_PIPELINE_BACKFILL_METADATA_ON_START=0` 只关闭启动时的历史补录；历史批处理命令仍可手动执行。元数据接口的超时、重试、缓存天数和 PDF 解析页数分别由 `PAPER_PIPELINE_METADATA_TIMEOUT`、`PAPER_PIPELINE_METADATA_RETRIES`、`PAPER_PIPELINE_METADATA_CACHE_DAYS` 和 `PAPER_PIPELINE_METADATA_PDF_PAGES` 控制。

## 第二阶段：论文元数据管理页面

现有管理系统左侧增加“下载任务”和“论文元数据”两个菜单，仍使用同一个服务地址和端口。“论文元数据”页面按原始 DOI CSV 展示成功 PDF 数、解析进度、任务状态、完成时间，并支持启动/重新生成及下载 Excel。左侧同时持续展示 `vaccine_vector` 和 `antigen_antibody_detection` 两个知识库的成功 PDF 累计数；该统计直接读取每篇论文的下载成功状态，新 PDF 下载成功后会在页面轮询刷新时自动累加。

## 数据目录

默认运行数据保存在项目下的 `data/`：

- `data/uploads/`：上传的 CSV/XLSX
- `data/audit_metadata/<knowledge_base>/<Chinese|English>/audit_metadata_<DOI-CSV主文件名>.xlsx`：审核临时元数据，保留全部有效下载 PDF 的标题、摘要和关键词等信息，不代表最终收录。
- `data/paper_metadata/<knowledge_base>/<Chinese|English>/paper_metadata_<DOI-CSV主文件名>.xlsx`：最终知识库 Excel，只包含自动审核通过或人工确认保留、PDF 身份无异常且文件仍存在的论文。
- `data/pdfs/疫苗载体/中文/<job_id>/`：疫苗载体中文知识库下载后的 PDF
- `data/pdfs/疫苗载体/英文/<job_id>/`：疫苗载体英文知识库下载后的 PDF
- `data/pdfs/抗原抗体检测/中文/<job_id>/`：抗原抗体检测中文知识库下载后的 PDF
- `data/pdfs/抗原抗体检测/英文/<job_id>/`：抗原抗体检测英文知识库下载后的 PDF
- `data/failure_details/失败详细-<YYYYMMDD>-<序号>.docx`：所有知识库和语言统一保存的失败详情 Word
- `data/paper_pipeline.sqlite3`：任务和 DOI 状态库

可通过 `PAPER_PIPELINE_DATA_DIR` 指定其他目录。

## 测试

```bash
python -m unittest discover -s tests
python -m py_compile web_app.py paper_web/*.py
```

## 后续扩展

- 增加 PDF 到 Markdown 的解析任务
- 增加任务取消、状态导出、失败原因分类统计
- 增加用户配置下载源和代理池
- 接入 FastAPI 或 PostgreSQL 后拆分 API、后台队列、权限和静态资源部署
# 下载后论文质量审核

上传清单中的全部有效 DOI 会直接进入下载渠道，不再根据标题、摘要、关键词或在线元数据提前剔除。
前端“质量审核”页面只保留下载后的论文库审核和问题文件区。每个上传 CSV 对应的下载任务结束后，
后台立即审核该批次；使用“重试失败项”后，也会在重试批次结束时更新该批论文的审核和元数据。

历史审计区顶部的知识库下拉框会同时筛选论文列表、汇总数字和导出的 CSV。
已完成或失败的审核任务提供“仅删除审核记录”和“删除并重新审核”两个独立按钮。两种操作都不会
永久删除 PDF；后一个按钮会按原知识库范围立即创建新审核，并在完成后自动分流三类问题论文。

审核完成后，`manual_review` 自动移入 `data/check/`，`suggested_quarantine` 自动移入
`data/quarantine/`，`identity_mismatch` 自动移入 `data/Identity mismatch/`。以上操作只移动
PDF，不永久删除，并可在前端预览和恢复。页面中的批量按钮用于重试自动分流失败或处理旧审核记录。

每个 CSV 下载批次完成后，该批次审计会在后台自动运行，也可通过前端手动发起完整审核。手动“重新审核全部论文”会一并扫描
`data/pdfs/`、`data/check/`、`data/quarantine/` 和 `data/Identity mismatch/` 中的现存 PDF；已在正确问题目录的论文不会被重复移动。
系统先读取
`data/audit_metadata/` 下已生成的临时 Excel，使用标题、摘要和关键词判断相关性；只有缺少可用
元数据或规则无法定论时，才读取 PDF 全文补充判断。全文分析会排除参考文献，重点检查方法、结果和
结论中的重复核心证据；只在引言或背景中偶然提到相关词不会自动保留。Excel 快速结果的身份状态为 `not_checked`，
表示尚未读取 PDF 正文核对 DOI，不应解释为已经完成 PDF 身份校验。扫描结果写入
`data/paper_pipeline.sqlite3` 的 `audit_jobs` 和 `audit_items` 表。扫描阶段不会删除 PDF；完成判定后
三类问题论文会自动移动到可恢复的问题文件目录：

```text
data/check/
data/quarantine/
data/Identity mismatch/
```

隔离记录保存原始路径，并可在前端恢复。隔离或恢复成功后，后端会自动强制重建该下载任务
对应的元数据 Excel，使正式 PDF 目录、数据库状态和 Excel 内容保持一致。系统不提供永久删除接口。

下载后未通过 DOI/标题身份校验的临时文件不会进入正式成功论文库，而会移到
`data/staging/identity_<状态>/`，供后续排查或其他渠道重试。

相关性规则集中在可编辑配置 `paper_web/quality_rules.json`，判定逻辑位于
`paper_web/quality.py`：

- `strong_positive`：足以自动通过的直接主题短语。
- `required_groups`：每组至少命中一个词，所有组都命中才形成直接主题证据。
- `negative`：没有直接主题证据时可自动剔除的方向；若与核心主题同时命中则转人工。
- `review`：PCR、色谱、质谱等宽泛检索词；下载后的完整全文若没有核心证据则标记为建议隔离。

- `antigen_antibody_detection` 要求抗原/抗体检测、免疫诊断、ELISA、免疫层析、免疫传感等直接证据。
- `vaccine_vector` 收录疫苗递送、病毒/细菌载体、纳米或核酸疫苗递送，也收录普通表达载体、质粒构建、异源表达、重组蛋白、基因治疗载体、疫苗抗原、免疫原性和蛋白设计等甲方确认范围。
- 普通人类医学仅保留检测方法研究；单纯病例、仅测序或仅生物标志物研究判为不相关。
- `material characterization / 材料表征` 按甲方具体“保留”意见，不再单独作为排除证据。
- 完整全文只在一个非方法/结果/讨论/结论段落命中主题时，按“背景引用”建议隔离；全文不完整或只命中宽泛词时仍进入人工复核/OCR。

PDF 标题身份阈值和是否强制畜禽场景可通过 `.env` 中的
`PAPER_PDF_TITLE_*` 和 `PAPER_REQUIRE_LIVESTOCK_CONTEXT` 调整。

### 按 CSV 批次自动审核

后端不再每 60 分钟轮询整个论文库。一个 CSV 下载批次完成后立即创建该 CSV 对应的增量审核任务；
使用“重试失败项”后同样会更新该批次。下载任务继续严格串行，审核任务也按批次串行处理，避免重复
扫描和多个审核任务争抢资源。浏览器只用于查看进度，关闭浏览器不会中断任务；后端 Python 进程或
Docker 容器必须保持运行。

```text
PAPER_PIPELINE_AUDIT_WORKERS=4
PAPER_PIPELINE_AUDIT_BATCH_SIZE=100
PAPER_AUDIT_FULLTEXT_MAX_PAGES=0
PAPER_AUDIT_FULLTEXT_CHAR_LIMIT=500000
PAPER_AUDIT_FULLTEXT_MIN_CHARS=5000
```

`PAPER_AUDIT_FULLTEXT_MAX_PAGES=0` 表示读取全部页面。无法提取足够文字的扫描版 PDF 会进入
“需要OCR”，不会自动建议隔离。审核完成后三类问题论文会自动移动到各自目录，但不执行永久删除。

### 远程 PaddleOCR-VL

普通 `pypdf` 全文提取不足时，历史审计可调用远程 PaddleOCR-VL。接口必须兼容
`POST /layout-parsing`，请求中的 `file` 为 PDF Base64，结果从
`result.layoutParsingResults[].markdown.text` 读取。可用配置：

```text
PAPER_OCR_ENABLED=1
PAPER_OCR_API_URL=http://paddleocr-vl-api:8080/layout-parsing
PAPER_OCR_TIMEOUT=900
PAPER_OCR_WORKERS=4
PAPER_OCR_MAX_PAGES=20
PAPER_OCR_MAX_FILE_MB=80
```

OCR 只处理普通全文提取结果为 `ocr_required` 的 PDF。长论文会抽取首页、正文中段和末页，
最多提交 `PAPER_OCR_MAX_PAGES` 页。结果按 PDF SHA256 缓存在 `data/ocr_cache/`，相同文件
重新审核时不会再次请求远程服务。OCR 不永久删除 PDF；三类问题论文会按状态自动移动并可恢复。

普通 PDF 全文解析提速配置：

```text
PAPER_PDF_PARSE_WORKERS=8
PAPER_FULLTEXT_CACHE_ENABLED=1
```

普通全文由独立进程池解析，避免 `pypdf` 的 CPU 密集型工作被线程并发限制。提取结果压缩
缓存到 `data/fulltext_cache/`；缓存键包含PDF路径、大小、修改时间和解析器版本，PDF变化后
会自动失效。历史 Excel 已经提供标题时，历史库审计也不会再为每篇论文重复请求
Crossref/OpenAlex。
