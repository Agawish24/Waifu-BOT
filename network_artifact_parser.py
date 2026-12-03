"""Network artifact interception via Chrome DevTools Protocol.

Intercepts HTTP responses from waifuoverlord.com artifact/selection endpoints
and extracts structured card data (names, item IDs, buffs, values) directly
from the server payload — no OCR needed for the primary path.

This is MUCH faster and more reliable than screenshot + OCR:
- Instant response data (no 1.5s OCR pass)
- Exact item IDs, buff names, numeric values
- Works in true background (no screen visibility needed)
- Zero classification errors from blurry text

OCR remains as a fallback when network data is unreadable/encrypted.
"""

import asyncio
import json
import re
import threading
from dataclasses import dataclass, field
from typing import Optional, Dict, List, Any


@dataclass
class NetworkArtifact:
    """A single artifact option parsed from a server response."""
    index: int
    name: str
    item_id: Optional[str] = None
    rarity: Optional[str] = None
    slot: Optional[str] = None
    attributes: List[str] = field(default_factory=list)
    raw_response: str = ""
    source_url: str = ""
    confidence: float = 1.0  # Network data is authoritative


@dataclass
class NetworkSelectionScreen:
    """A complete selection screen captured from network traffic."""
    screen_id: str
    timestamp: float
    artifacts: List[NetworkArtifact] = field(default_factory=list)
    raw_endpoints: List[str] = field(default_factory=list)

    def artifact_by_index(self, idx: int) -> Optional[NetworkArtifact]:
        for a in self.artifacts:
            if a.index == idx:
                return a
        return None


