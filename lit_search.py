import requests
import urllib.parse
from bs4 import BeautifulSoup


def search_arxiv(query, max_results=5):
    """Search arXiv API. Returns list of (title, authors, year, link, abstract)."""
    try:
        q = urllib.parse.quote(query)
        url = f"http://export.arxiv.org/api/query?search_query=all:{q}&start=0&max_results={max_results}"
        resp = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=15)
        soup = BeautifulSoup(resp.text, "xml")
        results = []
        for entry in soup.find_all("entry"):
            title = (entry.find("title") or "").text.strip().replace("\n", " ")
            authors = [a.text.strip() for a in entry.find_all("author")[:3]]
            year = (entry.find("published") or "").text.strip()[:4]
            link = (entry.find("id") or "").text.strip()
            abstract = ((entry.find("summary") or "").text.strip()[:300] + "...") if entry.find("summary") else ""
            results.append((title, ", ".join(authors), year, link, abstract))
        return results
    except:
        return []


def search_semantic_scholar(query, max_results=5):
    """Search Semantic Scholar API. Returns list of (title, authors, year, link, abstract)."""
    try:
        q = urllib.parse.quote(query)
        url = f"https://api.semanticscholar.org/graph/v1/paper/search?query={q}&limit={max_results}&fields=title,authors,year,url,abstract"
        resp = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=10)
        data = resp.json()
        results = []
        for p in data.get("data", []):
            title = p.get("title", "")
            authors = ", ".join(a.get("name", "") for a in (p.get("authors") or [])[:3])
            year = str(p.get("year", ""))
            link = p.get("url", "")
            abstract = (p.get("abstract") or "")[:300]
            results.append((title, authors, year, link, abstract))
        return results
    except:
        return []


def search_cnki(query, max_results=5):
    """Search CNKI (知网) by scraping the search page."""
    try:
        q = urllib.parse.quote(query)
        url = f"https://search.cnki.net/Search/Result?content={q}&type=journal"
        resp = requests.get(url, headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            "Referer": "https://www.cnki.net/",
        }, timeout=15)
        soup = BeautifulSoup(resp.text, "html.parser")
        results = []
        for item in soup.select(".result-item")[:max_results]:
            title_el = item.select_one(".result-title a")
            title = title_el.text.strip() if title_el else ""
            link = title_el.get("href", "") if title_el else ""
            if link and not link.startswith("http"):
                link = "https://search.cnki.net" + link
            author_el = item.select_one(".result-author")
            authors = author_el.text.strip() if author_el else ""
            source_el = item.select_one(".result-source")
            source = source_el.text.strip() if source_el else ""
            year = ""
            import re
            m = re.search(r"(\d{4})", source)
            if m:
                year = m.group(1)
            abstract_el = item.select_one(".result-abstract")
            abstract = (abstract_el.text.strip()[:300]) if abstract_el else ""
            results.append((title, authors, year, link, abstract))
        return results
    except:
        return []


def search_all(query, sources=None, max_per_source=5):
    """Search across all enabled sources. Returns dict source->results."""
    if sources is None:
        sources = {"arxiv": True, "semantic_scholar": True, "cnki": True}

    all_results = {}
    if sources.get("arxiv"):
        r = search_arxiv(query, max_per_source)
        if r:
            all_results["arXiv"] = r
    if sources.get("semantic_scholar"):
        r = search_semantic_scholar(query, max_per_source)
        if r:
            all_results["Semantic Scholar"] = r
    if sources.get("cnki"):
        r = search_cnki(query, max_per_source)
        if r:
            all_results["知网"] = r

    return all_results


def format_results(all_results, query):
    """Format search results into readable markdown."""
    if not all_results:
        return f'## 搜索结果: "{query}"\n\n未找到相关文献。'

    lines = [f'## 搜索结果: "{query}"\n']
    for source, papers in all_results.items():
        lines.append(f"**来源: {source}**")
        for i, (title, authors, year, link, abstract) in enumerate(papers, 1):
            author_str = f" — {authors}" if authors else ""
            year_str = f" ({year})" if year else ""
            link_str = f"[链接]({link})" if link else ""
            lines.append(f"{i}. **{title}**{author_str}{year_str} {link_str}")
            if abstract and abstract != "...":
                lines.append(f"   > {abstract}")
            lines.append("")
        lines.append("")
    return "\n".join(lines)


def generate_citation(title, authors, year, journal, doi, style="gbt7714"):
    """Generate a formatted citation in various styles."""
    if style == "gbt7714":
        # GB/T 7714-2015 期刊格式
        author_str = authors.replace(",", ";") if authors else ""
        parts = [author_str + "." if author_str else "",
                 title + "[J]." if title else "",
                 journal + "," if journal else "",
                 year + "." if year else "",
                 f"DOI: {doi}." if doi else ""]
        return " ".join(p for p in parts if p)
    elif style == "apa":
        author_str = authors.replace(",", ", ") if authors else ""
        parts = [author_str + f" ({year})." if author_str and year else "",
                 title + "." if title else "",
                 journal + "." if journal else "",
                 f"https://doi.org/{doi}" if doi else ""]
        return " ".join(p for p in parts if p)
    elif style == "mla":
        author_str = authors.split(",")[0].strip() + " et al." if "," in (authors or "") else authors
        parts = [author_str + f'. "{title}."' if author_str and title else "",
                 journal + "," if journal else "",
                 year + "." if year else "",
                 f"DOI: {doi}." if doi else ""]
        return " ".join(p for p in parts if p)
    return ""
