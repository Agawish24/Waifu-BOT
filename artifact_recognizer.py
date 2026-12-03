"""Artifact recognition: OCR + card extraction from a live screenshot.

Uses rapidocr_onnxruntime (local, no external AI service). Returns card
candidates with bounding boxes in screen coordinates so the classifier and
executor can reason about and click them.
"""

import os
import re
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

import cv2
import numpy as np
from rapidocr_onnxruntime import RapidOCR

from browser_controller import screenshot

# OCR is ~1.5s per full-screen pass. Load once.
_ocr = None

# Items below this OCR confidence are dropped entirely — prevents garbage
# like "696" or "+773% >>" from being treated as real card text.
MIN_OCR_CONFIDENCE = 0.55

# Characters/patterns that are OCR artifacts, stripped from recognized text.
ARTIFACT_PATTERNS = [
    r">>", r"》", r"《", r"\u3000",  # arrow / CJK brackets
    r"[^\x00-\x7F]+",              # any remaining non-ASCII runs
]


def _get_ocr():
    global _ocr
    if _ocr is None:
        _ocr = RapidOCR()
    return _ocr


def _preprocess_image(path: str) -> str:
    """Upscale + grayscale + adaptive threshold the screenshot for cleaner OCR.

    Returns the path to a preprocessed PNG saved alongside the original.
    """
    img = cv2.imread(path)
    if img is None:
        return path
    # Upscale 2x for better small-text recognition (reroll cost, card names).
    img = cv2.resize(img, None, fx=2.0, fy=2.0, interpolation=cv2.INTER_CUBIC)
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    # Adaptive threshold handles the game's dark background + glowing text.
    th = cv2.adaptiveThreshold(
        gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 35, 11
    )
    out = path.replace(".png", "_prep.png")
    cv2.imwrite(out, th)
    return out


def _clean_text(text: str) -> str:
    """Remove OCR artifact patterns and collapse whitespace."""
    t = text
    for pat in ARTIFACT_PATTERNS:
        t = re.sub(pat, " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t


@dataclass
class OCRItem:
    text: str
    score: float
    x1: float
    y1: float
    x2: float
    y2: float

    @property
    def cx(self) -> float:
        return (self.x1 + self.x2) / 2.0

    @property
    def cy(self) -> float:
        return (self.y1 + self.y2) / 2.0

    @property
    def w(self) -> float:
        return self.x2 - self.x1

    @property
    def h(self) -> float:
        return self.y2 - self.y1


@dataclass
class Card:
    index: int                      # 0-based left-to-right on this screen
    name: str
    name_box: Tuple[float, float, float, float]
    attributes: List[str] = field(default_factory=list)
    attr_boxes: List[Tuple[float, float, float, float]] = field(default_factory=list)
    rarity: Optional[str] = None
    slot: Optional[str] = None
    center: Tuple[float, float] = (0.0, 0.0)   # clickable center of the card
    card_box: Tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)
    raw_text: str = ""              # all OCR text belonging to this card
    confidence: float = 0.0         # average OCR confidence for this card

    def ocr_text_contains(self, needle: str) -> bool:
        return needle.lower() in self.raw_text.lower()

    def attr_text(self) -> str:
        return " | ".join(self.attributes)


def _ocr_items() -> List[OCRItem]:
    path, _ = screenshot(tag="ocr")
    prep_path = _preprocess_image(path)

    items: List[OCRItem] = []
    seen: set = set()  # dedupe identical text from original + preprocessed

    for src in (path, prep_path):
        try:
            result, _elapse = _get_ocr()(src)
        except Exception:
            continue
        if not result:
            continue
        for box, text, score in result:
            try:
                s = float(score)
            except (TypeError, ValueError):
                s = 0.0
            if s < MIN_OCR_CONFIDENCE:
                continue
            clean = _clean_text(str(text))
            if not clean or len(clean) < 2:
                continue
            key = (clean.lower(), round(float(box[0][0]), 0), round(float(box[0][1]), 0))
            if key in seen:
                continue
            seen.add(key)
            (x1, y1), (x2, y2) = box[0], box[2]
            # Scale preprocessed coords back to original-image space.
            scale = 0.5 if src == prep_path else 1.0
            items.append(OCRItem(
                clean, s * scale,
                float(x1) * scale, float(y1) * scale,
                float(x2) * scale, float(y2) * scale,
            ))
    return items, path


