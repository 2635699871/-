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
from apscheduler.schedulers.background import BackgroundScheduler
import daily_digest
import format_assistant
import lit_search

app = FastAPI(title="知源助手")
scheduler = BackgroundScheduler()

BASE = os.path.dirname(__file__)
KB_DIR = os.path.join(BASE, "kb")
CONF = os.path.join(BASE, "config.json")
os.makedirs(KB_DIR, exist_ok=True)


def _active_kb():
    """Get active knowledge base name."""
    p = os.path.join(KB_DIR, "_active.txt")
    if os.path.exists(p):
        with open(p) as f:
            return f.read().strip()
    return "default"


def _set_active(name):
    with open(os.path.join(KB_DIR, "_active.txt"), "w") as f:
        f.write(name)


def _kb_path(name=None):
    return os.path.join(KB_DIR, f"{name or _active_kb()}.json")


def _chat_path():
    return os.path.join(KB_DIR, f"{_active_kb()}_chat.json")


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
def load_kb(name=None):
    p = _kb_path(name)
    if os.path.exists(p):
        with open(p, "r", encoding="utf-8") as f:
            return json.load(f)
    return []


def save_kb(r, name=None):
    with open(_kb_path(name), "w", encoding="utf-8") as f:
        json.dump(r, f, ensure_ascii=False, indent=2)


# ---- chat history ----
def load_history():
    p = _chat_path()
    if os.path.exists(p):
        with open(p, "r", encoding="utf-8") as f:
            return json.load(f)
    return []


def save_history(h):
    h = h[-200:]
    with open(_chat_path(), "w", encoding="utf-8") as f:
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


# ---- KB management ----
@app.get("/api/kb/list")
async def kb_list():
    kbs = []
    for f in os.listdir(KB_DIR):
        if f.endswith(".json") and not f.startswith("_") and "_chat" not in f:
            name = f[:-5]
            kbs.append({"name": name, "chunks": len(load_kb(name))})
    active = _active_kb()
    return {"kbs": kbs, "active": active}


@app.post("/api/kb/create")
async def kb_create(req: dict):
    name = req.get("name", "").strip()
    if not name or not re.match(r"^[\w一-鿿]+$", name):
        return {"ok": False, "error": "名称只能包含中英文数字下划线"}
    if os.path.exists(_kb_path(name)):
        return {"ok": False, "error": "知识库已存在"}
    save_kb([], name)
    return {"ok": True, "name": name}


@app.post("/api/kb/switch")
async def kb_switch(req: dict):
    name = req.get("name", "").strip()
    if not os.path.exists(_kb_path(name)):
        return {"ok": False, "error": "知识库不存在"}
    _set_active(name)
    return {"ok": True, "active": name, "chunks": len(load_kb(name))}


@app.post("/api/kb/delete")
async def kb_delete(req: dict):
    name = req.get("name", "").strip()
    if name == "default":
        return {"ok": False, "error": "不能删除默认知识库"}
    if not os.path.exists(_kb_path(name)):
        return {"ok": False, "error": "知识库不存在"}
    os.remove(_kb_path(name))
    # delete chat history too
    ch = os.path.join(KB_DIR, f"{name}_chat.json")
    if os.path.exists(ch):
        os.remove(ch)
    if _active_kb() == name:
        _set_active("default")
    return {"ok": True}


# ---- daily digest ----
@app.on_event("startup")
def start_scheduler():
    def job():
        try:
            daily_digest.run_daily_digest(client=get_client(), model=get_model())
        except Exception:
            pass

    cfg = load_config().get("daily_digest", {})
    if cfg.get("enabled", False):
        hour = cfg.get("schedule_hour", 8)
        scheduler.add_job(job, "cron", hour=hour, minute=0, id="daily_digest")
    scheduler.start()


@app.on_event("shutdown")
def stop_scheduler():
    scheduler.shutdown(wait=False)


@app.get("/api/digest/config")
async def digest_config_get():
    return load_config().get("daily_digest", {})


