# 知源助手 · API版

基于 DeepSeek API 的云端版，响应更快。如果你需要完全离线运行，请切换到 [master 分支](https://github.com/yourname/知源助手/tree/master)。

## 快速开始

1. 复制 `config.example.json` 为 `config.json`
2. 填入你的 [DeepSeek API Key](https://platform.deepseek.com)
3. 双击 `2_start.bat` 启动

## 技术架构

```
文档入库 → 切片 → BM25 检索 → DeepSeek API 推理 → SSE 流式输出
```

- **后端**：FastAPI + Python
- **模型**：Ollama + qwen2.5（本地运行）
- **检索**：BM25 混合分词（中文二元组 + 英文单词）
- **前端**：HTML/CSS/JS，PWA 离线可用
- **桌面端**：pywebview 原生窗口封装

## 功能

- 多格式文档导入：PDF / DOCX / HTML / URL / TXT / MD
- 本地检索 + AI 回答，流式输出
- 知识库未命中自动搜索 Wikipedia → Bing
- 多知识库管理，聊天记录按库隔离
- 语音输入、多主题切换
- 桌面端 + 移动端 PWA 双端支持

## 快速开始

### 1. 安装 Python 3.10+

https://www.python.org/downloads/

安装时勾选 "Add Python to PATH"。

### 2. 安装 Ollama

https://ollama.com/download/windows

安装后终端运行：

```bash
ollama pull qwen2.5:1.5b
```

### 3. 安装问答系统

```bash
# 克隆仓库
git clone https://github.com/yourname/rag-qa-system.git
cd rag-qa-system

# 一键安装
双击 1_install.bat
```

或手动安装：

```bash
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
```

复制 `config.example.json` 为 `config.json`，按需修改模型配置。

### 4. 启动

```bash
双击 2_start.bat
```

浏览器自动打开 `localhost:8000`，开始使用。

## 日常使用

- 把文档丢进 `docs/` 文件夹（支持 .md .txt .py .js .html .css .pdf）
- 新增文档后双击 `3_index.bat` 更新索引
- 问题越具体，回答越准确

## 换更大的模型

```bash
ollama pull qwen2.5:7b
```

修改 `config.json` 中 `model` 为 `"qwen2.5:7b"`，重启即可。

## 项目结构

```
├── rag_api.py          # FastAPI 后端
├── chunk_and_store.py   # 文档切片与索引
├── desktop_app.py       # 桌面窗口封装
├── static/              # 前端静态文件 (PWA)
├── docs/                # 文档目录
├── kb/                  # 知识库数据
├── config.json          # 本地配置
└── requirements.txt     # Python 依赖
```

## 常见问题

**Q: 启动时报"虚拟环境不存在"？**  
A: 先运行 `1_install.bat`

**Q: 回答不准确？**  
A: 确保 `docs/` 里有相关文档，运行过 `3_index.bat`

**Q: 完全断网能用吗？**  
A: 能，所有计算都在你电脑上

## License

MIT
