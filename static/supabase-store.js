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
  var bookRowIdCache = new Map();
  var lastOwnWriteAt = 0;

  var MANIFEST_PAGE_SIZE = 500;
  var CHAPTER_CONTENT_PAGE_SIZE = 15;
  var BOOK_ID_BATCH_SIZE = 8;
  var CHAPTER_UPSERT_MAX_ROWS = 15;
  var CHAPTER_UPSERT_MAX_CHARS = 600000;

  var lastSyncError = null;
  var lastSyncStatus = {
    ok: true,
    fromCache: false,
    error: null,
    isAuthError: false,
    bookCount: 0,
    timestamp: null,
  };

  function isAuthError(err) {
    if (!err) return false;
    if (err.isAuthError === true) return true;
    var status = Number(err.status || err.statusCode || 0);
    if (status === 401 || status === 403) return true;
    var code = String(err.code || "").toUpperCase();
    if (
      code === "PGRST301" ||
      code === "PGRST302" ||
      code === "42501" ||
      code === "AUTH_SESSION_MISSING" ||
      code === "INVALID_JWT" ||
      code === "SESSION_NOT_FOUND"
    ) {
      return true;
    }
    var name = String(err.name || "");
    if (name === "AuthSessionMissingError" || name === "AuthApiError") return true;
    var msg = String(err.message || err.details || err.hint || "");
    return /jwt expired|invalid jwt|not authenticated|auth session missing|invalid claim|token.*expired|unauthorized|permission denied/i.test(msg);
  }

  function makeAuthError(errOrMessage) {
    var err = errOrMessage instanceof Error
      ? errOrMessage
      : new Error(
          (errOrMessage && errOrMessage.message) ||
          (typeof errOrMessage === "string" ? errOrMessage : "Cloud session expired or missing. Please sign in again.")
        );
    err.isAuthError = true;
    if (!err.status) err.status = (errOrMessage && (errOrMessage.status || errOrMessage.statusCode)) || 401;
    if (!err.code) err.code = (errOrMessage && errOrMessage.code) || "AUTH_SESSION_MISSING";
    return err;
  }

  function isRetryableBatchError(err) {
    if (!err || isAuthError(err)) return false;
    var status = Number(err.status || err.statusCode || 0);
    if (status === 413 || status === 414 || status === 500 || status === 502 || status === 503 || status === 504) {
      return true;
    }
    var name = String(err.name || "");
    if (name === "AbortError" || name === "TimeoutError" || name === "TypeError") return true;
    var text = String(err.message || "") + " " + String(err.details || "") + " " + String(err.code || "");
    return /\b(413|414|502|503|504)\b|bad gateway|uri too long|request-uri|too big|too large|header|payload|gateway timeout|timed?\s*out|timeout|failed to fetch|networkerror|network error|load failed|fetch failed|econnreset|socket hang up|aborted/i.test(text);
  }

  function formatSyncError(err) {
    if (!err) return null;
    return {
      message: String(err.message || err.error_description || err.details || err || "Cloud sync failed"),
      code: err.code ? String(err.code) : null,
      status: Number(err.status || err.statusCode || 0) || null,
      isAuthError: isAuthError(err),
      timestamp: Date.now(),
    };
  }

  function recordSyncSuccess(bookCount) {
    lastSyncError = null;
    lastSyncStatus = {
      ok: true,
      fromCache: false,
      error: null,
      isAuthError: false,
      bookCount: Number(bookCount || 0),
      timestamp: Date.now(),
    };
  }

  function recordSyncError(err, fromCache, bookCount) {
    var formatted = formatSyncError(err);
    lastSyncError = formatted;
    lastSyncStatus = {
      ok: false,
      fromCache: Boolean(fromCache),
      error: formatted,
      isAuthError: Boolean(formatted && formatted.isAuthError),
      bookCount: Number(bookCount || 0),
      timestamp: formatted ? formatted.timestamp : Date.now(),
    };
  }

  function getPersistentStorage() {
    if (typeof window !== "undefined" && window.EngbotLibrarySync && typeof window.EngbotLibrarySync.persistentStorage === "function") {
      return window.EngbotLibrarySync.persistentStorage(URL_);
    }
    return null;
  }

  async function ensureFreshAuthSession(forceRefresh) {
    var c = ensureClient();
    if (!c || !c.auth) return { checked: false, ok: true };
    var hasGetSession = typeof c.auth.getSession === "function";
    var hasRefresh = typeof c.auth.refreshSession === "function";
    if (!hasGetSession && !hasRefresh) {
      return { checked: false, ok: true };
    }

    try {
      var session = null;
      if (forceRefresh && hasRefresh) {
        var forced = await c.auth.refreshSession();
        if (forced && forced.error) {
          return { checked: true, ok: false, error: makeAuthError(forced.error) };
        }
        session = forced && forced.data && forced.data.session ? forced.data.session : null;
      } else if (hasGetSession) {
        var res = await c.auth.getSession();
        if (res && res.error) {
          if (hasRefresh) {
            var recovered = await c.auth.refreshSession();
            session = recovered && !recovered.error && recovered.data ? recovered.data.session : null;
          }
          if (!session) {
            return { checked: true, ok: false, error: makeAuthError(res.error) };
          }
        } else {
          session = res && res.data ? res.data.session : null;
        }
        if (session && session.access_token) {
          var nowSec = Math.floor(Date.now() / 1000);
          var exp = Number(session.expires_at || 0);
          if (exp && exp - nowSec < 60 && hasRefresh) {
            var refreshed = await c.auth.refreshSession();
            if (refreshed && !refreshed.error && refreshed.data && refreshed.data.session && refreshed.data.session.access_token) {
              session = refreshed.data.session;
            } else if (exp <= nowSec) {
              return { checked: true, ok: false, error: makeAuthError((refreshed && refreshed.error) || "Supabase JWT expired") };
            }
          }
        } else if (hasRefresh) {
          var attempted = await c.auth.refreshSession();
          if (attempted && !attempted.error && attempted.data && attempted.data.session && attempted.data.session.access_token) {
            session = attempted.data.session;
          }
        }
      }

      if (!session || !session.access_token) {
        return { checked: true, ok: false, error: makeAuthError("Cloud session expired or missing. Please sign in again.") };
      }
      if (userId && session.user && session.user.id && String(session.user.id) !== String(userId)) {
        return { checked: true, ok: false, error: makeAuthError("Authenticated session does not match active account") };
      }
      return { checked: true, ok: true, session: session };
    } catch (err) {
      return { checked: true, ok: false, error: makeAuthError(err) };
    }
  }

  async function withAuthRetry(fn) {
    try {
      return await fn();
    } catch (err) {
      if (!isAuthError(err)) throw err;
      var ref = await ensureFreshAuthSession(true);
      if (ref.checked && ref.ok) {
        return await fn();
      }
      throw makeAuthError(err);
    }
  }

  async function libraryRevision(ownerId) {
    if (!revisionSupported) return null;
    return withAuthRetry(async function () {
      var result = await client.rpc('get_library_revision');
      if (result.error) {
        // Old deployments retain manifest reconciliation until SQL is installed.
        if (
          result.error.code === 'PGRST202' ||
          result.error.code === '42883' ||
          (Number(result.status || result.error.status || 0) === 404 && /get_library_revision/i.test(String(result.error.message || '')))
        ) {
          revisionSupported = false;
          return null;
        }
        throw result.error;
      }
      if (result.data === null || result.data === undefined || result.data === '') return null;
      return ownerId === userId ? String(result.data) : null;
    });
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
              var st = parsedJob && parsedJob.status;
              if (parsedJob && (st === "running" || st === "paused" || st === "failed") && (!aggressive || val.length <= 1800)) {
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
      if (client && client.auth && typeof client.auth.onAuthStateChange === "function") {
        try {
          client.auth.onAuthStateChange(function (event, session) {
            if (event === "SIGNED_OUT") {
              unsubscribeLibraryChanges();
              userId = null;
              bookRowIdCache.clear();
              if (incrementalLibrary) incrementalLibrary.clear();
              return;
            }
            if ((event === "SIGNED_IN" || event === "TOKEN_REFRESHED") && session && session.access_token && session.user && session.user.id) {
              var nextUid = session.user.id;
              if (userId && userId !== nextUid) {
                unsubscribeLibraryChanges();
                bookRowIdCache.clear();
                  if (incrementalLibrary) incrementalLibrary.clear();
              }
              userId = nextUid;
            }
          });
        } catch (_) {}
      }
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
      if (typeof c.auth.refreshSession === "function") {
        var refreshed = await c.auth.refreshSession();
        if (refreshed && !refreshed.error && refreshed.data && refreshed.data.user) {
          userId = refreshed.data.user.id;
          return true;
        }
        if (refreshed && !refreshed.error && refreshed.data && refreshed.data.session && refreshed.data.session.user) {
          userId = refreshed.data.session.user.id;
          return true;
        }
      }
    } catch (err) {
      console.warn("[LuminaStore] auth check failed:", err);
      if (c.auth && typeof c.auth.refreshSession === "function") {
        try {
          var recovered = await c.auth.refreshSession();
          var recUser = recovered && recovered.data && (recovered.data.user || (recovered.data.session && recovered.data.session.user));
          if (!recovered.error && recUser && recUser.id) {
            userId = recUser.id;
            return true;
          }
        } catch (_) {}
      }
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
    var prevUserId = userId;
    var c = ensureClient();
    if (c) {
      try { await c.auth.signOut(); } catch (e) {}
    }
    unsubscribeLibraryChanges();
    userId = null;
    bookRowIdCache.clear();
    revisionSupported = true;
    lastSyncError = null;
    lastSyncStatus = {
      ok: true,
      fromCache: false,
      error: null,
      isAuthError: false,
      bookCount: 0,
      timestamp: null,
    };
    if (incrementalLibrary) {
      if (typeof incrementalLibrary.resetCache === "function" && prevUserId) {
        try { await incrementalLibrary.resetCache(prevUserId); } catch (_) {}
      }
      incrementalLibrary.clear();
    } else if (prevUserId) {
      var st = getPersistentStorage();
      if (st && typeof st.remove === "function") {
        try { await st.remove(prevUserId); } catch (_) {}
      }
    }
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

  function singleChapterRowFrom(chapter, bookRowId, index) {
    var extra = {};
    Object.keys(chapter || {}).forEach(function (k) {
      if (
        ["id", "row_id", "title", "text", "text_ka", "word_count", "estimated_duration_sec", "status"].indexOf(
          k,
        ) === -1
      ) {
        extra[k] = chapter[k];
      }
    });
    var rawTitle = (chapter && chapter.title) || "Chapter " + (index + 1);
    var rawText = (chapter && chapter.text) || "";
    var rawTextKa = (chapter && chapter.text_ka) || null;
    return sanitizeForPostgres({
      book_id: bookRowId,
      user_id: userId,
      chapter_index: index,
      title: rawTitle,
      text_content: rawText,
      word_count: (chapter && chapter.word_count) || wordCount(rawText),
      status: (chapter && chapter.status) || (rawTextKa ? 'done' : 'pending') || 'pending',
      metadata: {
        studio_id: (chapter && chapter.id !== undefined && chapter.id !== null) ? chapter.id : index + 1,
        text_ka: rawTextKa,
        estimated_duration_sec: (chapter && chapter.estimated_duration_sec) || null,
        extra: extra,
      },
    });
  }

  function chapterRowsFrom(book, bookRowId) {
    return (book.chapters || []).map(function (chapter, index) {
      return singleChapterRowFrom(chapter, bookRowId, index);
    });
  }

  /**
   * Paginated books loader so PostgREST's row cap (PGRST_MAX_ROWS) can never
   * silently truncate large shelves.
   */
  async function fetchBooksPaginated(ownerOverride) {
    if (!isReady()) return [];
    var targetOwner = ownerOverride || userId;
    var allRows = [];
    var seenIds = new Set();
    for (var offset = 0; ; offset += MANIFEST_PAGE_SIZE) {
      var page = await withAuthRetry(async function () {
        var res = await client
          .from("books")
          .select("*")
          .eq("user_id", targetOwner)
          .order("created_at", { ascending: true })
          .order("id")
          .range(offset, offset + MANIFEST_PAGE_SIZE - 1);
        if (res.error) throw res.error;
        return res;
      });
      var chunk = page.data || [];
      var added = 0;
      for (var i = 0; i < chunk.length; i++) {
        var row = chunk[i];
        var key = row && row.id !== undefined ? String(row.id) : null;
        if (key && seenIds.has(key)) continue;
        if (key) seenIds.add(key);
        allRows.push(row);
        added++;
      }
      if (chunk.length < MANIFEST_PAGE_SIZE || added === 0) break;
    }
    return allRows;
  }

  /**
   * Paginated chapters loader with compact book_id batches, small mobile-friendly
   * chapter content pages (<= 15 rows), and adaptive page-size halving on 502/413/414/timeout.
   */
  async function fetchChaptersPaginated(bookIds) {
    if (!isReady() || !Array.isArray(bookIds) || !bookIds.length) return [];
    var allRows = [];
    var seenIds = new Set();
    for (var b = 0; b < bookIds.length; b += BOOK_ID_BATCH_SIZE) {
      var batch = bookIds.slice(b, b + BOOK_ID_BATCH_SIZE);
      var pageSize = CHAPTER_CONTENT_PAGE_SIZE;
      var offset = 0;
      while (true) {
        var chunk = null;
        while (true) {
          try {
            var page = await withAuthRetry(async function () {
              var res = await client
                .from("chapters")
                .select("*")
                .eq("user_id", userId)
                .in("book_id", batch)
                .order("book_id")
                .order("chapter_index")
                .range(offset, offset + pageSize - 1);
              if (res.error) throw res.error;
              return res;
            });
            chunk = page.data || [];
            break;
          } catch (err) {
            if (pageSize > 1 && isRetryableBatchError(err)) {
              pageSize = Math.max(1, Math.floor(pageSize / 2));
              continue;
            }
            throw err;
          }
        }
        var added = 0;
        for (var i = 0; i < chunk.length; i++) {
          var row = chunk[i];
          var key = row && row.id !== undefined ? String(row.id) : null;
          if (key && seenIds.has(key)) continue;
          if (key) seenIds.add(key);
          allRows.push(row);
          added++;
        }
        if (chunk.length < pageSize || added === 0) break;
        offset += chunk.length;
      }
    }
    return allRows;
  }

  /** Fetch all chapters for a single book row ID using safe pagination. */
  async function fetchBookChapters(bookRowId) {
    if (!isReady() || !bookRowId) return [];
    return fetchChaptersPaginated([bookRowId]);
  }

  /**
   * Explicitly clear in-memory + IndexedDB revision cache so the next read
   * performs a full authoritative cloud reconciliation.
   */
  async function invalidateLibraryCache() {
    var targetUser = userId;
    if (incrementalLibrary) {
      if (typeof incrementalLibrary.resetCache === "function") {
        await incrementalLibrary.resetCache(targetUser);
      } else {
        incrementalLibrary.invalidate({ clearStorage: true });
      }
      return true;
    }
    var st = getPersistentStorage();
    if (st && targetUser && typeof st.remove === "function") {
      try { await st.remove(targetUser); } catch (_) {}
    }
    return true;
  }

  /** Every book owned by the signed-in user, in studio shape. */
  async function getAllBooks(options) {
    if (!isReady()) return [];
    var opts = (options && typeof options === "object") ? options : {};
    var forceRefresh = Boolean(opts.forceRefresh);
    var allowCacheFallback = opts.allowCacheFallback !== false && !opts.strict;

    // Verify auth session before reading so an expired/missing JWT can never
    // silently return an empty [] RLS result and wipe local books.
    var authCheck = await ensureFreshAuthSession(false);
    if (authCheck.checked && !authCheck.ok) {
      recordSyncError(authCheck.error, false, 0);
      throw authCheck.error;
    }

    if (window.EngbotLibrarySync) {
      if (!incrementalLibrary) incrementalLibrary = window.EngbotLibrarySync.create({
        owner: function () {return userId;},
        getRevision: libraryRevision,
        batchSize: CHAPTER_CONTENT_PAGE_SIZE,
        storage: getPersistentStorage(),
        load: async function (table, columns, ids, ownerId) {
          if (ids && ids.length === 0) return [];
          var records = [];
          var seenIds = new Set();
          var pageSize = MANIFEST_PAGE_SIZE;
          // Paginate both manifests and content: PostgREST's row cap must never
          // make later chapters or books appear deleted or absent.
          for (var offset = 0; ; offset += pageSize) {
            var page = await withAuthRetry(async function () {
              var query = client.from(table).select(columns).eq('user_id', ownerId).order('id').range(offset, offset + pageSize - 1);
              if (ids) query = query.in('id', ids);
              var res = await query;
              if (res.error) throw res.error;
              return res;
            });
            var rows = page.data || [];
            var added = 0;
            for (var i = 0; i < rows.length; i++) {
              var r = rows[i];
              var key = r && r.id !== undefined ? String(r.id) : null;
              if (key && seenIds.has(key)) continue;
              if (key) seenIds.add(key);
              records.push(r);
              added++;
            }
            if (rows.length < pageSize || added === 0) return records;
          }
        },
      });
      var snapshot = null;
      var servedFromCache = false;
      try {
        snapshot = await incrementalLibrary.read({ forceRefresh: forceRefresh });
      } catch (readError) {
        if (isAuthError(readError)) {
          var retryAuth = await ensureFreshAuthSession(true);
          if (retryAuth.checked && retryAuth.ok) {
            try {
              snapshot = await incrementalLibrary.read({ forceRefresh: true });
            } catch (retryErr) {
              var authFailure = isAuthError(retryErr) ? makeAuthError(retryErr) : retryErr;
              recordSyncError(authFailure, false, 0);
              throw authFailure;
            }
          } else {
            var taggedAuth = makeAuthError(readError);
            recordSyncError(taggedAuth, false, 0);
            throw taggedAuth;
          }
        }
        if (!snapshot) {
          console.warn("[LuminaStore] Incremental cloud sync failed:", readError);
          recordSyncError(readError, false, 0);
          if (allowCacheFallback) {
            var storage = getPersistentStorage();
            if (storage && userId) {
              try {
                var cached = await storage.get(userId);
                var validOwner = !cached || cached.owner === undefined || cached.owner === userId;
                if (cached && validOwner && Array.isArray(cached.books) && Array.isArray(cached.chapters) && cached.books.length > 0) {
                  snapshot = cached;
                  servedFromCache = true;
                  recordSyncError(readError, true, cached.books.length);
                }
              } catch (_) {}
            }
          }
          if (!snapshot) {
            try {
              var fRows = await fetchBooksPaginated(userId);
              if (fRows.length > 0) {
                var fChapters = await fetchChaptersPaginated(fRows.map(function (r) { return r.id; }));
                var fByBook = {};
                fChapters.forEach(function (row) { (fByBook[row.book_id] = fByBook[row.book_id] || []).push(row); });
                var fallbackBooks = fRows.map(function (row) { return toStudioBook(row, fByBook[row.id]); });
                recordSyncSuccess(fallbackBooks.length);
                return fallbackBooks;
              }
            } catch (directErr) {
              if (isAuthError(directErr)) {
                var directAuthErr = makeAuthError(directErr);
                recordSyncError(directAuthErr, false, 0);
                throw directAuthErr;
              }
            }
            throw readError;
          }
        }
      }
      if (snapshot && Array.isArray(snapshot.books) && snapshot.books.length > 0) {
        if (!servedFromCache) {
          incrementalLibrary.takeDeletedBooks().forEach(function(book) {
            if (libraryChangeCallback) libraryChangeCallback({table:'books',payload:{eventType:'DELETE',old:book}});
          });
        }
        var indexed = {};
        snapshot.chapters.forEach(function (chapter) {(indexed[chapter.book_id] ||= []).push(chapter);});
        var resultBooks = snapshot.books.slice().sort(function(a,b) {return String(a.created_at).localeCompare(String(b.created_at));})
          .map(function(book) {return toStudioBook(book,indexed[book.id] || []);});
        if (!servedFromCache) recordSyncSuccess(resultBooks.length);
        return resultBooks;
      }
      // If incremental sync reported 0 books, re-verify auth and check PostgREST directly
      // before returning an authoritative empty library.
      var postAuth = await ensureFreshAuthSession(false);
      if (postAuth.checked && !postAuth.ok) {
        recordSyncError(postAuth.error, false, 0);
        throw postAuth.error;
      }
      try {
        var cRows = await fetchBooksPaginated(userId);
        if (cRows.length > 0) {
          var cChapters = await fetchChaptersPaginated(cRows.map(function (r) { return r.id; }));
          var cByBook = {};
          cChapters.forEach(function (row) { (cByBook[row.book_id] = cByBook[row.book_id] || []).push(row); });
          if (incrementalLibrary) incrementalLibrary.invalidate();
          var verifiedBooks = cRows.map(function (row) { return toStudioBook(row, cByBook[row.id]); });
          recordSyncSuccess(verifiedBooks.length);
          return verifiedBooks;
        }
      } catch (checkErr) {
        if (isAuthError(checkErr)) {
          var checkAuthErr = makeAuthError(checkErr);
          recordSyncError(checkAuthErr, false, 0);
          throw checkAuthErr;
        }
        recordSyncError(checkErr, false, 0);
        throw checkErr;
      }
      // Authoritative 0-book library: drain any deleted books so the last deleted
      // book is still reconciled out of local mirrors on other devices.
      incrementalLibrary.takeDeletedBooks().forEach(function(book) {
        if (libraryChangeCallback) libraryChangeCallback({table:'books',payload:{eventType:'DELETE',old:book}});
      });
      recordSyncSuccess(0);
      return [];
    }
    var rows;
    try {
      rows = await fetchBooksPaginated(userId);
    } catch (err) {
      recordSyncError(err, false, 0);
      throw isAuthError(err) ? makeAuthError(err) : err;
    }
    if (!rows.length) {
      recordSyncSuccess(0);
      return [];
    }

    var chaptersData;
    try {
      chaptersData = await fetchChaptersPaginated(
        rows.map(function (r) {
          return r.id;
        }),
      );
    } catch (chapErr) {
      recordSyncError(chapErr, false, 0);
      throw isAuthError(chapErr) ? makeAuthError(chapErr) : chapErr;
    }

    var byBook = {};
    chaptersData.forEach(function (row) {
      (byBook[row.book_id] = byBook[row.book_id] || []).push(row);
    });
    var studioBooks = rows.map(function (row) {
      return toStudioBook(row, byBook[row.id]);
    });
    recordSyncSuccess(studioBooks.length);
    return studioBooks;
  }

  function estimateChapterRowChars(chapterRow) {
    if (!chapterRow) return 0;
    var size = 256 + String(chapterRow.title || "").length + String(chapterRow.text_content || "").length;
    if (chapterRow.metadata && typeof chapterRow.metadata.text_ka === "string") {
      size += chapterRow.metadata.text_ka.length;
    }
    return size;
  }

  function chunkChaptersForUpsert(rows) {
    var batches = [];
    var current = [];
    var currentChars = 0;
    for (var i = 0; i < rows.length; i++) {
      var row = rows[i];
      var rowChars = estimateChapterRowChars(row);
      if (
        current.length > 0 &&
        (current.length >= CHAPTER_UPSERT_MAX_ROWS || currentChars + rowChars > CHAPTER_UPSERT_MAX_CHARS)
      ) {
        batches.push(current);
        current = [];
        currentChars = 0;
      }
      current.push(row);
      currentChars += rowChars;
    }
    if (current.length > 0) batches.push(current);
    return batches;
  }

  async function upsertChapterBatchAdaptive(batch, checkOwner) {
    checkOwner();
    var sanitized = sanitizeForPostgres(batch);
    try {
      await withAuthRetry(async function () {
        var saved = await client.from('chapters').upsert(sanitized, { onConflict: 'book_id,chapter_index' });
        if (saved.error) throw saved.error;
        return saved;
      });
    } catch (err) {
      if (batch.length > 1 && isRetryableBatchError(err)) {
        var mid = Math.max(1, Math.floor(batch.length / 2));
        await upsertChapterBatchAdaptive(batch.slice(0, mid), checkOwner);
        await upsertChapterBatchAdaptive(batch.slice(mid), checkOwner);
        return;
      }
      throw err;
    }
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
      var authCheck = await ensureFreshAuthSession(false);
      if (authCheck.checked && !authCheck.ok) {
        recordSyncError(authCheck.error, false, 0);
        throw authCheck.error;
      }
      if (!incrementalLibrary) {
        try {
          await getAllBooks();
        } catch (primeErr) {
          if (isAuthError(primeErr)) throw primeErr;
        }
      }
      checkOwner();
      var snapshot = null;
      if (incrementalLibrary) {
        try {
          snapshot = await incrementalLibrary.read();
        } catch (snapErr) {
          if (isAuthError(snapErr)) throw snapErr;
          snapshot = null;
        }
      }
      checkOwner();
      var existing = null;
      if (snapshot) {
        existing = snapshot.books.find(function (b) {
          return (
            (b.slug && b.slug === row.slug) ||
            (frozenBook.row_id && b.id === frozenBook.row_id) ||
            (isUuidString(row.slug) && b.id === row.slug)
          );
        });
      }
      if (!existing) {
        var found = await withAuthRetry(async function () {
          var q = filterBookById(
            client.from('books').select('*').eq('user_id', ownerId),
            frozenBook.row_id || row.slug
          ).maybeSingle();
          var res = await q;
          if (res.error) throw res.error;
          return res;
        });
        existing = found.data || null;
      }
      checkOwner();
      var bookRowId;
      try {
        if (existing) {
          bookRowId = existing.id;
          if (!window.EngbotLibrarySync || window.EngbotLibrarySync.changedRows([row],[existing],'slug').length) {
            await withAuthRetry(async function () {
              var upd = await client.from('books').update(row).eq('id',bookRowId).eq('user_id',ownerId);
              if (upd.error) throw upd.error;
              return upd;
            });
          }
        } else {
          try {
            var ins = await withAuthRetry(async function () {
              var res = await client.from('books').insert(row).select('id').single();
              if (res.error) throw res.error;
              return res;
            });
            bookRowId = ins.data.id;
          } catch (insErr) {
            if (insErr && String(insErr.code || '') === '23505') {
              var dup = await withAuthRetry(async function () {
                var res = await client.from('books').select('*').eq('user_id', ownerId).eq('slug', row.slug).maybeSingle();
                if (res.error) throw res.error;
                return res;
              });
              if (!dup.data) throw insErr;
              bookRowId = dup.data.id;
              await withAuthRetry(async function () {
                var upd2 = await client.from('books').update(row).eq('id', bookRowId).eq('user_id', ownerId);
                if (upd2.error) throw upd2.error;
                return upd2;
              });
            } else {
              throw insErr;
            }
          }
        }
        checkOwner();
        var chapters = sanitizeForPostgres(chapterRowsFrom(frozenBook,bookRowId));
        var previous = snapshot ? snapshot.chapters.filter(function(c){return c.book_id===bookRowId;}) : [];
        if (!snapshot && existing) {
          try {
            previous = await fetchBookChapters(bookRowId);
          } catch (_) {
            previous = [];
          }
        }
        var changed = window.EngbotLibrarySync ? window.EngbotLibrarySync.changedRows(chapters,previous,'chapter_index') : chapters;
        changed = changed.map(function(chapter) {
          var old = previous.find(function(c){return c.chapter_index===chapter.chapter_index;});
          var resolvedStatus = chapter.status || (old ? old.status : null) || (chapter.metadata?.text_ka ? 'done' : 'pending') || 'pending';
          if (old && (old.text_content!==chapter.text_content || (old.metadata?.text_ka || null)!==chapter.metadata.text_ka)) {
            return Object.assign({},chapter,{status: 'pending'});
          }
          return Object.assign({},chapter,{status: resolvedStatus});
        });
        var upsertBatches = chunkChaptersForUpsert(changed);
        for (var bi = 0; bi < upsertBatches.length; bi++) {
          await upsertChapterBatchAdaptive(upsertBatches[bi], checkOwner);
        }
        lastOwnWriteAt = Date.now();
        bookRowIdCache.set(ownerId + ':' + row.slug, bookRowId);
        checkOwner();
        if (!snapshot || previous.some(function(c){return c.chapter_index>=chapters.length;})) {
          await withAuthRetry(async function () {
            var removed = await client.from('chapters').delete().eq('book_id',bookRowId).eq('user_id',ownerId).gte('chapter_index',chapters.length);
            if (removed.error) throw removed.error;
            return removed;
          });
        }
        return true;
      } finally {if(incrementalLibrary)incrementalLibrary.invalidate();}
    });
    saveQueue = run;
    return run;
  }

  /**
   * O(1) single-chapter cloud delta saver for big-book translation:
   * Upserts ONLY the single translated chapter row (+ optional lightweight book
   * metadata update for translatedLangs/glossary), serialized cleanly on saveQueue
   * with retry & non-blocking failure queueing. NEVER clones, diffs, or touches
   * any of the other N-1 chapters and NEVER reads the full library manifest!
   */
  async function withBookTranslationLease(bookSlug, run) {
    if (!isReady()) throw new Error("Sign in to start a cloud translation");
    const owner = userId;
    const token = globalThis.crypto.randomUUID();
    const requestLease = async action => {
      if (!isReady() || userId !== owner) throw new Error("Account changed during translation");
      const { data, error } = await client.rpc("manage_translation_lease", {
        p_book_key: String(bookSlug), p_token: token, p_action: action,
      }).abortSignal(AbortSignal.timeout(8000));
      if (error) {
        if (error.code === "PGRST202" && action === "acquire") {
          throw new Error("Cloud translation leases are unavailable. Apply the database migration before translating.");
        }
        throw error;
      }
      return data === true;
    };
    const assertOwner = () => {
      if (!isReady() || owner !== userId) throw new DOMException("Account changed during cloud translation", "AbortError");
    };
    async function requestWithRetry(action) {
      for (let attempt = 0; ; attempt++) {
        assertOwner();
        try {
          const held = await withAuthRetry(() => requestLease(action));
          assertOwner();
          return held;
        } catch (err) {
          assertOwner();
          if (isAuthError(err) || !isRetryableBatchError(err)) throw err;
          if (attempt >= 2) throw new DOMException("Cloud save permission could not be confirmed after three attempts. Check the connection and resume.", "AbortError");
          await new Promise(resolve => setTimeout(resolve, 500 * (attempt + 1)));
        }
      }
    }
    if (!await requestWithRetry("acquire")) return run(null);
    let conflict = false;
    let renewal = null;
    let nextCheck = Date.now() + 15000;
    const check = async (force = false) => {
      assertOwner();
      if (conflict) throw new DOMException("Another session holds this book’s cloud translation lease. Pause it before resuming here.", "AbortError");
      if (renewal) return renewal;
      if (!force && Date.now() < nextCheck) return;
      // A sleeping tab can miss the 60s deadline. The database permits reacquisition
      // only when free, expired or already held by our token. Delta writes still
      // compare the source, expected translation and token in the same transaction.
      renewal = (async () => {
        if (!await requestWithRetry("renew") && !await requestWithRetry("acquire")) {
          conflict = true;
          throw new DOMException("Another session holds this book’s cloud translation lease. Pause it before resuming here.", "AbortError");
        }
        nextCheck = Date.now() + 15000;
      })().finally(() => { renewal = null; });
      return renewal;
    };
    const heartbeat = () => { void check(true).catch(() => { nextCheck = 0; }); };
    const timer = setInterval(heartbeat, 15000);
    const onVisible = () => { if (window.document?.visibilityState === "visible") heartbeat(); };
    window.document?.addEventListener?.("visibilitychange", onVisible);
    try {
      return await run({ check, token });
    } finally {
      clearInterval(timer);
      window.document?.removeEventListener?.("visibilitychange", onVisible);
      if (renewal) await renewal.catch(() => {});
      if (owner === userId) await requestLease("release").catch(() => {});
    }
  }

  function chapterMutationPrefix(owner, bookSlug) {
    const prefix = "chapter-delta:" + encodeURIComponent(owner) + ":";
    return bookSlug === undefined ? prefix : prefix + encodeURIComponent(bookSlug) + ":";
  }

  async function listPendingChapterDeltas(bookSlug) {
    const owner = userId;
    if (!owner) return [];
    const entries = await window.EngbotJobStore.listMutations(chapterMutationPrefix(owner, bookSlug));
    if (owner !== userId) throw new Error("Account changed during translation sync");
    return entries;
  }

  async function saveChapterDelta(book, chapter, chapterIndex, options) {
    if (!isReady() || !book || !chapter) return { ok: false, skipped: true };
    var opts = (options && typeof options === "object") ? options : {};
    var ownerId = userId;
    var bookSlug = String(book.id || book.slug || "");
    var idx = Number.isInteger(chapterIndex) && chapterIndex >= 0
      ? chapterIndex
      : Math.max(0, (book.chapters || []).findIndex(function (c) { return c === chapter || String(c && c.id) === String(chapter.id); }));
    if (!bookSlug || (!Number.isInteger(chapterIndex) && !(book.chapters || []).some(c => String(c.id) === String(chapter.id)))) {
      throw new Error("Chapter delta requires a stable book and chapter");
    }
    var deltaKey = chapterMutationPrefix(ownerId, bookSlug) + encodeURIComponent(String(chapter.id ?? idx));
    var cacheKey = ownerId + ":" + bookSlug;
    var frozenChapter = sanitizeForPostgres(structuredClone(chapter));
    const refined = frozenChapter.translation_state?.ka;
    if (refined?.mode === "refine") {
      if (!frozenChapter.text_ka?.trim()) throw new Error("Empty Georgian refinement cannot be saved.");
      // Legacy refinements reflowed the source before saving. Restore only that
      // exact reversible case. The database must still match the stored source.
      if (opts.replay && opts.leaseToken && refined.source && refined.source !== frozenChapter.text &&
          window.EngbotCore?.reflowNarrativeParagraphs?.(refined.source) === frozenChapter.text) {
        frozenChapter.text = refined.source;
        frozenChapter.text_content = refined.source;
      }
    }
    var translatedLangs = Array.isArray(book.translatedLangs) ? sanitizeForPostgres(book.translatedLangs.slice()) : null;
    var bookGlossary = (Array.isArray(book.glossary) || (book.glossary && typeof book.glossary === "object"))
      ? sanitizeForPostgres(book.glossary)
      : null;
    var syncMetadata = Boolean(opts.syncMetadata);
    var nonBlocking = Boolean(opts.nonBlocking);
    var knownRowId = isUuidString(book.row_id) ? book.row_id : (bookRowIdCache.get(cacheKey) || null);
    var bookMetaSnapshot = null;
    const journal = window.EngbotJobStore;
    const mutation = opts.replay || {
      mutationId: globalThis.crypto.randomUUID(),
      bookSlug,
      bookRowId: knownRowId,
      chapter: frozenChapter,
      chapterIndex: idx,
      translatedLangs,
      glossary: bookGlossary,
      syncMetadata,
      translationTelemetry: syncMetadata ? book.translation_telemetry : null,
      expectedTranslation: opts.expectedTranslation || null,
    };

    var run = saveQueue.catch(function () {}).then(async function () {
      function checkOwner() { if (ownerId !== userId || !isReady()) throw new Error("Account changed during chapter delta save"); }
      checkOwner();
      // The journal must be committed before the first request, including auth and lookups.
      if (opts.replay) {
        const live = (await listPendingChapterDeltas(bookSlug)).find(([key]) => key === deltaKey);
        if (live?.[1].mutationId !== mutation.mutationId) return { ok: false, superseded: true };
      } else {
        await journal.putMutation(deltaKey, mutation);
      }
      try {
        checkOwner();
        var authCheck = await ensureFreshAuthSession(false);
        if (authCheck.checked && !authCheck.ok) {
          recordSyncError(authCheck.error, false, 0);
          throw authCheck.error;
        }

        var bookRowId = knownRowId || bookRowIdCache.get(cacheKey) || null;
        if (!bookRowId || (!opts.leaseToken && (syncMetadata || opts.replay))) {
          var found = await withAuthRetry(async function () {
            var q = filterBookById(
              client.from("books").select("id, metadata").eq("user_id", ownerId),
              bookRowId || bookSlug
            ).maybeSingle();
            var res = await q;
            if (res.error) throw res.error;
            return res;
          });
          if (found && found.data) {
            bookRowId = found.data.id;
            bookMetaSnapshot = found.data.metadata || {};
            bookRowIdCache.set(cacheKey, bookRowId);
            if (!book.row_id) book.row_id = bookRowId;
          }
        }
        if (!opts.leaseToken && (opts.replay || syncMetadata) && bookRowId && !found?.data) {
          throw new Error("Cloud book was removed. Review the pending translation before retrying.");
        }
        if ((opts.replay || opts.leaseToken) && !bookRowId) {
          throw new Error("Pending chapter has no matching cloud book");
        }
        if (!bookRowId) {
          // Brand-new book not yet created in Supabase: insert only the book row once.
          var newBookRow = sanitizeForPostgres(bookRowFrom(book));
          try {
            var ins = await withAuthRetry(async function () {
              var res = await client.from("books").insert(newBookRow).select("id, metadata").single();
              if (res.error) throw res.error;
              return res;
            });
            bookRowId = ins.data.id;
            bookMetaSnapshot = ins.data.metadata || newBookRow.metadata || {};
          } catch (insErr) {
            if (insErr && String(insErr.code || "") === "23505") {
              var dup = await withAuthRetry(async function () {
                var res = await client.from("books").select("id, metadata").eq("user_id", ownerId).eq("slug", bookSlug).maybeSingle();
                if (res.error) throw res.error;
                return res;
              });
              if (!dup.data) throw insErr;
              bookRowId = dup.data.id;
              bookMetaSnapshot = dup.data.metadata || {};
            } else {
              throw insErr;
            }
          }
          bookRowIdCache.set(cacheKey, bookRowId);
          if (!book.row_id) book.row_id = bookRowId;
        }

        checkOwner();
        var chapterRow = singleChapterRowFrom(frozenChapter, bookRowId, idx);
        if (opts.replay && !opts.leaseToken) {
          const current = await withAuthRetry(async () => {
            const res = await client.from("chapters").select("id,text_content,metadata")
              .eq("user_id", ownerId).eq("book_id", bookRowId)
              .eq("chapter_index", idx).maybeSingle();
            if (res.error) throw res.error;
            return res.data;
          });
          if (current && (current.text_content !== chapterRow.text_content ||
              (current.metadata?.studio_id != null && String(current.metadata.studio_id) !== String(frozenChapter.id)))) {
            throw new Error("The cloud chapter changed after translation. Review before syncing.");
          }
        }
        var maxAttempts = opts.maxRetries !== undefined ? Math.max(1, Number(opts.maxRetries) + 1) : 2;
        var lastErr = null;
        for (var attempt = 0; attempt < maxAttempts; attempt++) {
          checkOwner();
          try {
            if (opts.leaseToken) {
              let bookPatch = null;
              if (syncMetadata) {
                bookPatch = {};
                if (translatedLangs) bookPatch.translatedLangs = translatedLangs;
                if (bookGlossary) bookPatch.glossary = bookGlossary;
                if (mutation.translationTelemetry) bookPatch.translation_telemetry = mutation.translationTelemetry;
              }
              await withAuthRetry(async () => {
                const saved = await client.rpc("save_translation_delta", {
                  p_book_key: bookSlug,
                  p_token: opts.leaseToken,
                  p_chapter: chapterRow,
                  p_book_patch: bookPatch,
                  p_expected: mutation.expectedTranslation,
                }).abortSignal(AbortSignal.timeout(12000));
                if (saved.error) throw saved.error;
                if (saved.data !== true) throw new Error("Cloud did not acknowledge the chapter");
                return saved;
              });
            } else {
              await upsertChapterBatchAdaptive([chapterRow], checkOwner);
            }
            lastErr = null;
            break;
          } catch (err) {
            lastErr = err;
            if (isAuthError(err) || !isRetryableBatchError(err) || attempt + 1 >= maxAttempts) {
              break;
            }
            await new Promise(function (r) { setTimeout(r, 350 * (attempt + 1)); });
          }
        }

        if (lastErr) throw lastErr;

        lastOwnWriteAt = Date.now();

        if (syncMetadata && !opts.leaseToken) {
          checkOwner();
          var mergedMeta = sanitizeForPostgres(Object.assign({}, bookMetaSnapshot || {}));
          if (translatedLangs) mergedMeta.translatedLangs = translatedLangs;
          if (bookGlossary) mergedMeta.glossary = bookGlossary;
          var nowIso = new Date().toISOString();
          await withAuthRetry(async function () {
            var upd = await client.from("books")
              .update({ metadata: mergedMeta, updated_at: nowIso })
              .eq("id", bookRowId)
              .eq("user_id", ownerId);
            if (upd.error) throw upd.error;
            return upd;
          });
          lastOwnWriteAt = Date.now();
        }

        await journal.acknowledgeMutation(deltaKey, mutation.mutationId);
        if (incrementalLibrary) incrementalLibrary.invalidate();
        return { ok: true, bookRowId: bookRowId, chapterIndex: idx };
      } catch (error) {
        if (nonBlocking && ownerId === userId && !isAuthError(error)) {
          return { ok: false, queued: true, chapterIndex: idx, error };
        }
        throw error;
      }
    });

    saveQueue = run.catch(function () {});
    return run;
  }

  async function flushPendingChapterDeltas(bookIdFilter, options = {}) {
    const owner = userId;
    if (!isReady()) throw new Error("Sign in to sync translated chapters");
    const entries = await listPendingChapterDeltas(bookIdFilter);
    let flushed = 0;
    for (const [key, entry] of entries) {
      if (owner !== userId) throw new Error("Account changed during translation sync");
      if (options.check) await options.check();
      if (entry.chapter?.translation_state?.ka?.mode === "refine" && !entry.chapter.text_ka?.trim()) {
        // Obsolete empty refinement results must never overwrite a real translation.
        // Only retire this exact empty mutation while the owner holds the book lease.
        if (options.leaseToken && options.check && entry.mutationId && !entry.chapter.metadata?.text_ka?.trim()) {
          await window.EngbotJobStore.acknowledgeMutation(key, entry.mutationId);
        }
        continue;
      }
      const result = await saveChapterDelta(
        { id: entry.bookSlug, row_id: entry.bookRowId, translatedLangs: entry.translatedLangs, glossary: entry.glossary },
        entry.chapter,
        entry.chapterIndex,
        { syncMetadata: entry.syncMetadata, nonBlocking: true, replay: entry, leaseToken: options.leaseToken }
      );
      if (result.ok) flushed++;
    }
    return { flushed, remaining: await getPendingDeltaCount(bookIdFilter) };
  }

  async function getPendingDeltaCount(bookIdFilter) {
    return (await listPendingChapterDeltas(bookIdFilter)).length;
  }


  function getLastWriteAt() {
    return lastOwnWriteAt;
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
   * Delete by studio id (slug or id) — deletes chapters + book row, evicts from
   * revision cache + IndexedDB, and purges storage files. Serialized on saveQueue
   * so an in-flight save can never resurrect a deleted book.
   */
  async function deleteBook(studioId) {
    if (!isReady()) return false;
    var ownerId = userId;
    var sid = String(studioId);

    var run = saveQueue.catch(function () {}).then(async function () {
      if (ownerId !== userId || !isReady()) throw new Error("Account changed during delete");

      var authCheck = await ensureFreshAuthSession(false);
      if (authCheck.checked && !authCheck.ok) {
        recordSyncError(authCheck.error, false, 0);
        throw authCheck.error;
      }

      var rowId = null;
      var pdfPath = null;

      try {
        var findRes = await withAuthRetry(async function () {
          var res = await filterBookById(
            client
              .from("books")
              .select("id, slug, pdf_path")
              .eq("user_id", ownerId),
            sid
          ).maybeSingle();
          if (res && res.error) throw res.error;
          return res;
        });
        if (findRes && findRes.data) {
          rowId = findRes.data.id;
          pdfPath = findRes.data.pdf_path;
        }
      } catch (eFind) {
        if (isAuthError(eFind)) {
          var findAuthErr = makeAuthError(eFind);
          recordSyncError(findAuthErr, false, 0);
          throw findAuthErr;
        }
        console.warn("[supabase-store] find before delete warning:", eFind);
      }

      // 1. Delete chapters explicitly (defense in depth alongside FK cascade + revision trigger)
      //    and then delete the book row — checking .error on every PostgREST mutation.
      try {
        var chapterTargetId = rowId || (isUuidString(sid) ? sid : null);
        if (chapterTargetId) {
          await withAuthRetry(async function () {
            var chDel = await client.from("chapters").delete().eq("user_id", ownerId).eq("book_id", chapterTargetId);
            if (chDel && chDel.error) throw chDel.error;
            return chDel;
          });
        }
        if (rowId) {
          await withAuthRetry(async function () {
            var bDelId = await client.from("books").delete().eq("user_id", ownerId).eq("id", rowId);
            if (bDelId && bDelId.error) throw bDelId.error;
            return bDelId;
          });
        }
        await withAuthRetry(async function () {
          var bDelSlug = await client.from("books").delete().eq("user_id", ownerId).eq("slug", sid);
          if (bDelSlug && bDelSlug.error) throw bDelSlug.error;
          return bDelSlug;
        });
        if (isUuidString(sid) && String(sid) !== String(rowId || "")) {
          await withAuthRetry(async function () {
            var bDelSid = await client.from("books").delete().eq("user_id", ownerId).eq("id", sid);
            if (bDelSid && bDelSid.error) throw bDelSid.error;
            return bDelSid;
          });
        }
      } catch (eDel) {
        recordSyncError(eDel, false, 0);
        throw isAuthError(eDel) ? makeAuthError(eDel) : eDel;
      }

      // 2. Evict deleted book + chapters from both in-memory cache and EngbotLibraryRevisions IndexedDB
      bookRowIdCache.delete(ownerId + ":" + sid);
      if (window.EngbotJobStore?.listMutations) {
        const entries = await listPendingChapterDeltas();
        for (const [key, entry] of entries) {
          if (entry.bookSlug === sid || (rowId && entry.bookRowId === rowId)) {
            await window.EngbotJobStore.acknowledgeMutation(key, entry.mutationId);
          }
        }
      }
      if (incrementalLibrary) {
        if (typeof incrementalLibrary.evictBook === "function") {
          try { await incrementalLibrary.evictBook(sid, rowId); } catch (_) { incrementalLibrary.invalidate(); }
        } else {
          incrementalLibrary.invalidate();
        }
      } else {
        var st = getPersistentStorage();
        if (st && ownerId) {
          try {
            var cached = await st.get(ownerId);
            if (cached && cached.owner === ownerId && Array.isArray(cached.books) && Array.isArray(cached.chapters)) {
              var dropIds = new Set();
              if (rowId) dropIds.add(String(rowId));
              var keptBooks = cached.books.filter(function (b) {
                var match = b && (String(b.id) === sid || String(b.slug || "") === sid || (rowId && String(b.id) === String(rowId)));
                if (match && b.id) dropIds.add(String(b.id));
                return !match;
              });
              var keptChapters = cached.chapters.filter(function (c) {
                return !c || !dropIds.has(String(c.book_id));
              });
              if (keptBooks.length > 0 && typeof st.set === "function") {
                await st.set(ownerId, {
                  schema: 1,
                  owner: ownerId,
                  revision: null,
                  books: keptBooks,
                  chapters: keptChapters,
                });
              } else if (typeof st.remove === "function") {
                await st.remove(ownerId);
              }
            }
          } catch (_) {
            if (typeof st.remove === "function") {
              try { await st.remove(ownerId); } catch (__) {}
            }
          }
        }
      }

      // 3. Real storage purge (best-effort): remove PDFs, scans, and synthesized audio files
      if (client && client.storage && typeof client.storage.from === "function") {
        var targetIds = [sid];
        if (rowId && String(rowId) !== sid) targetIds.push(String(rowId));

        for (var i = 0; i < targetIds.length; i++) {
          var tid = targetIds[i];

          // A. book-pdfs (direct source PDF & scanned pages)
          try {
            var pdfFiles = [ownerId + "/" + tid + ".pdf"];
            if (pdfPath && pdfFiles.indexOf(pdfPath) === -1) pdfFiles.push(pdfPath);
            await client.storage.from("book-pdfs").remove(pdfFiles);

            var scanList = await client.storage.from("book-pdfs").list(ownerId + "/scans/" + tid);
            if (scanList && scanList.data && scanList.data.length > 0) {
              var scanPaths = scanList.data.map(function (f) { return ownerId + "/scans/" + tid + "/" + f.name; });
              await client.storage.from("book-pdfs").remove(scanPaths);
            }
          } catch (ePdf) {}

          // B. book-audio (all synthesized chapter audio MP3s)
          try {
            var audioList = await client.storage.from("book-audio").list(ownerId + "/audio/" + tid);
            if (audioList && audioList.data && audioList.data.length > 0) {
              var audioPaths = audioList.data.map(function (f) { return ownerId + "/audio/" + tid + "/" + f.name; });
              await client.storage.from("book-audio").remove(audioPaths);
            }
          } catch (eAudio) {}

          // C. book-files (custom book file attachments if any)
          try {
            var bookList = await client.storage.from("book-files").list(ownerId + "/books/" + tid);
            if (bookList && bookList.data && bookList.data.length > 0) {
              var filePaths = bookList.data.map(function (f) { return ownerId + "/books/" + tid + "/" + f.name; });
              await client.storage.from("book-files").remove(filePaths);
            }
          } catch (eFiles) {}
        }
      }

      return true;
    });
    saveQueue = run;
    return run;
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
  // Retry an optimistic metadata update after another writer changes the row.
  async function editBookMetadata(studioId, change) {
    if (!isReady() || !studioId) return null;
    const owner = userId;
    for (let attempt = 0; attempt < 3; attempt++) {
      if (owner !== userId) return null;
      const current = await filterBookById(
        client.from("books").select("id, metadata, updated_at").eq("user_id", owner), String(studioId)
      ).maybeSingle().abortSignal(AbortSignal.timeout(8000));
      if (current.error) throw current.error;
      if (!current.data || owner !== userId) return null;
      const metadata = change({ ...current.data.metadata });
      if (!metadata) return current.data.metadata;
      let write = client.from("books").update({ metadata: sanitizeForPostgres(metadata) })
        .eq("id", current.data.id).eq("user_id", owner);
      if (current.data.updated_at) write = write.eq("updated_at", current.data.updated_at);
      const saved = await write.select("id").abortSignal(AbortSignal.timeout(8000));
      if (saved.error) throw saved.error;
      if (owner !== userId) return null;
      if (saved.data?.length === 1) return metadata;
    }
    throw new Error("The book changed during sync. Retry shortly.");
  }

  async function updateProgress(studioId, progressPct, lastPlayedChapterId, lastPlayedSentenceIndex) {
    const nowIso = new Date().toISOString();
    try {
      const saved = await editBookMetadata(studioId, meta => {
        if (Date.parse(meta.lastPlayedAt) > Date.parse(nowIso)) return null;
        if (progressPct !== undefined && progressPct !== null) meta.progressPct = Number(progressPct);
        if (lastPlayedChapterId !== undefined && lastPlayedChapterId !== null) meta.lastPlayedChapterId = lastPlayedChapterId;
        if (lastPlayedSentenceIndex !== undefined && lastPlayedSentenceIndex !== null) meta.lastPlayedSentenceIndex = Number(lastPlayedSentenceIndex);
        meta.lastPlayedAt = nowIso;
        return meta;
      });
      return Boolean(saved);
    } catch (error) {
      console.warn("[LuminaStore] updateProgress error:", error);
      return false;
    }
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
    try {
      const saved = await editBookMetadata(studioId, meta => {
        meta.bookmarks = mergeBookmarkMaps(meta.bookmarks, bookmarksMap);
        return meta;
      });
      return saved?.bookmarks || null;
    } catch (error) {
      console.warn("[LuminaStore] syncBookBookmarks error:", error);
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
  async function createJob(bookId, kind, total, message, existingJobId) {
    if (!isReady()) return null;
    const owner = userId;
    try {
      const bookRow = await filterBookById(
        client.from("books").select("id").eq("user_id", owner), bookId
      ).maybeSingle();
      if (bookRow.error || owner !== userId) return null;
      let jobId = existingJobId;
      if (jobId) {
        const found = await client.from("jobs").select("id,book_id")
          .eq("user_id", owner).eq("id", jobId).maybeSingle();
        if (found.error) return null;
        if (!found.data || found.data.book_id !== (bookRow.data?.id ?? null)) jobId = null;
      }
      if (!jobId) {
        const ins = await client.from("jobs").insert({
          user_id: owner,
          book_id: bookRow.data?.id ?? null,
          kind: kind === "synthesize" ? "synthesize" : "parse",
          status: "running",
          progress: 0,
          total: total || 1,
          message: message || "Processing...",
          started_at: new Date().toISOString(),
        }).select("id").single();
        if (ins.error) return null;
        jobId = ins.data.id;
      }
      return {
        id: jobId,
        async update(progress, totalCount, status, msg, diagnostics) {
          if (!isReady() || owner !== userId) return false;
          const now = new Date().toISOString();
          try {
            const result = await client.from("jobs").update({
              progress,
              total: totalCount || total,
              status: status === "error" ? "failed" : (status || "running"),
              message: msg,
              ...(diagnostics !== undefined ? {error: diagnostics ? JSON.stringify(diagnostics) : null} : {}),
              updated_at: now,
              finished_at: (status === "done" || status === "failed") ? now : null,
            }).eq("id", jobId).eq("user_id", owner);
            return !result.error;
          } catch (_) {
            return false;
          }
        }
      };
    } catch (_) {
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
      if (!res.error && res.data?.enabled === false) return { version: 0, items: [], enabled: false };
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
    loadBooks: getAllBooks,
    fetchBooksPaginated: fetchBooksPaginated,
    fetchChaptersPaginated: fetchChaptersPaginated,
    fetchBookChapters: fetchBookChapters,
    saveBook: saveBook,
    saveChapterDelta: saveChapterDelta,
    flushPendingChapterDeltas: flushPendingChapterDeltas,
    getPendingDeltaCount: getPendingDeltaCount,
    listPendingChapterDeltas: listPendingChapterDeltas,
    withBookTranslationLease: withBookTranslationLease,
    getLastWriteAt: getLastWriteAt,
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
    invalidateLibraryCache: invalidateLibraryCache,
    getLastSyncError: function () { return lastSyncError; },
    getSyncStatus: function () { return Object.assign({}, lastSyncStatus); },
    isAuthError: isAuthError,
  };
  Object.defineProperty(window.LuminaStore, "lastSyncError", {
    get: function () { return lastSyncError; },
    enumerable: true,
    configurable: true,
  });
})();
