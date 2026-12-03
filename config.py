"""WaifuOverlord browser automation worker — configuration.

All paths are absolute under C:/Users/gawis/waifuoverlord_bot so the tool is
location-independent within this machine. The 24-hour worker writes state and
logs here and runs independently of the Hermes conversation.
"""

import os

# -----------------------------------------------------------------------------
# Project layout
# -----------------------------------------------------------------------------
PROJECT_DIR = r"C:/Users/gawis/waifuoverlord_bot"
LOGS_DIR = os.path.join(PROJECT_DIR, "logs")
SCREENSHOTS_DIR = os.path.join(PROJECT_DIR, "screenshots")
REPORTS_DIR = os.path.join(PROJECT_DIR, "reports")
STATE_DIR = os.path.join(PROJECT_DIR, "state")

EVENTS_LOG = os.path.join(LOGS_DIR, "events.jsonl")
SESSION_LOG = os.path.join(LOGS_DIR, "session.log")
STABILITY_LOG = os.path.join(LOGS_DIR, "stability.jsonl")
FINAL_REPORT = os.path.join(REPORTS_DIR, "final_report.md")

STATE_FILE = os.path.join(STATE_DIR, "worker_state.json")

# -----------------------------------------------------------------------------
# Screen / display
# -----------------------------------------------------------------------------
SCREEN_WIDTH = 1920
SCREEN_HEIGHT = 1080
GAME_URL = "https://waifuoverlord.com"

# -----------------------------------------------------------------------------
# Equipment preference orders (P0 complete items and P3 upgrades)
# Rarity does NOT override slot order.
# -----------------------------------------------------------------------------
SLOT_ORDER_P0 = [
    "Shield", "Belt", "Chestplate", "Helmet", "Necklace",
    "Boots", "Gloves", "Ring", "Weapon",
]
SLOT_ORDER_P3 = list(SLOT_ORDER_P0)  # identical order for upgrades

# Slots whose +1 upgrade outranks HP (P2a tier).
UPGRADE_SLOTS_ABOVE_HP = {"Chestplate", "Shield", "Belt", "Necklace", "Helmet", "Boots"}
# Slots whose +1 upgrade ranks below HP (P2c tier).
UPGRADE_SLOTS_BELOW_HP = {"Ring", "Gloves", "Weapon"}

# Rarity hierarchy (lowest -> highest). Eternal is the best.
RARITY_ORDER = [
    "Common", "Uncommon", "Rare", "Epic", "Legendary", "Mythic", "Holy", "Divine", "Eternal",
]
RARITY_RANK = {r: i for i, r in enumerate(RARITY_ORDER)}

# -----------------------------------------------------------------------------
# Class upgrade hierarchy
# -----------------------------------------------------------------------------
# Steadfast Valkyrie is the desired class path - highest priority (above P0)
CLASS_CLASS_UPGRADE = "CLASS_UPGRADE"
CLASS_CLASS_FORBIDDEN = "CLASS_UPGRADE_FORBIDDEN"  # Mighty Conquerer - never select

# Class priority order (highest first)
CLASS_PRIORITY_ORDER = ["Steadfast Valkyrie"]

# Forbidden class paths - never select these
FORBIDDEN_CLASSES = ["Mighty Conquerer"]

CLASS_ALIASES = {
    "steadfast valkyrie": "Steadfast Valkyrie",
    "mighty conquerer": "Mighty Conquerer",
}

SLOT_ALIASES = {
    "shield": "Shield", "belt": "Belt", "chestplate": "Chestplate",
    "helmet": "Helmet", "necklace": "Necklace", "boots": "Boots",
    "gloves": "Gloves", "ring": "Ring", "weapon": "Weapon",
}

