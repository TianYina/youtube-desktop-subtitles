// ==UserScript==
// @name         YouTube 桌面字幕发送器
// @namespace    local.youtube.desktop.subtitles
// @version      1.1.0
// @description  将 YouTube 原生 CC 字幕发送到本机 Windows 置顶字幕窗口，后台标签页也能更新。
// @author       WorkBuddy AI
// @match        https://www.youtube.com/*
// @run-at       document-idle
// @grant        GM_xmlhttpRequest
// @connect      127.0.0.1
// @noframes
// @license      MIT
// ==/UserScript==

(() => {
  'use strict';

  const ENDPOINT = 'http://127.0.0.1:17654/subtitle';
  let observedCaptionRoot = null;
  let inFlight = false;
  let pendingText = null;
  let lastSentText = null;
  let lastErrorAt = 0;

  function readNativeCaptions() {
    const lines = [];
    const requireVisible = !document.hidden;

    document.querySelectorAll('.caption-window').forEach((captionWindow) => {
      if (requireVisible && !captionWindow.getClientRects().length) return;
      const text = Array.from(captionWindow.querySelectorAll('.ytp-caption-segment'))
        .map((segment) => segment.textContent || '')
        .join(' ')
        .replace(/\s+/g, ' ')
        .trim();
      if (text) lines.push(text);
    });

    if (!lines.length) {
      document.querySelectorAll('.ytp-caption-segment').forEach((segment) => {
        if (requireVisible && !segment.getClientRects().length) return;
        const text = (segment.textContent || '').replace(/\s+/g, ' ').trim();
        if (text) lines.push(text);
      });
    }
    return [...new Set(lines)].join('\n');
  }

  // Always sends the latest value. If a request is already running, keep only
  // the newest subtitle and flush it immediately after the current request.
  function sendSubtitle(text) {
    pendingText = text;
    flushSubtitle();
  }

  function flushSubtitle() {
    if (inFlight || pendingText === null) return;
    const text = pendingText;
    pendingText = null;
    inFlight = true;
    lastSentText = text;

    const finish = (ok, details) => {
      inFlight = false;
      if (!ok) {
        lastSentText = null;
        if (Date.now() - lastErrorAt > 10000) {
          console.warn('[桌面字幕] 无法连接本机接收窗口，请先运行 desktop_subtitle_overlay.py。', details);
          lastErrorAt = Date.now();
        }
      }
      if (pendingText !== null) flushSubtitle();
    };

    GM_xmlhttpRequest({
      method: 'POST',
      url: ENDPOINT,
      headers: { 'Content-Type': 'application/json' },
      data: JSON.stringify({ text, sentAt: Date.now() }),
      timeout: 1500,
      onload: (response) => {
        if (response.status >= 200 && response.status < 300) finish(true);
        else finish(false, `HTTP ${response.status}`);
      },
      onerror: () => finish(false, 'request error'),
      ontimeout: () => finish(false, 'request timeout')
    });
  }

  function updateSubtitle() {
    const text = location.pathname.startsWith('/watch') ? readNativeCaptions() : '';
    if (text !== lastSentText || pendingText !== null) sendSubtitle(text);
  }

  // MutationObserver is not a timer, so caption DOM changes still trigger it
  // while Chrome throttles background-tab timers.
  const captionObserver = new MutationObserver(updateSubtitle);

  function connectCaptionObserver() {
    const root = document.querySelector('.ytp-caption-window-container');
    if (!root || root === observedCaptionRoot) return;
    captionObserver.disconnect();
    observedCaptionRoot = root;
    captionObserver.observe(root, {
      childList: true,
      subtree: true,
      characterData: true,
      attributes: true,
      attributeFilter: ['class', 'style']
    });
    updateSubtitle();
  }

  window.addEventListener('yt-navigate-finish', () => {
    observedCaptionRoot = null;
    captionObserver.disconnect();
    lastSentText = null;
    sendSubtitle('');
    connectCaptionObserver();
  });

  window.addEventListener('pagehide', () => {
    // Best effort: clear a lingering desktop subtitle when leaving YouTube.
    if (!inFlight) sendSubtitle('');
  });

  // timeupdate is an event, not a timer, and still fires while the page is
  // backgrounded. It covers the case where YouTube updates caption state
  // without mutating the currently observed node.
  ['timeupdate', 'seeking', 'play', 'ratechange'].forEach((eventName) => {
    document.addEventListener(eventName, updateSubtitle, true);
  });
  document.addEventListener('visibilitychange', updateSubtitle);

  // Foreground fallback for reconnecting after the player replaces its DOM.
  setInterval(() => {
    connectCaptionObserver();
    updateSubtitle();
  }, 1000);
  connectCaptionObserver();
  updateSubtitle();
})();
