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
                ],
                "signals": [
                    "chaos", "disorder", "neat", "tidy", "sequence", "alphabetical",
                    "harmony", "discipline", "arranged", "civil",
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
                "strong_phrases": [r"\bblood\s+vessels?\b"],
                "signals": ["blood", "artery", "vein", "pulse", "surgeon", "medical", "bleed"],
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
                    r"\bat\s+court\b",
                ],
                "signals": [
                    "king", "queen", "palace", "throne", "noble", "lord", "duke",
                    "courtiers", "crown", "royal", "monarch", "prince", "chamberlain",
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
                ],
                "signals": [
                    "shadow", "hooded", "cloaked", "doorway", "fog", "mist", "stood",
                    "emerged", "slender", "silhouette", "cloak", "lantern",
                ],
            },
            {
                "id": "number_figure",
                "ka": "რიცხვი/მაჩვენებელი",
                "label": "number",
                "ka_stems": ["რიცხვ", "მაჩვენებელ", "ციფრ"],
                "strong_phrases": [
                    r"\bexact\s+figure\b", r"\bsales\s+figures\b", r"\btotal\s+figure\b",
                ],
                "signals": [
                    "sum", "total", "ledger", "percent", "profit", "cost", "million",
                    "thousand", "calculate", "account", "statistics", "data", "budget",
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
                ],
                "signals": [
                    "microscope", "tissue", "blood", "biology", "organism", "nucleus",
                    "membrane", "dna", "lab", "laboratory", "divide",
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
                    r"\bpower\s+plant\b", r"\bsteel\s+plant\b", r"\bindustrial\s+plant\b",
                    r"\bmanufacturing\s+plant\b", r"\bnuclear\s+plant\b",
                ],
                "signals": [
                    "factory", "steel", "power", "industrial", "worker", "workers",
                    "machinery", "chimney", "coal", "assembly", "production", "turbine",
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
                ],
                "signals": [
                    "investment", "investor", "venture", "market", "bank", "profit",
                    "asset", "fund", "economy", "labor", "return", "debt", "equity",
                    "wealth", "interest", "business", "monopoly",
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
                    r"\bscales?\s+of\s+justice\b",
                ],
                "signals": [
                    "weigh", "weight", "balance", "gold", "coin", "gram", "merchant",
                    "pan", "justice", "counter", "brass",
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
                ],
                "signals": [
                    "map", "size", "proportion", "massive", "industrial", "global",
                    "economy", "ratio", "level", "empire",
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
                ],
                "signals": [
                    "cough", "sneeze", "fever", "doctor", "nose", "throat", "medicine", "bed",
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
    "satirical_scifi": [
        "spaceship", "spacecraft", "starship", "planet", "martian", "galaxy",
        "orbit", "teleport", "rocket", "colony", "alien", "chronosynclastic",
        "mars", "titan", "mercury", "interplanetary", "satellite", "android", "cosmos",
    ],
    "financial_nonfiction": [
        "vault", "ledger", "merchant", "interest", "credit", "loan", "capital",
        "currency", "profit", "monopoly", "market", "startup", "venture", "investor",
        "revenue", "equity", "debt", "shares", "dividend", "tariff", "economy", "guild",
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
}

_DOMAIN_REGISTER_MAP: Dict[str, str] = {
    "nautical_maritime": "literary_atmospheric",
    "legal_courtroom": "formal_legal_dramatic",
    "philosophical_literary": "philosophical_literary",
    "satirical_scifi": "satirical_scifi",
    "financial_nonfiction": "analytical_nonfiction",
    "clockwork_craft": "literary_historical",
    "military_conflict": "dramatic_historical",
    "domestic_drama": "intimate_domestic_literary",
    "literary_narrative": "literary_narrative",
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
}

_ALLCAPS_EXCLUDED = {
    "THE END", "PART ONE", "PART TWO", "PART THREE", "CHAPTER ONE", "CHAPTER TWO",
    "CHAPTER THREE", "BOOK ONE", "BOOK TWO", "LOWER BANK", "UPPER BANK",
    "HIGH COURT", "THE ORDER", "THE SPEAKER", "THE LEAGUE",
}


def _strip_quoted_dialogue(text: str) -> str:
    """Remove direct quoted speech so narrative POV/tense reflects narration, not dialogue."""
    t = re.sub(r'[„“"][^„“”"\n]{1,600}[“”"]', " ", text)
    return t


def detect_pov_and_tense(chapter_text: str) -> Dict[str, Any]:
    """Detect narrative POV, tense, and Series III evidential cues across the chapter."""
    narration = _strip_quoted_dialogue(chapter_text or "")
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
        r"moves|stands|looks|says|speaks|writes|holds|opens|walks|believes|creates)\b",
        narration,
        re.I,
    ))
    analytical_markers = len(re.findall(
        r"\b(?:therefore|however|moreover|consequently|hypothesis|monopoly|market|algorithm|"
        r"principle|evidence|analysis|strategy|economy|system|society|modern|century)\b",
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
            if w in tok_counts:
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
    text = chapter_text or ""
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
        if raw in _ALLCAPS_EXCLUDED or first_w.lower() in _NAME_STOPWORDS:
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

    lines.append("[/Chapter Context Brief]")
    rendered = "\n".join(lines)
    if len(rendered) > max_chars:
        # Trim Word Senses gracefully before cutting mid-token
        trimmed = rendered[: max_chars - len("\n[/Chapter Context Brief]")].rstrip(" ;,\n")
        rendered = trimmed + "\n[/Chapter Context Brief]"
    return rendered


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
            "brief_text": "",
        }
        return empty

    pov_info = detect_pov_and_tense(text)
    dom_info = detect_domain_and_register(text, book_title=book_title)
    char_info = extract_characters_and_formality(text, book_glossary=book_glossary)
    polysemes = disambiguate_chapter_polysemes(text, book_title=book_title) if src == "en" else []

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
        "polysemes": polysemes,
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

    # 1. Book glossary consistency across all paragraphs
    glossary_pairs = _normalize_glossary_pairs(book_glossary)
    for en_term, ka_term in glossary_pairs[:20]:
        ka_tokens = re.findall(r"[ა-ჰ]{3,}", ka_term)
        if not ka_tokens:
            continue
        ka_stems = [_extract_ka_stem(tok) for tok in ka_tokens]
        en_re = re.compile(r"\b" + re.escape(en_term) + r"\b", re.I)
        usage: Dict[str, int] = {}
        for idx in range(n):
            if not en_re.search(src_paras[idx]):
                continue
            cand = unified[idx]
            matched = any(_stem_in_text(stem, cand) for stem in ka_stems)
            if matched:
                usage[ka_term] = usage.get(ka_term, 0) + 1
            else:
                auto_fixed = False
                # Safe unambiguous auto-unification for known entity drifts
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
