import feedparser
import requests
import json
import os
import smtplib
from email.mime.text import MIMEText
from datetime import datetime

BASE = os.path.dirname(__file__)
CONF = os.path.join(BASE, "config.json")


def _load_digest_config():
    with open(CONF, "r", encoding="utf-8") as f:
        cfg = json.load(f)
    return cfg.get("daily_digest", {})


def fetch_github_trending():
    """Fetch top 10 trending repos this week."""
    try:
        resp = requests.get(
            "https://api.github.com/search/repositories?q=stars:>50&sort=stars&order=desc&per_page=10",
            headers={"User-Agent": "Mozilla/5.0", "Accept": "application/vnd.github+json"},
            timeout=10,
        )
        repos = resp.json().get("items", [])
        return [(r["full_name"], r.get("description", ""), r["html_url"]) for r in repos[:10]]
    except:
        pass
    # fallback: scrape trending page
    try:
        resp = requests.get("https://github.com/trending", headers={"User-Agent": "Mozilla/5.0"}, timeout=10)
        text = resp.text
        results = []
        import re
        # extract repo links from trending page
        for m in re.finditer(r'href="/([^/"]+/[^/"]+)"', text):
            path = m.group(1)
            if not path.startswith(("trending", "login", "settings", "explore")):
                if path not in [r[0] for r in results]:
                    results.append((path, "", f"https://github.com/{path}"))
        return results[:10]
    except:
        return []


def fetch_baidu_hot():
    """Fetch Baidu hot search top 10."""
    try:
        resp = requests.get(
            "https://top.baidu.com/board?tab=realtime",
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"},
            timeout=10,
        )
        import re
        words = re.findall(r'"word"\s*:\s*"([^"]+)"', resp.text)
        seen = []
        results = []
        for w in words:
            if w not in seen:
                seen.append(w)
                link = f"https://www.baidu.com/s?wd={w}"
                results.append((w, "", link))
        return results[:10]
    except:
        return []


def fetch_rss(url):
    """Parse RSS feed, return latest 5 entries."""
    try:
        feed = feedparser.parse(url)
        entries = []
        for e in feed.entries[:5]:
            title = e.get("title", "")
            summary = e.get("summary", e.get("description", ""))
            link = e.get("link", "")
            # strip HTML tags from summary
            import re
            summary = re.sub(r"<[^>]+>", "", summary)[:200]
            entries.append((title, summary, link))
        return entries
    except:
        return []


def generate_digest(raw_data, topics, client, model):
    """Use local LLM to summarize raw data filtered by topics."""
    topics_str = "、".join(topics)
    prompt = f"""你是信息筛选助手。请严格基于以下原始数据，筛选出与 [{topics_str}] 领域相关的内容，生成一份丰富的每日摘要。

要求：
1. 筛选与关注领域相关的内容，每条至少用2-3句话概括核心内容和看点
2. 如果某领域没有相关内容，请注明"今日暂无相关动态"
3. 每个来源下的条目至少5条，内容丰富可放宽到10条
4. 最后给出200-300字的综合趋势分析，指出值得关注的技术动向
5. 用 Markdown 格式输出，标题为"AI 每日摘要 {datetime.now().strftime('%Y-%m-%d')}"
6. 每条前标注来源标签，如[GitHub Trending]、[百度热搜]等

原始数据：
{raw_data[:6000]}"""

    try:
        resp = client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": prompt}],
            stream=False,
        )
        return resp.choices[0].message.content
    except Exception as e:
        return f"[摘要生成失败: {e}]\n\n## 原始数据\n{raw_data[:3000]}"


def format_html(digest_md):
    """Wrap markdown digest into HTML email body."""
    # simple conversion
    lines = digest_md.split("\n")
    html_lines = ['<div style="font-family: sans-serif; max-width: 640px; margin: 0 auto; padding: 20px;">']
    for line in lines:
        if line.startswith("## "):
            html_lines.append(f'<h2 style="color:#1a1a1a;">{line[3:]}</h2>')
        elif line.startswith("### "):
            html_lines.append(f'<h3 style="color:#333;">{line[4:]}</h3>')
        elif line.startswith("- "):
            html_lines.append(f'<li style="margin:4px 0;">{line[2:]}</li>')
        elif line.strip():
            html_lines.append(f'<p style="line-height:1.7;">{line}</p>')
        else:
            html_lines.append("<br>")
    html_lines.append("</div>")
    return "\n".join(html_lines)


def send_email(email_cfg, html_content):
    """Send HTML email via SMTP."""
    msg = MIMEText(html_content, "html", "utf-8")
    msg["Subject"] = f"AI 每日摘要 - {datetime.now().strftime('%Y-%m-%d')}"
    msg["From"] = email_cfg["sender"]
    msg["To"] = email_cfg["receiver"]

    try:
        with smtplib.SMTP_SSL(email_cfg["smtp_host"], email_cfg["smtp_port"]) as srv:
            srv.login(email_cfg["sender"], email_cfg["password"])
            srv.sendmail(email_cfg["sender"], [email_cfg["receiver"]], msg.as_string())
        return True, ""
    except Exception as e:
        return False, str(e)


def run_daily_digest(client=None, model=None):
    """Main entry: fetch + summarize + send.
    client and model are injected by the API layer to avoid circular import."""
    cfg = _load_digest_config()
    if not cfg.get("enabled", False):
        return {"ok": False, "error": "日报功能未启用"}

    topics = cfg.get("topics", [])
    sources = cfg.get("sources", {})
    email_cfg = cfg.get("email", {})

    if not email_cfg.get("password"):
        return {"ok": False, "error": "未配置邮箱密码"}

    # fetch
    raw_parts = []
    if sources.get("github_trending"):
        gh = fetch_github_trending()
        if gh:
            raw_parts.append("## GitHub Trending\n" + "\n".join(f"- {n}: {d}" for n, d, _ in gh))
    if sources.get("baidu_hot"):
        zh = fetch_baidu_hot()
        if zh:
            raw_parts.append("## 知乎热榜\n" + "\n".join(f"- {t}" for t, _, _ in zh))
    for rss_url in sources.get("rss", []):
        rss = fetch_rss(rss_url)
        if rss:
            raw_parts.append(f"## RSS: {rss_url}\n" + "\n".join(f"- {t}" for t, _, _ in rss))

    if not raw_parts:
        return {"ok": False, "error": "所有数据源均无返回"}

    raw_text = "\n\n".join(raw_parts)

    if client is None or model is None:
        from openai import OpenAI
        c = _load_digest_config()
        # read full config for base_url
        with open(CONF, "r", encoding="utf-8") as f:
            full = json.load(f)
        client = OpenAI(api_key=full.get("api_key", "ollama"), base_url=full.get("base_url", "http://localhost:11434/v1"))
        model = full.get("model", "qwen2.5:1.5b")
    digest = generate_digest(raw_text, topics, client, model)

    # send
    html = format_html(digest)
    ok, err = send_email(email_cfg, html)
    if not ok:
        return {"ok": False, "error": f"邮件发送失败: {err}", "digest": digest}

    return {"ok": True, "digest": digest}
