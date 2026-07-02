# 矿业资料分析平台

当前版本：v0.3.0

矿业资料分析平台是一个面向矿业项目资料管理、地质资料结构化抽取、矿业权公告分析和系统摘要报告生成的本地/自托管 Web 应用。目标是跑通“项目建档 → 上传资料 → 解析文本 → DeepSeek AI 抽取 → 人工修正 → 摘要报告”的工作闭环。

应用**核心只依赖 Python 标准库**（无需 `pip install`），数据全部保存在本地 `data/` 目录，适合在内网或单台服务器上自托管。OCR 为可选扩展（见下），装不装都不影响核心功能。

## 运行环境

- **Python 3.9+**（用到 `str.removeprefix`、`Path.is_relative_to` 等 3.9 特性）
- **poppler-utils 的 `pdftotext`**：文本版 PDF 解析依赖此命令；未安装时 PDF 解析会返回明确提示，不影响其他功能
- **DeepSeek API Key**：地质资料分析、公告分析需要（见“DeepSeek 配置”）
- **天地图令牌**：地图卫星/标准底图需要（见“天地图配置”）

### OCR（可选，扫描版 PDF / 图片）

默认不启用。装了本地 OCR 后，扫描版 PDF（无文本层的页）和图片（`.jpg/.png/.bmp/.tif/.webp` 等）就能识别成文字并进入后续分析。

```bash
# 用运行 app/server.py 的同一个 Python 解释器安装
python3 -m pip install --user -r requirements-ocr.txt
```

- 引擎为 RapidOCR（PP-OCRv4 + ONNX 运行时），模型内置于 wheel，**首次运行无需联网下载**，矿权资料不出本机。
- 依赖 **poppler 的 `pdftoppm`**（把扫描页转成图片）；缺失时 PDF 会回退到 `pdftotext` 并标记「需OCR」。
- **未安装时行为不变**：扫描版 PDF 与图片会被标记为「需OCR」，安装依赖后对该文件点「解析」重新处理即可。
- 单个文档最多 OCR 前 50 页；解析改为后台任务，扫描件较大时点「解析」后状态显示「解析中」，完成后自动刷新。
- headless Linux 服务器若缺 GUI 库，可把依赖里的 `opencv-python` 换成 `opencv-python-headless`。

## 快速启动（本地）

```bash
# macOS / Linux
python app/server.py
```

```powershell
# Windows PowerShell
python app/server.py
```

默认访问地址：`http://127.0.0.1:8765`

环境变量（均可选）：

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `MINING_PLATFORM_HOST` | `127.0.0.1` | 监听地址。服务器部署建议保持回环并由 Nginx 反代；如需直接对外可设 `0.0.0.0`（务必自行加鉴权/防火墙） |
| `MINING_PLATFORM_PORT` | `8765` | 监听端口 |
| `DEEPSEEK_API_KEY` | 空 | DeepSeek API Key（也可在页面设置里填，存到 `data/settings.json`） |
| `DEEPSEEK_MODEL` | `deepseek-v4-flash` | 模型，可选 `deepseek-v4-pro` |
| `DEEPSEEK_BASE_URL` | `https://api.deepseek.com` | API Base URL |
| `TIANDITU_TOKEN` | 空 | 天地图令牌（也可在 `data/settings.json` 填 `tianditu_token`） |
| `ALLOW_RULE_FALLBACK` | 关闭 | 设为 `1` 时，DeepSeek 失败回退到本地正则兜底（精度较低，仅离线/调试用） |

修改端口示例：

```bash
# macOS / Linux
MINING_PLATFORM_PORT=9000 python app/server.py
```

```powershell
# Windows PowerShell
$env:MINING_PLATFORM_PORT=9000
python app/server.py
```

## 服务器部署（Linux + systemd + Nginx）

以下以 Ubuntu/Debian 为例，将应用部署到 `/opt/mining-platform`，由 systemd 守护进程、Nginx 反向代理对外。

### 1. 安装系统依赖

```bash
sudo apt update
sudo apt install -y python3 python3-venv poppler-utils nginx git
```

`poppler-utils` 提供 `pdftotext`（PDF 文本解析必需）。验证：`which pdftotext`。

### 2. 获取代码

```bash
sudo git clone <仓库地址> /opt/mining-platform
cd /opt/mining-platform
```

### 3. 创建虚拟环境（可选但推荐）

应用无第三方依赖，venv 主要用于隔离 Python 版本与后续可能的扩展：

```bash
python3 -m venv .venv
./.venv/bin/python --version   # 确认 3.9+
```

### 4. 配置密钥（环境变量文件）

