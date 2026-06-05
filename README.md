# 矿业资料分析平台

当前版本：v0.0.1

一期 MVP 使用 Python 标准库实现轻量 Web 服务，便于先跑通项目管理、资料上传、文本解析、结构化抽取、公告链接分析和摘要导出流程。

## 启动

```powershell
python app/server.py
```

默认访问：

```text
http://127.0.0.1:8765
```

可通过环境变量修改端口：

```powershell
$env:MINING_PLATFORM_PORT=9000
python app/server.py
```

## 当前能力

- 项目 CRUD
- PDF/DOCX 上传
- DOCX 文本解析
- 文本版 PDF 解析（依赖本机 `pdftotext` 命令）
- 扫描版 PDF OCR 状态识别占位
- 地质资料规则抽取占位
- 资源量、风险和字段可编辑
- 公告链接抓取与规则抽取
- 地图数据框架占位
- 摘要 HTML 报告生成

## 后续升级方向

- 接入 DeepSeek/OpenAI-compatible 大模型抽取
- 接入 PaddleOCR/RapidOCR
- 迁移为 FastAPI + 后台任务队列
- 摘要 HTML 报告升级为正式 PDF
- 地图坐标转换与矿区范围渲染
