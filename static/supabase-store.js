/* ──────────────────────────────────────────────────────────────────────────────
 * Lumina studio ← Supabase book store
 *
 * The vendored studio SPA used to keep every book in IndexedDB
 * (`LuminaAudioStudioDB_v12`), which meant the React library pages and the
 * studio saw two different shelves. This module makes the studio read and write
 * the SAME Supabase tables the React app uses (`public.books` + `public.chapters`
 * in the external project), so a PDF imported anywhere shows up everywhere and
 * survives a browser wipe.
 *
 * It exposes ONE object, `window.LuminaStore`, with exactly the four operations
 * the studio needs. `static/app.js` delegates its old IndexedDB functions to it
 * and keeps IndexedDB as an offline fallback when nobody is signed in.
 *
 * Studio book shape (unchanged — this is the contract app.js relies on):
 *   { id, title, author, coverUrl, chapters: [{ id, title, text, text_ka, … }],
 *     translatedLangs, dateAdded, lastPlayedChapterId, progressPct }
 *
 * Row mapping:
 *   books.slug      ← studio book id            books.metadata ← studio-only fields
 *   chapters.*      ← chapter text/title/words  chapters.metadata ← text_ka, ids, …
 * ────────────────────────────────────────────────────────────────────────────── */
(function () {
  "use strict";

  var runtimeConfig = (typeof window !== "undefined" && window.LUMINA_RUNTIME_CONFIG) || {};
  var cachedUrl = typeof localStorage !== "undefined" ? localStorage.getItem("lumina_supabase_url") : null;
  if (cachedUrl && (cachedUrl.startsWith("http://") || cachedUrl.includes("supabase.co"))) {
    try { localStorage.removeItem("lumina_supabase_url"); localStorage.removeItem("lumina_supabase_anon_key"); } catch (_) {}
    cachedUrl = null;
  }
  var URL_ = runtimeConfig.SUPABASE_URL || cachedUrl || "https://92.5.71.162.sslip.io";
  var KEY = runtimeConfig.SUPABASE_ANON_KEY ||
            (typeof localStorage !== "undefined" && localStorage.getItem("lumina_supabase_anon_key")) ||
            "sb_publishable_qYeXVnqCOngD3NkLzWChmk_wCsIHevt";

  // If KEY starts with sb_ (opaque string, not JWT), strip Bearer KEY from headers.
  function patchedFetch(input, init) {
    var isReq = typeof Request !== "undefined" && input instanceof Request;
    var headers = new Headers(isReq ? input.headers : undefined);
    if (init && init.headers) {
      new Headers(init.headers).forEach(function (value, name) {
        headers.set(name, value);
      });
    }
    if (headers.get("Authorization") === "Bearer " + KEY && KEY.startsWith("sb_")) {
      headers.delete("Authorization");
    }
    headers.set("apikey", KEY);
    var options = Object.assign({}, init, { headers: headers });
    if (isReq) {
      return fetch(new Request(input, options));
    }
    return fetch(input, options);
  }

  var client = null;
  var userId = null;
  var libraryChannel = null;
  var incrementalLibrary = null;
  var revisionSupported = true;
  var saveQueue = Promise.resolve();
  var libraryChangeCallback = null;
  var channelGeneration = 0;

  async function libraryRevision(ownerId) {
    if (!revisionSupported) return null;
    var result = await client.rpc('get_library_revision');
    if (result.error) {
      // Old deployments retain manifest reconciliation until SQL is installed.
      if (result.error.code === 'PGRST202' || result.error.code === '42883') {
        revisionSupported = false;
        return null;
      }
      throw result.error;
    }
    return ownerId === userId ? String(result.data) : null;
  }

  function sdk() {
    // The UMD bundle publishes `window.supabase` (the module namespace).
    return typeof window.supabase !== "undefined" && window.supabase.createClient
      ? window.supabase
      : null;
  }

  function purgeStorageQuotaPressure(aggressive) {
    try {
      var keysToRemove = [];
      for (var i = 0; i < localStorage.length; i++) {
        var k = localStorage.key(i);
        if (!k) continue;
        var val = null;
        try { val = localStorage.getItem(k); } catch (e) {}
        if (k.indexOf("lumina_tjob_") === 0) {
          // Preserve compact active resumable translation job pointers (full checkpoints live in IndexedDB).
          // Only purge legacy bloated pre-IndexedDB blobs (> 8KB) or corrupt/non-running stale entries.
          var keepJob = false;
          if (val && val.length <= 8000) {
            try {
              var parsedJob = JSON.parse(val);
              if (parsedJob && parsedJob.status === "running" && (!aggressive || val.length <= 1024)) {
                keepJob = true;
              }
            } catch (_) {}
          }
          if (!keepJob) keysToRemove.push(k);
        } else if (k.indexOf("temp_") === 0 || k.indexOf("cached_") === 0 || (aggressive && k.indexOf("engbot_pack_") === 0)) {
          keysToRemove.push(k);
        } else {
          if (val && val.length > 40000 && k.indexOf("sb-") !== 0 && k.indexOf("lumina_account_settings_") !== 0 && k.indexOf("lumina_saved_") !== 0 && k.indexOf("gemini") === -1 && k.indexOf("groq") === -1 && k.indexOf("openrouter") === -1 && k.indexOf("mistral") === -1 && k.indexOf("custom") === -1 && k.indexOf("lumina_el_") === -1) {
            keysToRemove.push(k);
          }
        }
      }
      for (var j = 0; j < keysToRemove.length; j++) {
        localStorage.removeItem(keysToRemove[j]);
      }
      if (keysToRemove.length > 0) {
        console.info("[Storage] Purged " + keysToRemove.length + " bloated keys from localStorage to prevent quota exhaustion.");
      }
    } catch (e) {
      console.warn("[Storage] Purge error:", e);
    }
  }
  // Immediately free any quota bloat without discarding compact active translation job pointers
  purgeStorageQuotaPressure(false);
  window.purgeStorageQuotaPressure = purgeStorageQuotaPressure;

  function createResilientAuthStorage() {
    var mem = {};
    return {
      getItem: function (k) {
        try {
          var v = localStorage.getItem(k);
          if (v !== null && v !== undefined) return v;
        } catch (e) {}
        try {
          var sv = sessionStorage.getItem(k);
          if (sv !== null && sv !== undefined) return sv;
        } catch (e) {}
        return mem[k] !== undefined ? mem[k] : null;
      },
      setItem: function (k, v) {
        try {
          localStorage.setItem(k, v);
          return;
        } catch (e) {
          console.warn("[LuminaStore] localStorage.setItem hit quota limit — auto-purging bloated keys...", e);
          purgeStorageQuotaPressure(true);
          try {
            localStorage.setItem(k, v);
            return;
          } catch (e2) {
            console.warn("[LuminaStore] localStorage still full after purge, routing to sessionStorage...", e2);
            try {
              sessionStorage.setItem(k, v);
              return;
            } catch (e3) {
              console.warn("[LuminaStore] sessionStorage full, routing to in-memory...", e3);
              mem[k] = v;
            }
          }
        }
      },
      removeItem: function (k) {
        try { localStorage.removeItem(k); } catch (e) {}
        try { sessionStorage.removeItem(k); } catch (e) {}
        delete mem[k];
      }
    };
  }

  function ensureClient() {
    if (!client) {
      var lib = sdk();
      if (!lib) return null;
      client = lib.createClient(URL_, KEY, {
        global: { fetch: patchedFetch },
        auth: {
          persistSession: true,
          autoRefreshToken: true,
          detectSessionInUrl: false,
          storage: createResilientAuthStorage(),
        },
      });
    }
    return client;
  }

  function getClient() {
    return ensureClient();
  }

  async function getAccessToken(forceRefresh) {
    var c = ensureClient();
    if (!c || !c.auth) return null;
    try {
      if (forceRefresh && typeof c.auth.refreshSession === "function") {
        var refreshed = await c.auth.refreshSession();
        if (refreshed && refreshed.data && refreshed.data.session && refreshed.data.session.access_token) {
          return refreshed.data.session.access_token;
        }
      }
      if (typeof c.auth.getSession === "function") {
        var res = await c.auth.getSession();
        var sess = res && res.data && res.data.session;
        if (sess && sess.access_token) {
          var nowSec = Math.floor(Date.now() / 1000);
          var exp = Number(sess.expires_at || 0);
          if (exp && exp - nowSec < 30 && typeof c.auth.refreshSession === "function") {
            var ref = await c.auth.refreshSession();
            if (ref && ref.data && ref.data.session && ref.data.session.access_token) {
              return ref.data.session.access_token;
            }
          }
          return sess.access_token;
        }
      }
    } catch (e) {
      console.warn("[LuminaStore] getAccessToken failed:", e);
    }
    return null;
  }

  function unsubscribeLibraryChanges() {
    channelGeneration++;
    libraryChangeCallback = null;
    if (!libraryChannel || !client) {
      libraryChannel = null;
      return;
    }
    try { client.removeChannel(libraryChannel); } catch (e) {}
    libraryChannel = null;
  }

  /**
   * Subscribe to the authenticated user's library mutations. The database RLS
   * policies remain the authority; the filter only reduces unnecessary events
   * delivered to this tab. The callback receives the table and raw payload so
   * the studio can remove deleted books from its offline mirror immediately.
   */
  async function subscribeLibraryChanges(onChange) {
    unsubscribeLibraryChanges();
    var subscriptionGeneration = channelGeneration;
    if (!isReady() || !client || typeof client.channel !== "function") return false;

    var callback = typeof onChange === "function" ? onChange : function () {};
    libraryChangeCallback = callback;
    var safeUserId = String(userId || "").replace(/[^a-zA-Z0-9_-]/g, "");
    if (!safeUserId) return false;
    var compact = false;
    try {compact = await libraryRevision(userId) !== null;} catch (e) {}
    if (safeUserId !== userId || subscriptionGeneration !== channelGeneration) return false;
    var channel = client.channel("lumina-library-" + safeUserId);
    (compact ? ['library_revisions'] : ["books", "chapters", "audio_segments"]).forEach(function (table) {
      channel.on(
        "postgres_changes",
        { event: "*", schema: "public", table: table, filter: "user_id=eq." + userId },
        function (payload) {
          if (subscriptionGeneration !== channelGeneration) return;
          if (incrementalLibrary) incrementalLibrary.invalidate();
          try { callback({ table: table, payload: payload }); } catch (e) {
            console.warn("[LuminaStore] realtime callback error:", e);
          }
        },
      );
    });
    libraryChannel = channel;
    channel.subscribe(function (status) {
      if (subscriptionGeneration !== channelGeneration) return;
      if (status === 'SUBSCRIBED') {
        if (incrementalLibrary) incrementalLibrary.invalidate();
        callback({table:'library_revisions',payload:{eventType:'RECONNECT'}});
      }
      if (status === "CHANNEL_ERROR" || status === "TIMED_OUT") {
        console.warn("[LuminaStore] library realtime status:", status);
      }
    });
    return true;
  }

  /**
   * Resolve the signed-in user.
   * @returns {Promise<boolean>} true when Supabase can be used.
   */
  async function init() {
    var c = ensureClient();
    if (!c) {
      console.warn("[LuminaStore] supabase-js failed to load — using local storage only.");
      return false;
    }

    // Require an active authenticated session in the current tab/window or local user state
    var hasActiveSession = false;
    try {
      var explicitlyLoggedOut = localStorage.getItem("lumina_explicitly_logged_out") === "true";
      var sessionUser = sessionStorage.getItem("lumina_auth_user");
      var localUser = localStorage.getItem("lumina_auth_user");
      if (!explicitlyLoggedOut) {
        if (sessionUser || localUser) {
          hasActiveSession = true;
        }
      }
    } catch (e) {}

    if (!hasActiveSession) {
      unsubscribeLibraryChanges();
      userId = null;
      return false;
    }

    try {
      var res = await c.auth.getUser();
      if (res.data && res.data.user) {
        userId = res.data.user.id;
        return true;
      }
    } catch (err) {
      console.warn("[LuminaStore] auth check failed:", err);
    }

    // Check if cached session exists in sessionStorage or remembered localStorage
    try {
      var saved = sessionStorage.getItem("lumina_auth_user") || localStorage.getItem("lumina_auth_user");
      if (saved) {
        var parsed = JSON.parse(saved);
        if (parsed && parsed.id && (parsed.id.length >= 32 || !parsed.id.startsWith("usr_"))) {
          userId = parsed.id;
          return true;
        }
      }
    } catch (e) {}

    return false;
  }

  async function signIn(email, password) {
    var c = ensureClient();
    if (!c) return { error: { message: "Supabase SDK not loaded" } };
    var cleanEmail = String(email || "").trim();
    try {
      var res = await c.auth.signInWithPassword({
        email: cleanEmail,
        password: password || ""
      });
      if (!res.error && res.data && res.data.user) {
        userId = res.data.user.id;
        return { success: true, user: res.data.user, session: res.data.session };
      }
      if (res.error && res.error.message && (res.error.message.indexOf("quota") !== -1 || res.error.message.indexOf("setItem") !== -1)) {
        console.warn("[LuminaStore] signIn returned quota error — auto-purging storage and retrying...");
        purgeStorageQuotaPressure(true);
        res = await c.auth.signInWithPassword({
          email: cleanEmail,
          password: password || ""
        });
        if (!res.error && res.data && res.data.user) {
          userId = res.data.user.id;
          return { success: true, user: res.data.user, session: res.data.session };
        }
      }
      return { success: false, error: res.error };
    } catch (err) {
      if (err && err.message && (err.message.indexOf("quota") !== -1 || err.message.indexOf("setItem") !== -1)) {
        console.warn("[LuminaStore] signIn caught quota exception — auto-purging storage and retrying...");
        purgeStorageQuotaPressure(true);
        try {
          var retryRes = await c.auth.signInWithPassword({
            email: cleanEmail,
            password: password || ""
          });
          if (!retryRes.error && retryRes.data && retryRes.data.user) {
            userId = retryRes.data.user.id;
            return { success: true, user: retryRes.data.user, session: retryRes.data.session };
          }
          return { success: false, error: retryRes.error };
        } catch (e2) {
          return { success: false, error: e2 };
        }
      }
      return { success: false, error: err };
    }
  }

  async function signUp(email, password, options) {
    var c = ensureClient();
    if (!c) return { error: { message: "Supabase SDK not loaded" } };
    var cleanEmail = String(email || "").trim();
    var redirectUrl = authRedirectUrl();
    var signUpOptions = { emailRedirectTo: redirectUrl };
    if (options && typeof options === "object") {
      if (options.data) {
        signUpOptions.data = Object.assign({}, options.data);
      } else if (options.username) {
        signUpOptions.data = { username: String(options.username).trim() };
      }
      if (options.emailRedirectTo) {
        signUpOptions.emailRedirectTo = options.emailRedirectTo;
      }
    } else if (typeof options === "string" && options.trim()) {
      signUpOptions.data = { username: options.trim() };
    }
    try {
      var res = await c.auth.signUp({
        email: cleanEmail,
        password: password,
        options: signUpOptions
      });
      if (!res.error && res.data && res.data.user) {
        if (res.data.session) userId = res.data.user.id;
        return { success: true, user: res.data.user, session: res.data.session };
      }
      return { success: false, error: res.error };
    } catch (err) {
      return { success: false, error: err };
    }
  }

  async function checkUserExists(email) {
    var clean = String(email || "").trim().toLowerCase();
    if (!clean) return false;
    var c = ensureClient();
    if (c && typeof c.rpc === "function") {
      try {
        var rpcRes = await c.rpc("check_user_exists", { lookup_email: clean });
        if (rpcRes && typeof rpcRes.data === "boolean") {
          return rpcRes.data;
        }
      } catch (errRpc) {
        console.warn("[supabase-store] check_user_exists RPC warning:", errRpc);
      }
    }
    try {
      var host = (typeof window !== "undefined" && window.location && window.location.origin && !window.location.origin.includes("github.io") && !window.location.origin.includes("localhost") && !window.location.origin.includes("127.0.0.1"))
        ? window.location.origin
        : "";
      if (host) {
        var resp = await fetch(host + "/api/check-email", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ email: clean })
        });
        if (resp.ok) {
          var data = await resp.json();
          return Boolean(data && data.exists);
        }
      }
    } catch (e) {
      console.warn("[supabase-store] check-email failed:", e);
    }
    return null;
  }

  async function resetPassword(email) {
    var c = ensureClient();
    if (!c) return { error: { message: "Supabase SDK not loaded" } };
    var cleanEmail = String(email || "").trim().toLowerCase();

    var callbackUrl = authRedirectUrl("recovery");
    try {
      var res = await c.auth.resetPasswordForEmail(cleanEmail, {
        redirectTo: callbackUrl,
      });
      if (res && res.error) {
        return { success: false, error: res.error };
      }
      return { success: true };
    } catch (err) {
      return { success: false, error: err };
    }
  }

  async function updatePassword(newPassword) {
    var c = ensureClient();
    if (!c) return { error: { message: "Supabase SDK not loaded" } };
    try {
      if (!recoveryUserId) {
        try { recoveryUserId = sessionStorage.getItem("engbot_recovery_user"); } catch (e) {}
      }
      if (!recoveryUserId) throw new Error("Open a valid recovery email link before changing your password.");
      var verified = await c.auth.getUser();
      if (verified.error || verified.data?.user?.id !== recoveryUserId) throw new Error("Your recovery session expired. Request a new link.");
      var res = await c.auth.updateUser({ password: newPassword });
      if (res.error) throw res.error;
      return { success: true, user: res.data.user };
    } catch (err) {
      return { success: false, error: err };
    }
  }

  async function saveAccountSettings(settings) {
    var c = ensureClient();
    if (!c) return { success: false, error: { message: "Supabase SDK not loaded" } };
    try {
      var res = await c.auth.updateUser({
        data: { ai_settings: settings }
      });
      if (res.error) throw res.error;
      return { success: true, user: res.data.user };
    } catch (err) {
      console.warn("[LuminaStore] saveAccountSettings error:", err);
      return { success: false, error: err };
    }
  }

  async function fetchAccountSettings() {
    var c = ensureClient();
    if (!c) return null;
    try {
      var res = await c.auth.getUser();
      if (!res.error && res.data && res.data.user && res.data.user.user_metadata) {
        return res.data.user.user_metadata.ai_settings || null;
      }
    } catch (err) {
      console.warn("[LuminaStore] fetchAccountSettings error:", err);
    }
    return null;
  }

  function authRedirectUrl(type) {
    var url = new URL(window.location.href);
    url.search = "";
    url.hash = "";
    if (type) url.searchParams.set("type", type);
    return url.href;
  }

  async function resendConfirmation(email) {
    var c = ensureClient();
    if (!c) return { success: false, error: { message: "Authentication service unavailable." } };
    try {
      var res = await c.auth.resend({ type: "signup", email: String(email || "").trim(),
        options: { emailRedirectTo: authRedirectUrl() } });
      return { success: !res.error, error: res.error };
    } catch (error) { return { success: false, error: error }; }
  }

  var callbackPromise = null;
  var recoveryUserId = null;
  function clearAuthCallback() {
    recoveryUserId = null;
    callbackPromise = null;
    try { sessionStorage.removeItem("engbot_recovery_user"); } catch (e) {}
    var url = new URL(window.location.href);
    ["code", "token_hash", "type", "access_token", "refresh_token", "error", "error_code", "error_description"].forEach(function (key) { url.searchParams.delete(key); });
    url.hash = "";
    window.history.replaceState(null, "", url.pathname + url.search);
  }

  function handleRecoverySession() {
    // One exchange per link, even if auth UI rerenders during SDK initialization.
    if (callbackPromise) return callbackPromise;
    callbackPromise = (async function () {
      var c = ensureClient();
      if (!c) return { success: false, error: { message: "Authentication service unavailable. Reload to retry." } };
      var hash = new URLSearchParams(window.location.hash.replace(/^#/, ""));
      var query = new URLSearchParams(window.location.search);
      var param = function (key) { return query.get(key) || hash.get(key); };
      var type = param("type");
      try {
        if (param("error") || param("error_code") || param("error_description")) {
          throw new Error("This email link has expired or was already used. Request a new link.");
        }
        var result;
        if (param("code")) {
          result = await c.auth.exchangeCodeForSession(param("code"));
        } else if (param("token_hash") && ["signup", "email", "recovery", "invite", "email_change"].includes(type)) {
          result = await c.auth.verifyOtp({ token_hash: param("token_hash"), type: type });
        } else if (param("access_token") && param("refresh_token")) {
          result = await c.auth.setSession({ access_token: param("access_token"), refresh_token: param("refresh_token") });
        } else {
          var pending = sessionStorage.getItem("engbot_recovery_user");
          if (type !== "recovery" || !pending) throw new Error("This link is incomplete. Request a new email link.");
          result = await c.auth.getUser();
          if (result.data?.user?.id !== pending) throw new Error("Your reset session expired. Request a new recovery link.");
        }
        if (result.error) throw result.error;
        var user = result.data?.user;
        if (!user) throw new Error("This link is invalid or expired. Request a new email link.");
        userId = user.id;
        if (type === "recovery" || result.data?.redirectType === "recovery") {
          type = "recovery";
          recoveryUserId = user.id;
          sessionStorage.setItem("engbot_recovery_user", user.id);
        }
        // Remove credentials immediately; retain only recovery mode for safe refresh.
        window.history.replaceState(null, "", window.location.pathname + (type === "recovery" ? "?type=recovery" : ""));
        return { success: true, user: user, type: type };
      } catch (error) {
        return { success: false, type: type, error: error };
      }
    })();
    return callbackPromise;
  }

  async function signOut() {
    var c = ensureClient();
    if (c) {
      try { await c.auth.signOut(); } catch (e) {}
    }
    unsubscribeLibraryChanges();
    userId = null;
    if (incrementalLibrary) incrementalLibrary.clear();
    try {
      sessionStorage.removeItem("lumina_auth_user");
      sessionStorage.clear();
      localStorage.removeItem("lumina_auth_user");
      localStorage.removeItem("lumina_remember_me");
      localStorage.setItem("lumina_explicitly_logged_out", "true");
      for (var i = localStorage.length - 1; i >= 0; i--) {
        var k = localStorage.key(i);
        if (k && k.startsWith("sb-")) {
          localStorage.removeItem(k);
        }
      }
    } catch (e) {}
    if (typeof window !== "undefined" && window.parent && window.parent !== window) {
      try {
        window.parent.postMessage({ type: "engbot-logout" }, "*");
      } catch (e) {}
    }
  }

  function isReady() {
    if (!client) return false;
    if (userId) return true;
    try {
      var saved = sessionStorage.getItem("lumina_auth_user") || (localStorage.getItem("lumina_remember_me") === "true" ? localStorage.getItem("lumina_auth_user") : null);
      if (saved) {
        var parsed = JSON.parse(saved);
        if (parsed && parsed.id && (parsed.id.length >= 32 || !parsed.id.startsWith("usr_"))) {
          userId = parsed.id;
          return true;
        }
      }
    } catch (e) {}
    if (typeof currentUser !== "undefined" && currentUser && currentUser.id && (currentUser.id.length >= 32 || !currentUser.id.startsWith("usr_"))) {
      userId = currentUser.id;
      return true;
    }
    return false;
  }

  function wordCount(text) {
    return String(text || "").split(/\s+/).filter(Boolean).length;
  }

  // ── row → studio object ──────────────────────────────────────────────────
  function toStudioBook(bookRow, chapterRows) {
    var meta = bookRow.metadata || {};
    var flattenedExtra = (meta.extra && meta.extra.extra)
      ? Object.assign({}, meta.extra, meta.extra.extra)
      : (meta.extra || {});
    var chapters = (chapterRows || [])
      .slice()
      .sort(function (a, b) {
        return a.chapter_index - b.chapter_index;
      })
      .map(function (row) {
        var cmeta = row.metadata || {};
        var chapter = Object.assign({}, cmeta.extra || {}, {
          id: cmeta.studio_id !== undefined && cmeta.studio_id !== null
            ? cmeta.studio_id
            : row.chapter_index + 1,
          title: row.title,
          text: row.text_content,
          word_count: row.word_count,
          status: row.status,
        });
        if (cmeta.text_ka) chapter.text_ka = cmeta.text_ka;
        if (cmeta.estimated_duration_sec) {
          chapter.estimated_duration_sec = cmeta.estimated_duration_sec;
        }
        chapter.row_id = row.id;
        return chapter;
      });

    return Object.assign({}, flattenedExtra, {
      id: bookRow.slug || bookRow.id,
      row_id: bookRow.id,
      user_id: bookRow.user_id,
      title: bookRow.title,
      author: bookRow.author || "Unknown author",
      source_filename: bookRow.source_filename || null,
      pdf_path: bookRow.pdf_path || null,
      page_count: bookRow.page_count || null,
      // Older saves left the column at its English default; retain explicit studio metadata.
      language: flattenedExtra.lang || flattenedExtra.language || bookRow.language || "en",
      lang: flattenedExtra.lang || flattenedExtra.language || bookRow.language || "en",
      updated_at: bookRow.updated_at,
      coverUrl: bookRow.cover_url || meta.coverUrl || "",
      chapters: chapters,
      translatedLangs: meta.translatedLangs || [],
      dateAdded: meta.dateAdded || bookRow.created_at,
      lastPlayedChapterId: meta.lastPlayedChapterId ?? (chapters[0] ? chapters[0].id : null),
      lastPlayedSentenceIndex: meta.lastPlayedSentenceIndex ?? 0,
      progressPct: meta.progressPct || 0,
      lastPlayedAt: meta.lastPlayedAt || bookRow.updated_at || null,
      bookmarks: (meta.bookmarks && typeof meta.bookmarks === "object") ? meta.bookmarks : {},
      glossary: (meta.glossary && typeof meta.glossary === "object") ? meta.glossary : null,
      extra: flattenedExtra,
    });
  }

  /**
   * Deeply sanitizes strings, arrays, and plain objects for PostgreSQL/Supabase.
   * PostgreSQL explicitly rejects code point 0 (\u0000, \x00, and literal \\u0000)
   * as well as lone UTF-16 surrogates (\uD800-\uDFFF) in text and json/jsonb columns
   * with SQLSTATE 22P05: "unsupported Unicode escape sequence".
   */
  function sanitizeForPostgres(val) {
    if (typeof val === "string") {
      var s = val;
      if (typeof s.toWellFormed === "function") {
        s = s.toWellFormed();
      } else {
        s = s.replace(/[\uD800-\uDBFF](?![\uDC00-\uDFFF])|(?<![\uD800-\uDBFF])[\uDC00-\uDFFF]/g, "");
      }
      s = s.replace(/\u0000/g, "").replace(/\\+u0000/gi, "").replace(/\\+x00/gi, "");
      s = s.replace(/\\+u[dD][89a-fA-F][0-9a-fA-F]{2}/gi, "");
      s = s.replace(/\x0C/g, "\n").replace(/[\x00-\x08\x0B\x0E-\x1F\x7F]/g, "");
      return s;
    }
    if (Array.isArray(val)) {
      return val.map(sanitizeForPostgres);
    }
    if (val !== null && typeof val === "object") {
      if (val instanceof Date) return val.toISOString();
      var res = {};
      var keys = Object.keys(val);
      for (var i = 0; i < keys.length; i++) {
        var k = keys[i];
        res[sanitizeForPostgres(k)] = sanitizeForPostgres(val[k]);
      }
      return res;
    }
    return val;
  }

  // ── studio object → rows ─────────────────────────────────────────────────
  function bookRowFrom(book) {
    var extra = Object.assign({}, book.extra || {});
    delete extra.extra;
    delete extra.updated_at;
    delete extra.user_id;
    Object.keys(book).forEach(function (k) {
      if (
        [
          "id",
          "row_id",
          "title",
          "author",
          "coverUrl",
          "chapters",
          "translatedLangs",
          "dateAdded",
          "lastPlayedChapterId",
          "lastPlayedSentenceIndex",
          "progressPct",
          "bookmarks",
          "glossary",
          "updated_at",
          "user_id",
          "extra",
        ].indexOf(k) === -1
      ) {
        extra[k] = book[k];
      }
    });
    return sanitizeForPostgres({
      user_id: userId,
      slug: String(book.id),
      title: book.title || "Untitled",
      author: book.author || null,
      language: book.lang || book.language || "en",
      source_filename: book.source_filename || (book.extra && book.extra.source_filename) || null,
      pdf_path: book.pdf_path || (book.extra && book.extra.pdf_path) || null,
      page_count: Number(book.page_count || (book.extra && book.extra.page_count) || 0) || null,
      cover_url: book.coverUrl || null,
      total_chapters: (book.chapters || []).length,
      status: "ready",
      metadata: {
        coverUrl: book.coverUrl || "",
        translatedLangs: book.translatedLangs || [],
        dateAdded: book.dateAdded || new Date().toISOString(),
        lastPlayedChapterId: book.lastPlayedChapterId ?? null,
        lastPlayedSentenceIndex: book.lastPlayedSentenceIndex ?? 0,
        progressPct: book.progressPct || 0,
        lastPlayedAt: book.lastPlayedAt || null,
        bookmarks: (book.bookmarks && typeof book.bookmarks === "object") ? book.bookmarks : {},
        glossary: (book.glossary && typeof book.glossary === "object") ? book.glossary : null,
        extra: extra,
      },
    });
  }

  function chapterRowsFrom(book, bookRowId) {
    return (book.chapters || []).map(function (chapter, index) {
      var extra = {};
      Object.keys(chapter).forEach(function (k) {
        if (
          ["id", "row_id", "title", "text", "text_ka", "word_count", "estimated_duration_sec", "status"].indexOf(
            k,
          ) === -1
        ) {
          extra[k] = chapter[k];
        }
      });
      var rawTitle = chapter.title || "Chapter " + (index + 1);
      var rawText = chapter.text || "";
      var rawTextKa = chapter.text_ka || null;
      return sanitizeForPostgres({
        book_id: bookRowId,
        user_id: userId,
        chapter_index: index,
        title: rawTitle,
        text_content: rawText,
        word_count: chapter.word_count || wordCount(rawText),
        status: chapter.status || (rawTextKa ? 'done' : 'pending') || 'pending',
        metadata: {
          studio_id: chapter.id ?? index + 1,
          text_ka: rawTextKa,
          estimated_duration_sec: chapter.estimated_duration_sec || null,
          extra: extra,
        },
      });
    });
  }

  /**
   * Paginated chapters loader so PostgREST's row cap (PGRST_MAX_ROWS) can never
   * silently truncate chapters for users with large libraries or long books.
   */
  async function fetchChaptersPaginated(bookIds) {
    if (!isReady() || !Array.isArray(bookIds) || !bookIds.length) return [];
    var allRows = [];
    // Batch book IDs to keep URL query string compact and avoid PostgREST URI limits
    for (var b = 0; b < bookIds.length; b += 25) {
      var batch = bookIds.slice(b, b + 25);
      for (var offset = 0; ; offset += 500) {
        var page = await client
          .from("chapters")
          .select("*")
          .eq("user_id", userId)
          .in("book_id", batch)
          .order("book_id")
          .order("chapter_index")
          .range(offset, offset + 499);
        if (page.error) throw page.error;
        var chunk = page.data || [];
        allRows.push.apply(allRows, chunk);
        if (chunk.length < 500) break;
      }
    }
    return allRows;
  }

  /** Fetch all chapters for a single book row ID using safe pagination. */
  async function fetchBookChapters(bookRowId) {
    if (!isReady() || !bookRowId) return [];
    return fetchChaptersPaginated([bookRowId]);
  }

  /** Every book owned by the signed-in user, in studio shape. */
  async function getAllBooks() {
    if (!isReady()) return [];
    if (window.EngbotLibrarySync) {
      if (!incrementalLibrary) incrementalLibrary = window.EngbotLibrarySync.create({
        owner: function () {return userId;},
        getRevision: libraryRevision,
        storage: window.EngbotLibrarySync.persistentStorage ? window.EngbotLibrarySync.persistentStorage(URL_) : null,
        load: async function (table, columns, ids, ownerId) {
          var records = [];
          // Paginate both manifests and content: PostgREST's row cap must never
          // make later chapters or books appear deleted or absent.
          for (var offset = 0; ; offset += 500) {
            var query = client.from(table).select(columns).eq('user_id',ownerId).order('id').range(offset,offset+499);
            if (ids) query = query.in('id',ids);
            var page = await query;
            if (page.error) throw page.error;
            records.push.apply(records,page.data || []);
            if (!page.data || page.data.length < 500) return records;
          }
        },
      });
      var snapshot;
      try {
        snapshot = await incrementalLibrary.read();
      } catch (readError) {
        var storage = window.EngbotLibrarySync.persistentStorage ? window.EngbotLibrarySync.persistentStorage(URL_) : null;
        if (storage && userId) {
          try {
            var cached = await storage.get(userId);
            if (cached && Array.isArray(cached.books) && Array.isArray(cached.chapters) && cached.books.length > 0) {
              snapshot = cached;
            }
          } catch (_) {}
        }
        if (!snapshot) {
          try {
            var directFall = await client.from("books").select("*").eq("user_id", userId).order("created_at", { ascending: true });
            if (!directFall.error && directFall.data && directFall.data.length > 0) {
              var fRows = directFall.data;
              var fChapters = await fetchChaptersPaginated(fRows.map(function (r) { return r.id; }));
              var fByBook = {};
              fChapters.forEach(function (row) { (fByBook[row.book_id] = fByBook[row.book_id] || []).push(row); });
              return fRows.map(function (row) { return toStudioBook(row, fByBook[row.id]); });
            }
          } catch (_) {}
          throw readError;
        }
      }
      if (snapshot && Array.isArray(snapshot.books) && snapshot.books.length > 0) {
        incrementalLibrary.takeDeletedBooks().forEach(function(book) {
          if (libraryChangeCallback) libraryChangeCallback({table:'books',payload:{eventType:'DELETE',old:book}});
        });
        var indexed = {};
        snapshot.chapters.forEach(function (chapter) {(indexed[chapter.book_id] ||= []).push(chapter);});
        return snapshot.books.sort(function(a,b) {return String(a.created_at).localeCompare(String(b.created_at));})
          .map(function(book) {return toStudioBook(book,indexed[book.id] || []);});
      }
      // If incremental sync reported 0 books, verify against direct PostgREST before returning empty
      try {
        var directCheck = await client.from("books").select("*").eq("user_id", userId).order("created_at", { ascending: true });
        if (!directCheck.error && directCheck.data && directCheck.data.length > 0) {
          var cRows = directCheck.data;
          var cChapters = await fetchChaptersPaginated(cRows.map(function (r) { return r.id; }));
          var cByBook = {};
          cChapters.forEach(function (row) { (cByBook[row.book_id] = cByBook[row.book_id] || []).push(row); });
          if (incrementalLibrary) incrementalLibrary.invalidate();
          return cRows.map(function (row) { return toStudioBook(row, cByBook[row.id]); });
        }
      } catch (_) {}
      return [];
    }
    var books = await client
      .from("books")
      .select("*")
      .eq("user_id", userId)
      .order("created_at", { ascending: true });
    if (books.error) throw books.error;
    var rows = books.data || [];
    if (!rows.length) return [];

    var chaptersData = await fetchChaptersPaginated(
      rows.map(function (r) {
        return r.id;
      }),
    );

    var byBook = {};
    chaptersData.forEach(function (row) {
      (byBook[row.book_id] = byBook[row.book_id] || []).push(row);
    });
    return rows.map(function (row) {
      return toStudioBook(row, byBook[row.id]);
    });
  }

  /**
   * Save only changed content. Serialize saves so older in-flight checkpoints
   * cannot finish after newer ones. Keep server-owned synthesis state intact.
   */
  async function saveBook(book) {
    if (!isReady()) return false;
    var ownerId = userId;
    var frozenBook = sanitizeForPostgres(structuredClone(book));
    var row = sanitizeForPostgres(bookRowFrom(frozenBook));
    var run = saveQueue.catch(function () {}).then(async function () {
      function checkOwner() {if (ownerId !== userId || !isReady()) throw new Error('Account changed during save');}
      checkOwner();
      if (!incrementalLibrary) await getAllBooks();
      checkOwner();
      var snapshot = incrementalLibrary ? await incrementalLibrary.read() : null;
      checkOwner();
      var existing;
      if (snapshot) existing = snapshot.books.find(function (b) {return b.slug === row.slug;});
      else {
        var found = await client.from('books').select('*').eq('user_id',ownerId).eq('slug',row.slug).maybeSingle();
        if (found.error) throw found.error;
        existing = found.data;
      }
      checkOwner();
      var bookRowId;
      try {
        if (existing) {
          bookRowId = existing.id;
          if (!window.EngbotLibrarySync || window.EngbotLibrarySync.changedRows([row],[existing],'slug').length) {
            var upd = await client.from('books').update(row).eq('id',bookRowId).eq('user_id',ownerId);
            if (upd.error) throw upd.error;
          }
        } else {
          var ins = await client.from('books').insert(row).select('id').single();
          if (ins.error) throw ins.error;
          bookRowId = ins.data.id;
        }
        checkOwner();
        var chapters = sanitizeForPostgres(chapterRowsFrom(frozenBook,bookRowId));
        var previous = snapshot ? snapshot.chapters.filter(function(c){return c.book_id===bookRowId;}) : [];
        var changed = window.EngbotLibrarySync ? window.EngbotLibrarySync.changedRows(chapters,previous,'chapter_index') : chapters;
        changed = changed.map(function(chapter) {
          var old = previous.find(function(c){return c.chapter_index===chapter.chapter_index;});
          var resolvedStatus = chapter.status || (old ? old.status : null) || (chapter.metadata?.text_ka ? 'done' : 'pending') || 'pending';
          if (old && (old.text_content!==chapter.text_content || (old.metadata?.text_ka || null)!==chapter.metadata.text_ka)) {
            return Object.assign({},chapter,{status: 'pending'});
          }
          return Object.assign({},chapter,{status: resolvedStatus});
        });
        for (var start=0;start<changed.length;start+=50) {
          checkOwner();
          var batch = sanitizeForPostgres(changed.slice(start,start+50));
          var saved = await client.from('chapters').upsert(batch,{onConflict:'book_id,chapter_index'});
          if (saved.error) throw saved.error;
        }
        checkOwner();
        if (!snapshot || previous.some(function(c){return c.chapter_index>=chapters.length;})) {
          var removed = await client.from('chapters').delete().eq('book_id',bookRowId).eq('user_id',ownerId).gte('chapter_index',chapters.length);
          if (removed.error) throw removed.error;
        }
        return true;
      } finally {if(incrementalLibrary)incrementalLibrary.invalidate();}
    });
    saveQueue = run;
    return run;
  }

  var UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

  function isUuidString(val) {
    return UUID_RE.test(String(val || "").trim());
  }

  /**
   * Matches a book by studio slug or UUID row id without passing non-UUID slugs into
   * PostgreSQL's UUID `id` column (which fails with SQLSTATE 22P02).
   */
  function filterBookById(query, studioId) {
    var sid = String(studioId || "").trim();
    if (isUuidString(sid)) {
      return query.or("slug.eq." + sid + ",id.eq." + sid);
    }
    return query.eq("slug", sid);
  }

  /**
   * Delete by studio id (slug or id) — chapters cascade, storage files purged.
   * True deletion removes DB records and cleans up storage buckets (book-pdfs, book-audio, book-files).
   */
  async function deleteBook(studioId) {
    if (!isReady()) return false;
    var sid = String(studioId);
    var rowId = null;
    var pdfPath = null;

    try {
      var findRes = await filterBookById(
        client
          .from("books")
          .select("id, slug, pdf_path")
          .eq("user_id", userId),
        sid
      ).maybeSingle();
      if (findRes && findRes.data) {
        rowId = findRes.data.id;
        pdfPath = findRes.data.pdf_path;
      }
    } catch (eFind) {
      console.warn("[supabase-store] find before delete warning:", eFind);
    }

    // 1. Delete DB row (chapters cascade via foreign key in Supabase)
    try {
      if (rowId) {
        await client.from("books").delete().eq("user_id", userId).eq("id", rowId);
      }
      await client.from("books").delete().eq("user_id", userId).eq("slug", sid);
      if (isUuidString(sid)) {
        await client.from("books").delete().eq("user_id", userId).eq("id", sid);
      }
    } catch (eDel) {
      console.warn("[supabase-store] delete book row warning:", eDel);
    }
    if (incrementalLibrary) incrementalLibrary.invalidate();

    // 2. Real storage purge: remove PDFs, scans, and synthesized audio files
    var targetIds = [sid];
    if (rowId && String(rowId) !== sid) targetIds.push(String(rowId));

    for (var i = 0; i < targetIds.length; i++) {
      var tid = targetIds[i];

      // A. book-pdfs (direct source PDF & scanned pages)
      try {
        var pdfFiles = [userId + "/" + tid + ".pdf"];
        if (pdfPath && pdfFiles.indexOf(pdfPath) === -1) pdfFiles.push(pdfPath);
        await client.storage.from("book-pdfs").remove(pdfFiles);

        var scanList = await client.storage.from("book-pdfs").list(userId + "/scans/" + tid);
        if (scanList && scanList.data && scanList.data.length > 0) {
          var scanPaths = scanList.data.map(function (f) { return userId + "/scans/" + tid + "/" + f.name; });
          await client.storage.from("book-pdfs").remove(scanPaths);
        }
      } catch (ePdf) {}

      // B. book-audio (all synthesized chapter audio MP3s)
      try {
        var audioList = await client.storage.from("book-audio").list(userId + "/audio/" + tid);
        if (audioList && audioList.data && audioList.data.length > 0) {
          var audioPaths = audioList.data.map(function (f) { return userId + "/audio/" + tid + "/" + f.name; });
          await client.storage.from("book-audio").remove(audioPaths);
        }
      } catch (eAudio) {}

      // C. book-files (custom book file attachments if any)
      try {
        var bookList = await client.storage.from("book-files").list(userId + "/books/" + tid);
        if (bookList && bookList.data && bookList.data.length > 0) {
          var filePaths = bookList.data.map(function (f) { return userId + "/books/" + tid + "/" + f.name; });
          await client.storage.from("book-files").remove(filePaths);
        }
      } catch (eFiles) {}
    }

    return true;
  }

  /** Upload the original PDF into the owner's private folder. */
  async function uploadSourceFile(studioId, file) {
    if (!isReady() || !file) return null;
    var sid = String(studioId);
    var path = userId + "/" + sid + ".pdf";
    try {
      var upload = await client.storage.from("book-pdfs").upload(path, file, {
        upsert: true,
        contentType: "application/pdf",
      });
      if (upload.error) throw upload.error;
      var update = await client.from("books")
        .update({ pdf_path: path, source_filename: sanitizeForPostgres(file.name || null), status: "ready" })
        .eq("user_id", userId)
        .eq("slug", sid);
      if (update.error) throw update.error;
      return path;
    } catch (err) {
      console.warn("[LuminaStore] source file upload warning:", err);
      throw err;
    }
  }

  /** Remove legacy seeded/demo rows for this owner without touching uploads. */
  async function removeDemoBooks() {
    if (!isReady()) return 0;
    try {
      var res = await client.from("books")
        .select("id,slug,title,metadata")
        .eq("user_id", userId);
      if (res.error) throw res.error;
      var rows = (res.data || []).filter(function (row) {
        var meta = row.metadata || {};
        var extra = meta.extra || {};
        return String(row.slug || "").indexOf("classic_") === 0 ||
          String(extra.source || "").toLowerCase() === "demo" ||
          String(extra.source || "").toLowerCase() === "seed";
      });
      for (var i = 0; i < rows.length; i++) {
        await deleteBook(rows[i].slug || rows[i].id);
      }
      return rows.length;
    } catch (err) {
      console.warn("[LuminaStore] demo cleanup warning:", err);
      return 0;
    }
  }

  /**
   * Lightweight progress updater: updates only book metadata without touching chapters.
   * Prevents database lockups, high latency, and chapter thrashing during playback.
   */
  async function updateProgress(studioId, progressPct, lastPlayedChapterId, lastPlayedSentenceIndex) {
    if (!isReady()) return false;
    var sid = String(studioId);
    try {
      var bookRes = await filterBookById(
        client
          .from("books")
          .select("id, metadata")
          .eq("user_id", userId),
        sid
      ).maybeSingle();
      if (!bookRes.error && bookRes.data) {
        var meta = sanitizeForPostgres(Object.assign({}, bookRes.data.metadata || {}));
        if (progressPct !== undefined && progressPct !== null) meta.progressPct = Number(progressPct);
        if (lastPlayedChapterId !== undefined && lastPlayedChapterId !== null) meta.lastPlayedChapterId = lastPlayedChapterId;
        if (lastPlayedSentenceIndex !== undefined && lastPlayedSentenceIndex !== null) meta.lastPlayedSentenceIndex = Number(lastPlayedSentenceIndex);
        var nowIso = new Date().toISOString();
        meta.lastPlayedAt = nowIso;
        await client
          .from("books")
          .update({ metadata: sanitizeForPostgres(meta), updated_at: nowIso })
          .eq("id", bookRes.data.id)
          .eq("user_id", userId);
        return true;
      }
    } catch (e) {
      console.warn("[LuminaStore] updateProgress error:", e);
    }
    return false;
  }

  function mergeBookmarkMaps(existingMap, incomingMap) {
    var merged = Object.assign({}, (existingMap && typeof existingMap === "object") ? existingMap : {});
    var src = (incomingMap && typeof incomingMap === "object") ? incomingMap : {};
    Object.keys(src).forEach(function (slot) {
      if (String(slot).indexOf("bookmark:") !== 0) return;
      var inc = src[slot];
      if (!inc || typeof inc !== "object" || !inc.value) return;
      var cur = merged[slot];
      var incTs = Date.parse(inc.observed_at || "") || 0;
      var curTs = Date.parse((cur && cur.observed_at) || "") || 0;
      if (!cur || incTs >= curTs) {
        merged[slot] = {
          slot: slot,
          value: inc.value,
          observed_at: inc.observed_at || new Date().toISOString(),
        };
      }
    });
    return merged;
  }

  /**
   * Cross-device per-account bookmark sync on books.metadata.bookmarks.
   * Strictly scoped by user_id; merges by observed_at timestamp so concurrent devices never clobber.
   */
  async function syncBookBookmarks(studioId, bookmarksMap) {
    if (!isReady() || !studioId) return null;
    var sid = String(studioId);
    try {
      var bookRes = await filterBookById(
        client
          .from("books")
          .select("id, metadata")
          .eq("user_id", userId),
        sid
      )
        .maybeSingle()
        .abortSignal(AbortSignal.timeout(8000));
      if (bookRes.error || !bookRes.data) return null;
      var meta = sanitizeForPostgres(Object.assign({}, bookRes.data.metadata || {}));
      meta.bookmarks = sanitizeForPostgres(mergeBookmarkMaps(meta.bookmarks, bookmarksMap));
      var nowIso = new Date().toISOString();
      var upd = await client
        .from("books")
        .update({ metadata: sanitizeForPostgres(meta), updated_at: nowIso })
        .eq("id", bookRes.data.id)
        .eq("user_id", userId)
        .abortSignal(AbortSignal.timeout(8000));
      if (upd.error) throw upd.error;
      return meta.bookmarks;
    } catch (e) {
      console.warn("[LuminaStore] syncBookBookmarks error:", e);
      return null;
    }
  }

  /**
   * Fetch per-account cloud bookmarks stored in books.metadata.bookmarks.
   */
  async function fetchBookBookmarks(studioId) {
    if (!isReady() || !studioId) return null;
    var sid = String(studioId);
    try {
      var bookRes = await filterBookById(
        client
          .from("books")
          .select("metadata")
          .eq("user_id", userId),
        sid
      )
        .maybeSingle()
        .abortSignal(AbortSignal.timeout(8000));
      if (bookRes.error || !bookRes.data) return null;
      var meta = bookRes.data.metadata || {};
      return (meta.bookmarks && typeof meta.bookmarks === "object") ? meta.bookmarks : {};
    } catch (e) {
      console.warn("[LuminaStore] fetchBookBookmarks error:", e);
      return null;
    }
  }

  /**
   * Persist compact per-book Literary Bible / Glossary in books.metadata.glossary
   * so consistent character names & recurring terms stay synchronized across devices.
   */
  async function syncBookGlossary(studioId, glossary) {
    if (!isReady() || !studioId || !glossary || typeof glossary !== "object") return false;
    try {
      var bookRes = await filterBookById(
        client
          .from("books")
          .select("id, metadata")
          .eq("user_id", userId),
        studioId
      )
        .maybeSingle()
        .abortSignal(AbortSignal.timeout(8000));
      if (bookRes.error || !bookRes.data) return false;
      var meta = Object.assign({}, bookRes.data.metadata || {}, {
        glossary: sanitizeForPostgres(glossary),
      });
      var upd = await client
        .from("books")
        .update({ metadata: meta })
        .eq("id", bookRes.data.id)
        .eq("user_id", userId);
      return !upd.error;
    } catch (e) {
      console.warn("[LuminaStore] syncBookGlossary error:", e);
      return false;
    }
  }

  /**
   * Upload scanned page photo to Supabase Storage ('book-pdfs' / <userId>/scans/<bookId>/page_<idx>.jpg)
   * Ensures high-resolution photos are permanently stored in the cloud for re-transcription.
   */
  async function uploadScanImage(bookId, pageIndex, imageBlob) {
    if (!isReady()) return null;
    var path = userId + "/scans/" + String(bookId) + "/page_" + pageIndex + ".jpg";
    try {
      var res = await client.storage.from("book-pdfs").upload(path, imageBlob, {
        upsert: true,
        contentType: "image/jpeg",
      });
      if (res.error) throw res.error;
      var signed = await client.storage.from("book-pdfs").createSignedUrl(path, 60 * 60 * 24 * 7);
      return signed.data ? signed.data.signedUrl : null;
    } catch (err) {
      console.warn("[LuminaStore] scan upload warning:", err);
      return null;
    }
  }

  /**
   * Upload chapter audio to Supabase Storage ('book-audio' / <userId>/audio/<bookId>/<chapterId>.mp3)
   * Instant streaming playback across all devices without repeated neural synthesis.
   */
  async function uploadChapterAudio(bookId, chapterId, audioBlob) {
    if (!isReady()) return null;
    var path = userId + "/audio/" + String(bookId) + "/" + String(chapterId) + ".mp3";
    try {
      var res = await client.storage.from("book-audio").upload(path, audioBlob, {
        upsert: true,
        contentType: "audio/mpeg",
      });
      if (res.error) throw res.error;
      var signed = await client.storage.from("book-audio").createSignedUrl(path, 60 * 60 * 24 * 30);
      return signed.data ? signed.data.signedUrl : null;
    } catch (err) {
      console.warn("[LuminaStore] audio upload warning:", err);
      return null;
    }
  }

  /**
   * Asynchronous cloud job tracker in Supabase 'jobs' table.
   * Lets mobile devices offload long-running OCR and translation jobs.
   */
  async function createJob(bookId, kind, total, message) {
    if (!isReady()) return null;
    try {
      var bookRow = await filterBookById(
        client.from("books").select("id").eq("user_id", userId),
        bookId
      ).maybeSingle();
      var ins = await client.from("jobs").insert({
        user_id: userId,
        book_id: bookRow.data ? bookRow.data.id : null,
        kind: kind === "synthesize" ? "synthesize" : "parse",
        status: "running",
        progress: 0,
        total: total || 1,
        message: message || "Processing...",
        started_at: new Date().toISOString(),
      }).select("id").single();
      if (ins.error) return null;
      var jobId = ins.data.id;
      return {
        id: jobId,
        update: async function (progress, totalCount, status, msg) {
          try {
            await client.from("jobs").update({
              progress: progress,
              total: totalCount || total,
              status: status === "error" ? "failed" : (status || "running"),
              message: msg,
              updated_at: new Date().toISOString(),
              finished_at: (status === "done" || status === "failed") ? new Date().toISOString() : null,
            }).eq("id", jobId);
          } catch (e) {}
        }
      };
    } catch (e) {
      return null;
    }
  }

  /**
   * Fetches active engine rules & OCR repairs straight from Supabase Cloud.
   * Real-time distribution of Georgian & English linguistics rules.
   */
  async function fetchActiveEnginePack(lang) {
    var c = ensureClient();
    if (!c) return null;
    try {
      var targetLang = lang || "ka";
      var res = await c
        .from("engine_active")
        .select("language,version_id,enabled,engine_versions(version,items)")
        .eq("language", targetLang)
        .maybeSingle().abortSignal(AbortSignal.timeout(8000));
      if (!res.error && (!res.data || res.data.enabled === false)) return { version: 0, items: [] };
      if (!res.error && res.data && res.data.engine_versions) {
        var v = res.data.engine_versions;
        return {
          version: v.version,
          items: v.items || [],
        };
      }
    } catch (e) {
      console.warn("[LuminaStore] fetchActiveEnginePack error:", e);
    }
    return null;
  }

  window.LuminaStore = {
    init: init,
    isReady: isReady,
    getClient: getClient,
    getAccessToken: getAccessToken,
    getUserId: function () { return userId; },
    setUserId: function (id) { if (id) { userId = id; if (incrementalLibrary) incrementalLibrary.invalidate(); } },
    signIn: signIn,
    signUp: signUp,
    signOut: signOut,
    resetPassword: resetPassword,
    resetPasswordForEmail: resetPassword,
    checkUserExists: checkUserExists,
    updatePassword: updatePassword,
    handleRecoverySession: handleRecoverySession,
    resendConfirmation: resendConfirmation,
    clearAuthCallback: clearAuthCallback,
    saveAccountSettings: saveAccountSettings,
    fetchAccountSettings: fetchAccountSettings,
    getAllBooks: getAllBooks,
    fetchChaptersPaginated: fetchChaptersPaginated,
    fetchBookChapters: fetchBookChapters,
    saveBook: saveBook,
    deleteBook: deleteBook,
    updateProgress: updateProgress,
    syncBookBookmarks: syncBookBookmarks,
    fetchBookBookmarks: fetchBookBookmarks,
    syncBookGlossary: syncBookGlossary,
    uploadScanImage: uploadScanImage,
    uploadChapterAudio: uploadChapterAudio,
    uploadSourceFile: uploadSourceFile,
    removeDemoBooks: removeDemoBooks,
    subscribeLibraryChanges: subscribeLibraryChanges,
    unsubscribeLibraryChanges: unsubscribeLibraryChanges,
    createJob: createJob,
    fetchActiveEnginePack: fetchActiveEnginePack,
    sanitizeForPostgres: sanitizeForPostgres,
    invalidate: function () { if (incrementalLibrary) incrementalLibrary.invalidate(); },
  };
})();