新建 `/opt/mining-platform/deploy.env`（**不要提交到 git**，建议 `chmod 600`）：

```ini
MINING_PLATFORM_HOST=127.0.0.1
MINING_PLATFORM_PORT=8765
DEEPSEEK_API_KEY=sk-你的DeepSeekKey
DEEPSEEK_MODEL=deepseek-v4-flash
TIANDITU_TOKEN=你的天地图令牌
```

> 也可以不用环境变量，改在 `data/settings.json` 里填 `deepseek_api_key` 和 `tianditu_token`；两者都配置时**环境变量优先**。

### 5. 首次初始化与试运行

首次运行会自动建库（`data/mining_platform.sqlite3`）并创建运行目录：

```bash
set -a && . /opt/mining-platform/deploy.env && set +a
./.venv/bin/python app/server.py
# 看到 "Mining platform running at http://127.0.0.1:8765" 即正常，Ctrl+C 退出
```

数据目录始终位于**代码目录下的 `data/`**（路径基于源码位置，与启动时的工作目录无关），便于定位与备份。

### 6. 配置 systemd 服务

新建 `/etc/systemd/system/mining-platform.service`：

```ini
[Unit]
Description=Mining Analysis Platform
After=network.target

[Service]
Type=simple
User=www-data
Group=www-data
WorkingDirectory=/opt/mining-platform
EnvironmentFile=/opt/mining-platform/deploy.env
ExecStart=/opt/mining-platform/.venv/bin/python app/server.py
Restart=on-failure
RestartSec=3

[Install]
WantedBy=multi-user.target
```

赋予数据目录写权限并启动：

```bash
sudo chown -R www-data:www-data /opt/mining-platform/data
sudo systemctl daemon-reload
sudo systemctl enable --now mining-platform
sudo systemctl status mining-platform        # 查看状态
journalctl -u mining-platform -f             # 跟踪日志
```

> 若日志报找不到 `pdftotext`，确认它在 `/usr/bin` 且 systemd 的 PATH 可达，必要时在 `[Service]` 加 `Environment=PATH=/usr/local/bin:/usr/bin:/bin`。

### 7. 配置 Nginx 反向代理

应用默认只监听 `127.0.0.1`，由 Nginx 对外。新建 `/etc/nginx/sites-available/mining-platform`：

```nginx
server {
    listen 80;
    server_name your.domain.com;

    # 上传上限 200MB，需放宽 Nginx 默认 1MB 限制
    client_max_body_size 210m;

    location / {
        proxy_pass http://127.0.0.1:8765;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        # DeepSeek 长任务/大文件解析，放宽超时
        proxy_read_timeout 600s;
        proxy_send_timeout 600s;
    }
}
```

启用并重载：

```bash
sudo ln -s /etc/nginx/sites-available/mining-platform /etc/nginx/sites-enabled/
sudo nginx -t && sudo systemctl reload nginx
```

### 8. 安全加固（重要）

应用**自身没有登录鉴权**，任何能访问端口的人都可读写全部项目数据。对外暴露前请至少做到其一：

- 仅在内网/VPN 内访问，或用防火墙限制来源 IP；
- 在 Nginx 上加 HTTP Basic Auth：

  ```bash
  sudo apt install -y apache2-utils
  sudo htpasswd -c /etc/nginx/.htpasswd youruser
  ```

  在上面的 `location /` 中加入：

  ```nginx
  auth_basic "Restricted";
  auth_basic_user_file /etc/nginx/.htpasswd;
  ```

- 用 certbot 配置 HTTPS：`sudo apt install certbot python3-certbot-nginx && sudo certbot --nginx -d your.domain.com`。

### 9. 备份与升级

- **备份**：整体复制 `/opt/mining-platform/data/`（含数据库、上传文件、报告、设置、瓦片缓存）。`data/` 已在 `.gitignore` 中，不随仓库更新。
- **升级**：`git pull` 后 `sudo systemctl restart mining-platform`。`init_db()` 会幂等迁移表结构（如本版本新增的 `sort_order` 列），无需手工 SQL。

## DeepSeek 配置

地质资料分析与公告链接分析默认调用 DeepSeek。未配置 API Key 时系统会明确提示先配置，不再默认使用本地规则抽取。

**获取 Key**：登录 DeepSeek 开放平台（`https://platform.deepseek.com`）创建 API Key。

**三种配置方式（优先级：环境变量 > 本地设置文件）**：

1. 环境变量 `DEEPSEEK_API_KEY`（服务器部署推荐，见上文 `deploy.env`）。
2. 页面右上角“DeepSeek设置”填写，保存到 `data/settings.json`（该目录已被 `.gitignore` 排除）。
3. 直接编辑 `data/settings.json` 的 `deepseek_api_key` 字段。