@app.post("/api/digest/config")
async def digest_config_set(req: dict):
    cfg = load_config()
    cfg["daily_digest"] = req
    with open(CONF, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    # reschedule
    try:
        scheduler.remove_job("daily_digest")
    except:
        pass
    if req.get("enabled", False):
        hour = req.get("schedule_hour", 8)
        scheduler.add_job(
            lambda: daily_digest.run_daily_digest(client=get_client(), model=get_model()),
            "cron", hour=hour, minute=0, id="daily_digest"
        )
    return {"ok": True}


@app.post("/api/digest/run")
async def digest_run():
    result = daily_digest.run_daily_digest(client=get_client(), model=get_model())
    return result


@app.post("/api/digest/preview")
async def digest_preview():
    """Fetch sources and generate digest without sending email."""
    cfg = load_config().get("daily_digest", {})
    topics = cfg.get("topics", [])
    sources = cfg.get("sources", {})

    raw_parts = []
    if sources.get("github_trending"):
        gh = daily_digest.fetch_github_trending()
        if gh:
            raw_parts.append("## GitHub Trending\n" + "\n".join(f"- {n}: {d}" for n, d, _ in gh))
    if sources.get("baidu_hot"):
        zh = daily_digest.fetch_baidu_hot()
        if zh:
            raw_parts.append("## 百度热搜\n" + "\n".join(f"- {t}" for t, _, _ in zh))
    for rss_url in sources.get("rss", []):
        rss = daily_digest.fetch_rss(rss_url)
        if rss:
            raw_parts.append(f"## RSS: {rss_url}\n" + "\n".join(f"- {t}" for t, _, _ in rss))

    if not raw_parts:
        return {"ok": False, "error": "所有数据源均无返回"}

    digest = daily_digest.generate_digest("\n\n".join(raw_parts), topics, get_client(), get_model())
    return {"ok": True, "digest": digest}


# ---- format assistant ----
@app.get("/api/format/read")
async def format_read(filename: str):
    text, err = format_assistant.read_file(filename)
    if err:
        return {"ok": False, "error": err}
    return {"ok": True, "content": text}


def _get_format_input(req: dict):
    """Parse input: filename takes priority, else use text."""
    fname = req.get("filename", "").strip()
    if fname:
        text, err = format_assistant.read_file(fname)
        if err:
            return None, None, err
        return text, fname, None
    text = req.get("text", "")
    if not text:
        return None, None, "文本为空"
    return text, None, None


@app.post("/api/format/clean")
async def format_clean(req: dict):
    text, fname, err = _get_format_input(req)
    if err:
        return {"ok": False, "error": err}
    result = format_assistant.clean_text(text)
    overwrite = not req.get("save_as_new", False)
    if fname:
        saved = format_assistant.write_file(fname, result, overwrite)
        return {"ok": True, "result": result, "saved_as": saved}
    return {"ok": True, "result": result}


@app.post("/api/format/convert")
async def format_convert(req: dict):
    text, fname, err = _get_format_input(req)
    if err:
        return {"ok": False, "error": err}
    from_fmt = req.get("from", "")
    to_fmt = req.get("to", "")
    result = format_assistant.convert_format(text, from_fmt, to_fmt)
    overwrite = not req.get("save_as_new", False)
    if fname:
        saved = format_assistant.write_file(fname, result, overwrite)
        return {"ok": True, "result": result, "saved_as": saved}
    return {"ok": True, "result": result}


@app.post("/api/format/structure")
async def format_structure(req: dict):
    text, fname, err = _get_format_input(req)
    if err:
        return {"ok": False, "error": err}
    instruction = req.get("instruction", "")
    if not instruction:
        return {"ok": False, "error": "格式指令为空"}
    result = format_assistant.structure_text(text, instruction, get_client(), get_model())
    overwrite = not req.get("save_as_new", False)
    if fname:
        saved = format_assistant.write_file(fname, result, overwrite)
        return {"ok": True, "result": result, "saved_as": saved}
    return {"ok": True, "result": result}


@app.post("/api/format/extract-format")
async def format_extract(req: dict):
    """Analyze a document's formatting and return a description for use as style instruction."""
    text = req.get("text", "").strip()
    if not text:
        return {"ok": False, "error": "文本为空"}
    prompt = f"""分析以下文档的排版格式，用简短的中文描述：

1. 标题层级（几级标题，用什么标记）
2. 段落风格（缩进、间距、对齐）
3. 列表/编号风格
4. 特殊标记（加粗、斜体、代码块等）
5. 整体结构（是否有摘要/正文/结论等分段）

只输出格式描述，不要评价内容。直接给出"请按以下格式排版："开头的指令。

文档内容：
{text[:3000]}"""
    try:
        resp = get_client().chat.completions.create(
            model=get_model(),
            messages=[{"role": "user", "content": prompt}],
            stream=False,
        )
        desc = resp.choices[0].message.content
        return {"ok": True, "format_instruction": desc}
    except Exception as e:
        return {"ok": False, "error": str(e)}


@app.post("/api/format/rename")
async def format_rename(req: dict):
    pattern = req.get("pattern", "")
    replacement = req.get("replacement", "")
    if not pattern:
        return {"ok": False, "error": "正则表达式为空"}
    docs = os.path.join(BASE, "docs")
    return format_assistant.batch_rename(docs, pattern, replacement)


# ---- literature search ----
@app.post("/api/lit/search")
async def lit_search_endpoint(req: dict):
    query = req.get("query", "").strip()
    if not query:
        return {"ok": False, "error": "搜索词为空"}
    sources = req.get("sources", None)  # None = all sources
    max_per = req.get("max", 5)
    all_results = lit_search.search_all(query, sources, max_per)
    formatted = lit_search.format_results(all_results, query)

    # AI summary
    client = get_client()
    model = get_model()
    summary = ""
    if all_results:
        try:
            prompt = f"""你是学术文献分析助手。请基于以下搜索结果，用100字以内概括与"{query}"最相关的3项研究进展，列出关键论文和贡献点。

搜索结果：
{formatted[:3000]}"""
            resp = client.chat.completions.create(
                model=model,
                messages=[{"role": "user", "content": prompt}],
                stream=False,
            )
            summary = resp.choices[0].message.content
        except:
            pass

    return {"ok": True, "results": formatted, "summary": summary, "source_count": {k: len(v) for k, v in all_results.items()}}


@app.post("/api/lit/cite")
async def lit_cite(req: dict):
    title = req.get("title", "")
    authors = req.get("authors", "")
    year = req.get("year", "")
    journal = req.get("journal", "")
    doi = req.get("doi", "")
    style = req.get("style", "gbt7714")
    if not title:
        return {"ok": False, "error": "标题不能为空"}
    citation = lit_search.generate_citation(title, authors, year, journal, doi, style)
    return {"ok": True, "citation": citation, "style": style}


app.mount("/", StaticFiles(directory=os.path.join(BASE, "static"), html=True))

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
