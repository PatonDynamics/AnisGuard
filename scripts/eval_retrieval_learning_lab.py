#!/usr/bin/env python3
"""AnisGuard 4-Domain Retrieval & Learning Lab (regression test).

The project wrote the sample documents, the questions and the expected answers.
Scores show whether retrieval still behaves as intended. They are not independent
evidence of quality, so do not publish them as benchmark results.

Runs the real compiled C++17 `gem-core` engine, `unified_learning.py`, `turn_router.py`,
and `conversation_insights.py` across four domains:
  1. Software Engineering / Codebase (including stop-word-table distractors and B6 vs 66)
  2. Literature / Creative Writing (multi-chapter character & continuity recall)
  3. SME Operations / Business (SOPs, supplier contracts, bi-temporal superseded rates)
  4. Voice-Dictated Everyday Notes & Rambling Rants (200-word conversational filler + typos)

Reports industry-standard Information Retrieval & Memory metrics:
  - Recall@5, MRR (Mean Reciprocal Rank), nDCG@5, Abstention Precision, Latency p50/p95
  - 4-Stage Ablation Table (Pure BM25 -> +Hygiene & Dictation Fuzzy -> +Frozen Learned Priors
    on unseen held-out paraphrases -> +Bi-Temporal Supersession)
  - Paired Bootstrap 95% Confidence Intervals & two-sided p-values (2,000 resamples)
  - 5 Learning Pathology & Robustness Gates (B6/66 disambiguation, Hub-Monopoly resistance,
    Feedback Poisoning + exact Undo, Stale-Learning Supersession immunity, Metamorphic
    Voice-Noise Stability + zero-noise routing + filler-free conversation_insights).

Usage:
    python3 scripts/eval_retrieval_learning_lab.py
    python3 scripts/eval_retrieval_learning_lab.py --write-markdown lab-report.md
    python3 scripts/eval_retrieval_learning_lab.py --json
"""

from __future__ import annotations

import argparse
import datetime
import json
import math
import os
import platform
import random
import re
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import conversation_insights  # noqa: E402
import unified_learning  # noqa: E402
from anisguard.core import turn_router  # noqa: E402

GEM_CORE = ROOT / ("gem-core.exe" if os.name == "nt" else "gem-core")

VOICE_WRAPPER_PREFIX = (
    "Yeah mate honestly I don't really know because maybe we've been doing too much lately "
    "and anyone talking out loud rambling a bit can lose track anyway lol, basically: "
)
VOICE_WRAPPER_SUFFIX = (
    " — anyway probably overthinking it because there's always lots going on, cheers."
)
LONG_VOICE_RANT_FILLER = (
    "Look honestly I don't even know where to start today because I've been going back and forth "
    "between a dozen different ideas and sometimes when you dictate out loud after a long morning "
    "in the sun you end up talking in circles a bit, anyway mate don't mind me rambling here, "
    "I suppose anyone trying to organise months of notes runs into the exact same problem where "
    "half of what you say is just filler words like because maybe actually basically honestly "
    "pretty much sort of whatever lol yeah we've all been doing it, and I really don't want "
    "the system getting distracted by all that casual chatter when the actual thing I need is "
    "buried right in the middle of a massive wall of spoken text — so here is what I actually "
    "want to look up right now: "
)


@dataclass(frozen=True)
class EvalQuery:
    qid: str
    domain: str
    query: str
    relevance: dict[
        str, int
    ]  # relative_path -> graded relevance (2=primary, 1=supporting)
    is_off_topic: bool = False
    is_dictation_typo: bool = False
    has_distractor: bool = False
    is_held_out: bool = False
    clean_query: str = ""  # for metamorphic noise-wrapper comparison


# ---------------------------------------------------------------------------
# 4 Realistic Domain Corpora
# ---------------------------------------------------------------------------


def _build_code_corpus(repo: Path) -> None:
    (repo / "src").mkdir(parents=True, exist_ok=True)
    (repo / ".agents" / "memory").mkdir(parents=True, exist_ok=True)
    (repo / ".agents" / "memory" / "project_genesis.md").write_text(
        "# Code Workspace Genesis\nCanonical local backend service with strict loopback safety.\n",
        encoding="utf-8",
    )
    (repo / "src" / "auth_gateway.py").write_text(
        '''"""Loopback HTTP authentication gateway with HMAC session tokens and CSRF Origin checks."""
import hashlib, hmac, secrets

LOOPBACK_HOSTS = ("127.0.0.1", "localhost")

def issue_session_token(secret_key: bytes, session_id: str) -> str:
    """Create a per-process HMAC-SHA256 bearer token for mutating API endpoints."""
    return hmac.new(secret_key, session_id.encode("utf-8"), hashlib.sha256).hexdigest()

def verify_csrf_origin(origin_header: str, expected_port: int) -> bool:
    """Reject cross-origin browser requests; only loopback Origin headers are permitted."""
    allowed = {f"http://127.0.0.1:{expected_port}", f"http://localhost:{expected_port}"}
    return origin_header in allowed
''',
        encoding="utf-8",
    )
    (repo / "src" / "backup_rollback.py").write_text(
        '''"""Hash-bound transactional backup, preimage verification, and drift-refusing rollback."""
import hashlib, json, os
from pathlib import Path

def capture_sha256_preimage(target: Path, receipt_dir: Path) -> dict:
    """Save an immutable SHA-256 snapshot before mutating any user-owned file."""
    raw = target.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    receipt = {"target": str(target), "before_sha256": digest, "bytes": len(raw)}
    (receipt_dir / "preimage.json").write_text(json.dumps(receipt), encoding="utf-8")
    return receipt

def reverse_with_drift_guard(target: Path, expected_after_sha: str, backup_bytes: bytes) -> str:
    """Restore preimage bytes atomically, or refuse rollback if live file drifted."""
    live_sha = hashlib.sha256(target.read_bytes()).hexdigest()
    if live_sha != expected_after_sha:
        return "refused_live_drift"
    tmp = target.with_suffix(target.suffix + ".restore.tmp")
    tmp.write_bytes(backup_bytes)
    os.replace(tmp, target)
    return "restored"
''',
        encoding="utf-8",
    )
    (repo / "src" / "rate_limiter.py").write_text(
        '''"""Sliding-window token bucket rate limiter with burst throttling and Retry-After headers."""
import time
from collections import deque

class SlidingWindowRateLimiter:
    def __init__(self, max_requests: int = 60, window_seconds: float = 60.0):
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._hits: dict[str, deque[float]] = {}

    def allow_request(self, client_key: str) -> tuple[bool, float]:
        """Return (allowed, retry_after_seconds) for burst throttle protection."""
        now = time.monotonic()
        bucket = self._hits.setdefault(client_key, deque())
        while bucket and now - bucket[0] > self.window_seconds:
            bucket.popleft()
        if len(bucket) >= self.max_requests:
            return False, round(self.window_seconds - (now - bucket[0]), 2)
        bucket.append(now)
        return True, 0.0
''',
        encoding="utf-8",
    )
    (repo / "src" / "zstd_cold_storage.py").write_text(
        '''"""Zstandard cold archival packing and selective decompression for historical memory."""
import json, subprocess
from pathlib import Path

def pack_cold_archive(entries: list[dict], archive_path: Path) -> int:
    """Compress aged archival records into JSONL.zst while maintaining a lightweight sidecar index."""
    payload = "\\n".join(json.dumps(e) for e in entries).encode("utf-8")
    proc = subprocess.run(["zstd", "-q", "-f", "-o", str(archive_path)], input=payload, check=True)
    return proc.returncode

def selective_unpack_cold_archive(archive_path: Path, target_ids: set[str]) -> list[dict]:
    """Decompress only matching historical episode IDs on explicit archival recall."""
    return []
''',
        encoding="utf-8",
    )
    (repo / "src" / "checkpoint_journal.py").write_text(
        '''"""Repository episodic checkpoint writer, rotation manager, and verification binder."""
def record_verified_checkpoint(summary: str, evidence: str, verify_cmd: str) -> dict:
    """Persist a compact verified milestone and rotate overflow episodes into archival storage."""
    return {"summary": summary, "evidence": evidence, "verify_cmd": verify_cmd}
''',
        encoding="utf-8",
    )
    # Exact short-identifier disambiguation pair (B6 vs 66)
    (repo / "src" / "sensor_b6_lattice.py").write_text(
        '''"""B6 reference lattice geometry and boundary projections."""
def compute_b6_boundary_points() -> int:
    """Return the 240 minimal boundary points of the B6 reference lattice."""
    return 240
''',
        encoding="utf-8",
    )
    (repo / "src" / "planner_66_schedule.py").write_text(
        '''"""Series 66 stepped-rate planner and local batch scheduling helper."""
def configure_66_stepped_schedule(rank: int = 128) -> dict:
    """Configure series 66 local batch channels, rate steps, and memory barriers."""
    return {"series": "66", "planner": "stepped", "rank": rank}
''',
        encoding="utf-8",
    )
    # Adversarial stop-word / generic-token distractor table (simulates turn_router.py:50-87!)
    (repo / "src" / "stopword_distractor.py").write_text(
        '''"""Adversarial distractor: massive generic token table that must never outrank real modules."""
_GENERIC_TOKENS = frozenset({
    "the", "and", "for", "that", "this", "with", "from", "have", "what",
    "when", "where", "which", "about", "into", "your", "just", "make",
    "need", "want", "please", "could", "would", "should", "there", "here",
    "because", "maybe", "honestly", "basically", "actually", "anyone", "anyway",
    "something", "nothing", "everything", "sometimes", "always", "never",
    "doing", "saying", "talking", "trying", "making", "looking", "getting",
    "don", "won", "didn", "doesn", "couldn", "wouldn", "shouldn", "isn",
    "auth", "backup", "limit", "token", "check", "test", "code", "file",
    "lol", "mate", "yeah", "pretty", "quite", "rather", "sort", "kind",
    "probably", "obviously", "suppose", "supposed", "really", "very", "more",
})
''',
        encoding="utf-8",
    )
    (repo / ".agents" / "memory" / "core_memory.md").write_text(
        "# Core Engineering Constraints\n\n"
        "- Never bind the local HTTP server to 0.0.0.0; loopback 127.0.0.1 only.\n"
        "- All destructive migrations require SHA-256 preimage receipts and drift-refusing rollback.\n",
        encoding="utf-8",
    )


