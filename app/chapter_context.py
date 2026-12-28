# -*- coding: utf-8 -*-
"""
Whole-Page / Whole-Chapter Discourse Context Engine for EngBot EN<->KA Translation.

Analyzes an entire page or chapter deterministically (<5ms, zero network calls) BEFORE
translating paragraph 1 so every paragraph benefits from full chapter-level awareness:
  1. Narrative POV & Tense -> keeps pronouns and Georgian screeve series consistent.
  2. Setting, Domain & Literary Register -> aligns tone and domain vocabulary.
  3. Active Character Roster & Georgian T-V Formality (`შენ` vs `თქვენ`) -> detects
     titled authority figures vs intimate kin/friends and ALL-CAPS proper names.
  4. Whole-Chapter Polysemous Word Disambiguation (36 high-impact English polysemes) ->
     resolves competing Georgian word senses using chapter-wide + paragraph-local
     co-occurrence signals, including dual-sense contrast notes when a page deliberately
     uses two senses (e.g. riverbank vs merchant's bank, watch spring vs spring thaw).
  5. Compact, deterministic ~90-token `[Chapter Context Brief]` that stays byte-identical
     across every paragraph in a chapter so Ollama KV-caches it ONCE per chapter (0ms
     extra prompt eval overhead after paragraph 1).
  6. `RollingDiscourseMemory` -> bilingual `[Previous EN -> KA Anchor]` sliding window.
  7. `audit_chapter_cohesion` -> post-chapter terminology, polyseme & entity cohesion
     auditor with safe, suffix-preserving auto-unification when unambiguous.
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Any, Dict, List, Optional, Sequence, Tuple

CHAPTER_CONTEXT_VERSION = "chapter-context-v1"

# ---------------------------------------------------------------------------
# 1. Whole-Chapter Polysemous Word Disambiguation Lexicon (36 polysemes)
# ---------------------------------------------------------------------------
POLYSEME_LEXICON: Dict[str, Dict[str, Any]] = {
    "bank": {
        "pattern": r"\b(?:river)?banks?\b",
        "senses": [
            {
                "id": "riverbank",
                "ka": "ნაპირი",
                "label": "river",
                "ka_stems": ["ნაპირ"],
                "strong_phrases": [
                    r"\briver\s*bank\b", r"\blower\s+bank\b", r"\bupper\s+bank\b",
                    r"\bfar\s+bank\b", r"\bopposite\s+bank\b", r"\bmuddy\s+bank\b",
                    r"\balong\s+the\s+bank\b", r"\bon\s+the\s+bank\b", r"\bof\s+the\s+lower\s+bank\b",
                ],
                "signals": [
                    "river", "water", "shore", "current", "barge", "boat", "vessel",
                    "reed", "reeds", "mud", "silt", "bridge", "willow", "flood", "tide",
                    "embankment", "upstream", "downstream", "wharf", "quay", "canal",
                    "harbor", "harbour", "ferry", "stream", "mist", "pier", "waterfront",
                ],
            },
            {
                "id": "financial_bank",
                "ka": "ბანკი",
                "label": "finance",
                "ka_stems": ["ბანკ"],
                "strong_phrases": [
                    r"\bbank\s+vault\b", r"\bmerchant(?:'s)?\s+bank\b", r"\bcentral\s+bank\b",
                    r"\bbank\s+account\b", r"\bbank\s+notes?\b", r"\bvault\s+of\s+the\s+bank\b",
                    r"\bbanking\s+house\b",
                ],
                "signals": [
                    "vault", "loan", "loans", "account", "credit", "deposit", "teller",
                    "banker", "merchant", "debt", "money", "ledger", "interest", "mint",
                    "currency", "mortgage", "treasury", "gold", "coin", "coins", "capital",
                ],
            },
        ],
    },
    "order": {
        "pattern": r"\borders?\b",
        "senses": [
            {
                "id": "brotherhood_order",
                "ka": "ორდენი",
                "label": "society",
                "ka_stems": ["ორდენ"],
                "title_case_bonus": 7,
                "strong_phrases": [
                    r"\bthe\s+Order\b", r"\bOrder(?:'s|s')\b", r"\bElder\s+of\s+the\s+Order\b",
                    r"\bmembers?\s+of\s+the\s+Order\b", r"\bsecret\s+order\b", r"\bancient\s+order\b",
                ],
                "signals": [
                    "brotherhood", "council", "vow", "initiate", "oath", "guild", "lodge",
                    "member", "members", "keeper", "seal", "ritual", "speaker", "elder",
                    "magistrate", "cloak", "hooded", "sacred", "monastery", "chapter",
                ],
            },
            {
                "id": "command_order",
                "ka": "ბრძანება",
                "label": "command",
                "ka_stems": ["ბრძანებ"],
                "strong_phrases": [
                    r"\bgave\s+(?:an?|the)\s+order\b", r"\bissued\s+(?:an?|the)\s+order\b",
                    r"\bstrict\s+order\b", r"\bunder\s+orders\b", r"\bfollow\s+orders\b",
                    r"\bobey\s+(?:the\s+)?orders?\b", r"\bby\s+order\s+of\b",
                ],
                "signals": [
                    "obey", "command", "commander", "military", "officer", "soldier",
                    "soldiers", "arrest", "march", "guard", "regiment", "captain", "decree",
                ],
            },
            {
                "id": "tidiness_order",
                "ka": "წესრიგი",
                "label": "tidiness",
                "ka_stems": ["წესრიგ"],
                "strong_phrases": [
                    r"\blaw\s+and\s+order\b", r"\bpublic\s+order\b", r"\brestore\s+order\b",
                    r"\bkeep\s+order\b", r"\bin\s+order\s+to\b", r"\bout\s+of\s+order\b",
                    r"\border\s+over\s+chaos\b", r"\bsocial\s+order\b", r"\bkind\s+of\s+order\b",
                    r"\bfirst\s+order\s+of\s+business\b", r"\bnew\s+order\b", r"\bexisting\s+order\b",
                    r"\bestablished\s+order\b", r"\bmoral\s+order\b",
                ],
                "signals": [
                    "chaos", "disorder", "neat", "tidy", "sequence", "alphabetical",
                    "harmony", "discipline", "arranged", "civil", "society", "institution",
                ],
            },
        ],
    },
    "league": {
        "pattern": r"\bleagues?\b",
        "senses": [
            {
                "id": "organization_league",
                "ka": "ორდენი/ლიგა",
                "label": "fellowship",
                "ka_stems": ["ორდენ", "ლიგ"],
                "title_case_bonus": 7,
                "strong_phrases": [
                    r"\bthe\s+League\b", r"\bLeague\s+of\b", r"\bmembers?\s+of\s+the\s+League\b",
                    r"\bin\s+league\s+with\b",
                ],
                "signals": [
                    "brotherhood", "pilgrim", "pilgrims", "council", "alliance",
                    "fellowship", "federation", "pact", "member", "speaker", "journey",
                ],
            },
            {
                "id": "distance_league",
                "ka": "მილი/ლიე",
                "label": "distance",
                "ka_stems": ["მილ", "ლიე"],
                "strong_phrases": [
                    r"\bleagues?\s+away\b", r"\bleagues?\s+from\b", r"\bthree\s+leagues\b",
                    r"\bseven\s+leagues\b", r"\btwenty\s+thousand\s+leagues\b",
                ],
                "signals": [
                    "miles", "fathoms", "distance", "sea", "nautical", "rode", "marched",
                    "south", "north", "east", "west", "coast", "horizon",
                ],
            },
        ],
    },
    "speaker": {
        "pattern": r"\bspeakers?\b",
        "senses": [
            {
                "id": "orator_speaker",
                "ka": "მომხსენებელი",
                "label": "person",
                "ka_stems": ["მომხსენებელ", "მომხსენებლ", "სპიკერ"],
                "title_case_bonus": 7,
                "strong_phrases": [
                    r"\bthe\s+Speaker\b", r"\bSpeaker\s+of\s+the\b", r"\bSpeaker\s+spoke\b",
                    r"\bSpeaker\s+addressed\b",
                ],
                "signals": [
                    "hall", "podium", "council", "addressed", "voice", "assembly",
                    "parliament", "chamber", "speech", "audience", "elder", "magistrate",
                    "crowd", "orator", "order", "league", "debate",
                ],
            },
            {
                "id": "audio_speaker",
                "ka": "დინამიკი",
                "label": "audio",
                "ka_stems": ["დინამიკ"],
                "strong_phrases": [
                    r"\bloud\s*speaker\b", r"\bradio\s+speaker\b", r"\bthrough\s+the\s+speaker\b",
                    r"\bcrackled\s+from\s+the\s+speaker\b",
                ],
                "signals": [
                    "radio", "audio", "volume", "wire", "stereo", "bluetooth", "static",
                    "crackled", "amplifier", "microphone", "broadcast", "electronic",
                ],
            },
        ],
    },
    "spring": {
        "pattern": r"\b(?:main|hair)?springs?\b",
        "senses": [
            {
                "id": "mechanical_spring",
                "ka": "ზამბარა",
                "label": "coil",
                "ka_stems": ["ზამბარ"],
                "strong_phrases": [
                    r"\bcoiled\s+(?:steel\s+)?spring\b", r"\bsteel\s+spring\b",
                    r"\bmain\s*spring\b", r"\bhair\s*spring\b", r"\bwatch\s+spring\b",
                    r"\bclock\s+spring\b", r"\bwound\s+spring\b", r"\bbrass\s+spring\b",
                ],
                "signals": [
                    "watch", "clock", "clockmaker", "watchmaker", "steel", "coil", "coiled",
                    "wound", "tension", "brass", "gear", "gears", "cog", "cogs", "escapement",
                    "mechanism", "metal", "snap", "pendulum", "bench", "tick", "ticking",
                ],
            },
            {
                "id": "season_spring",
                "ka": "გაზაფხული",
                "label": "season",
                "ka_stems": ["გაზაფხულ"],
                "strong_phrases": [
                    r"\bspring\s+thaw\b", r"\bearly\s+spring\b", r"\blate\s+spring\b",
                    r"\bevery\s+spring\b", r"\beach\s+spring\b",
                    r"\bspring\s+(?:rain|showers?|storms?|wind|breeze|mud|mist|fog|skies|sky|sun|morning|evening|dusk|twilight|flood|air)\b",
                    r"\bin\s+spring\b", r"\bthat\s+spring\b",
                ],
                "signals": [
                    "thaw", "thawing", "snow", "snowmelt", "meltwater", "melt", "melting",
                    "winter", "summer", "autumn", "bloom", "blossom", "blossoms", "april",
                    "march", "may", "frost", "buds", "season", "swollen", "rain", "shower",
                    "showers", "storm", "storms", "breeze", "sleet", "shelter", "overcoat",
                ],
            },
            {
                "id": "water_spring",
                "ka": "წყარო",
                "label": "water_source",
                "ka_stems": ["წყარო"],
                "strong_phrases": [
                    r"\bhot\s+spring\b", r"\bcold\s+spring\b", r"\bmountain\s+spring\b",
                    r"\bmineral\s+spring\b", r"\bfresh\s+spring\b", r"\bspring\s+water\b",
                ],
                "signals": [
                    "mineral", "well", "bubbled", "gushed", "fountain", "drink", "thirst",
                    "clear", "limestone", "hillside",
                ],
            },
        ],
    },
    "vessel": {
        "pattern": r"\bvessels?\b",
        "senses": [
            {
                "id": "ship_vessel",
                "ka": "ხომალდი",
                "label": "ship",
                "ka_stems": ["ხომალდ", "გემ", "ნავ"],
                "strong_phrases": [
                    r"\briver\s+vessel\b", r"\bsailing\s+vessel\b", r"\bmerchant\s+vessel\b",
                    r"\bboard(?:ed)?\s+the\s+vessel\b", r"\bmoored\s+vessel\b",
                ],
                "signals": [
                    "river", "sea", "sail", "barge", "prow", "bow", "hull", "deck",
                    "harbor", "harbour", "dock", "wharf", "crew", "captain", "cargo",
                    "anchor", "oars", "moored", "voyage", "current", "bank", "water",
                ],
            },
            {
                "id": "container_vessel",
                "ka": "ჭურჭელი",
                "label": "container",
                "ka_stems": ["ჭურჭელ", "ჭურჭლ"],
                "strong_phrases": [
                    r"\bclay\s+vessel\b", r"\bglass\s+vessel\b", r"\bearthen\s+vessel\b",
                    r"\bbronze\s+vessel\b", r"\bempty\s+vessel\b",
                ],
                "signals": [
                    "clay", "glass", "pour", "poured", "wine", "oil", "cup", "jar",
                    "earthen", "ceramic", "liquid", "altar", "table",
                ],
            },
            {
                "id": "blood_vessel",
                "ka": "სისხლძარღვი",
                "label": "anatomy",
                "ka_stems": ["სისხლძარღვ"],
                "strong_phrases": [
                    r"\bblood\s+vessels?\b", r"\bcoronary\s+vessels?\b", r"\bcapillary\s+vessels?\b",
                    r"\bpulmonary\s+vessels?\b", r"\bvessel\s+walls?\b", r"\bruptured\s+vessels?\b",
                    r"\bconstricted\s+vessels?\b", r"\bdilated\s+vessels?\b", r"\bvascular\s+vessels?\b",
                    r"\bnarrow\s+vessels?\b",
                ],
                "signals": [
                    "blood", "artery", "arteries", "vein", "veins", "pulse", "surgeon", "medical",
                    "medicine", "bleed", "bleeding", "patient", "patients", "hospital", "clinic",
                    "clinical", "heart", "cardiac", "cardiology", "coronary", "vascular", "capillary",
                    "aorta", "oxygen", "circulation", "clot", "aneurysm", "tissue", "organ", "cell",
                    "cells", "doctor", "physician", "diagnosis", "hemorrhage", "biopsy", "pathology",
                    "spasm", "lesion", "benign", "antiviral", "aspirin", "mg", "fever", "strain",
                ],
            },
        ],
    },
    "sentence": {
        "pattern": r"\bsentences?\b",
        "senses": [
            {
                "id": "legal_sentence",
                "ka": "განაჩენი",
                "label": "verdict",
                "ka_stems": ["განაჩენ", "სასჯელ"],
                "strong_phrases": [
                    r"\bprison\s+sentence\b", r"\bdeath\s+sentence\b", r"\bpass(?:ed)?\s+sentence\b",
                    r"\bpronounce(?:d)?\s+(?:the\s+)?sentence\b", r"\bserve(?:d|ing)?\s+(?:a|his|her|the)\s+sentence\b",
                    r"\bheavy\s+sentence\b", r"\bharsh\s+sentence\b",
                ],
                "signals": [
                    "court", "courtroom", "judge", "magistrate", "prison", "cell", "trial",
                    "verdict", "guilty", "exile", "execution", "condemned", "bars",
                    "crime", "charge", "imprisonment", "warden", "bailiff",
                ],
            },
            {
                "id": "grammatical_sentence",
                "ka": "წინადადება",
                "label": "text",
                "ka_stems": ["წინადადებ"],
                "strong_phrases": [
                    r"\bfinish(?:ed)?\s+(?:his|her|the)\s+sentence\b", r"\bhalf-?finished\s+sentence\b",
                    r"\bfirst\s+sentence\b", r"\blast\s+sentence\b", r"\bwritten\s+sentence\b",
                ],
                "signals": [
                    "word", "words", "paragraph", "page", "book", "grammar", "clause",
                    "ink", "manuscript", "notebook", "phrase", "comma",
                ],
            },
        ],
    },
    "watch": {
        "pattern": r"\bwatch(?:es)?\b",
        "senses": [
            {
                "id": "pocket_watch",
                "ka": "ჯიბის საათი",
                "label": "timepiece",
                "ka_stems": ["საათ"],
                "strong_phrases": [
                    r"\bpocket\s+watch\b", r"\bbrass\s+watch\b", r"\bsilver\s+watch\b",
                    r"\bgold\s+watch\b", r"\bwatch\s+chain\b", r"\bwatch\s+case\b",
                    r"\bwatch\s+dial\b", r"\bwound\s+(?:the|his|her)\s+watch\b",
                    r"\bstopped\s+watch\b", r"\bticking\s+watch\b",
                ],
                "signals": [
                    "pocket", "chain", "tick", "ticking", "clock", "clockmaker",
                    "watchmaker", "spring", "dial", "brass", "silver", "gear",
                    "escapement", "bench", "timepiece", "pendulum", "minute", "hour",
                ],
            },
            {
                "id": "guard_watch",
                "ka": "გუშაგობა/სადარაჯო",
                "label": "vigil",
                "ka_stems": ["გუშაგ", "სადარაჯო", "მორიგეობ"],
                "strong_phrases": [
                    r"\bnight\s+watch\b", r"\bkeep\s+watch\b", r"\bkept\s+watch\b",
                    r"\bstand\s+watch\b", r"\bon\s+watch\b", r"\bcity\s+watch\b",
                ],
                "signals": [
                    "sentry", "guard", "guards", "patrol", "tower", "post", "shift",
                    "vigil", "bell", "fortress", "ramparts", "garrison",
                ],
            },
        ],
    },
    "passage": {
        "pattern": r"\bpassages?\b",
        "senses": [
            {
                "id": "corridor_passage",
                "ka": "დერეფანი/გასასვლელი",
                "label": "corridor",
                "ka_stems": ["დერეფან", "დერეფნ", "გასასვლელ"],
                "strong_phrases": [
                    r"\bnarrow\s+(?:stone\s+)?passage\b", r"\bstone\s+passage\b",
                    r"\bsecret\s+passage\b", r"\bdark\s+passage\b", r"\bunderground\s+passage\b",
                    r"\bvaulted\s+passage\b", r"\bdown\s+the\s+passage\b", r"\bthrough\s+the\s+passage\b",
                ],
                "signals": [
                    "narrow", "stone", "corridor", "hallway", "stairs", "underground",
                    "secret", "wall", "walls", "torch", "door", "cellar", "tunnel",
                    "arch", "footsteps", "damp", "escape", "prison", "cell",
                ],
            },
            {
                "id": "voyage_passage",
                "ka": "მგზავრობა/გადაცურვა",
                "label": "voyage",
                "ka_stems": ["მგზავრობ", "გადაცურვ", "გადასვლ"],
                "strong_phrases": [
                    r"\bsafe\s+passage\b", r"\bbooked\s+passage\b", r"\bpaid\s+(?:for\s+)?passage\b",
                    r"\bsea\s+passage\b", r"\bnorthwest\s+passage\b",
                ],
                "signals": [
                    "ticket", "fare", "captain", "voyage", "crossing", "harbor",
                    "board", "sail", "ship", "port", "border",
                ],
            },
            {
                "id": "text_passage",
                "ka": "ნაწყვეტი",
                "label": "excerpt",
                "ka_stems": ["ნაწყვეტ", "მონაკვეთ"],
                "strong_phrases": [
                    r"\bthis\s+passage\b", r"\bread\s+the\s+passage\b", r"\bfamous\s+passage\b",
                    r"\bpassage\s+from\b",
                ],
                "signals": [
                    "book", "text", "page", "quote", "chapter", "scripture", "poem",
                    "manuscript", "paragraph", "author", "volume",
                ],
            },
        ],
    },
    "court": {
        "pattern": r"\bcourts?\b|\bcourtrooms?\b|\bcourtyards?\b",
        "senses": [
            {
                "id": "courtroom_legal",
                "ka": "სასამართლო",
                "label": "law",
                "ka_stems": ["სასამართლო"],
                "strong_phrases": [
                    r"\bin\s+court\b", r"\bbefore\s+the\s+court\b", r"\bhigh\s+court\b",
                    r"\bcourt\s+of\s+law\b", r"\bcourt\s+clerk\b", r"\bcourt\s+order\b",
                ],
                "signals": [
                    "judge", "magistrate", "trial", "jury", "sentence", "charge",
                    "charges", "verdict", "witness", "lawyer", "bailiff", "prosecutor",
                    "defendant", "law", "justice", "prison", "cell", "testify", "guilty",
                ],
            },
            {
                "id": "royal_court",
                "ka": "სამეფო კარი",
                "label": "royal",
                "ka_stems": ["სამეფო კარ", "კარისკაც"],
                "strong_phrases": [
                    r"\broyal\s+court\b", r"\bking(?:'s)?\s+court\b", r"\bimperial\s+court\b",
                    r"\bpalace\s+court\b", r"\bducal\s+court\b", r"\bdiplomatic\s+court\b",
                    r"\bcourt\s+intrigue\b", r"\bcourt\s+etiquette\b", r"\bcourt\s+ceremony\b",
                    r"\bcourt\s+of\s+(?:versailles|vienna|the\s+king|the\s+queen|the\s+emperor|the\s+tsar)\b",
                    r"\bat\s+court\b",
                ],
                "signals": [
                    "king", "queen", "palace", "throne", "noble", "nobles", "nobility", "lord",
                    "duke", "duchess", "courtier", "courtiers", "crown", "royal", "monarch",
                    "prince", "princess", "chamberlain", "emperor", "empress", "ambassador",
                    "envoy", "diplomat", "diplomatic", "treaty", "chancellor", "sovereign",
                    "aristocracy", "baron", "count", "earl", "dynasty", "coronation", "realm",
                    "subject", "subjects", "estate", "estates", "imperial",
                ],
            },
            {
                "id": "courtyard",
                "ka": "ეზო",
                "label": "yard",
                "ka_stems": ["ეზო"],
                "strong_phrases": [
                    r"\binner\s+court\b", r"\bouter\s+court\b", r"\bpaved\s+court\b",
                    r"\bstone\s+court\b",
                ],
                "signals": [
                    "fountain", "garden", "archway", "paved", "square", "gates", "balcony",
                ],
            },
        ],
    },
    "charge": {
        "pattern": r"\bcharges?\b",
        "senses": [
            {
                "id": "legal_charge",
                "ka": "ბრალდება",
                "label": "accusation",
                "ka_stems": ["ბრალდებ"],
                "strong_phrases": [
                    r"\bon\s+(?:a\s+)?charge\s+of\b", r"\bthe\s+charges?\s+against\b",
                    r"\bface\s+charges?\b", r"\bread\s+the\s+charge\b", r"\bformal\s+charge\b",
                    r"\bgrave\s+charge\b", r"\banswer\s+the\s+charge\b",
                ],
                "signals": [
                    "court", "courtroom", "judge", "magistrate", "trial", "arrest",
                    "guilty", "prison", "cell", "crime", "treason", "heresy",
                    "indictment", "witness", "verdict", "sentence", "accused",
                ],
            },
            {
                "id": "military_charge",
                "ka": "შეტევა/იერიში",
                "label": "attack",
                "ka_stems": ["შეტევ", "იერიშ"],
                "strong_phrases": [
                    r"\bled\s+the\s+charge\b", r"\bcavalry\s+charge\b", r"\bbayonet\s+charge\b",
                    r"\bsounded\s+the\s+charge\b",
                ],
                "signals": [
                    "cavalry", "bayonet", "enemy", "battle", "trumpet", "horse",
                    "sword", "infantry", "soldiers", "regiment",
                ],
            },
            {
                "id": "electric_charge",
                "ka": "მუხტი",
                "label": "energy",
                "ka_stems": ["მუხტ"],
                "strong_phrases": [
                    r"\belectric\s+charge\b", r"\bpowder\s+charge\b", r"\bexplosive\s+charge\b",
                ],
                "signals": [
                    "electric", "battery", "volt", "powder", "dynamite", "blast",
                    "fuse", "spark", "positive", "negative",
                ],
            },
            {
                "id": "responsibility_charge",
                "ka": "პასუხისმგებლობა/ხელმძღვანელობა",
                "label": "responsibility",
                "ka_stems": ["პასუხისმგებ", "ხელმძღვანელ", "უფროს"],
                "strong_phrases": [
                    r"\bin\s+charge\s+of\b", r"\btake\s+charge\s+of\b",
                    r"\bput\s+in\s+charge\b", r"\bperson\s+in\s+charge\b", r"\bplaced\s+in\s+charge\b",
                ],
                "signals": [
                    "ward", "nurse", "manager", "leader", "institution", "department", "responsibility", "staff",
                ],
            },
        ],
    },
    "grave": {
        "pattern": r"\bgraves?\b|\bgravely\b",
        "senses": [
            {
                "id": "solemn_grave",
                "ka": "მძიმე/სერიოზული",
                "label": "solemn",
                "ka_stems": ["მძიმე", "სერიოზულ", "პირქუშ", "მკაცრ"],
                "strong_phrases": [
                    r"\bgrave\s+(?:voice|face|expression|matter|danger|error|concern|tone|silence|look|warning|charge|offense|offence|crime|risk|nod)\b",
                    r"\bgrew\s+grave\b", r"\blooked\s+grave\b", r"\bgravely\b",
                ],
                "signals": [
                    "voice", "face", "expression", "matter", "danger", "tone", "silence",
                    "warning", "charge", "court", "judge", "magistrate", "solemn", "serious",
                ],
            },
            {
                "id": "burial_grave",
                "ka": "საფლავი",
                "label": "tomb",
                "ka_stems": ["საფლავ"],
                "strong_phrases": [
                    r"\bdug\s+(?:a|the)\s+grave\b", r"\bfresh\s+grave\b", r"\bunmarked\s+grave\b",
                    r"\bby\s+the\s+grave\b", r"\bin\s+(?:his|her|the)\s+grave\b", r"\bopen\s+grave\b",
                ],
                "signals": [
                    "dig", "dug", "tomb", "cemetery", "graveyard", "headstone", "buried",
                    "coffin", "dead", "flowers", "earth", "dirt", "funeral",
                ],
            },
        ],
    },
    "arms": {
        "pattern": r"\barms\b",
        "senses": [
            {
                "id": "weapons_arms",
                "ka": "იარაღი",
                "label": "weapons",
                "ka_stems": ["იარაღ"],
                "strong_phrases": [
                    r"\bbear\s+arms\b", r"\bunder\s+arms\b", r"\blay\s+down\s+(?:their\s+)?arms\b",
                    r"\btake\s+up\s+arms\b", r"\bseized?\s+arms\b", r"\bsmuggl(?:e|ed|ing)\s+arms\b",
                    r"\bcache\s+of\s+arms\b", r"\bmen\s+at\s+arms\b", r"\bcall\s+to\s+arms\b",
                    r"\bfirearms\b", r"\bconceal(?:ed|ing)?\s+arms\b", r"\bhiding\s+arms\b",
                ],
                "signals": [
                    "weapon", "weapons", "sword", "rifle", "musket", "cannon", "pistol",
                    "guard", "guards", "soldier", "soldiers", "militia", "arsenal",
                    "war", "antiwar", "army", "ammunition", "treason", "rebellion",
                    "court", "smuggling", "smuggled",
                ],
            },
            {
                "id": "body_arms",
                "ka": "მკლავები/ხელები",
                "label": "limbs",
                "ka_stems": ["მკლავ", "ხელებ"],
                "strong_phrases": [
                    r"\bin\s+(?:his|her|my|their)\s+arms\b", r"\bfolded\s+(?:his|her)\s+arms\b",
                    r"\bcrossed\s+(?:his|her)\s+arms\b", r"\bopen\s+arms\b",
                    r"\bwrapped\s+(?:his|her)\s+arms\b",
                ],
                "signals": [
                    "folded", "crossed", "embraced", "embrace", "shoulders", "elbows",
                    "sleeves", "hug", "cradled", "lifted", "held",
                ],
            },
        ],
    },
    "spirit": {
        "pattern": r"\bspirits?\b",
        "senses": [
            {
                "id": "soul_spirit",
                "ka": "სული",
                "label": "soul",
                "ka_stems": ["სულ"],
                "strong_phrases": [
                    r"\bhuman\s+spirit\b", r"\bholy\s+spirit\b", r"\bunbroken\s+spirit\b",
                    r"\bin\s+spirit\b", r"\bkindred\s+spirit\b",
                ],
                "signals": [
                    "soul", "ghost", "eternal", "holy", "inner", "spiritual", "courage",
                    "heart", "ancestor", "prayer", "haunt", "faith", "brotherhood",
                ],
            },
            {
                "id": "liquor_spirit",
                "ka": "ალკოჰოლი/სასმელი",
                "label": "liquor",
                "ka_stems": ["ალკოჰოლ", "სპირტ", "სასმელ"],
                "strong_phrases": [
                    r"\bstrong\s+spirits\b", r"\bdistilled\s+spirits\b", r"\bbottle\s+of\s+spirits\b",
                ],
                "signals": [
                    "bottle", "drink", "poured", "glass", "rum", "brandy", "whisky",
                    "tavern", "cask", "barrel", "distilled",
                ],
            },
            {
                "id": "mood_spirit",
                "ka": "განწყობა",
                "label": "mood",
                "ka_stems": ["განწყობ", "ხასიათ"],
                "strong_phrases": [
                    r"\bhigh\s+spirits\b", r"\blow\s+spirits\b", r"\bgood\s+spirits\b",
                    r"\blifted\s+(?:his|her|their)\s+spirits\b",
                ],
                "signals": ["cheer", "morale", "lively", "mood", "cheerful"],
            },
        ],
    },
    "figure": {
        "pattern": r"\bfigures?\b",
        "senses": [
            {
                "id": "person_figure",
                "ka": "ფიგურა/სილუეტი",
                "label": "silhouette",
                "ka_stems": ["ფიგურ", "სილუეტ", "პიროვნებ"],
                "strong_phrases": [
                    r"\bdark\s+figure\b", r"\btall\s+figure\b", r"\bhooded\s+figure\b",
                    r"\bcloaked\s+figure\b", r"\bshadowy\s+figure\b", r"\bpublic\s+figure\b",
                    r"\bcentral\s+figure\b", r"\bkey\s+figure\b", r"\bleading\s+figure\b",
                    r"\bhistorical\s+figure\b", r"\bliterary\s+figure\b", r"\bheroic\s+figure\b",
                    r"\btragic\s+figure\b", r"\bhuman\s+figure\b", r"\btwo\s+figures\b",
                ],
                "signals": [
                    "shadow", "hooded", "cloaked", "doorway", "fog", "mist", "stood",
                    "emerged", "slender", "silhouette", "cloak", "lantern",
                    "sculpture", "statue", "story", "novel", "character", "hero", "protagonist", "portrayed",
                ],
            },
            {
                "id": "number_figure",
                "ka": "რიცხვი",
                "label": "number",
                "ka_stems": ["რიცხვ", "მაჩვენებელ", "ციფრ"],
                "strong_phrases": [
                    r"\bexact\s+figures?\b", r"\bsales\s+figures?\b", r"\btotal\s+figures?\b",
                    r"\brevenue\s+figures?\b", r"\bquarterly\s+figures?\b", r"\bfinancial\s+figures?\b",
                    r"\bannual\s+figures?\b", r"\boutput\s+figures?\b",
                ],
                "signals": [
                    "sum", "total", "ledger", "percent", "percentage", "profit", "cost", "million",
                    "billion", "thousand", "calculate", "account", "statistics", "data", "budget",
                    "revenue", "margin", "equity", "shares", "capital", "valuation", "quarterly",
                    "earnings", "fiscal", "finance", "financial", "growth", "investor", "market",
                ],
            },
        ],
    },
    "party": {
        "pattern": r"\bpart(?:y|ies)\b",
        "senses": [
            {
                "id": "group_party",
                "ka": "რაზმი/ჯგუფი",
                "label": "detachment",
                "ka_stems": ["რაზმ", "ჯგუფ"],
                "strong_phrases": [
                    r"\bsearch\s+party\b", r"\bhunting\s+party\b", r"\blanding\s+party\b",
                    r"\brescue\s+party\b", r"\barmed\s+party\b", r"\bled\s+the\s+party\b",
                ],
                "signals": [
                    "search", "expedition", "scout", "trail", "patrol", "travelers",
                    "armed", "guards", "camp", "lanterns",
                ],
            },
            {
                "id": "celebration_party",
                "ka": "წვეულება",
                "label": "celebration",
                "ka_stems": ["წვეულებ"],
                "strong_phrases": [
                    r"\bdinner\s+party\b", r"\bbirthday\s+party\b", r"\bgarden\s+party\b",
                ],
                "signals": [
                    "guests", "music", "dance", "wine", "champagne", "banquet",
                    "invited", "host", "celebration", "festive",
                ],
            },
            {
                "id": "political_party",
                "ka": "პარტია",
                "label": "political",
                "ka_stems": ["პარტი"],
                "strong_phrases": [
                    r"\bpolitical\s+party\b", r"\bparty\s+leader\b", r"\bopposition\s+party\b",
                ],
                "signals": [
                    "election", "vote", "parliament", "political", "senator",
                    "manifesto", "coalition", "opposition", "committee",
                ],
            },
        ],
    },
    "cell": {
        "pattern": r"\bcells?\b",
        "senses": [
            {
                "id": "prison_cell",
                "ka": "საკანი",
                "label": "prison",
                "ka_stems": ["საკან", "საკნ"],
                "strong_phrases": [
                    r"\bprison\s+cell\b", r"\bstone\s+cell\b", r"\bdamp\s+cell\b",
                    r"\bcell\s+door\b", r"\bcell\s+bars?\b", r"\bholding\s+cell\b",
                    r"\bin\s+(?:his|her|the)\s+cell\b",
                ],
                "signals": [
                    "prison", "iron", "bar", "bars", "lock", "key", "jailer", "warden",
                    "stone", "damp", "prisoner", "chain", "sentence", "court", "dungeon",
                    "guard", "guards", "corridor", "bench", "magistrate", "charge",
                ],
            },
            {
                "id": "bio_cell",
                "ka": "უჯრედი",
                "label": "biology",
                "ka_stems": ["უჯრედ"],
                "strong_phrases": [
                    r"\bblood\s+cells?\b", r"\bliving\s+cells?\b", r"\bcell\s+membrane\b",
                    r"\bstem\s+cells?\b", r"\bcancer\s+cells?\b", r"\btumor\s+cells?\b",
                    r"\bimmune\s+cells?\b", r"\bwhite\s+blood\s+cells?\b", r"\bred\s+blood\s+cells?\b",
                    r"\b[tb]-cells?\b", r"\bcell\s+(?:wall|division|culture|cultures|count|line|lines|death|growth|nucleus)\b",
                ],
                "signals": [
                    "microscope", "tissue", "blood", "biology", "biological", "organism", "nucleus",
                    "membrane", "dna", "rna", "genome", "protein", "lab", "laboratory", "divide",
                    "patient", "patients", "clinic", "clinical", "hospital", "doctor", "physician",
                    "surgeon", "medical", "medicine", "virus", "viral", "bacteria", "bacterial",
                    "pathogen", "immune", "tumor", "cancer", "biopsy", "pathology", "vaccine",
                    "culture", "cultures", "strain", "strains", "organ", "specimen", "vessel", "vessels",
                ],
            },
        ],
    },
    "plant": {
        "pattern": r"\bplants?\b",
        "senses": [
            {
                "id": "factory_plant",
                "ka": "ქარხანა",
                "label": "factory",
                "ka_stems": ["ქარხან", "ქარხნ"],
                "strong_phrases": [
                    r"\bpower\s+plants?\b", r"\bsteel\s+plants?\b", r"\bindustrial\s+plants?\b",
                    r"\bmanufacturing\s+plants?\b", r"\bnuclear\s+plants?\b", r"\bassembly\s+plants?\b",
                    r"\bchemical\s+plants?\b", r"\bchip\s+plants?\b", r"\bsemiconductor\s+plants?\b",
                ],
                "signals": [
                    "factory", "steel", "power", "industrial", "worker", "workers",
                    "machinery", "chimney", "coal", "assembly", "production", "turbine",
                    "manufacturing", "semiconductor", "fabrication", "chip", "facility",
                    "capacity", "output", "supply", "capital", "revenue", "margin",
                    "equity", "shares", "quarterly", "operating", "finance", "financial",
                ],
            },
            {
                "id": "botanical_plant",
                "ka": "მცენარე",
                "label": "botany",
                "ka_stems": ["მცენარ"],
                "strong_phrases": [r"\bpotted\s+plant\b", r"\bmedicinal\s+plant\b"],
                "signals": [
                    "leaf", "leaves", "root", "roots", "soil", "pot", "flower",
                    "green", "garden", "seed", "stem", "herb", "greenhouse", "sunlight",
                ],
            },
        ],
    },
    "suit": {
        "pattern": r"\bsuits?\b",
        "senses": [
            {
                "id": "lawsuit",
                "ka": "სარჩელი",
                "label": "legal",
                "ka_stems": ["სარჩელ"],
                "strong_phrases": [
                    r"\bfile(?:d)?\s+suit\b", r"\bbring\s+suit\b", r"\bcivil\s+suit\b",
                    r"\blegal\s+suit\b",
                ],
                "signals": [
                    "court", "judge", "lawyer", "plaintiff", "damages", "claim", "civil", "law",
                ],
            },
            {
                "id": "garment_suit",
                "ka": "კოსტიუმი",
                "label": "clothing",
                "ka_stems": ["კოსტიუმ"],
                "strong_phrases": [
                    r"\bwool\s+suit\b", r"\bdark\s+suit\b", r"\bgrey\s+suit\b",
                    r"\bgray\s+suit\b", r"\bblack\s+suit\b", r"\bwearing\s+a\s+suit\b",
                ],
                "signals": [
                    "wool", "tailor", "jacket", "tie", "coat", "wore", "wearing",
                    "button", "sleeve", "linen", "pocket", "lapel",
                ],
            },
        ],
    },
    "capital": {
        "pattern": r"\bcapitals?\b",
        "senses": [
            {
                "id": "financial_capital",
                "ka": "კაპიტალი",
                "label": "finance",
                "ka_stems": ["კაპიტალ"],
                "strong_phrases": [
                    r"\bventure\s+capital\b", r"\bworking\s+capital\b", r"\braise\s+capital\b",
                    r"\bcapital\s+(?:markets?|expenditure|allocation|investment|gains?|flows?|reserves?)\b",
                    r"\bseed\s+capital\b", r"\bhuman\s+capital\b",
                ],
                "signals": [
                    "investment", "investor", "investors", "venture", "market", "bank", "profit",
                    "asset", "assets", "fund", "funds", "economy", "labor", "return", "debt", "equity",
                    "wealth", "interest", "business", "monopoly", "startup", "valuation", "margin",
                    "margins", "shares", "shareholder", "revenue", "quarterly", "earnings", "fiscal",
                    "dividend", "portfolio", "stock", "stocks", "funding", "liquidity", "tech",
                    "software", "figure", "figures", "finance", "financial", "plant",
                ],
            },
            {
                "id": "capital_letters",
                "ka": "მთავრული ასოები",
                "label": "letters",
                "ka_stems": ["მთავრულ", "ასო"],
                "strong_phrases": [
                    r"\b(?:in|firm|bold|all|tall|neat|carved|engraved|printed)\s+capitals\b",
                    r"\bcapital\s+letters?\b", r"\bprinted\s+in\s+capitals\b",
                ],
                "signals": [
                    "engraved", "plaque", "letters", "carved", "inscription", "bold",
                    "firm", "brass", "nameplate", "printed", "spelled", "sign",
                ],
            },
            {
                "id": "capital_city",
                "ka": "დედაქალაქი",
                "label": "city",
                "ka_stems": ["დედაქალაქ"],
                "strong_phrases": [
                    r"\bthe\s+capital\b", r"\bcapital\s+city\b", r"\broad\s+to\s+the\s+capital\b",
                ],
                "signals": [
                    "city", "king", "palace", "empire", "parliament", "province",
                    "nation", "republic", "embassy", "gates", "borders",
                ],
            },
        ],
    },
    "bar": {
        "pattern": r"\bbars?\b",
        "senses": [
            {
                "id": "iron_bar",
                "ka": "გისოსი",
                "label": "prison_grate",
                "ka_stems": ["გისოს"],
                "strong_phrases": [
                    r"\biron\s+bars?\b", r"\bbehind\s+bars\b", r"\bcell\s+bars?\b",
                    r"\bwindow\s+bars?\b", r"\bprison\s+bars?\b", r"\bsteel\s+bars?\b",
                    r"\bthrough\s+the\s+bars?\b", r"\bgrated\s+bars?\b",
                ],
                "signals": [
                    "iron", "cell", "prison", "window", "grated", "rust", "cold",
                    "grip", "steel", "bolted", "lock", "dungeon", "cage", "warden",
                    "prisoner", "court", "sentence",
                ],
            },
            {
                "id": "tavern_bar",
                "ka": "ბარი/დახლი",
                "label": "tavern",
                "ka_stems": ["ბარ", "დახლ"],
                "strong_phrases": [
                    r"\bat\s+the\s+bar\b", r"\bbehind\s+the\s+bar\b", r"\bbar\s+stool\b",
                ],
                "signals": [
                    "drink", "bartender", "stool", "whisky", "beer", "ale", "tavern",
                    "pub", "glass", "liquor", "counter", "patrons",
                ],
            },
            {
                "id": "legal_bar",
                "ka": "ადვოკატურა/ბარიერი",
                "label": "legal_barrier",
                "ka_stems": ["ადვოკატურ", "ბარიერ"],
                "strong_phrases": [
                    r"\bcalled\s+to\s+the\s+bar\b", r"\bbar\s+of\s+the\s+court\b",
                    r"\bsand\s*bar\b",
                ],
                "signals": ["counsel", "lawyer", "advocate", "sandbar"],
            },
        ],
    },
    "seal": {
        "pattern": r"\bseals?\b",
        "senses": [
            {
                "id": "wax_seal",
                "ka": "ბეჭედი",
                "label": "wax_stamp",
                "ka_stems": ["ბეჭედ", "ბეჭდ"],
                "strong_phrases": [
                    r"\bwax\s+seal\b", r"\bred\s+seal\b", r"\bbroke\s+the\s+seal\b",
                    r"\bbroken\s+seal\b", r"\bofficial\s+seal\b", r"\bsignet\s+seal\b",
                    r"\bseal\s+of\s+the\b", r"\bunder\s+seal\b",
                ],
                "signals": [
                    "wax", "stamp", "ring", "signet", "letter", "envelope", "document",
                    "parchment", "ribbon", "decree", "crest", "order", "emblem",
                    "brass", "crimson", "stamped", "ink", "scroll",
                ],
            },
            {
                "id": "animal_seal",
                "ka": "სელაპი",
                "label": "animal",
                "ka_stems": ["სელაპ"],
                "strong_phrases": [r"\bharbor\s+seal\b", r"\bgrey\s+seal\b", r"\bseal\s+pup\b"],
                "signals": [
                    "ice", "arctic", "ocean", "flipper", "bark", "fur", "swim", "fish", "beach",
                ],
            },
        ],
    },
    "current": {
        "pattern": r"\bcurrents?\b",
        "senses": [
            {
                "id": "water_current",
                "ka": "დინება",
                "label": "river_flow",
                "ka_stems": ["დინებ"],
                "strong_phrases": [
                    r"\briver\s+current\b", r"\bstrong\s+current\b", r"\bswift\s+current\b",
                    r"\bdark\s+current\b", r"\bagainst\s+the\s+current\b", r"\bwith\s+the\s+current\b",
                ],
                "signals": [
                    "river", "water", "tide", "stream", "barge", "boat", "vessel",
                    "bank", "pull", "swept", "drift", "downstream", "upstream",
                    "swift", "oar", "channel", "shore", "bridge",
                ],
            },
            {
                "id": "electric_current",
                "ka": "დენი",
                "label": "electric",
                "ka_stems": ["დენ"],
                "strong_phrases": [r"\belectric\s+current\b", r"\bdirect\s+current\b"],
                "signals": ["wire", "volt", "spark", "electric", "circuit", "battery", "copper"],
            },
            {
                "id": "present_current",
                "ka": "მიმდინარე",
                "label": "present",
                "ka_stems": ["მიმდინარ"],
                "strong_phrases": [
                    r"\bcurrent\s+(?:year|month|state|affairs|policy|situation|crisis|edition|market)\b",
                ],
                "signals": [
                    "policy", "situation", "crisis", "edition", "government", "trend", "market",
                ],
            },
        ],
    },
    "draft": {
        "pattern": r"\bdrafts?\b|\bdraughts?\b",
        "senses": [
            {
                "id": "air_draft",
                "ka": "ორპირი",
                "label": "air_current",
                "ka_stems": ["ორპირ", "ქარ"],
                "strong_phrases": [
                    r"\bcold\s+draft\b", r"\bcold\s+draught\b", r"\bchilly\s+draft\b",
                    r"\bfrom\s+the\s+draft\b", r"\bin\s+the\s+draft\b",
                ],
                "signals": [
                    "cold", "wind", "door", "window", "chill", "chimney", "candle",
                    "flicker", "corridor", "cellar", "shiver", "stone", "blew",
                ],
            },
            {
                "id": "manuscript_draft",
                "ka": "მონახაზი",
                "label": "manuscript",
                "ka_stems": ["მონახაზ", "შავი პირ"],
                "strong_phrases": [
                    r"\bfirst\s+draft\b", r"\brough\s+draft\b", r"\bfinal\s+draft\b",
                ],
                "signals": [
                    "manuscript", "letter", "essay", "paper", "wrote", "revise",
                    "revision", "ink", "treaty", "speech", "text", "chapter",
                ],
            },
        ],
    },
    "mine": {
        "pattern": r"\bmines?\b",
        "senses": [
            {
                "id": "excavation_mine",
                "ka": "მაღარო",
                "label": "shaft",
                "ka_stems": ["მაღარო"],
                "strong_phrases": [
                    r"\bcoal\s+mine\b", r"\bgold\s+mine\b", r"\bsalt\s+mine\b",
                    r"\bmine\s+shaft\b", r"\bsilver\s+mine\b",
                ],
                "signals": [
                    "coal", "gold", "silver", "shaft", "tunnel", "miner", "ore",
                    "underground", "pickaxe", "pit", "quarry", "seam", "cart",
                ],
            },
            {
                "id": "explosive_mine",
                "ka": "ნაღმი",
                "label": "explosive",
                "ka_stems": ["ნაღმ"],
                "strong_phrases": [
                    r"\bland\s*mine\b", r"\bsea\s+mine\b", r"\bmine\s*field\b",
                ],
                "signals": [
                    "explode", "blast", "naval", "trench", "soldier", "bomb",
                    "shell", "trigger", "detonated", "war",
                ],
            },
        ],
    },
    "chest": {
        "pattern": r"\bchests?\b",
        "senses": [
            {
                "id": "box_chest",
                "ka": "სკივრი",
                "label": "trunk",
                "ka_stems": ["სკივრ", "ზანდუკ"],
                "strong_phrases": [
                    r"\biron-?bound\s+chest\b", r"\bwooden\s+chest\b", r"\boak\s+chest\b",
                    r"\btreasure\s+chest\b", r"\bheavy\s+chest\b", r"\blocked\s+chest\b",
                    r"\bopened\s+the\s+chest\b", r"\bsea\s+chest\b", r"\bchest\s+lid\b",
                ],
                "signals": [
                    "ironbound", "iron-bound", "wooden", "oak", "lock", "key", "lid",
                    "treasure", "coins", "documents", "brass", "cellar", "attic",
                    "trunk", "clasp", "hinges", "cedar",
                ],
            },
            {
                "id": "body_chest",
                "ka": "მკერდი",
                "label": "thorax",
                "ka_stems": ["მკერდ", "გულმკერდ"],
                "strong_phrases": [
                    r"\bhis\s+chest\b", r"\bher\s+chest\b", r"\bmy\s+chest\b",
                    r"\bin\s+(?:his|her|my)\s+chest\b", r"\bagainst\s+(?:his|her|my)\s+chest\b",
                ],
                "signals": [
                    "breath", "heart", "lungs", "ribs", "shirt", "coat", "pounding",
                    "heaved", "pain", "broad", "bare", "throat", "breathing",
                ],
            },
        ],
    },
    "scale": {
        "pattern": r"\bscales?\b",
        "senses": [
            {
                "id": "balance_scale",
                "ka": "სასწორი",
                "label": "balance",
                "ka_stems": ["სასწორ"],
                "strong_phrases": [
                    r"\bweighing\s+scales?\b", r"\bbrass\s+scales?\b", r"\btip\s+the\s+scales?\b",
                    r"\bscales?\s+of\s+justice\b", r"\bbalance\s+beam\b",
                ],
                "signals": [
                    "weigh", "weight", "counterweight", "gold", "coin", "gram",
                    "pan", "justice", "brass",
                ],
            },
            {
                "id": "magnitude_scale",
                "ka": "მასშტაბი",
                "label": "magnitude",
                "ka_stems": ["მასშტაბ"],
                "strong_phrases": [
                    r"\blarge\s+scale\b", r"\bgrand\s+scale\b", r"\bsmall\s+scale\b",
                    r"\bfull\s+scale\b", r"\bon\s+a\s+scale\b",
                    r"\b(?:commercial|industrial|global|economic|enterprise)\s+scales?\b",
                    r"\b(?:at|to|reach(?:ing)?)\s+scale\b",
                    r"\bscale\s+(?:up|out|of\s+production|of\s+operations)\b",
                ],
                "signals": [
                    "map", "size", "proportion", "massive", "industrial", "global", "commercial",
                    "economy", "ratio", "level", "empire", "revenue", "margin", "capital",
                    "shares", "equity", "growth", "company", "startup", "production", "plant",
                    "enterprise", "quarterly", "market",
                ],
            },
        ],
    },
    "bow": {
        "pattern": r"\bbows?\b",
        "senses": [
            {
                "id": "ship_bow",
                "ka": "ხომალდის ცხვირი",
                "label": "prow",
                "ka_stems": ["ცხვირ", "ქიმ"],
                "strong_phrases": [
                    r"\bat\s+the\s+bow\b", r"\bover\s+the\s+bow\b", r"\bship(?:'s)?\s+bow\b",
                    r"\bbarge(?:'s)?\s+bow\b", r"\bboat(?:'s)?\s+bow\b", r"\bbow\s+lantern\b",
                    r"\bfrom\s+bow\s+to\s+stern\b", r"\bthe\s+bow\s+of\s+the\b",
                ],
                "signals": [
                    "ship", "barge", "boat", "vessel", "prow", "stern", "deck",
                    "water", "wave", "waves", "lantern", "hull", "river", "sea",
                    "oar", "oars", "rope", "harbor", "harbour", "dock", "sail",
                ],
            },
            {
                "id": "archery_bow",
                "ka": "მშვილდი",
                "label": "weapon",
                "ka_stems": ["მშვილდ"],
                "strong_phrases": [
                    r"\bbow\s+and\s+arrow\b", r"\bdrew\s+(?:his|her|the)\s+bow\b",
                    r"\blong\s*bow\b", r"\bcross\s*bow\b",
                ],
                "signals": [
                    "arrow", "arrows", "quiver", "string", "archer", "hunter", "shoot", "yew", "target",
                ],
            },
            {
                "id": "courtesy_bow",
                "ka": "თავის დაკვრა",
                "label": "gesture",
                "ka_stems": ["თავი დაუკრ", "თავის დაკვრ"],
                "strong_phrases": [
                    r"\blow\s+bow\b", r"\bslight\s+bow\b", r"\bdeep\s+bow\b",
                    r"\bmade\s+a\s+bow\b", r"\btook\s+a\s+bow\b",
                ],
                "signals": [
                    "waist", "polite", "respectfully", "greeted", "audience", "stage", "humbly",
                ],
            },
        ],
    },
    "light": {
        "pattern": r"\blights?\b",
        "senses": [
            {
                "id": "illumination_light",
                "ka": "სინათლე/შუქი",
                "label": "illumination",
                "ka_stems": ["სინათლ", "შუქ"],
                "strong_phrases": [
                    r"\blantern\s+light\b", r"\bcandle\s*light\b", r"\bmoon\s*light\b",
                    r"\bpale\s+light\b", r"\bdim\s+light\b", r"\bbeam\s+of\s+light\b",
                    r"\bin\s+the\s+light\b",
                ],
                "signals": [
                    "lamp", "lantern", "candle", "sun", "moon", "beam", "glow",
                    "shadow", "dark", "darkness", "dawn", "window", "match", "flame", "torch",
                ],
            },
            {
                "id": "low_weight_light",
                "ka": "მსუბუქი",
                "label": "weight",
                "ka_stems": ["მსუბუქ"],
                "strong_phrases": [
                    r"\blight\s+(?:step|touch|breeze|pack|load|coat|meal|rain|weight|as\s+a\s+feather)\b",
                ],
                "signals": [
                    "weight", "heavy", "feather", "breeze", "step", "pack", "luggage", "carry", "load",
                ],
            },
        ],
    },
    "cold": {
        "pattern": r"\bcold\b",
        "senses": [
            {
                "id": "temperature_cold",
                "ka": "სიცივე/ცივი",
                "label": "temperature",
                "ka_stems": ["სიცივ", "ცივ"],
                "strong_phrases": [
                    r"\bcold\s+(?:water|stone|iron|wind|air|night|rain|winter|steel|bars?|mist)\b",
                    r"\bin\s+the\s+cold\b",
                ],
                "signals": [
                    "winter", "frost", "ice", "snow", "wind", "shiver", "chill",
                    "stone", "water", "rain", "freeze", "night", "damp", "iron", "coat",
                ],
            },
            {
                "id": "illness_cold",
                "ka": "გაციება",
                "label": "illness",
                "ka_stems": ["გაციებ"],
                "strong_phrases": [
                    r"\bcatch\s+a\s+cold\b", r"\bcaught\s+a\s+cold\b", r"\bbad\s+cold\b",
                    r"\bcommon\s+cold\b", r"\bhead\s+cold\b", r"\bchest\s+cold\b",
                    r"\bsevere\s+cold\b", r"\bhad\s+a\s+cold\b", r"\bwith\s+a\s+cold\b",
                    r"\b(?:fighting|battling)\s+(?:a\s+)?(?:stubborn\s+|bad\s+|lingering\s+)?(?:winter\s+|summer\s+)?cold\b",
                    r"\bstubborn\s+(?:winter\s+|summer\s+)?cold\b", r"\bwinter\s+cold\b",
                ],
                "signals": [
                    "cough", "sneeze", "fever", "doctor", "physician", "nurse", "nose", "throat",
                    "medicine", "medical", "bed", "patient", "patients", "clinic", "clinical",
                    "hospital", "symptom", "symptoms", "virus", "viral", "infection",
                    "respiratory", "treatment", "ward", "strain", "discharge", "trial",
                    "stubborn", "fighting", "antiviral", "aspirin", "cardiology", "coronary",
                    "lesion", "benign", "mg",
                ],
            },
        ],
    },
    "fair": {
        "pattern": r"\bfairs?\b",
        "senses": [
            {
                "id": "just_fair",
                "ka": "სამართლიანი",
                "label": "just",
                "ka_stems": ["სამართლიან"],
                "strong_phrases": [
                    r"\bfair\s+(?:trial|hearing|deal|price|share|decision|judgment|judgement|treatment)\b",
                ],
                "signals": [
                    "trial", "judge", "magistrate", "court", "law", "justice",
                    "decision", "honest", "equal", "verdict",
                ],
            },
            {
                "id": "market_fair",
                "ka": "ბაზრობა",
                "label": "market",
                "ka_stems": ["ბაზრობ"],
                "strong_phrases": [
                    r"\bautumn\s+fair\b", r"\btown\s+fair\b", r"\bmarket\s+fair\b", r"\bcountry\s+fair\b",
                ],
                "signals": [
                    "market", "tent", "stall", "merchant", "music", "crowd", "wares", "carnival",
                ],
            },
        ],
    },
    "match": {
        "pattern": r"\bmatch(?:es)?\b",
        "senses": [
            {
                "id": "fire_match",
                "ka": "ასანთი",
                "label": "fire_stick",
                "ka_stems": ["ასანთ"],
                "strong_phrases": [
                    r"\bsulfur\s+match\b", r"\bsulphur\s+match\b", r"\bstruck\s+a\s+match\b",
                    r"\bstrike\s+a\s+match\b", r"\blit\s+a\s+match\b", r"\bwooden\s+match\b",
                    r"\bmatch\s*box\b", r"\bflare\s+of\s+the\s+match\b", r"\bmatch\s+flared\b",
                ],
                "signals": [
                    "sulfur", "sulphur", "struck", "strike", "flame", "candle", "lamp",
                    "lantern", "tobacco", "pipe", "spark", "lit", "flicker", "smoke",
                    "dark", "darkness", "passage", "tunnel",
                ],
            },
            {
                "id": "contest_match",
                "ka": "შეჯიბრი/მატჩი",
                "label": "contest",
                "ka_stems": ["შეჯიბრ", "მატჩ"],
                "strong_phrases": [
                    r"\bboxing\s+match\b", r"\bchess\s+match\b", r"\bfootball\s+match\b",
                    r"\bwon\s+the\s+match\b",
                ],
                "signals": [
                    "boxing", "chess", "football", "tennis", "tournament", "winner",
                    "score", "opponent", "team", "ring",
                ],
            },
        ],
    },
    "letter": {
        "pattern": r"\bletters?\b",
        "senses": [
            {
                "id": "epistle_letter",
                "ka": "წერილი",
                "label": "epistle",
                "ka_stems": ["წერილ"],
                "strong_phrases": [
                    r"\bsealed\s+letter\b", r"\bwrote\s+a\s+letter\b", r"\bsent\s+a\s+letter\b",
                    r"\bfolded\s+letter\b", r"\bletter\s+from\b", r"\bletter\s+to\b",
                ],
                "signals": [
                    "seal", "wax", "envelope", "wrote", "written", "send", "sent",
                    "post", "courier", "fold", "folded", "ink", "paper", "signed", "deliver",
                ],
            },
            {
                "id": "alphabet_letter",
                "ka": "ასო",
                "label": "character",
                "ka_stems": ["ასო"],
                "strong_phrases": [
                    r"\bcapital\s+letters?\b", r"\bengraved\s+letters?\b", r"\bcarved\s+letters?\b",
                    r"\bbrass\s+letters?\b", r"\bin\s+bold\s+letters?\b",
                ],
                "signals": [
                    "alphabet", "engraved", "carved", "plaque", "spelled", "initial",
                    "inscription", "font", "chiseled",
                ],
            },
        ],
    },
    "state": {
        "pattern": r"\bstates?\b",
        "senses": [
            {
                "id": "polity_state",
                "ka": "სახელმწიფო",
                "label": "polity",
                "ka_stems": ["სახელმწიფო"],
                "strong_phrases": [
                    r"\benemy\s+of\s+the\s+state\b", r"\baffairs\s+of\s+state\b",
                    r"\bstate\s+prison\b", r"\bhead\s+of\s+state\b", r"\bsecurity\s+of\s+the\s+state\b",
                ],
                "signals": [
                    "law", "government", "crown", "republic", "empire", "minister",
                    "treason", "council", "border", "citizen", "tax", "authority", "magistrate",
                ],
            },
            {
                "id": "condition_state",
                "ka": "მდგომარეობა",
                "label": "condition",
                "ka_stems": ["მდგომარეობ"],
                "strong_phrases": [
                    r"\bstate\s+of\s+(?:mind|shock|panic|repair|decay|grace|health|affairs)\b",
                    r"\bin\s+a\s+state\s+of\b",
                ],
                "signals": [
                    "mind", "health", "shock", "panic", "repair", "decay", "emotional", "nervous",
                ],
            },
        ],
    },
    "lead": {
        "pattern": r"\blead\b",
        "senses": [
            {
                "id": "metal_lead",
                "ka": "ტყვია",
                "label": "metal",
                "ka_stems": ["ტყვი"],
                "strong_phrases": [
                    r"\bheavy\s+as\s+lead\b", r"\bmolten\s+lead\b", r"\blead\s+pipe\b",
                    r"\blead\s+weight\b", r"\blead\s+seal\b", r"\blead\s+shot\b",
                ],
                "signals": [
                    "heavy", "metal", "bullet", "shot", "pipe", "melt", "solder",
                    "weight", "sink", "molten", "alloy", "pewter", "tin", "iron", "brass",
                ],
            },
            {
                "id": "guide_lead",
                "ka": "წაყვანა/ხელმძღვანელობა",
                "label": "guide",
                "ka_stems": ["წაყვან", "წაუძღვ", "მიჰყავ", "ხელმძღვანელ"],
                "strong_phrases": [
                    r"\btake\s+the\s+lead\b", r"\bin\s+the\s+lead\b", r"\blead\s+the\s+way\b",
                    r"\blead\s+(?:him|her|us|them)\b",
                ],
                "signals": [
                    "path", "way", "corridor", "road", "follow", "guide", "leader",
                    "trail", "clue", "troops", "escape",
                ],
            },
        ],
    },
    "case": {
        "pattern": r"\bcases?\b",
        "senses": [
            {
                "id": "legal_case",
                "ka": "საქმე",
                "label": "legal",
                "ka_stems": ["საქმ"],
                "strong_phrases": [
                    r"\bthe\s+case\s+against\b", r"\bcourt\s+case\b", r"\blegal\s+case\b",
                ],
                "signals": [
                    "court", "judge", "magistrate", "trial", "lawyer", "witness",
                    "evidence", "charge", "verdict", "prosecutor",
                ],
            },
            {
                "id": "enclosure_case",
                "ka": "ბუდე/ფუტლარი",
                "label": "casing",
                "ka_stems": ["ბუდ", "ფუტლარ", "კორპუს"],
                "strong_phrases": [
                    r"\b(?:watch|brass|silver|clock|wooden|glass|grandfather\s+clock)\s+cases?\b",
                    r"\bhollowed\s+(?:[a-z]+\s+){0,2}cases?\b",
                ],
                "signals": [
                    "watch", "clock", "grandfather", "hollowed", "brass", "silver",
                    "lid", "hinged", "engraved", "pocket", "spring", "dial", "clockmaker",
                    "wooden", "oak", "walnut", "mahogany",
                ],
            },
        ],
    },
    "culture": {
        "pattern": r"\bcultures?\b",
        "senses": [
            {
                "id": "bio_culture",
                "ka": "კულტურა",
                "label": "microbiology",
                "ka_stems": ["კულტურ"],
                "strong_phrases": [
                    r"\bbacterial\s+cultures?\b", r"\bcell\s+cultures?\b", r"\btissue\s+cultures?\b",
                    r"\bblood\s+cultures?\b", r"\blab(?:oratory)?\s+cultures?\b", r"\bthroat\s+cultures?\b",
                    r"\bpetri\s+dish\b", r"\bincubat(?:ed|ing)\s+(?:the\s+)?cultures?\b",
                ],
                "signals": [
                    "bacteria", "bacterial", "microscope", "petri", "agar", "lab", "laboratory",
                    "specimen", "sample", "strain", "strains", "pathogen", "cell", "cells",
                    "incubate", "colony", "clinical", "hospital", "antibiotic", "swab", "assay",
                    "patient", "medical", "medicine", "virus", "biology", "biological",
                ],
            },
            {
                "id": "societal_culture",
                "ka": "კულტურა/ტრადიცია",
                "label": "society",
                "ka_stems": ["კულტურ", "ტრადიცი"],
                "strong_phrases": [
                    r"\bpopular\s+culture\b", r"\bwestern\s+culture\b", r"\bnational\s+culture\b",
                    r"\bancient\s+culture\b", r"\bliterary\s+culture\b", r"\bcorporate\s+culture\b",
                ],
                "signals": [
                    "art", "music", "literature", "tradition", "society", "history", "language",
                    "heritage", "festival", "customs", "civilization",
                ],
            },
        ],
    },
    "strain": {
        "pattern": r"\bstrains?\b",
        "senses": [
            {
                "id": "bio_strain",
                "ka": "შტამი",
                "label": "microbiology",
                "ka_stems": ["შტამ"],
                "strong_phrases": [
                    r"\bviral\s+strains?\b", r"\bbacterial\s+strains?\b", r"\bmutant\s+strains?\b",
                    r"\bresistant\s+strains?\b", r"\bnew\s+strains?\b", r"\bflu\s+strains?\b",
                    r"\bpathogen\s+strains?\b", r"\bisolated\s+(?:a|the)\s+strain\b",
                ],
                "signals": [
                    "virus", "viral", "bacteria", "bacterial", "pathogen", "vaccine", "antibiotic",
                    "resistant", "mutation", "genome", "culture", "cultures", "patient", "patients",
                    "infection", "epidemic", "outbreak", "lab", "laboratory", "clinical", "cell",
                    "cells", "hospital", "doctor", "physician", "medical", "medicine", "biology",
                ],
            },
            {
                "id": "physical_strain",
                "ka": "დაძაბვა/დატვირთვა",
                "label": "tension",
                "ka_stems": ["დაძაბვ", "დატვირთვ", "დაჭიმვ"],
                "strong_phrases": [
                    r"\bunder\s+(?:great\s+|heavy\s+)?strain\b", r"\bmuscle\s+strain\b",
                    r"\bmental\s+strain\b", r"\bfinancial\s+strain\b", r"\bstrain\s+on\b",
                ],
                "signals": [
                    "rope", "cable", "bridge", "weight", "pressure", "stress", "nerves",
                    "fatigue", "heavy", "tension", "pull",
                ],
            },
        ],
    },
    "discharge": {
        "pattern": r"\bdischarg(?:e|ed|es|ing)\b",
        "senses": [
            {
                "id": "medical_discharge",
                "ka": "გაწერა",
                "label": "hospital_release",
                "ka_stems": ["გაწერ"],
                "strong_phrases": [
                    r"\bdischarg(?:ed|ing)\s+(?:from|the\s+patient)\b", r"\bhospital\s+discharge\b",
                    r"\bdischarge\s+(?:summary|papers|notes|date)\b", r"\bpatient\s+(?:was\s+)?discharged\b",
                    r"\bready\s+for\s+discharge\b", r"\bafter\s+discharge\b",
                ],
                "signals": [
                    "patient", "patients", "hospital", "ward", "clinic", "clinical", "doctor",
                    "physician", "nurse", "recovery", "recovered", "admitted", "treatment",
                    "medication", "stable", "condition", "medical", "medicine", "trial", "fever",
                ],
            },
            {
                "id": "energy_or_weapon_discharge",
                "ka": "განმუხტვა/გასროლა",
                "label": "release",
                "ka_stems": ["განმუხტვ", "გასროლ"],
                "strong_phrases": [
                    r"\belectric(?:al)?\s+discharge\b", r"\bstatic\s+discharge\b",
                    r"\baccidental\s+discharge\b", r"\bdischarge\s+(?:a|the)\s+(?:weapon|rifle|gun|pistol)\b",
                ],
                "signals": [
                    "voltage", "spark", "electric", "capacitor", "battery", "rifle",
                    "gun", "pistol", "weapon", "bullet", "trigger", "cannon",
                ],
            },
        ],
    },
    "trial": {
        "pattern": r"\btrials?\b",
        "senses": [
            {
                "id": "clinical_trial",
                "ka": "კლინიკური კვლევა",
                "label": "clinical",
                "ka_stems": ["კლინიკურ", "კვლევ", "ცდ"],
                "strong_phrases": [
                    r"\bclinical\s+trials?\b", r"\bphase\s+(?:i|ii|iii|1|2|3)\s+trials?\b",
                    r"\bdouble-?blind\s+trials?\b", r"\bplacebo-?controlled\s+trials?\b",
                    r"\bdrug\s+trials?\b", r"\bvaccine\s+trials?\b", r"\bhuman\s+trials?\b",
                ],
                "signals": [
                    "patient", "patients", "placebo", "drug", "vaccine", "dosage", "dose",
                    "therapy", "treatment", "efficacy", "hospital", "clinic", "clinical",
                    "doctor", "physician", "cohort", "medical", "medicine", "protocol",
                    "biopsy", "blood", "cell", "cells", "strain", "culture", "discharge",
                ],
            },
            {
                "id": "legal_trial",
                "ka": "სასამართლო პროცესი",
                "label": "law",
                "ka_stems": ["სასამართლო", "პროცეს"],
                "strong_phrases": [
                    r"\bstand\s+trial\b", r"\bon\s+trial\b", r"\bfair\s+trial\b",
                    r"\bcriminal\s+trial\b", r"\bpublic\s+trial\b", r"\bput\s+on\s+trial\b",
                    r"\btrial\s+by\s+jury\b",
                ],
                "signals": [
                    "judge", "magistrate", "court", "courtroom", "jury", "verdict", "sentence",
                    "charge", "charges", "prosecutor", "defendant", "witness", "lawyer",
                    "guilty", "innocent", "prison", "indictment", "bailiff",
                ],
            },
        ],
    },
    "subject": {
        "pattern": r"\bsubjects?\b",
        "senses": [
            {
                "id": "royal_subject",
                "ka": "ქვეშევრდომი",
                "label": "vassal",
                "ka_stems": ["ქვეშევრდომ"],
                "strong_phrases": [
                    r"\bloyal\s+subjects?\b", r"\broyal\s+subjects?\b", r"\bking(?:'s)?\s+subjects?\b",
                    r"\bcrown(?:'s)?\s+subjects?\b", r"\bemperor(?:'s)?\s+subjects?\b",
                    r"\b(?:his|her)\s+majesty(?:'s)?\s+subjects?\b",
                    r"\bsubjects?\s+of\s+the\s+(?:crown|king|queen|realm|empire|throne)\b",
                ],
                "signals": [
                    "king", "queen", "monarch", "emperor", "empress", "throne", "crown", "palace",
                    "realm", "kingdom", "empire", "noble", "nobles", "nobility", "lord", "duke",
                    "count", "baron", "courtier", "courtiers", "allegiance", "fealty", "sovereign",
                    "tribute", "decree", "edict", "royal", "imperial", "diplomatic", "treaty",
                    "ambassador", "envoy", "chancellor", "estate", "estates",
                ],
            },
            {
                "id": "topic_subject",
                "ka": "თემა/საგანი",
                "label": "topic",
                "ka_stems": ["თემ", "საგან", "საგნ"],
                "strong_phrases": [
                    r"\bchange(?:d)?\s+the\s+subject\b", r"\bon\s+the\s+subject\s+of\b",
                    r"\bsubject\s+matter\b", r"\bschool\s+subjects?\b",
                ],
                "signals": [
                    "topic", "discussion", "essay", "lecture", "book", "conversation",
                    "study", "research", "science", "mathematics", "debate",
                ],
            },
        ],
    },
    "estate": {
        "pattern": r"\bestates?\b",
        "senses": [
            {
                "id": "historical_estate",
                "ka": "წოდება/მამული",
                "label": "nobility_manor",
                "ka_stems": ["წოდებ", "მამულ", "ადგილ-მამულ"],
                "strong_phrases": [
                    r"\bcountry\s+estates?\b", r"\bfamily\s+estates?\b", r"\broyal\s+estates?\b",
                    r"\bnoble\s+estates?\b", r"\bthird\s+estate\b", r"\bfourth\s+estate\b",
                    r"\bestates?\s+general\b", r"\bthree\s+estates\b", r"\bhereditary\s+estates?\b",
                    r"\bancestral\s+estates?\b", r"\bmerchant\s+estate\b", r"\bfeudal\s+estate\b",
                ],
                "signals": [
                    "king", "queen", "noble", "nobles", "nobility", "aristocracy", "clergy",
                    "duke", "duchess", "count", "baron", "lord", "manor", "palace", "crown",
                    "realm", "feudal", "vassal", "chancellor", "diplomat", "diplomatic",
                    "ambassador", "envoy", "treaty", "courtier", "courtiers", "heir",
                    "inheritance", "royal", "imperial", "monarch", "emperor", "subject",
                    "subjects", "throne", "chateau", "shah", "vizier", "tribute", "provincial",
                    "sovereign", "decree", "dynasty", "monastic", "archive", "dispatch",
                ],
            },
            {
                "id": "real_estate_property",
                "ka": "უძრავი ქონება",
                "label": "property",
                "ka_stems": ["უძრავ", "ქონებ"],
                "strong_phrases": [
                    r"\breal\s+estate\b", r"\bestate\s+agent\b", r"\bestate\s+tax\b",
                ],
                "signals": [
                    "mortgage", "broker", "market", "commercial", "residential",
                    "housing", "property", "investment", "developer",
                ],
            },
        ],
    },
    "count": {
        "pattern": r"\bcounts?\b",
        "senses": [
            {
                "id": "noble_count",
                "ka": "გრაფი",
                "label": "nobility",
                "ka_stems": ["გრაფ"],
                "title_case_bonus": 7,
                "require_title_case": True,
                "strong_phrases": [
                    r"\bCount\s+[A-Z][a-z]+\b", r"\bthe\s+Count\b", r"\bCount(?:'s|s')\b",
                    r"\bCount\s+of\b",
                ],
                "signals": [
                    "king", "queen", "palace", "throne", "court", "courtier", "courtiers",
                    "duke", "duchess", "baron", "lord", "lady", "noble", "nobles", "nobility",
                    "ambassador", "envoy", "diplomat", "diplomatic", "treaty", "chancellor",
                    "emperor", "realm", "estate", "estates", "royal", "imperial", "subject", "subjects",
                ],
            },
            {
                "id": "legal_count",
                "ka": "ბრალდების პუნქტი",
                "label": "indictment_point",
                "ka_stems": ["ბრალდებ", "პუნქტ", "მუხლ"],
                "strong_phrases": [
                    r"\b(?:first|second|third|fourth|fifth|final|each|every|single|multiple|two|three|four|five|\d+)\s+counts?\s+(?:of|against)\b",
                    r"\b(?:first|second|third|fourth|fifth)\s+count\b",
                    r"\bcounts?\s+of\s+(?:treason|murder|fraud|theft|conspiracy|perjury|embezzlement|bribery|espionage|assault|forgery)\b",
                    r"\b(?:not\s+)?guilty\s+on\s+(?:all|every|the\s+\w+)\s+counts?\b",
                    r"\bindicted\s+on\s+\w+\s+counts?\b",
                ],
                "signals": [
                    "court", "courtroom", "judge", "magistrate", "jury", "trial", "verdict",
                    "indictment", "prosecutor", "defendant", "charge", "charges", "guilty",
                    "acquit", "acquitted", "sentence", "testimony", "lawyer", "counsel", "bailiff",
                ],
            },
            {
                "id": "tally_count",
                "ka": "თვლა/რაოდენობა",
                "label": "tally",
                "ka_stems": ["თვლ", "რაოდენობ", "მაჩვენებელ"],
                "strong_phrases": [
                    r"\bblood\s+count\b", r"\bcell\s+count\b", r"\bwhite\s+blood\s+cell\s+count\b",
                    r"\bword\s+count\b", r"\bhead\s+count\b", r"\blost\s+count\b", r"\bkeep\s+count\b",
                ],
                "signals": [
                    "total", "number", "tally", "sum", "microscope", "blood", "cells", "census", "votes",
                ],
            },
            {
                "id": "matter_count",
                "ka": "მნიშვნელობა აქვს",
                "label": "matter",
                "ka_stems": ["მნიშვნელობ", "ფას"],
                "strong_phrases": [
                    r"\b(?:what|nothing|everything|else|that|really|truly)\s+counts\b",
                    r"\bcounts?\s+for\s+(?:much|little|nothing|everything)\b",
                    r"\bcount\s+on\b",
                ],
                "signals": [
                    "matters", "important", "leader", "servant", "society", "character",
                ],
            },
        ],
    },
    "equity": {
        "pattern": r"\bequit(?:y|ies)\b",
        "senses": [
            {
                "id": "financial_equity",
                "ka": "კაპიტალი/წილი",
                "label": "finance",
                "ka_stems": ["კაპიტალ", "წილ", "აქცი"],
                "strong_phrases": [
                    r"\bprivate\s+equity\b", r"\breturn\s+on\s+equity\b", r"\bhome\s+equity\b",
                    r"\bshareholders?(?:'|’)?\s+equity\b",
                    r"\bequity\s+(?:stake|market|markets|fund|funds|capital|financing|value|valuation|investors?|holders?|grants?|options?)\b",
                ],
                "signals": [
                    "capital", "shares", "margin", "margins", "revenue", "profit", "investor",
                    "investors", "venture", "valuation", "startup", "stock", "stocks", "dividend",
                    "debt", "bond", "market", "fund", "portfolio", "balance", "earnings", "quarter",
                    "quarterly", "fiscal", "finance", "financial", "company", "corporate", "ipo",
                    "figure", "figures", "plant", "tech", "software",
                ],
            },
            {
                "id": "fairness_equity",
                "ka": "სამართლიანობა",
                "label": "fairness",
                "ka_stems": ["სამართლიანობ", "თანასწორობ"],
                "strong_phrases": [
                    r"\bsocial\s+equity\b", r"\bhealth\s+equity\b", r"\beducational\s+equity\b",
                    r"\bequity\s+and\s+inclusion\b", r"\bcourt\s+of\s+equity\b",
                ],
                "signals": [
                    "fairness", "justice", "equality", "inclusion", "diversity", "rights",
                    "community", "access", "social",
                ],
            },
        ],
    },
    "shares": {
        "pattern": r"\bshares?\b",
        "senses": [
            {
                "id": "financial_shares",
                "ka": "აქციები",
                "label": "stocks",
                "ka_stems": ["აქცი"],
                "strong_phrases": [
                    r"\bcommon\s+shares\b", r"\bpreferred\s+shares\b", r"\bcompany\s+shares\b",
                    r"\bshare\s+price\b", r"\bmarket\s+share\b", r"\bearnings\s+per\s+share\b",
                    r"\bissued\s+shares\b", r"\bbuyback\s+of\s+shares\b",
                    r"\bshares?\s+(?:rose|fell|surged|dropped|plunged|rallied|traded|closed)\b",
                ],
                "signals": [
                    "stock", "stocks", "equity", "capital", "margin", "margins", "dividend",
                    "investor", "investors", "market", "exchange", "valuation", "revenue",
                    "profit", "earnings", "quarter", "quarterly", "ipo", "portfolio", "broker",
                    "finance", "financial", "figure", "figures", "plant", "tech", "startup",
                ],
            },
            {
                "id": "portion_shares",
                "ka": "წილი/ნაწილი",
                "label": "portion",
                "ka_stems": ["წილ", "ნაწილ"],
                "strong_phrases": [
                    r"\bfair\s+share\b", r"\blion(?:'s)?\s+share\b", r"\bequal\s+shares?\b",
                ],
                "signals": [
                    "divide", "divided", "split", "portion", "harvest", "food",
                    "bread", "inheritance", "burden", "blame",
                ],
            },
            {
                "id": "verb_share",
                "ka": "გაზიარება",
                "label": "verb_share",
                "ka_stems": ["გაზიარ", "იზიარ"],
                "strong_phrases": [
                    r"\b(?:to|they|we|i|you|will|can|may|might|must|would|should|cannot|not)\s+share\b",
                    r"\bprofit\s+sharing\b", r"\bshare\s+(?:the|a|his|her|their|our|in|with)\b",
                    r"\bshares?\s+(?:the|a|his|her|their|our)\s+(?:vision|purpose|burden|belief|experience|values|responsibility|life|goal)\b",
                ],
                "signals": [
                    "community", "vision", "purpose", "experience", "values", "responsibility", "common", "together",
                ],
            },
        ],
    },
    "margin": {
        "pattern": r"\bmargins?\b",
        "senses": [
            {
                "id": "financial_margin",
                "ka": "მარჟა",
                "label": "finance",
                "ka_stems": ["მარჟ"],
                "strong_phrases": [
                    r"\bprofit\s+margins?\b", r"\bgross\s+margins?\b", r"\boperating\s+margins?\b",
                    r"\bnet\s+margins?\b", r"\bmargin\s+(?:expansion|compression|call|debt|trading)\b",
                    r"\bthin\s+margins?\b", r"\bwide\s+margins?\b",
                ],
                "signals": [
                    "revenue", "profit", "cost", "costs", "capital", "equity", "shares",
                    "earnings", "quarter", "quarterly", "sales", "figure", "figures", "percent",
                    "percentage", "finance", "financial", "investor", "market", "valuation",
                    "pricing", "plant", "tech", "software", "startup",
                ],
            },
            {
                "id": "page_margin",
                "ka": "ველი/არშია",
                "label": "page_edge",
                "ka_stems": ["ველ", "არში", "კიდ"],
                "strong_phrases": [
                    r"\bin\s+the\s+margins?\b", r"\bpage\s+margins?\b",
                    r"\bnotes?\s+in\s+the\s+margin\b", r"\bscribbled\s+in\s+the\s+margin\b",
                ],
                "signals": [
                    "page", "book", "manuscript", "notebook", "ink", "pencil",
                    "handwriting", "scribbled", "annotation", "text", "paper", "column",
                ],
            },
        ],
    },
    "withdrawal": {
        "pattern": r"\bwithdrawals?\b",
        "senses": [
            {
                "id": "reflective_withdrawal",
                "ka": "განრიდება/განმარტოება",
                "label": "detachment",
                "ka_stems": ["განრიდებ", "განმარტოებ", "ჩამოშორებ"],
                "strong_phrases": [
                    r"\bart\s+of\s+withdrawal\b", r"\bwithdrawal\s+and\s+return\b",
                    r"\bappropriate\s+withdrawal\b", r"\bstrategic\s+withdrawal\b",
                    r"\bwithdrawal\s+—\s*finding\b",
                ],
                "signals": [
                    "pacing", "optimum", "reflection", "meditation", "leader", "servant",
                    "resources", "pressure", "awareness", "solitude", "retreat", "renewal", "stress",
                ],
            },
            {
                "id": "financial_withdrawal",
                "ka": "თანხის გატანა",
                "label": "banking",
                "ka_stems": ["გატან"],
                "strong_phrases": [
                    r"\bcash\s+withdrawal\b", r"\bbank\s+withdrawal\b",
                    r"\bwithdrawal\s+from\s+(?:the\s+)?account\b",
                ],
                "signals": [
                    "account", "atm", "bank", "deposit", "funds", "cash", "balance", "teller",
                ],
            },
        ],
    },
    "scholarship": {
        "pattern": r"\bscholarships?\b",
        "senses": [
            {
                "id": "academic_scholarship",
                "ka": "მეცნიერება/სამეცნიერო სამყარო",
                "label": "academia",
                "ka_stems": ["სამეცნიერო", "მეცნიერებ"],
                "strong_phrases": [
                    r"\bworld\s+of\s+scholarship\b", r"\bmodern\s+scholarship\b",
                    r"\bhistorical\s+scholarship\b", r"\bbiblical\s+scholarship\b",
                    r"\bliterary\s+scholarship\b", r"\bfruit\s+of\s+scholarship\b",
                ],
                "signals": [
                    "scholar", "scholars", "research", "literature", "classic", "academic",
                    "history", "journal", "knowledge", "study", "essay", "university",
                ],
            },
            {
                "id": "financial_scholarship",
                "ka": "სტიპენდია",
                "label": "grant",
                "ka_stems": ["სტიპენდი"],
                "strong_phrases": [
                    r"\bwon\s+a\s+scholarship\b", r"\bfull\s+scholarship\b",
                    r"\bathletic\s+scholarship\b", r"\bscholarship\s+fund\b",
                    r"\bapply\s+for\s+a\s+scholarship\b",
                ],
                "signals": [
                    "tuition", "stipend", "grant", "award", "fee", "fees", "aid",
                ],
            },
        ],
    },
    "journal": {
        "pattern": r"\bjournals?\b",
        "senses": [
            {
                "id": "diary_journal",
                "ka": "დღიური",
                "label": "diary",
                "ka_stems": ["დღიურ"],
                "strong_phrases": [
                    r"\bhis\s+journal\b", r"\bher\s+journal\b", r"\bmy\s+journal\b",
                    r"\bkept\s+a\s+journal\b", r"\bpersonal\s+journal\b", r"\bjournal\s+entries?\b",
                ],
                "signals": [
                    "diary", "memoir", "classic", "autobiography", "wrote", "pages",
                    "quaker", "personal", "reflections", "notes", "literary",
                ],
            },
            {
                "id": "periodical_journal",
                "ka": "სამეცნიერო ჟურნალი",
                "label": "periodical",
                "ka_stems": ["ჟურნალ"],
                "strong_phrases": [
                    r"\bmedical\s+journal\b", r"\bscientific\s+journal\b",
                    r"\bpeer-?reviewed\s+journal\b", r"\bpublished\s+in\s+the\s+journal\b",
                ],
                "signals": [
                    "issue", "volume", "editorial", "published", "subscribers", "quarterly", "article",
                ],
            },
        ],
    },
    "pressure": {
        "pattern": r"\bpressures?\b",
        "senses": [
            {
                "id": "social_pressure",
                "ka": "ზეწოლა/დაძაბულობა",
                "label": "stress",
                "ka_stems": ["ზეწოლ", "დაძაბულობ"],
                "strong_phrases": [
                    r"\bendure\s+the\s+pressure\b", r"\bunder\s+pressure\b",
                    r"\bpeer\s+pressure\b", r"\bsocial\s+pressure\b",
                    r"\bpolitical\s+pressure\b", r"\bpublic\s+pressure\b",
                    r"\bpressure\s+of\s+(?:events|work|leadership|time)\b",
                ],
                "signals": [
                    "leader", "leadership", "stress", "tension", "work", "crisis",
                    "decision", "responsibility", "events", "demand", "demands",
                    "institution", "society", "endure", "servant",
                ],
            },
            {
                "id": "physical_pressure",
                "ka": "წნევა",
                "label": "physics_medical",
                "ka_stems": ["წნევ"],
                "strong_phrases": [
                    r"\bblood\s+pressure\b", r"\bair\s+pressure\b",
                    r"\batmospheric\s+pressure\b", r"\bsteam\s+pressure\b",
                    r"\bpressure\s+gauge\b",
                ],
                "signals": [
                    "systolic", "diastolic", "mmhg", "artery", "valve", "boiler",
                    "steam", "barometer", "psi", "atmosphere",
                ],
            },
        ],
    },
    "tension": {
        "pattern": r"\btensions?\b",
        "senses": [
            {
                "id": "psych_tension",
                "ka": "დაძაბულობა",
                "label": "psychological",
                "ka_stems": ["დაძაბულობ"],
                "strong_phrases": [
                    r"\balleviation\s+of\s+tension\b", r"\bsocial\s+tension\b",
                    r"\bpolitical\s+tension\b", r"\binner\s+tension\b",
                    r"\bcreative\s+tension\b", r"\brelease\s+tension\b",
                ],
                "signals": [
                    "stress", "anxiety", "conflict", "pressure", "relief", "alleviation",
                    "emotion", "leader", "institution", "community", "society", "servant",
                ],
            },
            {
                "id": "electric_tension",
                "ka": "ძაბვა",
                "label": "voltage",
                "ka_stems": ["ძაბვ"],
                "strong_phrases": [
                    r"\bhigh-?tension\s+(?:wire|line|cable|tower)\b", r"\belectrical\s+tension\b",
                ],
                "signals": [
                    "voltage", "volt", "wire", "cable", "transformer", "current", "circuit",
                ],
            },
        ],
    },
    "trustee": {
        "pattern": r"\btrustees?\b",
        "senses": [
            {
                "id": "board_trustee",
                "ka": "მეურვე",
                "label": "steward",
                "ka_stems": ["მეურვ"],
                "strong_phrases": [
                    r"\bboard\s+of\s+trustees?\b", r"\btrustee\s+role\b",
                    r"\btrustees?\s+as\s+servants?\b", r"\bseveral\s+trustees?\b",
                    r"\bchairman\s+of\s+the\s+trustees?\b",
                ],
                "signals": [
                    "institution", "institutions", "board", "chairman", "governance",
                    "servant", "leader", "organization", "university", "hospital",
                    "foundation", "stewardship", "purpose",
                ],
            },
            {
                "id": "legal_fiduciary_trustee",
                "ka": "რწმუნებული",
                "label": "fiduciary",
                "ka_stems": ["რწმუნებულ", "მეურვ"],
                "strong_phrases": [
                    r"\bbankruptcy\s+trustee\b", r"\bestate\s+trustee\b", r"\btrustee\s+in\s+bankruptcy\b",
                ],
                "signals": [
                    "bankruptcy", "creditor", "creditors", "liquidation", "probate", "court",
                ],
            },
        ],
    },
    "party": {
        "pattern": r"\bpart(?:y|ies)\b",
        "senses": [
            {
                "id": "traveling_group",
                "ka": "ჯგუფი/მოგზაურთა ჯგუფი",
                "label": "group",
                "ka_stems": ["ჯგუფ", "რაზმ", "თანამგზავრ"],
                "strong_phrases": [
                    r"\baccompan(?:y|ies|ied|ying)\s+the\s+party\b",
                    r"\bone\s+of\s+the\s+party\b",
                    r"\bmembers?\s+of\s+the\s+party\b",
                    r"\bsearch\s+party\b",
                    r"\bhunting\s+party\b",
                    r"\bexpedition\s+party\b",
                    r"\btravel(?:l)?ing\s+party\b",
                    r"\blanding\s+party\b",
                    r"\bboarding\s+party\b",
                    r"\bjoined\s+the\s+party\b",
                    r"\bthe\s+party\s+(?:set\s+out|marched|travel(?:l)?ed|journeyed|walked|reached|arrived|camped|rested|disbanded|fell\s+into|lost|scattered)\b",
                    r"\bmenial\s+chores\b",
                ],
                "signals": [
                    "journey", "expedition", "travel", "travelers", "travellers", "pilgrim",
                    "pilgrims", "camp", "trail", "mountain", "guide", "servant", "accompanies",
                    "accompanied", "band", "voyage", "march", "disbanded", "chores", "pack",
                    "path", "road", "leader", "spirit", "disappears", "disappeared",
                ],
            },
            {
                "id": "political_party",
                "ka": "პარტია",
                "label": "politics",
                "ka_stems": ["პარტი"],
                "strong_phrases": [
                    r"\bpolitical\s+part(?:y|ies)\b", r"\bruling\s+party\b",
                    r"\bopposition\s+party\b", r"\bparty\s+platform\b",
                    r"\bcommunist\s+party\b", r"\bdemocratic\s+party\b",
                    r"\brepublican\s+party\b", r"\blabou?r\s+party\b",
                    r"\bconservative\s+party\b", r"\bparty\s+congress\b",
                ],
                "signals": [
                    "election", "elections", "vote", "voter", "voters", "ballot",
                    "parliament", "senate", "congress", "campaign", "candidate",
                    "political", "politics", "coalition", "ideology", "manifesto",
                ],
            },
            {
                "id": "legal_party",
                "ka": "მხარე",
                "label": "legal",
                "ka_stems": ["მხარ"],
                "strong_phrases": [
                    r"\bthird\s+part(?:y|ies)\b", r"\bcontracting\s+part(?:y|ies)\b",
                    r"\bpart(?:y|ies)\s+to\s+the\s+(?:contract|agreement|treaty|dispute|suit|case)\b",
                    r"\bopposing\s+part(?:y|ies)\b", r"\binjured\s+party\b", r"\bguilty\s+party\b",
                ],
                "signals": [
                    "contract", "agreement", "clause", "plaintiff", "defendant",
                    "lawsuit", "litigation", "arbitration", "dispute", "treaty",
                    "court", "judge", "attorney", "counsel", "liability",
                ],
            },
            {
                "id": "social_party",
                "ka": "წვეულება",
                "label": "celebration",
                "ka_stems": ["წვეულებ", "საღამო"],
                "strong_phrases": [
                    r"\bbirthday\s+party\b", r"\bdinner\s+party\b", r"\bgarden\s+party\b",
                    r"\bcocktail\s+party\b", r"\bwedding\s+party\b", r"\btea\s+party\b",
                    r"\bhouse\s+party\b", r"\bthrow(?:ing|n)?\s+a\s+party\b",
                    r"\bthrew\s+a\s+party\b", r"\bhost(?:ed|ing)?\s+a\s+party\b",
                ],
                "signals": [
                    "birthday", "wedding", "cake", "champagne", "balloons", "music",
                    "dancing", "dance", "guests", "invitation", "toast", "cocktail",
                    "celebration", "festive", "banquet", "hostess",
                ],
            },
        ],
    },
}


# ---------------------------------------------------------------------------
# 2. Domain / Setting / Register Signals
# ---------------------------------------------------------------------------
_DOMAIN_SIGNALS: Dict[str, List[str]] = {
    "nautical_maritime": [
        "river", "riverbank", "barge", "ship", "vessel", "prow", "bow", "harbor",
        "harbour", "dock", "wharf", "current", "tide", "sail", "anchor", "oars",
        "captain", "crew", "canal", "quay", "pier", "shore", "hull", "voyage",
        "sea", "maritime", "ferry", "boat", "deck", "moored", "downstream",
    ],
    "legal_courtroom": [
        "court", "courtroom", "judge", "magistrate", "jury", "trial", "verdict",
        "sentence", "charge", "charges", "accusation", "prison", "cell", "bars",
        "bailiff", "witness", "prosecutor", "defendant", "indictment", "testimony",
        "arrest", "dungeon", "warden", "gavel", "custody", "guilty", "treason",
    ],
    "philosophical_literary": [
        "pilgrimage", "brotherhood", "order", "speaker", "spirit", "soul",
        "destiny", "eternity", "contemplation", "chronicle", "wisdom", "sacred",
        "monastery", "vow", "disciple", "scripture", "mystic", "relic", "conscience",
    ],
    "leadership_ethics_essay": [
        "servant", "servant-leader", "servant-leadership", "leader", "leaders", "leadership",
        "follower", "followers", "institution", "institutions", "institutional",
        "trustee", "trustees", "stewardship", "foresight", "awareness", "persuasion",
        "empathy", "legitimacy", "conceptualize", "conceptualizing", "ethics", "ethical",
        "moral", "morality", "responsibility", "consensus", "mentor", "mentoring",
        "virtue", "integrity", "alienation", "initiative", "community", "humanity",
        "society", "democracy", "entheos", "serving", "serve", "trust", "listening",
        "philosophy", "philosophical", "essay", "vision", "purpose", "humility", "service",
    ],
    "satirical_scifi": [
        "spaceship", "spacecraft", "starship", "planet", "martian", "galaxy",
        "orbit", "teleport", "rocket", "colony", "alien", "chronosynclastic",
        "mars", "titan", "mercury", "interplanetary", "satellite", "android", "cosmos",
    ],
    "financial_nonfiction": [
        "vault", "ledger", "merchant", "interest", "credit", "loan", "capital",
        "currency", "profit", "monopoly", "market", "startup", "venture", "investor",
        "investors", "revenue", "equity", "debt", "shares", "dividend", "tariff",
        "economy", "guild", "margin", "margins", "valuation", "quarterly", "earnings",
        "fiscal", "stock", "stocks", "shareholder", "plant", "manufacturing",
        "semiconductor", "figure", "figures", "billion", "tech", "technology", "software",
    ],
    "medical_science": [
        "patient", "patients", "hospital", "clinic", "clinical", "doctor", "physician",
        "surgeon", "nurse", "blood", "cell", "cells", "tissue", "organ", "artery",
        "arteries", "vein", "veins", "vessel", "vessels", "diagnosis", "symptom",
        "symptoms", "fever", "virus", "viral", "bacteria", "bacterial", "pathogen",
        "strain", "strains", "culture", "cultures", "laboratory", "microscope", "dna",
        "rna", "genome", "protein", "antibody", "vaccine", "trial", "dose", "dosage",
        "therapy", "treatment", "ward", "discharge", "discharged", "infection", "immune",
        "pathology", "biopsy", "mutation", "membrane", "biology", "biological",
        "medicine", "medical", "specimen", "cardiology", "coronary", "lesion", "benign",
        "antiviral", "aspirin", "mg", "spasm", "stenosis", "systolic", "diastolic",
    ],
    "historical_diplomatic": [
        "king", "queen", "monarch", "emperor", "empress", "throne", "palace", "crown",
        "kingdom", "empire", "dynasty", "treaty", "ambassador", "envoy", "diplomat",
        "diplomatic", "courtier", "courtiers", "noble", "nobles", "nobility",
        "aristocracy", "duke", "duchess", "baron", "earl", "count", "countess",
        "prince", "princess", "chancellor", "regent", "realm", "subject", "subjects",
        "vassal", "feudal", "estate", "estates", "manor", "decree", "edict",
        "coronation", "sovereign", "imperial", "royal", "chamberlain", "shah", "vizier",
        "tribute", "monastic", "archive", "dispatch", "clergy", "provincial", "chronicle",
    ],
    "clockwork_craft": [
        "clockmaker", "watchmaker", "watch", "clock", "mainspring", "spring",
        "escapement", "gear", "gears", "cog", "pendulum", "brass", "workshop",
        "workbench", "lathe", "plaque", "engraved", "lantern", "parchment", "wax",
    ],
    "military_conflict": [
        "army", "regiment", "soldier", "soldiers", "arms", "weapon", "weapons",
        "rifle", "cannon", "musket", "battle", "siege", "trench", "commander",
        "patrol", "sentry", "guard", "guards", "bayonet", "fortress", "garrison", "antiwar",
    ],
    "domestic_drama": [
        "kitchen", "parlor", "parlour", "hearth", "supper", "tea", "bedroom",
        "family", "sister", "brother", "mother", "father", "husband", "wife",
        "wedding", "neighbor", "cottage", "garden", "doorway",
    ],
    "technology_ai_business": [
        "startup", "startups", "founder", "founders", "algorithm", "algorithms",
        "algorithmic", "ai", "automation", "autonomous", "neural", "alignment",
        "compute", "silicon", "platform", "platforms", "software", "proprietary",
        "scalability", "scalable", "innovation", "innovator", "entrepreneur",
        "entrepreneurs", "entrepreneurship", "unicorn", "moat", "defensibility",
        "distribution", "exponential", "superintelligence", "transformer",
        "power law", "venture capital", "feedback loop", "feedback loops",
        "network effect", "network effects", "creative monopoly", "zero to one",
        "artificial intelligence", "machine learning", "last mover", "economies of scale",
        "proprietary technology", "silicon valley", "product-market",
    ],
    "history_information_networks": [
        "bureaucracy", "bureaucratic", "bureaucracies", "propaganda", "censorship",
        "inquisition", "heresy", "heretics", "totalitarian", "totalitarianism",
        "populism", "democracy", "democratic", "algorithm", "algorithms", "algorithmic",
        "database", "databases", "surveillance", "disinformation", "misinformation",
        "codex", "scroll", "scrolls", "manuscript", "manuscripts", "canon", "dogma",
        "infallible", "infallibility", "mythology", "intersubjective", "telegraph",
        "newspaper", "newspapers", "printing", "pamphlet", "pamphlets", "self-correcting",
        "autocracy", "autocratic", "dictatorship", "gutenberg",
        "information network", "information networks", "printing press",
        "self-correcting mechanism", "self-correcting mechanisms", "witch hunt",
        "witch hunts", "fictional entity", "fictional entities", "feedback loop",
        "feedback loops", "mass media", "social media", "intersubjective reality",
        "clay tablet", "silicon curtain",
    ],
}

_DOMAIN_REGISTER_MAP: Dict[str, str] = {
    "nautical_maritime": "literary_atmospheric",
    "legal_courtroom": "formal_legal_dramatic",
    "philosophical_literary": "philosophical_literary",
    "leadership_ethics_essay": "philosophical_essay",
    "satirical_scifi": "satirical_scifi",
    "financial_nonfiction": "analytical_nonfiction",
    "technology_ai_business": "analytical_tech_nonfiction",
    "history_information_networks": "analytical_historical_nonfiction",
    "medical_science": "scientific_medical",
    "historical_diplomatic": "historical_diplomatic",
    "clockwork_craft": "literary_historical",
    "military_conflict": "dramatic_historical",
    "domestic_drama": "intimate_domestic_literary",
    "literary_narrative": "literary_narrative",
}

# Domain-specific modern nonfiction terminology locks (Zero to One, Nexus, AI & Info History)
NONFICTION_DOMAIN_GLOSSARY: Dict[str, Dict[str, str]] = {
    "technology_ai_business": {
        "power law": "ხარისხობრივი კანონი",
        "venture capital": "ვენჩურული კაპიტალი",
        "feedback loop": "უკუკავშირის მარყუჟი",
        "startup": "სტარტაპი",
        "monopoly": "მონოპოლია",
        "creative monopoly": "შემოქმედებითი მონოპოლია",
        "founder": "დამფუძნებელი",
        "algorithm": "ალგორითმი",
        "alignment": "თანხვედრა",
        "network effect": "ქსელური ეფექტი",
        "economies of scale": "მასშტაბის ეფექტი",
        "proprietary technology": "უნიკალური ტექნოლოგია",
        "last-mover advantage": "ბოლო სვლის უპირატესობა",
        "artificial intelligence": "ხელოვნური ინტელექტი",
        "self-correcting": "თვითკორექტირებადი",
    },
    "history_information_networks": {
        "information network": "საინფორმაციო ქსელი",
        "printing press": "საბეჭდი დაზგა",
        "self-correcting mechanism": "თვითკორექტირებადი მექანიზმი",
        "self-correcting": "თვითკორექტირებადი",
        "witch hunt": "კუდიანებზე ნადირობა",
        "fictional entity": "ფიქციური სუბიექტი",
        "feedback loop": "უკუკავშირის მარყუჟი",
        "bureaucracy": "ბიუროკრატია",
        "propaganda": "პროპაგანდა",
        "algorithm": "ალგორითმი",
        "disinformation": "დეზინფორმაცია",
        "intersubjective reality": "ინტერსუბიექტური რეალობა",
        "alignment": "თანხვედრა",
        "censorship": "ცენზურა",
    },
}

_FORMAL_TITLES = (
    "Elder Magistrate", "Chief Magistrate", "High Magistrate", "Lord Magistrate",
    "Elder", "Magistrate", "Judge", "Justice", "Doctor", "Dr.", "Professor", "Prof.",
    "Lord", "Lady", "Sir", "Madam", "Madame", "Master", "Captain", "Commander",
    "General", "Colonel", "Inspector", "Minister", "Governor", "Mayor", "Bishop",
    "Chancellor", "Warden", "Monsieur", "Herr", "Mr.", "Mrs.", "Ms.",
)
_FORMAL_TITLE_PATTERN = re.compile(
    r"\b(" + "|".join(re.escape(t) for t in _FORMAL_TITLES) + r")\s+([A-Z][a-z]{2,20}(?:\s+[A-Z]\.?)?(?:\s+[A-Z][a-z]{2,20})?)\b"
)
_FORMAL_HONORIFIC_RE = re.compile(
    r"\b(?:Your\s+Honor|Your\s+Honour|Your\s+Excellency|Your\s+Grace|Your\s+Lordship|Elder\s+Magistrate|the\s+Magistrate|the\s+Judge|the\s+Speaker)\b"
)
_INTIMATE_KIN_BEFORE_RE = re.compile(
    r"\b(?:my|his|her|our|their|younger|older|elder|little|dear|dearest|beloved)\s+"
    r"(?:younger\s+|older\s+|little\s+|dear\s+)?"
    r"(sister|brother|mother|father|daughter|son|wife|husband|friend|child|niece|nephew|cousin)"
    r",?\s+([A-Z][a-z]{2,20})\b"
)
_INTIMATE_KIN_AFTER_RE = re.compile(
    r"\b([A-Z][a-z]{2,20}),\s+(?:my|his|her|our)\s+(?:younger\s+|older\s+|little\s+|dear\s+)?"
    r"(sister|brother|mother|father|daughter|son|wife|husband|friend|child)\b"
)
_DEFINITE_ENTITY_RE = re.compile(
    r"\b[Tt]he\s+(Order|Speaker|League|Magistrate|Judge|Court|Watch|Council|Brotherhood|Guild|Warden|Crown|Captain|Clockmaker)\b"
)
_ALLCAPS_NAME_RE = re.compile(r"\b([A-Z]{2,18})(?:\s+([A-Z]\.))?\s+([A-Z]{2,18})\b")

_NAME_STOPWORDS = {
    "the", "this", "that", "these", "those", "there", "their", "they", "them", "then",
    "when", "where", "what", "which", "while", "with", "without", "within", "would",
    "could", "should", "about", "above", "after", "again", "against", "almost", "along",
    "already", "also", "although", "always", "among", "another", "because", "before",
    "behind", "below", "between", "beyond", "chapter", "section", "part", "book",
    "prologue", "epilogue", "page", "however", "therefore", "moreover", "furthermore",
    "meanwhile", "instead", "perhaps", "every", "everyone", "everything", "nothing",
    "something", "someone", "anyone", "first", "second", "third", "many", "most",
    "much", "more", "some", "such", "only", "other", "others", "even", "still", "never",
    "ever", "just", "very", "here", "from", "into", "onto", "over", "under", "through",
    "during", "until", "since", "though", "monday", "tuesday", "wednesday", "thursday",
    "friday", "saturday", "sunday", "january", "february", "march", "april", "may",
    "june", "july", "august", "september", "october", "november", "december",
    "lower", "upper", "bank", "order", "speaker", "league", "court", "prison", "river",
    "watch", "spring", "north", "south", "east", "west", "street", "road", "bridge",
    "hall", "house", "room", "door", "window", "night", "morning", "evening", "winter",
    "summer", "autumn", "end", "one", "two", "three", "four", "five", "apparently",
    "suddenly", "finally", "slowly", "quietly", "inside", "outside", "neither", "either",
    "yet", "but", "and", "for", "nor", "not", "yes", "now", "all", "his", "her", "its",
    "our", "your", "she", "him", "who", "whom", "whose",
    # Common cities, countries, regions & demonyms (never extract as character names)
    "boston", "london", "paris", "rome", "vienna", "berlin", "moscow", "tokyo", "athens",
    "chicago", "madrid", "lisbon", "venice", "florence", "tbilisi", "mtskheta", "svaneti",
    "persian", "ottoman", "russian", "french", "british", "english", "german", "georgian",
    "greek", "roman", "european", "american", "asian", "spanish", "italian", "turkish",
    "byzantine", "venetian", "scottish", "irish", "dutch", "polish", "austrian",
    "danish", "swedish", "norwegian", "chinese", "japanese", "indian", "african",
    # Common essay/title/institutional words that are NOT character names
    "servant", "leader", "leaders", "leadership", "institution", "institutions",
    "society", "community", "journey", "create", "are", "how", "why", "folk",
    "high", "pages", "center", "centre", "press", "suite", "university", "college",
    "school", "schools", "church", "business", "government", "education", "foundation",
    "trustee", "trustees", "committee", "board", "servant and", "quakers",
    "dangerously", "declaration", "man", "men", "woman", "women", "people",
    "paper", "essay", "world", "life", "time", "times", "work", "power", "truth",
    "spirit", "nature", "mind", "heart", "way", "day", "days", "year", "years",
    "new", "old", "good", "great", "best", "better", "true", "free", "real",
    "human", "modern", "public", "private", "social", "moral", "ethical", "common",
    "general", "special", "optimal", "optimum", "withdrawal", "acceptance", "empathy",
    "foresight", "awareness", "persuasion", "stewardship", "healing", "listening",
    "building", "serving", "leading", "concept", "principle", "problem", "problems",
    "question", "answer", "meaning", "purpose", "vision", "dream", "goal", "test",
    "art", "craft", "back", "down", "away", "upon", "toward", "towards",
}

_ALLCAPS_EXCLUDED = {
    "THE END", "PART ONE", "PART TWO", "PART THREE", "CHAPTER ONE", "CHAPTER TWO",
    "CHAPTER THREE", "BOOK ONE", "BOOK TWO", "LOWER BANK", "UPPER BANK",
    "HIGH COURT", "THE ORDER", "THE SPEAKER", "THE LEAGUE",
}


_RUNNING_PAGE_FOOTER_RE = re.compile(
    r"(?m)^[ \t]*(?!(?:See|On|Turn|Read|Go|From|In|At|By|Compare|Refer)\b)[^\n.!?]{3,80}\s+Page\s+\d{1,4}[ \t]*\r?(?:\n|$)"
)
_ALLCAPS_HEADER_CONNECTORS = {"AND", "AS", "OF", "THE", "FOR", "TO", "IN", "ON", "OR", "NOT", "WHO", "WHAT", "HOW", "WHY", "ARE", "IS"}


def _strip_running_page_footers(text: str) -> str:
    if not text or "\n" not in text:
        return text or ""
    return _RUNNING_PAGE_FOOTER_RE.sub("", text)


def _strip_quoted_dialogue(text: str) -> str:
    """Remove direct quoted speech so narrative POV/tense reflects narration, not dialogue."""
    t = re.sub(r'[„“"][^„“”"\n]{1,600}[“”"]', " ", text)
    return t


def detect_pov_and_tense(chapter_text: str) -> Dict[str, Any]:
    """Detect narrative POV, tense, and Series III evidential cues across the chapter."""
    narration = _strip_quoted_dialogue(_strip_running_page_footers(chapter_text or ""))
    first_p = len(re.findall(r"\b(?:I|my|me|mine|myself|we|our|ours)\b", narration))
    third_p = len(re.findall(r"\b(?:he|him|his|himself|she|her|hers|herself|they|them|their|themselves)\b", narration, re.I))
    second_p = len(re.findall(r"\b(?:you|your|yours|yourself)\b", narration, re.I))

    past_markers = len(re.findall(
        r"\b(?:was|were|had|said|looked|walked|turned|stood|sat|heard|knew|felt|came|went|"
        r"took|gave|made|spoke|replied|whispered|asked|held|saw|found|opened|closed|wrote|"
        r"told|left|began|kept|ran|shook|nodded|paused|stared|stepped|pulled|pushed|struck)\b",
        narration,
        re.I,
    )) + len(re.findall(r"\b[a-z]{4,}ed\b", narration))
    present_markers = len(re.findall(
        r"\b(?:is|are|has|have|does|do|means|shows|reveals|argues|explains|becomes|remains|"
        r"moves|stands|looks|says|speaks|writes|holds|opens|walks|believes|creates|"
        r"leads|serves|wants|needs|seeks|asks|suggests|requires|responds|governs|"
        r"builds|grows|counts|matters|fails|succeeds|must|cannot)\b",
        narration,
        re.I,
    ))
    analytical_markers = len(re.findall(
        r"\b(?:therefore|however|moreover|consequently|hypothesis|monopoly|market|algorithm|"
        r"principle|evidence|analysis|strategy|economy|system|society|modern|century|"
        r"leadership|institution|institutions|servant|community|ethics|moral|purpose|responsibility)\b",
        narration,
        re.I,
    ))
    evidential_cues = bool(re.search(
        r"\b(?:apparently|allegedly|evidently|reportedly|supposedly|rumor\s+had\s+it|rumour\s+had\s+it|"
        r"had\s+apparently|had\s+evidently|must\s+have\s+\w+(?:ed|en|written|spoken|taken|given))\b",
        chapter_text or "",
        re.I,
    ))

    if first_p >= max(3, int(third_p * 1.15)):
        pov = "first_person"
    elif second_p >= max(5, first_p + third_p):
        pov = "second_person"
    else:
        pov = "third_person"

    if present_markers > past_markers * 1.15:
        tense = "present"
    else:
        tense = "past"

    if tense == "present" and analytical_markers >= 3 and pov != "first_person":
        pov_tense = "present_analytical"
    else:
        pov_tense = f"{pov}_{tense}"

    ka_screeve_map = {
        "first_person_past": "1st-person past (მე; Series II Aorist/Imperfect; Ergative -მა/-მ on transitive aorist)",
        "first_person_present": "1st-person present (მე; Series I Present)",
        "third_person_past": "3rd-person past (Series II Aorist/Imperfect; Ergative -მა/-მ; pro-drop redundant pronouns)",
        "third_person_present": "3rd-person present (Series I Present; pro-drop redundant pronouns)",
        "present_analytical": "present analytical exposition (Series I Present; concise intellectual Georgian)",
        "second_person_past": "2nd-person past (Series II Aorist/Imperfect)",
        "second_person_present": "2nd-person present (Series I Present)",
    }
    guidance = ka_screeve_map.get(pov_tense, ka_screeve_map["third_person_past"])
    if evidential_cues:
        guidance += "; Series III evidentials (თურმე + Dative -ს/მას + -ია/-ებია)"

    return {
        "pov": pov,
        "tense": tense,
        "pov_tense": pov_tense,
        "evidential_cues": evidential_cues,
        "ka_screeve_guidance": guidance,
    }


def detect_domain_and_register(chapter_text: str, book_title: str = "") -> Dict[str, Any]:
    """Classify the chapter's setting, domain(s), and literary register."""
    combined = f"{book_title or ''}\n{chapter_text or ''}".lower()
    tokens = re.findall(r"[a-z]+(?:-[a-z]+)?", combined)
    tok_counts = Counter(tokens)

    scores: Dict[str, int] = {}
    for domain, words in _DOMAIN_SIGNALS.items():
        score = 0
        for w in words:
            if " " in w:
                hits = len(re.findall(r"\b" + re.escape(w) + r"\b", combined))
                if hits:
                    score += min(6, hits * 3)
            elif w in tok_counts:
                # Cap per-word contribution at 4 so one repeated word can't hijack the domain
                score += min(4, tok_counts[w])
        if score > 0:
            scores[domain] = score

    ranked = sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))
    if ranked and ranked[0][1] >= 2:
        primary_domain = ranked[0][0]
        secondary_domain = ranked[1][0] if len(ranked) >= 2 and ranked[1][1] >= max(2, ranked[0][1] // 2) else ""
    else:
        primary_domain = "literary_narrative"
        secondary_domain = ""

    register = _DOMAIN_REGISTER_MAP.get(primary_domain, "literary_narrative")
    return {
        "domain": primary_domain,
        "secondary_domain": secondary_domain,
        "register": register,
        "domain_scores": scores,
    }


def extract_characters_and_formality(
    chapter_text: str,
    book_glossary: Any = None,
) -> Dict[str, Any]:
    """
    Extract active character roster, ALL-CAPS proper names, definite literary entities,
    and Georgian T-V formality guidance (`თქვენ` formal vs `შენ` intimate).
    """
    text = _strip_running_page_footers(chapter_text or "")
    characters: Dict[str, Dict[str, Any]] = {}

    def _upsert(name: str, formality: str = "neutral", role: str = "", weight: int = 1, allcaps: bool = False):
        clean = re.sub(r"\s+", " ", name).strip(" ,.;:!?\"'“”„")
        if not clean or len(clean) < 2:
            return
        if clean.lower() in _NAME_STOPWORDS or re.fullmatch(r"[IVXLCDM]{1,6}\.?", clean):
            return
        # Deduplicate case/title variants cleanly
        existing_key = None
        for k in characters:
            if k.lower() == clean.lower():
                existing_key = k
                break
        if existing_key is None:
            characters[clean] = {
                "name": clean,
                "mentions": weight,
                "formality": formality,
                "role": role,
                "allcaps_source": allcaps,
            }
        else:
            rec = characters[existing_key]
            rec["mentions"] += weight
            if formality != "neutral" and rec["formality"] == "neutral":
                rec["formality"] = formality
            if role and not rec["role"]:
                rec["role"] = role
            if allcaps:
                rec["allcaps_source"] = True

    # 1. ALL-CAPS proper names (e.g. "ARTHUR V. HALE", "RANSOM K. FERN")
    allcaps_names: List[str] = []
    for m in _ALLCAPS_NAME_RE.finditer(text):
        first_w = m.group(1)
        mid_i = m.group(2)
        last_w = m.group(3)
        raw = " ".join(p for p in (first_w, mid_i, last_w) if p)
        if (
            raw in _ALLCAPS_EXCLUDED
            or first_w.lower() in _NAME_STOPWORDS
            or last_w.lower() in _NAME_STOPWORDS
            or first_w in _ALLCAPS_HEADER_CONNECTORS
            or last_w in _ALLCAPS_HEADER_CONNECTORS
        ):
            continue
        if re.fullmatch(r"[IVXLCDM]+", first_w) or re.fullmatch(r"[IVXLCDM]+", last_w):
            continue
        norm = " ".join(
            tok if re.fullmatch(r"[A-Z]\.", tok) else tok.title()
            for tok in raw.split()
        )
        if norm not in allcaps_names:
            allcaps_names.append(norm)
        _upsert(norm, formality="neutral", role="proper_name", weight=3, allcaps=True)

    # 2. Titled / formal characters -> Georgian formal `თქვენ`
    for m in _FORMAL_TITLE_PATTERN.finditer(text):
        title = m.group(1).strip()
        person = m.group(2).strip()
        if person.split()[0].lower() in _NAME_STOPWORDS:
            continue
        full = f"{title} {person}"
        _upsert(full, formality="formal_tqven", role=title.lower(), weight=3)

    # 3. Formal titled definite entities ("the Speaker", "the Magistrate", "the Judge", "the Order")
    definite_entities: Dict[str, int] = {}
    for m in _DEFINITE_ENTITY_RE.finditer(text):
        ent_word = m.group(1)
        ent = f"the {ent_word}"
        definite_entities[ent] = definite_entities.get(ent, 0) + 1
    for ent, cnt in definite_entities.items():
        low_e = ent.lower()
        if low_e in ("the speaker", "the magistrate", "the judge", "the warden", "the captain"):
            _upsert(ent, formality="formal_tqven", role="titled_role", weight=cnt + 1)

    has_honorifics = bool(_FORMAL_HONORIFIC_RE.search(text))

    # 4. Intimate kin/friend relationships -> Georgian intimate `შენ`
    for m in _INTIMATE_KIN_BEFORE_RE.finditer(text):
        kin = m.group(1).lower()
        person = m.group(2).strip()
        _upsert(person, formality="intimate_shen", role=kin, weight=3)
    for m in _INTIMATE_KIN_AFTER_RE.finditer(text):
        person = m.group(1).strip()
        kin = m.group(2).lower()
        _upsert(person, formality="intimate_shen", role=kin, weight=3)

    # 5. Recurring mid-sentence proper names (2+ occurrences)
    mid_counts = Counter(
        m.group(1)
        for m in re.finditer(r"(?<=[a-z,;:]\s)([A-Z][a-z]{2,20})\b", text)
        if m.group(1).lower() not in _NAME_STOPWORDS
    )
    # Also count dialogue-attributed names ("Clara said", "Arthur asked")
    for m in re.finditer(
        r"\b([A-Z][a-z]{2,20})\s+(?:said|asked|replied|whispered|murmured|answered|nodded|smiled|sighed|cried|turned|stared|held|spoke)\b",
        text,
    ):
        nm = m.group(1)
        if nm.lower() not in _NAME_STOPWORDS:
            mid_counts[nm] += 1

    # Merge single-name mentions into existing full names if unambiguous (e.g. "Bramwell" -> "Elder Magistrate Bramwell")
    existing_names = list(characters.keys())
    for nm, cnt in mid_counts.items():
        if cnt < 2:
            continue
        matched_parent = None
        for full in existing_names:
            if nm in full.split() and full != nm:
                matched_parent = full
                break
        if matched_parent:
            characters[matched_parent]["mentions"] += cnt
        else:
            _upsert(nm, formality="neutral", role="character", weight=cnt)

    # 6. Fold book_glossary proper names into roster awareness if present in chapter
    glossary_pairs: List[Tuple[str, str]] = []
    if isinstance(book_glossary, dict):
        src_map = book_glossary.get("mappings") if isinstance(book_glossary.get("mappings"), dict) else book_glossary
        for k, v in src_map.items():
            if isinstance(k, str) and isinstance(v, str) and k not in ("title", "tone", "engine", "target_lang"):
                glossary_pairs.append((k.strip(), v.strip()))
    elif isinstance(book_glossary, list):
        for item in book_glossary:
            if isinstance(item, dict) and item.get("en") and item.get("ka"):
                glossary_pairs.append((str(item["en"]).strip(), str(item["ka"]).strip()))

    ranked_chars = sorted(
        characters.values(),
        key=lambda c: (-int(c["formality"] != "neutral"), -int(c["allcaps_source"]), -c["mentions"], c["name"]),
    )[:10]

    formal_names = [c["name"] for c in ranked_chars if c["formality"] == "formal_tqven"][:4]
    intimate_names = [
        f"{c['name']}({c['role']})" if c["role"] and c["role"] != "character" else c["name"]
        for c in ranked_chars if c["formality"] == "intimate_shen"
    ][:4]

    tv_parts: List[str] = []
    if formal_names:
        tv_parts.append("formal თქვენ: " + ", ".join(formal_names))
    elif has_honorifics:
        tv_parts.append("formal თქვენ for authority/officials")
    if intimate_names:
        tv_parts.append("intimate შენ: " + ", ".join(intimate_names))

    return {
        "characters": ranked_chars,
        "allcaps_names": allcaps_names,
        "definite_entities": sorted(definite_entities.keys()),
        "formal_names": formal_names,
        "intimate_names": intimate_names,
        "tv_guidance": "; ".join(tv_parts),
        "glossary_hits": [
            (en, ka) for en, ka in glossary_pairs
            if en and re.search(r"\b" + re.escape(en) + r"\b", text, re.I)
        ][:10],
    }


def _score_polyseme_sense(text: str, sense: Dict[str, Any], lemma: str) -> int:
    """Compute contextual co-occurrence evidence score for one sense of a polyseme."""
    if sense.get("require_title_case"):
        cap_word = lemma.capitalize()
        if not (re.search(rf"\b{cap_word}\s+[A-Z][a-z]+\b", text) or re.search(rf"\b[Tt]he\s+{cap_word}\b", text) or re.search(rf"\b{cap_word}(?:'s|s')\b", text)):
            return 0
    low = text.lower()
    score = 0
    for phrase_pat in sense.get("strong_phrases", []):
        hits = len(re.findall(phrase_pat, text, re.I))
        if hits:
            score += 5 * min(3, hits)
    if sense.get("title_case_bonus"):
        cap_word = lemma.capitalize()
        if re.search(rf"\b[Tt]he\s+{cap_word}\b", text) or re.search(rf"(?<=[a-z,;:]\s){cap_word}\b", text):
            score += int(sense["title_case_bonus"])
    tokens = set(re.findall(r"[a-z]+(?:-[a-z]+)?", low))
    for sig in sense.get("signals", []):
        if " " in sig:
            if sig in low:
                score += 2
        elif sig in tokens:
            score += 2
    return score


def disambiguate_chapter_polysemes(
    chapter_text: str,
    book_title: str = "",
    max_items: int = 14,
) -> List[Dict[str, Any]]:
    """
    Inspect all 36 polysemous lemmas across the entire chapter/page, locking the right
    Georgian word sense via local-occurrence-weighted + chapter-wide co-occurrence signals
    while detecting genuine within-chapter dual-sense contrasts (e.g. riverbank vs merchant's
    bank vault) without letting distant chapter vocabulary hijack a single-occurrence word.
    """
    text = chapter_text or ""
    if not text.strip():
        return []
    full_context = f"{book_title or ''}\n{text}"
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    if not paragraphs:
        paragraphs = [text.strip()]

    results: List[Dict[str, Any]] = []
    for lemma, entry in POLYSEME_LEXICON.items():
        pat = entry["pattern"]
        matches = re.findall(pat, text, re.I)
        if not matches:
            continue

        occ_paras = [p for p in paragraphs if re.search(pat, p, re.I)]
        if not occ_paras:
            occ_paras = paragraphs

        senses = entry["senses"]
        scored_entries: List[Tuple[int, int, int, Dict[str, Any]]] = []
        for s in senses:
            ch_sc = _score_polyseme_sense(full_context, s, lemma)
            loc_sc = sum(_score_polyseme_sense(p, s, lemma) for p in occ_paras)
            # Local occurrence paragraphs carry 3x weight so distant unrelated vocabulary
            # in other paragraphs cannot poison a single-occurrence word (e.g. "spring showers",
            # "firm capitals", "hollowed grandfather clock cases").
            combined_sc = loc_sc * 3 + ch_sc
            scored_entries.append((combined_sc, loc_sc, ch_sc, s))

        scored_entries.sort(key=lambda item: (-item[0], -item[1], -item[2]))
        best_comb, best_loc, best_ch, best_sense = scored_entries[0]
        second_comb, second_loc, second_ch, second_sense = scored_entries[1] if len(scored_entries) > 1 else (0, 0, 0, None)

        # Require meaningful contextual signal (>= 2) so we never guess blindly
        if best_ch < 2 and best_loc < 2:
            continue

        # Genuine paragraph-level dual-sense contrast detection:
        # Only mark a contrast when ANOTHER sense actually wins inside at least one
        # occurrence paragraph AND the primary sense also wins in a different paragraph!
        contrast_sense = None
        if second_sense is not None and len(occ_paras) >= 2 and second_loc >= 5:
            primary_wins = 0
            secondary_wins = 0
            for para in occ_paras:
                lb = _score_polyseme_sense(para, best_sense, lemma)
                ls = _score_polyseme_sense(para, second_sense, lemma)
                if lb >= 3 and lb > ls:
                    primary_wins += 1
                elif ls >= 5 and ls > lb:
                    secondary_wins += 1
            if primary_wins >= 1 and secondary_wins >= 1:
                contrast_sense = second_sense

        confidence = best_comb - (second_comb if contrast_sense is None else 0)
        results.append({
            "lemma": lemma,
            "occurrences": len(matches),
            "sense_id": best_sense["id"],
            "ka": best_sense["ka"],
            "label": best_sense["label"],
            "ka_stems": list(best_sense["ka_stems"]),
            "score": best_comb,
            "confidence": max(1, confidence),
            "contrast": (
                {
                    "sense_id": contrast_sense["id"],
                    "ka": contrast_sense["ka"],
                    "label": contrast_sense["label"],
                    "ka_stems": list(contrast_sense["ka_stems"]),
                }
                if contrast_sense is not None
                else None
            ),
            "competing_senses": [
                {
                    "sense_id": s["id"],
                    "ka": s["ka"],
                    "ka_stems": list(s["ka_stems"]),
                    "signals": list(s.get("signals", [])),
                    "strong_phrases": list(s.get("strong_phrases", [])),
                }
                for _, _, _, s in scored_entries[1:]
            ],
        })

    # Prioritize highest-confidence & highest-frequency polysemes while keeping brief compact
    results.sort(key=lambda r: (-int(r["contrast"] is not None), -r["score"], -r["occurrences"], r["lemma"]))
    return results[:max_items]


def format_chapter_context_brief(brief: Dict[str, Any], max_chars: int = 680) -> str:
    """
    Format a compact, deterministic ~90-token `[Chapter Context Brief]` block that stays
    byte-for-byte identical across every paragraph in the chapter for 100% Ollama KV-cache reuse.
    """
    if not brief or not isinstance(brief, dict):
        return ""
    lines: List[str] = ["[Chapter Context Brief]"]

    pov_tense = brief.get("pov_tense") or "third_person_past"
    screeve = brief.get("ka_screeve_guidance") or ""
    if screeve and brief.get("target_lang", "ka") == "ka":
        lines.append(f"POV/Tense: {pov_tense} ({screeve})")
    else:
        lines.append(f"POV/Tense: {pov_tense}")

    domain = brief.get("domain") or "literary_narrative"
    sec = brief.get("secondary_domain") or ""
    reg = brief.get("register") or "literary_narrative"
    dom_str = f"{domain}+{sec}" if sec else domain
    lines.append(f"Setting/Register: {dom_str} | {reg}")

    char_bits: List[str] = []
    allcaps = brief.get("allcaps_names") or []
    if allcaps:
        char_bits.append("Names(transliterate): " + ", ".join(allcaps[:3]))
    tv = brief.get("tv_guidance") or ""
    if tv and brief.get("target_lang", "ka") == "ka":
        char_bits.append(f"T-V {tv}")
    elif brief.get("characters"):
        names = [c["name"] for c in brief["characters"][:4] if isinstance(c, dict) and c.get("name")]
        if names:
            char_bits.append("Characters: " + ", ".join(names))
    if char_bits:
        lines.append("Roster: " + "; ".join(char_bits))

    polysemes = brief.get("polysemes") or []
    if polysemes and brief.get("target_lang", "ka") == "ka":
        sense_items: List[str] = []
        for p in polysemes[:14]:
            if p.get("contrast"):
                c = p["contrast"]
                sense_items.append(f"{p['lemma']}=>{p['ka']}({p['label']})/{c['ka']}({c['label']})")
            else:
                sense_items.append(f"{p['lemma']}=>{p['ka']}")
        if sense_items:
            lines.append("Word Senses: " + "; ".join(sense_items))

    ka_canonical_names = brief.get("ka_canonical_names") or []
    if ka_canonical_names and brief.get("source_lang") == "ka" and brief.get("target_lang") == "en":
        lines.append("Canonical Names: " + "; ".join(f"{ka}=>{en}" for ka, en in ka_canonical_names[:10]))
    char_genders = brief.get("character_genders") or {}
    if char_genders and brief.get("source_lang") == "ka" and brief.get("target_lang") == "en":
        gender_items = [f"{nm}=>{pron}" for nm, pron in list(char_genders.items())[:8]]
        lines.append("Character Genders (resolve ის/მან/მისი): " + "; ".join(gender_items))
    if brief.get("source_lang") == "ka" and brief.get("target_lang") == "en" and brief.get("evidential_cues"):
        lines.append("KA->EN Nuance: preserve Series III evidentials (თურმე => apparently/evidently/it turned out) and natural idiomatic English.")

    dom_glossary_hits = brief.get("domain_glossary_hits") or []
    if dom_glossary_hits and brief.get("target_lang", "ka") == "ka" and domain in NONFICTION_DOMAIN_GLOSSARY:
        lines.append("Domain Terms: " + "; ".join(f"{en}=>{ka}" for en, ka in dom_glossary_hits[:10]))

    lines.append("[/Chapter Context Brief]")
    rendered = "\n".join(lines)
    if len(rendered) > max_chars:
        # Trim Word Senses gracefully before cutting mid-token
        trimmed = rendered[: max_chars - len("\n[/Chapter Context Brief]")].rstrip(" ;,\n")
        rendered = trimmed + "\n[/Chapter Context Brief]"
    return rendered


# ---------------------------------------------------------------------------
# Georgian Character Gender Roster (for KA -> EN genderless pronoun resolution)
# ---------------------------------------------------------------------------
_KA_GENDER_PATTERNS: List[Tuple[str, str, re.Pattern]] = [
    # Female Georgian names & kinship/role terms -> she/her
    ("ნინო", "she/her", re.compile(r"(?<![\u10A0-\u10FF])ნინო(?:მ|ს|სი|სთან|სთვის|ზე|ც|ვ)?(?![ა-ჰ])")),
    ("თამარ", "she/her", re.compile(r"(?<![\u10A0-\u10FF])თამარ(?:ი|მა|ს|ის|თან|ისთვის|ზე|ც|ო)?(?![ა-ჰ])")),
    ("მარიამ", "she/her", re.compile(r"(?<![\u10A0-\u10FF])მარიამ(?:ი|მა|ს|ის|თან|ისთვის|ზე|ც)?(?![ა-ჰ])")),
    ("ეკა", "she/her", re.compile(r"(?<![\u10A0-\u10FF])ეკა(?:მ|ს|სი|სთან|სთვის|ზე|ც)?(?![ა-ჰ])")),
    ("ეკატერინე", "she/her", re.compile(r"(?<![\u10A0-\u10FF])ეკატერინე(?:მ|ს|სი|სთან|ზე|ც)?(?![ა-ჰ])")),
    ("ანა", "she/her", re.compile(r"(?<![\u10A0-\u10FF])ანა(?:მ|ს|სი|სთან|სთვის|ზე|ც)?(?![ა-ჰ])")),
    ("ქეთევან", "she/her", re.compile(r"(?<![\u10A0-\u10FF])ქეთევან(?:ი|მა|ს|ის|თან|ზე|ც)?(?![ა-ჰ])")),
    ("ქეთი", "she/her", re.compile(r"(?<![\u10A0-\u10FF])ქეთი(?:მ|ს|სი|სთან|ზე|ც)?(?![ა-ჰ])")),
    ("მაია", "she/her", re.compile(r"(?<![\u10A0-\u10FF])მაია(?:მ|ს|სი|სთან|ზე|ც)?(?![ა-ჰ])")),
    ("ელენე", "she/her", re.compile(r"(?<![\u10A0-\u10FF])ელენე(?:მ|ს|სი|სთან|ზე|ც)?(?![ა-ჰ])")),
    ("სოფო", "she/her", re.compile(r"(?<![\u10A0-\u10FF])სოფო(?:მ|ს|სი|სთან|ზე|ც)?(?![ა-ჰ])")),
    ("ნათია", "she/her", re.compile(r"(?<![\u10A0-\u10FF])ნათია(?:მ|ს|სი|სთან|ზე|ც)?(?![ა-ჰ])")),
    ("სალომე", "she/her", re.compile(r"(?<![\u10A0-\u10FF])სალომე(?:მ|ს|სი|სთან|ზე|ც)?(?![ა-ჰ])")),
    ("თინათინ", "she/her", re.compile(r"(?<![\u10A0-\u10FF])თინათინ(?:ი|მა|ს|ის|თან|ზე|ც)?(?![ა-ჰ])")),
    ("ნესტან", "she/her", re.compile(r"(?<![\u10A0-\u10FF])ნესტან(?:ი|მა|ს|ის|თან|ზე|ც)?(?![ა-ჰ])")),
    ("დედა", "she/her", re.compile(r"(?<![\u10A0-\u10FF])დედა(?:მ|ს|ჩემი|ჩემმა|ჩემს|მისი|მისმა|შენი|სთან|ც)?(?![ა-ჰ])")),
    ("ბებია", "she/her", re.compile(r"(?<![\u10A0-\u10FF])ბებია(?:მ|ს|ჩემი|ჩემმა|ჩემს|მისი|სთან|ც)?(?![ა-ჰ])")),
    ("გოგონა", "she/her", re.compile(r"(?<![\u10A0-\u10FF])გოგონა(?:მ|ს|სი|სთან|ზე|ც)?(?![ა-ჰ])")),
    ("დედოფალი", "she/her", re.compile(r"(?<![\u10A0-\u10FF])დედოფ(?:ალი|ალმა|ალს|ლის|ალთან|ალო)(?![ა-ჰ])")),
    # Male Georgian names & kinship/role terms -> he/him
    ("გიორგი", "he/him", re.compile(r"(?<![\u10A0-\u10FF])გიორგი(?:მ|ს|სი|სთან|სთვის|ზე|ც)?(?![ა-ჰ])")),
    ("დავით", "he/him", re.compile(r"(?<![\u10A0-\u10FF])დავით(?:ი|მა|ს|ის|თან|ისთვის|ზე|ც)?(?![ა-ჰ])")),
    ("ირაკლი", "he/him", re.compile(r"(?<![\u10A0-\u10FF])ირაკლი(?:მ|ს|სი|სთან|ზე|ც)?(?![ა-ჰ])")),
    ("ლევან", "he/him", re.compile(r"(?<![\u10A0-\u10FF])ლევან(?:ი|მა|ს|ის|თან|ზე|ც)?(?![ა-ჰ])")),
    ("ნიკა", "he/him", re.compile(r"(?<![\u10A0-\u10FF])ნიკა(?:მ|ს|სი|სთან|ზე|ც)?(?![ა-ჰ])")),
    ("ნიკოლოზ", "he/him", re.compile(r"(?<![\u10A0-\u10FF])ნიკოლოზ(?:ი|მა|ს|ის|თან|ზე|ც)?(?![ა-ჰ])")),
    ("ალექსანდრე", "he/him", re.compile(r"(?<![\u10A0-\u10FF])ალექსანდრე(?:მ|ს|სი|სთან|ზე|ც)?(?![ა-ჰ])")),
    ("ლუკა", "he/him", re.compile(r"(?<![\u10A0-\u10FF])ლუკა(?:მ|ს|სი|სთან|ზე|ც)?(?![ა-ჰ])")),
    ("ზურაბ", "he/him", re.compile(r"(?<![\u10A0-\u10FF])ზურაბ(?:ი|მა|ს|ის|თან|ზე|ც)?(?![ა-ჰ])")),
    ("მიხეილ", "he/him", re.compile(r"(?<![\u10A0-\u10FF])მიხეილ(?:ი|მა|ს|ის|თან|ზე|ც)?(?![ა-ჰ])")),
    ("ილია", "he/him", re.compile(r"(?<![\u10A0-\u10FF])ილია(?:მ|ს|სი|სთან|ზე|ც)?(?![ა-ჰ])")),
    ("შოთა", "he/him", re.compile(r"(?<![\u10A0-\u10FF])შოთა(?:მ|ს|სი|სთან|ზე|ც)?(?![ა-ჰ])")),
    ("ავთანდილ", "he/him", re.compile(r"(?<![\u10A0-\u10FF])ავთანდილ(?:ი|მა|ს|ის|თან|ზე|ც)?(?![ა-ჰ])")),
    ("ტარიელ", "he/him", re.compile(r"(?<![\u10A0-\u10FF])ტარიელ(?:ი|მა|ს|ის|თან|ზე|ც)?(?![ა-ჰ])")),
    ("მამა", "he/him", re.compile(r"(?<![\u10A0-\u10FF])მამა(?:მ|ს|ჩემი|ჩემმა|ჩემს|მისი|მისმა|შენი|სთან|ც)?(?![ა-ჰ])")),
    ("პაპა", "he/him", re.compile(r"(?<![\u10A0-\u10FF])პაპა(?:მ|ს|ჩემი|ჩემმა|ჩემს|მისი|სთან|ც)?(?![ა-ჰ])")),
    ("ბაბუა", "he/him", re.compile(r"(?<![\u10A0-\u10FF])ბაბუა(?:მ|ს|ჩემი|ჩემმა|ჩემს|მისი|სთან|ც)?(?![ა-ჰ])")),
    ("მეფე", "he/him", re.compile(r"(?<![\u10A0-\u10FF])მეფე(?:მ|ს|სი|სთან|ო|ც)?(?![ა-ჰ])")),
]


def detect_georgian_character_genders(chapter_text: str) -> Dict[str, str]:
    """
    Detect Georgian character names and gendered kinship/title terms in KA text so KA -> EN
    translation resolves genderless Georgian pronouns (`ის`/`მან`/`მისი`) into accurate
    English pronouns (`she/her` vs `he/him`).
    """
    text = chapter_text or ""
    if not text or not re.search(r"[\u10A0-\u10FF]", text):
        return {}
    found: List[Tuple[int, str, str]] = []
    for label, pronoun, pat in _KA_GENDER_PATTERNS:
        m = pat.search(text)
        if m:
            found.append((m.start(), label, pronoun))
    found.sort(key=lambda item: item[0])
    out: Dict[str, str] = {}
    for _pos, label, pronoun in found[:10]:
        out[label] = pronoun
    return out


def build_chapter_context_brief(
    chapter_text: str,
    source_lang: str = "en",
    target_lang: str = "ka",
    book_title: str = "",
    book_glossary: Any = None,
) -> Dict[str, Any]:
    """
    Analyze the ENTIRE page or chapter BEFORE translating paragraph 1 and return a
    structured discourse context object + compact KV-cacheable `brief_text`.
    """
    text = (chapter_text or "").strip()
    src = (source_lang or "en").strip().lower()[:2]
    tgt = (target_lang or "ka").strip().lower()[:2]

    if not text:
        empty = {
            "version": CHAPTER_CONTEXT_VERSION,
            "source_lang": src,
            "target_lang": tgt,
            "book_title": book_title or "",
            "pov": "third_person",
            "tense": "past",
            "pov_tense": "third_person_past",
            "evidential_cues": False,
            "ka_screeve_guidance": "",
            "domain": "literary_narrative",
            "secondary_domain": "",
            "register": "literary_narrative",
            "characters": [],
            "allcaps_names": [],
            "definite_entities": [],
            "formal_names": [],
            "intimate_names": [],
            "tv_guidance": "",
            "polysemes": [],
            "character_genders": {},
            "brief_text": "",
        }
        return empty

    pov_info = detect_pov_and_tense(text)
    dom_info = detect_domain_and_register(text, book_title=book_title)
    char_info = extract_characters_and_formality(text, book_glossary=book_glossary)
    polysemes = disambiguate_chapter_polysemes(text, book_title=book_title) if src == "en" else []
    ka_canonical_names: List[Tuple[str, str]] = []
    character_genders: Dict[str, str] = {}
    if src == "ka":
        character_genders = detect_georgian_character_genders(text)
        _ka_evidential = bool(re.search(r"(?<![\u10A0-\u10FF])(?:თურმე|ალბათ|როგორც\s+ჩანს|თითქოს)(?![ა-ჰ])", text))
        _ka_first_p = len(re.findall(r"(?<![\u10A0-\u10FF])(?:მე|ჩემი|ჩემს|ჩვენ|ჩვენი)(?![ა-ჰ])", text))
        if _ka_first_p >= 2:
            pov_info["pov"] = "first_person"
            pov_info["pov_tense"] = f"first_person_{pov_info['tense']}"
        if _ka_evidential:
            pov_info["evidential_cues"] = True
        _ka_domain_map = [
            ("medical_science", "scientific_medical", ("პაციენტ", "უჯრედ", "სისხლძარღვ", "კლინიკ", "ექიმ", "შტამ", "დიაგნოზ", "ვირუს", "საავადმყოფ")),
            ("legal_courtroom", "formal_legal_dramatic", ("სასამართლო", "მოსამართლ", "განაჩენ", "ბრალდებ", "პროკურორ", "ადვოკატ", "საკან")),
            ("leadership_ethics_essay", "philosophical_essay", ("ლიდერ", "მსახურ", "ინსტიტუტ", "საზოგადოებ", "წინდახედულებ", "თანაგრძნობ", "პასუხისმგებლობ", "ეთიკ", "მორალ", "ნდობ")),
            ("historical_diplomatic", "historical_diplomatic", ("მეფე", "სამეფო", "დედოფალ", "ტახტ", "ელჩ", "ზავ", "ქვეშევრდომ", "თავად", "სვეტიცხოველ", "მცხეთ")),
            ("financial_nonfiction", "analytical_nonfiction", ("კაპიტალ", "აქციებ", "მარჟ", "ბაზარ", "ბანკ", "ინვესტიცი", "შემოსავალ", "ბიუჯეტ")),
        ]
        for dom_k, reg_k, stems in _ka_domain_map:
            hits = sum(1 for st in stems if st in text)
            if hits >= 2:
                dom_info["domain"] = dom_k
                dom_info["register"] = reg_k
                break
        _ka_famous = [
            ("თბილის", "თბილისი", "Tbilisi"),
            ("მცხეთ", "მცხეთა", "Mtskheta"),
            ("სვანეთ", "სვანეთი", "Svaneti"),
            ("სვეტიცხოველ", "სვეტიცხოველი", "Svetitskhoveli"),
            ("ვაჟა-ფშაველ", "ვაჟა-ფშაველა", "Vazha-Pshavela"),
            ("ვაჟა ფშაველ", "ვაჟა-ფშაველა", "Vazha-Pshavela"),
            ("რუსთაველ", "რუსთაველი", "Rustaveli"),
            ("ქუთაის", "ქუთაისი", "Kutaisi"),
            ("ბათუმ", "ბათუმი", "Batumi"),
            ("კახეთ", "კახეთი", "Kakheti"),
            ("ყაზბეგ", "ყაზბეგი", "Kazbegi"),
            ("თუშეთ", "თუშეთი", "Tusheti"),
            ("ხევსურეთ", "ხევსურეთი", "Khevsureti"),
            ("ფიროსმან", "ფიროსმანი", "Pirosmani"),
            ("ჭავჭავაძ", "ილია ჭავჭავაძე", "Ilia Chavchavadze"),
            ("საქართველო", "საქართველო", "Georgia"),
        ]
        seen_en = set()
        for stem, ka_lbl, en_lbl in _ka_famous:
            if stem in text and en_lbl not in seen_en:
                ka_canonical_names.append((ka_lbl, en_lbl))
                seen_en.add(en_lbl)

    dom_glossary_hits: List[Tuple[str, str]] = []
    if src == "en" and tgt == "ka":
        seen_dom_terms = set()
        for dom_key in (dom_info["domain"], dom_info["secondary_domain"]):
            g_map = NONFICTION_DOMAIN_GLOSSARY.get(dom_key)
            if not g_map:
                continue
            for en_t, ka_t in sorted(g_map.items(), key=lambda kv: (-len(kv[0]), kv[0])):
                if en_t in seen_dom_terms:
                    continue
                if en_t.endswith("y") and len(en_t) >= 3 and en_t[-2] not in "aeiou":
                    en_pat = r"\b" + re.escape(en_t[:-1]) + r"(?:y|ies)\b"
                else:
                    en_pat = r"\b" + re.escape(en_t) + r"(?:s|es)?\b"
                if re.search(en_pat, text, re.I):
                    dom_glossary_hits.append((en_t, ka_t))
                    seen_dom_terms.add(en_t)

    brief: Dict[str, Any] = {
        "version": CHAPTER_CONTEXT_VERSION,
        "source_lang": src,
        "target_lang": tgt,
        "book_title": book_title or "",
        "pov": pov_info["pov"],
        "tense": pov_info["tense"],
        "pov_tense": pov_info["pov_tense"],
        "evidential_cues": pov_info["evidential_cues"],
        "ka_screeve_guidance": pov_info["ka_screeve_guidance"],
        "domain": dom_info["domain"],
        "secondary_domain": dom_info["secondary_domain"],
        "register": dom_info["register"],
        "characters": char_info["characters"],
        "allcaps_names": char_info["allcaps_names"],
        "definite_entities": char_info["definite_entities"],
        "formal_names": char_info["formal_names"],
        "intimate_names": char_info["intimate_names"],
        "tv_guidance": char_info["tv_guidance"],
        "glossary_hits": char_info["glossary_hits"],
        "domain_glossary_hits": dom_glossary_hits,
        "polysemes": polysemes,
        "ka_canonical_names": ka_canonical_names,
        "character_genders": character_genders,
    }
    brief["brief_text"] = format_chapter_context_brief(brief)
    return brief


# ---------------------------------------------------------------------------
# 3. Rolling Bilingual Anchor Window (RollingDiscourseMemory)
# ---------------------------------------------------------------------------
class RollingDiscourseMemory:
    """
    Maintains a bounded bilingual sliding window of previously accepted (source, translation)
    paragraphs across a chapter so pronouns, tense, Georgian T-V formality (`შენ`/`თქვენ`),
    and lexical choices lock seamlessly across paragraph boundaries.
    """

    def __init__(self, source_lang: str = "en", target_lang: str = "ka", window_size: int = 2):
        self.source_lang = (source_lang or "en").strip().lower()[:2]
        self.target_lang = (target_lang or "ka").strip().lower()[:2]
        self.window_size = max(1, int(window_size))
        self._pairs: List[Tuple[str, str]] = []

    def record(self, source_para: str, translated_para: str) -> None:
        src = (source_para or "").strip()
        tgt = (translated_para or "").strip()
        if not src or not tgt:
            return
        # Skip standalone Roman headings so the anchor stays rich prose
        if re.fullmatch(r"[IVXLCDM]{1,6}\.?", src):
            return
        self._pairs.append((src, tgt))
        if len(self._pairs) > self.window_size:
            self._pairs = self._pairs[-self.window_size :]

    def get_last_pair(self) -> Optional[Tuple[str, str]]:
        return self._pairs[-1] if self._pairs else None

    def get_history(self) -> List[Tuple[str, str]]:
        return list(self._pairs)

    def reset(self) -> None:
        self._pairs.clear()

    @staticmethod
    def _trim_tail(text: str, max_chars: int) -> str:
        t = re.sub(r"\s+", " ", (text or "").strip())
        if len(t) <= max_chars:
            return t
        cut = t[-max_chars:]
        # Snap cleanly forward to first word boundary so we never start mid-word
        space_idx = cut.find(" ")
        if 0 < space_idx < len(cut) // 2:
            cut = cut[space_idx + 1 :]
        return "…" + cut.strip()

    def format_anchor(self, max_src_chars: int = 220, max_tgt_chars: int = 260) -> str:
        if not self._pairs:
            return ""
        src_prev, tgt_prev = self._pairs[-1]
        src_label = self.source_lang.upper()
        tgt_label = self.target_lang.upper()
        src_snip = self._trim_tail(src_prev, max_src_chars)
        tgt_snip = self._trim_tail(tgt_prev, max_tgt_chars)
        return (
            f"[Previous {src_label} -> {tgt_label} Anchor — reference only, do NOT translate or repeat]:\n"
            f"{src_label}: {src_snip}\n"
            f"{tgt_label}: {tgt_snip}"
        )


_BRIEF_BLOCK_RE = re.compile(
    r"\[Chapter Context Brief\][\s\S]*?\[/Chapter Context Brief\]",
    re.IGNORECASE,
)


def split_chapter_brief_and_anchor(context_before: str) -> Tuple[str, str]:
    """
    If a client embedded `[Chapter Context Brief]...[/Chapter Context Brief]` inside
    `context_before`, hoist it cleanly into a separate KV-cacheable brief string and
    return `(chapter_brief_text, remaining_before_context)`.
    """
    raw = (context_before or "").strip()
    if not raw:
        return "", ""
    m = _BRIEF_BLOCK_RE.search(raw)
    if not m:
        return "", raw
    brief_text = m.group(0).strip()
    rest = (raw[: m.start()] + "\n" + raw[m.end() :]).strip()
    return brief_text, rest


# ---------------------------------------------------------------------------
# 4. Post-Chapter Terminology & Entity Cohesion Auditor + Safe Auto-Unification
# ---------------------------------------------------------------------------
def _extract_ka_stem(ka_word: str) -> str:
    w = (ka_word or "").strip()
    if len(w) >= 5 and w[-1] in "იაეოუ":
        return w[:-1]
    return w


def _normalize_glossary_pairs(book_glossary: Any) -> List[Tuple[str, str]]:
    pairs: List[Tuple[str, str]] = []
    if isinstance(book_glossary, dict):
        src_map = book_glossary.get("mappings") if isinstance(book_glossary.get("mappings"), dict) else book_glossary
        for k, v in src_map.items():
            if isinstance(k, str) and isinstance(v, str) and len(k.strip()) >= 2 and len(v.strip()) >= 2:
                if k not in ("title", "tone", "engine", "target_lang"):
                    pairs.append((k.strip(), v.strip()))
    elif isinstance(book_glossary, list):
        for item in book_glossary:
            if isinstance(item, dict) and item.get("en") and item.get("ka"):
                pairs.append((str(item["en"]).strip(), str(item["ka"]).strip()))
    return pairs


def _stem_in_text(stem: str, text: str) -> bool:
    """Word-start-bounded Georgian stem check so short stems like 'დენ' NEVER match inside 'ორდენის' or 'ტენდენციის'."""
    if not stem or not text:
        return False
    return bool(re.search(r"(?<![ა-ჰ])" + re.escape(stem), text))


# ---------------------------------------------------------------------------
# 4b. Deterministic Cross-Chapter Bilingual Entity & Compound-Term Lock Engine
# ---------------------------------------------------------------------------
_ENTITY_EXTRACT_STOPWORDS = frozenset({
    "the", "this", "that", "these", "those", "there", "their", "they", "them", "then",
    "when", "where", "what", "which", "while", "with", "without", "within", "would",
    "could", "should", "about", "above", "after", "again", "against", "almost", "along",
    "already", "also", "although", "always", "among", "another", "because", "before",
    "behind", "below", "between", "beyond", "chapter", "section", "part", "book",
    "prologue", "epilogue", "introduction", "preface", "foreword", "conclusion", "page",
    "however", "therefore", "moreover", "furthermore", "meanwhile", "instead", "perhaps",
    "every", "everyone", "everything", "nothing", "something", "someone", "anyone",
    "first", "second", "third", "many", "most", "much", "more", "some", "such", "only",
    "other", "others", "even", "still", "never", "ever", "just", "very", "here", "from",
    "into", "onto", "over", "under", "through", "during", "until", "since", "though",
    "once", "later", "soon", "suddenly", "finally", "eventually", "yet", "but", "and",
    "for", "nor", "not", "all", "both", "each", "few", "her", "his", "its", "our",
    "she", "him", "you", "your", "who", "whom", "whose", "why", "how", "one", "two",
    "three", "four", "five", "six", "seven", "eight", "nine", "ten", "next", "last",
    "new", "old", "great", "little", "long", "good", "high", "small", "large", "dark",
    "light", "cold", "warm", "deep", "true", "full", "free", "open", "early", "late",
    "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday",
    "january", "february", "march", "april", "june", "july", "august", "september",
    "october", "november", "december", "king", "queen", "lord", "lady", "master",
    "captain", "doctor", "professor", "father", "mother", "brother", "sister",
    "morning", "evening", "night", "winter", "spring", "summer", "autumn",
})

_KA_COMMON_NON_ENTITY_WORDS = frozenset({
    "და", "რომ", "არის", "იყო", "იყვნენ", "მაგრამ", "თუმცა", "რადგან", "ხოლო", "როცა",
    "როდესაც", "სადაც", "ვინც", "რაც", "რომელიც", "რომელმაც", "რომელსაც", "მისი",
    "თავისი", "თავის", "მათი", "ჩემი", "შენი", "ჩვენი", "თქვენი", "ყველა", "ყველას",
    "ერთი", "ორი", "სამი", "მეორე", "პირველი", "შემდეგ", "ბოლოს", "უკვე", "ისევ",
    "კვლავ", "მხოლოდ", "ძალიან", "უფრო", "სწორედ", "თითქმის", "ალბათ", "თურმე",
    "უთხრა", "თქვა", "ჰკითხა", "უპასუხა", "გაიგო", "დაინახა", "მიხვდა", "ფიქრობდა",
    "იცოდა", "შეძლო", "დაიწყო", "გააგრძელა", "წავიდა", "მოვიდა", "დაბრუნდა",
    "შევიდა", "გავიდა", "დადგა", "დაჯდა", "იდგა", "იჯდა", "ჰქონდა", "აქვს", "ჰყავს",
    "ჰყავდა", "სურდა", "უნდა", "შეიძლება", "ადამიანი", "ხალხი", "ქალაქი", "სახლი",
    "დრო", "დღე", "ღამე", "დილით", "საღამოს", "წელი", "გზა", "ხელი", "თვალი",
    "გული", "სული", "სიტყვა", "საქმე", "წიგნი", "სამყარო", "ქვეყანა", "ცხოვრება",
})

_EN_COMPOUND_PREFIX_KA_STEMS: Dict[str, Tuple[str, ...]] = {
    "glass": ("შუშ", "მინ", "ბროლ"),
    "crystal": ("ბროლ", "კრისტალ", "შუშ"),
    "star": ("ვარსკვლავ",),
    "sun": ("მზ",),
    "moon": ("მთვარ",),
    "shadow": ("ჩრდილ",),
    "night": ("ღამ",),
    "light": ("სინათლ", "ნათელ", "შუქ"),
    "dark": ("ბნელ", "სიბნელ"),
    "fire": ("ცეცხლ",),
    "flame": ("ალ", "ცეცხლ"),
    "frost": ("ყინულ", "სუსხ", "თრთვილ"),
    "ice": ("ყინულ",),
    "storm": ("ქარიშხალ", "ქარიშხლ", "შტორმ", "გრიგალ"),
    "wind": ("ქარ",),
    "stone": ("ქვ",),
    "iron": ("რკინ",),
    "steel": ("ფოლად",),
    "silver": ("ვერცხლ",),
    "gold": ("ოქრო",),
    "golden": ("ოქრო",),
    "bronze": ("ბრინჯაო",),
    "copper": ("სპილენძ",),
    "brass": ("თითბრ", "სპილენძ"),
    "blood": ("სისხლ",),
    "soul": ("სულ",),
    "spirit": ("სულ",),
    "dream": ("სიზმარ", "სიზმრ", "ოცნებ"),
    "mind": ("გონებ", "აზრ"),
    "ash": ("ფერფლ",),
    "ashen": ("ფერფლ", "ნაცრ"),
    "void": ("სიცარიელ",),
    "time": ("დრო",),
    "clock": ("საათ",),
    "clockwork": ("საათ", "მექანიზმ"),
    "sky": ("ც", "ზეც"),
    "sea": ("ზღვ",),
    "river": ("მდინარ",),
    "mountain": ("მთ",),
    "forest": ("ტყ",),
    "amber": ("ქარვ",),
    "crimson": ("ალისფერ", "მეწამულ"),
    "obsidian": ("ობსიდიან",),
    "emerald": ("ზურმუხტ",),
    "sapphire": ("საფირონ",),
    "ruby": ("ლალ",),
    "silk": ("აბრეშუმ",),
    "velvet": ("ხავერდ",),
    "truth": ("ჭეშმარიტებ", "სიმართლ"),
    "lore": ("ცოდნ", "სიბრძნ", "გადმოცემ"),
    "oath": ("ფიც",),
    "spell": ("შელოცვ", "ჯადო"),
    "gate": ("კარიბჭ", "ჭიშკარ"),
    "book": ("წიგნ",),
    "chronicle": ("ქრონიკ", "მატიან"),
}

_EN_COMPOUND_HEAD_KA_STEMS: Dict[str, Tuple[str, ...]] = {
    "weaver": ("მქსოვ", "ქსოვ", "მეფეიქრ", "ფეიქარ", "ფეიქრ", "მწარმოებ", "ხელოსან", "ხელოსნ", "ოსტატ"),
    "keeper": ("მცველ", "დამცველ", "შემნახველ", "მფარველ"),
    "maker": ("მკეთებელ", "მწარმოებელ", "ოსტატ", "შემქმნელ", "ხელოსან", "ხელოსნ"),
    "smith": ("მჭედელ", "მჭედლ"),
    "wright": ("ოსტატ", "მშენებელ", "ხელოსან", "ხელოსნ"),
    "forge": ("სამჭედლო", "ქურ", "სახელოსნო"),
    "spire": ("შპილ", "კოშკ", "წვეტ"),
    "tower": ("კოშკ",),
    "citadel": ("ციტადელ", "ციხესიმაგრ"),
    "gate": ("კარიბჭ", "ჭიშკარ"),
    "bridge": ("ხიდ",),
    "crown": ("გვირგვინ",),
    "blade": ("მახვილ", "ხმალ", "ხმლ", "პირ"),
    "sword": ("ხმალ", "ხმლ", "მახვილ"),
    "guild": ("გილდი", "ამქარ", "ამქრ"),
    "order": ("ორდენ",),
    "vale": ("ხეობ", "ველ"),
    "valley": ("ხეობ", "ველ"),
    "haven": ("ნავსაყუდელ", "თავშესაფარ", "თავშესაფრ"),
    "walker": ("მავალ", "მსვლელ", "მგზავრ"),
    "runner": ("მორბენალ", "მსრბოლ"),
    "caller": ("მომხმობ", "მხმობელ"),
    "singer": ("მომღერალ", "მგალობელ"),
    "speaker": ("მომხსენებელ", "მთქმელ", "მქადაგებელ"),
    "binder": ("მკვრელ", "შემკვრელ", "ამკინძავ"),
    "breaker": ("გამტეხ", "დამრღვევ", "მმუსვრელ"),
    "seeker": ("მაძიებელ",),
    "hunter": ("მონადირ",),
    "guard": ("მცველ", "გუშაგ"),
    "warden": ("მცველ", "ზედამხედველ", "გუშაგ"),
    "master": ("ოსტატ", "მბრძანებელ", "ბატონ"),
    "lord": ("მბრძანებელ", "ბატონ", "უფალ"),
    "heart": ("გულ",),
    "born": ("შობილ",),
    "bound": ("შეკრულ", "მიჯაჭვულ"),
    "shaper": ("მძერწავ", "შემქმნელ", "ოსტატ"),
    "mender": ("შემკეთებელ", "მკურნალ"),
    "crafter": ("ოსტატ", "ხელოსან", "ხელოსნ", "შემქმნელ"),
    "weaver's": ("მქსოვ", "ქსოვ", "მეფეიქრ", "ფეიქარ", "ფეიქრ", "მწარმოებ", "ხელოსან", "ხელოსნ", "ოსტატ"),
}

_KA_CASE_SUFFIX_TAGS: Tuple[Tuple[str, str], ...] = (
    ("ებისთვის", "pl_for"),
    ("ებიდან", "pl_from"),
    ("ებთან", "pl_with"),
    ("ებამდე", "pl_to"),
    ("ებში", "pl_in"),
    ("ებზე", "pl_on"),
    ("ებმა", "pl_erg"),
    ("ების", "pl_gen"),
    ("ებით", "pl_ins"),
    ("ებს", "pl_dat"),
    ("ები", "pl_nom"),
    ("ისთვის", "for"),
    ("ისკენ", "toward"),
    ("იდან", "from"),
    ("სთვის", "for"),
    ("სთან", "with"),
    ("ამდე", "to"),
    ("დან", "from"),
    ("თან", "with"),
    ("ში", "in"),
    ("ზე", "on"),
    ("მა", "erg"),
    ("ის", "gen"),
    ("ით", "ins"),
    ("თი", "ins"),
    ("ად", "adv"),
    ("ს", "dat"),
    ("ი", "nom"),
)


def _strip_ka_case_suffix(word: str) -> Tuple[str, str]:
    """Return `(stem, case_tag)` for a Georgian inflected word."""
    w = (word or "").strip()
    if len(w) < 3:
        return w, "nom"
    for suf, tag in _KA_CASE_SUFFIX_TAGS:
        if w.endswith(suf) and len(w) - len(suf) >= 2:
            return w[: -len(suf)], tag
    if w.endswith("მ") and len(w) >= 4 and w[-2] in "აეოუ":
        return w[:-1], "erg"
    return w, "nom"


def _normalize_ka_word_to_nominative(word: str) -> str:
    """Normalize an inflected Georgian noun/name to clean Nominative citation form."""
    w = (word or "").strip()
    if len(w) < 3:
        return w
    # Vowel-stem ergative/dative/postpositional (e.g. აურელიამ -> აურელია, ქსოვას -> ქსოვა, ლეომ -> ლეო)
    for suf in ("სთვის", "სთან", "დან", "ში", "ზე", "თი", "მ", "ს"):
        if w.endswith(suf) and len(w) - len(suf) >= 3 and w[-len(suf) - 1] in "აეოუ":
            return w[: -len(suf)]
    stem, tag = _strip_ka_case_suffix(w)
    if tag == "nom":
        return w
    if stem and stem[-1] in "აეოუ":
        return stem
    return stem + "ი" if stem else w


def _inflect_georgian_lemma(canonical_lemma: str, case_tag: str) -> str:
    """Inflect the final word of a canonical Georgian nominative phrase to match `case_tag`."""
    clean = (canonical_lemma or "").strip()
    if not clean:
        return ""
    parts = clean.split()
    prefix = " ".join(parts[:-1])
    last = parts[-1]
    tag = case_tag or "nom"

    if last.endswith("ი") and len(last) >= 3:
        stem = last[:-1]
        table = {
            "nom": stem + "ი",
            "erg": stem + "მა",
            "dat": stem + "ს",
            "gen": stem + "ის",
            "ins": stem + "ით",
            "adv": stem + "ად",
            "in": stem + "ში",
            "on": stem + "ზე",
            "with": stem + "თან",
            "from": stem + "იდან",
            "for": stem + "ისთვის",
            "toward": stem + "ისკენ",
            "to": stem + "ამდე",
            "pl_nom": stem + "ები",
            "pl_erg": stem + "ებმა",
            "pl_dat": stem + "ებს",
            "pl_gen": stem + "ების",
            "pl_ins": stem + "ებით",
            "pl_in": stem + "ებში",
            "pl_on": stem + "ებზე",
            "pl_with": stem + "ებთან",
            "pl_from": stem + "ებიდან",
            "pl_for": stem + "ებისთვის",
            "pl_to": stem + "ებამდე",
        }
        inflected = table.get(tag, last)
    elif last.endswith("ა") and len(last) >= 3:
        trunc = last[:-1]
        table = {
            "nom": last,
            "erg": last + "მ",
            "dat": last + "ს",
            "gen": trunc + "ის",
            "ins": trunc + "ით",
            "adv": last + "დ",
            "in": last + "ში",
            "on": last + "ზე",
            "with": last + "სთან",
            "from": trunc + "იდან",
            "for": trunc + "ისთვის",
            "toward": trunc + "ისკენ",
            "to": last + "მდე",
            "pl_nom": trunc + "ები",
            "pl_erg": trunc + "ებმა",
            "pl_dat": trunc + "ებს",
            "pl_gen": trunc + "ების",
            "pl_ins": trunc + "ებით",
            "pl_in": trunc + "ებში",
            "pl_on": trunc + "ებზე",
            "pl_with": trunc + "ებთან",
            "pl_from": trunc + "ებიდან",
            "pl_for": trunc + "ებისთვის",
            "pl_to": trunc + "ებამდე",
        }
        inflected = table.get(tag, last)
    elif last and last[-1] in "ეოუ":
        table = {
            "nom": last,
            "erg": last + "მ",
            "dat": last + "ს",
            "gen": last + "ს",
            "ins": last + "თი",
            "adv": last + "დ",
            "in": last + "ში",
            "on": last + "ზე",
            "with": last + "სთან",
            "from": last + "დან",
            "for": last + "სთვის",
            "toward": last + "სკენ",
            "to": last + "მდე",
            "pl_nom": last + "ები",
            "pl_erg": last + "ებმა",
            "pl_dat": last + "ებს",
            "pl_gen": last + "ების",
            "pl_ins": last + "ებით",
            "pl_in": last + "ებში",
            "pl_on": last + "ებზე",
            "pl_with": last + "ებთან",
            "pl_from": last + "ებიდან",
            "pl_for": last + "ებისთვის",
            "pl_to": last + "ებამდე",
        }
        inflected = table.get(tag, last)
    else:
        stem = last
        table = {
            "nom": stem,
            "erg": stem + "მა",
            "dat": stem + "ს",
            "gen": stem + "ის",
            "ins": stem + "ით",
            "adv": stem + "ად",
            "in": stem + "ში",
            "on": stem + "ზე",
            "with": stem + "თან",
            "from": stem + "იდან",
            "for": stem + "ისთვის",
            "toward": stem + "ისკენ",
            "to": stem + "ამდე",
            "pl_nom": stem + "ები",
            "pl_erg": stem + "ებმა",
            "pl_dat": stem + "ებს",
            "pl_gen": stem + "ების",
        }
        inflected = table.get(tag, last)

    return f"{prefix} {inflected}".strip() if prefix else inflected


_KA_PHONETIC_FOLD = str.maketrans({
    "ქ": "კ", "ყ": "კ", "ფ": "პ", "თ": "ტ", "ჭ": "ჩ", "წ": "ც",
    "ძ": "ზ", "ჟ": "ჯ", "ღ": "გ", "ხ": "ჰ", "უ": "ვ",
})
_KA_VOWELS = frozenset("აეიოუ")


def _ka_phonetic_norm(word: str) -> str:
    stem, _ = _strip_ka_case_suffix(word)
    return stem.translate(_KA_PHONETIC_FOLD)


def _en_token_to_ka_phonetic(token: str) -> str:
    low = re.sub(r"[^a-z]", "", (token or "").lower())
    if not low:
        return ""
    if len(low) >= 4 and low.endswith("e") and low[-2] not in "aeiouy":
        low = low[:-1]
    digraphs = (
        ("tch", "ჩ"), ("sch", "შ"), ("sh", "შ"), ("ch", "ჩ"), ("th", "ტ"),
        ("ph", "პ"), ("wh", "ვ"), ("ck", "კ"), ("qu", "კვ"), ("ae", "ე"),
        ("ai", "ეი"), ("ay", "ეი"), ("ei", "ეი"), ("ee", "ი"), ("oo", "ვ"),
        ("ea", "ი"), ("ou", "ავ"), ("ow", "ოვ"), ("gh", ""), ("kn", "ნ"), ("wr", "რ"),
    )
    single = {
        "a": "ა", "b": "ბ", "c": "კ", "d": "დ", "e": "ე", "f": "პ", "g": "გ",
        "h": "ჰ", "i": "ი", "j": "ჯ", "k": "კ", "l": "ლ", "m": "მ", "n": "ნ",
        "o": "ო", "p": "პ", "q": "კ", "r": "რ", "s": "ს", "t": "ტ", "u": "ვ",
        "v": "ვ", "w": "ვ", "x": "კს", "y": "ი", "z": "ზ",
    }
    out: List[str] = []
    i = 0
    while i < len(low):
        hit = False
        for dg, rep in digraphs:
            if low.startswith(dg, i):
                if rep:
                    out.append(rep)
                i += len(dg)
                hit = True
                break
        if hit:
            continue
        ch = low[i]
        if i + 1 < len(low) and low[i + 1] == ch and ch not in "aeiou":
            i += 1
        out.append(single.get(ch, ""))
        i += 1
    return "".join(out).translate(_KA_PHONETIC_FOLD)


def _levenshtein_sim(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    la, lb = len(a), len(b)
    prev = list(range(lb + 1))
    for i, ca in enumerate(a, 1):
        cur = [i] + [0] * lb
        for j, cb in enumerate(b, 1):
            cost = 0 if ca == cb else 1
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
        prev = cur
    return max(0.0, 1.0 - prev[lb] / max(la, lb))


def _phonetic_similarity_en_ka(en_token: str, ka_word: str) -> float:
    """Compare an English proper name token against a Georgian word (case-stripped & phonetically folded)."""
    if not en_token or not ka_word or ka_word in _KA_COMMON_NON_ENTITY_WORDS:
        return 0.0
    a = _en_token_to_ka_phonetic(en_token)
    b = _ka_phonetic_norm(ka_word)
    if len(a) < 2 or len(b) < 2:
        return 0.0
    full_sim = _levenshtein_sim(a, b)
    ca = "".join(ch for ch in a if ch not in _KA_VOWELS)
    cb = "".join(ch for ch in b if ch not in _KA_VOWELS)
    cons_sim = _levenshtein_sim(ca, cb) if (len(ca) >= 2 and len(cb) >= 2) else full_sim
    # Allow English 'th' rendered as Georgian 'ს' (e.g. Thorne -> სორნი)
    if "th" in en_token.lower() and b.startswith("ს") and a.startswith("ტ"):
        alt_full = _levenshtein_sim("ს" + a[1:], b)
        alt_cons = _levenshtein_sim("ს" + ca[1:], cb) if (len(ca) >= 2 and len(cb) >= 2) else alt_full
        full_sim = max(full_sim, alt_full * 0.96)
        cons_sim = max(cons_sim, alt_cons * 0.96)
    return 0.55 * full_sim + 0.45 * cons_sim


def _decompose_compound_en_term(term: str) -> Optional[Tuple[Tuple[str, ...], Tuple[str, ...]]]:
    """Decompose a fused or spaced English compound literary term (e.g. 'Glassweaver', 'Silver Spire') into Georgian stem families."""
    clean = re.sub(r"['’]s$", "", (term or "").strip())
    if not clean:
        return None
    parts = [p.lower() for p in re.split(r"[\s-]+", clean) if p]
    if len(parts) == 2:
        p1, p2 = parts[0], parts[1]
        p2_sing = p2[:-1] if p2.endswith("s") and len(p2) > 4 and p2 not in _EN_COMPOUND_HEAD_KA_STEMS else p2
        if p1 in _EN_COMPOUND_PREFIX_KA_STEMS and p2_sing in _EN_COMPOUND_HEAD_KA_STEMS:
            return _EN_COMPOUND_PREFIX_KA_STEMS[p1], _EN_COMPOUND_HEAD_KA_STEMS[p2_sing]
        return None
    if len(parts) == 1:
        w = parts[0]
        w_sing = w[:-1] if w.endswith("s") and len(w) > 6 else w
        for pref, pref_stems in _EN_COMPOUND_PREFIX_KA_STEMS.items():
            if w_sing.startswith(pref) and len(w_sing) > len(pref) + 2:
                rest = w_sing[len(pref):]
                if rest in _EN_COMPOUND_HEAD_KA_STEMS:
                    return pref_stems, _EN_COMPOUND_HEAD_KA_STEMS[rest]
    return None


def _extract_ka_spans_for_compound(
    georgian_text: str,
    pref_stems: Tuple[str, ...],
    head_stems: Tuple[str, ...],
) -> List[Tuple[int, int, str, str]]:
    """
    Find all Georgian spans (2-word or fused 1-word) matching a compound term's `(pref_stems, head_stems)`.
    Returns list of `(start, end, matched_text, last_word)`.
    """
    matches: List[Tuple[int, int, str, str]] = []
    tokens = [(m.start(), m.end(), m.group(0)) for m in re.finditer(r"[\u10A0-\u10FF]+", georgian_text)]
    used_indices = set()
    # 1. Adjacent 2-word spans: <pref_stem...> <head_stem...>
    for i in range(len(tokens) - 1):
        s1, e1, w1 = tokens[i]
        s2, e2, w2 = tokens[i + 1]
        gap = georgian_text[e1:s2]
        if not re.fullmatch(r"\s+", gap):
            continue
        if any(w1.startswith(ps) for ps in pref_stems) and any(w2.startswith(hs) for hs in head_stems):
            matches.append((s1, e2, georgian_text[s1:e2], w2))
            used_indices.add(i)
            used_indices.add(i + 1)
    # 2. Fused 1-word compound (e.g. შუშამქსოველი / მინამქსოველი)
    for i, (s1, e1, w1) in enumerate(tokens):
        if i in used_indices or len(w1) < 7:
            continue
        if any(w1.startswith(ps) for ps in pref_stems) and any(hs in w1[2:] for hs in head_stems):
            matches.append((s1, e1, w1, w1))
    return matches


def extract_bilingual_entity_locks(
    source: str,
    translated: str,
    src: str = "en",
    tgt: str = "ka",
) -> Dict[str, str]:
    """
    Deterministically extract high-confidence per-book entity & compound-term locks
    `{source_term: canonical_target_lemma}` from a verified (qa_score >= 95) bilingual pair.
    Works for EN -> KA (proper names like 'Kaelen Thorne' -> 'კელენ თორნი' AND compound
    book terms like 'Glassweaver' -> 'შუშის მქსოველი') and KA -> EN proper nouns.
    """
    if not source or not translated:
        return {}
    s_lang = str(src or "en").lower()[:2]
    t_lang = str(tgt or "ka").lower()[:2]
    locks: Dict[str, str] = {}

    if s_lang == "en" and t_lang == "ka":
        ka_tokens = [(m.start(), m.end(), m.group(0)) for m in re.finditer(r"[\u10A0-\u10FF]+", translated)]
        if not ka_tokens:
            return {}

        # A. Multi-word Proper Names (e.g. "Kaelen Thorne", "Silver Spire")
        seen_multi: List[str] = []
        for m in re.finditer(r"(?<![A-Za-z])([A-Z][a-z]{2,18}(?:\s+[A-Z][a-z]{2,18}){1,2})(?![A-Za-z])", source):
            phrase = re.sub(r"\s+", " ", m.group(1)).strip()
            parts = phrase.split()
            if parts[0].lower() in _ENTITY_EXTRACT_STOPWORDS or parts[-1].lower() in _ENTITY_EXTRACT_STOPWORDS:
                continue
            if phrase not in seen_multi:
                seen_multi.append(phrase)

        locked_parts = set()
        for phrase in seen_multi[:12]:
            # First check if it's a semantic compound (e.g. "Silver Spire", "Glass Weaver")
            comp = _decompose_compound_en_term(phrase)
            if comp:
                c_hits = _extract_ka_spans_for_compound(translated, comp[0], comp[1])
                if c_hits:
                    _s, _e, raw_span, last_w = c_hits[0]
                    span_parts = raw_span.split()
                    norm_last = _normalize_ka_word_to_nominative(last_w)
                    canon = f"{' '.join(span_parts[:-1])} {norm_last}".strip() if len(span_parts) > 1 else norm_last
                    locks[phrase] = canon
                    continue

            # Phonetic multi-word proper name alignment
            en_parts = phrase.split()
            k = len(en_parts)
            best_score = 0.0
            best_span: Optional[List[str]] = None
            for i in range(len(ka_tokens) - k + 1):
                ok_gap = True
                for j in range(k - 1):
                    if not re.fullmatch(r"\s+", translated[ka_tokens[i + j][1] : ka_tokens[i + j + 1][0]]):
                        ok_gap = False
                        break
                if not ok_gap:
                    continue
                cand_words = [ka_tokens[i + j][2] for j in range(k)]
                sims = [_phonetic_similarity_en_ka(en_parts[j], cand_words[j]) for j in range(k)]
                if all(sc >= 0.56 for sc in sims):
                    avg_sc = sum(sims) / k
                    if avg_sc >= 0.66 and avg_sc > best_score:
                        best_score = avg_sc
                        best_span = cand_words
            if best_span:
                norm_last = _normalize_ka_word_to_nominative(best_span[-1])
                # Given names keep their stem (uninflected) inside multi-word Georgian names (e.g. კელენ თორნი)
                canon = " ".join(best_span[:-1] + [norm_last])
                locks[phrase] = canon
                # Also record individual name parts (>=4 chars) for later single-name references
                for ep, kw in zip(en_parts, best_span):
                    if len(ep) >= 4 and ep.lower() not in _ENTITY_EXTRACT_STOPWORDS and ep not in locks:
                        locks[ep] = _normalize_ka_word_to_nominative(kw)
                        locked_parts.add(ep)

        # B. Compound & Unique Capitalized Single-Word Book Terms (e.g. "Glassweaver", "Starforge")
        single_candidates: List[str] = []
        # 1. Compound words anywhere in source (including sentence-initial)
        for m in re.finditer(r"(?<![A-Za-z])([A-Z][a-z]{5,24})(?![A-Za-z])", source):
            tok = m.group(1)
            tok_base = tok[:-1] if tok.endswith("s") and _decompose_compound_en_term(tok[:-1]) else tok
            if tok_base.lower() in _ENTITY_EXTRACT_STOPWORDS or tok_base in locks:
                continue
            if _decompose_compound_en_term(tok_base) and tok_base not in single_candidates:
                single_candidates.append(tok_base)
        # 2. Mid-sentence capitalized unique proper names (len >= 4)
        for m in re.finditer(r"(?<=[a-z,;:]\s)([A-Z][a-z]{3,20})(?![A-Za-z])", source):
            tok = m.group(1)
            if tok.lower() in _ENTITY_EXTRACT_STOPWORDS or tok in locks or tok in locked_parts:
                continue
            if tok not in single_candidates:
                single_candidates.append(tok)

        for tok in single_candidates[:16]:
            comp = _decompose_compound_en_term(tok)
            if comp:
                c_hits = _extract_ka_spans_for_compound(translated, comp[0], comp[1])
                if c_hits:
                    _s, _e, raw_span, last_w = c_hits[0]
                    span_parts = raw_span.split()
                    norm_last = _normalize_ka_word_to_nominative(last_w)
                    canon = f"{' '.join(span_parts[:-1])} {norm_last}".strip() if len(span_parts) > 1 else norm_last
                    locks[tok] = canon
                    continue
            # Phonetic single-word match (handles transliterated fantasy names/terms like "გლასვივერი", "აურელია")
            best_sc = 0.0
            best_w = ""
            for _s, _e, kw in ka_tokens:
                if len(kw) < 4:
                    continue
                sc = _phonetic_similarity_en_ka(tok, kw)
                if sc >= 0.72 and sc > best_sc:
                    best_sc = sc
                    best_w = kw
            if best_w:
                locks[tok] = _normalize_ka_word_to_nominative(best_w)

    elif s_lang == "ka" and t_lang == "en":
        # Lock recurring proper names in KA -> EN (mid-sentence capitalized English names aligned phonetically to KA)
        ka_words = [w for w in re.findall(r"[\u10A0-\u10FF]{4,}", source) if w not in _KA_COMMON_NON_ENTITY_WORDS]
        en_names: List[str] = []
        for m in re.finditer(r"(?<=[a-z,;:]\s)([A-Z][a-z]{3,20})(?![A-Za-z])", translated):
            en_tok = m.group(1)
            if en_tok.lower() not in _ENTITY_EXTRACT_STOPWORDS and en_tok not in en_names:
                en_names.append(en_tok)
        for en_tok in en_names[:10]:
            best_sc = 0.0
            best_ka = ""
            for kw in ka_words:
                sc = _phonetic_similarity_en_ka(en_tok, kw)
                if sc >= 0.74 and sc > best_sc:
                    best_sc = sc
                    best_ka = kw
            if best_ka:
                locks[_normalize_ka_word_to_nominative(best_ka)] = en_tok

    return locks


_KA_LITERAL_NOUN_SOURCE_GUARDS: Dict[str, str] = {
    "მტვერ": r"\b(?:dust|powder|ash|ashes|soot)\b",
    "ფანჯარ": r"\bwindows?\b",
    "ფანჯრ": r"\bwindows?\b",
    "ბოთლ": r"\bbottles?\b",
    "ჭიქ": r"\b(?:cups?|mugs?|goblets?|tumblers?)\b",
    "კარ": r"\b(?:doors?|gates?)\b",
    "კედელ": r"\bwalls?\b",
    "კედლ": r"\bwalls?\b",
    "იატაკ": r"\bfloors?\b",
    "სახურავ": r"\broofs?\b",
    "ნამსხვრევ": r"\b(?:shards?|splinters?|fragments?|pieces?)\b",
    "პრიზმ": r"\bprisms?\b",
    "ლინზ": r"\blens(?:es)?\b",
    "სარკ": r"\bmirrors?\b",
    "თას": r"\b(?:chalices?|bowls?|cups?)\b",
    "თაღ": r"\barch(?:es)?\b",
    "ხიდ": r"\bbridges?\b",
    "კოშკ": r"\btowers?\b",
    "დარბაზ": r"\bhalls?\b",
    "სასახლ": r"\bpalaces?\b",
    "თვალ": r"\beyes?\b",
    "ქალაქ": r"\bcit(?:y|ies)\b",
    "სახლ": r"\bhouses?\b",
}
_KA_POSTPOSITION_OR_VERB_STOP = frozenset({
    "ქვეშ", "ზემოთ", "ქვემოთ", "შემდეგ", "გარეშე", "მიუხედავად", "შორის", "გარშემო",
    "მიღმა", "წინ", "უკან", "გასწვრივ", "მსგავსად", "ნაცვლად", "გამო", "მიერ", "მიმართ",
    "იყო", "არის", "იქნება", "გახდა", "ჩანდა", "ეკიდა", "იდგა", "დევს", "აქვს", "ჰქონდა",
})


def _extract_en_compound_prefix_word(term: str) -> str:
    """Return the English prefix root word of a compound term (e.g. 'Glassweaver' -> 'glass')."""
    clean = re.sub(r"['’]s$", "", (term or "").strip()).lower()
    parts = [p for p in re.split(r"[\s-]+", clean) if p]
    if len(parts) == 2 and parts[0] in _EN_COMPOUND_PREFIX_KA_STEMS:
        return parts[0]
    if len(parts) == 1:
        w = parts[0]
        w_sing = w[:-1] if w.endswith("s") and len(w) > 6 else w
        for pref in _EN_COMPOUND_PREFIX_KA_STEMS:
            if w_sing.startswith(pref) and len(w_sing) > len(pref) + 2 and w_sing[len(pref):] in _EN_COMPOUND_HEAD_KA_STEMS:
                return pref
    return ""


def unify_georgian_entity_term(
    source_text: str,
    georgian_text: str,
    en_term: str,
    canonical_ka: str,
) -> Tuple[str, bool]:
    """
    Deterministically unify a locked English entity or compound book term (`en_term` => `canonical_ka`)
    inside `georgian_text`, strictly guarded by presence of `en_term` in `source_text` and preserving
    the exact Georgian grammatical case & plural suffix of any drifting rendering.
    """
    if not source_text or not georgian_text or not en_term or not canonical_ka:
        return georgian_text, False
    en_clean = en_term.strip()
    ka_clean = canonical_ka.strip()
    if len(en_clean) < 3 or len(ka_clean) < 3:
        return georgian_text, False
    # Strictly source-triggered: term (or plural) must literally appear in source_text
    if not re.search(r"\b" + re.escape(en_clean) + r"(?:s|'s|’s)?\b", source_text, re.I):
        return georgian_text, False

    out = georgian_text
    changed = False

    ka_canon_words = re.findall(r"[\u10A0-\u10FF]+", ka_clean)
    if not ka_canon_words:
        return georgian_text, False
    canon_stems = [_extract_ka_stem(w) for w in ka_canon_words]

    # Pass 1: Untransliterated raw Latin leak of `en_term` (optionally with hyphenated Georgian case suffix)
    latin_re = re.compile(
        r"(?<![A-Za-z])"
        + re.escape(en_clean)
        + r"(s)?(?:-(ებისთვის|ებიდან|ებთან|ებში|ებზე|ებმა|ების|ებით|ებს|ები|ისთვის|ისკენ|იდან|ამდე|თან|ში|ზე|მა|ის|ით|ად|ს))?(?![A-Za-zა-ჰ])",
        re.I,
    )

    def _repl_latin(m: re.Match) -> str:
        is_pl = bool(m.group(1))
        hsuf = m.group(2) or ""
        if hsuf:
            _, ctag = _strip_ka_case_suffix("ქქქ" + hsuf)
        else:
            ctag = "pl_nom" if is_pl else "nom"
        return _inflect_georgian_lemma(ka_clean, ctag)

    new_out = latin_re.sub(_repl_latin, out)
    if new_out != out:
        out = new_out
        changed = True

    # Pass 2: Compound literary book term drift (e.g. Glassweaver: მინის მქსოველს -> შუშის მქსოველს)
    comp = _decompose_compound_en_term(en_clean)
    if comp:
        c_hits = _extract_ka_spans_for_compound(out, comp[0], comp[1])
        # Apply from right to left so indices stay valid
        for start, end, raw_span, last_w in reversed(c_hits):
            span_words = raw_span.split()
            # Skip if already matches canonical_ka stems
            if (
                len(span_words) == len(ka_canon_words)
                and all(sw.startswith(cs) for sw, cs in zip(span_words, canon_stems))
            ):
                continue
            _, ctag = _strip_ka_case_suffix(last_w)
            replacement = _inflect_georgian_lemma(ka_clean, ctag)
            if replacement and replacement != raw_span:
                out = out[:start] + replacement + out[end:]
                changed = True

        # Pass 2b: Modifier-anchored compound hallucination recovery (e.g. Ch1 locked Glassweaver => შუშის ქსოვა,
        # Ch2 Google MT hallucinated "შუშის მტვერი" [glass dust] when source has "Glassweaver" and NO standalone "glass" or "dust"!)
        if not all(_stem_in_text(cs, out) for cs in canon_stems):
            en_pref_word = _extract_en_compound_prefix_word(en_clean)
            standalone_pref_in_src = bool(
                en_pref_word and re.search(r"\b" + re.escape(en_pref_word) + r"s?\b", source_text, re.I)
            )
            if not standalone_pref_in_src:
                tokens = [(m.start(), m.end(), m.group(0)) for m in re.finditer(r"[\u10A0-\u10FF]+", out)]
                mod_replacements: List[Tuple[int, int, str]] = []
                for idx_t in range(len(tokens) - 1):
                    s1, e1, w1 = tokens[idx_t]
                    s2, e2, w2 = tokens[idx_t + 1]
                    if not re.fullmatch(r"\s+", out[e1:s2]):
                        continue
                    if not any(w1.startswith(ps) for ps in comp[0]):
                        continue
                    if len(w2) < 4 or w2 in _KA_COMMON_NON_ENTITY_WORDS or w2 in _KA_POSTPOSITION_OR_VERB_STOP:
                        continue
                    # Skip finite verbs (e.g. შუშის + გატყდა / ბრწყინავდა / იცავს)
                    if re.search(r"(?:ობდა|ავდა|ებდა|ოდა|ავს|ებს|დეს|ნენ|ოდნენ)$", w2):
                        continue
                    # Strict semantic guard: never overwrite if w2's literal meaning actually appears in source_text
                    literal_guarded = False
                    for g_stem, g_en_pat in _KA_LITERAL_NOUN_SOURCE_GUARDS.items():
                        if w2.startswith(g_stem) and re.search(g_en_pat, source_text, re.I):
                            literal_guarded = True
                            break
                    if literal_guarded:
                        continue
                    _, ctag = _strip_ka_case_suffix(w2)
                    repl = _inflect_georgian_lemma(ka_clean, ctag)
                    if repl and repl != out[s1:e2]:
                        mod_replacements.append((s1, e2, repl))
                for start, end, repl in reversed(mod_replacements):
                    out = out[:start] + repl + out[end:]
                    changed = True

        # Also catch phonetic transliteration drift of compound term (e.g. გლასვივერს -> შუშის მქსოველს)
        if not any(_stem_in_text(cs, out) for cs in canon_stems):
            tok_matches = list(re.finditer(r"[\u10A0-\u10FF]{5,}", out))
            for m_tok in reversed(tok_matches):
                w = m_tok.group(0)
                if _phonetic_similarity_en_ka(en_clean, w) >= 0.72:
                    _, ctag = _strip_ka_case_suffix(w)
                    replacement = _inflect_georgian_lemma(ka_clean, ctag)
                    if replacement and replacement != w:
                        out = out[: m_tok.start()] + replacement + out[m_tok.end() :]
                        changed = True
        return out, changed

    # Pass 3: Multi-word proper name phonetic drift (e.g. Kaelen Thorne: კაელენ სორნმა -> კელენ თორნმა)
    en_parts = en_clean.split()
    if len(en_parts) >= 2 and all(p[0].isupper() for p in en_parts if p):
        k = len(en_parts)
        ka_toks = [(m.start(), m.end(), m.group(0)) for m in re.finditer(r"[\u10A0-\u10FF]+", out)]
        replacements: List[Tuple[int, int, str]] = []
        i = 0
        while i <= len(ka_toks) - k:
            ok_gap = True
            for j in range(k - 1):
                if not re.fullmatch(r"\s+", out[ka_toks[i + j][1] : ka_toks[i + j + 1][0]]):
                    ok_gap = False
                    break
            if not ok_gap:
                i += 1
                continue
            cand_words = [ka_toks[i + j][2] for j in range(k)]
            # Skip if already canonical
            if (
                len(cand_words) == len(ka_canon_words)
                and all(cw.startswith(cs) for cw, cs in zip(cand_words, canon_stems))
            ):
                i += k
                continue
            sims = [_phonetic_similarity_en_ka(en_parts[j], cand_words[j]) for j in range(k)]
            if all(sc >= 0.54 for sc in sims) and (sum(sims) / k) >= 0.65:
                _, ctag = _strip_ka_case_suffix(cand_words[-1])
                repl = _inflect_georgian_lemma(ka_clean, ctag)
                if repl and repl != out[ka_toks[i][0] : ka_toks[i + k - 1][1]]:
                    replacements.append((ka_toks[i][0], ka_toks[i + k - 1][1], repl))
                i += k
                continue
            i += 1
        for start, end, repl in reversed(replacements):
            out = out[:start] + repl + out[end:]
            changed = True
        return out, changed

    # Pass 4: Single-word proper name phonetic drift (e.g. Kaelen: კაელენმა -> კელენმა)
    if (
        len(en_parts) == 1
        and len(en_clean) >= 4
        and en_clean[0].isupper()
        and en_clean.lower() not in _ENTITY_EXTRACT_STOPWORDS
        and len(ka_canon_words) == 1
    ):
        canon_stem = canon_stems[0]
        tok_matches = list(re.finditer(r"[\u10A0-\u10FF]{4,}", out))
        for m_tok in reversed(tok_matches):
            w = m_tok.group(0)
            if w.startswith(canon_stem) or w in _KA_COMMON_NON_ENTITY_WORDS:
                continue
            if _phonetic_similarity_en_ka(en_clean, w) >= 0.72:
                _, ctag = _strip_ka_case_suffix(w)
                repl = _inflect_georgian_lemma(ka_clean, ctag)
                if repl and repl != w:
                    out = out[: m_tok.start()] + repl + out[m_tok.end() :]
                    changed = True

    return out, changed


# Safe suffix-preserving stem swap tables for unambiguous cross-paragraph drift repair
_SAFE_ORDER_SWAPS = [
    # ლიგა -> ორდენი (when English source has "Order" and NOT "League")
    (r"(?<![\u10A0-\u10FF])ლიგამ(?![ა-ჰ])", "ორდენმა"),
    (r"(?<![\u10A0-\u10FF])ლიგის(?![ა-ჰ])", "ორდენის"),
    (r"(?<![\u10A0-\u10FF])ლიგას(?![ა-ჰ])", "ორდენს"),
    (r"(?<![\u10A0-\u10FF])ლიგაში(?![ა-ჰ])", "ორდენში"),
    (r"(?<![\u10A0-\u10FF])ლიგით(?![ა-ჰ])", "ორდენით"),
    (r"(?<![\u10A0-\u10FF])ლიგად(?![ა-ჰ])", "ორდენად"),
    (r"(?<![\u10A0-\u10FF])ლიგა(?![ა-ჰ])", "ორდენი"),
    # ორდერი -> ორდენი (when "the Order" is society/brotherhood, not warrant)
    (r"(?<![\u10A0-\u10FF])ორდერმა(?![ა-ჰ])", "ორდენმა"),
    (r"(?<![\u10A0-\u10FF])ორდერის(?![ა-ჰ])", "ორდენის"),
    (r"(?<![\u10A0-\u10FF])ორდერს(?![ა-ჰ])", "ორდენს"),
    (r"(?<![\u10A0-\u10FF])ორდერში(?![ა-ჰ])", "ორდენში"),
    (r"(?<![\u10A0-\u10FF])ორდერით(?![ა-ჰ])", "ორდენით"),
    (r"(?<![\u10A0-\u10FF])ორდერად(?![ა-ჰ])", "ორდენად"),
    (r"(?<![\u10A0-\u10FF])ორდერი(?![ა-ჰ])", "ორდენი"),
]

_SAFE_SPEAKER_SWAPS = [
    # დინამიკი -> მომხსენებელი (when English source has "the Speaker" and NOT audio context)
    (r"(?<![\u10A0-\u10FF])დინამიკმა(?![ა-ჰ])", "მომხსენებელმა"),
    (r"(?<![\u10A0-\u10FF])დინამიკის(?![ა-ჰ])", "მომხსენებლის"),
    (r"(?<![\u10A0-\u10FF])დინამიკს(?![ა-ჰ])", "მომხსენებელს"),
    (r"(?<![\u10A0-\u10FF])დინამიკი(?![ა-ჰ])", "მომხსენებელი"),
]

_SAFE_CELL_SWAPS = [
    # უჯრედი -> საკანი (when prison cell context locked and NOT biology context)
    (r"(?<![\u10A0-\u10FF])უჯრედ(ებ[ა-ჰ]*)(?![ა-ჰ])", r"საკნ\1"),
    (r"(?<![\u10A0-\u10FF])უჯრედში(?![ა-ჰ])", "საკანში"),
    (r"(?<![\u10A0-\u10FF])უჯრედიდან(?![ა-ჰ])", "საკნიდან"),
    (r"(?<![\u10A0-\u10FF])უჯრედის(?![ა-ჰ])", "საკნის"),
    (r"(?<![\u10A0-\u10FF])უჯრედს(?![ა-ჰ])", "საკანს"),
    (r"(?<![\u10A0-\u10FF])უჯრედი(?![ა-ჰ])", "საკანი"),
]

_SAFE_MATCH_SWAPS = [
    # მატჩი -> ასანთი (when sulfur/fire match locked and NOT sports contest)
    (r"(?<![\u10A0-\u10FF])მატჩ(ებ[ა-ჰ]*)(?![ა-ჰ])", r"ასანთ\1"),
    (r"(?<![\u10A0-\u10FF])მატჩმა(?![ა-ჰ])", "ასანთმა"),
    (r"(?<![\u10A0-\u10FF])მატჩის(?![ა-ჰ])", "ასანთის"),
    (r"(?<![\u10A0-\u10FF])მატჩს(?![ა-ჰ])", "ასანთს"),
    (r"(?<![\u10A0-\u10FF])მატჩში(?![ა-ჰ])", "ასანთში"),
    (r"(?<![\u10A0-\u10FF])მატჩით(?![ა-ჰ])", "ასანთით"),
    (r"(?<![\u10A0-\u10FF])მატჩი(?![ა-ჰ])", "ასანთი"),
]

_SAFE_BAR_SWAPS = [
    # ბარი -> გისოსი (when prison iron bar locked and NOT tavern context)
    (r"(?<![\u10A0-\u10FF])ბარ(ებ[ა-ჰ]*)(?![ა-ჰ])", r"გისოს\1"),
    (r"(?<![\u10A0-\u10FF])ბარის(?![ა-ჰ])", "გისოსის"),
    (r"(?<![\u10A0-\u10FF])ბარს(?![ა-ჰ])", "გისოსს"),
    (r"(?<![\u10A0-\u10FF])ბარზე(?![ა-ჰ])", "გისოსზე"),
    (r"(?<![\u10A0-\u10FF])ბარში(?![ა-ჰ])", "გისოსში"),
    (r"(?<![\u10A0-\u10FF])ბარით(?![ა-ჰ])", "გისოსით"),
    (r"(?<![\u10A0-\u10FF])ბარი(?![ა-ჰ])", "გისოსი"),
]

_SAFE_CURRENT_SWAPS = [
    # დენი -> დინება (when river current locked and NOT electric context)
    (r"(?<![\u10A0-\u10FF])დენმა(?![ა-ჰ])", "დინებამ"),
    (r"(?<![\u10A0-\u10FF])დენის(?![ა-ჰ])", "დინების"),
    (r"(?<![\u10A0-\u10FF])დენს(?![ა-ჰ])", "დინებას"),
    (r"(?<![\u10A0-\u10FF])დენში(?![ა-ჰ])", "დინებაში"),
    (r"(?<![\u10A0-\u10FF])დენით(?![ა-ჰ])", "დინებით"),
    (r"(?<![\u10A0-\u10FF])დენი(?![ა-ჰ])", "დინება"),
]

_SAFE_BOW_SWAPS = [
    # მშვილდი -> ცხვირი (when ship/barge bow locked and NOT archery/arrow)
    (r"(?<![\u10A0-\u10FF])მშვილდმა(?![ა-ჰ])", "ცხვირმა"),
    (r"(?<![\u10A0-\u10FF])მშვილდის(?![ა-ჰ])", "ცხვირის"),
    (r"(?<![\u10A0-\u10FF])მშვილდს(?![ა-ჰ])", "ცხვირს"),
    (r"(?<![\u10A0-\u10FF])მშვილდზე(?![ა-ჰ])", "ცხვირზე"),
    (r"(?<![\u10A0-\u10FF])მშვილდში(?![ა-ჰ])", "ცხვირში"),
    (r"(?<![\u10A0-\u10FF])მშვილდი(?![ა-ჰ])", "ცხვირი"),
]

_SAFE_COURT_SWAPS = [
    # ეზო -> სასამართლო (when courtroom locked and NOT yard/courtyard)
    (r"(?<![\u10A0-\u10FF])ეზოში(?![ა-ჰ])", "სასამართლოში"),
    (r"(?<![\u10A0-\u10FF])ეზოდან(?![ა-ჰ])", "სასამართლოდან"),
    (r"(?<![\u10A0-\u10FF])ეზოსთან(?![ა-ჰ])", "სასამართლოსთან"),
    (r"(?<![\u10A0-\u10FF])ეზოს(?![ა-ჰ])", "სასამართლოს"),
    (r"(?<![\u10A0-\u10FF])ეზო(?![ა-ჰ])", "სასამართლო"),
]

_SAFE_BIO_CELL_SWAPS = [
    # საკანი -> უჯრედი (when biology/medical cell locked and NOT prison context)
    (r"(?<![\u10A0-\u10FF])საკნ(ებ[ა-ჰ]*)(?![ა-ჰ])", r"უჯრედ\1"),
    (r"(?<![\u10A0-\u10FF])საკანში(?![ა-ჰ])", "უჯრედში"),
    (r"(?<![\u10A0-\u10FF])საკნიდან(?![ა-ჰ])", "უჯრედიდან"),
    (r"(?<![\u10A0-\u10FF])საკნის(?![ა-ჰ])", "უჯრედის"),
    (r"(?<![\u10A0-\u10FF])საკანს(?![ა-ჰ])", "უჯრედს"),
    (r"(?<![\u10A0-\u10FF])საკანმა(?![ა-ჰ])", "უჯრედმა"),
    (r"(?<![\u10A0-\u10FF])საკნით(?![ა-ჰ])", "უჯრედით"),
    (r"(?<![\u10A0-\u10FF])საკანი(?![ა-ჰ])", "უჯრედი"),
]

_SAFE_BLOOD_VESSEL_SWAPS = [
    # ხომალდი / გემი / ჭურჭელი -> სისხლძარღვი (when blood vessel locked and NOT nautical/container context)
    (r"(?<![\u10A0-\u10FF])ხომალდ(ებ[ა-ჰ]*)(?![ა-ჰ])", r"სისხლძარღვ\1"),
    (r"(?<![\u10A0-\u10FF])ხომალდში(?![ა-ჰ])", "სისხლძარღვში"),
    (r"(?<![\u10A0-\u10FF])ხომალდიდან(?![ა-ჰ])", "სისხლძარღვიდან"),
    (r"(?<![\u10A0-\u10FF])ხომალდის(?![ა-ჰ])", "სისხლძარღვის"),
    (r"(?<![\u10A0-\u10FF])ხომალდს(?![ა-ჰ])", "სისხლძარღვს"),
    (r"(?<![\u10A0-\u10FF])ხომალდმა(?![ა-ჰ])", "სისხლძარღვმა"),
    (r"(?<![\u10A0-\u10FF])ხომალდით(?![ა-ჰ])", "სისხლძარღვით"),
    (r"(?<![\u10A0-\u10FF])ხომალდი(?![ა-ჰ])", "სისხლძარღვი"),
    (r"(?<![\u10A0-\u10FF])გემ(ებ[ა-ჰ]*)(?![ა-ჰ])", r"სისხლძარღვ\1"),
    (r"(?<![\u10A0-\u10FF])გემში(?![ა-ჰ])", "სისხლძარღვში"),
    (r"(?<![\u10A0-\u10FF])გემიდან(?![ა-ჰ])", "სისხლძარღვიდან"),
    (r"(?<![\u10A0-\u10FF])გემის(?![ა-ჰ])", "სისხლძარღვის"),
    (r"(?<![\u10A0-\u10FF])გემს(?![ა-ჰ])", "სისხლძარღვს"),
    (r"(?<![\u10A0-\u10FF])გემმა(?![ა-ჰ])", "სისხლძარღვმა"),
    (r"(?<![\u10A0-\u10FF])გემით(?![ა-ჰ])", "სისხლძარღვით"),
    (r"(?<![\u10A0-\u10FF])გემი(?![ა-ჰ])", "სისხლძარღვი"),
    (r"(?<![\u10A0-\u10FF])ჭურჭლ(ებ[ა-ჰ]*)(?![ა-ჰ])", r"სისხლძარღვ\1"),
    (r"(?<![\u10A0-\u10FF])ჭურჭელში(?![ა-ჰ])", "სისხლძარღვში"),
    (r"(?<![\u10A0-\u10FF])ჭურჭლიდან(?![ა-ჰ])", "სისხლძარღვიდან"),
    (r"(?<![\u10A0-\u10FF])ჭურჭლის(?![ა-ჰ])", "სისხლძარღვის"),
    (r"(?<![\u10A0-\u10FF])ჭურჭელს(?![ა-ჰ])", "სისხლძარღვს"),
    (r"(?<![\u10A0-\u10FF])ჭურჭელმა(?![ა-ჰ])", "სისხლძარღვმა"),
    (r"(?<![\u10A0-\u10FF])ჭურჭლით(?![ა-ჰ])", "სისხლძარღვით"),
    (r"(?<![\u10A0-\u10FF])ჭურჭელი(?![ა-ჰ])", "სისხლძარღვი"),
]

_SAFE_ROYAL_COURT_SWAPS = [
    # სასამართლო -> სამეფო კარი (when royal/diplomatic court locked and NOT legal context)
    (r"(?<![\u10A0-\u10FF])სასამართლოში(?![ა-ჰ])", "სამეფო კარზე"),
    (r"(?<![\u10A0-\u10FF])სასამართლოდან(?![ა-ჰ])", "სამეფო კარიდან"),
    (r"(?<![\u10A0-\u10FF])სასამართლოსთან(?![ა-ჰ])", "სამეფო კართან"),
    (r"(?<![\u10A0-\u10FF])სასამართლოს(?![ა-ჰ])", "სამეფო კარის"),
    (r"(?<![\u10A0-\u10FF])სასამართლო(?![ა-ჰ])", "სამეფო კარი"),
]

_SAFE_LEGAL_COUNT_SWAPS = [
    (r"(?<![\u10A0-\u10FF])(?:პირველმა\s+გრაფმა|პირველი\s+გრაფი)(?![ა-ჰ])", "ბრალდების პირველი პუნქტი"),
    (r"(?<![\u10A0-\u10FF])(?:მეორე\s+გრაფმა|მეორე\s+გრაფი)(?![ა-ჰ])", "ბრალდების მეორე პუნქტი"),
    (r"(?<![\u10A0-\u10FF])(?:მესამე\s+გრაფმა|მესამე\s+გრაფი)(?![ა-ჰ])", "ბრალდების მესამე პუნქტი"),
    (r"(?<![\u10A0-\u10FF])(?:მეოთხე\s+გრაფმა|მეოთხე\s+გრაფი)(?![ა-ჰ])", "ბრალდების მეოთხე პუნქტი"),
    (r"(?<![\u10A0-\u10FF])(?:მეხუთე\s+გრაფმა|მეხუთე\s+გრაფი)(?![ა-ჰ])", "ბრალდების მეხუთე პუნქტი"),
    (r"(?<![\u10A0-\u10FF])პირველი\s+გრაფის(?![ა-ჰ])", "ბრალდების პირველი პუნქტის"),
    (r"(?<![\u10A0-\u10FF])მეორე\s+გრაფის(?![ა-ჰ])", "ბრალდების მეორე პუნქტის"),
    (r"(?<![\u10A0-\u10FF])მესამე\s+გრაფის(?![ა-ჰ])", "ბრალდების მესამე პუნქტის"),
]

_SAFE_PARTY_GROUP_SWAPS = [
    (r"(?<![\u10A0-\u10FF])ერთ-ერთი\s+პარტია(?![ა-ჰ])", "ჯგუფის ერთ-ერთი წევრი"),
    (r"(?<![\u10A0-\u10FF])წვეულებაში(?![ა-ჰ])", "ჯგუფში"),
    (r"(?<![\u10A0-\u10FF])წვეულებაზე(?![ა-ჰ])", "ჯგუფზე"),
    (r"(?<![\u10A0-\u10FF])წვეულებიდან(?![ა-ჰ])", "ჯგუფიდან"),
    (r"(?<![\u10A0-\u10FF])წვეულებისთვის(?![ა-ჰ])", "ჯგუფისთვის"),
    (r"(?<![\u10A0-\u10FF])წვეულებას(?![ა-ჰ])", "ჯგუფს"),
    (r"(?<![\u10A0-\u10FF])წვეულებამ(?![ა-ჰ])", "ჯგუფმა"),
    (r"(?<![\u10A0-\u10FF])წვეულების(?![ა-ჰ])", "ჯგუფის"),
    (r"(?<![\u10A0-\u10FF])წვეულებით(?![ა-ჰ])", "ჯგუფით"),
    (r"(?<![\u10A0-\u10FF])წვეულება(?![ა-ჰ])", "ჯგუფი"),
    (r"(?<![\u10A0-\u10FF])პარტიაში(?![ა-ჰ])", "ჯგუფში"),
    (r"(?<![\u10A0-\u10FF])პარტიას(?![ა-ჰ])", "ჯგუფს"),
    (r"(?<![\u10A0-\u10FF])პარტიამ(?![ა-ჰ])", "ჯგუფმა"),
    (r"(?<![\u10A0-\u10FF])პარტიის(?![ა-ჰ])", "ჯგუფის"),
    (r"(?<![\u10A0-\u10FF])პარტია(?![ა-ჰ])", "ჯგუფი"),
]


def _apply_swap_table(text: str, swaps: List[Tuple[str, str]]) -> Tuple[str, bool]:
    out = text
    changed = False
    for pat, repl in swaps:
        new_out = re.sub(pat, repl, out)
        if new_out != out:
            out = new_out
            changed = True
    return out, changed


def audit_chapter_cohesion(
    source_paragraphs: Sequence[str],
    translated_paragraphs: Sequence[str],
    *,
    chapter_brief: Optional[Dict[str, Any]] = None,
    book_glossary: Any = None,
    target_lang: str = "ka",
    auto_unify: bool = False,
) -> Dict[str, Any]:
    """
    Scan ALL translated paragraphs of a chapter together BEFORE finishing to detect
    cross-paragraph drift on recurring proper names, book glossary terms, and chapter-locked
    polysemes (e.g. para 1 used `ორდენი` and para 4 flipped to `ლიგა`).
    When `auto_unify=True`, applies safe suffix-preserving unification for unambiguous drift.
    """
    src_paras = [str(p or "") for p in (source_paragraphs or [])]
    tr_paras = [str(p or "") for p in (translated_paragraphs or [])]
    n = min(len(src_paras), len(tr_paras))
    unified = list(tr_paras)

    if n == 0 or (target_lang or "ka").lower()[:2] != "ka":
        return {
            "cohesive": True,
            "score": 100,
            "issues": [],
            "unified_paragraphs": unified,
            "auto_unified_count": 0,
            "entity_usage": {},
        }

    full_src = "\n\n".join(src_paras[:n])
    brief = chapter_brief if isinstance(chapter_brief, dict) and chapter_brief.get("polysemes") is not None else build_chapter_context_brief(
        full_src, source_lang="en", target_lang="ka", book_glossary=book_glossary
    )

    issues: List[Dict[str, Any]] = []
    auto_unified_count = 0
    entity_usage: Dict[str, Dict[str, int]] = {}

    # 1. Book glossary & learned BookTranslationMemory entity consistency across all paragraphs
    glossary_pairs = sorted(_normalize_glossary_pairs(book_glossary), key=lambda kv: (-len(kv[0]), kv[0]))
    for en_term, ka_term in glossary_pairs[:24]:
        ka_tokens = re.findall(r"[ა-ჰ]{3,}", ka_term)
        if not ka_tokens:
            continue
        ka_stems = [_extract_ka_stem(tok) for tok in ka_tokens]
        en_re = re.compile(r"\b" + re.escape(en_term) + r"(?:s|'s|’s)?\b", re.I)
        is_multi_ka_entity = (
            len(ka_stems) == 2
            and (
                _decompose_compound_en_term(en_term) is not None
                or (len(en_term.split()) == 2 and all(p[:1].isupper() for p in en_term.split()))
            )
        )
        usage: Dict[str, int] = {}
        for idx in range(n):
            if not en_re.search(src_paras[idx]):
                continue
            cand = unified[idx]
            matched = (
                all(_stem_in_text(stem, cand) for stem in ka_stems)
                if is_multi_ka_entity
                else any(_stem_in_text(stem, cand) for stem in ka_stems)
            )
            if matched:
                if auto_unify and (is_multi_ka_entity or _decompose_compound_en_term(en_term) is not None):
                    # Catch mixed paragraphs where one mention matched and another mention drifted
                    new_cand, did = unify_georgian_entity_term(src_paras[idx], cand, en_term, ka_term)
                    if did:
                        unified[idx] = new_cand
                        auto_unified_count += 1
                usage[ka_term] = usage.get(ka_term, 0) + 1
            else:
                auto_fixed = False
                # Safe unambiguous auto-unification for known entity drifts & learned BTM entities/compounds
                if auto_unify and en_term.lower() in ("the order", "order") and "ორდენ" in ka_term and not re.search(r"\bleague\b", src_paras[idx], re.I):
                    new_cand, did = _apply_swap_table(cand, _SAFE_ORDER_SWAPS)
                    if did:
                        unified[idx] = new_cand
                        auto_fixed = True
                        auto_unified_count += 1
                elif auto_unify and en_term.lower() in ("the speaker", "speaker") and "მომხსენებ" in ka_term and not re.search(r"\b(?:radio|audio|loudspeaker)\b", src_paras[idx], re.I):
                    new_cand, did = _apply_swap_table(cand, _SAFE_SPEAKER_SWAPS)
                    if did:
                        unified[idx] = new_cand
                        auto_fixed = True
                        auto_unified_count += 1
                elif auto_unify:
                    new_cand, did = unify_georgian_entity_term(src_paras[idx], cand, en_term, ka_term)
                    if did:
                        unified[idx] = new_cand
                        auto_fixed = True
                        auto_unified_count += 1
                issues.append({
                    "paragraph_index": idx,
                    "severity": "minor" if auto_fixed else "major",
                    "rule": "glossary_cohesion_drift",
                    "term": en_term,
                    "expected": ka_term,
                    "found": "",
                    "message": f'Paragraph {idx + 1}: glossary term "{en_term}" drifted from "{ka_term}".',
                    "fix": f'Use "{ka_term}" (appropriately declined in Georgian) consistently for "{en_term}".',
                    "auto_fixed": auto_fixed,
                })
        if usage:
            entity_usage[en_term] = usage

    # 2. Cross-paragraph "the Order" lexical flip detector ("ორდენი" vs "ლიგა" / "ორდერი")
    order_para_indices = [i for i in range(n) if re.search(r"\b[Tt]he\s+Order\b", src_paras[i])]
    if len(order_para_indices) >= 2:
        orden_hits = [i for i in order_para_indices if _stem_in_text("ორდენ", unified[i])]
        drift_hits = [
            i for i in order_para_indices
            if (_stem_in_text("ლიგ", unified[i]) or _stem_in_text("ორდერ", unified[i]))
            and not _stem_in_text("ორდენ", unified[i])
            and not re.search(r"\bleague\b|\bwarrant\b", src_paras[i], re.I)
        ]
        entity_usage["the Order"] = {"ორდენი": len(orden_hits), "drift": len(drift_hits)}
        if orden_hits and drift_hits:
            for idx in drift_hits:
                auto_fixed = False
                found_label = "ორდერი" if _stem_in_text("ორდერ", unified[idx]) else "ლიგა"
                if auto_unify:
                    new_cand, did = _apply_swap_table(unified[idx], _SAFE_ORDER_SWAPS)
                    if did:
                        unified[idx] = new_cand
                        auto_fixed = True
                        auto_unified_count += 1
                if not any(it["paragraph_index"] == idx and it["term"].lower() == "the order" for it in issues):
                    issues.append({
                        "paragraph_index": idx,
                        "severity": "minor" if auto_fixed else "major",
                        "rule": "polyseme_drift",
                        "term": "the Order",
                        "expected": "ორდენი",
                        "found": found_label,
                        "message": f'Paragraph {idx + 1}: "the Order" flipped to "{found_label}" (earlier paragraphs used "ორდენი").',
                        "fix": 'Unify "the Order" consistently as "ორდენი" across the chapter.',
                        "auto_fixed": auto_fixed,
                    })

    from app.ka_senses import local_senses
    local_evidence = {}

    # 3. Disambiguated polyseme sense drift check (with strict word-start boundary & dual-sense contrast guard!)
    for poly in brief.get("polysemes", []):
        lemma = poly["lemma"]
        entry = POLYSEME_LEXICON.get(lemma)
        if not entry:
            continue
        pat = re.compile(entry["pattern"], re.I)
        expected_stems = poly.get("ka_stems") or []
        contrast_info = poly.get("contrast")
        contrast_stems = (contrast_info.get("ka_stems") or []) if isinstance(contrast_info, dict) else []
        competing = poly.get("competing_senses") or []
        if not competing:
            continue
        for idx in range(n):
            p_src = src_paras[idx]
            if not pat.search(p_src):
                continue
            if idx not in local_evidence:
                local_evidence[idx] = local_senses(p_src)
            if lemma in local_evidence[idx] and local_evidence[idx][lemma] != poly.get("ka"):
                continue
            p_tr = unified[idx]
            if any(_stem_in_text(st, p_tr) for st in expected_stems):
                continue
            # Honor genuine dual-sense contrast within the chapter (e.g. Page 1 "spring thaw" / "Every spring, when snowmelt...")
            if contrast_stems and any(_stem_in_text(st, p_tr) for st in contrast_stems):
                contrast_comp = next((c for c in competing if c.get("sense_id") == contrast_info.get("sense_id")), None)
                if contrast_comp and _score_polyseme_sense(p_src, contrast_comp, lemma) >= 2:
                    continue
            for comp in competing:
                comp_stems = comp.get("ka_stems") or []
                found_stem = next((st for st in comp_stems if _stem_in_text(st, p_tr)), None)
                if not found_stem:
                    continue
                # CRITICAL PRECISION GUARD: if THIS paragraph legitimately signals the competing sense
                # (e.g. "merchant's bank vault" or "spring thaw"), do NOT flag it as drift!
                local_comp_score = _score_polyseme_sense(p_src, comp, lemma)
                if local_comp_score >= 2:
                    continue
                auto_fixed = False
                if auto_unify:
                    if lemma == "cell" and poly["sense_id"] == "prison_cell" and found_stem == "უჯრედ":
                        new_cand, did = _apply_swap_table(p_tr, _SAFE_CELL_SWAPS)
                        if did:
                            unified[idx] = new_cand
                            auto_fixed = True
                            auto_unified_count += 1
                    elif lemma == "speaker" and poly["sense_id"] == "orator_speaker" and found_stem == "დინამიკ":
                        new_cand, did = _apply_swap_table(p_tr, _SAFE_SPEAKER_SWAPS)
                        if did:
                            unified[idx] = new_cand
                            auto_fixed = True
                            auto_unified_count += 1
                    elif lemma == "match" and poly["sense_id"] == "fire_match" and found_stem == "მატჩ":
                        new_cand, did = _apply_swap_table(p_tr, _SAFE_MATCH_SWAPS)
                        if did:
                            unified[idx] = new_cand
                            auto_fixed = True
                            auto_unified_count += 1
                    elif lemma == "bar" and poly["sense_id"] == "iron_bar" and found_stem == "ბარ":
                        new_cand, did = _apply_swap_table(p_tr, _SAFE_BAR_SWAPS)
                        if did:
                            unified[idx] = new_cand
                            auto_fixed = True
                            auto_unified_count += 1
                    elif lemma == "current" and poly["sense_id"] == "water_current" and found_stem == "დენ":
                        new_cand, did = _apply_swap_table(p_tr, _SAFE_CURRENT_SWAPS)
                        if did:
                            unified[idx] = new_cand
                            auto_fixed = True
                            auto_unified_count += 1
                    elif lemma == "bow" and poly["sense_id"] == "ship_bow" and found_stem == "მშვილდ" and not re.search(r"\barrow\b", p_src, re.I):
                        new_cand, did = _apply_swap_table(p_tr, _SAFE_BOW_SWAPS)
                        if did:
                            unified[idx] = new_cand
                            auto_fixed = True
                            auto_unified_count += 1
                    elif lemma == "court" and poly["sense_id"] == "courtroom_legal" and found_stem == "ეზო" and not re.search(r"\b(?:yard|courtyard)\b", p_src, re.I):
                        new_cand, did = _apply_swap_table(p_tr, _SAFE_COURT_SWAPS)
                        if did:
                            unified[idx] = new_cand
                            auto_fixed = True
                            auto_unified_count += 1
                    elif lemma == "cell" and poly["sense_id"] == "bio_cell" and found_stem in ("საკან", "საკნ") and not re.search(r"\b(?:prison|jail|dungeon|warden|inmate)\b", p_src, re.I):
                        new_cand, did = _apply_swap_table(p_tr, _SAFE_BIO_CELL_SWAPS)
                        if did:
                            unified[idx] = new_cand
                            auto_fixed = True
                            auto_unified_count += 1
                    elif lemma == "vessel" and poly["sense_id"] == "blood_vessel" and found_stem in ("ხომალდ", "გემ", "ჭურჭელ", "ჭურჭლ") and not re.search(r"\b(?:ship|boat|barge|sail|harbor|harbour|sea|captain|crew|clay|jar|pot|cup)\b", p_src, re.I):
                        new_cand, did = _apply_swap_table(p_tr, _SAFE_BLOOD_VESSEL_SWAPS)
                        if did:
                            unified[idx] = new_cand
                            auto_fixed = True
                            auto_unified_count += 1
                    elif lemma == "court" and poly["sense_id"] == "royal_court" and found_stem == "სასამართლო" and not re.search(r"\b(?:judge|magistrate|jury|verdict|prosecutor|defendant|lawsuit)\b", p_src, re.I):
                        new_cand, did = _apply_swap_table(p_tr, _SAFE_ROYAL_COURT_SWAPS)
                        if did:
                            unified[idx] = new_cand
                            auto_fixed = True
                            auto_unified_count += 1
                    elif lemma == "count" and poly["sense_id"] == "legal_count" and found_stem == "გრაფ" and not re.search(r"\bCount\s+[A-Z][a-z]+\b", p_src):
                        new_cand, did = _apply_swap_table(p_tr, _SAFE_LEGAL_COUNT_SWAPS)
                        if did:
                            unified[idx] = new_cand
                            auto_fixed = True
                            auto_unified_count += 1
                    elif lemma == "party" and poly["sense_id"] == "traveling_group" and found_stem in ("წვეულებ", "პარტი") and not re.search(r"\b(?:birthday|wedding|cocktail|political|election|vote|parliament)\b", p_src, re.I):
                        new_cand, did = _apply_swap_table(p_tr, _SAFE_PARTY_GROUP_SWAPS)
                        if did:
                            unified[idx] = new_cand
                            auto_fixed = True
                            auto_unified_count += 1
                issues.append({
                    "paragraph_index": idx,
                    "severity": "minor" if auto_fixed else "major",
                    "rule": "polyseme_drift",
                    "term": lemma,
                    "expected": poly["ka"],
                    "found": comp["ka"],
                    "message": f'Paragraph {idx + 1}: "{lemma}" rendered with competing sense "{comp["ka"]}" instead of chapter-locked "{poly["ka"]}".',
                    "fix": f'Render "{lemma}" as "{poly["ka"]}" matching the chapter context.',
                    "auto_fixed": auto_fixed,
                })
                break

    # 4. Recurring proper name untransliterated Latin leak across paragraphs
    tracked_names = list(brief.get("allcaps_names") or []) + [
        c["name"] for c in (brief.get("characters") or [])
        if isinstance(c, dict) and c.get("name") and not c["name"].lower().startswith("the ")
    ]
    seen_name_checks = set()
    for full_name in tracked_names[:8]:
        parts = [p for p in re.split(r"\s+", full_name) if len(p) >= 3 and p.lower() not in _NAME_STOPWORDS and not re.fullmatch(r"[A-Z]\.", p)]
        if not parts:
            continue
        surname = parts[-1]
        if surname.lower() in seen_name_checks:
            continue
        seen_name_checks.add(surname.lower())
        name_re = re.compile(r"\b" + re.escape(surname) + r"\b", re.I)
        latin_leak_paras = [
            i for i in range(n)
            if name_re.search(src_paras[i]) and re.search(r"\b" + re.escape(surname) + r"\b", unified[i], re.I)
        ]
        for idx in latin_leak_paras:
            issues.append({
                "paragraph_index": idx,
                "severity": "major",
                "rule": "entity_name_drift",
                "term": full_name,
                "expected": f"Georgian transliteration of {full_name}",
                "found": surname,
                "message": f'Paragraph {idx + 1}: proper name "{surname}" left in Latin script instead of Georgian transliteration.',
                "fix": f'Transliterate "{full_name}" phonetically into Georgian consistently across every paragraph.',
                "auto_fixed": False,
            })

    unresolved_major = sum(1 for i in issues if i["severity"] == "major" and not i["auto_fixed"])
    unresolved_minor = sum(1 for i in issues if i["severity"] == "minor" and not i["auto_fixed"])
    score = max(0, 100 - unresolved_major * 18 - unresolved_minor * 5)
    return {
        "cohesive": unresolved_major == 0,
        "score": score,
        "issues": issues,
        "unified_paragraphs": unified,
        "auto_unified_count": auto_unified_count,
        "entity_usage": entity_usage,
    }
