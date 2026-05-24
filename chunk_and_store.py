from langchain_text_splitters import RecursiveCharacterTextSplitter
import json
import os
import re

KB_DIR = os.path.join(os.path.dirname(__file__), "kb")
DATA_FILE = os.path.join(KB_DIR, "default.json")


def get_file_chunks(file_path: str, chunk_size=500, chunk_overlap=50):
    if file_path.endswith(".pdf"):
        import fitz
        text = ""
        with fitz.open(file_path) as doc:
            for page in doc:
                text += page.get_text()
    else:
        with open(file_path, "r", encoding="utf-8") as f:
            text = f.read()
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
        separators=["\n\n", "\n", "。", ".", " ", ""],
    )
    return splitter.split_text(text)


def load_kb() -> list[dict]:
    if os.path.exists(DATA_FILE):
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return []


def save_kb(records: list[dict]):
    os.makedirs(KB_DIR, exist_ok=True)
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(records, f, ensure_ascii=False, indent=2)


def save_docs_to_kb(docs_dir: str):
    records = load_kb()
    existing_ids = {r["id"] for r in records}
    file_count = 0
    chunk_count = 0

    for fname in os.listdir(docs_dir):
        path = os.path.join(docs_dir, fname)
        if not os.path.isfile(path) or not fname.endswith((".md", ".txt", ".py", ".js", ".html", ".css", ".pdf")):
            continue

        chunks = get_file_chunks(path)
        file_count += 1

        for i, chunk in enumerate(chunks):
            doc_id = f"{fname}_{i}"
            if doc_id in existing_ids:
                continue
            records.append({"id": doc_id, "source": fname, "content": chunk})
            chunk_count += 1

        print(f"  {fname}: {len(chunks)} chunks")

    save_kb(records)
    print(f"\n入库完成: {file_count} 个文件, {chunk_count} 个新片段, 总计 {len(records)} 个片段")
    return file_count, chunk_count


if __name__ == "__main__":
    docs_path = os.path.join(os.path.dirname(__file__), "docs")
    if not os.path.exists(docs_path):
        os.makedirs(docs_path)
    save_docs_to_kb(docs_path)