def _cluster_by_x(items: List[OCRItem], gap: float = 180.0) -> List[List[OCRItem]]:
    """Group OCR items into vertical columns by x-center proximity."""
    ordered = sorted(items, key=lambda it: it.cx)
    clusters: List[List[OCRItem]] = []
    for it in ordered:
        placed = False
        for cl in clusters:
            if abs(it.cx - _center_x(cl)) <= gap:
                cl.append(it)
                placed = True
                break
        if not placed:
            clusters.append([it])
    # left-to-right
    clusters.sort(key=lambda cl: _center_x(cl))
    return clusters


def _center_x(cluster: List[OCRItem]) -> float:
    return sum(it.cx for it in cluster) / len(cluster)


def _center_y(cluster: List[OCRItem]) -> float:
    return sum(it.cy for it in cluster) / len(cluster)


RARITY_WORDS = {"eternal", "legendary", "epic", "rare", "common", "mythic", "divine", "ancient"}


def recognize_screenshot():
    """Run OCR on the current screen and return (items, screenshot_path)."""
    items, path = _ocr_items()
    return items, path


def extract_cards(items: List[OCRItem], screen_width: int = 1920,
                  screen_height: int = 1080) -> List[Card]:
    """Cluster OCR text into artifact cards on a selection screen.

    Heuristic: card text lives in the central band at three distinct x
    columns. UI chrome (currency top-right, REROLL/UPGRADE ALTAR buttons
    far right, taskbar bottom) is excluded.

    screen_width/screen_height let callers (e.g. Android/ADB worker)
    override the PC-default 1920x1080 assumptions.
    """
    # Restrict to the card area, drop obvious non-card UI text.
    # Use relative bands so it works on any resolution.
    y_min = int(screen_height * 0.18)   # ~194px on 1080, ~288px on 1600
    y_max = int(screen_height * 0.76)   # ~821px on 1080, ~1216px on 1600
    x_max = int(screen_width * 0.75)    # ~1440px on 1920, ~675px on 900
    card_area = [
        it for it in items
        if y_min <= it.cy <= y_max and it.w > 8 and it.h > 8
    ]
    # Exclude the right-side action buttons column which holds
    # REROLL / UPGRADE ALTAR — those are handled separately.
    card_area = [it for it in card_area if it.cx < x_max]

    clusters = _cluster_by_x(card_area, gap=160.0)
    cards: List[Card] = []
    for idx, cl in enumerate(clusters):
        cl_sorted = sorted(cl, key=lambda it: it.cy)
        raw = " ".join(it.text for it in cl_sorted)
        conf = sum(it.score for it in cl_sorted) / len(cl_sorted)

        # Name = topmost distinct text line(s) in the cluster.
        name_parts = []
        for it in cl_sorted[:2]:
            name_parts.append(it.text)
        name = " ".join(name_parts).strip()

        # Attributes = lower-half text lines (below the name/icon zone).
        mid_y = _center_y(cl) if cl else 0
        attributes = []
        attr_boxes = []
        for it in cl_sorted:
            if it.cy > mid_y + 10:
                attributes.append(it.text)
                attr_boxes.append((it.x1, it.y1, it.x2, it.y2))

        # Rarity token anywhere in cluster.
        rarity = None
        for it in cl_sorted:
            tl = it.text.lower().strip(".,")
            if tl in RARITY_WORDS:
                rarity = it.text
                break

        # Card bounding box = union of member boxes.
        xs1 = min(it.x1 for it in cl); ys1 = min(it.y1 for it in cl)
        xs2 = max(it.x2 for it in cl); ys2 = max(it.y2 for it in cl)
        # Expand downward to capture the full banner (attributes sit lower).
        ys2 = max(ys2, max((it.y2 for it in cl_sorted), default=ys2) + 60)

        cx = (xs1 + xs2) / 2.0
        cy = (ys1 + ys2) / 2.0

        cards.append(Card(
            index=idx, name=name,
            name_box=(xs1, ys1, xs2, ys2),
            attributes=attributes,
            attr_boxes=attr_boxes,
            rarity=rarity,
            center=(cx, cy),
            card_box=(xs1, ys1, xs2, ys2),
            raw_text=raw,
            confidence=round(conf, 3),
        ))
    return cards


