/* Sonara PWA bootstrap: service-worker registration + loop-free update lifecycle
 * + mobile-only 1-2 tap install prompt.
 *  - PC / Desktop browsers: NEVER shows an install prompt (phone browsers only).
 *  - Android phone browsers (Chrome, Edge, Samsung Internet): captures `beforeinstallprompt`,
 *    shows a one-tap "Install" card that puts the Sonara icon on the phone home screen (no APK).
 *  - iPhone / iPad Safari: shows a 2-tap "Share -> Add to Home Screen" guide.
 *  - Hidden when already running as an installed standalone app.
 *  - Smooth SW update lifecycle (`updatefound` + `controllerchange`) with reload-loop guard.
 */
(function () {
  'use strict';

  var DISMISS_KEY = 'engbot_pwa_dismissed_until';
  var IOS_DISMISS_KEY = 'engbot_pwa_ios_dismissed_until';
  var SW_RELOAD_GUARD_KEY = 'engbot_sw_last_reload';
  var SW_RELOAD_COOLDOWN_MS = 30000;
  var SW_UPDATE_POLL_COOLDOWN_MS = 5 * 60 * 1000;
  var DAY = 24 * 60 * 60 * 1000;

  var deferredPrompt = null;
  var bannerEl = null;
  var updateBannerEl = null;
  var bannerTimer = null;
  var bannerEscHandler = null;
  var updateEscHandler = null;
  var swRegistration = null;
  var swReloading = false;
  var swControllerBound = false;
  var lastSwUpdateCheckAt = 0;

  function safeMatchMedia(query) {
    try {
      return window.matchMedia ? window.matchMedia(query) : null;
    } catch (e) { return null; }
  }

  function isStandalone() {
    try {
      var mStandalone = safeMatchMedia('(display-mode: standalone)');
      var mMinimal = safeMatchMedia('(display-mode: minimal-ui)');
      var mFullscreen = safeMatchMedia('(display-mode: fullscreen)');
      var mOverlay = safeMatchMedia('(display-mode: window-controls-overlay)');
      return Boolean(
        (mStandalone && mStandalone.matches) ||
        (mMinimal && mMinimal.matches) ||
        (mFullscreen && mFullscreen.matches) ||
        (mOverlay && mOverlay.matches) ||
        window.navigator.standalone === true
      );
    } catch (e) { return false; }
  }

  function isIOS() {
    var ua = navigator.userAgent || '';
    var iPadOS = navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1;
    return /iPad|iPhone|iPod/.test(ua) || iPadOS;
  }

  function isPhoneBrowser() {
    var ua = navigator.userAgent || '';
    // Explicitly exclude desktop operating systems (Windows / Linux desktop / macOS desktop / ChromeOS).
    if (/Windows NT|Macintosh|X11|CrOS/i.test(ua) && !isIOS() && !/Android|Mobile|Phone/i.test(ua)) {
      return false;
    }
    var mobileUa = /Android|iPhone|iPod|webOS|BlackBerry|IEMobile|Opera Mini|Mobile/i.test(ua);
    var mCoarse = safeMatchMedia('(pointer: coarse)');
    var coarse = !!(mCoarse && mCoarse.matches);
    if (isIOS()) return true;
    if (/Android/i.test(ua)) return true;
    return mobileUa && coarse;
  }

  function isIOSSafari() {
    var ua = navigator.userAgent || '';
    return isIOS() && /Safari/.test(ua) && !/CriOS|FxiOS|EdgiOS|OPiOS/.test(ua);
  }

  function dismissed(key) {
    try { return Number(localStorage.getItem(key) || 0) > Date.now(); } catch (e) { return false; }
  }

  function remember(key, days) {
    try { localStorage.setItem(key, String(Date.now() + days * DAY)); } catch (e) { /* private mode */ }
  }

  function isKa() {
    try {
      var l = (document.documentElement.lang || localStorage.getItem('engbot_ui_lang') || '').toLowerCase();
      return l.indexOf('ka') === 0;
    } catch (e) { return false; }
  }

  var T = {
    en: {
      title: 'Install Sonara on Phone',
      body: 'Add the Sonara icon to your phone home screen for instant 1-tap access — no APK needed.',
      install: 'Install',
      later: 'Not now',
      iosBody: 'Tap Share, then “Add to Home Screen” to place the Sonara icon on your home screen.',
      iosStep1: '1. Tap',
      iosStep2: '2. Choose “Add to Home Screen”',
      got: 'Got it',
      updateTitle: 'New Sonara update ready',
      updateBody: 'Refresh to activate the latest fixes and library sync improvements.',
      refresh: 'Refresh',
      dismiss: 'Later',
    },
    ka: {
      title: 'დააყენეთ Sonara ტელეფონზე',
      body: 'დაამატეთ Sonara-ის აიქონი ტელეფონის მთავარ ეკრანზე მყისიერი წვდომისთვის — APK-ის გარეშე.',
      install: 'დაყენება',
      later: 'მოგვიანებით',
      iosBody: 'დააჭირეთ გაზიარების ღილაკს, შემდეგ „Add to Home Screen“ — აიქონი დაემატება მთავარ ეკრანზე.',
      iosStep1: '1. დააჭირეთ',
      iosStep2: '2. აირჩიეთ „Add to Home Screen“',
      got: 'გასაგებია',
      updateTitle: 'Sonara-ის განახლება მზადაა',
      updateBody: 'განაახლეთ გვერდი უახლესი ფუნქციებისა და სინქრონიზაციის გასააქტიურებლად.',
      refresh: 'განახლება',
      dismiss: 'მოგვიანებით',
    },
  };

  function t(k) { return (isKa() ? T.ka : T.en)[k]; }

  function injectStyles() {
    if (document.getElementById('engbotPwaStyles')) return;
    var s = document.createElement('style');
    s.id = 'engbotPwaStyles';
    s.textContent =
      '#engbotInstallBanner,#engbotUpdateBanner{position:fixed;left:max(12px,env(safe-area-inset-left,0px));' +
      'right:max(12px,env(safe-area-inset-right,0px));bottom:calc(env(safe-area-inset-bottom,0px) + 84px);' +
      'z-index:150;max-width:460px;margin:0 auto;padding:14px 14px 12px;border-radius:20px;' +
      'background:rgba(11,15,24,.97);color:#e6e9f2;border:1px solid rgba(255,255,255,.15);' +
      'box-shadow:0 18px 46px rgba(0,0,0,.62),inset 0 1px 0 rgba(255,255,255,.1);' +
      'font-family:Inter,system-ui,sans-serif;animation:engbotPwaIn .26s ease-out}' +
      'html.theme-light #engbotInstallBanner,html.theme-light #engbotUpdateBanner{background:rgba(255,255,255,.98);color:#0f172a;border-color:rgba(15,23,42,.15);box-shadow:0 18px 44px rgba(15,23,42,.18)}' +
      '#engbotInstallBanner .ebp-row,#engbotUpdateBanner .ebp-row{display:flex;gap:12px;align-items:center}' +
      '#engbotInstallBanner img{width:48px;height:48px;border-radius:12px;flex:none;box-shadow:0 4px 14px rgba(0,0,0,.35)}' +
      '#engbotInstallBanner .ebp-t,#engbotUpdateBanner .ebp-t{font-weight:700;font-size:15px;margin:0 0 2px}' +
      '#engbotInstallBanner .ebp-b,#engbotUpdateBanner .ebp-b{font-size:12.5px;line-height:1.4;opacity:.82;margin:0}' +
      '#engbotInstallBanner .ebp-actions,#engbotUpdateBanner .ebp-actions{display:flex;gap:8px;justify-content:flex-end;margin-top:10px}' +
      '#engbotInstallBanner button,#engbotUpdateBanner button{min-height:44px;min-width:44px;padding:0 18px;border-radius:999px;font-weight:700;font-size:14px;cursor:pointer;border:0}' +
      '#engbotInstallBanner .ebp-go,#engbotUpdateBanner .ebp-go{background:linear-gradient(135deg,#2ee6c5,#38bdf8);color:#04141a}' +
      'html.theme-light #engbotInstallBanner .ebp-go,html.theme-light #engbotUpdateBanner .ebp-go{background:linear-gradient(135deg,#0d9488,#4f46e5);color:#ffffff}' +
      '#engbotInstallBanner .ebp-no,#engbotUpdateBanner .ebp-no{background:transparent;color:inherit;opacity:.78;border:1px solid rgba(148,163,184,.42)}' +
      '#engbotInstallBanner .ebp-steps{font-size:13px;line-height:1.7;margin:8px 0 0 60px}' +
      '#engbotInstallBanner svg{vertical-align:-4px}' +
      '@keyframes engbotPwaIn{from{opacity:0;transform:translateY(14px)}to{opacity:1;transform:none}}' +
      '@media (prefers-reduced-motion:reduce){#engbotInstallBanner,#engbotUpdateBanner{animation:none}}';
    if (document.head && document.head.appendChild) document.head.appendChild(s);
  }

  var SHARE_SVG =
    '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" ' +
    'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3v12"/><path d="M8 7l4-4 4 4"/>' +
    '<path d="M5 12v7a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2v-7"/></svg>';

  function clearBannerTimer() {
    if (bannerTimer !== null) {
      try { clearTimeout(bannerTimer); } catch (e) {}
      bannerTimer = null;
    }
  }

  function removeBanner() {
    clearBannerTimer();
    if (bannerEscHandler && typeof document.removeEventListener === 'function') {
      document.removeEventListener('keydown', bannerEscHandler);
      bannerEscHandler = null;
    }
    if (bannerEl && bannerEl.parentNode) bannerEl.parentNode.removeChild(bannerEl);
    bannerEl = null;
  }

  function removeUpdateBanner() {
    if (updateEscHandler && typeof document.removeEventListener === 'function') {
      document.removeEventListener('keydown', updateEscHandler);
      updateEscHandler = null;
    }
    if (updateBannerEl && updateBannerEl.parentNode) updateBannerEl.parentNode.removeChild(updateBannerEl);
    updateBannerEl = null;
  }

  function resolveAction(target) {
    if (!target) return null;
    if (typeof target.closest === 'function') {
      var match = target.closest('[data-act]');
      if (match && typeof match.getAttribute === 'function') return match.getAttribute('data-act');
    }
    return typeof target.getAttribute === 'function' ? target.getAttribute('data-act') : null;
  }

  function showBanner(mode) {
    if (!isPhoneBrowser() || bannerEl || isStandalone()) return;
    if (mode === 'chromium' && (!deferredPrompt || dismissed(DISMISS_KEY))) return;
    if (mode === 'ios' && dismissed(IOS_DISMISS_KEY)) return;
    injectStyles();
    bannerEl = document.createElement('div');
    bannerEl.id = 'engbotInstallBanner';
    bannerEl.setAttribute('role', 'dialog');
    bannerEl.setAttribute('aria-label', t('title'));

    var html =
      '<div class="ebp-row"><img src="static/icons/icon-192.png" alt="Sonara" width="48" height="48">' +
      '<div><p class="ebp-t">' + t('title') + '</p><p class="ebp-b">' + (mode === 'ios' ? t('iosBody') : t('body')) + '</p></div></div>';
    if (mode === 'ios') {
      html +=
        '<p class="ebp-steps">' + t('iosStep1') + ' ' + SHARE_SVG + '<br>' + t('iosStep2') + '</p>' +
        '<div class="ebp-actions"><button type="button" class="ebp-go" data-act="ios-ok">' + t('got') + '</button></div>';
    } else {
      html +=
        '<div class="ebp-actions"><button type="button" class="ebp-no" data-act="later">' + t('later') + '</button>' +
        '<button type="button" class="ebp-go" data-act="install">' + t('install') + '</button></div>';
    }
    bannerEl.innerHTML = html;

    bannerEl.addEventListener('click', function (e) {
      var act = resolveAction(e && e.target);
      if (!act) return;
      if (act === 'install') install();
      else if (act === 'later') { remember(DISMISS_KEY, 7); removeBanner(); }
      else if (act === 'ios-ok') { remember(IOS_DISMISS_KEY, 30); removeBanner(); }
    });
    if (typeof document.addEventListener === 'function') {
      bannerEscHandler = function (e) {
        if (e && e.key === 'Escape' && bannerEl) {
          remember(mode === 'ios' ? IOS_DISMISS_KEY : DISMISS_KEY, 7);
          removeBanner();
        }
      };
      document.addEventListener('keydown', bannerEscHandler);
    }
    if (document.body && document.body.appendChild) document.body.appendChild(bannerEl);
  }

  function showUpdateBanner() {
    if (updateBannerEl || !document.body || !document.body.appendChild) return;
    removeBanner();
    injectStyles();
    updateBannerEl = document.createElement('div');
    updateBannerEl.id = 'engbotUpdateBanner';
    updateBannerEl.setAttribute('role', 'status');
    updateBannerEl.setAttribute('aria-live', 'polite');
    updateBannerEl.innerHTML =
      '<div class="ebp-row"><div><p class="ebp-t">' + t('updateTitle') + '</p>' +
      '<p class="ebp-b">' + t('updateBody') + '</p></div></div>' +
      '<div class="ebp-actions"><button type="button" class="ebp-no" data-act="dismiss-update">' + t('dismiss') + '</button>' +
      '<button type="button" class="ebp-go" data-act="refresh-now">' + t('refresh') + '</button></div>';
    updateBannerEl.addEventListener('click', function (e) {
      var act = resolveAction(e && e.target);
      if (act === 'refresh-now') triggerSafeReload(true);
      else if (act === 'dismiss-update') removeUpdateBanner();
    });
    if (typeof document.addEventListener === 'function') {
      updateEscHandler = function (e) {
        if (e && e.key === 'Escape' && updateBannerEl) removeUpdateBanner();
      };
      document.addEventListener('keydown', updateEscHandler);
    }
    document.body.appendChild(updateBannerEl);
  }

  function isUserActivelyEngaged() {
    try {
      if (window.SonaraAudio?.busy?.()) return true;
      if (typeof document.querySelector === 'function') {
        if (document.querySelector('.modal-overlay.active, #readerView.active')) return true;
        var medias = typeof document.querySelectorAll === 'function' ? document.querySelectorAll('audio, video') : [];
        for (var i = 0; i < medias.length; i++) {
          if (medias[i] && !medias[i].paused && !medias[i].ended && medias[i].currentTime > 0) return true;
        }
      }
    } catch (e) {}
    return false;
  }

  function canAutoReloadNow() {
    if (swReloading) return false;
    try {
      if (typeof sessionStorage !== 'undefined' && sessionStorage && typeof sessionStorage.getItem === 'function') {
        var last = Number(sessionStorage.getItem(SW_RELOAD_GUARD_KEY) || 0);
        if (last && Date.now() - last < SW_RELOAD_COOLDOWN_MS) return false;
      }
    } catch (e) {}
    return true;
  }

  function triggerSafeReload(forceManual) {
    if (swReloading) return false;
    if (!forceManual && !canAutoReloadNow()) {
      showUpdateBanner();
      return false;
    }
    swReloading = true;
    try {
      if (typeof sessionStorage !== 'undefined' && sessionStorage && typeof sessionStorage.setItem === 'function') {
        sessionStorage.setItem(SW_RELOAD_GUARD_KEY, String(Date.now()));
      }
    } catch (e) {}
    removeUpdateBanner();
    try {
      if (location && typeof location.reload === 'function') location.reload();
    } catch (e) {
      swReloading = false;
      return false;
    }
    return true;
  }

  function install() {
    if (!isPhoneBrowser() || isStandalone()) return Promise.resolve();
    if (deferredPrompt) {
      var p = deferredPrompt;
      deferredPrompt = null;
      removeBanner();
      p.prompt();
      return Promise.resolve(p.userChoice)
        .then(function (choice) {
          if (!choice || choice.outcome !== 'accepted') remember(DISMISS_KEY, 7);
          return choice;
        })
        .catch(function () { /* ignore */ });
    }
    if (isIOSSafari() && !isStandalone()) { showBanner('ios'); }
    return Promise.resolve();
  }

  window.addEventListener('beforeinstallprompt', function (e) {
    if (e && typeof e.preventDefault === 'function') e.preventDefault();
    // Never prompt or expose install UI on PC/desktop browsers — phone browsers only.
    if (!isPhoneBrowser() || isStandalone()) {
      deferredPrompt = null;
      removeBanner();
      return;
    }
    deferredPrompt = e;
    document.documentElement.setAttribute('data-pwa-installable', '1');
    if (!dismissed(DISMISS_KEY) && !isStandalone()) {
      clearBannerTimer();
      bannerTimer = setTimeout(function () {
        bannerTimer = null;
        if (deferredPrompt && isPhoneBrowser() && !isStandalone()) showBanner('chromium');
      }, 2200);
    }
  });

  window.addEventListener('appinstalled', function () {
    deferredPrompt = null;
    clearBannerTimer();
    document.documentElement.removeAttribute('data-pwa-installable');
    document.documentElement.setAttribute('data-pwa-installed', '1');
    removeBanner();
  });

  var standaloneQuery = safeMatchMedia('(display-mode: standalone)');
  if (standaloneQuery && typeof standaloneQuery.addEventListener === 'function') {
    standaloneQuery.addEventListener('change', function (ev) {
      if (ev && ev.matches) {
        deferredPrompt = null;
        document.documentElement.removeAttribute('data-pwa-installable');
        removeBanner();
      }
    });
  }

  function requestSkipWaiting(worker) {
    if (!worker || typeof worker.postMessage !== 'function') return;
    try { worker.postMessage('SKIP_WAITING'); } catch (e) { /* ignore */ }
  }

  function checkForUpdate() {
    if (!swRegistration || typeof swRegistration.update !== 'function') return Promise.resolve(false);
    var now = Date.now();
    if (now - lastSwUpdateCheckAt < SW_UPDATE_POLL_COOLDOWN_MS) return Promise.resolve(false);
    lastSwUpdateCheckAt = now;
    return Promise.resolve(swRegistration.update()).then(function () { return true; }).catch(function () { return false; });
  }

  function registerServiceWorker() {
    if (!('serviceWorker' in navigator) || !navigator.serviceWorker || typeof navigator.serviceWorker.register !== 'function') return;
    var secure = window.isSecureContext || location.hostname === 'localhost' || location.hostname === '127.0.0.1';
    if (!secure) return;

    var hadController = Boolean(navigator.serviceWorker.controller);

    if (!swControllerBound && typeof navigator.serviceWorker.addEventListener === 'function') {
      swControllerBound = true;
      navigator.serviceWorker.addEventListener('controllerchange', function () {
        // Ignore first-ever SW claim so fresh visitors never experience a surprise reload.
        if (!hadController) {
          hadController = true;
          return;
        }
        if (swReloading) return;
        if (isUserActivelyEngaged() || !canAutoReloadNow()) {
          showUpdateBanner();
        } else {
          triggerSafeReload(false);
        }
      });
    }

    navigator.serviceWorker.register('sw.js', { scope: './' }).then(function (reg) {
      swRegistration = reg;
      if (reg && reg.waiting && navigator.serviceWorker.controller) {
        requestSkipWaiting(reg.waiting);
      }
      if (reg && typeof reg.addEventListener === 'function') {
        reg.addEventListener('updatefound', function () {
          var nw = reg.installing;
          if (!nw || typeof nw.addEventListener !== 'function') return;
          nw.addEventListener('statechange', function () {
            if (nw.state === 'installed' && navigator.serviceWorker.controller) {
              requestSkipWaiting(nw);
            }
          });
        });
      }
    }).catch(function () { /* offline support is best-effort */ });

    if (typeof document.addEventListener === 'function') {
      document.addEventListener('visibilitychange', function () {
        if (document.visibilityState === 'visible') checkForUpdate();
      });
    }
  }

  window.addEventListener('load', function () {
    registerServiceWorker();
    if (isPhoneBrowser() && isIOSSafari() && !isStandalone() && !dismissed(IOS_DISMISS_KEY)) {
      clearBannerTimer();
      bannerTimer = setTimeout(function () {
        bannerTimer = null;
        if (isPhoneBrowser() && isIOSSafari() && !isStandalone()) showBanner('ios');
      }, 3500);
    }
  });

  window.EngBotPWA = {
    install: install,
    isStandalone: isStandalone,
    isPhoneBrowser: isPhoneBrowser,
    canInstall: function () { return isPhoneBrowser() && !isStandalone() && (!!deferredPrompt || isIOSSafari()); },
    checkForUpdate: checkForUpdate,
    showUpdateBanner: showUpdateBanner,
    dismissUpdate: removeUpdateBanner,
  };
})();
