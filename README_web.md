# Data Agent Web Dashboard

完整的**上传CSV → 自动分析 → 展示结果**工作流。在浏览器中上传你的CSV数据，Data Agent会自动运行归因分析，然后展示给你分角色报告。

## 功能特性

- 📤 **直接上传CSV分析** - 不用命令行，浏览器直接上传CSV，自动运行分析
- 📅 **浏览历史分析结果** - 自动保存所有分析结果，按日期排序，随时回看
- 👥 **分角色报告展示** - 运营/算法/产品各角色报告分标签展示
- 📊 **核心结论置顶** - 执行摘要一目了然
- 🔍 **质量检查展示** - 置信度评分和分析完整性检查
- 🗑️ **删除历史结果** - 不需要的结果一键删除
- 📱 **响应式设计** - 支持桌面和移动端

## 工作流程

```
你上传CSV → 后端自动调用run_agent_team.py → 保存分析结果 → 前端展示报告
```

## 目录结构

```
web/
├── app.py                 # Flask 后端 API（支持CSV上传和分析）
├── templates/
│   └── index.html         # 前端页面
├── requirements.txt       # Python 依赖
├── run_dashboard.sh       # 启动脚本
├── static/
│   └── index.html         # 纯静态版本（不需要后端）
├── outputs/               # 分析结果 JSON 存放目录
└── uploads/               # 上传的 CSV 文件存放目录
```

## 快速开始

### 1. 环境准备

确保你已经设置好 `OPENAI_API_KEY` 环境变量：

```bash
export OPENAI_API_KEY="your-api-key"
export OPENAI_BASE_URL="your-openai-compatible-endpoint"  # 可选
export OPENAI_MODEL="gpt-4o-mini"  # 可选
```

### 2. 启动 dashboard

```bash
cd web
./run_dashboard.sh
# 或者
pip install flask
python app.py
```

默认会在 `http://localhost:5000` 启动服务。

### 3. 使用

1. 打开浏览器访问 `http://localhost:5000`
2. 点击左侧上传你的CSV文件（文件名包含YYYY-MM-DD会自动识别日期）
3. 点击"分析"按钮，等待分析完成
4. 查看分析结果：核心结论 → 分角色报告 → 质量检查

### 环境变量

- `PORT` - 服务端口，默认 `5000`
- `DEBUG` - 是否开启调试模式，默认 `True`

## 使用截图（功能描述）

左侧边栏：
- 顶部：CSV上传区域，选择文件，填写目标日期（自动提取）
- 底部：历史结果列表，点击任意日期加载历史报告

主内容区：
- 顶部：分析完成状态标记和已完成步骤
- 核心结论：执行摘要，高亮展示
- 分角色报告：运营/算法/产品三个标签页切换
- 质量检查：置信度评分、完整性、未完成检查项
- 可展开查看原始JSON数据

## 纯静态版本

如果你只需要浏览本地JSON文件，不需要运行分析，可以使用纯静态版本：

直接在浏览器打开 **[dashboard.html](../dashboard.html)**，然后上传JSON结果文件即可，不需要后端服务器。

## 说明

- 所有上传的CSV和分析结果都保存在服务器端的 `uploads/` 和 `outputs/` 目录
- 支持拖拽上传CSV
- 自动从文件名提取日期（匹配 `YYYY-MM-DD` 格式）