页面设置界面支持：显示 Key 是否已配置及来源（本地/环境变量）、Base URL 一键恢复默认、Key 显示/隐藏与清除本地 Key、“测试连接”按钮（运行分析前验证配置）。

模型：默认 `deepseek-v4-flash`，可选 `deepseek-v4-pro`；默认 Base URL `https://api.deepseek.com`。

离线规则兜底（可选）：设 `ALLOW_RULE_FALLBACK=1` 后，DeepSeek 调用失败会回退到 `app/rules_fallback.py` 的纯正则抽取（不联网、精度较低），默认关闭。

## 天地图配置

地图的卫星影像、标准底图与边界注记通过**服务端代理**天地图瓦片，需配置天地图令牌。

**获取令牌**：在天地图控制台（`https://console.tianditu.gov.cn/`）注册并创建“服务端”类型的应用，拿到 `tk` 令牌。注意天地图对每日调用量有配额限制。

**两种配置方式（优先级：环境变量 > 本地设置文件）**：

1. 环境变量 `TIANDITU_TOKEN`。
2. `data/settings.json` 中的 `tianditu_token` 字段。

该令牌仅供服务端瓦片代理使用，**不会出现在对外的 `/api/settings` 响应中**。未配置且缓存未命中时，瓦片接口返回 503 并给出提示。

**瓦片缓存**：成功获取的瓦片会缓存到 `data/tile_cache/`，相同瓦片不再回源（实测命中比首次回源快约 1000×），既降低延迟也节省天地图配额。缓存可随时整目录删除以释放空间。

## 当前能力

- 项目管理：新建、查看、编辑、整体删除；**支持拖动调整项目顺序**；**删除按钮在每张项目卡片右上角（悬停显示）**
- 新建项目仅需填写项目名称
- PDF/DOCX/图片 上传；DOCX 解析支持段落、表格、页眉页脚、脚注和批注；文本版 PDF 解析依赖 `pdftotext`；扫描版 PDF 与图片可选本地 OCR（RapidOCR，逐页识别，见“运行环境 · OCR”）
- DeepSeek AI 地质资料结构化抽取；同步抽取结构化坐标组（经纬度、度分秒、投影坐标）
- 勘查程度增强抽取（预查/普查/详查/勘探）；矿权有效期、采高范围、矿山条件、水工环条件、选矿工艺等关键字段分组展示
- DeepSeek AI 拍卖/挂牌/协议出让公告结构化分析；动态公告详情页补抓（兼容“页面壳 + JSON 详情”）
- 公告矿山信息回填总览和分析字段（资料优先、用户编辑优先）；公告字段分组展示；逐条风险提取与已保存公告重新分析
- 资源量、风险和字段可编辑；最新保有资源量分级表（探明/控制/推断/合计 + 范围口径）
- GB/T 17766 旧编码映射；资源量多口径识别（总览优先采矿权范围内保有资源量）
- 项目风险预警
- 基于最新采矿权坐标绘制矿区位置、拐点和范围多边形；坐标候选自动筛选；多列表格点序恢复与伪点/离群点过滤
- 地图拖拽、缩放、街道/卫星图层切换；高斯-克吕格投影自动转 WGS84；服务端瓦片代理 + 磁盘缓存
- 公告坐标自动生成后端地图几何；地图页单独 AI 重析坐标（支持用户提示词）
- **Claude 主题界面**；**摘要 HTML 报告改用 Claude 主题、板块顺序对齐平台“总览/分析”流程**
- VS Code SQLite 预览辅助（扩展推荐和表结构/CSV 导出任务）

## 测试

核心纯逻辑（资源量分类、坐标判别、JSON 解析、数据库迁移等）有单元测试，仅用标准库 `unittest`，无需联网：

```bash
python -m unittest discover -s tests -t .
```

## 目录结构

```text
.
├── app/                         # 应用代码
│   ├── static/                  # 前端页面、样式和交互脚本
│   ├── analysis.py              # 地质资料和公告分析流程
│   ├── coordinate_extract.py    # 坐标抽取、打分、筛选与 AI 重析
│   ├── coordinates.py           # 坐标解析、投影转换和地图范围筛选
│   ├── textutil.py              # 通用文本助手（规范化、片段、AI 上下文）
│   ├── db.py                    # SQLite 数据库结构和辅助函数
│   ├── schema.py                # 公告字段列单一来源
│   ├── jobs.py                  # 后台任务线程池与 jobs 表
│   ├── errors.py                # AppError 业务错误类型
│   ├── rules_fallback.py        # 离线规则兜底（opt-in）
│   ├── llm.py                   # DeepSeek API 调用
│   ├── parsers.py               # DOCX/PDF/网页解析
│   ├── reports.py               # 摘要报告生成
│   ├── server.py                # 轻量 Web 服务
│   └── settings.py              # 本地设置读写（含天地图令牌）
├── docs/                        # 需求、大纲和版本化开发文档（…-v0.3.0.md 为最新）
├── tools/                       # 本地辅助工具（sqlite_preview.sh）
├── 源文件/                      # 本地示例资料和公告链接（已 gitignore，不在仓库中）
├── CHANGELOG.md                 # 更新日志
├── README.md                    # 项目说明
└── VERSION                      # 当前版本号
```

