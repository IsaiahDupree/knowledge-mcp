"""
Tests for knowledge-mcp/server.py. Two kinds, both real (no mocks):
  • per-document integration tests over the ACTUAL loaded knowledge bases — every doc must load with
    content/title/folder, round-trip through kb_get, and be findable by its title;
  • unit/property tests for the pure helpers (_slug, _title_summary, _resolve), search invariants, and
    _load_kb against temporary fixture repos.
"""
import json
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import server as S


# ============================ real loaded knowledge bases ============================

ALL_DOCS = [(slug, d["path"]) for slug, kb in S.KBS.items() for d in kb["docs"]]
DOC = {(slug, d["path"]): d for slug, kb in S.KBS.items() for d in kb["docs"]}


def test_at_least_two_kbs_loaded():
    assert len(S.KBS) >= 2
    assert sum(len(kb["docs"]) for kb in S.KBS.values()) >= 100


@pytest.mark.parametrize("kb,path", ALL_DOCS)
def test_every_doc_loaded_well(kb, path):
    d = DOC[(kb, path)]
    assert d["content"].strip(), "empty content"
    assert d["title"].strip(), "empty title"
    assert d["folder"], "no folder"
    assert d["path"] == path


@pytest.mark.parametrize("kb,path", ALL_DOCS)
def test_kb_get_roundtrips(kb, path):
    assert S.kb_get(kb, path) == DOC[(kb, path)]["content"]


@pytest.mark.parametrize("kb,path", ALL_DOCS)
def test_every_doc_findable_by_its_title(kb, path):
    title = DOC[(kb, path)]["title"]
    res = json.loads(S.kb_search(title, kb=kb, limit=200))
    assert any(h["path"] == path for h in res), f"{path} not found searching its own title"


def test_kb_list_covers_all_bases():
    listed = json.loads(S.kb_list())
    slugs = {e["kb"] for e in listed}
    assert slugs == set(S.KBS)
    for e in listed:
        assert e["documents"] == len(S.KBS[e["kb"]]["docs"])


# ============================ _slug ============================

SLUG_CASES = [
    ("Trading Knowledge", "trading-knowledge"),
    ("Bug-Bounty-Knowledge", "bug-bounty-knowledge"),
    ("A B C", "a-b-c"),
    ("Hello!!!World", "hello-world"),
    ("  spaced  out  ", "spaced-out"),
    ("UPPER CASE", "upper-case"),
    ("mixed_Under-score", "mixed-under-score"),
    ("123 Numbers 456", "123-numbers-456"),
    ("symbols@#$%^&*", "symbols"),
    ("---leading-trailing---", "leading-trailing"),
    ("CamelCaseName", "camelcasename"),
    ("dots.in.name", "dots-in-name"),
]


@pytest.mark.parametrize("name,slug", SLUG_CASES)
def test_slug_known(name, slug):
    assert S._slug(name) == slug


@pytest.mark.parametrize("name", [n for n, _ in SLUG_CASES] + [
    "Repo One", "X", "café münchen", "a/b\\c", "tab\tname", "new\nline", "", "...", "9lives",
    "MixedCASE-123_test", "Knowledge Base #2", "repo (v2)", "under_score_only",
])
def test_slug_charset_and_trim(name):
    s = S._slug(name)
    assert re.fullmatch(r"[a-z0-9-]*", s), f"bad chars in {s!r}"
    assert not s.startswith("-") and not s.endswith("-")
    assert "--" not in s


# ============================ _title_summary ============================

TS_CASES = [
    ("# Title\n\nA summary line.", "Title", "A summary line."),
    ("# Only Title\n", "Only Title", ""),
    ("# T\n\n## Section\nbody text", "T", "body text"),
    ("no heading\njust text", "", "just text"),       # summary loop skips line 0 by design
    ("# A\n> a blockquote\nreal line", "A", "real line"),
    ("# A\n---\n| table |\nreal", "A", "real"),
    ("# First H1\n# Second H1\ntext", "First H1", "text"),
    ("", "", ""),
    ("#NotAHeading (no space)\ntext", "", "text"),    # not an H1 (no space); line 0 still skipped
    ("# Trim Me   \n\n   padded summary   ", "Trim Me", "padded summary"),
]


@pytest.mark.parametrize("text,title,summary", TS_CASES)
def test_title_summary(text, title, summary):
    t, s = S._title_summary(text)
    assert t == title
    assert s == summary


@pytest.mark.parametrize("text", [t for t, _, _ in TS_CASES] + [
    "# x\n" + "y" * 500, "# h\n\n" + "z " * 300,
])
def test_summary_capped_200(text):
    _, s = S._title_summary(text)
    assert len(s) <= 200


@pytest.mark.parametrize("kb,path", ALL_DOCS[::3])     # sample of real docs (~40)
def test_real_doc_title_is_first_h1(kb, path):
    text = DOC[(kb, path)]["content"]
    t, _ = S._title_summary(text)
    first_h1 = next((l.lstrip("# ").strip() for l in text.splitlines() if l.startswith("# ")), "")
    assert t == first_h1


# ============================ _resolve ============================

@pytest.mark.parametrize("ref", list(S.KBS) + [S.KBS[k]["name"] for k in S.KBS]
                         + [S.KBS[k]["name"].lower() for k in S.KBS])
def test_resolve_accepts_slug_and_name(ref):
    assert S._resolve(ref) in S.KBS.values()