class NetworkInterceptor:
    """Captures and parses waifuoverlord.com artifact selection responses."""

    # URL patterns that indicate an artifact selection response
    SELECTION_KEYWORDS = (
        "artifact", "choose", "selection", "reward", "buff", "item",
        "loot", "chest", "roll", "gacha", "summon",
    )

    def __init__(self):
        self._lock = threading.Lock()
        self._screens: Dict[str, NetworkSelectionScreen] = {}
        self._latest_screen: Optional[NetworkSelectionScreen] = None
        self._captured_responses: List[dict] = []
        self._client = None  # CDP client session
        self._listening = False

    def attach_page_cdp(self, client) -> None:
        """Attach a raw CDP client session (from Playwright new_cdp_session)."""
        self._client = client

    async def start_listening(self) -> None:
        """Enable CDP network tracking and response interception."""
        if self._listening or self._client is None:
            return

        client = self._client
        await client.send("Network.enable")

        def on_response(event):
            try:
                self._handle_response(event)
            except Exception:
                pass

        client.on("Network.responseReceived", on_response)
        self._listening = True

    def _handle_response(self, event: dict) -> None:
        """Process a CDP Network.responseReceived event."""
        response = event.get("response", {})
        url = response.get("url", "")
        status = response.get("status", 0)

        # Only care about successful responses to game endpoints
        if status != 200 or "waifuoverlord.com" not in url:
            return

        # Check if this looks like an artifact/selection endpoint
        url_lower = url.lower()
        if not any(k in url_lower for k in self.SELECTION_KEYWORDS):
            return

        # Store the raw response metadata
        record = {
            "url": url,
            "status": status,
            "timestamp": event.get("timestamp", 0),
            "mimeType": response.get("mimeType", ""),
        }

        with self._lock:
            self._captured_responses.append(record)

            # Try to extract artifact data from response body
            # (body extraction is async, so we store the requestId for later)
            request_id = event.get("requestId")
            if request_id:
                record["requestId"] = request_id
                # We'll extract the body asynchronously
                record["_pending_body"] = True

    async def get_response_body(self, request_id: str) -> Optional[str]:
        """Retrieve the response body for a given request ID via CDP."""
        if self._client is None:
            return None
        try:
            result = await self._client.send("Network.getResponseBody", {"requestId": request_id})
            return result.get("body", "")
        except Exception:
            return None

    def pop_latest_screen(self) -> Optional[NetworkSelectionScreen]:
        """Pop and return the latest captured selection screen."""
        with self._lock:
            screen = self._latest_screen
            self._latest_screen = None
            return screen

    def get_all_captured(self) -> List[dict]:
        """Return all captured response records (for debugging)."""
        with self._lock:
            return list(self._captured_responses)

    async def process_pending_bodies(self) -> None:
        """Extract bodies for captured responses and build selection screens."""
        if self._client is None:
            return

        pending = []
        with self._lock:
            for record in self._captured_responses:
                if record.get("_pending_body"):
                    pending.append(record)
                    record["_pending_body"] = False

        for record in pending:
            body = await self.get_response_body(record["requestId"])
            if body:
                record["body"] = body
                screen = self._parse_artifact_response(record)
                if screen:
                    with self._lock:
                        self._screens[screen.screen_id] = screen
                        self._latest_screen = screen

    def _parse_artifact_response(self, record: dict) -> Optional[NetworkSelectionScreen]:
        """Parse a response body into a NetworkSelectionScreen."""
        body = record.get("body", "")
        if not body:
            return None

        url = record.get("url", "")
        timestamp = record.get("timestamp", 0)

        # Try JSON parse first
        try:
            data = json.loads(body)
        except (json.JSONDecodeError, ValueError):
            # Not JSON — could be protobuf/binary. Try text patterns.
            return self._parse_text_response(body, url, timestamp)

        return self._parse_json_response(data, url, timestamp)

    def _parse_json_response(self, data: Any, url: str, timestamp: float) -> Optional[NetworkSelectionScreen]:
        """Parse JSON response looking for artifact arrays."""
        # Recursively search for arrays of objects that look like artifacts
        artifacts = []

        def walk(obj, path=""):
            if isinstance(obj, dict):
                # Check if this dict looks like an artifact
                if self._looks_like_artifact(obj):
                    art = self._artifact_from_dict(obj, len(artifacts))
                    if art:
                        artifacts.append(art)
                for k, v in obj.items():
                    walk(v, f"{path}.{k}")
            elif isinstance(obj, list):
                for i, item in enumerate(obj):
                    walk(item, f"{path}[{i}]")

        walk(data)

        if not artifacts:
            return None

        screen_id = f"net_{int(timestamp * 1000)}_{len(artifacts)}"
        return NetworkSelectionScreen(
            screen_id=screen_id,
            timestamp=timestamp,
            artifacts=artifacts,
            raw_endpoints=[url],
        )

    def _looks_like_artifact(self, obj: dict) -> bool:
        """Heuristic: does this dict represent an artifact option?"""
        if not isinstance(obj, dict):
            return False
        keys = set(k.lower() for k in obj.keys())
        # Must have at least a name-like field and some value/buff field
        name_fields = {"name", "title", "label", "artifact_name", "item_name", "display_name"}
        value_fields = {"value", "amount", "buff", "stats", "attributes", "power", "hp", "defense", "damage"}
        return bool(keys & name_fields) and bool(keys & value_fields)

    def _artifact_from_dict(self, obj: dict, index: int) -> Optional[NetworkArtifact]:
        """Build a NetworkArtifact from a parsed dict."""
        keys_lower = {k.lower(): k for k in obj.keys()}

        def get(*candidates):
            for c in candidates:
                for k_lower, k_orig in keys_lower.items():
                    if c == k_lower:
                        return obj.get(k_orig)
            return None

        name = str(get("name", "title", "label", "artifactname", "itemname", "displayname") or f"Artifact {index}")
        item_id = str(get("id", "itemid", "artifactid", "artifact_id", "uid") or "")
        rarity = str(get("rarity", "grade", "tier", "quality") or "")
        slot = str(get("slot", "equip_slot", "equipment_slot") or "")

        # Collect attribute/buff fields
        attributes = []
        for k, v in obj.items():
            kl = k.lower()
            if kl in ("value", "amount", "buff", "hp", "defense", "damage", "attack", "speed", "evasion"):
                attributes.append(f"{k}: {v}")

        raw = json.dumps(obj)[:500]  # Truncate for storage

        return NetworkArtifact(
            index=index,
            name=name,
            item_id=item_id if item_id else None,
            rarity=rarity if rarity else None,
            slot=slot if slot else None,
            attributes=attributes,
            raw_response=raw,
            source_url="",
        )

    def _parse_text_response(self, body: str, url: str, timestamp: float) -> Optional[NetworkSelectionScreen]:
        """Parse non-JSON responses (protobuf, binary, etc.) using pattern matching."""
        # Look for artifact-like patterns in raw text
        import re
        artifacts = []

        # Common patterns: "name": "Sword", "value": 100, etc.
        name_matches = re.findall(r'["\'](?:name|title|label)["\']\s*[:=]\s*["\']([^"\']+)["\']', body, re.IGNORECASE)
        for i, name in enumerate(name_matches[:10]):  # Cap at 10 artifacts
            attributes = []
            val_matches = re.findall(r'["\'](?:value|amount|hp|defense|damage|attack|speed)["\']\s*[:=]\s*([0-9.]+)', body, re.IGNORECASE)
            if i < len(val_matches):
                attributes.append(f"value: {val_matches[i]}")

            artifacts.append(NetworkArtifact(
                index=i,
                name=name,
                attributes=attributes,
                raw_response=body[:200],
                source_url=url,
                confidence=0.6,  # Lower confidence for text parsing
            ))

        if not artifacts:
            return None

        screen_id = f"net_text_{int(timestamp * 1000)}"
        return NetworkSelectionScreen(
            screen_id=screen_id,
            timestamp=timestamp,
            artifacts=artifacts,
            raw_endpoints=[url],
        )
