# paper_pipeline

论文数据处理系统原型。当前已实现 Web 版论文下载入口：上传包含 `doi` 列的 CSV/XLSX 文件，后台按 DOI 批量下载 PDF，页面展示进度、成功/失败状态，并支持成功 PDF 在线预览。

## 功能

- 上传 `.csv` 或 `.xlsx`，自动解析表头为 `doi` 的列
- DOI 去重与基础格式清洗，支持 `https://doi.org/...` 和 `doi:...`
- 后台并发下载 PDF
- SQLite 保存任务、阶段进度、单篇论文最终状态和渠道尝试历史
- 页面轮询展示下载进度、成功数、失败数、损坏数、超时数
- 页面展示 Sci-Hub、PDF 校验、OpenAlex/OA 的独立阶段进度
- 支持可选的渠道 3：用 Playwright 正常浏览器会话打开 DOI/出版社页面，解析 PDF 下载入口
- 支持按渠道重试失败/损坏论文
- 成功下载的 PDF 可在浏览器内预览

## 下载模型

下载任务按阶段流水线执行：

1. `scihub`：渠道 1，尝试为全部 DOI 下载 PDF。
2. `validation`：重新校验已成功 PDF，打不开、缺失或少于 3 页会改为损坏。
3. `openalex`：渠道 2，只处理渠道 1 和校验后剩余的失败/损坏集合。
4. `library`：渠道 3，可选阶段，只处理渠道 2 后剩余的失败/损坏集合；通过正常浏览器会话访问 DOI/出版社页面，遇到人机验证或访问控制会记录原因，不做验证码绕过。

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
PAPER_PIPELINE_DIRECT_GET_ATTEMPTS=1 \
PAPER_PIPELINE_MAX_SCIHUB_URLS=6 \
PAPER_PIPELINE_USE_SCIDOWNL_FALLBACK=0 \
python web_app.py --host 127.0.0.1 --port 8000
```

`PAPER_PIPELINE_USE_SCIDOWNL_FALLBACK=0` 会跳过较慢的 `scidownl` 兜底，只使用直接 GET PDF 链接的快速路径。`PAPER_PIPELINE_MAX_SCIHUB_URLS=6` 表示每篇论文最多尝试前 6 个 Sci-Hub 域名，避免不可下载 DOI 长时间拖住 worker。当前 `https://www.sci-hub.su/` 会被优先尝试。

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
PAPER_PIPELINE_WORKERS=16 python web_app.py
```

PDF 校验默认要求至少 3 页，少于 3 页会标记为“损坏”：

```bash
PAPER_PIPELINE_MIN_VALID_PDF_PAGES=3 python web_app.py
```

下载流程按渠道分阶段执行：先用渠道 1（Sci-Hub）跑完整个任务，再重新校验已成功 PDF；随后把失败和损坏集合交给渠道 2（OpenAlex/OA）补充下载。可以关闭 OA 补充：

```bash
PAPER_PIPELINE_USE_OPENALEX_FALLBACK=0 python web_app.py
```

渠道 2 会同时利用 OpenAlex、Unpaywall、Crossref、Europe PMC/PMC OA 暴露的 PDF 链接。渠道 3 默认不自动执行；安装 Playwright 后可以手动点击“重试渠道 3”，或者启用自动补充：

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

默认最多尝试前 6 个 Sci-Hub 域名，可以按需要调整：

```bash
PAPER_PIPELINE_MAX_SCIHUB_URLS=10 python web_app.py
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

## 数据目录

默认运行数据保存在项目下的 `data/`：

- `data/uploads/`：上传的 CSV/XLSX
- `data/pdfs/<job_id>/`：下载后的 PDF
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
