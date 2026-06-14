"""
knowledge-mcp — one MCP server that serves the Trading-Knowledge and Bug-Bounty-Knowledge bases
(and any other repo with a manifest.json) to any MCP-capable agent. Reads the LOCAL repos, so it
works for the private trading repo too — no GitHub auth needed.

Tools:
  • kb_list()                         — knowledge bases + doc counts + folders
  • kb_search(query, kb?, limit?)     — rank docs by title/content match, return snippets
  • kb_get(kb, path)                  — full markdown of one doc
  • kb_index(kb)                      — the repo's llms.txt navigation index

Resources:
  • knowledge://{kb}/index            — the llms.txt for a knowledge base

Config: KB_PATHS env (colon-separated repo paths) overrides the defaults below.

    pip install mcp
    python3 server.py                 # stdio MCP server
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Dict, List

from mcp.server.fastmcp import FastMCP

DEFAULT_PATHS = [
    str(Path.home() / "Documents" / "Software" / "Trading Knowledge"),
    str(Path.home() / "Documents" / "Software" / "Bug-Bounty-Knowledge"),
]
FOLDERS = ["", "books", "strategies", "techniques", "code-strategies"]
TOP = ["README.md", "INDEX.md"]


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def _title_summary(text: str):
    lines = text.splitlines()
    title = next((l.lstrip("# ").strip() for l in lines if l.startswith("# ")), "")
    summary = ""
    for l in lines[1:]:
        s = l.strip()
        if s and not s.startswith(("#", ">", "---", "|", "```")):
            summary = re.sub(r"\s+", " ", s)[:200]
            break
    return title, summary


def _load_kb(path: str) -> Dict:
    root = Path(path)
    name = root.name
    docs: List[Dict] = []
    seen = set()

    def add(rel: str):
        fp = root / rel
        if not fp.is_file() or fp.resolve() in seen:
            return
        seen.add(fp.resolve())
        text = fp.read_text(errors="ignore")
        t, s = _title_summary(text)
        docs.append({"path": rel, "title": t or rel, "summary": s,
                     "folder": os.path.dirname(rel) or "(root)", "content": text})

    # prefer the manifest's ordering if present
    man = root / "manifest.json"
    if man.exists():
        try:
            for d in json.loads(man.read_text()).get("documents", []):
                add(d["path"])
        except Exception:
            pass
    for f in TOP:
        add(f)
    for folder in FOLDERS:
        base = root / folder if folder else root
        if base.is_dir():
            for fp in sorted(base.glob("*.md")):
                add(os.path.relpath(fp, root))
    return {"name": name, "slug": _slug(name), "path": str(root), "docs": docs}


def _discover() -> Dict[str, Dict]:
    paths = os.environ.get("KB_PATHS", "").split(":") if os.environ.get("KB_PATHS") else DEFAULT_PATHS
    kbs = {}
    for p in paths:
        p = p.strip()
        if p and Path(p).is_dir():
            kb = _load_kb(p)
            kbs[kb["slug"]] = kb
    return kbs


KBS = _discover()
mcp = FastMCP("knowledge")


def _resolve(kb: str) -> Dict:
    if kb in KBS:
        return KBS[kb]
    for slug, k in KBS.items():
        if kb.lower() in (slug, k["name"].lower()):
            return k
    raise ValueError(f"unknown knowledge base '{kb}'. Available: {list(KBS)}")


@mcp.tool()
def kb_list() -> str:
    """List the available knowledge bases with document counts and folders."""
    out = []
    for slug, kb in KBS.items():
        folders = sorted({d["folder"] for d in kb["docs"]})
        out.append({"kb": slug, "name": kb["name"], "documents": len(kb["docs"]), "folders": folders})
    return json.dumps(out, indent=2)


@mcp.tool()
def kb_search(query: str, kb: str = "", limit: int = 10) -> str:
    """Search documents by title + content match across one or all knowledge bases.
    Returns ranked hits with a snippet. `kb` empty = search all."""
    terms = [t for t in re.split(r"\W+", query.lower()) if t]
    if not terms:
        return "[]"
    targets = [_resolve(kb)] if kb else list(KBS.values())
    hits = []
    for k in targets:
        for d in k["docs"]:
            title_l, body_l = d["title"].lower(), d["content"].lower()
            score = sum(8 for t in terms if t in title_l) + sum(body_l.count(t) for t in terms)
            if score <= 0:
                continue
            # snippet around the first body match
            snippet = ""
            for t in terms:
                i = body_l.find(t)
                if i >= 0:
                    snippet = re.sub(r"\s+", " ", d["content"][max(0, i - 80):i + 120]).strip()
                    break
            hits.append({"kb": k["slug"], "path": d["path"], "title": d["title"],
                         "folder": d["folder"], "score": score, "snippet": snippet})
    hits.sort(key=lambda h: -h["score"])
    return json.dumps(hits[:max(1, limit)], indent=2)


@mcp.tool()
def kb_get(kb: str, path: str) -> str:
    """Return the full markdown of one document. `path` is the doc's relative path (from kb_search/kb_list)."""
    k = _resolve(kb)
    for d in k["docs"]:
        if d["path"] == path or d["path"].endswith("/" + path):
            return d["content"]
    raise ValueError(f"doc '{path}' not found in {k['slug']}. Use kb_search to find paths.")


@mcp.tool()
def kb_index(kb: str) -> str:
    """Return the navigation index (llms.txt) for a knowledge base — titles + summaries + paths."""
    k = _resolve(kb)
    llms = Path(k["path"]) / "llms.txt"
    if llms.exists():
        return llms.read_text(errors="ignore")
    return "\n".join(f"- [{d['title']}]({d['path']}) — {d['summary']}" for d in k["docs"])


@mcp.resource("knowledge://{kb}/index")
def index_resource(kb: str) -> str:
    return kb_index(kb)


if __name__ == "__main__":
    mcp.run()
