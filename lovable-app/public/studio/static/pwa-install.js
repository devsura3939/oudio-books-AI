/* EngBot PWA bootstrap: service-worker registration + mobile-only 1-2 tap install prompt.
 *  - PC / Desktop browsers: NEVER shows an install prompt (phone browsers only).
 *  - Android phone browsers (Chrome, Edge, Samsung Internet): captures `beforeinstallprompt`,
 *    shows a one-tap "Install" card that puts the EngBot icon on the phone home screen (no APK).
 *  - iPhone / iPad Safari: shows a 2-tap "Share -> Add to Home Screen" guide.
 *  - Hidden when already running as an installed standalone app.
 */
(function () {
  'use strict';

  var DISMISS_KEY = 'engbot_pwa_dismissed_until';
  var IOS_DISMISS_KEY = 'engbot_pwa_ios_dismissed_until';
  var DAY = 24 * 60 * 60 * 1000;

  var deferredPrompt = null;
  var bannerEl = null;

  function isStandalone() {
    try {
      return (
        (window.matchMedia && window.matchMedia('(display-mode: standalone)').matches) ||
        (window.matchMedia && window.matchMedia('(display-mode: minimal-ui)').matches) ||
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
    var coarse = false;
    try {
      coarse = !!(window.matchMedia && window.matchMedia('(pointer: coarse)').matches);
    } catch (e) {}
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
      title: 'Install EngBot on Phone',
      body: 'Add the EngBot icon to your phone home screen for instant 1-tap access — no APK needed.',
      install: 'Install',
      later: 'Not now',
      iosBody: 'Tap Share, then “Add to Home Screen” to place the EngBot icon on your home screen.',
      iosStep1: '1. Tap',
      iosStep2: '2. Choose “Add to Home Screen”',
      got: 'Got it',
    },
    ka: {
      title: 'დააყენეთ EngBot ტელეფონზე',
      body: 'დაამატეთ EngBot-ის აიქონი ტელეფონის მთავარ ეკრანზე მყისიერი წვდომისთვის — APK-ის გარეშე.',
      install: 'დაყენება',
      later: 'მოგვიანებით',
      iosBody: 'დააჭირეთ გაზიარების ღილაკს, შემდეგ „Add to Home Screen“ — აიქონი დაემატება მთავარ ეკრანზე.',
      iosStep1: '1. დააჭირეთ',
      iosStep2: '2. აირჩიეთ „Add to Home Screen“',
      got: 'გასაგებია',
    },
  };

  function t(k) { return (isKa() ? T.ka : T.en)[k]; }

  function injectStyles() {
    if (document.getElementById('engbotPwaStyles')) return;
    var s = document.createElement('style');
    s.id = 'engbotPwaStyles';
    s.textContent =
      '#engbotInstallBanner{position:fixed;left:12px;right:12px;bottom:calc(env(safe-area-inset-bottom,0px) + 92px);' +
      'z-index:9999;max-width:460px;margin:0 auto;padding:14px 14px 12px;border-radius:20px;' +
      'background:rgba(11,15,24,.96);color:#e6e9f2;border:1px solid rgba(255,255,255,.14);' +
      'box-shadow:0 18px 50px rgba(0,0,0,.6),inset 0 1px 0 rgba(255,255,255,.1);backdrop-filter:blur(18px);' +
      '-webkit-backdrop-filter:blur(18px);font-family:Inter,system-ui,sans-serif;animation:engbotPwaIn .32s ease-out}' +
      'html.theme-light #engbotInstallBanner{background:rgba(255,255,255,.97);color:#1b2233;border-color:rgba(15,23,42,.14)}' +
      '#engbotInstallBanner .ebp-row{display:flex;gap:12px;align-items:center}' +
      '#engbotInstallBanner img{width:48px;height:48px;border-radius:12px;flex:none;box-shadow:0 4px 14px rgba(0,0,0,.35)}' +
      '#engbotInstallBanner .ebp-t{font-weight:700;font-size:15px;margin:0 0 2px}' +
      '#engbotInstallBanner .ebp-b{font-size:12.5px;line-height:1.4;opacity:.78;margin:0}' +
      '#engbotInstallBanner .ebp-actions{display:flex;gap:8px;justify-content:flex-end;margin-top:10px}' +
      '#engbotInstallBanner button{min-height:44px;padding:0 18px;border-radius:999px;font-weight:700;font-size:14px;cursor:pointer;border:0}' +
      '#engbotInstallBanner .ebp-go{background:linear-gradient(135deg,#2ee6c5,#38bdf8);color:#04141a}' +
      '#engbotInstallBanner .ebp-no{background:transparent;color:inherit;opacity:.7;border:1px solid rgba(128,128,128,.35)}' +
      '#engbotInstallBanner .ebp-steps{font-size:13px;line-height:1.7;margin:8px 0 0 60px}' +
      '#engbotInstallBanner svg{vertical-align:-4px}' +
      '@keyframes engbotPwaIn{from{opacity:0;transform:translateY(14px)}to{opacity:1;transform:none}}' +
      '@media (prefers-reduced-motion:reduce){#engbotInstallBanner{animation:none}}';
    document.head.appendChild(s);
  }

  var SHARE_SVG =
    '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" ' +
    'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3v12"/><path d="M8 7l4-4 4 4"/>' +
    '<path d="M5 12v7a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2v-7"/></svg>';

  function removeBanner() {
    if (bannerEl && bannerEl.parentNode) bannerEl.parentNode.removeChild(bannerEl);
    bannerEl = null;
  }

  function showBanner(mode) {
    if (!isPhoneBrowser() || bannerEl || isStandalone()) return;
    injectStyles();
    bannerEl = document.createElement('div');
    bannerEl.id = 'engbotInstallBanner';
    bannerEl.setAttribute('role', 'dialog');
    bannerEl.setAttribute('aria-label', t('title'));

    var html =
      '<div class="ebp-row"><img src="static/icons/icon-192.png" alt="EngBot" width="48" height="48">' +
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
      var act = e.target && e.target.getAttribute && e.target.getAttribute('data-act');
      if (!act) return;
      if (act === 'install') install();
      else if (act === 'later') { remember(DISMISS_KEY, 7); removeBanner(); }
      else if (act === 'ios-ok') { remember(IOS_DISMISS_KEY, 30); removeBanner(); }
    });
    document.body.appendChild(bannerEl);
  }

  function install() {
    if (!isPhoneBrowser()) return Promise.resolve();
    if (deferredPrompt) {
      var p = deferredPrompt;
      deferredPrompt = null;
      removeBanner();
      p.prompt();
      return p.userChoice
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
    e.preventDefault();
    // Never prompt or expose install UI on PC/desktop browsers — phone browsers only.
    if (!isPhoneBrowser()) {
      deferredPrompt = null;
      return;
    }
    deferredPrompt = e;
    document.documentElement.setAttribute('data-pwa-installable', '1');
    if (!dismissed(DISMISS_KEY) && !isStandalone()) {
      setTimeout(function () { if (deferredPrompt && isPhoneBrowser()) showBanner('chromium'); }, 2200);
    }
  });

  window.addEventListener('appinstalled', function () {
    deferredPrompt = null;
    document.documentElement.removeAttribute('data-pwa-installable');
    document.documentElement.setAttribute('data-pwa-installed', '1');
    removeBanner();
  });

  function registerServiceWorker() {
    if (!('serviceWorker' in navigator)) return;
    var secure = window.isSecureContext || location.hostname === 'localhost' || location.hostname === '127.0.0.1';
    if (!secure) return;
    navigator.serviceWorker.register('sw.js', { scope: './' }).then(function (reg) {
      reg.addEventListener('updatefound', function () {
        var nw = reg.installing;
        if (!nw) return;
        nw.addEventListener('statechange', function () {
          if (nw.state === 'installed' && navigator.serviceWorker.controller) {
            try { nw.postMessage('SKIP_WAITING'); } catch (e) { /* ignore */ }
          }
        });
      });
    }).catch(function () { /* offline support is best-effort */ });
  }

  window.addEventListener('load', function () {
    registerServiceWorker();
    if (isPhoneBrowser() && isIOSSafari() && !isStandalone() && !dismissed(IOS_DISMISS_KEY)) {
      setTimeout(function () { showBanner('ios'); }, 3500);
    }
  });

  window.EngBotPWA = {
    install: install,
    isStandalone: isStandalone,
    isPhoneBrowser: isPhoneBrowser,
    canInstall: function () { return isPhoneBrowser() && (!!deferredPrompt || (isIOSSafari() && !isStandalone())); },
  };
})();
