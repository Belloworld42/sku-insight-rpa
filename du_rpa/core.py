"""Native macOS RPA primitives for the target marketplace desktop app.

All data comes from real screenshots + Apple Vision OCR of the installed app.
No synthetic values are ever produced.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import time
from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
CORE = ROOT / "durpa_core"
RUNS = ROOT / "runs"
DATA = ROOT / "data"
TZ = timezone(timedelta(hours=8))


def now_iso() -> str:
    return datetime.now(TZ).isoformat(timespec="seconds")


def run_core(*args: str, timeout: int = 60) -> dict[str, Any]:
    cmd = [str(CORE), *map(str, args)]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    out = p.stdout.strip()
    try:
        return json.loads(out)
    except Exception:
        return {"ok": False, "error": f"core output not JSON: {out[:300]} stderr={p.stderr[:300]}"}


def status() -> dict[str, Any]:
    return run_core("status")


def require_accessibility() -> None:
    st = status()
    if not st.get("accessibility"):
        raise RuntimeError(
            "辅助功能权限未授予：请在『系统设置 → 隐私与安全性 → 辅助功能』中开启 WorkBuddy（或运行本程序的终端），然后重试。"
        )


def windows() -> list[dict[str, Any]]:
    return run_core("windows").get("windows", [])


def find_window(owner_key: str = "DUApp") -> dict[str, Any] | None:
    for w in windows():
        if owner_key.lower() in (w.get("owner", "") + w.get("name", "")).lower():
            return w
    return None


@dataclass
class OcrItem:
    text: str
    conf: float
    x: float  # pixels in captured image, top-left origin
    y: float
    w: float
    h: float

    @property
    def center(self) -> tuple[float, float]:
        return (self.x + self.w / 2, self.y + self.h / 2)


class AppDriver:
    """Drives the target app window via screenshot + OCR + CGEvent."""

    def __init__(self, window: dict[str, Any] | None = None, run_dir: Path | None = None,
                 delay: float = 0.45):
        require_accessibility()
        self.window = window or find_window()
        if not self.window:
            raise RuntimeError("未找到目标 App 窗口，请先启动 /Applications/DUApp.app")
        self.wid = int(self.window["id"])
        self.delay = delay
        self.run_dir = run_dir or (RUNS / datetime.now(TZ).strftime("%Y%m%d_%H%M%S"))
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self.shot_seq = 0
        self.scale = 2.0
        self.last_items: list[OcrItem] = []
        self.last_shot: Path | None = None

    def activate(self) -> None:
        res: dict[str, Any] = {}
        for attempt in range(5):
            res = run_core("activate", "com.siwuai.duapp")
            if res.get("ok"):
                time.sleep(0.35)
                return
            # Display sleep or launch animation can temporarily refuse activation.
            subprocess.run(["caffeinate", "-u", "-t", "1"], capture_output=True)
            time.sleep(0.7)
        raise RuntimeError(f"无法激活目标电商 App: {res}")

    def capture(self, name: str | None = None, full_screen: bool = False) -> Path:
        """Capture the target app window directly to WebP (no PNG intermediate in runs/).

        Swift writes to its fixed /tmp/du_capture.png scratch file, which Python
        re-encodes to WebP under runs/. This keeps screenshot storage ~10x smaller
        and avoids deleting files during collection.
        """
        from PIL import Image
        self.shot_seq += 1
        args = ["capture"]
        if not full_screen:
            # Exact window-bounds crop: avoids the extra shadow/frame margin of -l captures
            w = self.window
            args += ["--rect", f'{int(w["x"])},{int(w["y"])},{int(w["w"])},{int(w["h"])}']
        res = run_core(*args)
        if not res.get("ok"):
            subprocess.run(["caffeinate", "-u", "-t", "1"], capture_output=True)
            time.sleep(0.6)
            res = run_core(*args)
        if not res.get("ok"):
            raise RuntimeError(f"截屏失败: {res}")
        self.scale = res.get("width", 1024 * 2) / max(self.window["w"], 1)
        scratch = Path(res.get("path") or "/tmp/du_capture.png")
        path = self.run_dir / f"{name or 'shot'}_{self.shot_seq:03d}.webp"
        with Image.open(scratch) as im:
            im.convert("RGB").save(path, format="WEBP", quality=85, method=4)
        self.last_shot = path
        return path

    def ocr(self, path: Path | None = None, english_first: bool = False,
            retries: int = 1) -> list[OcrItem]:
        """OCR a screenshot; `retries>1` merges multiple Vision passes to improve recall."""
        p = path or self.last_shot
        if not p:
            raise RuntimeError("尚未截屏")
        args = ["ocr", str(p)]
        if english_first:
            args.append("--en")
        merged: dict[tuple[str, int, int], OcrItem] = {}
        for _ in range(max(1, retries)):
            res = run_core(*args, timeout=120)
            if not res.get("ok"):
                raise RuntimeError(f"OCR 失败: {res}")
            for i in res.get("items", []):
                it = OcrItem(i["text"], float(i["conf"]), float(i["x"]), float(i["y"]),
                             float(i["w"]), float(i["h"]))
                key = (it.text.strip(), int(it.x // 12), int(it.y // 12))
                if key not in merged or it.conf > merged[key].conf:
                    merged[key] = it
        self.last_items = list(merged.values())
        return self.last_items

    def see(self, name: str | None = None, english_first: bool = False,
            retries: int = 1) -> list[OcrItem]:
        self.activate()
        time.sleep(self.delay)
        self.capture(name)
        return self.ocr(english_first=english_first, retries=retries)

    def texts(self, items: list[OcrItem] | None = None, min_conf: float = 0.3) -> list[str]:
        return [i.text for i in (items or self.last_items) if i.conf >= min_conf]

    def find(self, pattern: str, items: list[OcrItem] | None = None,
             min_conf: float = 0.2, exact: bool = False) -> OcrItem | None:
        """Find first OCR box matching regex (or exact substring)."""
        for i in (items or self.last_items):
            if i.conf < min_conf:
                continue
            hit = (pattern in i.text) if exact else bool(re.search(pattern, i.text))
            if hit:
                return i
        return None

    def find_all(self, pattern: str, items: list[OcrItem] | None = None,
                 min_conf: float = 0.2) -> list[OcrItem]:
        return [i for i in (items or self.last_items) if i.conf >= min_conf and re.search(pattern, i.text)]

    def to_global(self, px: float, py: float) -> tuple[float, float]:
        """Convert pixel coords in the window screenshot to global display points."""
        return (self.window["x"] + px / self.scale, self.window["y"] + py / self.scale)

    def click(self, px: float, py: float, clicks: int = 1, pause: float | None = None) -> None:
        gx, gy = self.to_global(px, py)
        run_core("click", f"{gx:.1f}", f"{gy:.1f}", str(clicks))
        time.sleep(self.delay if pause is None else pause)

    def click_text(self, pattern: str, min_conf: float = 0.2, offset: tuple[float, float] = (0, 0),
                   exact: bool = False) -> OcrItem:
        hit = self.find(pattern, min_conf=min_conf, exact=exact)
        if not hit:
            raise RuntimeError(f"界面未找到文本: {pattern}；当前识别: {self.texts()[:40]}")
        cx, cy = hit.center
        self.click(cx + offset[0], cy + offset[1])
        return hit

    def drag(self, x1: float, y1: float, x2: float, y2: float, steps: int = 24) -> None:
        gx1, gy1 = self.to_global(x1, y1)
        gx2, gy2 = self.to_global(x2, y2)
        run_core("drag", f"{gx1:.1f}", f"{gy1:.1f}", f"{gx2:.1f}", f"{gy2:.1f}", str(steps))
        time.sleep(self.delay)

    def swipe_up(self, distance_ratio: float = 0.55) -> None:
        """Scroll content up (drag from lower area to upper area)."""
        w = self.window["w"] * self.scale
        h = self.window["h"] * self.scale
        x = w * 0.5
        y1 = h * 0.78
        y2 = h * (0.78 - distance_ratio)
        self.drag(x, y1, x, y2, steps=28)

    def scroll(self, x: float, y: float, delta: int = -5) -> None:
        gx, gy = self.to_global(x, y)
        run_core("scroll", f"{gx:.1f}", f"{gy:.1f}", str(delta))
        time.sleep(self.delay)

    def type_text(self, text: str) -> None:
        run_core("type", text)
        time.sleep(0.25)

    def key(self, name: str, **mods: bool) -> None:
        args = ["key", name] + [f"--{k}" for k, v in mods.items() if v]
        run_core(*args)
        time.sleep(0.2)

    def ocr_zoomed(self, box: tuple[int, int, int, int], scale: int = 3,
                   merge: bool = True) -> list[OcrItem]:
        """Upscale a screenshot region before Vision OCR (helps with small/light UI text).

        Returned coordinates are mapped back to the original screenshot space.
        """
        from PIL import Image, ImageEnhance, ImageOps
        if not self.last_shot:
            raise RuntimeError("尚未截屏")
        im = Image.open(self.last_shot).convert("RGB")
        crop = im.crop(box).convert("L")
        crop = ImageOps.autocontrast(crop, cutoff=1)
        crop = ImageEnhance.Contrast(crop).enhance(2.0)
        crop = crop.resize(((box[2] - box[0]) * scale, (box[3] - box[1]) * scale), Image.LANCZOS)
        zpath = self.last_shot.with_name(self.last_shot.stem + "_zoom.webp")
        crop.convert("RGB").save(zpath, format="WEBP", quality=85, method=4)
        res = run_core("ocr", str(zpath), timeout=120)
        items = []
        for i in res.get("items", []):
            it = OcrItem(i["text"], float(i["conf"]),
                         box[0] + float(i["x"]) / scale, box[1] + float(i["y"]) / scale,
                         float(i["w"]) / scale, float(i["h"]) / scale)
            items.append(it)
        if merge:
            merged = {(it.text.strip(), int(it.x // 12), int(it.y // 12)): it for it in self.last_items}
            for it in items:
                key = (it.text.strip(), int(it.x // 12), int(it.y // 12))
                if key not in merged or it.conf > merged[key].conf:
                    merged[key] = it
            self.last_items = list(merged.values())
        return items

    def dump(self, label: str = "") -> str:
        lines = [f"{i.text}  [{i.conf:.2f}] ({i.x:.0f},{i.y:.0f},{i.w:.0f},{i.h:.0f})" for i in self.last_items]
        text = f"=== {label or self.last_shot} ===\n" + "\n".join(lines)
        (self.run_dir / f"ocr_{self.shot_seq:03d}.txt").write_text(text, encoding="utf-8")
        return text


def extract_trend_prices(text: str) -> dict[str, Any]:
    """Extract real price fields from the App trend bar OCR text.

    The target app shows one of these labels depending on the selected tab and data recency:
    - 最新 tab: 「成交均价 ¥352.96」 or, when the latest deal is not today, 「5天前 成交价 ¥385」
    - 90天/全部 tab: 「最低出价 ¥390」 (or 「最低出价 ¥-」 when no active offer)
    - Always: 「发售价 ¥370」 and 「想要人数 N」 (or 「想要人数 -」).
    """
    t = text or ""

    def num(pat: str) -> float | None:
        m = re.search(pat, t)
        if not m:
            return None
        try:
            v = float(m.group(1))
        except ValueError:
            return None
        return v if 1 <= v < 1000000 else None

    return {
        "avg_transaction_price": num(r"成交均价\s*[¥￥]*\s*([0-9]+(?:\.[0-9]+)?)"),
        "last_deal_price": num(r"(?<!均)成交价\s*[¥￥]*\s*([0-9]+(?:\.[0-9]+)?)"),
        "lowest_ask_price": num(r"最低出价\s*[¥￥]*\s*([0-9]+(?:\.[0-9]+)?)"),
        "release_price": num(r"发售价\s*[¥￥]*\s*([0-9]+(?:\.[0-9]+)?)"),
        "want_count": num(r"想要人数\s*([0-9]+(?:\.[0-9]+)?)"),
    }
