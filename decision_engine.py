"""Deterministic decision engine.

Pure logic: given classified cards, currency and reroll state, choose the next
action. Priority order is driven by config.priority_order (user-configurable
via the dashboard). Never selects UNKNOWN or Evasion cards.

Actions returned:
  {"action": "select", "card": <Card>, "reason": str}
  {"action": "reroll", "reason": str, "reroll_cost": int|None}
  {"action": "wait_safe", "reason": str}          # all options forbidden/unknown
  {"action": "no_screen", "reason": str}
"""

from typing import Optional, Dict, Any, List, Tuple, Callable

import config
from artifact_classifier import Classification

# ---------------------------------------------------------------------------
# Helper functions
# ---------------------------------------------------------------------------

def _slot_rank(slot: Optional[str], order: list) -> int:
    if slot is None:
        return 999
    try:
        return order.index(slot)
    except ValueError:
        return 999


def _rarity_rank(cl: Classification) -> int:
    """Higher number = higher rarity. Returns -999 if unknown."""
    return cl.rarity_rank if cl.rarity_rank is not None else -999


def _pick_single_category(known_safe: list, category: str) -> Optional[Tuple]:
    """Pick the highest-value card for a single category."""
    opts = [(c, cl) for c, cl in known_safe if cl.category == category]
    if not opts:
        return None
    opts.sort(key=lambda pair: -(pair[1].value if pair[1].value is not None else -1))
    return opts[0]


# ---------------------------------------------------------------------------
# Category pickers — each returns (card, classification) or None
# ---------------------------------------------------------------------------

def _pick_complete(known_safe: list) -> Optional[Tuple]:
    complete = [(c, cl) for c, cl in known_safe
                if cl.category == config.CLASS_COMPLETE_EQUIPMENT]
    if not complete:
        return None
    complete.sort(key=lambda pair: (
        -_rarity_rank(pair[1]),
        _slot_rank(pair[1].slot, config.SLOT_ORDER_P0),
        -(pair[1].value if pair[1].value is not None else -1),
    ))
    best = complete[0]
    same_slot = [p for p in complete if p[1].slot == best[1].slot]
    if len(same_slot) > 1:
        best = max(same_slot, key=lambda p: p[1].value if p[1].value is not None else -1)
    return best


def _pick_defense_percent(known_safe: list) -> Optional[Tuple]:
    opts = [(c, cl) for c, cl in known_safe
            if cl.category == config.CLASS_DEFENSE_PERCENT]
    if not opts:
        return None
    opts.sort(key=lambda pair: -(pair[1].value if pair[1].value is not None else -1))
    return opts[0]


def _pick_hp_percent(known_safe: list) -> Optional[Tuple]:
    opts = [(c, cl) for c, cl in known_safe
            if cl.category == config.CLASS_HP_PERCENT]
    if not opts:
        return None
    opts.sort(key=lambda pair: -(pair[1].value if pair[1].value is not None else -1))
    return opts[0]


def _pick_upgrade_above_hp(known_safe: list) -> Optional[Tuple]:
    """+1 upgrade for slots that outrank HP: Chestplate, Shield, Belt,
    Necklace, Helmet, Boots."""
    opts = [
        (c, cl) for c, cl in known_safe
        if cl.category == config.CLASS_EQUIPMENT_UPGRADE
        and cl.slot in config.UPGRADE_SLOTS_ABOVE_HP
    ]
    if not opts:
        return None
    opts.sort(key=lambda pair: (
        -_rarity_rank(pair[1]),
        _slot_rank(pair[1].slot, config.SLOT_ORDER_P3),
    ))
    return opts[0]


def _pick_upgrade_below_hp(known_safe: list) -> Optional[Tuple]:
    """+1 upgrade for slots below HP: Ring, Gloves, Weapon."""
    opts = [
        (c, cl) for c, cl in known_safe
        if cl.category == config.CLASS_EQUIPMENT_UPGRADE
        and cl.slot in config.UPGRADE_SLOTS_BELOW_HP
    ]
    if not opts:
        return None
    opts.sort(key=lambda pair: (
        -_rarity_rank(pair[1]),
        _slot_rank(pair[1].slot, config.SLOT_ORDER_P3),
    ))
    return opts[0]


def _pick_upgrade_unknown_slot(known_safe: list) -> Optional[Tuple]:
    """+1 upgrade whose slot couldn't be detected from text."""
    opts = [
        (c, cl) for c, cl in known_safe
        if cl.category == config.CLASS_EQUIPMENT_UPGRADE
        and cl.slot is None
    ]
    if not opts:
        return None
    opts.sort(key=lambda pair: -_rarity_rank(pair[1]))
    return opts[0]


