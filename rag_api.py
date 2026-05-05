from fastapi import FastAPI, UploadFile, File
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from openai import OpenAI
import json
import os
import re
import requests
from bs4 import BeautifulSoup
import urllib.parse

app = FastAPI(title="RAG 问答系统")

BASE = os.path.dirname(__file__)
DATA = os.path.join(BASE, "knowledge_base.json")
CONF = os.path.join(BASE, "config.json")
CHAT = os.path.join(BASE, "chat_history.json")


# ---- config ----
def load_config():
    if os.path.exists(CONF):
        with open(CONF, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}


def get_client():
    c = load_config()
    return OpenAI(api_key=c.get("api_key", "ollama"), base_url=c.get("base_url", "http://localhost:11434/v1"))


def get_model():
    return load_config().get("model", "qwen2.5:1.5b")


# ---- knowledge base ----
def load_kb():
    if os.path.exists(DATA):
        with open(DATA, "r", encoding="utf-8") as f:
            return json.load(f)
    return []


def save_kb(r):
    with open(DATA, "w", encoding="utf-8") as f:
        json.dump(r, f, ensure_ascii=False, indent=2)


# ---- chat history ----
def load_history():
    if os.path.exists(CHAT):
        with open(CHAT, "r", encoding="utf-8") as f:
            return json.load(f)
    return []


def save_history(h):
    h = h[-200:]  # keep last 200 messages
    with open(CHAT, "w", encoding="utf-8") as f:
        json.dump(h, f, ensure_ascii=False, indent=2)


# ---- tokenizer / bm25 ----
def tokenize(text):
    tokens = []
    for m in re.finditer(r"[一-鿿]+|[a-zA-Z]+|\d+", text.lower()):
        w = m.group()
        if re.match(r"[一-鿿]", w):
            for i in range(len(w) - 1):
                tokens.append(w[i : i + 2])
            tokens.append(w)
        else:
            tokens.append(w)
    return tokens


def bm25_score(qt, dt, k1=1.5, b=0.75):
    dl = len(dt)
    if dl == 0:
        return 0.0
    s = 0.0
    for w in qt:
        tf = dt.count(w)
        if tf == 0:
            continue
        s += (tf * (k1 + 1)) / (tf + k1 * (1 - b + b * dl / max(1, dl)))
    return s


def retrieve(query, top_k=3):
    records = load_kb()
    if not records:
        return ""
    qt = tokenize(query)
    scored = [(bm25_score(qt, tokenize(r["content"])), r) for r in records]
    scored = [(s, r) for s, r in scored if s > 0]
    scored.sort(key=lambda x: x[0], reverse=True)
    return "\n\n---\n\n".join(
        f"[来源: {r['source']}]\n{r['content']}" for _, r in scored[:top_k]
    )


def _web_search(query):
    """Try multiple sources: Wikipedia → Bing. Return text or empty string."""
    # 1. Wikipedia API (zh + en)
    try:
        q = urllib.parse.quote(query)
        for lang in ("zh", "en"):
            url = f"https://{lang}.wikipedia.org/w/api.php?action=query&list=search&srsearch={q}&format=json&srlimit=3"
            resp = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=10)
            data = resp.json()
            pages = data.get("query", {}).get("search", [])
            if pages:
                parts = []
                for p in pages[:3]:
                    parts.append(f"[Wikipedia]\n标题: {p['title']}\n{p.get('snippet','').replace('<','<').replace('>','>')}")
                return "\n\n".join(parts)
    except:
        pass

    # 2. Bing search (fallback)
    try:
        resp = requests.get(
            f"https://www.bing.com/search?q={urllib.parse.quote(query)}",
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"},
            timeout=10,
        )
        soup = BeautifulSoup(resp.text, "html.parser")
        items = [li.get_text() for li in soup.select("li.b_algo")[:3]]
        if items:
            return "\n\n".join(items)
    except:
        pass

    return ""


# ---- API ----
@app.post("/api/chat")
async def chat(req: dict):
    query = req.get("query", "").strip()
    if not query:
        return StreamingResponse(iter(["请输入问题"]), media_type="text/plain")

    context = retrieve(query)
    history = load_history()

    # build multi-turn messages
    messages = [{"role": "system", "content": "你是知识问答助手，严格基于参考内容回答，不可编造。回答简洁准确。"}]
    # include last 6 history messages as context
    for h in history[-6:]:
        messages.append(h)

    ctx = context or ""
    # fallback: search web if KB has nothing
    if not ctx:
        ctx = _web_search(query)
    if not ctx:
        ctx = "（未找到相关文档内容，网络搜索也未返回结果）"

    messages.append({"role": "user", "content": f"## 参考内容:\n{ctx}\n\n## 用户问题:\n{query}"})

    # save user message
    history.append({"role": "user", "content": query})

    def generate():
        full = ""
        try:
            cl = get_client()
            resp = cl.chat.completions.create(model=get_model(), messages=messages, stream=True)
            for chunk in resp:
                if chunk.choices[0].delta.content:
                    full += chunk.choices[0].delta.content
                    yield chunk.choices[0].delta.content
        except Exception as e:
            yield f"\n[错误: {e}]"
        finally:
            if full:
                history.append({"role": "assistant", "content": full})
                save_history(history)

    return StreamingResponse(generate(), media_type="text/plain")


@app.post("/api/chat/reset")
async def chat_reset():
    save_history([])
    return {"ok": True}


@app.get("/api/history")
async def get_history():
    return {"history": load_history()}


