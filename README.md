# 矿业资料分析平台

当前版本：v0.0.5

矿业资料分析平台是一个面向矿业项目资料管理、地质资料结构化抽取、矿业权公告分析和系统摘要报告生成的本地 Web 应用。一期目标是先跑通“项目建档 → 上传资料 → 解析文本 → DeepSeek AI 抽取 → 人工修正 → 摘要报告”的工作闭环。

## 快速启动

```powershell
python app/server.py
```

默认访问地址：

```text
http://127.0.0.1:8765
```

修改端口：

```powershell
$env:MINING_PLATFORM_PORT=9000
python app/server.py
```

## DeepSeek 配置

页面右上角点击“DeepSeek设置”，填写 API Key 后保存。配置保存到 `data/settings.json`，该目录已被 `.gitignore` 排除，不会提交到 GitHub。

设置界面支持：

- 显示当前 Key 是否已配置，以及 Key 来源是本地配置还是环境变量
- API Base URL 一键恢复默认值
- API Key 显示/隐藏和清除本地 Key
- “测试连接”按钮，用于在运行分析前验证 DeepSeek 配置是否可用

也可以使用环境变量：

```powershell
$env:DEEPSEEK_API_KEY="你的 API Key"
$env:DEEPSEEK_MODEL="deepseek-v4-flash"
python app/server.py
```

模型配置：

- 默认：`deepseek-v4-flash`
- 可选：`deepseek-v4-pro`
- 默认 API Base URL：`https://api.deepseek.com`

说明：当前地质资料分析和公告链接分析默认调用 DeepSeek。未配置 API Key 时，系统会明确提示先配置，不再默认使用本地规则抽取。

## 当前能力

- 项目管理：新建、查看、编辑、整体删除
- 新建项目仅需填写项目名称
- PDF/DOCX 上传
- DOCX 文本解析，支持段落、表格、页眉页脚、脚注和批注文本抽取
- 文本版 PDF 解析，依赖本机 `pdftotext`
- 扫描版 PDF OCR 状态识别占位
- DeepSeek AI 地质资料结构化抽取
- DeepSeek AI 同步抽取结构化坐标组，支持经纬度、度分秒和投影坐标
- DeepSeek AI 拍卖/挂牌/协议出让公告结构化分析
- 公告字段分组展示：标的与矿权、交易条件、时间节点、资格手续、风险责任
- 公告逐条风险提取和已保存公告重新分析
- 资源量、风险和字段可编辑
- 项目风险预警
- 基于最新采矿权坐标绘制矿区位置、拐点和范围多边形
- 坐标候选自动筛选：优先当前/最新采矿权范围，过滤历史范围、探矿权范围和资源量估算范围
- 地图拖拽、缩放、街道/卫星图层切换
- 高斯-克吕格投影坐标自动转为 WGS84 经纬度
- 多列表格坐标点序恢复和伪点/离群点过滤
- 摘要 HTML 报告生成
- VS Code SQLite 预览辅助：扩展推荐和表结构/CSV 导出任务

## 目录结构

```text
.
├── app/                         # 应用代码
│   ├── static/                  # 前端页面、样式和交互脚本
│   ├── analysis.py              # 地质资料和公告分析流程
│   ├── coordinates.py           # 坐标解析、投影转换和地图范围筛选
│   ├── db.py                    # SQLite 数据库结构和辅助函数
│   ├── llm.py                   # DeepSeek API 调用
│   ├── parsers.py               # DOCX/PDF/网页解析
│   ├── reports.py               # 摘要报告生成
│   ├── server.py                # 轻量 Web 服务
│   └── settings.py              # 本地设置读写
├── docs/                        # 需求、大纲和版本化开发文档
│   ├── 开发需求.md
│   ├── 矿业勘探资料分析大纲.md
│   ├── 矿业资料分析平台开发文档-v0.0.1.md
│   ├── 矿业资料分析平台开发文档-v0.0.2.md
│   ├── 矿业资料分析平台开发文档-v0.0.3.md
│   └── 矿业资料分析平台开发文档-v0.0.5.md
├── tools/                       # 本地辅助工具
│   └── sqlite_preview.sh
├── 源文件/                      # 示例资料和公告链接
├── CHANGELOG.md                 # 更新日志
├── README.md                    # 项目说明
└── VERSION                      # 当前版本号
```

运行时会生成 `data/` 目录，用于保存数据库、上传文件、报告和本地设置。该目录不会提交到 GitHub。

## 发布记录

- `v0.0.1`：一期 MVP 初始版本
- `v0.0.2`：DeepSeek 默认抽取、新建/删除项目体验修复、文档结构整理
- `v0.0.3`：DOCX 解析增强、DeepSeek 设置优化、公告深度结构化、矿区地图和 SQLite 预览辅助
- `v0.0.4`：坐标自动抽取、地图交互升级、投影坐标转换、图层切换和忙碌态管理
- `v0.0.5`：DeepSeek 结构化坐标组、最新采矿权范围优先、伪点过滤和多列表格点序修复

## 后续升级方向

- 接入 PaddleOCR/RapidOCR，完善扫描版 PDF 识别
- 迁移为 FastAPI + 后台任务队列
- 摘要 HTML 报告升级为正式 PDF
- 地图交互增强：底图源配置、范围编辑和导出
- 对 DeepSeek 长文档分析增加分块汇总和成本记录
