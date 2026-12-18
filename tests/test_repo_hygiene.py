"""Repository hygiene checks: no proprietary/binary files, docs exist and carry the search keywords."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FORBIDDEN_SUFFIXES = {".mvax", ".exe", ".zip", ".docx", ".dll", ".lib", ".msi", ".pdb", ".obj", ".png", ".jpg"}


def _files():
    out = []
    for p in ROOT.rglob("*"):
        if not p.is_file():
            continue
        parts = set(p.relative_to(ROOT).parts)
        if parts & {".git", "__pycache__", ".pytest_cache", "build", "dist", "release", ".venv", "venv", "src"}:
            if "src" in parts and p.suffix == ".py":
                pass
            else:
                continue
        out.append(p)
    return out


def test_no_proprietary_or_binary_files_in_repo():
    bad = [str(p.relative_to(ROOT)) for p in _files()
           if p.suffix.lower() in FORBIDDEN_SUFFIXES or p.name.lower().startswith(("official.", "zadig", "re_pc"))]
    assert bad == []
    # even inside src/ nothing binary is allowed
    bad_src = [str(p.relative_to(ROOT)) for p in (ROOT / "src").rglob("*")
               if p.is_file() and p.suffix.lower() in FORBIDDEN_SUFFIXES]
    assert bad_src == []


def test_gitignore_covers_firmware_and_binaries():
    gi = (ROOT / ".gitignore").read_text(encoding="utf-8")
    for pattern in ("*.mvax", "*.MVAX", "*.zip", "*.exe", "*.docx", "official/", "tool/"):
        assert pattern in gi, pattern


def test_docs_exist_and_are_nonempty():
    for name in ("README.md", "README.ru.md", "README.zh-CN.md", "AGENTS.md", "LICENSE",
                 "docs/protocol.md", "docs/reverse-engineering.md",
                 "tools/re/README.md", "tools/re/hidproxy/README.md", "tools/re/hidproxy/hidproxy.ini.example",
                 "packaging/build.ps1", ".github/workflows/ci.yml"):
        p = ROOT / name
        assert p.is_file() and p.stat().st_size > 200, name


def test_readmes_carry_the_search_keywords():
    en = (ROOT / "README.md").read_text(encoding="utf-8")
    for kw in ("Redmi PC Speaker", "Redmi 电脑音箱", "MV-Silicon", "BP10", "startup voice", "开机提示音",
               "MVAX", "firmware", "flash", "Zadig", "2717:5086", "0000:2244", "SHA-256", "MIT"):
        assert kw in en, kw
    ru = (ROOT / "README.ru.md").read_text(encoding="utf-8")
    for kw in ("Redmi PC Speaker", "Redmi 电脑音箱", "MV-Silicon", "BP10", "голосов", "MVAX", "Zadig",
               "2717:5086", "0000:2244", "SHA-256"):
        assert kw in ru, kw
    zh = (ROOT / "README.zh-CN.md").read_text(encoding="utf-8")
    for kw in ("Redmi 电脑音箱", "开机提示音", "固件", "命令行", "SHA-256"):
        assert kw in zh, kw


def test_agents_md_documents_the_full_cli_contract():
    text = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    for cmd in ("detect", "diag", "flash", "restore-voice", "rename", "fw-info", "--json", "--lang", "--file"):
        assert cmd in text, cmd
    for event in ('"event": "log"', '"event": "progress"', '"event": "result"', '"event": "error"'):
        assert event in text, event
    for code in ("exit 0", "exit 1", "exit 2", "exit 3", "exit 4", "exit 5", "exit 6"):
        assert code in text, code
    for rule in ("FlashBoot", "0000:2244", "2717:5086", "REDMI_FLASHER_DATA_DIR", "REDMI_FLASHER_LANG"):
        assert rule in text, rule


def test_readme_language_switcher_links():
    for name, others in (("README.md", ("README.ru.md", "README.zh-CN.md")),
                         ("README.ru.md", ("README.md", "README.zh-CN.md")),
                         ("README.zh-CN.md", ("README.md", "README.ru.md"))):
        text = (ROOT / name).read_text(encoding="utf-8")
        for other in others:
            assert other in text, (name, other)


def test_official_hashes_in_docs_match_code():
    from redmi_flasher import firmware_fetch as ff
    proto = (ROOT / "docs/protocol.md").read_text(encoding="utf-8").lower()
    assert ff.OFFICIAL_ZIP_SHA256 in proto
    assert ff.OFFICIAL_ZIP_URL in (ROOT / "docs/protocol.md").read_text(encoding="utf-8")
    for kind, info in ff.FIRMWARES.items():
        assert info["sha256"] in proto, kind
        assert info["entry"].lower() in proto, kind
    assert re.search(r"0x0?141", proto) and re.search(r"0x2a88", proto)