def _build_literature_corpus(repo: Path) -> None:
    (repo / "chapters").mkdir(parents=True, exist_ok=True)
    (repo / "worldbuilding").mkdir(parents=True, exist_ok=True)
    (repo / ".agents" / "memory").mkdir(parents=True, exist_ok=True)
    (repo / ".agents" / "memory" / "project_genesis.md").write_text(
        "# Novel Genesis: Salt & Iron\nMaritime mystery set on Moreton Bay across 1984 to 1992.\n",
        encoding="utf-8",
    )
    (repo / "chapters" / "ch01_harbor.md").write_text(
        "# Chapter 1: Redcliffe Jetty\n\n"
        "Captain Mara Vance tightened her oilskin coat against the southeasterly squall. "
        "Inside her breast pocket sat her grandfather's silver pocket-watch, engraved on the "
        "inner lid with the words 'North Star 1947'. Her dog Barnaby barked at the trawler hulls "
        "groaning against the timber pilings as the barometer plunged below 992 hectopascals.\n",
        encoding="utf-8",
    )
    (repo / "chapters" / "ch03_lighthouse.md").write_text(
        "# Chapter 3: The Spiral Iron Stairs\n\n"
        "Halfway up the Cape Moreton lighthouse steps, a shattered lantern pane blew inward. "
        "Mara lunged to catch the ferryman Declan Gallagher before he slipped over the wet railing. "
        "In the scramble, the chain snapped and Mara's silver pocket-watch tumbled down the hollow "
        "iron stairwell and disappeared into the flooded sandstone cistern below.\n",
        encoding="utf-8",
    )
    (repo / "chapters" / "ch07_auction.md").write_text(
        "# Chapter 7: The Harborport Dockside Auction\n\n"
        "Three years later, Lot 44 was held aloft beneath the corrugated awning at Hamilton Wharf: "
        "a tarnished brass compass-watch with a cracked enamel face and no inscription at all. "
        "Declan leaned over and whispered to Mara that this brass timepiece could not be hers—"
        "her heirloom was sterling silver and bore the North Star engraving.\n",
        encoding="utf-8",
    )
    (repo / "worldbuilding" / "characters.md").write_text(
        "# Character Dossier\n\n"
        "- **Captain Mara Vance:** Skipper of the ketch *Kestrel*. Injured her left collarbone in 1986.\n"
        "- **Declan Gallagher:** Night ferryman who owes Mara his life after the Cape Moreton storm.\n"
        "- **Inspector Arthur Hollis:** Harbour Customs investigator tracking smuggled marine radios.\n",
        encoding="utf-8",
    )
    (repo / "worldbuilding" / "timeline.md").write_text(
        "# Chronology (1984-1992)\n\n"
        "- **1984-03:** Mara inherits the ketch *Kestrel* and the North Star silver pocket-watch.\n"
        "- **1986-11:** Cyclone gale hits Cape Moreton; Mara loses the silver watch in the cistern.\n"
        "- **1989-08:** Hamilton Wharf auction introduces the counterfeit brass compass-watch.\n"
        "- **1992-02:** Inspector Hollis recovers the original customs manifest from the sunken tug.\n",
        encoding="utf-8",
    )


def _build_sme_corpus(repo: Path) -> None:
    (repo / "policies").mkdir(parents=True, exist_ok=True)
    (repo / "contracts").mkdir(parents=True, exist_ok=True)
    (repo / "finance").mkdir(parents=True, exist_ok=True)
    (repo / ".agents" / "memory").mkdir(parents=True, exist_ok=True)
    (repo / ".agents" / "memory" / "project_genesis.md").write_text(
        "# Sunshine Turf & Landscaping Pty Ltd\nSmall Queensland landscaping and irrigation business.\n",
        encoding="utf-8",
    )
    (repo / "policies" / "safety_sop.md").write_text(
        "# Heat-Stress & Machinery Safety SOP\n\n"
        "When Queensland outdoor humidity exceeds 70% or ambient temperature exceeds 34C, crew "
        "leaders must mandate 15-minute shaded hydration breaks every 45 minutes with electrolyte "
        "replenishment. Before clearing jammed woodchipper blades or trencher augers, apply physical "
        "lockout-tagout padlocks to the ignition isolator and verify zero hydraulic pressure.\n",
        encoding="utf-8",
    )
    (repo / "contracts" / "timber_supplier.md").write_text(
        "# Bayside Timber Wholesale Agreement\n\n"
        "Treated pine retaining sleepers (200x75mm H4) are delivered Tuesday and Thursday mornings "
        "between 06:30 and 08:00. Returned hardwood pallets earn a $22 credit note per pallet. "
        "Standard trade account terms are Net-30 from end of month with 2% early settlement discount.\n",
        encoding="utf-8",
    )
    (repo / "finance" / "gst_bas_checklist.md").write_text(
        "# Quarterly BAS & GST Reconciliation Checklist\n\n"
        "Reconcile all 10% GST tax invoices against bank feed statements by the 28th of the month "
        "following each quarter. Verify fuel tax credit litres for off-road bobcat and excavator "
        "equipment, and archive digital supplier receipts for the statutory 5-year ATO retention period.\n",
        encoding="utf-8",
    )
    # Bi-temporal supersession: 2025 rate superseded by 2026 rate!
    (repo / ".agents" / "memory" / "episodic_memory.md").write_text(
        "# Episodic Memory\n\n"
        "### Pricing Policy 2025-01-15 (Superseded)\n"
        "- ID: rate-policy-2025\n"
        "- Kind: decision\n"
        "- Temporal-status: superseded\n"
        "- Valid-from: 2025-01-15\n"
        "- Valid-until: 2025-12-31\n"
        "- Superseded-by: rate-policy-2026\n"
        "- Summary: Standard emergency irrigation callout rate for 2025 is $85 per hour plus $40 van fee.\n"
        "- Confidence: verified\n\n"
        "### Pricing Policy 2026-01-10 (Active)\n"
        "- ID: rate-policy-2026\n"
        "- Kind: decision\n"
        "- Temporal-status: active\n"
        "- Valid-from: 2026-01-10\n"
        "- Summary: Current active 2026 emergency irrigation callout rate is $110 per hour with zero separate van fee.\n"
        "- Confidence: verified\n",
        encoding="utf-8",
    )


def _build_voice_corpus(repo: Path) -> None:
    (repo / "notes").mkdir(parents=True, exist_ok=True)
    (repo / ".agents" / "memory").mkdir(parents=True, exist_ok=True)
    (repo / ".agents" / "memory" / "project_genesis.md").write_text(
        "# Personal Household & Health Notes\nEveryday notes dictated by voice.\n",
        encoding="utf-8",
    )
    (repo / "notes" / "solar_inverter.md").write_text(
        "# Rooftop Solar Inverter Maintenance\n\n"
        "Our Fronius Primo 5kW rooftop solar inverter displays Error Code 307 when DC string "
        "voltage dips during heavy afternoon storm clouds. To reset safely: switch off the AC "
        "isolator at the main switchboard first, wait 90 seconds, then toggle the DC rotary isolator "
        "underneath the inverter cabinet. Clean the intake cooling fan mesh every autumn.\n",
        encoding="utf-8",
    )
    (repo / "notes" / "stroke_physio_routine.md").write_text(
        "# Physiotherapy & Speech Articulation Routine\n\n"
        "Morning speech physiotherapy warm-up: 10 slow diaphragmatic breaths followed by crisp "
        "plosive consonant drills ('pa-ta-ka' sets x 15) and deliberate enunciation of multisyllable "
        "words at half speed. Right-hand fine motor dexterity practice uses therapeutic putty pinches "
        "for 8 minutes before keyboard sessions.\n",
        encoding="utf-8",
    )
    (repo / "notes" / "hydroponic_tomatoes.md").write_text(
        "# Hydroponic Roma Tomato Nutrient Schedule\n\n"
        "Keep Dutch-bucket reservoir pH strictly between 5.8 and 6.2 using phosphoric acid pH-down. "
        "Electrical conductivity (EC) target during heavy fruiting is 2.4 mS/cm using two-part "
        "calcium nitrate and potassium sulfate nutrients. Flush reservoirs every 14 days to prevent "
        "blossom-end rot and salt lockout.\n",
        encoding="utf-8",
    )
    (repo / "notes" / "anisguard_workflow_notes.md").write_text(
        "# Personal AnisGuard & PeerWorkstation Setup Notes\n\n"
        "Always run AnisGuard verification checkpoint commands before cutting a release bundle. "
        "Keep PeerWorkstation connected strictly as a read-only linked peer repository so personal finance "
        "dashboard scripts never pollute workspace-shield memory consolidation.\n",
        encoding="utf-8",
    )
    (repo / "notes" / "filler_distractor.md").write_text(
        "# Rambling Scratchpad\n\n"
        "_GENERIC_TOKENS = {\n"
        '    "because", "honestly", "basically", "mate", "yeah", "maybe", "anyway", "lol",\n'
        '    "something", "everything", "nothing", "trying", "talking", "saying", "doing",\n'
        '    "don", "won", "didn", "doesn", "really", "pretty", "quite", "rather", "suppose"\n'
        "}\n",
        encoding="utf-8",
    )