def _pick_fallback(known_safe: list) -> Optional[Tuple]:
    """Best available non-Evasion option per fallback order."""
    fallback_order = [
        config.CLASS_CRITICAL_DAMAGE_PERCENT,
        config.CLASS_CRITICAL_RATE_PERCENT,
        config.CLASS_TRUE_DAMAGE_PERCENT,
        config.CLASS_DAMAGE_PERCENT,
        config.CLASS_ATTACK_DAMAGE_PERCENT,
        config.CLASS_ATTACK_SPEED_PERCENT,
        config.CLASS_SKILL_DAMAGE_PERCENT,
        config.CLASS_COOLDOWN_PERCENT,
        config.CLASS_OTHER_OFFENSIVE,
        config.CLASS_OTHER_NON_EVASION,
    ]
    for cat in fallback_order:
        opts = [(c, cl) for c, cl in known_safe if cl.category == cat]
        if opts:
            opts.sort(key=lambda pair: -(pair[1].value if pair[1].value is not None else -1))
            return opts[0]
    return None


# Map priority_order entry -> picker function
_PICKER_MAP: Dict[str, Callable[[list], Optional[Tuple]]] = {
    "P0_complete_equipment": _pick_complete,
    "P1_defense_percent": _pick_defense_percent,
    "P2a_slot_above_hp": _pick_upgrade_above_hp,
    "P2b_hp_percent": _pick_hp_percent,
    "P2c_slot_below_hp": _pick_upgrade_below_hp,
    "P3_unknown_slot_upgrade": _pick_upgrade_unknown_slot,
    "Fallback_offensive": _pick_fallback,
    "CRITICAL_DAMAGE_PERCENT": lambda ks: _pick_single_category(ks, config.CLASS_CRITICAL_DAMAGE_PERCENT),
    "CRITICAL_RATE_PERCENT": lambda ks: _pick_single_category(ks, config.CLASS_CRITICAL_RATE_PERCENT),
    "TRUE_DAMAGE_PERCENT": lambda ks: _pick_single_category(ks, config.CLASS_TRUE_DAMAGE_PERCENT),
    "COOLDOWN_PERCENT": lambda ks: _pick_single_category(ks, config.CLASS_COOLDOWN_PERCENT),
    "DAMAGE_PERCENT": lambda ks: _pick_single_category(ks, config.CLASS_DAMAGE_PERCENT),
    "SKILL_DAMAGE_PERCENT": lambda ks: _pick_single_category(ks, config.CLASS_SKILL_DAMAGE_PERCENT),
    "ATTACK_DAMAGE_PERCENT": lambda ks: _pick_single_category(ks, config.CLASS_ATTACK_DAMAGE_PERCENT),
    "ATTACK_SPEED_PERCENT": lambda ks: _pick_single_category(ks, config.CLASS_ATTACK_SPEED_PERCENT),
    "OTHER_OFFENSIVE": lambda ks: _pick_single_category(ks, config.CLASS_OTHER_OFFENSIVE),
    "OTHER_NON_EVASION": lambda ks: _pick_single_category(ks, config.CLASS_OTHER_NON_EVASION),
}


