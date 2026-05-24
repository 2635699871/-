import re
import json
import csv
import os
from io import StringIO

BASE = os.path.dirname(__file__)
DOCS = os.path.join(BASE, "docs")


def read_file(filename):
    """Read file content from docs/."""
    path = os.path.join(DOCS, filename)
    if not os.path.isfile(path):
        return None, "文件不存在"
    try:
        with open(path, "r", encoding="utf-8") as f:
            return f.read(), None
    except Exception as e:
        return None, str(e)


def write_file(filename, content, overwrite=True):
    """Write content to docs/. If overwrite=False, create a new file with _processed suffix."""
    if not overwrite:
        base, ext = os.path.splitext(filename)
        filename = f"{base}_processed{ext}"
    path = os.path.join(DOCS, filename)
    os.makedirs(DOCS, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)
    return filename


def clean_text(text):
    """Remove extra whitespace, fix punctuation, normalize line breaks."""
    # remove excessive blank lines (keep max 1)
    text = re.sub(r"\n{3,}", "\n\n", text)
    # remove trailing spaces
    text = re.sub(r"[ \t]+$", "", text, flags=re.MULTILINE)
    # unify Chinese/English punctuation spacing
    text = re.sub(r"([a-zA-Z0-9])([，。！？；：、])", r"\1 \2", text)
    text = re.sub(r"([，。！？；：、])([a-zA-Z0-9])", r"\1 \2", text)
    # full-width to half-width for common symbols
    text = text.replace("　", " ")
    return text.strip()


def convert_format(text, from_fmt, to_fmt):
    """Convert text between formats using Python (no AI)."""
    result = ""
    if from_fmt == "json" and to_fmt == "csv":
        try:
            data = json.loads(text)
            if isinstance(data, list) and data:
                out = StringIO()
                w = csv.DictWriter(out, fieldnames=data[0].keys())
                w.writeheader()
                w.writerows(data)
                result = out.getvalue().strip()
            elif isinstance(data, dict):
                out = StringIO()
                w = csv.DictWriter(out, fieldnames=data.keys())
                w.writeheader()
                w.writerow(data)
                result = out.getvalue().strip()
            else:
                result = text
        except:
            result = "[错误] JSON 解析失败"
    elif from_fmt == "csv" and to_fmt == "json":
        try:
            reader = csv.DictReader(StringIO(text))
            result = json.dumps([r for r in reader], ensure_ascii=False, indent=2)
        except:
            result = "[错误] CSV 解析失败"
    elif from_fmt == "md" and to_fmt == "html":
        lines = text.split("\n")
        out = []
        in_code = False
        for line in lines:
            if line.startswith("```"):
                in_code = not in_code
                out.append("<pre><code>" if in_code else "</code></pre>")
                continue
            if in_code:
                out.append(line)
                continue
            if line.startswith("### "):
                out.append(f"<h3>{line[4:]}</h3>")
            elif line.startswith("## "):
                out.append(f"<h2>{line[3:]}</h2>")
            elif line.startswith("# "):
                out.append(f"<h1>{line[2:]}</h1>")
            elif line.startswith("- "):
                out.append(f"<li>{line[2:]}</li>")
            elif re.match(r"^\d+\.\s", line):
                out.append(f"<li>{re.sub(r'^\d+\.\s', '', line)}</li>")
            elif re.match(r"^\*\*(.+)\*\*$", line):
                out.append(f"<strong>{line[2:-2]}</strong>")
            elif line.strip():
                out.append(f"<p>{line}</p>")
            else:
                out.append("<br>")
        result = "\n".join(out)
    elif from_fmt == "html" and to_fmt == "md":
        # basic html → markdown
        result = text
        result = re.sub(r"<h1>(.+?)</h1>", r"# \1", result, flags=re.I)
        result = re.sub(r"<h2>(.+?)</h2>", r"## \1", result, flags=re.I)
        result = re.sub(r"<h3>(.+?)</h3>", r"### \1", result, flags=re.I)
        result = re.sub(r"<li>(.+?)</li>", r"- \1", result, flags=re.I)
        result = re.sub(r"<p>(.+?)</p>", r"\1\n", result, flags=re.I)
        result = re.sub(r"<br\s*/?>", "\n", result, flags=re.I)
        result = re.sub(r"<[^>]+>", "", result)
        result = clean_text(result)
    else:
        result = text  # no conversion, pass through
    return result


def structure_text(text, instruction, client, model):
    """Use LLM to restructure text according to user's instruction."""
    prompt = f"""你是文档格式化助手。请根据用户指令将下面的文本重新排版。

## 用户指令：
{instruction}

## 要求：
- 严格按指令执行，不添加额外内容
- 返回处理后的纯文本，不要解释你做了什么
- 保持原文的核心信息不丢失

## 原始文本：
{text[:4000]}"""

    try:
        resp = client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": prompt}],
            stream=False,
        )
        return resp.choices[0].message.content
    except Exception as e:
        return f"[AI 处理失败: {e}]\n\n{text}"


def batch_rename(docs_dir, pattern, replacement):
    """Batch rename files in docs/ by regex pattern."""
    if not os.path.isdir(docs_dir):
        return {"ok": False, "error": "docs 目录不存在"}
    renamed = []
    for fname in os.listdir(docs_dir):
        path = os.path.join(docs_dir, fname)
        if not os.path.isfile(path):
            continue
        new_name = re.sub(pattern, replacement, fname)
        if new_name != fname:
            new_path = os.path.join(docs_dir, new_name)
            if os.path.exists(new_path):
                renamed.append({"old": fname, "new": new_name, "status": "跳过（已存在）"})
            else:
                os.rename(path, new_path)
                renamed.append({"old": fname, "new": new_name, "status": "成功"})
    if not renamed:
        return {"ok": True, "message": "没有文件匹配重命名规则", "items": []}
    return {"ok": True, "items": renamed}
