"""Artifact classifier.

Classifies each recognized card into one of the categories from config.py.
Rules are keyword/pattern based with an explicit confidence. Uncertain cards
are marked UNKNOWN and are NEVER auto-selected by the decision engine.

This module is pure logic (no browser, no OCR) so it is unit-testable.
"""

import re
from dataclasses import dataclass
from typing import Optional, Tuple

import config


@dataclass
class Classification:
    category: str
    slot: Optional[str]
    value: Optional[float]      # numeric percent where applicable
    unit: Optional[str]         # "%" or None
    confidence: float           # 0.0 - 1.0
    reason: str
    rarity: Optional[str] = None      # detected rarity chip (Eternal, Legendary, etc.)
    rarity_rank: Optional[int] = None # numeric rank from config.RARITY_RANK


# A stat is defensive-percent only if it names defense/reduction/armor AND is
# percentage based. Flat armor (non-percent) is not a P1 option.
DEFENSE_KEYWORDS = ("defense", "defence", "physical defense", "damage reduction", "armor", "armour")
HP_KEYWORDS = ("hp", "health", "maximum health", "max hp")
EVASION_KEYWORDS = ("evasion",)

# Offensive fallback keywords (in priority order).
DAMAGE_KEYWORDS = ("damage",)
SKILL_DAMAGE_KEYWORDS = ("skill damage",)
ATTACK_DAMAGE_KEYWORDS = ("attack damage",)
ATTACK_SPEED_KEYWORDS = ("attack speed",)
CRITICAL_RATE_KEYWORDS = ("critical rate", "crit rate", "crit chance")
CRITICAL_DAMAGE_KEYWORDS = ("critical damage", "crit damage", "crit dmg")
TRUE_DAMAGE_KEYWORDS = ("true damage",)
COOLDOWN_KEYWORDS = ("cooldown",)

SLOT_KEYWORDS = {
    "Shield": ("shield",),
    "Belt": ("belt",),
    "Chestplate": ("chestplate", "chest plate"),
    "Helmet": ("helmet", "helm"),
    "Necklace": ("necklace", "neck", "amulet"),
    "Boots": ("boots", "boots", "greaves"),
    "Gloves": ("gloves", "gauntlets"),
    "Ring": ("ring", "fingers", "finger"),
    "Weapon": ("weapon", "sword", "bow", "staff", "blade"),
}


RARITY_WORDS = {"eternal", "legendary", "epic", "rare", "common", "mythic", "divine", "ancient", "holy"}


def _has(text: str, keywords) -> bool:
    tl = text.lower()
    return any(k in tl for k in keywords)


def _percent_value(text: str) -> Optional[float]:
    m = re.search(r"\+?(\d+(?:\.\d+)?)\s*%", text)
    if m:
        try:
            return float(m.group(1))
        except ValueError:
            return None
    return None


def _flat_int(text: str) -> Optional[int]:
    m = re.search(r"\+?(\d+)", text)
    if m:
        try:
            return int(m.group(1))
        except ValueError:
            return None
    return None


def _detect_slot(text: str) -> Optional[str]:
    tl = text.lower()
    for slot, kws in SLOT_KEYWORDS.items():
        for k in kws:
            if k in tl:
                return slot
    return None


def _detect_rarity(text: str) -> Optional[str]:
    """Detect rarity chip from card text. Returns capitalized rarity or None."""
    tl = text.lower()
    for w in RARITY_WORDS:
        if w in tl:
            return w.capitalize()
    return None


