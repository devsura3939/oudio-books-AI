/**
 * EngBot trained rule pack (client side).
 *
 * The built-in engine (georgian-linguistics.js + english-linguistics.js + the
 * OCR/translation prompts) is authoritative and untouched. The Training Lab
 * produces versioned *packs* of small data-only rules (glossary / autofix /
 * qa_rule / prompt_block / ocr_fix — e.g. active_pack_ka v47 & active_pack_en
 * v13) which are layered on top here as a post-editing & prompt-guidance pass.
 *
 * Model-size-aware prompt selection (`selectPromptBlocks`) filters unrelated
 * historical monarch/author examples when `forSmallModel: true` (<= 9B local
 * LM Studio models) so small models never hallucinate Queen Tamar / Rustaveli,
 * while giving 14B–30B+ models rich domain- & register-matched literary craft.
 *
 * All autofix regexes are ReDoS-guarded, translate Python `\1`/`\g<1>`
 * backreferences to JS `$1`, and strictly preserve digits and quotation marks.
 */
(function (root, factory) {
  "use strict";
  const api = factory(root);
  if (typeof module === "object" && module.exports) {
    module.exports = api;
  }
  if (root && typeof root === "object") {
    root.EngbotPack = api;
  }
})(typeof window !== "undefined" ? window : (typeof globalThis !== "undefined" ? globalThis : this), function (win) {
  "use strict";

  const isBrowser = typeof window !== "undefined" && win === window;
  const CACHE_KEY = "engbot_pack_v1";
  const CACHE_TTL = 10 * 60 * 1000;
  const packs = Object.create(null); // language -> { items, prompt, version, enabled }
  const loadRevision = Object.create(null);
  const compiled = new WeakMap();

  const QUOTE_CHARS_TO_PRESERVE = ["„", "“", '"', "«", "»"];

  const DOMAIN_PROMPT_KEYWORDS = {
    leadership_ethics_essay: ["leadership", "ethics", "essay", "philosophy", "philosophical", "moral", "humanist", "didactic", "servant", "prose"],
    philosophical_literary: ["philosophical", "philosophy", "classical", "aphorism", "moral", "literary", "prose"],
    historical_diplomatic: ["historical", "classical", "epic", "archaic", "honorific", "chivalric", "diplomatic", "mountaineer"],
    literary_narrative: ["literary", "prose", "fiction", "narrative", "idiom", "syntax", "realist", "humanist"],
    medical_science: ["medical", "scientific", "clinical", "precision", "terminology"],
    legal_courtroom: ["legal", "judicial", "court", "formal", "customary"],
    financial_nonfiction: ["financial", "analytical", "economic", "nonfiction", "concise"],
    technology_ai_business: ["technology", "startup", "monopoly", "business", "nonfiction", "concise", "modern", "algorithm", "power law", "venture capital", "feedback loop", "zero to one"],
    history_information_networks: ["history", "information", "network", "bureaucracy", "nonfiction", "historical", "propaganda", "printing press", "self-correcting", "witch hunt", "nexus"],
    satirical_scifi: ["satirical", "scifi", "modern", "idiom", "prose"],
    domestic_drama: ["intimate", "domestic", "dialogue", "literary", "humanist"],
  };

  const CORE_GRAMMAR_PROMPT_TERMS = [
    "ergative", "numeral", "singular", "passive", "prohibitive", "reflexive",
    "calque", "vigesimal", "evidential", "idiom", "pronoun", "version", "postposition",
    "optative", "inchoative", "fluency", "თავისი", "თურმე", "ნუ", "იქნა",
    "pro-drop", "copula", "paronym", "somatic",
  ];

  const SMALL_MODEL_MONARCH_OR_AUTHOR_RE = /\b(?:Queen\s+Tamar|King\s+Tamar|David\s+the\s+Builder|King\s+David|King\s+Vakhtang|King\s+Erekle|Shota\s+Rustaveli|Rustaveli|Vazha-Pshavela|Ilia\s+Chavchavadze|Akaki\s+Tsereteli|Galaktion\s+Tabidze|Erekle\s+II)\b/i;
  const SMALL_MODEL_LANDMARK_RE = /\b(?:Tbilisi|Mtskheta|Svaneti|Svetitskhoveli|Batumi|Kutaisi|Kakheti|Kazbegi|Mtkvari|Alazani|Gelati|Vardzia)\b/gi;
  const EN_NAME_TO_KA_SOURCE_STEM = [
    ["tamar", "თამარ"],
    ["david the builder", "აღმაშენებ"],
    ["king david", "დავით"],
    ["king vakhtang", "ვახტანგ"],
    ["king erekle", "ერეკლ"],
    ["rustaveli", "რუსთაველ"],
    ["vazha-pshavela", "ვაჟა"],
    ["chavchavadze", "ჭავჭავაძ"],
    ["tsereteli", "წერეთ"],
    ["tabidze", "ტაბიძ"],
    ["erekle", "ერეკლ"],
    ["svetitskhoveli", "სვეტიცხოვ"],
    ["mtskheta", "მცხეთ"],
    ["svaneti", "სვანეთ"],
    ["gelati", "გელათ"],
    ["vardzia", "ვარძი"],
  ];

  function readCache() {
    if (typeof localStorage === "undefined") return null;
    try {
      const raw = JSON.parse(localStorage.getItem(CACHE_KEY) || "null");
      if (raw && Date.now() - raw.at < CACHE_TTL) return raw.data || {};
    } catch (e) {}
    return null;
  }

  function writeCache() {
    if (typeof localStorage === "undefined") return;
    try {
      localStorage.setItem(CACHE_KEY, JSON.stringify({ at: Date.now(), data: packs }));
    } catch (e) {}
  }

  const cached = readCache();
  if (cached) Object.assign(packs, cached);

  /**
   * ReDoS safety detector for pack regex patterns.
   * Rejects nested unbounded quantifiers, huge repetition bounds, multiple `.*`
   * wildcards, regex pattern backreferences, and overly long patterns.
   */
  function regexIsRisky(source) {
    const s = String(source || "");
    if (!s || s.length > 600) return "empty or overly long pattern";
    if (/\((?:[^()]*[+*])\)\s*[+*]/.test(s)) return "nested unbounded quantifier";
    if (/\{\s*\d{3,}\s*,?\s*\d*\s*\}/.test(s)) return "quantifier bound too large";
    if (s.split(".*").length - 1 >= 2) return "multiple .* wildcards";
    if (/(?<!\\)\\[1-9]/.test(s)) return "pattern backreference not allowed";
    return null;
  }

  /**
   * Convert Python regex replacement syntax (`\1`..`\9`, `\g<1>`, `\g<0>`) to
   * JavaScript `String.prototype.replace` syntax (`$1`..`$9`, `$&`), escaping
   * literal `$` characters safely.
   */
  function normalizeJsReplacement(replacement) {
    const raw = String(replacement ?? "");
    if (!raw) return "";
    let out = raw.replace(/\$/g, "$$$$");
    out = out.replace(/\\g<0>/g, "$$&");
    out = out.replace(/\\g<([1-9][0-9]*)>/g, "$$$1");
    out = out.replace(/\\([1-9])/g, "$$$1");
    return out;
  }

  function safeRegex(source, literal) {
    const pat = String(source || "");
    if (!pat) return null;
    try {
      if (literal) {
        const escaped = pat.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
        try {
          return new RegExp("(?<![\\p{L}\\p{N}])" + escaped + "(?![\\p{L}\\p{N}])", "gu");
        } catch (e) {
          return new RegExp(escaped, "g");
        }
      }
      if (regexIsRisky(pat)) return null;
      return new RegExp(pat, "gu");
    } catch (e) {
      try {
        if (!literal && regexIsRisky(pat)) return null;
        return new RegExp(pat, "g");
      } catch (e2) {
        return null;
      }
    }
  }

  function digitSignature(text) {
    const nums = String(text || "").match(/\d+/g);
    return nums ? nums.slice().sort().join("|") : "";
  }

  function quotesPreserved(before, after) {
    for (const qch of QUOTE_CHARS_TO_PRESERVE) {
      if (before.split(qch).length !== after.split(qch).length) return false;
    }
    return true;
  }

  function getCompiledRules(items) {
    let rules = compiled.get(items);
    if (!rules) {
      rules = items.map(item => {
        const isLit = item.type === "glossary" || item.type === "ocr_fix";
        const re = (item.type === "glossary" || item.type === "ocr_fix" || item.type === "autofix" || item.type === "qa_rule")
          ? safeRegex(item.pattern || "", isLit)
          : null;
        const jsReplacement = item.type === "autofix"
          ? normalizeJsReplacement(item.replacement || "")
          : String(item.replacement ?? "");
        return { ...item, re, jsReplacement };
      });
      compiled.set(items, rules);
    }
    return rules;
  }

  /**
   * Apply deterministic glossary/ocr_fix + ReDoS-safe autofix rules from the
   * active pack, strictly preserving numeric digits and quotation marks.
   */
  function applyPackAutofix(text, lang = "ka", opts = {}) {
    if (!text || typeof text !== "string") return text || "";
    if (text.length > 200000) return text;
    const options = (opts && typeof opts === "object") ? opts : {};
    const kind = options.kind || "translate";
    const preserveDigits = options.preserveDigits !== false;
    const preserveQuotes = options.preserveQuotes !== false;
    const langCode = String(lang || "ka").trim().toLowerCase().slice(0, 2);
    const pack = options.items ? { items: options.items, enabled: true } : packs[langCode];
    if (!pack || pack.enabled === false || !Array.isArray(pack.items) || !pack.items.length) return text;

    let out = text;
    const literalType = (kind === "transcribe" || kind === "clean_scan") ? "ocr_fix" : "glossary";
    const rules = getCompiledRules(pack.items);

    for (const item of rules) {
      if (item.type !== literalType || !item.re || !item.pattern) continue;
      if (!out.includes(item.pattern)) continue;
      try {
        const next = out.replace(item.re, () => item.replacement);
        if (next === out) continue;
        if (preserveDigits && digitSignature(out) !== digitSignature(next)) continue;
        if (preserveQuotes && !quotesPreserved(out, next)) continue;
        out = next;
      } catch (e) {}
    }

    for (const item of rules) {
      if (item.type !== "autofix" || !item.re) continue;
      try {
        const next = out.replace(item.re, item.jsReplacement);
        if (next === out) continue;
        if (preserveDigits && digitSignature(out) !== digitSignature(next)) continue;
        if (preserveQuotes && !quotesPreserved(out, next)) continue;
        out = next;
      } catch (e) {}
    }

    return out;
  }

  function apply(text, lang, kind) {
    return applyPackAutofix(text, lang || "ka", { kind: kind || "translate" });
  }

  /**
   * Guard <= 9B local models against proper-noun hallucination (e.g. injecting
   * 'Queen Tamar', 'David the Builder', or 'Rustaveli' from generic prompt
   * examples when the source chunk only mentions generic 'მეფეს').
   */
  function blockLeaksUnrelatedProperNouns(blockText, sourceText = "") {
    if (!blockText) return false;
    const src = String(sourceText || "");
    const srcLow = src.toLowerCase();
    const lowBlock = String(blockText).toLowerCase();

    if (SMALL_MODEL_MONARCH_OR_AUTHOR_RE.test(blockText)) {
      let matchedAnyInSrc = false;
      let hasUnmatched = false;
      for (const [enKey, kaStem] of EN_NAME_TO_KA_SOURCE_STEM) {
        if (lowBlock.includes(enKey)) {
          if (src && (src.includes(kaStem) || srcLow.includes(enKey))) {
            matchedAnyInSrc = true;
          } else {
            hasUnmatched = true;
          }
        }
      }
      if (hasUnmatched || !matchedAnyInSrc) return true;
    }

    const landmarkHits = String(blockText).match(SMALL_MODEL_LANDMARK_RE) || [];
    if (landmarkHits.length >= 3) return true;

    return false;
  }

  /**
   * Select up to `maxBlocks` compact, domain/register-matched `prompt_block`
   * instructions from the active pack for `lang` ('ka' or 'en'), strictly
   * bounded by `maxChars` for optimal LM Studio KV-cache prefix reuse.
   *
   * - `forSmallModel: true` (<= 9B models): strictly filters out unrelated
   *   historical monarch/author/landmark examples unless literally present in
   *   `sourceText`.
   * - `forSmallModel: false` (14B–30B+ models): selects high-value literary,
   *   syntax, and domain style guidance blocks tailored to `domain` & `register`.
   */
  function selectPromptBlocks(lang = "ka", opts = {}) {
    const options = (opts && typeof opts === "object") ? opts : {};
    const langCode = String(lang || "ka").trim().toLowerCase().slice(0, 2);
    if (langCode !== "ka" && langCode !== "en") return "";
    const maxBlocks = Math.max(0, Number(options.maxBlocks ?? options.max_blocks ?? 4));
    const maxChars = Math.max(0, Number(options.maxChars ?? options.max_chars ?? 900));
    if (maxBlocks <= 0 || maxChars <= 40) return "";

    const pack = Array.isArray(options.items)
      ? { items: options.items, enabled: true }
      : packs[langCode];
    if (!pack || pack.enabled === false || !Array.isArray(pack.items) || !pack.items.length) return "";

    const domain = String(options.domain || "").trim().toLowerCase();
    const register = String(options.register || "").trim().toLowerCase();
    const forSmallModel = Boolean(options.forSmallModel ?? options.for_small_model ?? false);
    const sourceText = String(options.sourceText ?? options.source_text ?? "");

    const queryTokens = new Set(`${domain} ${register}`.match(/[a-z]{3,}/g) || []);
    // Avoid letting the grammatical term "analytical" (e.g. "analytical passive/calque") hijack nonfiction domain matching
    queryTokens.delete("analytical");
    for (const [k, kws] of Object.entries(DOMAIN_PROMPT_KEYWORDS)) {
      if (domain.includes(k) || register.includes(k)) {
        for (const kw of kws) queryTokens.add(kw);
      }
    }

    const scored = [];
    const seenTexts = new Set();
    for (let idx = 0; idx < pack.items.length; idx++) {
      const item = pack.items[idx];
      if (!item || typeof item !== "object" || item.type !== "prompt_block") continue;
      const textVal = String(item.text || item.replacement || "").trim();
      if (textVal.length < 12) continue;
      if (forSmallModel && blockLeaksUnrelatedProperNouns(textVal, sourceText)) continue;
      const normKey = textVal.replace(/\s+/g, " ").toLowerCase();
      if (seenTexts.has(normKey)) continue;
      seenTexts.add(normKey);

      const haystack = `${item.id || ""} ${item.note || ""} ${textVal}`.toLowerCase();
      let score = 0;
      for (const tok of queryTokens) {
        if (haystack.includes(tok)) score += tok.includes(" ") ? 5 : 3;
      }
      if (CORE_GRAMMAR_PROMPT_TERMS.some(term => haystack.includes(term))) score += 2;
      if (forSmallModel && textVal.length <= 220) score += 1;
      if (!forSmallModel && /iter[23]|native|literary|syntax|fluency/i.test(haystack)) score += 2;
      scored.push({ score, len: textVal.length, idx, text: textVal });
    }

    if (!scored.length) return "";
    scored.sort((a, b) => (b.score - a.score)
      || (forSmallModel ? (a.len - b.len) : (b.idx - a.idx))
      || (a.len - b.len)
      || a.text.localeCompare(b.text));

    const header = "[Active Knowledge Pack Guidance]";
    const selectedLines = [header];
    let totalLen = header.length;
    let count = 0;
    for (const entry of scored) {
      if (count >= maxBlocks) break;
      let cleanLine = "- " + entry.text.replace(/\s+/g, " ").trim();
      const maxLineBudget = maxChars - header.length - 4;
      if (cleanLine.length > maxLineBudget) {
        cleanLine = cleanLine.slice(0, Math.max(24, maxLineBudget - 4)).replace(/[ ,;]+$/, "") + "...";
      }
      if (totalLen + 1 + cleanLine.length > maxChars) continue;
      selectedLines.push(cleanLine);
      totalLen += 1 + cleanLine.length;
      count++;
    }

    return count > 0 ? selectedLines.join("\n") : "";
  }

  function buildPrompt(items, source = "", opts = {}) {
    const langCode = String(opts.lang || "ka").trim().toLowerCase().slice(0, 2);
    const src = String(source || "");
    const glossary = items
      .filter(i => i && i.type === "glossary" && i.pattern && (!src || src.includes(i.pattern)))
      .slice(0, 30)
      .map(i => `- ${i.pattern} → ${i.replacement}`);
    const blockStr = selectPromptBlocks(langCode, {
      items,
      domain: opts.domain || "",
      register: opts.register || "",
      forSmallModel: Boolean(opts.forSmallModel ?? opts.for_small_model ?? false),
      sourceText: src,
      maxBlocks: opts.maxBlocks ?? 4,
      maxChars: opts.maxChars ?? 1600,
    });
    return [glossary.length ? "TRAINED GLOSSARY:\n" + glossary.join("\n") : "", blockStr]
      .filter(Boolean)
      .join("\n\n")
      .slice(0, 3200);
  }

  function promptAddendum(lang, source = "", opts = {}) {
    const langCode = String(lang || "ka").trim().toLowerCase().slice(0, 2);
    const pack = packs[langCode];
    if (!pack || pack.enabled === false) return "";
    return buildPrompt(pack.items || [], source, { ...opts, lang: langCode });
  }

  function qaFindings(text, lang, maxFindings = 8) {
    const langCode = String(lang || "ka").trim().toLowerCase().slice(0, 2);
    const pack = packs[langCode];
    const out = [];
    if (!text || !pack || pack.enabled === false || !Array.isArray(pack.items)) return out;
    const rules = getCompiledRules(pack.items);
    for (const item of rules) {
      if (out.length >= maxFindings) break;
      if (item.type !== "qa_rule" || !item.re) continue;
      item.re.lastIndex = 0;
      try {
        if (item.re.test(text)) out.push({ message: item.replacement, severity: item.severity || "warn" });
      } catch (e) {}
    }
    return out;
  }

  function setPack(lang, packData) {
    const language = String(lang || "ka").trim().toLowerCase().slice(0, 2);
    if (!packData || typeof packData !== "object") {
      delete packs[language];
      return null;
    }
    const items = Array.isArray(packData.items) ? packData.items : [];
    packs[language] = {
      items,
      prompt: packData.prompt || buildPrompt(items, "", { lang: language }),
      version: Number(packData.version) || 0,
      enabled: packData.enabled !== false,
    };
    return packs[language];
  }

  function getPack(lang) {
    const language = String(lang || "ka").trim().toLowerCase().slice(0, 2);
    return packs[language] || null;
  }

  async function load(lang) {
    const language = String(lang || "ka").trim().toLowerCase().slice(0, 2);
    const revision = (loadRevision[language] = (loadRevision[language] || 0) + 1);

    // 1. Try fetching directly from Supabase Cloud (works on GitHub Pages & mobile!)
    if (win && win.LuminaStore && win.LuminaStore.fetchActiveEnginePack) {
      try {
        const cloudPack = await win.LuminaStore.fetchActiveEnginePack(language);
        if (loadRevision[language] !== revision) return packs[language] || null;
        if (cloudPack && Array.isArray(cloudPack.items)) {
          packs[language] = {
            items: cloudPack.items,
            prompt: buildPrompt(cloudPack.items, "", { lang: language }),
            version: cloudPack.version || 0,
            enabled: cloudPack.enabled !== false,
          };
          writeCache();
          return packs[language];
        }
      } catch (e) {}
    }

    if (typeof fetch !== "function") return null;

    // 2. Fall back to local server /api/engine-pack if running locally
    try {
      const apiBase = (win && win.LUMINA_RUNTIME_CONFIG?.API_URL)
        ? win.LUMINA_RUNTIME_CONFIG.API_URL.replace(/\/+$/, "")
        : (typeof location !== "undefined" && (location.hostname.endsWith("github.io") || location.protocol === "file:")
          ? "https://92.5.71.162.sslip.io"
          : "");
      const res = await fetch((apiBase || "") + "/api/engine-pack?language=" + encodeURIComponent(language), {
        headers: { Accept: "application/json" },
        signal: typeof AbortSignal !== "undefined" && AbortSignal.timeout ? AbortSignal.timeout(8000) : undefined,
      });
      if (res.ok) {
        const data = await res.json();
        if (loadRevision[language] !== revision) return packs[language] || null;
        packs[language] = {
          items: data.items || [],
          prompt: data.prompt || "",
          version: data.version || 0,
          enabled: data.enabled !== false,
        };
        writeCache();
        return packs[language];
      }
    } catch (e) {}

    // 3. Static bundled active_pack_{lang}.json fallback (zero backend dependency on GitHub Pages / offline)
    if (typeof location !== "undefined" && location.protocol !== "file:") {
      try {
        const staticRes = await fetch(`data/training/active_pack_${encodeURIComponent(language)}.json`, {
          headers: { Accept: "application/json" },
          signal: typeof AbortSignal !== "undefined" && AbortSignal.timeout ? AbortSignal.timeout(5000) : undefined,
        });
        if (staticRes.ok) {
          const data = await staticRes.json();
          if (loadRevision[language] !== revision) return packs[language] || null;
          if (data && Array.isArray(data.items)) {
            packs[language] = {
              items: data.items,
              prompt: buildPrompt(data.items, "", { lang: language }),
              version: data.version || 0,
              enabled: data.enabled !== false,
            };
            writeCache();
            return packs[language];
          }
        }
      } catch (e) {}
    }

    return null; // offline → built-in engine only
  }

  const api = {
    apply,
    applyPackAutofix,
    selectPromptBlocks,
    blockLeaksUnrelatedProperNouns,
    promptAddendum,
    qaFindings,
    regexIsRisky,
    normalizeJsReplacement,
    setPack,
    getPack,
    load,
    version: (l) => (packs[String(l || "ka").trim().toLowerCase().slice(0, 2)] || {}).version || 0,
  };

  if (isBrowser) {
    win.EngbotPack = api;

    // Wrap the built-in Georgian rule engine so trained rules run last.
    function wrap() {
      if (typeof win.applyKaRuleEngine !== "function" || win.applyKaRuleEngine.__packWrapped) return false;
      const builtin = win.applyKaRuleEngine;
      const wrapped = function (text) {
        return apply(builtin(text), "ka", "translate");
      };
      wrapped.__packWrapped = true;
      wrapped.builtin = builtin;
      win.applyKaRuleEngine = wrapped;
      return true;
    }

    let tries = 0;
    const timer = setInterval(() => {
      if (wrap() || ++tries > 40) clearInterval(timer);
    }, 250);
    wrap();

    if (typeof win.addEventListener === "function") {
      win.addEventListener("engbot:pack-updated", event => { void load(event.detail?.language || "ka"); });
      win.addEventListener("focus", () => { void load("ka"); void load("en"); });
    }
    let subscriptionAttempts = 0;
    const subscriptionTimer = setInterval(() => {
      const client = win.LuminaStore?.getClient?.();
      if (!client) { if (++subscriptionAttempts >= 60) clearInterval(subscriptionTimer); return; }
      clearInterval(subscriptionTimer);
      client.channel("active-language-packs").on("postgres_changes", { event: "*", schema: "public", table: "engine_active" }, payload => {
        const language = payload.new?.language || payload.old?.language;
        if (language) void load(language);
      }).subscribe();
      client.auth.onAuthStateChange(() => { setTimeout(() => { void load("ka"); void load("en"); }, 0); });
    }, 1000);
    void load("ka");
    void load("en");
  }

  return api;
});
