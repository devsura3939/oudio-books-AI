"""Fit sparse English-context weights for Georgian term hints using only the standard library.

Run from the repository root: python scripts/tune-ka-senses.py [--check]
Each row gives a Georgian sense and independent labeled English contexts.
Existing single-word chapter signals initialize the classifier, with competing
signals given negative weight. No book text, environment keys or downloads.
"""
from pathlib import Path
import json
import math
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.chapter_context import POLYSEME_LEXICON  # noqa: E402

# Short contrastive contexts. Words absent from this set and the lexicon
# have zero weight. Do not add evaluation sentences here.
EXAMPLES = {
    "bank": [
        ("ბანკი", "bank approved the loan|bank refused my mortgage|bank raised interest rates|credit at the bank|bank deposits and savings|bank approved financing"),
        ("ნაპირი", "river bank|muddy bank of the stream|steep bank above the river|sat on the grassy bank|bank lined with reeds|boat reached the bank"),
    ],
    "sentence": [
        ("წინადადება", "rewrite the sentence|sentence ended with punctuation|sentence in the paragraph|sentence contains a verb|read the sentence aloud|rewrite a short sentence"),
        ("განაჩენი", "judge imposed a sentence|court overturned the sentence|appealed the sentence|sentence for murder|harsh sentence imposed|judge reduced the sentence"),
    ],
    "cell": [
        ("საკანი", "prison cell|locked in a cell|cell door was locked|inmate left the cell|guard unlocked the cell|solitary cell"),
        ("უჯრედი", "cell membrane|cell division|cell nucleus|cell divided into two|cancer cell|blood cell under the microscope"),
    ],
    "letter": [
        ("ასო", "letter of the alphabet|capital letter|lowercase letter|uppercase letter|alphabet begins with the letter|letter represents a vowel"),
        ("წერილი", "sealed the letter|letter arrived by mail|letter in the envelope|mailed a letter|signed the letter|posted the letter"),
    ],
    "draft": [
        ("ორპირი", "cold draft|window let in a draft|draft under the door|chilly draft|draft of cold air|draft through the open window"),
        ("მონახაზი", "early draft of the manuscript|draft of the novel|revised draft|draft of the book|editor corrected the draft|revised the draft"),
    ],
    "interest": [
        ("პროცენტი", "bank charges interest|pay interest on a loan|annual interest rate|compound interest|interest on savings|interest accrued on the loan"),
        ("ინტერესი", "keen interest in history|showed interest in art|lost interest in reading|took an interest in politics|aroused public interest|interest in science"),
    ],
    "press": [
        ("პრესა", "press freedom|press reported the news|press conference|press and journalists|free press|press coverage of the election"),
        ("საბეჭდი დაზგა", "printing press|press printed the pages|printing press used ink|movable type printing press|ink on the press|operated a printing press"),
    ],
    "voice": [
        ("ხმა", "heard a gentle voice|trembling voice|her voice sounded weak|voice echoed|familiar voice whispered|heard his voice"),
        ("გვარი", "passive voice|active voice|verb in the passive voice|grammar and voice|use the active voice|passive voice construction"),
    ],
}

STOP = set("a an the on in and at of to for is was my his her he she him with by from as it into i we they two this will under through left after let used began started continued open".split())


def train(lemma, rows):
    # Symmetric logistic log-odds, positive for the first sense.
    signals = {s["ka"]: set(s["signals"]) for s in POLYSEME_LEXICON.get(lemma, {}).get("senses", [])}
    def features(text):
        return sorted(set(re.findall("[a-z]+", text)) - STOP - {lemma, lemma + "s"})
    data = [(features(t), 1 if i == 0 else -1) for i, (_, samples) in enumerate(rows) for t in samples.split("|")]
    priors = {}
    for i, (ka, _) in enumerate(rows):
        for cue in sorted(signals.get(ka, set())):
            if features(cue) == [cue]:
                priors[cue] = priors.get(cue, 0) + (1 if i == 0 else -1)
    weights = dict(priors)
    for _ in range(80):
        gradient = {k: 0.22 * (priors.get(k, 0) - w) for k, w in weights.items()}
        for cues, y in data:
            error = y / (1 + math.exp(y * sum(weights.get(c, 0) for c in cues)))
            for cue in cues:
                gradient[cue] = gradient.get(cue, 0) + error
        for cue, delta in gradient.items():
            weights[cue] = weights.get(cue, 0) + 0.25 * delta
    return [[r[0] for r in rows], {k: round(v * 100) for k, v in sorted(weights.items()) if abs(v) >= 0.25}]


if __name__ == "__main__":
    model = {lemma: train(lemma, rows) for lemma, rows in EXAMPLES.items()}
    for filename, prefix, suffix in [
        ("app/ka_senses.py", "WEIGHTS = ", ""),
        ("static/chapter-context.js", "    const KA_SENSE_WEIGHTS = ", ";"),
    ]:
        path = ROOT / filename
        old = path.read_text(encoding="utf8")
        start = old.index(prefix)
        end = old.index("\n", old.index("}" + suffix + "\n", start))
        fitted = json.dumps(model, ensure_ascii=False, separators=(",", ":")).replace('],"', '],\n    "')
        new = old[:start] + prefix + fitted + suffix + old[end:]
        if "--check" in sys.argv:
            if new != old:
                sys.exit(f"Outdated weights in {filename}")
        elif old != new:
            path.write_text(new, encoding="utf8")
    print(f"{len(model)} classifiers, {sum(len(s.split('|')) for rows in EXAMPLES.values() for _, s in rows)} contexts")