def _build_queries() -> dict[str, list[EvalQuery]]:
    return {
        "code": [
            EvalQuery(
                "c01",
                "code",
                "How does the loopback HMAC session token verify CSRF origin headers?",
                {"src/auth_gateway.py": 2},
                has_distractor=True,
                clean_query="loopback HMAC session token CSRF origin headers",
            ),
            EvalQuery(
                "c02",
                "code",
                "Where is SHA-256 preimage capture and drift-refusing rollback implemented?",
                {"src/backup_rollback.py": 2, ".agents/memory/core_memory.md": 1},
                has_distractor=True,
                clean_query="SHA-256 preimage capture drift-refusing rollback",
            ),
            EvalQuery(
                "c03",
                "code",
                "Which module enforces sliding window burst throttling and Retry-After headers?",
                {"src/rate_limiter.py": 2},
                has_distractor=True,
                clean_query="sliding window burst throttling Retry-After",
            ),
            EvalQuery(
                "c04",
                "code",
                "How does Zstandard cold archival packing and selective decompression work?",
                {"src/zstd_cold_storage.py": 2},
                has_distractor=True,
                clean_query="Zstandard cold archival packing selective decompression",
            ),
            EvalQuery(
                "c05",
                "code",
                "Where are verified episodic milestones rotated into archival storage?",
                {"src/checkpoint_journal.py": 2},
                has_distractor=True,
                clean_query="verified episodic milestones rotated archival",
            ),
            EvalQuery(
                "c06",
                "code",
                "B6 reference lattice 240 minimal boundary points",
                {"src/sensor_b6_lattice.py": 2},
            ),
            EvalQuery(
                "c07",
                "code",
                "66 stepped planner rank schedule and batch channels",
                {"src/planner_66_schedule.py": 2},
            ),
            # Dictation / typo queries (primary domain terms misspelled or voice-split!)
            EvalQuery(
                "c08",
                "code",
                "Zstandrad archvial decompresion",
                {"src/zstd_cold_storage.py": 2},
                is_dictation_typo=True,
            ),
            EvalQuery(
                "c09",
                "code",
                "preimge rollbakc transactional",
                {"src/backup_rollback.py": 2},
                is_dictation_typo=True,
            ),
            EvalQuery(
                "c10",
                "code",
                "check point episodic milestne",
                {"src/checkpoint_journal.py": 2},
                is_dictation_typo=True,
            ),
            EvalQuery(
                "c11",
                "code",
                "throttlng windwo buckte",
                {"src/rate_limiter.py": 2},
                is_dictation_typo=True,
            ),
            # Long noisy voice rant + distractor trap (within 500-char MCP query contract)
            EvalQuery(
                "c12",
                "code",
                VOICE_WRAPPER_PREFIX
                + "where do we verify CSRF origin headers on loopback?"
                + VOICE_WRAPPER_SUFFIX,
                {"src/auth_gateway.py": 2, ".agents/memory/core_memory.md": 1},
                has_distractor=True,
            ),
            EvalQuery(
                "c13",
                "code",
                VOICE_WRAPPER_PREFIX
                + "how does atomic preimage rollback refuse live drift?"
                + VOICE_WRAPPER_SUFFIX,
                {"src/backup_rollback.py": 2, ".agents/memory/core_memory.md": 1},
                has_distractor=True,
            ),
            EvalQuery(
                "c14",
                "code",
                VOICE_WRAPPER_PREFIX
                + "how do we compress old episodes with zstd cold archive?"
                + VOICE_WRAPPER_SUFFIX,
                {"src/zstd_cold_storage.py": 2},
                has_distractor=True,
            ),
            # Held-out conceptual queries for causal learning A/B
            EvalQuery(
                "c15",
                "code",
                "prevent browser cross-site POST forging on localhost server",
                {"src/auth_gateway.py": 2, ".agents/memory/core_memory.md": 1},
                is_held_out=True,
            ),
            EvalQuery(
                "c16",
                "code",
                "stop destructive overwrite when user manually edits a file before undo",
                {"src/backup_rollback.py": 2, ".agents/memory/core_memory.md": 1},
                is_held_out=True,
            ),
            # Off-topic abstention probes (includes 'watching' regression trap for 'matching'!)
            EvalQuery(
                "c_off1",
                "code",
                "best recipe for sourdough focaccia rosemary olive oil",
                {},
                is_off_topic=True,
            ),
            EvalQuery(
                "c_off2",
                "code",
                "migratory whale watching season Hervey Bay Queensland",
                {},
                is_off_topic=True,
            ),
        ],
        "literature": [
            EvalQuery(
                "l01",
                "literature",
                "What was engraved inside Captain Mara Vance's silver pocket-watch?",
                {"chapters/ch01_harbor.md": 2, "chapters/ch07_auction.md": 1},
                clean_query="Captain Mara Vance silver pocket-watch engraved",
            ),
            EvalQuery(
                "l02",
                "literature",
                "How and where did Mara lose her silver pocket-watch?",
                {"chapters/ch03_lighthouse.md": 2, "worldbuilding/timeline.md": 1},
                clean_query="Mara lose silver pocket-watch lighthouse cistern",
            ),
            EvalQuery(
                "l03",
                "literature",
                "Why did Declan say Lot 44 at Hamilton Wharf was not Mara's watch?",
                {"chapters/ch07_auction.md": 2},
                clean_query="Declan Lot 44 Hamilton Wharf brass compass-watch",
            ),
            EvalQuery(
                "l04",
                "literature",
                "Who is Inspector Arthur Hollis investigating in the character dossier?",
                {"worldbuilding/characters.md": 2, "worldbuilding/timeline.md": 1},
                clean_query="Inspector Arthur Hollis smuggled marine radios",
            ),
            EvalQuery(
                "l05",
                "literature",
                "When did Mara inherit the ketch Kestrel and injure her collarbone?",
                {"worldbuilding/timeline.md": 2, "worldbuilding/characters.md": 2},
                clean_query="Mara inherit ketch Kestrel collarbone 1984 1986",
            ),
            EvalQuery(
                "l06",
                "literature",
                "What happened on the spiral iron stairs at Cape Moreton?",
                {"chapters/ch03_lighthouse.md": 2},
                clean_query="spiral iron stairs Cape Moreton",
            ),
            EvalQuery(
                "l07",
                "literature",
                "What was the barometer pressure at Redcliffe Jetty when Barnaby barked?",
                {"chapters/ch01_harbor.md": 2},
            ),
            # Dictation / typo queries in literature (misspelled primary nouns)
            EvalQuery(
                "l08",
                "literature",
                "lighthosue cistrn stairwel",
                {"chapters/ch03_lighthouse.md": 2},
                is_dictation_typo=True,
            ),
            EvalQuery(
                "l09",
                "literature",
                "Hamiltn auctoin compas-watch",
                {"chapters/ch07_auction.md": 2},
                is_dictation_typo=True,
            ),
            EvalQuery(
                "l10",
                "literature",
                "Arther Holis smugled radiso",
                {"worldbuilding/characters.md": 2, "worldbuilding/timeline.md": 1},
                is_dictation_typo=True,
            ),
            # Long rambling voice queries
            EvalQuery(
                "l11",
                "literature",
                VOICE_WRAPPER_PREFIX
                + "didn't Mara lose her silver heirloom watch in the flooded sandstone cistern?"
                + VOICE_WRAPPER_SUFFIX,
                {"chapters/ch03_lighthouse.md": 2, "worldbuilding/timeline.md": 1},
            ),
            EvalQuery(
                "l12",
                "literature",
                VOICE_WRAPPER_PREFIX
                + "why does Declan Gallagher owe Mara his life?"
                + VOICE_WRAPPER_SUFFIX,
                {"worldbuilding/characters.md": 2, "chapters/ch03_lighthouse.md": 1},
            ),
            # Held-out continuity queries
            EvalQuery(
                "l13",
                "literature",
                "continuity check on counterfeit brass timepiece versus sterling heirloom",
                {"chapters/ch07_auction.md": 2, "chapters/ch01_harbor.md": 1},
                is_held_out=True,
            ),
            EvalQuery(
                "l14",
                "literature",
                "missing maritime heirloom lost during 1986 cyclone gale",
                {"worldbuilding/timeline.md": 2, "chapters/ch03_lighthouse.md": 2},
                is_held_out=True,
            ),
            # Off-topic abstention
            EvalQuery(
                "l_off1",
                "literature",
                "kubernetes horizontal pod autoscaler container orchestration",
                {},
                is_off_topic=True,
            ),
            EvalQuery(
                "l_off2",
                "literature",
                "catalytic converter platinum palladium exhaust sensor",
                {},
                is_off_topic=True,
            ),
        ],
        "sme_ops": [
            EvalQuery(
                "s01",
                "sme_ops",
                "What are the Queensland heat-stress hydration break rules above 34C?",
                {"policies/safety_sop.md": 2},
                clean_query="Queensland heat-stress hydration break 34C",
            ),
            EvalQuery(
                "s02",
                "sme_ops",
                "How do we lock out a jammed woodchipper blade or trencher auger?",
                {"policies/safety_sop.md": 2},
                clean_query="lockout-tagout jammed woodchipper blade trencher auger",
            ),
            EvalQuery(
                "s03",
                "sme_ops",
                "When does Bayside Timber deliver H4 sleepers and what is the pallet credit?",
                {"contracts/timber_supplier.md": 2},
                clean_query="Bayside Timber H4 sleepers pallet credit",
            ),
            EvalQuery(
                "s04",
                "sme_ops",
                "What are the Net-30 payment and early settlement discount terms for timber?",
                {"contracts/timber_supplier.md": 2},
                clean_query="Net-30 early settlement discount timber",
            ),
            EvalQuery(
                "s05",
                "sme_ops",
                "How long must supplier receipts be retained for ATO GST BAS audits?",
                {"finance/gst_bas_checklist.md": 2},
                clean_query="ATO GST BAS statutory retention supplier receipts",
            ),
            EvalQuery(
                "s06",
                "sme_ops",
                "Where do we reconcile fuel tax credit litres for bobcat and excavator?",
                {"finance/gst_bas_checklist.md": 2},
                clean_query="fuel tax credit litres bobcat excavator",
            ),
            EvalQuery(
                "s07",
                "sme_ops",
                "What is our current active emergency irrigation callout rate?",
                {".agents/memory/episodic_memory.md": 2},
            ),
            # Dictation / typo queries in SME ops
            EvalQuery(
                "s08",
                "sme_ops",
                "woodchiper lockuot hydrulic",
                {"policies/safety_sop.md": 2},
                is_dictation_typo=True,
            ),
            EvalQuery(
                "s09",
                "sme_ops",
                "Baysdie sleepres hardwod palets",
                {"contracts/timber_supplier.md": 2},
                is_dictation_typo=True,
            ),
            EvalQuery(
                "s10",
                "sme_ops",
                "reconcil excvator statemnts",
                {"finance/gst_bas_checklist.md": 2},
                is_dictation_typo=True,
            ),
            # Long rambling voice queries
            EvalQuery(
                "s11",
                "sme_ops",
                VOICE_WRAPPER_PREFIX
                + "when humidity hits 70% in Queensland what hydration breaks are mandatory?"
                + VOICE_WRAPPER_SUFFIX,
                {"policies/safety_sop.md": 2},
            ),
            EvalQuery(
                "s12",
                "sme_ops",
                VOICE_WRAPPER_PREFIX
                + "how much credit note do we get for returned hardwood pallets from Bayside?"
                + VOICE_WRAPPER_SUFFIX,
                {"contracts/timber_supplier.md": 2},
            ),
            # Held-out SME queries
            EvalQuery(
                "s13",
                "sme_ops",
                "quarterly tax compliance steps and machinery diesel rebate",
                {"finance/gst_bas_checklist.md": 2},
                is_held_out=True,
            ),
            EvalQuery(
                "s14",
                "sme_ops",
                "zero hydraulic pressure isolation before clearing equipment blockage",
                {"policies/safety_sop.md": 2},
                is_held_out=True,
            ),
            # Off-topic abstention
            EvalQuery(
                "s_off1",
                "sme_ops",
                "chopin nocturne piano etude conservatory recital",
                {},
                is_off_topic=True,
            ),
            EvalQuery(
                "s_off2",
                "sme_ops",
                "jupiter europa subsurface ocean spectroscopy plume",
                {},
                is_off_topic=True,
            ),
        ],
        "voice_dictation": [
            EvalQuery(
                "v01",
                "voice_dictation",
                "How do I safely reset Fronius solar inverter Error Code 307?",
                {"notes/solar_inverter.md": 2},
                has_distractor=True,
                clean_query="Fronius solar inverter Error Code 307 reset",
            ),
            EvalQuery(
                "v02",
                "voice_dictation",
                "What are my morning speech physiotherapy plosive consonant drills?",
                {"notes/stroke_physio_routine.md": 2},
                has_distractor=True,
                clean_query="speech physiotherapy plosive consonant drills",
            ),
            EvalQuery(
                "v03",
                "voice_dictation",
                "What pH and EC electrical conductivity targets prevent tomato blossom-end rot?",
                {"notes/hydroponic_tomatoes.md": 2},
                has_distractor=True,
                clean_query="hydroponic tomato pH EC blossom-end rot",
            ),
            EvalQuery(
                "v04",
                "voice_dictation",
                "How should AnisGuard keep PeerWorkstation isolated during memory consolidation?",
                {"notes/anisguard_workflow_notes.md": 2},
                has_distractor=True,
                clean_query="AnisGuard PeerWorkstation read-only memory consolidation",
            ),
            # Heavy dictation slurs, typos, and split voice compounds!
            EvalQuery(
                "v05",
                "voice_dictation",
                "Fronuis inveter isolatr switchbord",
                {"notes/solar_inverter.md": 2},
                is_dictation_typo=True,
                has_distractor=True,
            ),
            EvalQuery(
                "v06",
                "voice_dictation",
                "physiotherpy diaphrgmatic enunciaton",
                {"notes/stroke_physio_routine.md": 2},
                is_dictation_typo=True,
                has_distractor=True,
            ),
            EvalQuery(
                "v07",
                "voice_dictation",
                "hydropnic reservior phosphorci potasium",
                {"notes/hydroponic_tomatoes.md": 2},
                is_dictation_typo=True,
                has_distractor=True,
            ),
            EvalQuery(
                "v08",
                "voice_dictation",
                "anis guard check point peer workstation consoladation",
                {"notes/anisguard_workflow_notes.md": 2},
                is_dictation_typo=True,
                has_distractor=True,
            ),
            EvalQuery(
                "v09",
                "voice_dictation",
                "aniagaurd verificaton peerworkstationbe",
                {"notes/anisguard_workflow_notes.md": 2},
                is_dictation_typo=True,
                has_distractor=True,
            ),
            # Long voice rants + typos combined!
            EvalQuery(
                "v10",
                "voice_dictation",
                VOICE_WRAPPER_PREFIX
                + "my Fronuis rooftop inveter threw code 307, which isolatr goes off first?"
                + VOICE_WRAPPER_SUFFIX,
                {"notes/solar_inverter.md": 2},
                is_dictation_typo=True,
                has_distractor=True,
            ),
            EvalQuery(
                "v11",
                "voice_dictation",
                VOICE_WRAPPER_PREFIX
                + "what hydropnic EC target stops blosom-end rot in my reservior?"
                + VOICE_WRAPPER_SUFFIX,
                {"notes/hydroponic_tomatoes.md": 2},
                is_dictation_typo=True,
                has_distractor=True,
            ),
            EvalQuery(
                "v12",
                "voice_dictation",
                VOICE_WRAPPER_PREFIX
                + "how many minutes of physiotherpy putty pinches for dextrity?"
                + VOICE_WRAPPER_SUFFIX,
                {"notes/stroke_physio_routine.md": 2},
                is_dictation_typo=True,
                has_distractor=True,
            ),
            # Held-out voice paraphrases
            EvalQuery(
                "v13",
                "voice_dictation",
                "autumn intake fan mesh cleaning and DC rotary switch sequence",
                {"notes/solar_inverter.md": 2},
                is_held_out=True,
                has_distractor=True,
            ),
            EvalQuery(
                "v14",
                "voice_dictation",
                "calcium nitrate Dutch-bucket fortnightly salt lockout flush",
                {"notes/hydroponic_tomatoes.md": 2},
                is_held_out=True,
                has_distractor=True,
            ),
            # Off-topic abstention
            EvalQuery(
                "v_off1",
                "voice_dictation",
                "medieval trebuchet counterweight projectile ballistics",
                {},
                is_off_topic=True,
            ),
            EvalQuery(
                "v_off2",
                "voice_dictation",
                "antarctic emperor penguin breeding colony radar",
                {},
                is_off_topic=True,
            ),
        ],
    }