def classify_card(name: str, attributes: list, raw_text: str) -> Classification:
    """Classify a single card.

    Returns a Classification. category == UNKNOWN means "do not auto-select".
    """
    combined = " ".join([name] + list(attributes) + [raw_text])
    tl = combined.lower()

    # --- Detect rarity chip ---
    rarity = _detect_rarity(combined)
    rarity_rank = config.RARITY_RANK.get(rarity)

    # --- Class upgrade detection (HIGHEST PRIORITY - above P0) -------------
    # Check for desired class upgrades (Steadfast Valkyrie)
    for target_class in config.CLASS_PRIORITY_ORDER:
        if target_class.lower() in tl:
            return Classification(
                config.CLASS_CLASS_UPGRADE, None, None, None, 1.0,
                f"Class upgrade: {target_class} — highest priority path.",
                rarity=rarity, rarity_rank=rarity_rank,
            )

    # --- Forbidden class detection (Mighty Conquerer - never select) -------
    for forbidden_class in config.FORBIDDEN_CLASSES:
        if forbidden_class.lower() in tl:
            return Classification(
                config.CLASS_CLASS_FORBIDDEN, None, None, None, 1.0,
                f"Forbidden class: {forbidden_class} — never select.",
                rarity=rarity, rarity_rank=rarity_rank,
            )

    # --- Evasion ban (checked after class, highest precedence) -------------
    if _has(combined, EVASION_KEYWORDS):
        return Classification(
            config.CLASS_EVASION_FORBIDDEN, None, None, None, 1.0,
            "Card grants Evasion — forbidden by absolute ban.",
            rarity=rarity, rarity_rank=rarity_rank,
        )

    # --- Equipment upgrade (+1 level / +1 slot) ---------------------------
    # Match "+1" combined with any upgrade-related keyword. Robust to OCR
    # spacing issues (e.g. "CurrentItem's") and does not false-positive on
    # "+1% Defense"-style complete-item stats (the (?!\d|%) lookahead excludes
    # "+1%", "+10", "+11", etc.).
    has_plus_one = bool(re.search(r"\+\s*1(?!\d|%)", tl))
    has_upgrade_keyword = any(k in tl for k in (
        "level", "item", "current", "upgrade",
        "shield", "belt", "chestplate", "helmet", "necklace",
        "boots", "gloves", "ring", "weapon",
    ))
    if has_plus_one and has_upgrade_keyword:
        slot = _detect_slot(name) or _detect_slot(combined)
        return Classification(
            config.CLASS_EQUIPMENT_UPGRADE, slot, 1, "level",
            0.85, "Card is a +1 equipment-level upgrade, not a complete item.",
            rarity=rarity, rarity_rank=rarity_rank,
        )

    # --- Percentage defense (P1) ------------------------------------------
    if _has(combined, DEFENSE_KEYWORDS):
        val = _percent_value(combined)
        if val is not None:
            # A complete equipment item (slot + item signal) that happens to
            # grant a defense stat is COMPLETE_EQUIPMENT (P0), not a standalone
            # percent buff (P1).
            slot_here = _detect_slot(combined)
            item_signal = any(w in tl for w in RARITY_WORDS) or len(attributes) >= 2
            if not (slot_here and item_signal):
                return Classification(
                    config.CLASS_DEFENSE_PERCENT, None, val, "%", 0.9,
                    f"Percentage-based defensive buff: +{val}% defense-type stat.",
                    rarity=rarity, rarity_rank=rarity_rank,
                )
            # Complete item carrying a defense stat: fall through to
            # COMPLETE_EQUIPMENT detection (P0 outranks P1).
        else:
            # Defense keyword present but no percent parsed -> uncertain.
            return Classification(
                config.CLASS_UNKNOWN, None, None, None, 0.4,
                "Defense keyword present but no percentage value parsed.",
                rarity=rarity, rarity_rank=rarity_rank,
            )

    # --- Percentage HP (P2) -----------------------------------------------
    if _has(combined, HP_KEYWORDS):
        val = _percent_value(combined)
        if val is not None:
            # A complete equipment item (slot + item signal) that grants HP is
            # COMPLETE_EQUIPMENT (P0), not a standalone percent buff (P1).
            slot_here = _detect_slot(combined)
            item_signal = any(w in tl for w in RARITY_WORDS) or len(attributes) >= 2
            if not (slot_here and item_signal):
                return Classification(
                    config.CLASS_HP_PERCENT, None, val, "%", 0.9,
                    f"Percentage-based HP buff: +{val}% HP-type stat.",
                    rarity=rarity, rarity_rank=rarity_rank,
                )
            # Complete item carrying an HP stat: fall through to
            # COMPLETE_EQUIPMENT detection (P0 outranks P1).
        else:
            # HP keyword present but no percent parsed -> uncertain.
            return Classification(
                config.CLASS_UNKNOWN, None, None, None, 0.4,
                "HP keyword present but no percentage value parsed.",
                rarity=rarity, rarity_rank=rarity_rank,
            )

    slot = _detect_slot(name) or _detect_slot(combined)
    has_attribute = any(
        k in tl for k in DEFENSE_KEYWORDS + HP_KEYWORDS + DAMAGE_KEYWORDS
        + SKILL_DAMAGE_KEYWORDS + ATTACK_DAMAGE_KEYWORDS + ATTACK_SPEED_KEYWORDS
        + ("evasion",)
    ) or any("%" in a for a in attributes) or len(attributes) >= 2
    has_rarity = any(w in tl for w in RARITY_WORDS)
    # A complete item is recognized by granted attributes + an item signal
    # (rarity chip, or a detected slot with multiple attributes). Slot is
    # optional when a rarity chip is present (some slots show only via icon).
    if has_attribute and (has_rarity or (slot is not None and len(attributes) >= 2)):
        return Classification(
            config.CLASS_COMPLETE_EQUIPMENT, slot, None, None, 0.8,
            f"Complete equipment item" + (f" in slot {slot}" if slot else "") + " with granted attributes.",
            rarity=rarity, rarity_rank=rarity_rank,
        )

    # --- Offensive fallback percentages -----------------------------------
    if _has(combined, SKILL_DAMAGE_KEYWORDS):
        val = _percent_value(combined)
        if val is not None:
            return Classification(
                config.CLASS_SKILL_DAMAGE_PERCENT, None, val, "%", 0.85,
                f"Skill damage +{val}%.",
                rarity=rarity, rarity_rank=rarity_rank,
            )
    if _has(combined, ATTACK_DAMAGE_KEYWORDS):
        val = _percent_value(combined)
        if val is not None:
            return Classification(
                config.CLASS_ATTACK_DAMAGE_PERCENT, None, val, "%", 0.85,
                f"Attack damage +{val}%.",
                rarity=rarity, rarity_rank=rarity_rank,
            )
    if _has(combined, ATTACK_SPEED_KEYWORDS):
        val = _percent_value(combined)
        if val is not None:
            return Classification(
                config.CLASS_ATTACK_SPEED_PERCENT, None, val, "%", 0.85,
                f"Attack speed +{val}%.",
                rarity=rarity, rarity_rank=rarity_rank,
            )
    if _has(combined, CRITICAL_DAMAGE_KEYWORDS):
        val = _percent_value(combined)
        if val is not None:
            return Classification(
                config.CLASS_CRITICAL_DAMAGE_PERCENT, None, val, "%", 0.9,
                f"Critical damage +{val}%.",
                rarity=rarity, rarity_rank=rarity_rank,
            )
    if _has(combined, CRITICAL_RATE_KEYWORDS):
        val = _percent_value(combined)
        if val is not None:
            return Classification(
                config.CLASS_CRITICAL_RATE_PERCENT, None, val, "%", 0.9,
                f"Critical rate +{val}%.",
                rarity=rarity, rarity_rank=rarity_rank,
            )
    if _has(combined, TRUE_DAMAGE_KEYWORDS):
        val = _percent_value(combined)
        if val is not None:
            return Classification(
                config.CLASS_TRUE_DAMAGE_PERCENT, None, val, "%", 0.9,
                f"True damage +{val}%.",
                rarity=rarity, rarity_rank=rarity_rank,
            )
    if _has(combined, COOLDOWN_KEYWORDS):
        val = _percent_value(combined)
        if val is not None:
            return Classification(
                config.CLASS_COOLDOWN_PERCENT, None, val, "%", 0.85,
                f"Cooldown +{val}%.",
                rarity=rarity, rarity_rank=rarity_rank,
            )
    if _has(combined, DAMAGE_KEYWORDS):
        val = _percent_value(combined)
        if val is not None:
            return Classification(
                config.CLASS_DAMAGE_PERCENT, None, val, "%", 0.8,
                f"Generic damage +{val}%.",
                rarity=rarity, rarity_rank=rarity_rank,
            )

    # --- Other non-evasion ------------------------------------------------
    if has_attribute:
        return Classification(
            config.CLASS_OTHER_NON_EVASION, None, None, None, 0.5,
            "Recognized attribute text but no matching category.",
            rarity=rarity, rarity_rank=rarity_rank,
        )

    return Classification(
        config.CLASS_UNKNOWN, None, None, None, 0.3,
        "Could not reliably classify card.",
        rarity=rarity, rarity_rank=rarity_rank,
    )
