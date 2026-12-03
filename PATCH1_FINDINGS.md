PATCH 1 — ENVIRONMENT & CHROME SESSION INSPECTION (FINDINGS REPORT)
================================================================

Date: 2026-12-03 (start of this session)
Machine: Windows 11, user gawis, home C:\Users\gawis
Screen: 1920x1080 (single display, \\.\DISPLAY2)

1) Chrome
---------
- Installed: C:\Program Files\Google\Chrome\Application\chrome.exe
- RUNNING (multiple processes) with an existing user session.
- User Data Dir: C:\Users\gawis\AppData\Local\Google\Chrome\User Data (Default profile, lockfile present = in use)
- Existing tab open at https://waifuoverlord.com — the game is loaded and active.
- Game state right now: an artifact "CHOOSE ARTIFACT" selection screen is visible with 3 cards.

2) Remote debugging / CDP
-------------------------
- Ports 9222, 9223, 9229, 9230, 9231: NOT listening (connection refused).
- Chrome was NOT launched with --remote-debugging-port.
- wmic/PowerShell command-line inspection did not expose a debugging flag.
- CONCLUSION: Playwright connect_over_cdp CANNOT attach to the existing session
  without restarting Chrome. Restarting would close your logged-in game session,
  which the task forbids without your approval.
- DECISION: Use the explicitly-allowed fallback — screenshot capture + local OCR
  + PyAutoGUI mouse control against the existing visible Chrome window
  (DOM-first where possible, screenshot/OCR fallback for the game UI).
  The existing session is preserved untouched.

3) Python / tooling
-------------------
- Hermes venv python (3.14.9): no pip module.
- Standalone python: C:\Users\gawis\AppData\Local\hermes\tools\python-3.14.9+20261021-win32-x64\python3 (has pip 26.2.2)
- Network: OK (reachable).
- Installed via pip: pyautogui, pillow, mss, pygetwindow (+ deps).
- Tesseract OCR binary: NOT installed (no tesseract.exe in Program Files).
- Playwright: NOT installed (and not needed for CDP-attach path).

4) Live screen observed (artifact selection screen)
---------------------------------------------------
- Title: "CHOOSE ARTIFACT" (Ascension Awakening Stage 200)
- Currency: 117 (top right)
- Card 1 (left): "Archmage's fingers", rarity ETERNAL, icon + "1", text "+1 To Your Current Item's Level" → EQUIPMENT_UPGRADE (+1 level), NOT a complete item.
- Card 2 (center): "Defense", "+23% Defense" → DEFENSE_PERCENT 23%.
- Card 3 (right): "Defense", "+27% Defense" → DEFENSE_PERCENT 27%.
- REROLL button (right, green): cost 2 currency.
- UPGRADE ALTAR button (right): cost 100.

5) Expected decision on this screen (per your rules)
----------------------------------------------------
- P0 complete equipment: none (Archmage's fingers is a level upgrade, not a complete item).
- P1 percentage defense: +23% vs +27% → choose +27% (highest).
- No Evasion anywhere. Select RIGHT card ("Defense +27%").

BLOCKER / OPEN ITEM
-------------------
- Local OCR engine still needed for autonomous card text recognition (tesseract absent).
- Plan: install opencv-python-headless (template matching + UI location) + rapidocr_onnxruntime (local OCR) via the standalone python pip. If rapidocr proves problematic, fall back to easyocr.
