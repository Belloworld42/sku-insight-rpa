"""Reclaim space from runs/ without losing any auditable evidence.

Strategy:
1. Scan every text/JSON/log/HTML/PY/MD file in the repo for referenced image
   filenames (data/*.json, audit JSONs, logs, notes, reports, code).
2. Mirror all referenced images into runs/evidence/ as hard links (zero extra
   disk space, same inode, independent of the original run directory).
3. Only after the evidence library is verified, delete image files that are
   not referenced anywhere. JSON / log / txt files are never touched.

Usage:
    python3 -m du_rpa.cleanup_runs            # dry-run report
    python3 -m du_rpa.cleanup_runs --apply    # build evidence library + clean
"""
from __future__ import annotations

import argparse
import json
import os
import re
from collections import Counter
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RUNS = ROOT / "runs"
EVIDENCE = RUNS / "evidence"
IMG_SUFFIXES = {".png", ".jpg", ".jpeg"}
IMG_REF = re.compile(r"([A-Za-z0-9_\u4e00-\u9fff.\-/]+\.(?:png|jpe?g))", re.I)
BATCH_SIZE = 100


def _text_sources() -> list[Path]:
    pats = [
        "data/*", "*.html", "*.md", "du_rpa/*.py", "run.py", "server.py",
        "AGENTS.md", "README.md", "team/*",
    ]
    out: set[Path] = set()
    for p in pats:
        for f in ROOT.glob(p):
            if f.is_file() and EVIDENCE not in f.parents:
                out.add(f)
    for f in RUNS.rglob("*"):
        if f.is_file() and EVIDENCE not in f.parents and f.suffix.lower() in {".json", ".log", ".txt", ".md"}:
            out.add(f)
    return sorted(out)


def referenced_names() -> tuple[set[str], int]:
    names: set[str] = set()
    for f in _text_sources():
        try:
            text = f.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for m in IMG_REF.findall(text):
            names.add(os.path.basename(m))
    return names, len(_text_sources())


def all_images() -> dict[Path, int]:
    out: dict[Path, int] = {}
    for p in RUNS.rglob("*"):
        if not p.is_file() or EVIDENCE in p.parents:
            continue
        if p.suffix.lower() in IMG_SUFFIXES:
            out[p] = p.stat().st_size
    return out


def build_evidence_library(keep: list[Path]) -> tuple[int, int]:
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    linked = 0
    errors = 0
    for p in keep:
        rel = p.relative_to(RUNS)
        dst = EVIDENCE / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        if dst.exists():
            if dst.stat().st_ino == p.stat().st_ino:
                linked += 1
                continue
            dst = dst.with_name(dst.stem + "_dup" + dst.suffix)
        try:
            os.link(p, dst)
            linked += 1
        except OSError:
            errors += 1
    return linked, errors


def verify_evidence_library(keep: list[Path]) -> int:
    bad = 0
    for p in keep:
        dst = EVIDENCE / p.relative_to(RUNS)
        if not dst.exists() or dst.stat().st_ino != p.stat().st_ino:
            bad += 1
    return bad


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="create hard-link evidence library and delete unreferenced images")
    args = ap.parse_args()

    names, n_sources = referenced_names()
    imgs = all_images()
    keep_set = {p for p in imgs if p.name in names}
    delete_set = sorted(set(imgs) - keep_set)
    before = sum(imgs.values())
    freed = sum(imgs[p] for p in delete_set)
    print(f"scanned {n_sources} text/json sources; {len(names)} referenced filenames")
    print(f"images {len(imgs)} ({before/1e9:.2f} GB): keep {len(keep_set)} ({(before-freed)/1e9:.2f} GB), "
          f"delete {len(delete_set)} ({freed/1e9:.2f} GB)")
    if not args.apply:
        print("dry-run only; use --apply to execute")
        return

    linked, errors = build_evidence_library(sorted(keep_set))
    bad_before = verify_evidence_library(sorted(keep_set))
    print(f"evidence library: {linked} hard links, {errors} errors, {bad_before} broken")
    if bad_before or errors:
        raise SystemExit("证据库校验失败，已停止清理")

    deleted = 0
    for i in range(0, len(delete_set), BATCH_SIZE):
        batch = delete_set[i:i + BATCH_SIZE]
        for p in batch:
            p.unlink()
        deleted += len(batch)
        if verify_evidence_library(sorted(keep_set)):
            raise SystemExit(f"第 {deleted} 张删除后证据库校验失败，已停止")

    seen_inodes: set[tuple[int, int]] = set()
    after = 0
    for p in RUNS.rglob("*"):
        if not p.is_file():
            continue
        st = p.stat()
        key = (st.st_dev, st.st_ino)
        if key in seen_inodes:
            continue  # hard links share one inode; count real disk usage only
        seen_inodes.add(key)
        after += st.st_size
    bad_after = verify_evidence_library(sorted(keep_set))
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    report = {
        "at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "text_sources_scanned": n_sources,
        "referenced_filenames": len(names),
        "images_before": len(imgs),
        "images_kept": len(keep_set),
        "images_deleted": deleted,
        "freed_gb": round(freed / 1e9, 3),
        "runs_size_after_gb": round(after / 1e9, 3),
        "evidence_hard_links": linked,
        "broken_evidence_links": bad_after,
    }
    (RUNS / f"cleanup_report_{stamp}.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print("done:", json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