def extract_currency(items: List[OCRItem]) -> Optional[int]:
    """Best-effort currency from the top-right coin value (e.g. '117')."""
    for it in items:
        tl = it.text.strip().replace(",", "")
        if tl.isdigit() and 100 <= it.cy <= 200 and it.cx > 1450:
            try:
                return int(tl)
            except ValueError:
                pass
    return None


REROLL_WORDS = {"reroll", "re-roll", "reroll "}


def extract_reroll(items: List[OCRItem]) -> Optional[dict]:
    """Locate the REROLL button and read its displayed cost.

    Returns dict with 'button' center (cx,cy), 'cost' (int or None),
    and 'box'. The cost is read from OCR near the button; if unreadable, cost
    is None and the caller must treat reroll as unaffordable/unverified.
    """
    btn = None
    for it in items:
        if it.text.lower().strip() in REROLL_WORDS or "reroll" in it.text.lower():
            btn = it
            break
    if btn is None:
        return None
    # Cost is usually a small number just above/beside the REROLL label.
    cost = None
    for it in items:
        if it is btn:
            continue
        tl = it.text.strip().replace(",", "")
        if tl.isdigit() and abs(it.cy - btn.cy) < 90 and 1400 <= it.cx <= 1700:
            try:
                cost = int(tl)
            except ValueError:
                pass
    return {
        "button": (btn.cx, btn.cy),
        "box": (btn.x1, btn.y1, btn.x2, btn.y2),
        "cost": cost,
    }


UPGRADE_ALTAR_WORDS = {"upgrade altar", "upgradealtar", "altar of blessings"}


def extract_upgrade_altar(items: List[OCRItem]) -> Optional[dict]:
    """Locate the UPGRADE ALTAR button and read its displayed cost.

    Returns dict with 'button' center (cx,cy), 'cost' (int or None),
    and 'box'. The cost is read from OCR near the button; if unreadable, cost
    is None and the caller must treat altar as unaffordable/unverified.
    """
    btn = None
    for it in items:
        tl = it.text.lower().strip()
        if tl in UPGRADE_ALTAR_WORDS or "upgrade altar" in tl or "altar" in tl:
            btn = it
            break
    if btn is None:
        return None
    # Cost is usually a small number near the button.
    cost = None
    for it in items:
        if it is btn:
            continue
        tl = it.text.strip().replace(",", "")
        if tl.isdigit() and abs(it.cy - btn.cy) < 90:
            try:
                cost = int(tl)
            except ValueError:
                pass
    return {
        "button": (btn.cx, btn.cy),
        "box": (btn.x1, btn.y1, btn.x2, btn.y2),
        "cost": cost,
    }


def is_selection_screen(items: List[OCRItem]) -> bool:
    for it in items:
        tl = it.text.lower()
        if "choose" in tl and "artifact" in tl:
            return True
        if tl.strip() == "chooseartifact":
            return True
    return False


def recognize_screenshot_from_file(path: str):
    """Run OCR on a saved screenshot file and return (items, path).

    Used by the Android/ADB worker which captures screenshots via adb
    rather than live screen capture.
    """
    from rapidocr_onnxruntime import RapidOCR

    ocr = RapidOCR()
    items: List[OCRItem] = []
    seen: set = set()

    try:
        result, _elapse = ocr(path)
    except Exception:
        return items, path

    if result:
        for box, text, score in result:
            try:
                s = float(score)
            except (TypeError, ValueError):
                s = 0.0
            if s < MIN_OCR_CONFIDENCE:
                continue
            clean = _clean_text(str(text))
            if not clean or len(clean) < 2:
                continue
            key = (clean.lower(), round(float(box[0][0]), 0), round(float(box[0][1]), 0))
            if key in seen:
                continue
            seen.add(key)
            (x1, y1), (x2, y2) = box[0], box[2]
            items.append(OCRItem(
                clean, s,
                float(x1), float(y1),
                float(x2), float(y2),
            ))
    return items, path