@pytest.mark.parametrize("bad", ["nope", "trading", "", "xyz-knowledge", "random"])
def test_resolve_rejects_unknown(bad):
    if bad in S.KBS:
        return
    with pytest.raises(ValueError):
        S._resolve(bad)


# ============================ search invariants ============================

TERMS = ["xss", "sql", "ssrf", "idor", "csrf", "auth", "jwt", "recon", "report",
         "mean reversion", "market making", "momentum", "scalping", "hft", "vwap",
         "fair value", "copy", "bandit", "rebate", "arbitrage", "vulnerability",
         "remediation", "severity", "injection", "traversal", "the", "and", "strategy",
         "maker", "edge"]


@pytest.mark.parametrize("term", TERMS)
def test_search_results_sorted_and_bounded(term):
    res = json.loads(S.kb_search(term, limit=15))
    assert len(res) <= 15
    scores = [h["score"] for h in res]
    assert scores == sorted(scores, reverse=True)
    for h in res:
        assert h["score"] > 0
        assert set(("kb", "path", "title", "folder", "score", "snippet")).issubset(h)


@pytest.mark.parametrize("term", TERMS)
def test_search_kb_filter_isolates(term):
    for slug in S.KBS:
        res = json.loads(S.kb_search(term, kb=slug, limit=50))
        assert all(h["kb"] == slug for h in res)


@pytest.mark.parametrize("term", TERMS[:12])
def test_search_limit_one(term):
    res = json.loads(S.kb_search(term, limit=1))
    assert len(res) <= 1


def test_search_empty_query_returns_empty():
    assert json.loads(S.kb_search("")) == []
    assert json.loads(S.kb_search("   ")) == []


def test_kb_get_missing_raises():
    kb = next(iter(S.KBS))
    with pytest.raises(ValueError):
        S.kb_get(kb, "does/not/exist.md")


# ============================ _load_kb on fixture repos ============================

def _make_repo(tmp_path, name, files, manifest=None):
    root = tmp_path / name
    (root / "books").mkdir(parents=True)
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    if manifest is not None:
        (root / "manifest.json").write_text(json.dumps(manifest))
    return root


FIX_FILES = {
    "README.md": "# Fixture Repo\n\nA test knowledge base.",
    "books/alpha.md": "# Alpha Doc\n\nAbout alpha widgets and xss.",
    "books/beta.md": "# Beta Doc\n\nAbout beta gadgets and sqli.",
    "techniques/gamma.md": "# Gamma\n\nGamma technique.",
}


def test_load_kb_discovers_all_md(tmp_path):
    root = _make_repo(tmp_path, "FixKB", FIX_FILES)
    kb = S._load_kb(str(root))
    paths = {d["path"] for d in kb["docs"]}
    assert "README.md" in paths
    assert "books/alpha.md" in paths and "books/beta.md" in paths
    assert kb["slug"] == "fixkb" and kb["name"] == "FixKB"


def test_load_kb_titles_and_folders(tmp_path):
    root = _make_repo(tmp_path, "FixKB2", FIX_FILES)
    kb = S._load_kb(str(root))
    by_path = {d["path"]: d for d in kb["docs"]}
    assert by_path["books/alpha.md"]["title"] == "Alpha Doc"
    assert by_path["books/alpha.md"]["folder"] == "books"
    assert by_path["README.md"]["folder"] == "(root)"


def test_load_kb_no_duplicate_when_manifest_overlaps(tmp_path):
    manifest = {"documents": [{"path": "books/alpha.md"}, {"path": "README.md"}]}
    root = _make_repo(tmp_path, "FixKB3", FIX_FILES, manifest=manifest)
    kb = S._load_kb(str(root))
    paths = [d["path"] for d in kb["docs"]]
    assert len(paths) == len(set(paths)), "manifest + folder walk produced duplicates"


def test_load_kb_search_and_get_on_fixture(tmp_path, monkeypatch):
    root = _make_repo(tmp_path, "FixKB4", FIX_FILES)
    kb = S._load_kb(str(root))
    monkeypatch.setitem(S.KBS, kb["slug"], kb)
    hits = json.loads(S.kb_search("xss", kb=kb["slug"]))
    assert any(h["path"] == "books/alpha.md" for h in hits)
    assert "alpha widgets" in S.kb_get(kb["slug"], "books/alpha.md")


def test_load_kb_title_match_outranks_body(tmp_path, monkeypatch):
    files = {
        "books/title_hit.md": "# Widget Security\n\nshort.",         # 'widget' in TITLE
        "books/body_hit.md": "# Other\n\nwidget widget widget body.",  # 'widget' x3 in BODY only
    }
    root = (tmp_path / "Rank")
    (root / "books").mkdir(parents=True)
    for rel, text in files.items():
        (root / rel).write_text(text)
    kb = S._load_kb(str(root))
    monkeypatch.setitem(S.KBS, kb["slug"], kb)
    res = json.loads(S.kb_search("widget", kb=kb["slug"]))
    assert res[0]["path"] == "books/title_hit.md"      # +8 title weight beats 3 body counts


@pytest.mark.parametrize("kb_slug", list(S.KBS))
def test_kb_index_nonempty(kb_slug):
    idx = S.kb_index(kb_slug)
    assert idx.strip()
    assert "[" in idx or "-" in idx
