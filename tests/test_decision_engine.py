"""Unit tests for the WaifuOverlord artifact decision engine.

Covers all 25 required scenarios from the task specification. The decision
engine is pure logic: we construct Card/Classification objects directly and
assert on the action it returns.
"""

import sys
import os
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from decision_engine import decide
from artifact_classifier import Classification
import config

# -----------------------------------------------------------------------------
# Helpers
# -----------------------------------------------------------------------------
def card(idx, name, x=100.0, y=100.0):
    c = SimpleNamespace(index=idx, name=name, center=(x, y))
    c.attr_text = lambda: ""
    return c


def cl(category, slot=None, value=None, confidence=0.9, reason="test"):
    return Classification(category, slot, value, "%", confidence, reason)


def action_of(decision):
    return decision.get("action")


def selected_name(decision):
    c = decision.get("card")
    return c.name if c is not None else None


def base_kwargs(currency=100, reroll_used=0, reroll_cost=2):
    return dict(currency=currency, reroll_used=reroll_used, reroll_cost=reroll_cost)


class DecisionEngineTests(unittest.TestCase):

    # ---- P0 > P1 > P2 > P3 priority --------------------------------------

    def test_p0_complete_shield_beats_hp_percent(self):
        # 1. Complete Shield item versus percentage HP: choose complete item.
        cards = [card(0, "Aegis Shield"), card(1, "Health Charm")]
        classes = [
            cl(config.CLASS_COMPLETE_EQUIPMENT, "Shield"),
            cl(config.CLASS_HP_PERCENT, None, 20),
        ]
        d = decide(cards, classes, **base_kwargs())
        self.assertEqual(action_of(d), "select")
        self.assertEqual(selected_name(d), "Aegis Shield")

    def test_p0_complete_item_beats_defense_percent(self):
        # 2. Complete item versus Defense: choose complete item.
        cards = [card(0, "Iron Belt"), card(1, "Defense Stone")]
        classes = [
            cl(config.CLASS_COMPLETE_EQUIPMENT, "Belt"),
            cl(config.CLASS_DEFENSE_PERCENT, None, 30),
        ]
        d = decide(cards, classes, **base_kwargs())
        self.assertEqual(action_of(d), "select")
        self.assertEqual(selected_name(d), "Iron Belt")

    def test_complete_item_with_evasion_is_rejected(self):
        # 3. Complete item containing Evasion: reject it (never selected).
        cards = [card(0, "Cursed Shield"), card(1, "Defense Talisman")]
        classes = [
            cl(config.CLASS_EVASION_FORBIDDEN, "Shield"),
            cl(config.CLASS_DEFENSE_PERCENT, None, 25),
        ]
        d = decide(cards, classes, **base_kwargs())
        self.assertEqual(action_of(d), "select")
        self.assertEqual(selected_name(d), "Defense Talisman")

    def test_defense_highest_percent_wins(self):
        # 4. Defense +31% versus Defense +23%: choose +31%.
        cards = [card(0, "Defense A"), card(1, "Defense B")]
        classes = [
            cl(config.CLASS_DEFENSE_PERCENT, None, 23),
            cl(config.CLASS_DEFENSE_PERCENT, None, 31),
        ]
        d = decide(cards, classes, **base_kwargs())
        self.assertEqual(action_of(d), "select")
        self.assertEqual(selected_name(d), "Defense B")

    def test_hp_highest_percent_wins(self):
        # 5. HP +23% versus HP +15%: choose +23%.
        cards = [card(0, "HP A"), card(1, "HP B")]
        classes = [
            cl(config.CLASS_HP_PERCENT, None, 15),
            cl(config.CLASS_HP_PERCENT, None, 23),
        ]
        d = decide(cards, classes, **base_kwargs())
        self.assertEqual(action_of(d), "select")
        self.assertEqual(selected_name(d), "HP B")

    def test_hp_beats_gloves_upgrade(self):
        # 6. HP versus +1 Gloves: choose HP.
        cards = [card(0, "Gloves +1"), card(1, "Health Charm")]
        classes = [
            cl(config.CLASS_EQUIPMENT_UPGRADE, "Gloves"),
            cl(config.CLASS_HP_PERCENT, None, 20),
        ]
        d = decide(cards, classes, **base_kwargs())
        self.assertEqual(action_of(d), "select")
        self.assertEqual(selected_name(d), "Health Charm")

    def test_shield_upgrade_beats_gloves_upgrade(self):
        # 7. +1 Shield versus +1 Gloves: choose Shield.
        cards = [card(0, "Gloves +1"), card(1, "Shield +1")]
        classes = [
            cl(config.CLASS_EQUIPMENT_UPGRADE, "Gloves"),
            cl(config.CLASS_EQUIPMENT_UPGRADE, "Shield"),
        ]
        d = decide(cards, classes, **base_kwargs())
        self.assertEqual(action_of(d), "select")
        self.assertEqual(selected_name(d), "Shield +1")

    def test_belt_upgrade_beats_chestplate_upgrade(self):
        # 8. +1 Belt versus +1 Chestplate: choose Belt.
        cards = [card(0, "Chestplate +1"), card(1, "Belt +1")]
        classes = [
            cl(config.CLASS_EQUIPMENT_UPGRADE, "Chestplate"),
            cl(config.CLASS_EQUIPMENT_UPGRADE, "Belt"),
        ]
        d = decide(cards, classes, **base_kwargs())
        self.assertEqual(action_of(d), "select")
        self.assertEqual(selected_name(d), "Belt +1")

    def test_helmet_upgrade_beats_boots_upgrade(self):
        # 9. +1 Helmet versus +1 Boots: choose Helmet.
        cards = [card(0, "Boots +1"), card(1, "Helmet +1")]
        classes = [
            cl(config.CLASS_EQUIPMENT_UPGRADE, "Boots"),
            cl(config.CLASS_EQUIPMENT_UPGRADE, "Helmet"),
        ]
        d = decide(cards, classes, **base_kwargs())
        self.assertEqual(action_of(d), "select")
        self.assertEqual(selected_name(d), "Helmet +1")

    def test_rarity_does_not_override_slot_order(self):
        # 10. Rarity must not override equipment-slot preference.
        cards = [card(0, "Ring of Power"), card(1, "Wooden Shield")]
        classes = [
            cl(config.CLASS_COMPLETE_EQUIPMENT, "Ring"),
            cl(config.CLASS_COMPLETE_EQUIPMENT, "Shield"),
        ]
        d = decide(cards, classes, **base_kwargs())
        self.assertEqual(action_of(d), "select")
        self.assertEqual(selected_name(d), "Wooden Shield")

    # ---- New priority: +1 upgrades above/below HP% -----------------------

    def test_p2a_upgrade_above_hp_chestplate_beats_hp(self):
        # +1 Chestplate outranks +HP%.
        cards = [card(0, "Health Charm"), card(1, "Chestplate +1")]
        classes = [
            cl(config.CLASS_HP_PERCENT, None, 20),
            cl(config.CLASS_EQUIPMENT_UPGRADE, "Chestplate"),
        ]
        d = decide(cards, classes, **base_kwargs())
        self.assertEqual(action_of(d), "select")
        self.assertEqual(selected_name(d), "Chestplate +1")

    def test_p2a_upgrade_above_hp_shield_beats_hp(self):
        cards = [card(0, "Health Charm"), card(1, "Shield +1")]
        classes = [
            cl(config.CLASS_HP_PERCENT, None, 20),
            cl(config.CLASS_EQUIPMENT_UPGRADE, "Shield"),
        ]
        d = decide(cards, classes, **base_kwargs())
        self.assertEqual(action_of(d), "select")
        self.assertEqual(selected_name(d), "Shield +1")

    def test_p2a_upgrade_above_hp_belt_beats_hp(self):
        cards = [card(0, "Health Charm"), card(1, "Belt +1")]
        classes = [
            cl(config.CLASS_HP_PERCENT, None, 20),
            cl(config.CLASS_EQUIPMENT_UPGRADE, "Belt"),
        ]
        d = decide(cards, classes, **base_kwargs())
        self.assertEqual(action_of(d), "select")
        self.assertEqual(selected_name(d), "Belt +1")

    def test_p2a_upgrade_above_hp_necklace_beats_hp(self):
        cards = [card(0, "Health Charm"), card(1, "Necklace +1")]
        classes = [
            cl(config.CLASS_HP_PERCENT, None, 20),
            cl(config.CLASS_EQUIPMENT_UPGRADE, "Necklace"),
        ]
        d = decide(cards, classes, **base_kwargs())
        self.assertEqual(action_of(d), "select")
        self.assertEqual(selected_name(d), "Necklace +1")

    def test_p2a_upgrade_above_hp_helmet_beats_hp(self):
        cards = [card(0, "Health Charm"), card(1, "Helmet +1")]
        classes = [
            cl(config.CLASS_HP_PERCENT, None, 20),
            cl(config.CLASS_EQUIPMENT_UPGRADE, "Helmet"),
        ]
        d = decide(cards, classes, **base_kwargs())
        self.assertEqual(action_of(d), "select")
        self.assertEqual(selected_name(d), "Helmet +1")

    def test_p2a_upgrade_above_hp_boots_beats_hp(self):
        cards = [card(0, "Health Charm"), card(1, "Boots +1")]
        classes = [
            cl(config.CLASS_HP_PERCENT, None, 20),
            cl(config.CLASS_EQUIPMENT_UPGRADE, "Boots"),
        ]
        d = decide(cards, classes, **base_kwargs())
        self.assertEqual(action_of(d), "select")
        self.assertEqual(selected_name(d), "Boots +1")

    def test_p2b_hp_beats_p2c_ring_upgrade(self):
        # +HP% outranks +1 Ring.
        cards = [card(0, "Health Charm"), card(1, "Ring +1")]
        classes = [
            cl(config.CLASS_HP_PERCENT, None, 20),
            cl(config.CLASS_EQUIPMENT_UPGRADE, "Ring"),
        ]
        d = decide(cards, classes, **base_kwargs())
        self.assertEqual(action_of(d), "select")
        self.assertEqual(selected_name(d), "Health Charm")

    def test_p2b_hp_beats_p2c_gloves_upgrade(self):
        # +HP% outranks +1 Gloves.
        cards = [card(0, "Health Charm"), card(1, "Gloves +1")]
        classes = [
            cl(config.CLASS_HP_PERCENT, None, 20),
            cl(config.CLASS_EQUIPMENT_UPGRADE, "Gloves"),
        ]
        d = decide(cards, classes, **base_kwargs())
        self.assertEqual(action_of(d), "select")
        self.assertEqual(selected_name(d), "Health Charm")

    def test_p2b_hp_beats_p2c_weapon_upgrade(self):
        # +HP% outranks +1 Weapon.
        cards = [card(0, "Health Charm"), card(1, "Weapon +1")]
        classes = [
            cl(config.CLASS_HP_PERCENT, None, 20),
            cl(config.CLASS_EQUIPMENT_UPGRADE, "Weapon"),
        ]
        d = decide(cards, classes, **base_kwargs())
        self.assertEqual(action_of(d), "select")
        self.assertEqual(selected_name(d), "Health Charm")

    # ---- P0 vs P3 regression (real screenshots) --------------------------

    def test_complete_equipment_beats_two_p3_upgrades(self):
        # P0 complete item beats multiple P3 "+1 level" upgrades.
        cards = [card(0, "Messenger of the seven roads"), card(1, "Ring of whispering flame"), card(2, "Combat one-handed sword")]
        classes = [
            cl(config.CLASS_COMPLETE_EQUIPMENT, None),
            cl(config.CLASS_EQUIPMENT_UPGRADE, "Ring"),
            cl(config.CLASS_EQUIPMENT_UPGRADE, "Weapon"),
        ]
        d = decide(cards, classes, **base_kwargs())
        self.assertEqual(action_of(d), "select")
        self.assertEqual(selected_name(d), "Messenger of the seven roads")

    def test_plus_one_level_is_p3_not_p0_even_with_rarity(self):
        # "+1 To Your Current Item's Level" is P3 even on a LEGENDARY ring.
        cards = [card(0, "Ring of whispering flame"), card(1, "Health Charm")]
        classes = [
            cl(config.CLASS_EQUIPMENT_UPGRADE, "Ring"),
            cl(config.CLASS_HP_PERCENT, None, 20),
        ]
        d = decide(cards, classes, **base_kwargs(currency=1, reroll_used=0, reroll_cost=2))
        self.assertEqual(action_of(d), "select")
        self.assertEqual(selected_name(d), "Health Charm")

    # ---- Regression: Chestplate+1 must beat Weapon+1 (user-reported bug) --

    def test_chestplate_upgrade_beats_weapon_upgrade(self):
        # P2a (Chestplate above HP) beats P2c (Weapon below HP).
        cards = [card(0, "Weapon +1"), card(1, "Chestplate +1")]
        classes = [
            cl(config.CLASS_EQUIPMENT_UPGRADE, "Weapon"),
            cl(config.CLASS_EQUIPMENT_UPGRADE, "Chestplate"),
        ]
        d = decide(cards, classes, **base_kwargs())
        self.assertEqual(action_of(d), "select")
        self.assertEqual(selected_name(d), "Chestplate +1")

    def test_shield_upgrade_beats_weapon_upgrade(self):
        cards = [card(0, "Weapon +1"), card(1, "Shield +1")]
        classes = [
            cl(config.CLASS_EQUIPMENT_UPGRADE, "Weapon"),
            cl(config.CLASS_EQUIPMENT_UPGRADE, "Shield"),
        ]
        d = decide(cards, classes, **base_kwargs())
        self.assertEqual(action_of(d), "select")
        self.assertEqual(selected_name(d), "Shield +1")

    def test_belt_upgrade_beats_weapon_upgrade(self):
        cards = [card(0, "Weapon +1"), card(1, "Belt +1")]
        classes = [
            cl(config.CLASS_EQUIPMENT_UPGRADE, "Weapon"),
            cl(config.CLASS_EQUIPMENT_UPGRADE, "Belt"),
        ]
        d = decide(cards, classes, **base_kwargs())
        self.assertEqual(action_of(d), "select")
        self.assertEqual(selected_name(d), "Belt +1")

    def test_necklace_upgrade_beats_weapon_upgrade(self):
        cards = [card(0, "Weapon +1"), card(1, "Necklace +1")]
        classes = [
            cl(config.CLASS_EQUIPMENT_UPGRADE, "Weapon"),
            cl(config.CLASS_EQUIPMENT_UPGRADE, "Necklace"),
        ]
        d = decide(cards, classes, **base_kwargs())
        self.assertEqual(action_of(d), "select")
        self.assertEqual(selected_name(d), "Necklace +1")

    def test_helmet_upgrade_beats_weapon_upgrade(self):
        cards = [card(0, "Weapon +1"), card(1, "Helmet +1")]
        classes = [
            cl(config.CLASS_EQUIPMENT_UPGRADE, "Weapon"),
            cl(config.CLASS_EQUIPMENT_UPGRADE, "Helmet"),
        ]
        d = decide(cards, classes, **base_kwargs())
        self.assertEqual(action_of(d), "select")
        self.assertEqual(selected_name(d), "Helmet +1")

    def test_boots_upgrade_beats_weapon_upgrade(self):
        cards = [card(0, "Weapon +1"), card(1, "Boots +1")]
        classes = [
            cl(config.CLASS_EQUIPMENT_UPGRADE, "Weapon"),
            cl(config.CLASS_EQUIPMENT_UPGRADE, "Boots"),
        ]
        d = decide(cards, classes, **base_kwargs())
        self.assertEqual(action_of(d), "select")
        self.assertEqual(selected_name(d), "Boots +1")

    def test_unknown_slot_upgrade_selected_after_hp_before_fallback(self):
        # Upgrade with undetected slot (slot=None) is P3: after HP, before fallback.
        cards = [card(0, "Health Charm"), card(1, "Mystery Item +1")]
        classes = [
            cl(config.CLASS_HP_PERCENT, None, 20),
            cl(config.CLASS_EQUIPMENT_UPGRADE, None),
        ]
        d = decide(cards, classes, **base_kwargs())
        self.assertEqual(action_of(d), "select")
        self.assertEqual(selected_name(d), "Health Charm")

    def test_unknown_slot_upgrade_selected_when_no_hp(self):
        # With no HP option, unknown-slot upgrade is selected at P3.
        cards = [card(0, "Mystery Item +1"), card(1, "Damage Charm")]
        classes = [
            cl(config.CLASS_EQUIPMENT_UPGRADE, None),
            cl(config.CLASS_DAMAGE_PERCENT, None, 15),
        ]
        d = decide(cards, classes, **base_kwargs(currency=1, reroll_used=0, reroll_cost=2))
        self.assertEqual(action_of(d), "select")
        self.assertEqual(selected_name(d), "Mystery Item +1")

    def test_plus_one_upgrade_beats_critical_damage(self):
        # +1 upgrade (P2/P3) must beat Critical Damage (fallback).
        cards = [card(0, "Critical Damage"), card(1, "Ring +1")]
        classes = [
            cl(config.CLASS_DAMAGE_PERCENT, None, 44),
            cl(config.CLASS_EQUIPMENT_UPGRADE, "Ring"),
        ]
        d = decide(cards, classes, **base_kwargs())
        self.assertEqual(action_of(d), "select")
        self.assertEqual(selected_name(d), "Ring +1")

    # ---- Regression: Helm+1 must beat Skill Damage (user-reported bug) ----

    def test_helm_upgrade_beats_skill_damage(self):
        # P2a (Helmet above HP) beats fallback (Skill Damage).
        cards = [card(0, "Skill Damage Charm"), card(1, "Helm +1")]
        classes = [
            cl(config.CLASS_SKILL_DAMAGE_PERCENT, None, 20),
            cl(config.CLASS_EQUIPMENT_UPGRADE, "Helmet"),
        ]
        d = decide(cards, classes, **base_kwargs())
        self.assertEqual(action_of(d), "select")
        self.assertEqual(selected_name(d), "Helm +1")

    def test_unknown_slot_upgrade_beats_skill_damage(self):
        # Even with undetected slot, an upgrade beats skill damage fallback (P3 before fallback).
        cards = [card(0, "Skill Damage Charm"), card(1, "Mystery Item +1")]
        classes = [
            cl(config.CLASS_SKILL_DAMAGE_PERCENT, None, 20),
            cl(config.CLASS_EQUIPMENT_UPGRADE, None),
        ]
        d = decide(cards, classes, **base_kwargs())
        self.assertEqual(action_of(d), "select")
        self.assertEqual(selected_name(d), "Mystery Item +1")

    # ---- Reroll ----------------------------------------------------------

    def test_no_qualifying_card_rerolls_once_if_affordable(self):
        # 11. No qualifying card: perform first reroll if affordable.
        cards = [card(0, "Damage Stone")]
        classes = [cl(config.CLASS_DAMAGE_PERCENT, None, 20)]
        d = decide(cards, classes, **base_kwargs(currency=100, reroll_used=0, reroll_cost=2))
        self.assertEqual(action_of(d), "reroll")

    def test_first_reroll_yields_qualifying_no_second_reroll(self):
        # 12. First reroll yields a qualifying option: select it without a second reroll.
        cards = [card(0, "Defense Talisman")]
        classes = [cl(config.CLASS_DEFENSE_PERCENT, None, 20)]
        # reroll_used == 1 means the first reroll already happened; a P1 option
        # now exists, so we must select rather than burn a second reroll.
        d = decide(cards, classes, **base_kwargs(currency=100, reroll_used=1, reroll_cost=4))
        self.assertEqual(action_of(d), "select")
        self.assertEqual(selected_name(d), "Defense Talisman")

    def test_first_reroll_fails_second_reroll_if_affordable(self):
        # 13. First reroll fails: perform second reroll if affordable.
        cards = [card(0, "Damage Stone")]
        classes = [cl(config.CLASS_DAMAGE_PERCENT, None, 20)]
        d = decide(cards, classes, **base_kwargs(currency=100, reroll_used=1, reroll_cost=4))
        self.assertEqual(action_of(d), "reroll")

    def test_second_reroll_yields_qualifying_select_it(self):
        # 14. Second reroll yields a qualifying option: select it.
        cards = [card(0, "Defense Talisman")]
        classes = [cl(config.CLASS_DEFENSE_PERCENT, None, 20)]
        d = decide(cards, classes, **base_kwargs(currency=100, reroll_used=2, reroll_cost=4))
        self.assertEqual(action_of(d), "select")
        self.assertEqual(selected_name(d), "Defense Talisman")

    def test_two_unsuccessful_rerolls_choose_best_fallback(self):
        # 15. Two unsuccessful rerolls: choose best non-Evasion fallback.
        cards = [card(0, "Attack Speed Ring"), card(1, "Damage Amulet")]
        classes = [
            cl(config.CLASS_ATTACK_SPEED_PERCENT, None, 25),
            cl(config.CLASS_DAMAGE_PERCENT, None, 20),
        ]
        d = decide(cards, classes, **base_kwargs(currency=100, reroll_used=2, reroll_cost=4))
        self.assertEqual(action_of(d), "select")
        self.assertEqual(selected_name(d), "Damage Amulet")

    def test_fallback_follows_order_damage_before_attack_speed(self):
        # 16. Damage versus Attack Speed fallback: follow fallback order.
        cards = [card(0, "Speed Ring"), card(1, "Damage Amulet")]
        classes = [
            cl(config.CLASS_ATTACK_SPEED_PERCENT, None, 40),
            cl(config.CLASS_DAMAGE_PERCENT, None, 20),
        ]
        d = decide(cards, classes, **base_kwargs(currency=100, reroll_used=2, reroll_cost=4))
        self.assertEqual(action_of(d), "select")
        self.assertEqual(selected_name(d), "Damage Amulet")

    def test_higher_same_type_offensive_percentage_wins(self):
        # 17. Higher same-type offensive percentage wins.
        cards = [card(0, "Damage A"), card(1, "Damage B")]
        classes = [
            cl(config.CLASS_DAMAGE_PERCENT, None, 20),
            cl(config.CLASS_DAMAGE_PERCENT, None, 35),
        ]
        d = decide(cards, classes, **base_kwargs(currency=100, reroll_used=2, reroll_cost=4))
        self.assertEqual(action_of(d), "select")
        self.assertEqual(selected_name(d), "Damage B")

    # ---- Evasion ban -----------------------------------------------------

    def test_evasion_never_selected(self):
        # 18. Evasion must never be selected.
        cards = [card(0, "Evasion Cloak"), card(1, "Damage Amulet")]
        classes = [
            cl(config.CLASS_EVASION_FORBIDDEN, None, 50),
            cl(config.CLASS_DAMAGE_PERCENT, None, 10),
        ]
        # Currency too low to reroll -> must fall back to the non-evasion card,
        # never select the Evasion card.
        d = decide(cards, classes, **base_kwargs(currency=1, reroll_used=0, reroll_cost=2))
        self.assertEqual(action_of(d), "select")
        self.assertEqual(selected_name(d), "Damage Amulet")

    def test_all_cards_evasion_do_not_click(self):
        # 19. All cards contain Evasion: do not click.
        cards = [card(0, "Evasion Cloak"), card(1, "Evasion Ring")]
        classes = [
            cl(config.CLASS_EVASION_FORBIDDEN, None, 50),
            cl(config.CLASS_EVASION_FORBIDDEN, None, 30),
        ]
        d = decide(cards, classes, **base_kwargs())
        self.assertEqual(action_of(d), "wait_safe")
        self.assertIsNone(d.get("card"))

    # ---- Currency / reroll cost ------------------------------------------

    def test_insufficient_currency_no_unaffordable_reroll(self):
        # 20. Insufficient currency: do not attempt an unaffordable reroll.
        cards = [card(0, "Unknown Thing")]
        classes = [cl(config.CLASS_UNKNOWN, None)]
        # No P0-P3, reroll would be needed but currency (1) < cost (2).
        d = decide(cards, classes, **base_kwargs(currency=1, reroll_used=0, reroll_cost=2))
        self.assertNotEqual(action_of(d), "reroll")

    def test_use_displayed_reroll_cost_not_expected(self):
        # 21. Reroll cost differs from expected: use displayed cost.
        cards = [card(0, "Unknown Thing")]
        classes = [cl(config.CLASS_UNKNOWN, None)]
        # Displayed cost 4 > currency 3 -> unaffordable -> no reroll.
        # (If code wrongly assumed expected cost 2, it would reroll.)
        d = decide(cards, classes, **base_kwargs(currency=3, reroll_used=0, reroll_cost=4))
        self.assertNotEqual(action_of(d), "reroll")

    # ---- Edge cases ------------------------------------------------------

    def test_empty_screen_no_selection(self):
        # 22. Delayed/empty rendering: wait before evaluating (no cards).
        d = decide([], [], **base_kwargs())
        self.assertEqual(action_of(d), "no_screen")

    def test_unknown_card_not_unsafe_selected(self):
        # 24. Unknown card: do not make an unsafe selection.
        cards = [card(0, "Mystery Object")]
        classes = [cl(config.CLASS_UNKNOWN, None)]
        d = decide(cards, classes, **base_kwargs())
        self.assertEqual(action_of(d), "wait_safe")
        self.assertIsNone(d.get("card"))

    # ---- Duplicate click guard -------------------------------------------

    def test_duplicate_click_suppressed(self):
        # 23. Duplicate screen: do not double-click.
        from selection_executor import ClickGuard
        guard = ClickGuard()
        c = card(0, "Defense Talisman")
        self.assertTrue(guard.ok_to_click("screen_0001", c))
        guard.mark_click("screen_0001", c)
        self.assertFalse(guard.ok_to_click("screen_0001", c))
        guard.release()
        # Different card on same screen is OK.
        c2 = card(1, "Other Talisman")
        self.assertTrue(guard.ok_to_click("screen_0001", c2))


class BrowserDisconnectTests(unittest.TestCase):

    def test_browser_disconnect_reported(self):
        # 25. Browser disconnect: recover or stop safely.
        from unittest import mock
        from session_monitor import SessionMonitor
        mon = SessionMonitor()
        with mock.patch("session_monitor.is_connected", return_value=False):
            status = mon.check()
        self.assertFalse(status["alive"])
        self.assertEqual(mon.disconnections, 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