运行时会生成 `data/` 目录，保存数据库、上传文件、报告、本地设置和瓦片缓存。该目录不会提交到 GitHub。

## 发布记录

- `v0.0.1`：一期 MVP 初始版本
- `v0.0.2`：DeepSeek 默认抽取、新建/删除项目体验修复、文档结构整理
- `v0.0.3`：DOCX 解析增强、DeepSeek 设置优化、公告深度结构化、矿区地图和 SQLite 预览辅助
- `v0.0.4`：坐标自动抽取、地图交互升级、投影坐标转换、图层切换和忙碌态管理
- `v0.0.5`：DeepSeek 结构化坐标组、最新采矿权范围优先、伪点过滤和多列表格点序修复
- `v0.0.6`：总览和分析字段重构、保有资源量分级表、资源量范围口径识别和 GB/T 17766 编码映射
- `v0.0.7`：工程优化与加固——长任务后台化、SQLite WAL/迁移框架、错误处理与上传限制、Schema 收敛、规则兜底拆分、单元测试和前端按域拆分
- `v0.0.8`：展示结构与字段重组——资料/公告合并为资料源、公告改拍卖信息、分析板块重排、坐标块可复制、新增探矿工作与矿脉分布板块、矿石品质扩展
- `v0.0.9`：公告与坐标可靠性——动态公告详情补抓、公告字段回填、公告坐标后端几何、达州 CGCS2000 坐标修复、地图页 AI 重析坐标
- `v0.1.0`：二次加固——坐标逻辑拆分为 coordinate_extract.py、文本助手收敛到 textutil.py、公告回填判断改用 updated_by、jobs 表清理、公告列表瘦身
- `v0.2.0`：界面与报告 Claude 主题改版、报告板块对齐平台流程；天地图令牌移出源码 + 瓦片磁盘缓存；项目卡片悬停删除按钮与拖动排序；补全服务器部署与配置文档

## 后续升级方向

### 识别与抽取
- ✅ 已接入 RapidOCR（本地）补齐扫描版 PDF 与图片识别；后续可选云 OCR 提升印章/表格识别率
- 超长文档分块送 DeepSeek 再聚合汇总，减少截断与漏抽
- 储量表/工程量表按行列结构化抽取，降低串行文本误判
- 字段抽取结果可溯源：直接链接到原文页/段，点击跳转核对；多次抽取投票标注置信度与冲突

### 报告与输出
- HTML 报告导出为正式 PDF（页眉页脚、目录、分页）
- 报告模板可配置（不同评估目的选不同板块组合）
- 多项目对比报告（资源量、风险、矿种横向对比）
- 资源量表/字段表导出 Excel、Word

### 地图与空间
- 底图源页面化配置与令牌管理（天地图/ESRI/自建瓦片）
- 矿区范围在线编辑（拖动拐点、手绘多边形）并回写
- 范围相交/缓冲分析（与生态红线、相邻矿权叠加预警）
- 坐标系一键切换与导出（CGCS2000/经纬度/KML/GeoJSON）
- 瓦片缓存容量上限与 LRU 清理、按区域预热

### 数据与协作
- 登录鉴权与多用户/多角色（地质、评估、风控视角）
- 操作审计与字段修改历史（谁、何时、原值→新值）
- 项目导入导出（资料、字段、报告打包迁移）
- 项目标签/分类与按矿种、地区、风险等级检索

### 工程与运维
- 迁移 FastAPI/Uvicorn + 正式任务队列，替换标准库 HTTP server
- 文件上传与解析改后台任务（大 PDF 同步阻塞问题）；multipart 流式落盘，避免整体读入内存
- DeepSeek 调用 token/成本记录与配额预警
- 前端改 ES modules，去掉手工 `?v=` 缓存戳与全局作用域
- 提供 Docker 镜像与 docker-compose 一键部署
- 结构化日志、健康监控与错误告警；解析器与端到端流程的自动化测试