def decide(cards: list, classifications: list, currency: Optional[int],
           reroll_used: int, reroll_cost: Optional[int],
           altar_info: Optional[dict] = None) -> Dict[str, Any]:
    """Return the next action.

    Priority order is determined by config.priority_order (user-configurable
    via the dashboard). The engine iterates through priority_order and picks
    the first category that has a matching card.

    cards: list of Card (from recognizer)
    classifications: parallel list of Classification
    currency: available currency (int) or None if unreadable
    reroll_used: rerolls already spent on THIS screen (0, 1, or 2)
    reroll_cost: displayed cost for the NEXT reroll (int or None)
    altar_info: dict with "cost" and "button" keys for Upgrade Altar, or None
    """
    if not cards:
        return {"action": "no_screen", "reason": "No cards recognized on screen."}

    # Pair cards with classifications.
    paired = list(zip(cards, classifications))

    # Absolute bans: evasion and forbidden class (Mighty Conquerer) are never eligible.
    forbidden_categories = {
        config.CLASS_EVASION_FORBIDDEN,
        config.CLASS_CLASS_FORBIDDEN,
    }
    eligible = [(c, cl) for c, cl in paired if cl.category not in forbidden_categories]
    evasion_present = any(cl.category == config.CLASS_EVASION_FORBIDDEN for _, cl in paired)
    forbidden_class_present = any(
        cl.category == config.CLASS_CLASS_FORBIDDEN for _, cl in paired
    )

    # Separate unknowns (never auto-selected) from known-safe options.
    known_safe = [(c, cl) for c, cl in eligible if cl.category != config.CLASS_UNKNOWN]
    unknowns = [(c, cl) for c, cl in eligible if cl.category == config.CLASS_UNKNOWN]

    # ---- P-1: Class upgrade (Steadfast Valkyrie) — always highest priority ----
    class_upgrade_opts = [
        (c, cl) for c, cl in known_safe
        if cl.category == config.CLASS_CLASS_UPGRADE
    ]
    if class_upgrade_opts:
        class_upgrade_opts.sort(key=lambda pair: (
            -_rarity_rank(pair[1]),
            pair[0].name,
        ))
        c, cl = class_upgrade_opts[0]
        return {
            "action": "select", "card": c, "classification": cl,
            "reason": f"P-1 CLASS UPGRADE: {c.name} — highest priority class path. {cl.reason}",
        }

    # ---- Upgrade Altar (auto-click when affordable) ----
    if config.AUTO_UPGRADE_ALTAR and altar_info is not None:
        altar_cost = altar_info.get("cost")
        altar_affordable = (
            altar_cost is None
            or currency is None
            or currency >= altar_cost
        )
        if altar_affordable:
            return {
                "action": "upgrade_altar",
                "reason": f"Upgrade Altar affordable (cost {altar_cost}, currency {currency}). Auto-upgrading.",
                "altar_cost": altar_cost,
                "altar_button": altar_info.get("button"),
            }

    # ---- Iterate through user-configurable priority_order ----
    priority_order = getattr(config, "priority_order", None) or [
        "P0_complete_equipment",
        "P1_defense_percent",
        "P2a_slot_above_hp",
        "P2b_hp_percent",
        "P2c_slot_below_hp",
        "P3_unknown_slot_upgrade",
        "Fallback_offensive",
        "CRITICAL_DAMAGE_PERCENT",
        "CRITICAL_RATE_PERCENT",
        "TRUE_DAMAGE_PERCENT",
        "COOLDOWN_PERCENT",
    ]

    for entry in priority_order:
        picker = _PICKER_MAP.get(entry)
        if picker is None:
            continue
        result = picker(known_safe)
        if result is not None:
            c, cl = result
            entry_label = entry.replace("_", " ").title()
            return {
                "action": "select", "card": c, "classification": cl,
                "reason": f"{entry_label}: {c.name}. {cl.reason}",
            }

    # If there are no known-safe options at all (everything is Evasion or
    # UNKNOWN), do not click and do not burn a reroll: wait safely for a
    # recoverable screen.
    if not known_safe:
        detail = []
        if evasion_present:
            detail.append("Evasion card(s) present and banned")
        if unknowns:
            detail.append(f"{len(unknowns)} UNKNOWN card(s) not auto-selectable")
        return {
            "action": "wait_safe", "reason": "No safe selectable option; " + "; ".join(detail),
            "evasion_present": evasion_present,
            "unknown_count": len(unknowns),
        }

    # ---- No matching priority option found. Consider rerolls before fallback ----
    can_reroll = reroll_used < config.MAX_REROLLS_PER_SCREEN
    affordable = (reroll_cost is not None and (currency is None or currency >= reroll_cost))

    if can_reroll and affordable:
        reason_parts = []
        if forbidden_class_present:
            reason_parts.append(f"Forbidden class ({config.FORBIDDEN_CLASSES[0]}) present — banned")
        if evasion_present:
            reason_parts.append("Evasion card(s) present — banned")
        if not reason_parts:
            reason_parts.append("No priority option available")
        return {
            "action": "reroll", "reason":
            f"No priority option; {'; '.join(reason_parts)}. "
            f"Reroll {reroll_used + 1}/{config.MAX_REROLLS_PER_SCREEN} cost {reroll_cost}, "
            f"currency {currency}.",
            "reroll_cost": reroll_cost,
        }

    # Cannot or should not reroll -> fallback (or wait safe if nothing safe).
    fb = _pick_fallback(known_safe)
    if fb:
        c, cl = fb
        return {
            "action": "select", "card": c, "classification": cl,
            "reason": f"Fallback after rerolls exhausted: {c.name}. {cl.reason}",
        }

    # Nothing safe to select (everything is Evasion/forbidden/UNKNOWN).
    detail = []
    if evasion_present:
        detail.append("Evasion card(s) present and banned")
    if forbidden_class_present:
        detail.append(f"Forbidden class ({config.FORBIDDEN_CLASSES[0]}) present and banned")
    if unknowns:
        detail.append(f"{len(unknowns)} UNKNOWN card(s) not auto-selectable")
    return {
        "action": "wait_safe", "reason": "No safe selectable option; " + "; ".join(detail),
        "evasion_present": evasion_present,
        "forbidden_class_present": forbidden_class_present,
        "unknown_count": len(unknowns),
    }
