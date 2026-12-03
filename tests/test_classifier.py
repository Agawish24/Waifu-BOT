"""Unit tests for the artifact classifier (pure logic, no browser/OCR)."""

import sys
import os
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from artifact_classifier import classify_card
import config


class ClassifierTests(unittest.TestCase):

    def cat(self, name, attributes=(), raw_text=""):
        return classify_card(name, list(attributes), raw_text)

    def test_defense_percent_parsed(self):
        c = self.cat("Defense", ["+23% Defense"], "Defense +23% Defense")
        self.assertEqual(c.category, config.CLASS_DEFENSE_PERCENT)
        self.assertEqual(c.value, 23)
        self.assertEqual(c.unit, "%")

    def test_defense_percent_no_space(self):
        c = self.cat("Defense", ["+27%Defense"], "Defense +27%Defense")
        self.assertEqual(c.category, config.CLASS_DEFENSE_PERCENT)
        self.assertEqual(c.value, 27)

    def test_hp_percent_parsed(self):
        c = self.cat("Health Charm", ["+23% HP"], "Health Charm +23% HP")
        self.assertEqual(c.category, config.CLASS_HP_PERCENT)
        self.assertEqual(c.value, 23)

    def test_maximum_health_percent(self):
        c = self.cat("Heart", ["+15% Maximum Health"], "+15% Maximum Health")
        self.assertEqual(c.category, config.CLASS_HP_PERCENT)
        self.assertEqual(c.value, 15)

    def test_equipment_upgrade_level(self):
        c = self.cat("Archmage's fingers", ["+1 To Your Current Item's Level"],
                     "+1 To Your Current Item's Level")
        self.assertEqual(c.category, config.CLASS_EQUIPMENT_UPGRADE)

    def test_equipment_upgrade_slot(self):
        c = self.cat("Gloves", ["+1 Gloves"], "+1 Gloves")
        self.assertEqual(c.category, config.CLASS_EQUIPMENT_UPGRADE)
        self.assertEqual(c.slot, "Gloves")

    def test_equipment_upgrade_ring_alias_fingers(self):
        c = self.cat("Ring of Power", ["+1 Ring"], "+1 Ring")
        self.assertEqual(c.category, config.CLASS_EQUIPMENT_UPGRADE)
        self.assertEqual(c.slot, "Ring")

    def test_evasion_forbidden(self):
        c = self.cat("Evasion Cloak", ["+15% Evasion"], "+15% Evasion")
        self.assertEqual(c.category, config.CLASS_EVASION_FORBIDDEN)

    def test_evasion_forbidden_even_high_rarity(self):
        c = self.cat("Divine Cloak", ["+50% Evasion", "ETERNAL"], "+50% Evasion ETERNAL")
        self.assertEqual(c.category, config.CLASS_EVASION_FORBIDDEN)

    def test_complete_equipment_shield(self):
        c = self.cat("Aegis Shield", ["+12% Defense", "+8% HP"], "Aegis Shield Shield +12% Defense +8% HP")
        self.assertEqual(c.category, config.CLASS_COMPLETE_EQUIPMENT)
        self.assertEqual(c.slot, "Shield")

    def test_complete_equipment_belt(self):
        c = self.cat("Iron Belt", ["+10% Defense"], "Iron Belt RARE Belt +10% Defense")
        self.assertEqual(c.category, config.CLASS_COMPLETE_EQUIPMENT)
        self.assertEqual(c.slot, "Belt")

    def test_unknown_gibberish(self):
        c = self.cat("Mystery Object", ["xyzzy"], "xyzzy")
        self.assertEqual(c.category, config.CLASS_UNKNOWN)

    def test_unparsed_percent_defense_keyword_is_unknown(self):
        c = self.cat("Stone", ["Defense"], "Defense")
        self.assertEqual(c.category, config.CLASS_UNKNOWN)

    def test_damage_fallback(self):
        c = self.cat("Damage Charm", ["+20% Damage"], "+20% Damage")
        self.assertEqual(c.category, config.CLASS_DAMAGE_PERCENT)
        self.assertEqual(c.value, 20)

    def test_skill_damage_fallback(self):
        c = self.cat("Skill Charm", ["+12% Skill Damage"], "+12% Skill Damage")
        self.assertEqual(c.category, config.CLASS_SKILL_DAMAGE_PERCENT)
        self.assertEqual(c.value, 12)

    def test_attack_damage_fallback(self):
        c = self.cat("Damage Charm", ["+8% Attack Damage"], "+8% Attack Damage")
        self.assertEqual(c.category, config.CLASS_ATTACK_DAMAGE_PERCENT)
        self.assertEqual(c.value, 8)

    def test_attack_speed_fallback(self):
        c = self.cat("Speed Charm", ["+20% Attack Speed"], "+20% Attack Speed")
        self.assertEqual(c.category, config.CLASS_ATTACK_SPEED_PERCENT)
        self.assertEqual(c.value, 20)

    def test_plus_one_upgrade_with_ocr_spacing_is_not_unknown(self):
        # "+1 To Your CurrentItem's Level" (OCR spacing issue) must be
        # EQUIPMENT_UPGRADE, not UNKNOWN, so it beats Critical Damage fallback.
        c = self.cat("Ring of Power", ["+1 To Your", "CurrentItem's", "Level"],
                     "+1 To Your CurrentItem's Level")
        self.assertEqual(c.category, config.CLASS_EQUIPMENT_UPGRADE)

    def test_plus_one_defense_complete_item_is_not_upgrade(self):
        # "+1% Defense" on a complete item must NOT be misclassified as
        # EQUIPMENT_UPGRADE — it has no upgrade keyword.
        c = self.cat("Iron Shield", ["+1% Defense", "+5% HP"],
                     "Iron Shield RARE Shield +1% Defense +5% HP")
        self.assertEqual(c.category, config.CLASS_COMPLETE_EQUIPMENT)


if __name__ == "__main__":
    unittest.main(verbosity=2)
