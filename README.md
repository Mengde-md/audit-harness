# Audit Harness 审计工作台

Python 3.11+ / FastAPI 后端及中文网页，支持完整项目审计、变更审计、接口验收、步骤跟踪与报告/制品查看。

## 本地运行

在 Python 3.11 的独立虚拟环境中安装依赖：

    python -m pip install -c requirements-linux.lock -e '.[dev]'

将 `.env.example` 复制为本地 `.env`。需要真实模型时，在本地填写 `LLM_API_KEY` 和对应的 `LLM_BASE_URL`、`LLM_MODEL`。配置站点访问时设置 `APP_ACCESS_CODE`，需要跨重启保留登录会话时设置独立的 `APP_SESSION_SECRET`。

    python -m uvicorn app.main:app --host 127.0.0.1 --port 8080

浏览器打开 `http://127.0.0.1:8080`。设置访问码后，服务端校验访问码并签发有效期为 8 小时的 HttpOnly Cookie，到期后需重新输入访问码。使用多个工作进程或实例时，应通过私有环境配置为它们设置相同的 `APP_SESSION_SECRET`。留空时，各进程会生成自己的随机签名密钥，请求切换到其他进程时可能需要重新登录。

## 用命令行查看报告

提交审计前，请明确指定 `--repo`。要审计当前目录可写 `--repo .`，空字符串或全空格会被拒绝。使用 `--mode change` 时，同时提供 `--base-commit` 和 `--patch-file`，例如 `--base-commit main --patch-file changes.patch`。全量模式请省略这两个参数。

在本机 8080 端口运行未启用站点访问码的开发实例时，可从仓库根目录使用项目虚拟环境的 Python 查询报告。将示例中的 `AUDIT_ID` 替换为实际审计 ID。已启用访问码的实例可在网页登录后查看报告。

    python -m app.cli.main report --server http://127.0.0.1:8080 --audit-id AUDIT_ID

加上 `--json` 可输出完整的结构化报告，`--path-only` 可打印服务端保存的报告路径，优先选择 Markdown，其次选择 JSON。路径指向服务端文件系统。同时传入两个选项时，`--json` 优先。

多次查询同一服务时，可将 `AUDIT_HARNESS_SERVER` 设为服务地址。单次运行时指定 `--server` 可覆盖该环境变量。省略 `--server` 且环境变量未设置或为空时，命令行连接 `http://127.0.0.1:8000`。

脚本等待已有任务时，可运行 `python -m app.cli.main watch --server http://127.0.0.1:8080 --audit-id AUDIT_ID --json`。命令结束时，标准输出中的 JSON 包含最终 `status`。`passed`、`failed`、`error` 和 `cancelled` 都会结束等待并返回退出码 `0`，脚本应读取 `status` 判断审计是否通过。`watch` 默认每次查询后等待 3 秒，等待时限为 1800 秒。可用 `--interval` 和 `--timeout` 调整，两者单位均为秒。时限在发起下一次查询前检查，已经发出的请求会先结束。等待超时返回退出码 `4`，可用同一任务 ID 再次查询。

脚本调用 CLI 时，请先检查退出码，再解析 `--json` 的标准输出。错误信息写入标准错误。退出码 `1` 可表示服务返回了非零业务码，`2` 表示参数或输入文件有误，`3` 表示 HTTP 请求失败或响应格式异常。例如 HTTP 404 对应退出码 `3`，而 HTTP 200 携带非零业务码时返回 `1`。

## 离线测试

安装开发依赖后，使用 `python -m pytest -q` 运行完整测试套件。测试使用模拟模型和沙箱调用，以及临时数据库。开发机无需启动 Docker、提供模型密钥或准备数据库服务即可运行这套测试。GitHub Actions 使用同一份依赖锁定文件和 pytest 命令。

只验证模型接口或日志截断时，可运行 `python -m pytest -q tests/test_openai_compatible_provider.py tests/test_process.py`。

## 审计执行条件

完整审计需要可访问的 Docker 守护进程及 `audit-harness/python-basic:3.10`、`:3.11`、`:3.12` 沙箱镜像。`scripts/build-python-sandbox-images.sh` 构建基础镜像。生产审计使用镜像预装的依赖，额外依赖由部署者加入镜像。本地开发可以构建派生依赖镜像。项目检查和验收使用隔离网络，并设置 CPU、内存、进程数及容器权限限制。

生产环境设 `APP_ENV=production`，必须配置 `APP_ACCESS_CODE`。网页支持 GitHub、GitLab、Gitee 的公开 HTTPS 仓库；禁用服务器本地路径、凭据 URL、重定向、链接文件和越界配置读取。创建远程审计时须填写服务启动命令与端口，变更审计须填写十六进制提交 SHA 及 unified diff 补丁。Python 是当前支持的被审语言。

`GET /api/site-info` 在登录后返回实际沙箱状态。沙箱不可用时，页面明确提示且 API 返回 503，不创建不可执行的审计任务。真实模型通过 OpenAI 兼容接口进行文档解析与补丁审查；被审项目的 mock/disabled 参数控制验收中的模型请求。

## 部署与配置隔离

用服务进程的环境变量或私有环境文件提供模型密钥、访问码、会话签名密钥和数据库连接。示例配置中的凭据留空，默认关闭请求、响应和模型正文日志。本地环境文件、数据库、审计制品、缓存、日志和专用运维脚本由忽略规则排除。

`MAX_LOG_CHARS` 限制审计和验收步骤保存的标准输出、标准错误的末尾字符数，两路各自计算，默认为 12000。设为 `0` 时，这两个字段保留空文本。

`LOG_BODY_MAX_CHARS` 控制已启用的请求、响应及模型正文日志所保留的内容长度。设为 `0` 时省略正文，仍保留请求状态、耗时等日志字段。调整该值不影响步骤输出的保存上限。

通用发布脚本 `deploy/package-release.py <版本>` 可将预先下载的 Linux 依赖与源码打包，启动入口为 `deploy/start.sh`。部署时根据目标环境配置服务账号、环境变量、反向代理和 Docker 沙箱。
