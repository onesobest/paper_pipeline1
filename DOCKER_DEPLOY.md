# Docker 部署说明

这个项目的 Docker 镜像会先构建 `frontend`，再用 Python 后端托管打包后的静态页面和 API。

## 服务器目录

建议上传到服务器：

```bash
/opt/Greenhouse\ Papers/paper_pipeline1
```

或任意你在 1Panel 文件管理器中创建的目录。目录里需要包含项目源码、`Dockerfile`、`docker-compose.yml` 和 `.env`。

## 首次部署

```bash
cp .env.example .env
docker compose up -d --build
```

默认访问地址：

```text
http://服务器IP:5012
```

如果要改外部端口，编辑 `.env`：

```env
PAPER_PIPELINE_PORT=5012
PAPER_PIPELINE_INTERNAL_PORT=8012
```

然后重新启动：

```bash
docker compose up -d
```

## 数据持久化

运行数据会保存在宿主机项目目录的 `data/`：

- `data/uploads/`
- `data/pdfs/`
- `data/paper_metadata/`
- `data/exports/`
- `data/failure_details/`
- `data/paper_pipeline.sqlite3`

升级镜像或重启容器不会删除这些数据。

## 常用命令

```bash
docker compose ps
docker compose logs -f
docker compose restart
docker compose down
docker compose up -d --build
```

## 1Panel 使用方式

1. 在文件管理中进入目标目录，例如 `/opt/Greenhouse Papers/`。
2. 上传项目文件，确保目录内有 `Dockerfile`、`docker-compose.yml`、`.env`。
3. 在 1Panel 的终端进入项目目录。
4. 执行 `docker compose up -d --build`。
5. 在防火墙或安全组放行 `.env` 中的 `PAPER_PIPELINE_PORT`。

当前 `docker-compose.yml` 已加入 1Panel 默认网络：

```yaml
networks:
  default:
    external: true
    name: 1panel-network
```

## 可选功能

默认镜像不安装 Playwright 浏览器依赖，`PAPER_PIPELINE_USE_LIBRARY_FALLBACK` 默认为 `0`。如果后续需要启用渠道 3 的浏览器自动化，建议再单独扩展镜像安装 Playwright 和 Chromium。