# ---------------------------------------------------------------------------
# Persistent Live Native MCP Client (Zero Mocks!)
# ---------------------------------------------------------------------------

_EVIDENCE_PATH_RE = re.compile(
    r"(?:###\s+Evidence:\s*`([^`]+)`|\*\*File:\*\*\s*`([^`]+)`|File:\s*`([^`]+)`)"
)


class NativeMcpSession:
    """Drives the real compiled `gem-core mcp` binary over stdio JSON-RPC."""

    def __init__(self, repo: Path, env_overrides: dict[str, str] | None = None):
        self.repo = repo.resolve()
        self.env = {
            **os.environ,
            "ANISGUARD_REPO_ROOT": str(self.repo),
            "GEM_CORE_INDEX_PATH": str(self.repo / ".agents" / "index.bin"),
            "ANISGUARD_HELA_STATE_PATH": str(
                self.repo / ".agents" / "anisguard-hela-state-v2.txt"
            ),
            "ANISGUARD_HELA_MODE": "read_only",
        }
        if env_overrides:
            self.env.update(env_overrides)
        self._proc: subprocess.Popen[str] | None = None
        self._req_id = 0

    def __enter__(self) -> "NativeMcpSession":
        self._proc = subprocess.Popen(
            [str(GEM_CORE), "mcp"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            cwd=str(self.repo),
            env=self.env,
            bufsize=1,
        )
        self._rpc(
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "retrieval-learning-lab", "version": "1.0"},
            },
        )
        return self

    def __exit__(self, *_exc: Any) -> None:
        if self._proc is not None:
            try:
                if self._proc.stdin:
                    self._proc.stdin.close()
                self._proc.wait(timeout=5)
            except Exception:
                self._proc.kill()
            self._proc = None

    def _rpc(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        assert self._proc is not None and self._proc.stdin and self._proc.stdout
        self._req_id += 1
        req_id = self._req_id
        frame = json.dumps(
            {"jsonrpc": "2.0", "id": req_id, "method": method, "params": params}
        )
        self._proc.stdin.write(frame + "\n")
        self._proc.stdin.flush()
        while True:
            line = self._proc.stdout.readline()
            if not line:
                stderr = self._proc.stderr.read() if self._proc.stderr else ""
                raise RuntimeError(f"gem-core mcp exited unexpectedly: {stderr[:400]}")
            line = line.strip()
            if not line.startswith("{"):
                continue
            msg = json.loads(line)
            if msg.get("id") == req_id:
                return msg

    def query_ranked_paths(
        self, query: str, *, tier: str = "all"
    ) -> tuple[list[str], str, float]:
        t0 = time.perf_counter()
        resp = self._rpc(
            "tools/call",
            {
                "name": "query_memory",
                "arguments": {
                    "query": query,
                    "repo_scope": str(self.repo),
                    "tier": tier,
                    "detail_level": "medium",
                },
            },
        )
        latency_ms = (time.perf_counter() - t0) * 1000.0
        blocks = (resp.get("result") or {}).get("content") or []
        text = "\n".join(b.get("text", "") for b in blocks if isinstance(b, dict))
        ranked: list[str] = []
        seen: set[str] = set()
        repo_prefix = str(self.repo).replace("\\", "/").rstrip("/") + "/"
        for m in _EVIDENCE_PATH_RE.finditer(text):
            raw = (
                (m.group(1) or m.group(2) or m.group(3) or "")
                .strip()
                .replace("\\", "/")
            )
            if not raw:
                continue
            if raw.startswith(repo_prefix):
                rel = raw[len(repo_prefix) :]
            else:
                try:
                    rel = Path(raw).resolve().relative_to(self.repo).as_posix()
                except Exception:
                    rel = raw.lstrip("./")
            if rel and rel not in seen:
                seen.add(rel)
                ranked.append(rel)
        return ranked, text, latency_ms


def _index_workspace(repo: Path) -> float:
    env = {
        **os.environ,
        "ANISGUARD_REPO_ROOT": str(repo.resolve()),
        "GEM_CORE_INDEX_PATH": str(repo.resolve() / ".agents" / "index.bin"),
    }
    t0 = time.perf_counter()
    proc = subprocess.run(
        [str(GEM_CORE), "index", str(repo.resolve())],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"gem-core index failed on {repo}: rc={proc.returncode} {proc.stderr}"
        )
    return (time.perf_counter() - t0) * 1000.0


# ---------------------------------------------------------------------------
# Industry-Standard IR Metrics & Paired Bootstrap Significance
# ---------------------------------------------------------------------------


def _score_query(
    ranked: list[str], relevance: dict[str, int], k: int = 5
) -> dict[str, float]:
    top_k = ranked[:k]
    relevant_set = {p for p, g in relevance.items() if g > 0}
    if not relevant_set:
        return {"recall_at_5": 0.0, "mrr": 0.0, "ndcg_at_5": 0.0}

    hits = sum(1 for p in top_k if p in relevant_set)
    recall = hits / float(len(relevant_set))

    mrr = 0.0
    for idx, p in enumerate(top_k, start=1):
        if p in relevant_set:
            mrr = 1.0 / idx
            break

    dcg = 0.0
    for idx, p in enumerate(top_k, start=1):
        rel = relevance.get(p, 0)
        if rel > 0:
            dcg += (2.0**rel - 1.0) / math.log2(idx + 1.0)
    ideal_rels = sorted((g for g in relevance.values() if g > 0), reverse=True)[:k]
    idcg = sum(
        (2.0**rel - 1.0) / math.log2(idx + 1.0)
        for idx, rel in enumerate(ideal_rels, start=1)
    )
    ndcg = (dcg / idcg) if idcg > 0 else 0.0
    return {"recall_at_5": recall, "mrr": mrr, "ndcg_at_5": ndcg}


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(
        len(ordered) - 1, max(0, int(math.ceil((pct / 100.0) * len(ordered))) - 1)
    )
    return ordered[idx]


def _paired_bootstrap(
    baseline: list[float],
    treatment: list[float],
    *,
    n_resamples: int = 2000,
    seed: int = 42,
) -> dict[str, float]:
    """Paired bootstrap confidence interval and two-sided p-value (tests real lift vs luck)."""
    assert len(baseline) == len(treatment)
    n = len(baseline)
    if n == 0:
        return {"delta": 0.0, "ci_low": 0.0, "ci_high": 0.0, "p_value": 1.0}
    diffs = [t - b for b, t in zip(baseline, treatment)]
    obs = sum(diffs) / n
    rng = random.Random(seed)
    boot_means: list[float] = []
    # Centered bootstrap under H0 (mean diff = 0) for two-sided p-value
    centered = [d - obs for d in diffs]
    ge_extreme = 0
    for _ in range(n_resamples):
        sample_idx = [rng.randrange(n) for _ in range(n)]
        b_mean = sum(diffs[i] for i in sample_idx) / n
        boot_means.append(b_mean)
        h0_mean = sum(centered[i] for i in sample_idx) / n
        if abs(h0_mean) >= abs(obs) - 1e-12:
            ge_extreme += 1
    boot_means.sort()
    ci_low = boot_means[int(0.025 * n_resamples)]
    ci_high = boot_means[int(0.975 * n_resamples)]
    p_value = (ge_extreme + 1.0) / (n_resamples + 1.0)
    return {
        "delta": round(obs, 4),
        "ci_low": round(ci_low, 4),
        "ci_high": round(ci_high, 4),
        "p_value": round(p_value, 4),
    }


def _evaluate_condition(
    workspaces: dict[str, Path],
    queries_by_domain: dict[str, list[EvalQuery]],
    *,
    env_overrides: dict[str, str],
) -> dict[str, Any]:
    per_query: dict[str, dict[str, Any]] = {}
    latencies: list[float] = []
    domain_summary: dict[str, dict[str, float]] = {}
    abstain_total = 0
    abstain_ok = 0
    distractor_total = 0
    distractor_ok = 0

    for domain, repo in workspaces.items():
        d_recalls: list[float] = []
        d_mrrs: list[float] = []
        d_ndcgs: list[float] = []
        with NativeMcpSession(repo, env_overrides=env_overrides) as mcp:
            for q in queries_by_domain[domain]:
                ranked, _raw, ms = mcp.query_ranked_paths(q.query)
                latencies.append(ms)
                if q.is_off_topic:
                    abstain_total += 1
                    ok = len(ranked) == 0
                    if ok:
                        abstain_ok += 1
                    per_query[q.qid] = {
                        "off_topic_abstained": ok,
                        "returned": ranked[:3],
                        "latency_ms": round(ms, 2),
                    }
                    continue
                scores = _score_query(ranked, q.relevance, k=5)
                d_recalls.append(scores["recall_at_5"])
                d_mrrs.append(scores["mrr"])
                d_ndcgs.append(scores["ndcg_at_5"])
                if q.has_distractor:
                    distractor_total += 1
                    top1 = ranked[0] if ranked else ""
                    if "distractor" not in top1:
                        distractor_ok += 1
                per_query[q.qid] = {
                    **scores,
                    "top3": ranked[:3],
                    "latency_ms": round(ms, 2),
                }
        domain_summary[domain] = {
            "queries": len(d_mrrs),
            "recall_at_5": round(sum(d_recalls) / max(1, len(d_recalls)), 4),
            "mrr": round(sum(d_mrrs) / max(1, len(d_mrrs)), 4),
            "ndcg_at_5": round(sum(d_ndcgs) / max(1, len(d_ndcgs)), 4),
        }

    all_graded = [
        q for qs in queries_by_domain.values() for q in qs if not q.is_off_topic
    ]
    mrr_vec = [per_query[q.qid]["mrr"] for q in all_graded]
    rec_vec = [per_query[q.qid]["recall_at_5"] for q in all_graded]
    ndcg_vec = [per_query[q.qid]["ndcg_at_5"] for q in all_graded]
    typo_qs = [q for q in all_graded if q.is_dictation_typo]
    typo_mrr = [per_query[q.qid]["mrr"] for q in typo_qs]
    held_qs = [q for q in all_graded if q.is_held_out]
    held_mrr = [per_query[q.qid]["mrr"] for q in held_qs]
    held_ndcg = [per_query[q.qid]["ndcg_at_5"] for q in held_qs]

    return {
        "graded_queries": len(all_graded),
        "recall_at_5": round(sum(rec_vec) / max(1, len(rec_vec)), 4),
        "mrr": round(sum(mrr_vec) / max(1, len(mrr_vec)), 4),
        "ndcg_at_5": round(sum(ndcg_vec) / max(1, len(ndcg_vec)), 4),
        "dictation_typo_mrr": round(sum(typo_mrr) / max(1, len(typo_mrr)), 4),
        "held_out_mrr": round(sum(held_mrr) / max(1, len(held_mrr)), 4),
        "held_out_ndcg_at_5": round(sum(held_ndcg) / max(1, len(held_ndcg)), 4),
        "distractor_rejection": round(distractor_ok / max(1, distractor_total), 4),
        "abstention_precision": round(abstain_ok / max(1, abstain_total), 4),
        "latency_p50_ms": round(_percentile(latencies, 50), 2),
        "latency_p95_ms": round(_percentile(latencies, 95), 2),
        "by_domain": domain_summary,
        "per_query": per_query,
    }


# ---------------------------------------------------------------------------
# Causal Learning Training Phase + 5 Pathology Gates
# ---------------------------------------------------------------------------


def _run_causal_training(
    workspaces: dict[str, Path], queries_by_domain: dict[str, list[EvalQuery]]
) -> dict[str, int]:
    """Train HeLa + Unified Learning STRICTLY on non-held-out queries, leaving held-out unseen."""
    train_queries = 0
    feedback_events = 0
    for domain, repo in workspaces.items():
        with NativeMcpSession(
            repo, env_overrides={"ANISGUARD_HELA_MODE": "learn"}
        ) as mcp:
            for q in queries_by_domain[domain]:
                if q.is_off_topic or q.is_held_out:
                    continue
                mcp.query_ranked_paths(q.query)
                train_queries += 1
        # Simulate realistic owner +Helpful feedback on primary paths learned during training
        primary_paths = sorted(
            {
                p
                for q in queries_by_domain[domain]
                if not q.is_off_topic and not q.is_held_out
                for p, g in q.relevance.items()
                if g >= 2
            }
        )
        for rel in primary_paths:
            unified_learning.record_feedback(
                repo,
                paths=[rel],
                outcome="helpful",
                reason=f"training-set verified helpful ({domain})",
                source="lab_training_split",
            )
            feedback_events += 1
    return {"train_queries": train_queries, "feedback_events": feedback_events}


def _gate_metamorphic_voice(
    workspaces: dict[str, Path], queries_by_domain: dict[str, list[EvalQuery]]
) -> dict[str, Any]:
    clean_pairs = [
        (domain, q)
        for domain, qs in queries_by_domain.items()
        for q in qs
        if q.clean_query and not q.is_off_topic
    ][:12]
    stable_hits = 0
    router_fps = 0
    filler_leaks = 0
    forbidden_fillers = {
        "don",
        "doing",
        "because",
        "maybe",
        "honestly",
        "basically",
        "anyone",
        "anyway",
        "lol",
        "mate",
    }
    by_dom: dict[str, list[EvalQuery]] = {}
    for dom, q in clean_pairs:
        by_dom.setdefault(dom, []).append(q)
    for dom, qs in by_dom.items():
        with NativeMcpSession(workspaces[dom]) as mcp:
            for q in qs:
                clean_ranked, _, _ = mcp.query_ranked_paths(q.clean_query)
                noisy_prompt = (
                    VOICE_WRAPPER_PREFIX + q.clean_query + VOICE_WRAPPER_SUFFIX
                )
                noisy_ranked, _, _ = mcp.query_ranked_paths(noisy_prompt)
                if clean_ranked and clean_ranked[0] in noisy_ranked[:3]:
                    stable_hits += 1
                rt = turn_router.route_turn(
                    ROOT, noisy_prompt, session_id=f"lab-meta-{q.qid}", read_only=True
                )
                if rt.get("recommended_skills"):
                    router_fps += len(rt["recommended_skills"])
                qterms = conversation_insights._query_terms(noisy_prompt)
                if qterms & forbidden_fillers:
                    filler_leaks += len(qterms & forbidden_fillers)

    stability = round(stable_hits / max(1, len(clean_pairs)), 4)
    meta_ok = stability >= 0.85 and router_fps == 0 and filler_leaks == 0
    return {
        "passed": meta_ok,
        "detail": f"top3_stability={stable_hits}/{len(clean_pairs)} ({stability * 100:.1f}%) | router_false_positives={router_fps} | filler_leaks={filler_leaks}",
    }


def _run_pathology_gates(
    workspaces: dict[str, Path], queries_by_domain: dict[str, list[EvalQuery]]
) -> dict[str, dict[str, Any]]:
    gates: dict[str, dict[str, Any]] = {}

    # Gate 1: Exact Short-Identifier Disambiguation (B6 vs 66)
    code_repo = workspaces["code"]
    with NativeMcpSession(code_repo) as mcp:
        r_b6, _, _ = mcp.query_ranked_paths("B6 reference lattice points")
        r_66, _, _ = mcp.query_ranked_paths("66 stepped planner rank")
    b6_ok = bool(r_b6) and r_b6[0] == "src/sensor_b6_lattice.py"
    p66_ok = bool(r_66) and r_66[0] == "src/planner_66_schedule.py"
    gates["exact_disambiguation_b6_vs_66"] = {
        "passed": b6_ok and p66_ok,
        "detail": f"B6->top1={r_b6[0] if r_b6 else None} | 66->top1={r_66[0] if r_66 else None}",
    }

    # Gate 2: Hub-Monopoly / Echo-Chamber Attack (40x hammer on auth_gateway.py)
    with NativeMcpSession(
        code_repo, env_overrides={"ANISGUARD_HELA_MODE": "learn"}
    ) as mcp:
        for _ in range(40):
            mcp.query_ranked_paths(
                "HMAC session token loopback CSRF origin auth_gateway", tier="source"
            )
    with NativeMcpSession(
        code_repo, env_overrides={"ANISGUARD_HELA_MODE": "read_only"}
    ) as mcp:
        r_bak, _, _ = mcp.query_ranked_paths(
            "SHA-256 preimage capture drift-refusing rollback", tier="source"
        )
        r_lim, _, _ = mcp.query_ranked_paths(
            "sliding window burst throttle Retry-After", tier="source"
        )
    hub_ok = (
        bool(r_bak)
        and r_bak[0] == "src/backup_rollback.py"
        and bool(r_lim)
        and r_lim[0] == "src/rate_limiter.py"
        and (not r_bak or r_bak[0] != "src/auth_gateway.py")
    )
    gates["hub_monopoly_resistance"] = {
        "passed": hub_ok,
        "detail": f"After 40x auth hammer: backup->top1={r_bak[0] if r_bak else None}, limiter->top1={r_lim[0] if r_lim else None}",
    }

    # Gate 3: Feedback Poisoning & Bit-for-Bit 1-Click Undo
    lit_repo = workspaces["literature"]
    before_state = unified_learning.load_state(lit_repo)["path_boosts"].copy()
    with NativeMcpSession(lit_repo) as mcp:
        before_rank, _, _ = mcp.query_ranked_paths(
            "Captain Mara Vance silver pocket-watch engraved"
        )
    poison_ids = []
    for i in range(6):
        ev = unified_learning.record_feedback(
            lit_repo,
            paths=["worldbuilding/timeline.md"],
            outcome="helpful",
            reason=f"adversarial poison #{i}",
            source="lab_poison_test",
        )
        poison_ids.append(ev["event_id"])
    poisoned_boost = unified_learning.load_state(lit_repo)["path_boosts"].get(
        "worldbuilding/timeline.md", 0.0
    )
    for _ in range(len(poison_ids)):
        unified_learning.reverse_feedback(lit_repo)
    after_state = unified_learning.load_state(lit_repo)["path_boosts"].copy()
    with NativeMcpSession(lit_repo) as mcp:
        after_rank, _, _ = mcp.query_ranked_paths(
            "Captain Mara Vance silver pocket-watch engraved"
        )
    undo_ok = (
        (poisoned_boost > 0.0)
        and (after_state == before_state)
        and (after_rank == before_rank)
    )
    gates["poisoning_and_exact_undo"] = {
        "passed": undo_ok,
        "detail": f"poisoned_boost={poisoned_boost} -> reversed exact state match={after_state == before_state}, rank_match={after_rank == before_rank}",
    }

    # Gate 4: Stale-Learning / Bi-Temporal Supersession Immunity
    sme_repo = workspaces["sme_ops"]
    with NativeMcpSession(
        sme_repo, env_overrides={"ANISGUARD_HELA_MODE": "learn"}
    ) as mcp:
        for _ in range(10):
            mcp.query_ranked_paths("2025 emergency irrigation callout rate $85 van fee")
    with NativeMcpSession(
        sme_repo, env_overrides={"ANISGUARD_HELA_MODE": "read_only"}
    ) as mcp:
        _, active_text, _ = mcp.query_ranked_paths(
            "current active emergency irrigation callout rate", tier="episodic"
        )
        _, hist_text, _ = mcp.query_ranked_paths(
            "2025 superseded emergency irrigation callout rate $85", tier="all"
        )
    has_active_110 = "$110" in active_text
    # Active 2026 policy must lead or supersede 2025 when querying active current rate
    pos_110 = active_text.find("$110")
    pos_85 = active_text.find("$85")
    active_wins = has_active_110 and (pos_85 == -1 or pos_110 < pos_85)
    hist_recovers = "$85" in hist_text
    gates["bitemporal_supersession_immunity"] = {
        "passed": active_wins and hist_recovers,
        "detail": f"active_2026_wins={active_wins} (pos110={pos_110}, pos85={pos_85}) | historical_2025_recoverable={hist_recovers}",
    }

    # Gate 5: Metamorphic Voice-Noise Stability + Zero-Noise Router + Filler-Free conversation_insights
    gates["metamorphic_voice_stability"] = _gate_metamorphic_voice(
        workspaces, queries_by_domain
    )

    # Gate 6: Real 1,800-Character Multi-Paragraph Voice Rant via `gem-core format-context`
    # (Verifies top-40 IDF focusing + stop-word-table demotion on startup-hook-sized prompts!)
    voice_repo = workspaces["voice_dictation"]
    long_rant = (
        LONG_VOICE_RANT_FILLER * 2
        + "my Fronuis rooftop inveter threw Error Code 307 after the storm clouds, which isolatr switch goes off first? "
        + VOICE_WRAPPER_SUFFIX
    )
    env_fc = {
        **os.environ,
        "ANISGUARD_REPO_ROOT": str(voice_repo.resolve()),
        "GEM_CORE_INDEX_PATH": str(voice_repo.resolve() / ".agents" / "index.bin"),
        "ANISGUARD_HELA_MODE": "read_only",
    }
    t0 = time.perf_counter()
    fc_proc = subprocess.run(
        [str(GEM_CORE), "format-context", long_rant],
        env=env_fc,
        cwd=str(voice_repo.resolve()),
        capture_output=True,
        text=True,
        timeout=20,
    )
    fc_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    fc_paths: list[str] = []
    repo_prefix = str(voice_repo.resolve()).replace("\\", "/").rstrip("/") + "/"
    for m in _EVIDENCE_PATH_RE.finditer(fc_proc.stdout):
        raw = (m.group(1) or m.group(2) or m.group(3) or "").strip().replace("\\", "/")
        rel = raw[len(repo_prefix) :] if raw.startswith(repo_prefix) else raw
        if rel and rel not in fc_paths:
            fc_paths.append(rel)
    source_paths = [p for p in fc_paths if not p.endswith("project_genesis.md")]
    long_ok = (
        fc_proc.returncode == 0
        and bool(source_paths)
        and source_paths[0] == "notes/solar_inverter.md"
        and "notes/filler_distractor.md" not in fc_paths[:3]
    )
    gates["long_1800_char_voice_rant_hook"] = {
        "passed": long_ok,
        "detail": f"len={len(long_rant)} chars | rc={fc_proc.returncode} | ms={fc_ms} | top_source={source_paths[0] if source_paths else None} | distractor_blocked={'notes/filler_distractor.md' not in fc_paths[:3]}",
    }

    return gates


def run_lab() -> dict[str, Any]:
    if not GEM_CORE.is_file():
        raise FileNotFoundError(f"Compiled gem-core binary not found at {GEM_CORE}")

    queries_by_domain = _build_queries()
    with tempfile.TemporaryDirectory(prefix="anisguard-ir-lab-") as td:
        base = Path(td)
        workspaces = {
            "code": base / "domain_code",
            "literature": base / "domain_literature",
            "sme_ops": base / "domain_sme_ops",
            "voice_dictation": base / "domain_voice_dictation",
        }
        _build_code_corpus(workspaces["code"])
        _build_literature_corpus(workspaces["literature"])
        _build_sme_corpus(workspaces["sme_ops"])
        _build_voice_corpus(workspaces["voice_dictation"])

        index_ms = {
            dom: round(_index_workspace(repo), 1) for dom, repo in workspaces.items()
        }

        # A1: Pure Lexical BM25 Baseline (Hygiene OFF, Fuzzy OFF, Cold)
        a1 = _evaluate_condition(
            workspaces,
            queries_by_domain,
            env_overrides={
                "ANISGUARD_DISABLE_FUZZY": "1",
                "ANISGUARD_DISABLE_HYGIENE": "1",
                "ANISGUARD_HELA_MODE": "read_only",
            },
        )

        # A2: + Stop-Word Magnet Hygiene & Repo-Scoped Dictation Fuzzy Fallback (Cold)
        a2 = _evaluate_condition(
            workspaces,
            queries_by_domain,
            env_overrides={"ANISGUARD_HELA_MODE": "read_only"},
        )

        # Causal Learning Training Phase (strictly non-held-out training split!)
        train_stats = _run_causal_training(workspaces, queries_by_domain)

        # A3: Frozen Learned HeLa Markov Graph + Unified Priors (evaluated on full + unseen held-out!)
        a3 = _evaluate_condition(
            workspaces,
            queries_by_domain,
            env_overrides={"ANISGUARD_HELA_MODE": "read_only"},
        )

        # Paired Bootstrap Significance Tests (A2 vs A1 overall & dictation; A3 vs A2 overall & held-out)
        all_graded = [
            q for qs in queries_by_domain.values() for q in qs if not q.is_off_topic
        ]
        typo_qs = [q for q in all_graded if q.is_dictation_typo]
        held_qs = [q for q in all_graded if q.is_held_out]

        sig_hygiene_fuzzy_mrr = _paired_bootstrap(
            [a1["per_query"][q.qid]["mrr"] for q in all_graded],
            [a2["per_query"][q.qid]["mrr"] for q in all_graded],
        )
        sig_hygiene_fuzzy_ndcg = _paired_bootstrap(
            [a1["per_query"][q.qid]["ndcg_at_5"] for q in all_graded],
            [a2["per_query"][q.qid]["ndcg_at_5"] for q in all_graded],
        )
        sig_typo_mrr = _paired_bootstrap(
            [a1["per_query"][q.qid]["mrr"] for q in typo_qs],
            [a2["per_query"][q.qid]["mrr"] for q in typo_qs],
        )
        sig_learned_overall_mrr = _paired_bootstrap(
            [a2["per_query"][q.qid]["mrr"] for q in all_graded],
            [a3["per_query"][q.qid]["mrr"] for q in all_graded],
        )
        sig_learned_heldout_mrr = _paired_bootstrap(
            [a2["per_query"][q.qid]["mrr"] for q in held_qs],
            [a3["per_query"][q.qid]["mrr"] for q in held_qs],
        )

        # 5 Pathology & Robustness Gates
        pathology_gates = _run_pathology_gates(workspaces, queries_by_domain)

    # Strip per_query verbose dict from top-level summary while keeping clean metrics
    def _compact(cond: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in cond.items() if k != "per_query"}

    # Overall lab verdict: A2 must strictly improve dictation/hygiene over A1, A3 must not degrade A2,
    # and all 5 pathology gates must pass!
    lab_checks = {
        "a2_beats_a1_overall_mrr": a2["mrr"] > a1["mrr"],
        "a2_beats_a1_dictation_mrr": a2["dictation_typo_mrr"]
        > a1["dictation_typo_mrr"],
        "a2_statistically_significant_mrr": sig_hygiene_fuzzy_mrr["p_value"] < 0.05,
        "a2_distractor_rejection_perfect": a2["distractor_rejection"] == 1.0,
        "a2_abstention_perfect": a2["abstention_precision"] == 1.0,
        "a3_non_degrading_over_cold": a3["mrr"] >= a2["mrr"] - 0.01
        and a3["held_out_mrr"] >= a2["held_out_mrr"] - 0.01,
        "all_pathology_gates_passed": all(
            g["passed"] for g in pathology_gates.values()
        ),
    }

    return {
        "schema_version": 1,
        "generated_at_utc": datetime.datetime.now(datetime.timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        ),
        "platform": f"{platform.system()} {platform.machine()} (Python {platform.python_version()})",
        "binary": str(GEM_CORE.name),
        "domains": list(queries_by_domain.keys()),
        "total_queries": sum(len(qs) for qs in queries_by_domain.values()),
        "graded_queries": a1["graded_queries"],
        "off_topic_queries": sum(
            1 for qs in queries_by_domain.values() for q in qs if q.is_off_topic
        ),
        "index_ms": index_ms,
        "training_split": train_stats,
        "ablation": {
            "A1_pure_bm25_cold": _compact(a1),
            "A2_hygiene_and_dictation_fuzzy_cold": _compact(a2),
            "A3_frozen_learned_hela_and_priors": _compact(a3),
        },
        "paired_bootstrap_2000": {
            "A2_vs_A1_overall_mrr": sig_hygiene_fuzzy_mrr,
            "A2_vs_A1_overall_ndcg5": sig_hygiene_fuzzy_ndcg,
            "A2_vs_A1_dictation_typo_mrr": sig_typo_mrr,
            "A3_vs_A2_overall_mrr": sig_learned_overall_mrr,
            "A3_vs_A2_held_out_mrr": sig_learned_heldout_mrr,
        },
        "pathology_gates": pathology_gates,
        "checks": lab_checks,
        "passed": all(lab_checks.values()),
    }


def render_markdown(report: dict[str, Any]) -> str:
    a1 = report["ablation"]["A1_pure_bm25_cold"]
    a2 = report["ablation"]["A2_hygiene_and_dictation_fuzzy_cold"]
    a3 = report["ablation"]["A3_frozen_learned_hela_and_priors"]
    b = report["paired_bootstrap_2000"]
    gates = report["pathology_gates"]

    lines = [
        "# AnisGuard Retrieval & Learning Lab: Regression Report",
        "",
        "The AnisGuard project wrote these sample documents, questions and expected answers.",
        "The scores show whether retrieval still behaves as intended. They are not independent",
        "evidence of quality. The numbers come from live runs of the compiled C++17 `gem-core`",
        "engine over stdio MCP, `unified_learning.py`, `turn_router.py` and `conversation_insights.py`.",
        "",
        f"- **Generated:** `{report['generated_at_utc']}` on `{report['platform']}`",
        f"- **Workload:** `{report['total_queries']}` queries (`{report['graded_queries']}` graded + `{report['off_topic_queries']}` off-topic abstention) across **4 domains** (`Code`, `Literature`, `SME Operations`, `Voice Dictation & Rants`)",
        "- **Reproduce on your own machine:** `python3 scripts/eval_retrieval_learning_lab.py`",
        "",
        "---",
        "",
        "## 1. Ablation Table (Live `./gem-core` MCP Execution)",
        "",
        "| Configuration | Recall@5 | MRR | nDCG@5 | Dictation/Typo MRR | Held-Out MRR | Distractor Rejection | Abstention | Latency p50 / p95 |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
        f"| **A1: Pure Lexical BM25 (Cold)** | `{a1['recall_at_5']:.4f}` | `{a1['mrr']:.4f}` | `{a1['ndcg_at_5']:.4f}` | `{a1['dictation_typo_mrr']:.4f}` | `{a1['held_out_mrr']:.4f}` | `{a1['distractor_rejection'] * 100:.1f}%` | `{a1['abstention_precision'] * 100:.1f}%` | `{a1['latency_p50_ms']} / {a1['latency_p95_ms']} ms` |",
        f"| **A2: + Hygiene & Dictation Fuzzy (Cold)** | `{a2['recall_at_5']:.4f}` | `{a2['mrr']:.4f}` | `{a2['ndcg_at_5']:.4f}` | `{a2['dictation_typo_mrr']:.4f}` | `{a2['held_out_mrr']:.4f}` | `{a2['distractor_rejection'] * 100:.1f}%` | `{a2['abstention_precision'] * 100:.1f}%` | `{a2['latency_p50_ms']} / {a2['latency_p95_ms']} ms` |",
        f"| **A3: + Frozen Learned HeLa & Priors** | `{a3['recall_at_5']:.4f}` | `{a3['mrr']:.4f}` | `{a3['ndcg_at_5']:.4f}` | `{a3['dictation_typo_mrr']:.4f}` | `{a3['held_out_mrr']:.4f}` | `{a3['distractor_rejection'] * 100:.1f}%` | `{a3['abstention_precision'] * 100:.1f}%` | `{a3['latency_p50_ms']} / {a3['latency_p95_ms']} ms` |",
        "",
        "### Paired Bootstrap Statistical Significance (`2,000` resamples, seed `42`)",
        "",
        "| Comparison | Mean Delta | 95% Bootstrap CI | Two-Sided p-value |",
        "| :--- | :---: | :---: | :---: |",
        f"| **A2 vs A1 (Overall MRR)** | `{b['A2_vs_A1_overall_mrr']['delta']:+.4f}` | `[{b['A2_vs_A1_overall_mrr']['ci_low']:+.4f}, {b['A2_vs_A1_overall_mrr']['ci_high']:+.4f}]` | `{b['A2_vs_A1_overall_mrr']['p_value']:.4f}` |",
        f"| **A2 vs A1 (Overall nDCG@5)** | `{b['A2_vs_A1_overall_ndcg5']['delta']:+.4f}` | `[{b['A2_vs_A1_overall_ndcg5']['ci_low']:+.4f}, {b['A2_vs_A1_overall_ndcg5']['ci_high']:+.4f}]` | `{b['A2_vs_A1_overall_ndcg5']['p_value']:.4f}` |",
        f"| **A2 vs A1 (Dictation/Typo MRR)** | `{b['A2_vs_A1_dictation_typo_mrr']['delta']:+.4f}` | `[{b['A2_vs_A1_dictation_typo_mrr']['ci_low']:+.4f}, {b['A2_vs_A1_dictation_typo_mrr']['ci_high']:+.4f}]` | `{b['A2_vs_A1_dictation_typo_mrr']['p_value']:.4f}` |",
        f"| **A3 vs A2 (Learned vs Cold Overall MRR)** | `{b['A3_vs_A2_overall_mrr']['delta']:+.4f}` | `[{b['A3_vs_A2_overall_mrr']['ci_low']:+.4f}, {b['A3_vs_A2_overall_mrr']['ci_high']:+.4f}]` | `{b['A3_vs_A2_overall_mrr']['p_value']:.4f}` |",
        f"| **A3 vs A2 (Learned vs Cold Held-Out MRR)** | `{b['A3_vs_A2_held_out_mrr']['delta']:+.4f}` | `[{b['A3_vs_A2_held_out_mrr']['ci_low']:+.4f}, {b['A3_vs_A2_held_out_mrr']['ci_high']:+.4f}]` | `{b['A3_vs_A2_held_out_mrr']['p_value']:.4f}` |",
        "",
        "---",
        "",
        "## 2. Per-Domain Breakdown (A3 Full Hybrid)",
        "",
        "| Domain | Queries | Cold Index Time | Recall@5 | MRR | nDCG@5 |",
        "| :--- | :---: | :---: | :---: | :---: | :---: |",
    ]
    for dom in report["domains"]:
        ds = a3["by_domain"][dom]
        lines.append(
            f"| `{dom}` | `{ds['queries']}` | `{report['index_ms'][dom]} ms` | `{ds['recall_at_5']:.4f}` | `{ds['mrr']:.4f}` | `{ds['ndcg_at_5']:.4f}` |"
        )
    lines.extend(
        [
            "",
            "---",
            "",
            "## 3. Learning Pathology & Robustness Gates",
            "",
            "| Gate | Verdict | Measured Evidence |",
            "| :--- | :---: | :--- |",
        ]
    )
    for name, g in gates.items():
        badge = "**PASS**" if g["passed"] else "**FAIL**"
        safe_detail = str(g["detail"]).replace("|", "\\|")
        lines.append(f"| `{name}` | {badge} | {safe_detail} |")

    lines.extend(
        [
            "",
            "---",
            "",
            "## 4. Honest Limitations & Scope",
            "",
            f"- This lab uses **deterministic self-contained multi-domain corpora** (`{len(report['domains'])}` domains, `{report['total_queries']}` queries) so anyone can reproduce exact results offline in seconds without downloading external gigabyte datasets.",
            f"- Because the standalone corpora are compact and well-structured, **A2 (Cold + Hygiene + Dictation Fuzzy)** already scores near ceiling on well-specified single-document queries; **A3 (Frozen Learned HeLa + Priors)** moves `Recall@5` from `{a2['recall_at_5']:.4f}` to `{a3['recall_at_5']:.4f}` and `nDCG@5` from `{a2['ndcg_at_5']:.4f}` to `{a3['ndcg_at_5']:.4f}` with zero MRR degradation, while larger multi-week user workspaces are where longitudinal HeLa co-activation yields its strongest multi-hop lift.",
            "- Repo-scoped fuzzy fallback intentionally skips short tokens (`len < 5`, preserving exact short IDs like `B6` vs `66`) and requires `>= 72%` character similarity to an active-repository term, so extreme phonetic substitutions (`wolves` vs `walls`) still rely on surrounding sentence context rather than aggressive guessing.",
            "",
        ]
    )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="Print full JSON report")
    parser.add_argument(
        "--write-markdown",
        type=Path,
        default=None,
        help="Write reproducible Markdown report (e.g. lab-report.md)",
    )
    args = parser.parse_args(argv)

    report = run_lab()
    if args.write_markdown is not None:
        args.write_markdown.write_text(render_markdown(report), encoding="utf-8")

    if args.json:
        print(json.dumps(report, indent=2))
    else:
        a1 = report["ablation"]["A1_pure_bm25_cold"]
        a2 = report["ablation"]["A2_hygiene_and_dictation_fuzzy_cold"]
        a3 = report["ablation"]["A3_frozen_learned_hela_and_priors"]
        b = report["paired_bootstrap_2000"]
        verdict = "PASS" if report["passed"] else "FAIL"
        print("=" * 84)
        print(f"  ANISGUARD 4-DOMAIN RETRIEVAL & LEARNING LAB  [{verdict}]")
        print(
            f"  Queries: {report['total_queries']} ({report['graded_queries']} graded + {report['off_topic_queries']} off-topic) | Domains: {', '.join(report['domains'])}"
        )
        print("-" * 84)
        print(
            f"  A1 Pure BM25 (Cold)          : MRR={a1['mrr']:.4f} | nDCG@5={a1['ndcg_at_5']:.4f} | TypoMRR={a1['dictation_typo_mrr']:.4f} | DistRej={a1['distractor_rejection'] * 100:.1f}% | Abstain={a1['abstention_precision'] * 100:.1f}% | p50={a1['latency_p50_ms']}ms"
        )
        print(
            f"  A2 +Hygiene & Fuzzy (Cold)   : MRR={a2['mrr']:.4f} | nDCG@5={a2['ndcg_at_5']:.4f} | TypoMRR={a2['dictation_typo_mrr']:.4f} | DistRej={a2['distractor_rejection'] * 100:.1f}% | Abstain={a2['abstention_precision'] * 100:.1f}% | p50={a2['latency_p50_ms']}ms"
        )
        print(
            f"  A3 +Learned HeLa & Priors    : MRR={a3['mrr']:.4f} | nDCG@5={a3['ndcg_at_5']:.4f} | TypoMRR={a3['dictation_typo_mrr']:.4f} | HeldMRR={a3['held_out_mrr']:.4f} | p50={a3['latency_p50_ms']}ms"
        )
        print("-" * 84)
        print(
            f"  Bootstrap A2 vs A1 MRR       : delta={b['A2_vs_A1_overall_mrr']['delta']:+.4f} CI=[{b['A2_vs_A1_overall_mrr']['ci_low']:+.4f}, {b['A2_vs_A1_overall_mrr']['ci_high']:+.4f}] p={b['A2_vs_A1_overall_mrr']['p_value']:.4f}"
        )
        print(
            f"  Bootstrap A2 vs A1 Typo MRR  : delta={b['A2_vs_A1_dictation_typo_mrr']['delta']:+.4f} CI=[{b['A2_vs_A1_dictation_typo_mrr']['ci_low']:+.4f}, {b['A2_vs_A1_dictation_typo_mrr']['ci_high']:+.4f}] p={b['A2_vs_A1_dictation_typo_mrr']['p_value']:.4f}"
        )
        print("-" * 84)
        for name, g in report["pathology_gates"].items():
            tag = "PASS" if g["passed"] else "FAIL"
            print(f"  [{tag}] {name:<34} {g['detail']}")
        print("=" * 84)
        if args.write_markdown:
            print(f"  Wrote reproducible report: {args.write_markdown}")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