# -----------------------------------------------------------------------------
# Classification categories (artifact_classifier.py)
# -----------------------------------------------------------------------------
CLASS_COMPLETE_EQUIPMENT = "COMPLETE_EQUIPMENT"
CLASS_DEFENSE_PERCENT = "DEFENSE_PERCENT"
CLASS_HP_PERCENT = "HP_PERCENT"
CLASS_EQUIPMENT_UPGRADE = "EQUIPMENT_UPGRADE"
CLASS_DAMAGE_PERCENT = "DAMAGE_PERCENT"
CLASS_SKILL_DAMAGE_PERCENT = "SKILL_DAMAGE_PERCENT"
CLASS_ATTACK_DAMAGE_PERCENT = "ATTACK_DAMAGE_PERCENT"
CLASS_ATTACK_SPEED_PERCENT = "ATTACK_SPEED_PERCENT"
CLASS_CRITICAL_RATE_PERCENT = "CRITICAL_RATE_PERCENT"
CLASS_CRITICAL_DAMAGE_PERCENT = "CRITICAL_DAMAGE_PERCENT"
CLASS_TRUE_DAMAGE_PERCENT = "TRUE_DAMAGE_PERCENT"
CLASS_COOLDOWN_PERCENT = "COOLDOWN_PERCENT"
CLASS_OTHER_OFFENSIVE = "OTHER_OFFENSIVE"
CLASS_OTHER_NON_EVASION = "OTHER_NON_EVASION"
CLASS_EVASION_FORBIDDEN = "EVASION_FORBIDDEN"
CLASS_UNKNOWN = "UNKNOWN"
CLASS_UPGRADE_ALTAR = "UPGRADE_ALTAR"  # action button (like REROLL), not a card

ALL_CLASSIFICATIONS = [
    CLASS_COMPLETE_EQUIPMENT, CLASS_DEFENSE_PERCENT, CLASS_HP_PERCENT,
    CLASS_EQUIPMENT_UPGRADE, CLASS_DAMAGE_PERCENT, CLASS_SKILL_DAMAGE_PERCENT,
    CLASS_ATTACK_DAMAGE_PERCENT, CLASS_ATTACK_SPEED_PERCENT,
    CLASS_CRITICAL_RATE_PERCENT, CLASS_CRITICAL_DAMAGE_PERCENT,
    CLASS_TRUE_DAMAGE_PERCENT, CLASS_COOLDOWN_PERCENT,
    CLASS_OTHER_OFFENSIVE, CLASS_OTHER_NON_EVASION,
    CLASS_EVASION_FORBIDDEN, CLASS_UNKNOWN, CLASS_UPGRADE_ALTAR,
]

# -----------------------------------------------------------------------------
# Reroll policy
# -----------------------------------------------------------------------------
MAX_REROLLS_PER_SCREEN = 2
EXPECTED_FIRST_REROLL_COST = 2
EXPECTED_SECOND_REROLL_COST = 4
# Always use the DISPLAYED cost, never assume.

# -----------------------------------------------------------------------------
# Upgrade Altar policy
# -----------------------------------------------------------------------------
AUTO_UPGRADE_ALTAR = True          # auto-click Upgrade Altar when affordable
UPGRADE_ALTAR_KEYWORDS = ("upgrade altar", "upgradealtar", "altar of blessings")
EXPECTED_UPGRADE_ALTAR_COST = 100  # displayed cost may vary; always verify

# -----------------------------------------------------------------------------
# Auto-clean policy (keeps disk usage bounded)
# -----------------------------------------------------------------------------
AUTO_CLEAN_SETTINGS = {
    "enabled": True,           # Set False to disable auto-clean
    "max_age_days": 7,         # Delete files older than this many days
}

# -----------------------------------------------------------------------------
# Timing (seconds)
# -----------------------------------------------------------------------------
SCREEN_POLL_INTERVAL = 2.0          # how often to check for a selection screen
OCR_SETTLE_WAIT = 1.0               # wait after screen appears before OCR
POST_CLICK_VERIFY_WAIT = 5.0        # wait after clicking to verify state change
REROLL_WAIT = 3.0                   # wait after reroll for new cards
MAX_OCR_RETRIES = 3
# -----------------------------------------------------------------------------
# Safety
# -----------------------------------------------------------------------------
EVAION_BAN_MESSAGE = "Evasion is forbidden and was never selected."