@app.post("/api/upload")
async def upload(file: UploadFile = File(...)):
    content = await file.read()
    docs = os.path.join(BASE, "docs")
    os.makedirs(docs, exist_ok=True)
    path = os.path.join(docs, file.filename)
    with open(path, "wb") as f:
        f.write(content)

    from chunk_and_store import get_file_chunks
    chunks = get_file_chunks(path)
    records = load_kb()
    for i, ch in enumerate(chunks):
        records.append({"id": f"{file.filename}_{i}", "source": file.filename, "content": ch})
    save_kb(records)
    return {"ok": True, "filename": file.filename, "chunks": len(chunks)}


@app.post("/api/import-url")
async def import_url(req: dict):
    url = req.get("url", "").strip()
    if not url:
        return {"ok": False, "error": "URL 为空"}

    try:
        resp = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=15)
        resp.encoding = resp.apparent_encoding or "utf-8"
        soup = BeautifulSoup(resp.text, "html.parser")
        for tag in soup(["script", "style", "nav", "footer", "header"]):
            tag.decompose()
        text = soup.get_text()
        lines = [l.strip() for l in text.splitlines() if l.strip()]
        text = "\n".join(lines)
    except Exception as e:
        return {"ok": False, "error": str(e)}

    if not text or len(text) < 100:
        return {"ok": False, "error": "提取内容太少，可能页面需要 JS 渲染"}

    # save to docs
    name = re.sub(r"[^\w.]+", "_", url.split("//")[-1].split("/")[0]) or "webpage"
    fname = f"{name}_{len(os.listdir(os.path.join(BASE, 'docs')))}.txt"
    path = os.path.join(BASE, "docs", fname)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)

    from chunk_and_store import get_file_chunks
    chunks = get_file_chunks(path)
    records = load_kb()
    for i, ch in enumerate(chunks):
        records.append({"id": f"{fname}_{i}", "source": url, "content": ch})
    save_kb(records)

    return {"ok": True, "filename": fname, "chunks": len(chunks), "source": url}


@app.get("/api/stats")
async def stats():
    return {"total_chunks": len(load_kb())}


# ---- search ----
@app.post("/api/search")
async def web_search(req: dict):
    q = req.get("query", "").strip()
    if not q:
        return {"ok": False, "results": []}
    text = _web_search(q)
    if text:
        return {"ok": True, "results": [{"title": "", "body": text}]}
    return {"ok": False, "results": [], "error": "所有搜索源均不可用，建议浏览器搜索"}


# ---- doc tools ----
@app.post("/api/tools/convert")
async def convert_doc(file: UploadFile = File(...)):
    content = await file.read()
    fname = file.filename
    docs = os.path.join(BASE, "docs")
    os.makedirs(docs, exist_ok=True)

    if fname.endswith(".docx"):
        from io import BytesIO
        from docx import Document
        doc = Document(BytesIO(content))
        text = "\n".join(p.text for p in doc.paragraphs)
        out = fname.replace(".docx", ".txt")
    elif fname.endswith(".html") or fname.endswith(".htm"):
        soup = BeautifulSoup(content, "html.parser")
        for t in soup(["script", "style"]):
            t.decompose()
        text = soup.get_text()
        lines = [l.strip() for l in text.splitlines() if l.strip()]
        text = "\n".join(lines)
        out = fname.replace(".htm", ".txt").replace(".html", ".txt")
    else:
        return {"ok": False, "error": "仅支持 .docx 和 .html 转换"}
    if not text.strip():
        return {"ok": False, "error": "文档内容为空"}

    path = os.path.join(docs, out)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)

    from chunk_and_store import get_file_chunks
    chunks = get_file_chunks(path)
    records = load_kb()
    for i, ch in enumerate(chunks):
        records.append({"id": f"{out}_{i}", "source": out, "content": ch})
    save_kb(records)
    return {"ok": True, "output": out, "chunks": len(chunks)}


@app.post("/api/tools/merge")
async def merge_docs(req: dict):
    files = req.get("files", [])  # list of filenames in docs/
    if not files:
        return {"ok": False, "error": "请指定要合并的文件列表"}
    docs = os.path.join(BASE, "docs")
    merged = ""
    for fname in files:
        path = os.path.join(docs, fname)
        if not os.path.isfile(path):
            return {"ok": False, "error": f"文件不存在: {fname}"}
        with open(path, "r", encoding="utf-8") as f:
            merged += f"\n## {fname}\n\n{f.read()}\n"

    out = "merged_" + "_".join(re.sub(r"\..+", "", f) for f in files) + ".md"
    path = os.path.join(docs, out)
    with open(path, "w", encoding="utf-8") as f:
        f.write(merged)

    from chunk_and_store import get_file_chunks
    chunks = get_file_chunks(path)
    records = load_kb()
    for i, ch in enumerate(chunks):
        records.append({"id": f"{out}_{i}", "source": out, "content": ch})
    save_kb(records)
    return {"ok": True, "output": out, "chunks": len(chunks), "merged_files": files}


@app.get("/api/tools/organize")
async def organize():
    docs = os.path.join(BASE, "docs")
    if not os.path.exists(docs):
        return {"files": []}
    result = []
    for f in os.listdir(docs):
        path = os.path.join(docs, f)
        if not os.path.isfile(path):
            continue
        st = os.stat(path)
        result.append({"name": f, "size_kb": round(st.st_size / 1024, 1), "modified": st.st_mtime})
    result.sort(key=lambda x: x["modified"], reverse=True)
    return {"files": result}


app.mount("/", StaticFiles(directory=os.path.join(BASE, "static"), html=True))

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
