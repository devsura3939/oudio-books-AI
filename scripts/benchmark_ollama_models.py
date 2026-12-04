#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
OCI Ampere A1 Dual-Model A/B Benchmark Script for EngBot.

Benchmarks installed local Ollama models (e.g. `qwen3.5:4b`, `kona2-small-3.8B:latest`,
`gemma4:e4b-it-qat`) on real English & Georgian book recaps and literary EN->KA translations
using Ollama's native `/api/chat` with `"think": false`.

Usage on your Oracle VM:
    python3 scripts/benchmark_ollama_models.py
    python3 scripts/benchmark_ollama_models.py --models qwen3.5:4b kona2-small-3.8B:latest gemma4:e4b-it-qat
"""

import argparse
import json
import sys
import time
import urllib.request

EN_EXCERPT = (
    "Every moment in business happens only once. The next Bill Gates will not build an operating system. "
    "The next Larry Page or Sergey Brin won't make a search engine. Copying them means going from 1 to n, "
    "adding more of something familiar. Every time we create something new, we go from 0 to 1. "
    "In venture capital, the biggest secret is that the best investment in a successful fund equals or "
    "outperforms the entire rest of the fund combined—a stark power law that most investors underestimate."
)

KA_EXCERPT = (
    "რომელმან შექმნა სამყარო ძალითა მით ძლიერითა, ზეგარდმო არსნი სულითა ყვნა ზეცით მონაბერითა. "
    "ავთანდილი და ტარიელი ერთმანეთს ძმობას შეჰფიცავენ და ნესტან-დარეჯანის საძებნელად მიემგზავრებიან. "
    "მათი გზა სავსეა გამოცდებით, მაგრამ მეგობრობა და ერთგულება ყველა დაბრკოლებას ამარცხებს."
)

EN_TO_KA_LIT = (
    '"Never surrender," Malachi Constant whispered as the mist settled over the old station rails. '
    'He knew that Rumfoord had already foreseen their arrival, yet he refused to turn back.'
)


def list_installed(base_url: str):
    with urllib.request.urlopen(f"{base_url}/api/tags", timeout=5) as r:
        data = json.loads(r.read().decode("utf-8"))
        return [m.get("name") for m in data.get("models", []) if m.get("name")]


def run_case(base_url: str, model: str, label: str, system: str, prompt: str, num_predict: int = 240):
    payload = json.dumps({
        "model": model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": prompt},
        ],
        "stream": False,
        "think": False,
        "keep_alive": "24h",
        "options": {"temperature": 0.2, "num_predict": num_predict, "num_ctx": 2048, "repeat_penalty": 1.08},
    }).encode("utf-8")
    req = urllib.request.Request(
        f"{base_url}/api/chat",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            data = json.loads(r.read().decode("utf-8"))
    except Exception as exc:
        print(f"  [{label}] ERROR: {exc}")
        return
    dt = time.perf_counter() - t0
    text = (data.get("message", {}).get("content") or "").strip()
    eval_count = data.get("eval_count") or 0
    eval_dur_s = (data.get("eval_duration") or 0) / 1e9
    tps = (eval_count / eval_dur_s) if eval_dur_s > 0 else 0.0
    print(f"\n  [{label}] {dt:.2f}s | {eval_count} tok | {tps:.1f} tok/s")
    print("  " + "\n  ".join(text.splitlines()[:10]))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:11434")
    parser.add_argument("--models", nargs="*", default=None)
    args = parser.parse_args()

    try:
        installed = list_installed(args.base_url)
    except Exception as e:
        print(f"Could not connect to Ollama at {args.base_url}: {e}", file=sys.stderr)
        sys.exit(1)

    targets = args.models or installed
    print(f"Installed Ollama models: {installed}")
    print(f"Benchmarking: {targets} (native /api/chat, think=False)")

    for m in targets:
        print("\n" + "=" * 72)
        print(f"MODEL: {m}")
        print("=" * 72)
        run_case(
            args.base_url, m, "EN Book Recap",
            "You are a sharp book analyst. Reply strictly in clear English. Zero spoilers.",
            f"Write a crisp 3-bullet recap in English in your own words:\n\n{EN_EXCERPT}",
        )
        run_case(
            args.base_url, m, "KA Book Recap",
            "შენ ხარ წიგნების ანალიტიკოსი. უპასუხე მხოლოდ გამართული ქართულით.",
            f"დაწერე 3 მოკლე პუნქტიანი შეჯამება ქართულად საკუთარი სიტყვებით:\n\n{KA_EXCERPT}",
        )
        run_case(
            args.base_url, m, "EN->KA Literary Translation",
            "You are an expert literary translator from English to natural Georgian. Output ONLY the Georgian translation.",
            f"Translate into natural literary Georgian:\n\n{EN_TO_KA_LIT}",
        )


if __name__ == "__main__":
    main()
