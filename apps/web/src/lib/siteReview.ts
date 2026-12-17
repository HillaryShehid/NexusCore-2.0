/**
 * Self-review capture for a generated site.
 *
 * The site is loaded into two hidden sandboxed iframes at 1440px and 390px.
 * A probe inside each frame records a layout/design audit and takes real
 * PNG/JPEG screenshots with SVG foreignObject rendering. The parent page
 * stitches the desktop and phone screenshots into one contact sheet, then the
 * backend review pass looks at it and fixes weak spots before the owner sees
 * the build.
 */

import { APP_CONTROL_PROBE_JS, type AppControlAudit } from './appControlProbe'

export type { AppControlAudit }

export const REVIEW_WIDTHS = { desktop: 1440, phone: 390 } as const
export const REVIEW_HEIGHTS = { desktop: 900, phone: 844 } as const

export type ReviewShot = {
  hero: string
  mid: string | null
}

export type ReviewViewportAudit = {
  label: string
  width: number
  height: number
  scrollHeight: number
  scrollY: number
  hiddenCopy: number
  hiddenSamples: string[]
  loaded: boolean
  errors: string[]
  overflow: boolean
  scrollWidth: number
  overflowElements: string[]
  title: string
  viewportMeta: boolean
  sections: number
  sectionList: string[]
  emptySections: string[]
  headings: string[]
  textLength: number
  h1Count: number
  h1Size: number
  h1Text: string
  bodySize: number
  displayFont: string
  bodyFont: string
  customFonts: boolean
  hasPurpleWash: boolean
  purpleSamples: string[]
  emoji: string[]
  filler: boolean
  hasReducedMotion: boolean
  hasRevealMotion: boolean
  hasThree: boolean
  hasCanvas: boolean
  hasCssMotion: boolean
  roundedElements: number
  largeRoundedElements: number
  artworkElements: number
  repeatedSectionLayouts: number
  cardGrids: number
  missingAlt: number
  missingLabels: number
  lowContrast: string[]
  deadAnchors: string[]
  hasFocusStyles: boolean
  app?: AppControlAudit
}

export type SiteReviewAudit = {
  issues: string[]
  desktop: ReviewViewportAudit
  phone: ReviewViewportAudit
  screenshot: boolean
}

export type SiteReviewCapture = {
  audit: SiteReviewAudit
  screenshot: string | null
}

type ProbeMessage = {
  type?: unknown
  token?: unknown
  audit?: unknown
  shots?: unknown
  shotError?: unknown
}

type ViewportPayload = {
  audit: ReviewViewportAudit
  shots: ReviewShot | null
  shotError: string | null
}

function emptyAudit(label: string, width: number, height: number): ReviewViewportAudit {
  return {
    label,
    width,
    height,
    scrollHeight: 0,
    scrollY: 0,
    hiddenCopy: 0,
    hiddenSamples: [],
    loaded: false,
    errors: [],
    overflow: false,
    scrollWidth: 0,
    overflowElements: [],
    title: '',
    viewportMeta: false,
    sections: 0,
    sectionList: [],
    emptySections: [],
    headings: [],
    textLength: 0,
    h1Count: 0,
    h1Size: 0,
    h1Text: '',
    bodySize: 0,
    displayFont: '',
    bodyFont: '',
    customFonts: false,
    hasPurpleWash: false,
    purpleSamples: [],
    emoji: [],
    filler: false,
    hasReducedMotion: false,
    hasRevealMotion: false,
    hasThree: false,
    hasCanvas: false,
    hasCssMotion: false,
    roundedElements: 0,
    largeRoundedElements: 0,
    artworkElements: 0,
    repeatedSectionLayouts: 0,
    cardGrids: 0,
    missingAlt: 0,
    missingLabels: 0,
    lowContrast: [],
    deadAnchors: [],
    hasFocusStyles: false,
  }
}

export function injectReviewProbe(
  html: string,
  token: string,
  isApp = false,
): string {
  const safeToken = JSON.stringify(token)
  const probe = `<script data-nexus-review>
(function () {
  var token = ${safeToken};
  var isApp = ${isApp ? 'true' : 'false'};
  var errors = [];
  var nativeIntersectionObserver = window.IntersectionObserver;
  var reviewObservers = [];
  var reviewNativeHits = typeof WeakSet === 'function' ? new WeakSet() : null;
  if (typeof nativeIntersectionObserver === 'function') {
    window.IntersectionObserver = function (callback, options) {
      var pending = [];
      var native = null;
      try {
        native = new nativeIntersectionObserver(function (entries, observer) {
          try {
            for (var i = 0; i < entries.length; i += 1) {
              if (entries[i] && entries[i].isIntersecting && entries[i].target && reviewNativeHits) reviewNativeHits.add(entries[i].target);
            }
          } catch (error) {}
          return callback(entries, observer);
        }, options);
      } catch (error) {}
      var record = {
        callback: callback,
        native: native,
        pending: function () { return pending.slice(); },
        remove: function (el) { pending = pending.filter(function (t) { return t !== el; }); }
      };
      var api = {
        root: native ? native.root : null,
        rootMargin: native ? native.rootMargin : '0px',
        thresholds: native ? native.thresholds : [0],
        observe: function (el) { pending.push(el); if (native) { try { native.observe(el); } catch (error) {} } },
        unobserve: function (el) { record.remove(el); if (native) { try { native.unobserve(el); } catch (error) {} } },
        disconnect: function () { pending = []; if (native) { try { native.disconnect(); } catch (error) {} } },
        takeRecords: function () { return native ? native.takeRecords() : []; }
      };
      record.api = api;
      reviewObservers.push(record);
      return api;
    };
    window.IntersectionObserver.prototype = nativeIntersectionObserver.prototype;
  }
  function flushReviewObservers(force) {
    var vh = window.innerHeight || document.documentElement.clientHeight || 900;
    var vw = window.innerWidth || document.documentElement.clientWidth || 1440;
    for (var o = 0; o < reviewObservers.length; o += 1) {
      var record = reviewObservers[o];
      var list = record.pending();
      for (var i = 0; i < list.length; i += 1) {
        var el = list[i];
        if (!el || !el.getBoundingClientRect) continue;
        if (reviewNativeHits && reviewNativeHits.has(el)) { record.remove(el); continue; }
        var rect = el.getBoundingClientRect();
        var visible = rect.width > 0 && rect.height > 0 && rect.bottom > 0 && rect.top < vh;
        if (!visible && !force) continue;
        record.remove(el);
        if (record.native) { try { record.native.unobserve(el); } catch (error) {} }
        try {
          record.callback([{
            isIntersecting: true,
            intersectionRatio: 1,
            target: el,
            boundingClientRect: rect,
            intersectionRect: rect,
            rootBounds: { x: 0, y: 0, width: vw, height: vh, top: 0, left: 0, right: vw, bottom: vh },
            time: window.performance && window.performance.now ? window.performance.now() : Date.now()
          }], record.api);
        } catch (error) {}
      }
    }
  }
  window.__nexusReviewFlushIO = flushReviewObservers;
  var originalError = console.error;
  console.error = function () {
    try {
      errors.push(Array.prototype.slice.call(arguments).map(String).join(' ').slice(0, 300));
    } catch (error) {}
    return originalError.apply(console, arguments);
  };
  window.addEventListener('error', function (event) {
    var target = event && event.target;
    if (target && target !== window && target.tagName) {
      var source = target.src || target.href || '';
      errors.push(('Failed to load ' + String(target.tagName).toLowerCase() + (source ? ': ' + source : '')).slice(0, 300));
      return;
    }
    errors.push(String((event && event.message) || 'Script error').slice(0, 300));
  }, true);
  window.addEventListener('unhandledrejection', function (event) {
    errors.push(('Unhandled promise rejection: ' + String(event && event.reason)).slice(0, 300));
  });

  function wait(ms) { return new Promise(function (resolve) { setTimeout(resolve, ms); }); }
  ${APP_CONTROL_PROBE_JS}
  function textOf(el) { return el ? String(el.textContent || '').replace(/\\s+/g, ' ').trim() : ''; }
  function desc(el) {
    if (!el) return '';
    var tag = String(el.tagName || '').toLowerCase();
    var id = el.id ? '#' + el.id : '';
    var cls = '';
    try {
      var list = Array.prototype.slice.call(el.classList || []).filter(Boolean).slice(0, 2);
      if (list.length) cls = '.' + list.join('.');
    } catch (error) {}
    return tag + id + cls;
  }
  function isVisible(el) {
    try {
      var style = getComputedStyle(el);
      if (!style || style.display === 'none' || style.visibility === 'hidden') return false;
      var rect = el.getBoundingClientRect();
      return rect.width > 1 && rect.height > 1;
    } catch (error) { return false; }
  }
  function px(value) { var n = parseFloat(value); return isFinite(n) ? Math.round(n * 10) / 10 : 0; }
  function unique(list) {
    var out = [];
    for (var i = 0; i < list.length; i += 1) { if (list[i] && out.indexOf(list[i]) < 0) out.push(list[i]); }
    return out;
  }
  function rgbToHsl(value) {
    var match = String(value || '').match(/rgba?\\((\\d+),\\s*(\\d+),\\s*(\\d+)/i);
    if (!match) return null;
    var r = Number(match[1]) / 255, g = Number(match[2]) / 255, b = Number(match[3]) / 255;
    var max = Math.max(r, g, b), min = Math.min(r, g, b);
    var h = 0, s = 0, l = (max + min) / 2;
    if (max !== min) {
      var d = max - min;
      s = l > 0.5 ? d / (2 - max - min) : d / (max + min);
      if (max === r) h = (g - b) / d + (g < b ? 6 : 0);
      else if (max === g) h = (b - r) / d + 2;
      else h = (r - g) / d + 4;
      h = h * 60;
    }
    return [h, s, l];
  }
  function hexToRgb(value) {
    var hex = String(value || '').replace('#', '');
    if (hex.length === 3) hex = hex[0] + hex[0] + hex[1] + hex[1] + hex[2] + hex[2];
    if (hex.length !== 6) return null;
    var n = parseInt(hex, 16);
    if (!isFinite(n)) return null;
    return 'rgb(' + ((n >> 16) & 255) + ',' + ((n >> 8) & 255) + ',' + (n & 255) + ')';
  }

  function collectAudit() {
    var docEl = document.documentElement;
    var body = document.body;
    var all = Array.prototype.slice.call(document.querySelectorAll('*'));
    var cssText = '';
    var scriptsText = '';
    Array.prototype.forEach.call(document.querySelectorAll('style'), function (node) { cssText += '\\n' + String(node.textContent || ''); });
    Array.prototype.forEach.call(document.querySelectorAll('script'), function (node) { scriptsText += '\\n' + String(node.textContent || ''); });
    var htmlSource = docEl ? String(docEl.innerHTML || '') : '';
    var visibleText = body ? String(body.innerText || '').replace(/\\s+/g, ' ').trim() : '';

    var width = window.innerWidth;
    var height = window.innerHeight;
    var scrollWidth = Math.max(docEl ? docEl.scrollWidth : 0, body ? body.scrollWidth : 0);
    var scrollHeight = Math.max(docEl ? docEl.scrollHeight : 0, body ? body.scrollHeight : 0);
    var overflow = scrollWidth > width + 1;

    var overflowElements = [];
    var sections = [];
    var emptySections = [];
    var sectionList = [];
    var sectionNodes = Array.prototype.slice.call(document.querySelectorAll('section'));
    sectionNodes.forEach(function (section, index) {
      var heading = section.querySelector('h1,h2,h3,h4,h5,h6');
      var label = (section.getAttribute('aria-label') || textOf(heading) || section.id || ('Section ' + (index + 1))).slice(0, 80);
      var rect = section.getBoundingClientRect();
      var chars = textOf(section).length;
      var secStyle = getComputedStyle(section);
      var item = {
        label: label,
        height: Math.round(rect.height),
        chars: chars,
        background: String(secStyle.backgroundColor || '').slice(0, 40)
      };
      sections.push(item);
      sectionList.push(label + ' (' + Math.round(rect.height) + 'px, ' + chars + ' chars)');
      if ((rect.height > 40 && chars < 8) || (rect.height < 24 && chars > 0 && index > 0)) {
        emptySections.push(label + ' is visually empty (' + Math.round(rect.height) + 'px tall, ' + chars + ' chars)');
      }
    });

    for (var i = 0; i < all.length; i += 1) {
      var el = all[i];
      if (!isVisible(el)) continue;
      var rect = el.getBoundingClientRect();
      if (rect.right > width + 1 || rect.left < -1) {
        var entry = desc(el) + ' spans ' + Math.round(rect.width) + 'px (left ' + Math.round(rect.left) + ', right ' + Math.round(rect.right) + ')';
        if (overflowElements.indexOf(entry) < 0) overflowElements.push(entry);
        if (overflowElements.length >= 6) break;
      }
    }

    var h1s = Array.prototype.slice.call(document.querySelectorAll('h1'));
    var firstH1 = h1s[0] || null;
    var headings = Array.prototype.slice.call(document.querySelectorAll('h1,h2,h3')).map(function (h) {
      return String(h.tagName).toLowerCase() + ': ' + textOf(h).slice(0, 90);
    }).filter(function (line) { return line.length > 4; }).slice(0, 16);

    var purpleSamples = [];
    Array.prototype.forEach.call(document.querySelectorAll('body,header,section,footer,main,button,a,h1,h2'), function (node) {
      try {
        var style = getComputedStyle(node);
        var candidates = [style.backgroundColor, style.backgroundImage, style.color];
        for (var c = 0; c < candidates.length; c += 1) {
          var value = String(candidates[c] || '');
          var rgbs = value.match(/rgba?\\([^)]+\\)/g) || [];
          for (var r = 0; r < rgbs.length; r += 1) {
            var hsl = rgbToHsl(rgbs[r]);
            if (hsl && hsl[0] >= 245 && hsl[0] <= 305 && hsl[1] >= 0.38 && hsl[2] >= 0.16 && hsl[2] <= 0.82) {
              purpleSamples.push(desc(node) + ' ' + rgbs[r]);
            }
          }
        }
      } catch (error) {}
    });
    var hexMatches = (cssText + ' ' + htmlSource).match(/#[0-9a-fA-F]{6}\\b|#[0-9a-fA-F]{3}\\b/g) || [];
    hexMatches.slice(0, 400).forEach(function (hex) {
      var rgb = hexToRgb(hex);
      var hsl = rgb ? rgbToHsl(rgb) : null;
      if (hsl && hsl[0] >= 245 && hsl[0] <= 305 && hsl[1] >= 0.38 && hsl[2] >= 0.16 && hsl[2] <= 0.82) {
        purpleSamples.push('css ' + hex.toLowerCase());
      }
    });
    purpleSamples = unique(purpleSamples).slice(0, 6);
    var hasPurpleWash = purpleSamples.length >= 2;

    var emoji = visibleText.match(/[\\u{1F000}-\\u{1FAFF}\\u{2600}-\\u{27BF}]/gu) || [];
    var filler = /lorem\\s+ipsum|dolor\\s+sit\\s+amet|your\\s+company|placeholder\\s+text/i.test(visibleText);
    var displayFont = firstH1 ? getComputedStyle(firstH1).fontFamily : '';
    var bodyFont = body ? getComputedStyle(body).fontFamily : '';
    var customFonts = false;
    try {
      if (document.fonts && document.fonts.size > 0) customFonts = true;
      if (document.querySelector('link[href*="fonts.googleapis.com"],link[href*="fonts.gstatic.com"],style[data-nexus-font]')) customFonts = true;
      if (/@font-face/i.test(cssText)) customFonts = true;
    } catch (error) {}
    var allText = cssText + '\\n' + scriptsText + '\\n' + htmlSource;
    var hasReducedMotion = /prefers-reduced-motion/i.test(allText);
    var hasRevealMotion = /IntersectionObserver|ScrollTrigger|gsap|data-reveal|scrollreveal|MotionObserver|requestAnimationFrame|animation-timeline|scroll-timeline/i.test(allText);
    var hasThree = /three(?:\\.min)?\\.js|THREE\\.|WebGLRenderer/i.test(allText);
    var canvasNodes = Array.prototype.slice.call(document.querySelectorAll('canvas'));
    var hasCanvas = canvasNodes.length > 0;
    var hasCssMotion = cssText.indexOf('@keyframes') >= 0 || cssText.indexOf('animation:') >= 0 || cssText.indexOf('animation-name:') >= 0 || cssText.indexOf('animation :') >= 0;

    var roundedElements = 0;
    var largeRoundedElements = 0;
    var maxRadiusPx = 0;
    var radiusNodes = document.querySelectorAll('body *');
    for (var ri = 0; ri < radiusNodes.length && ri < 1600; ri += 1) {
      try {
        var rEl = radiusNodes[ri];
        var rRect = rEl.getBoundingClientRect();
        if (rRect.width < 12 || rRect.height < 12) continue;
        var rStyle = getComputedStyle(rEl);
        if (rStyle.display === 'none' || rStyle.visibility === 'hidden') continue;
        var corners = [rStyle.borderTopLeftRadius, rStyle.borderTopRightRadius, rStyle.borderBottomRightRadius, rStyle.borderBottomLeftRadius];
        var minDim = Math.min(rRect.width, rRect.height);
        var effectiveRadius = 0;
        for (var ci = 0; ci < corners.length; ci += 1) {
          var rawRadius = String(corners[ci] || '');
          var radiusNum = parseFloat(rawRadius);
          if (!isFinite(radiusNum) || radiusNum <= 0) continue;
          if (rawRadius.indexOf('%') >= 0) radiusNum = Math.min(minDim, minDim * radiusNum / 100);
          if (radiusNum > minDim / 2) radiusNum = minDim / 2;
          if (radiusNum > effectiveRadius) effectiveRadius = radiusNum;
        }
        if (effectiveRadius >= 6) roundedElements += 1;
        if (effectiveRadius >= 16) largeRoundedElements += 1;
        if (effectiveRadius > maxRadiusPx) maxRadiusPx = Math.round(effectiveRadius);
      } catch (radiusError) {}
    }

    var artworkElements = 0;
    Array.prototype.forEach.call(document.querySelectorAll('canvas,img,svg'), function (node) {
      if (artworkElements >= 24) return;
      try {
        var rect = node.getBoundingClientRect();
        if (rect.width < 2 || rect.height < 2) return;
        if (String(node.tagName).toLowerCase() === 'svg' && (rect.width < 80 || rect.height < 60)) return;
        artworkElements += 1;
      } catch (artError) {}
    });
    Array.prototype.forEach.call(document.querySelectorAll('section,header,div,figure,aside'), function (node) {
      if (artworkElements >= 24) return;
      try {
        if (node.closest && node.closest('nav')) return;
        var rect = node.getBoundingClientRect();
        if (rect.width < 140 || rect.height < 100 || rect.width * rect.height < 16000) return;
        var artStyle = getComputedStyle(node);
        var artBg = String(artStyle.backgroundImage || '');
        var artClip = String(artStyle.clipPath || 'none');
        if (artBg.indexOf('gradient(') >= 0 || artClip !== 'none') artworkElements += 1;
      } catch (artError) {}
    });

    var repeatedSectionLayouts = 0;
    var sectionSignatureCounts = {};
    sectionNodes.forEach(function (section) {
      var sigParts = [];
      var sectionKids = Array.prototype.slice.call(section.children || []);
      for (var si = 0; si < sectionKids.length && sigParts.length < 4; si += 1) {
        var child = sectionKids[si];
        if (!isVisible(child)) continue;
        var childCls = '';
        try {
          childCls = Array.prototype.slice.call(child.classList || []).filter(Boolean).slice(0, 2).join('.');
        } catch (classError) {}
        sigParts.push(String(child.tagName || '').toLowerCase() + (childCls ? '.' + childCls : ''));
      }
      var signature = sigParts.join('>');
      if (!signature) return;
      sectionSignatureCounts[signature] = (sectionSignatureCounts[signature] || 0) + 1;
    });
    Object.keys(sectionSignatureCounts).forEach(function (signature) {
      if (sectionSignatureCounts[signature] >= 3 && sectionSignatureCounts[signature] > repeatedSectionLayouts) {
        repeatedSectionLayouts = sectionSignatureCounts[signature];
      }
    });

    var cardGrids = 0;
    Array.prototype.forEach.call(document.querySelectorAll('div,ul,section,main'), function (parent) {
      var kids = Array.prototype.slice.call(parent.children || []).filter(function (kid) {
        var rect = kid.getBoundingClientRect();
        return isVisible(kid) && rect.width >= 140 && rect.height >= 120 && rect.height < 1400;
      });
      if (kids.length < 3 || kids.length > 6) return;
      var widths = kids.map(function (kid) { return kid.getBoundingClientRect().width; });
      var heights = kids.map(function (kid) { return kid.getBoundingClientRect().height; });
      var minW = Math.min.apply(null, widths), maxW = Math.max.apply(null, widths);
      var minH = Math.min.apply(null, heights), maxH = Math.max.apply(null, heights);
      if (minW <= 0 || maxW > minW * 1.18 || maxH > minH * 1.25) return;
      var cardLike = kids.filter(function (kid) {
        if (kid.querySelectorAll('h2,h3,h4,p,img,svg').length < 2 || kid.querySelector('h2,h3,h4') === null) return false;
        try {
          var kidStyle = getComputedStyle(kid);
          var kidBg = parseColor(kidStyle.backgroundColor);
          var hasBackground = Boolean(kidBg && kidBg.a > 0.05);
          var hasBorder = parseFloat(kidStyle.borderTopWidth) > 0 || parseFloat(kidStyle.borderLeftWidth) > 0 || parseFloat(kidStyle.borderRightWidth) > 0 || parseFloat(kidStyle.borderBottomWidth) > 0;
          var hasRadius = parseFloat(kidStyle.borderTopLeftRadius) > 0;
          var hasShadow = Boolean(kidStyle.boxShadow && kidStyle.boxShadow !== 'none');
          return hasBackground || hasBorder || hasRadius || hasShadow;
        } catch (error) { return false; }
      }).length;
      if (cardLike >= Math.min(3, kids.length)) cardGrids += 1;
    });

    var missingAlt = 0;
    Array.prototype.forEach.call(document.querySelectorAll('img'), function (img) {
      if (!img.hasAttribute('alt')) missingAlt += 1;
    });
    Array.prototype.forEach.call(document.querySelectorAll('svg[role="img"]'), function (svg) {
      if (!svg.getAttribute('aria-label') && !svg.querySelector('title')) missingAlt += 1;
    });
    var missingLabels = 0;
    Array.prototype.forEach.call(document.querySelectorAll('input,select,textarea'), function (input) {
      var type = String(input.getAttribute('type') || '').toLowerCase();
      if (type === 'hidden' || type === 'submit' || type === 'button') return;
      var id = input.id;
      var hasLabel = !!input.getAttribute('aria-label') || !!input.getAttribute('aria-labelledby') || (id && document.querySelector('label[for="' + id + '"]')) || !!input.closest('label');
      if (!hasLabel) missingLabels += 1;
    });
    var deadAnchors = [];
    Array.prototype.forEach.call(document.querySelectorAll('a[href^="#"]'), function (link) {
      var target = String(link.getAttribute('href') || '').slice(1);
      if (!target) { deadAnchors.push('# (' + textOf(link).slice(0, 30) + ')'); return; }
      try {
        if (!document.getElementById(target) && !document.getElementsByName(target).length) deadAnchors.push('#' + target);
      } catch (error) {}
    });
    deadAnchors = unique(deadAnchors).slice(0, 6);

    function parseColor(value) {
      var text = String(value || '');
      var start = text.indexOf('(');
      var end = text.indexOf(')', start + 1);
      if (start < 0 || end < 0) return null;
      var parts = text.slice(start + 1, end).split(',');
      if (parts.length < 3) return null;
      var color = { r: parseFloat(parts[0]), g: parseFloat(parts[1]), b: parseFloat(parts[2]), a: parts.length > 3 ? parseFloat(parts[3]) : 1 };
      if (!isFinite(color.r) || !isFinite(color.g) || !isFinite(color.b) || !isFinite(color.a)) return null;
      return color;
    }
    function channelLuminance(channel) {
      var value = channel / 255;
      return value <= 0.03928 ? value / 12.92 : Math.pow((value + 0.055) / 1.055, 2.4);
    }
    function colorLuminance(color) {
      return 0.2126 * channelLuminance(color.r) + 0.7152 * channelLuminance(color.g) + 0.0722 * channelLuminance(color.b);
    }
    function contrastRatio(foreground, background) {
      var first = colorLuminance(foreground);
      var second = colorLuminance(background);
      return (Math.max(first, second) + 0.05) / (Math.min(first, second) + 0.05);
    }
    function solidBackground(el) {
      var current = el;
      for (var depth = 0; current && current.nodeType === 1 && depth < 9; depth += 1) {
        var style = getComputedStyle(current);
        if (style.backgroundImage && style.backgroundImage !== 'none') return null;
        var color = parseColor(style.backgroundColor);
        if (color && color.a >= 0.95) return color;
        if (color && color.a > 0.01) return null;
        current = current.parentElement;
      }
      return null;
    }
    var lowContrast = [];
    Array.prototype.forEach.call(document.querySelectorAll('h1,h2,h3,h4,p,a,button,li,label,strong,em,span'), function (node) {
      if (lowContrast.length >= 6) return;
      try {
        if (!isVisible(node)) return;
        if (node.closest && node.closest('svg,canvas,[aria-hidden="true"],.sr-only,.visually-hidden')) return;
        var ownText = '';
        for (var child = node.firstChild; child; child = child.nextSibling) {
          if (child.nodeType === 3) ownText += child.textContent || '';
        }
        ownText = ownText.replace(/\\s+/g, ' ').trim();
        if (ownText.length < 6) return;
        var nodeStyle = getComputedStyle(node);
        if (parseFloat(nodeStyle.opacity) < 0.6) return;
        var fg = parseColor(nodeStyle.color);
        if (!fg) return;
        var bg = solidBackground(node);
        if (!bg) return;
        var flatFg = { r: fg.r * fg.a + bg.r * (1 - fg.a), g: fg.g * fg.a + bg.g * (1 - fg.a), b: fg.b * fg.a + bg.b * (1 - fg.a), a: 1 };
        var ratio = contrastRatio(flatFg, bg);
        var fontSize = parseFloat(nodeStyle.fontSize) || 16;
        var fontWeight = parseInt(nodeStyle.fontWeight, 10) || 400;
        var largeText = fontSize >= 24 || (fontSize >= 18.66 && fontWeight >= 700);
        if (ratio < (largeText ? 3 : 4.5) - 0.05) {
          lowContrast.push(desc(node) + ' ' + ratio.toFixed(1) + ':1 "' + ownText.slice(0, 28) + '"');
        }
      } catch (error) {}
    });
    lowContrast = unique(lowContrast).slice(0, 6);

    var hiddenSamples = [];
    var hiddenCopy = 0;
    function effectiveOpacity(node) {
      var value = 1;
      var current = node;
      for (var depth = 0; current && current.nodeType === 1 && depth < 8; depth += 1) {
        var style = getComputedStyle(current);
        if (style.display === 'none' || style.visibility === 'hidden') return 0;
        var opacity = parseFloat(style.opacity);
        if (isFinite(opacity)) value *= opacity;
        current = current.parentElement;
      }
      return value;
    }
    Array.prototype.forEach.call(document.querySelectorAll('h1,h2,h3,h4,p,li,blockquote,figure'), function (node) {
      if (hiddenCopy >= 40) return;
      try {
        var rect = node.getBoundingClientRect();
        if (rect.width < 2 || rect.height < 2) return;
        if (node.parentElement && node.parentElement.closest('details:not([open])')) return;
        if (effectiveOpacity(node) < 0.05 && textOf(node).length > 3) {
          hiddenCopy += 1;
          var sample = desc(node);
          var parentSample = node.parentElement ? desc(node.parentElement) : '';
          if (parentSample && parentSample !== sample && hiddenSamples.indexOf(parentSample) < 0) hiddenSamples.push(parentSample);
          else if (hiddenSamples.length < 5) hiddenSamples.push(sample);
        }
      } catch (error) {}
    });

    return {
      label: window.innerWidth === 390 ? 'Phone 390px' : 'Desktop 1440px',
      width: width,
      height: height,
      scrollHeight: scrollHeight,
      scrollY: Math.round(window.scrollY || 0),
      hiddenCopy: hiddenCopy,
      hiddenSamples: hiddenSamples,
      loaded: document.readyState !== 'loading',
      errors: errors.slice(0, 8),
      overflow: overflow,
      scrollWidth: scrollWidth,
      overflowElements: overflowElements,
      title: document.title || '',
      viewportMeta: !!document.querySelector('meta[name="viewport"]'),
      sections: sections.length,
      sectionList: sectionList.slice(0, 14),
      emptySections: emptySections.slice(0, 6),
      headings: headings,
      textLength: visibleText.length,
      h1Count: h1s.length,
      h1Size: firstH1 ? px(getComputedStyle(firstH1).fontSize) : 0,
      h1Text: textOf(firstH1).slice(0, 120),
      bodySize: body ? px(getComputedStyle(body).fontSize) : 0,
      displayFont: String(displayFont).slice(0, 100),
      bodyFont: String(bodyFont).slice(0, 100),
      customFonts: customFonts,
      hasPurpleWash: hasPurpleWash,
      purpleSamples: purpleSamples,
      emoji: unique(emoji).slice(0, 6),
      filler: filler,
      hasReducedMotion: hasReducedMotion,
      hasRevealMotion: hasRevealMotion,
      hasThree: hasThree,
      hasCanvas: hasCanvas,
      hasCssMotion: hasCssMotion,
      roundedElements: roundedElements,
      largeRoundedElements: largeRoundedElements,
      artworkElements: artworkElements,
      repeatedSectionLayouts: repeatedSectionLayouts,
      cardGrids: cardGrids,
      missingAlt: missingAlt,
      missingLabels: missingLabels,
      lowContrast: lowContrast,
      deadAnchors: deadAnchors,
      hasFocusStyles: /:focus-visible|:focus\\b/i.test(cssText),
      lowContrast: lowContrast
    };
  }

  function withTimeout(promise, ms) {
    return Promise.race([
      promise,
      new Promise(function (_, reject) { setTimeout(function () { reject(new Error('timeout')); }, ms); })
    ]);
  }

  function toBase64(buffer) {
    var bytes = new Uint8Array(buffer);
    var binary = '';
    var chunk = 0x8000;
    for (var i = 0; i < bytes.length; i += chunk) {
      binary += String.fromCharCode.apply(null, bytes.subarray(i, i + chunk));
    }
    return btoa(binary);
  }

  function latinFontCss(css) {
    var blocks = [];
    var re = /\\/\\*\\s*latin(?:-ext)?\\s*\\*\\/\\s*(@font-face\\s*\\{[^}]+\\})/g;
    var match;
    while ((match = re.exec(css))) blocks.push(match[1]);
    if (!blocks.length) return '';
    return blocks.join('\\n');
  }

  async function inlineFonts() {
    try {
      var links = Array.prototype.slice.call(document.querySelectorAll('link[rel="stylesheet"]')).filter(function (link) {
        return String(link.href || '').indexOf('fonts.googleapis.com') >= 0;
      });
      if (!links.length) return '';
      var pieces = [];
      var urls = [];
      for (var i = 0; i < links.length && i < 2; i += 1) {
        var res = await withTimeout(fetch(links[i].href), 2200);
        if (!res.ok) continue;
        var css = latinFontCss(await res.text());
        if (!css) continue;
        pieces.push(css);
        var re = /url\\((https:\\/\\/fonts\\.gstatic\\.com\\/[^)]+)\\)/g;
        var match;
        while ((match = re.exec(css))) {
          if (urls.indexOf(match[1]) < 0) urls.push(match[1]);
        }
      }
      if (!pieces.length || !urls.length) return '';
      var inlined = pieces.join('\\n');
      var limited = urls.slice(0, 4);
      var fetched = await Promise.all(limited.map(async function (url) {
        try {
          var response = await withTimeout(fetch(url), 2200);
          if (!response.ok) return null;
          var buffer = await response.arrayBuffer();
          return { url: url, data: toBase64(buffer) };
        } catch (error) { return null; }
      }));
      fetched.forEach(function (item) {
        if (!item) return;
        var replacement = 'url(data:font/woff2;base64,' + item.data + ')';
        inlined = inlined.split(item.url).join(replacement);
        inlined = inlined.split(item.url.replace(/\\)/g, '%29')).join(replacement);
      });
      return inlined;
    } catch (error) {
      return '';
    }
  }

  function replaceCanvasWithImage(original, cloned) {
    try {
      var data = '';
      try { data = original.toDataURL('image/png'); } catch (error) { data = ''; }
      if (!data || data.length < 200) return;
      var img = document.createElement('img');
      img.src = data;
      img.setAttribute('alt', '');
      img.className = cloned.className;
      img.setAttribute('style', cloned.getAttribute('style') || '');
      img.style.width = cloned.getBoundingClientRect().width + 'px';
      img.style.height = cloned.getBoundingClientRect().height + 'px';
      img.style.display = 'block';
      cloned.parentNode.replaceChild(img, cloned);
    } catch (error) {}
  }

  async function capturePage(inlineCss) {
    var width = window.innerWidth;
    var viewportHeight = window.innerHeight;
    var rawHeight = Math.max(document.documentElement.scrollHeight, document.body.scrollHeight, viewportHeight);
    var fullHeight = Math.min(rawHeight, 5200);
    var clone = document.documentElement.cloneNode(true);
    ['js', 'js-motion', 'has-js', 'has-motion', 'motion-ready', 'animations-ready', 'reveal-ready', 'scroll-ready', 'is-loaded', 'loaded'].forEach(function (name) {
      clone.classList.remove(name);
    });
    var originalAll = Array.prototype.slice.call(document.querySelectorAll('*'));
    var clonedAll = Array.prototype.slice.call(clone.querySelectorAll('*'));
    originalAll.forEach(function (node, index) {
      try {
        var target = clonedAll[index];
        if (!target) return;
        var cls = typeof node.className === 'string' ? node.className : '';
        var id = node.id || '';
        if (!/reveal|fade|anim|aos|gsap|scroll|in-view/i.test(cls + ' ' + id)) return;
        var style = getComputedStyle(node);
        if (style.display === 'none' || style.visibility === 'hidden') return;
        if (node.closest && node.closest('nav,header,[role="dialog"],dialog')) return;
        var opacity = parseFloat(style.opacity);
        if (opacity < 0.1) {
          target.style.setProperty('opacity', '1', 'important');
          target.style.setProperty('transform', 'none', 'important');
        }
      } catch (error) {}
    });
    var originalCanvases = Array.prototype.slice.call(document.querySelectorAll('canvas'));
    var clonedCanvases = Array.prototype.slice.call(clone.querySelectorAll('canvas'));
    clonedCanvases.forEach(function (canvas, index) {
      if (originalCanvases[index]) replaceCanvasWithImage(originalCanvases[index], canvas);
    });
    Array.prototype.forEach.call(clone.querySelectorAll('script,noscript'), function (node) {
      if (node.parentNode) node.parentNode.removeChild(node);
    });
    Array.prototype.forEach.call(clone.querySelectorAll('link[rel="stylesheet"],link[rel="preconnect"]'), function (node) {
      if (node.parentNode) node.parentNode.removeChild(node);
    });
    Array.prototype.forEach.call(clone.querySelectorAll('style'), function (style) {
      var css = String(style.textContent || '').replace(/(-?\\d*\\.?\\d+)(?:s|l|d)?vh\\b/g, function (_, number) {
        return (parseFloat(number) * viewportHeight / 100).toFixed(2) + 'px';
      });
      style.textContent = css;
    });
    var cloneBody = clone.querySelector('body');
    if (cloneBody) {
      var originalNodes = Array.prototype.slice.call(document.body.querySelectorAll('*'));
      var cloneNodes = Array.prototype.slice.call(cloneBody.querySelectorAll('*'));
      originalNodes.forEach(function (node, index) {
        try {
          if (getComputedStyle(node).position === 'fixed' && cloneNodes[index]) {
            cloneNodes[index].style.position = 'absolute';
          }
        } catch (error) {}
      });
      cloneBody.style.setProperty('width', width + 'px', 'important');
      cloneBody.style.setProperty('height', 'auto', 'important');
      cloneBody.style.setProperty('min-height', '0', 'important');
      cloneBody.style.setProperty('overflow', 'visible', 'important');
    }
    clone.setAttribute('xmlns', 'http://www.w3.org/1999/xhtml');
    clone.style.setProperty('width', width + 'px', 'important');
    clone.style.setProperty('height', fullHeight + 'px', 'important');
    clone.style.setProperty('min-height', '0', 'important');
    clone.style.setProperty('overflow', 'visible', 'important');
    var head = clone.querySelector('head');
    if (head) {
      var extra = document.createElement('style');
      extra.textContent = (inlineCss || '') + '\\nhtml,body{width:' + width + 'px !important;min-height:0 !important;height:auto !important;overflow:visible !important;}' +
        'html{height:' + fullHeight + 'px !important;}' +
        '*,*::before,*::after{animation-play-state:paused !important;transition:none !important;scroll-behavior:auto !important;}';
      head.appendChild(extra);
    }
    var xml = new XMLSerializer().serializeToString(clone);
    var svg = '<svg xmlns="http://www.w3.org/2000/svg" width="' + width + '" height="' + fullHeight + '">' +
      '<foreignObject x="0" y="0" width="' + width + '" height="' + fullHeight + '">' + xml + '</foreignObject></svg>';
    var img = new Image();
    var loaded = new Promise(function (resolve, reject) {
      img.onload = function () { resolve(true); };
      img.onerror = function () { reject(new Error('Screenshot render failed')); };
    });
    img.src = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(svg);
    await withTimeout(loaded, 6500);
    var targetWidth = width <= 480 ? 250 : 780;
    var heroHeight = Math.max(1, Math.round(targetWidth * viewportHeight / width));
    var scrollHeight = Math.max(document.documentElement.scrollHeight, document.body.scrollHeight);
    var midY = scrollHeight > viewportHeight * 1.25 ? Math.min(scrollHeight - viewportHeight, Math.round(scrollHeight * 0.45)) : null;
    function crop(sourceY) {
      var canvas = document.createElement('canvas');
      canvas.width = targetWidth;
      canvas.height = heroHeight;
      var ctx = canvas.getContext('2d');
      ctx.fillStyle = '#ffffff';
      ctx.fillRect(0, 0, targetWidth, heroHeight);
      ctx.drawImage(img, 0, sourceY, width, viewportHeight, 0, 0, targetWidth, heroHeight);
      return canvas.toDataURL('image/jpeg', 0.78);
    }
    var shots = { hero: crop(0), mid: midY === null ? null : crop(midY) };
    return shots;
  }

  async function run() {
    try {
      if (document.fonts && document.fonts.ready) {
        try { await withTimeout(document.fonts.ready, 2000); } catch (error) {}
      }
      await wait(700);
      var docEl = document.documentElement;
      var previousScrollBehavior = docEl.style.scrollBehavior;
      docEl.style.scrollBehavior = 'auto';
      try { document.body.style.scrollBehavior = 'auto'; } catch (error) {}
      var total = Math.max(docEl.scrollHeight, document.body.scrollHeight);
      var vh = window.innerHeight;
      window.scrollTo(0, 0);
      await wait(120);
      for (var y = vh * 0.45; y < total && y < vh * 12; y += vh * 0.45) {
        window.scrollTo(0, y);
        await wait(80);
        try { window.__nexusReviewFlushIO(false); } catch (error) {}
        await wait(80);
      }
      window.scrollTo(0, Math.min(total, vh * 0.45));
      await wait(80);
      try { window.__nexusReviewFlushIO(false); } catch (error) {}
      await wait(80);
      try { window.__nexusReviewFlushIO(true); } catch (error) {}
      window.scrollTo(0, 0);
      await wait(950);
      docEl.style.scrollBehavior = previousScrollBehavior;
      var audit = collectAudit();
      var shots = null;
      var shotError = '';
      try {
        var inlineCss = await withTimeout(inlineFonts(), 2600).catch(function () { return ''; });
        shots = await capturePage(inlineCss);
      } catch (error) {
        shotError = String((error && error.message) || error).slice(0, 200);
      }
      if (isApp) {
        try {
          var appAudit = await __nexusProbeAppControls(true);
          if (appAudit) audit.app = appAudit;
        } catch (appError) {}
      }
      audit.errors = errors.slice(0, 8);
      audit.loaded = document.readyState !== 'loading';
      window.parent.postMessage({ type: 'nexus-site-review', token: token, audit: audit, shots: shots, shotError: shotError }, '*');
    } catch (error) {
      try {
        var fallback = collectAudit();
        window.parent.postMessage({ type: 'nexus-site-review', token: token, audit: fallback, shots: null, shotError: String((error && error.message) || error).slice(0, 200) }, '*');
      } catch (inner) {}
    }
  }

  var started = false;
  function startReview() {
    if (started) return;
    started = true;
    run();
  }
  if (document.readyState !== 'loading') {
    startReview();
  } else {
    document.addEventListener('DOMContentLoaded', startReview);
    window.addEventListener('load', startReview);
  }
})();
</script>`
  if (/<head\b[^>]*>/i.test(html)) {
    return html.replace(/<head\b[^>]*>/i, (match) => `${match}${probe}`)
  }
  if (/<html\b[^>]*>/i.test(html)) {
    return html.replace(/<html\b[^>]*>/i, (match) => `${match}${probe}`)
  }
  if (/<script\b/i.test(html)) {
    return html.replace(/<script\b/i, () => `${probe}<script`)
  }
  if (/<!doctype[^>]*>/i.test(html)) {
    return html.replace(/<!doctype[^>]*>/i, (match) => `${match}${probe}`)
  }
  return `${probe}${html}`
}

function cleanList(value: unknown, limit = 12): string[] {
  if (!Array.isArray(value)) return []
  return value
    .map((item) => String(item ?? '').replace(/\s+/g, ' ').trim())
    .filter(Boolean)
    .slice(0, limit)
}

function numberValue(value: unknown): number {
  const parsed = Number(value)
  return Number.isFinite(parsed) ? parsed : 0
}

function parseAppAudit(raw: unknown): AppControlAudit | undefined {
  if (!raw || typeof raw !== 'object') return undefined
  const data = raw as Record<string, unknown>
  return {
    buttonsTested: numberValue(data.buttonsTested),
    buttonsWorking: numberValue(data.buttonsWorking),
    deadButtons: cleanList(data.deadButtons, 6),
    formsTested: numberValue(data.formsTested),
    formsWorking: numberValue(data.formsWorking),
    deadForms: cleanList(data.deadForms, 4),
    tabsTested: numberValue(data.tabsTested),
    tabsWorking: numberValue(data.tabsWorking),
    deadLinks: cleanList(data.deadLinks, 6),
    stateChanges: numberValue(data.stateChanges),
  }
}

function parseViewportAudit(
  raw: unknown,
  label: string,
  width: number,
  height: number,
): ReviewViewportAudit {
  const base = emptyAudit(label, width, height)
  if (!raw || typeof raw !== 'object') return base
  const data = raw as Record<string, unknown>
  const app = parseAppAudit(data.app)
  return {
    label,
    width: numberValue(data.width) || width,
    height: numberValue(data.height) || height,
    scrollHeight: numberValue(data.scrollHeight),
    scrollY: numberValue(data.scrollY),
    hiddenCopy: numberValue(data.hiddenCopy),
    hiddenSamples: cleanList(data.hiddenSamples, 5),
    loaded: data.loaded !== false,
    errors: cleanList(data.errors, 8),
    overflow: Boolean(data.overflow),
    scrollWidth: numberValue(data.scrollWidth),
    overflowElements: cleanList(data.overflowElements, 6),
    title: String(data.title ?? '').trim().slice(0, 140),
    viewportMeta: Boolean(data.viewportMeta),
    sections: numberValue(data.sections),
    sectionList: cleanList(data.sectionList, 14),
    emptySections: cleanList(data.emptySections, 6),
    headings: cleanList(data.headings, 16),
    textLength: numberValue(data.textLength),
    h1Count: numberValue(data.h1Count),
    h1Size: numberValue(data.h1Size),
    h1Text: String(data.h1Text ?? '').slice(0, 120),
    bodySize: numberValue(data.bodySize),
    displayFont: String(data.displayFont ?? '').slice(0, 100),
    bodyFont: String(data.bodyFont ?? '').slice(0, 100),
    customFonts: Boolean(data.customFonts),
    hasPurpleWash: Boolean(data.hasPurpleWash),
    purpleSamples: cleanList(data.purpleSamples, 6),
    emoji: cleanList(data.emoji, 6),
    filler: Boolean(data.filler),
    hasReducedMotion: Boolean(data.hasReducedMotion),
    hasRevealMotion: Boolean(data.hasRevealMotion),
    hasThree: Boolean(data.hasThree),
    hasCanvas: Boolean(data.hasCanvas),
    hasCssMotion: Boolean(data.hasCssMotion),
    roundedElements: numberValue(data.roundedElements),
    largeRoundedElements: numberValue(data.largeRoundedElements),
    artworkElements: numberValue(data.artworkElements),
    repeatedSectionLayouts: numberValue(data.repeatedSectionLayouts),
    cardGrids: numberValue(data.cardGrids),
    missingAlt: numberValue(data.missingAlt),
    missingLabels: numberValue(data.missingLabels),
    lowContrast: cleanList(data.lowContrast, 6),
    deadAnchors: cleanList(data.deadAnchors, 6),
    hasFocusStyles: Boolean(data.hasFocusStyles),
    ...(app ? { app } : {}),
  }
}

function parseShots(raw: unknown): ReviewShot | null {
  if (!raw || typeof raw !== 'object') return null
  const data = raw as Record<string, unknown>
  const hero = typeof data.hero === 'string' ? data.hero : ''
  const mid = typeof data.mid === 'string' ? data.mid : null
  if (!hero.startsWith('data:image/')) return null
  return {
    hero,
    mid: mid && mid.startsWith('data:image/') ? mid : null,
  }
}

export function parseReviewMessage(
  data: unknown,
  token: string,
  label: string,
  width: number,
  height: number,
): ViewportPayload | null {
  if (!data || typeof data !== 'object') return null
  const message = data as ProbeMessage
  if (message.type !== 'nexus-site-review' || message.token !== token) return null
  return {
    audit: parseViewportAudit(message.audit, label, width, height),
    shots: parseShots(message.shots),
    shotError: typeof message.shotError === 'string' && message.shotError ? message.shotError : null,
  }
}

const FALLBACK_FONT =
  /^(serif|sans-serif|system-ui|-apple-system|ui-|arial|helvetica|times|georgia|verdana|tahoma|courier|monospace)/i

export function deriveReviewIssues(
  desktop: ReviewViewportAudit,
  phone: ReviewViewportAudit,
  kind: 'site' | 'app' = 'site',
): string[] {
  const issues: string[] = []
  const isApp = kind === 'app'
  for (const viewport of [desktop, phone]) {
    const prefix = viewport.label
    if (!viewport.loaded) issues.push(`${prefix}: the page did not finish loading.`)
    if (viewport.errors.length > 0) {
      issues.push(
        `${prefix}: console error — ${viewport.errors.slice(0, 3).join(' | ')}`,
      )
    }
    if (viewport.overflow) {
      const widest = viewport.overflowElements.slice(0, 3).join('; ')
      issues.push(
        `${prefix}: sideways scroll (${viewport.scrollWidth}px wide vs ${viewport.width}px)${
          widest ? `; widest: ${widest}` : ''
        }.`,
      )
    }
    if (!viewport.title) issues.push(`${prefix}: missing page title.`)
    if (!viewport.viewportMeta) issues.push(`${prefix}: missing viewport meta tag.`)
    if (!isApp && viewport.sections === 0) issues.push(`${prefix}: no sections found.`)
    if (viewport.textLength < 200) {
      issues.push(`${prefix}: very little visible copy (${viewport.textLength} chars).`)
    }
    if (!isApp && viewport.emptySections.length > 0) {
      issues.push(`${prefix}: empty or near-empty section — ${viewport.emptySections.slice(0, 3).join('; ')}.`)
    }
    if (viewport.hiddenCopy > 3) {
      issues.push(
        `${prefix}: ${viewport.hiddenCopy} text block(s) stayed at opacity 0 after scrolling (${viewport.hiddenSamples.slice(0, 3).join(', ')}); reveal animations hide content or never fire.`,
      )
    }
    if (viewport.h1Count !== 1) {
      issues.push(`${prefix}: expected one h1, found ${viewport.h1Count}.`)
    }
    if (!isApp && viewport.h1Size > 0) {
      const minH1 = viewport.width <= 480 ? 28 : 44
      if (viewport.h1Size < minH1) {
        issues.push(`${prefix}: hero headline is only ${viewport.h1Size}px; type hierarchy looks weak.`)
      }
    }
    if (!viewport.customFonts) {
      issues.push(`${prefix}: no custom web font loaded; display type falls back to system fonts.`)
    } else if (FALLBACK_FONT.test(viewport.displayFont) && viewport.displayFont) {
      issues.push(`${prefix}: display heading font is "${viewport.displayFont.split(',')[0]}" — check the display face is applied.`)
    }
    if (!isApp && viewport.hasPurpleWash) {
      issues.push(
        `${prefix}: purple/indigo wash detected (${viewport.purpleSamples.slice(0, 4).join(', ')}); use one accent from the brief.`,
      )
    }
    if (viewport.emoji.length > 0) {
      issues.push(`${prefix}: emoji in copy (${viewport.emoji.join(' ')}); replace with inline SVG or remove.`)
    }
    if (viewport.filler) {
      issues.push(`${prefix}: filler or placeholder copy found; replace with real business copy.`)
    }
    if (viewport.roundedElements < 3 || viewport.largeRoundedElements < 1) {
      issues.push(
        `${prefix}: almost no rounded corners (${viewport.roundedElements} rounded element(s), ${viewport.largeRoundedElements} large radius(es)); use 20-32px cards, rounded art frames, pill buttons and pill labels.`,
      )
    }
    if (!isApp && viewport.artworkElements === 0) {
      issues.push(
        `${prefix}: no real visual artwork found; add a substantial hero illustration, inline SVG/CSS art or canvas/WebGL scene.`,
      )
    }
    if (!viewport.hasCssMotion && !viewport.hasRevealMotion && !viewport.hasThree) {
      issues.push(
        `${prefix}: no motion or interaction found; add scroll reveals, a staggered hero entrance, count-ups, a marquee or hover motion.`,
      )
    }
    if (!isApp && viewport.repeatedSectionLayouts >= 3) {
      issues.push(
        `${prefix}: ${viewport.repeatedSectionLayouts} sections repeat the same layout skeleton; vary section shapes.`,
      )
    }
    if (!isApp && viewport.cardGrids > 0) {
      issues.push(
        `${prefix}: ${viewport.cardGrids} repeated equal-card grid${viewport.cardGrids === 1 ? '' : 's'} found; make section layouts varied and custom.`,
      )
    }
    if (isApp && !viewport.app) {
      issues.push(`${prefix}: app control audit did not run.`)
    }
    if (isApp && viewport.app) {
      const app = viewport.app
      const tested = app.buttonsTested + app.formsTested + app.tabsTested
      if (tested === 0) {
        issues.push(`${prefix}: no working buttons, tabs or forms were found to test.`)
      }
      if (app.deadButtons.length > 0) {
        issues.push(`${prefix}: dead button(s) did not change state — ${app.deadButtons.slice(0, 4).join(', ')}.`)
      } else if (app.buttonsTested > 0 && app.buttonsWorking === 0) {
        issues.push(`${prefix}: no button changed state (${app.buttonsTested} tested).`)
      }
      if (app.deadForms.length > 0) {
        issues.push(`${prefix}: form(s) did not change state on submit — ${app.deadForms.slice(0, 3).join(', ')}.`)
      } else if (app.formsTested > 0 && app.formsWorking === 0) {
        issues.push(`${prefix}: no form submission changed state (${app.formsTested} tested).`)
      }
      if (app.tabsTested > 0 && app.tabsWorking < app.tabsTested) {
        issues.push(
          `${prefix}: tabs did not switch panels (${app.tabsWorking}/${app.tabsTested} worked).`,
        )
      }
      if (app.deadLinks.length > 0) {
        issues.push(`${prefix}: dead links (${app.deadLinks.slice(0, 4).join(', ')}).`)
      }
    }
    if (viewport.missingAlt > 0) {
      issues.push(`${prefix}: ${viewport.missingAlt} image(s)/meaningful SVG(s) missing alt or aria-label.`)
    }
    if (viewport.missingLabels > 0) {
      issues.push(`${prefix}: ${viewport.missingLabels} form field(s) missing a label.`)
    }
    if (viewport.lowContrast.length > 0) {
      issues.push(
        `${prefix}: low text contrast — ${viewport.lowContrast.slice(0, 3).join('; ')}.`,
      )
    }
    if (viewport.deadAnchors.length > 0) {
      issues.push(`${prefix}: dead anchor links (${viewport.deadAnchors.join(', ')}).`)
    }
    if (!viewport.hasReducedMotion) {
      issues.push(`${prefix}: no prefers-reduced-motion fallback found.`)
    }
    if (!viewport.hasFocusStyles) {
      issues.push(`${prefix}: no visible :focus-visible styles found.`)
    }
  }
  return Array.from(new Set(issues)).slice(0, 24)
}

function loadImage(src: string): Promise<HTMLImageElement | null> {
  return new Promise((resolve) => {
    if (typeof Image === 'undefined') {
      resolve(null)
      return
    }
    const image = new Image()
    image.onload = () => resolve(image)
    image.onerror = () => resolve(null)
    image.src = src
  })
}

/** Stitch the four browser screenshots into one contact sheet for the review model. */
export async function composeContactSheet(
  desktop: ReviewShot | null,
  phone: ReviewShot | null,
): Promise<string | null> {
  if (typeof document === 'undefined' || !document.createElement) return null
  if (!desktop && !phone) return null
  const pad = 24
  const gap = 20
  const desktopW = 780
  const desktopH = 488
  const phoneW = 250
  const phoneH = 541
  const width = pad * 2 + desktopW + gap + phoneW
  const labelH = 26
  const hasSecondRow = Boolean(desktop?.mid || phone?.mid)
  const rowH = Math.max(desktopH, phoneH)
  const height = pad * 2 + labelH + rowH + (hasSecondRow ? gap + labelH + rowH : 0)
  const canvas = document.createElement('canvas')
  canvas.width = width
  canvas.height = height
  const ctx = canvas.getContext('2d')
  if (!ctx) return null
  const paint: CanvasRenderingContext2D = ctx
  paint.fillStyle = '#0c1114'
  paint.fillRect(0, 0, width, height)
  paint.font = '600 15px system-ui, sans-serif'
  paint.textBaseline = 'middle'

  const [dHero, dMid, pHero, pMid] = await Promise.all([
    desktop ? loadImage(desktop.hero) : Promise.resolve(null),
    desktop?.mid ? loadImage(desktop.mid) : Promise.resolve(null),
    phone ? loadImage(phone.hero) : Promise.resolve(null),
    phone?.mid ? loadImage(phone.mid) : Promise.resolve(null),
  ])

  function label(text: string, x: number, y: number, color = '#d9e6e3') {
    paint.fillStyle = color
    paint.fillText(text, x, y + 13)
  }
  function draw(image: HTMLImageElement | null, x: number, y: number, w: number, h: number) {
    if (!image) return
    paint.save()
    paint.fillStyle = '#ffffff'
    paint.fillRect(x, y, w, h)
    paint.drawImage(image, x, y, w, h)
    paint.strokeStyle = 'rgba(255,255,255,0.16)'
    paint.lineWidth = 1
    paint.strokeRect(x + 0.5, y + 0.5, w - 1, h - 1)
    paint.restore()
  }

  const topLabelY = pad
  const topY = topLabelY + labelH
  if (desktop) {
    label('Desktop 1440px · top of page', pad, topLabelY)
    draw(dHero, pad, topY, desktopW, desktopH)
  } else {
    label('Desktop 1440px · no screenshot', pad, topLabelY, '#93a4a1')
  }
  const phoneX = pad + desktopW + gap
  if (phone) {
    label('Phone 390px · top', phoneX, topLabelY)
    draw(pHero, phoneX, topY, phoneW, phoneH)
  } else {
    label('Phone 390px · no screenshot', phoneX, topLabelY, '#93a4a1')
  }

  if (hasSecondRow) {
    const secondLabelY = topY + rowH + gap
    const secondY = secondLabelY + labelH
    if (desktop?.mid) {
      label('Desktop 1440px · mid-page', pad, secondLabelY)
      draw(dMid, pad, secondY, desktopW, desktopH)
    }
    if (phone?.mid) {
      label('Phone 390px · mid-page', phoneX, secondLabelY)
      draw(pMid, phoneX, secondY, phoneW, phoneH)
    }
  }

  let dataUrl = canvas.toDataURL('image/jpeg', 0.76)
  if (dataUrl.length > 1_350_000) {
    dataUrl = canvas.toDataURL('image/jpeg', 0.58)
  }
  return dataUrl.length > 2000 ? dataUrl : null
}

export function runSiteReview(
  html: string,
  options: { timeoutMs?: number; signal?: AbortSignal; kind?: 'site' | 'app' } = {},
): Promise<SiteReviewCapture> {
  const timeoutMs = options.timeoutMs ?? 19000
  const fallback = (): SiteReviewCapture => {
    const desktop = emptyAudit('Desktop 1440px', REVIEW_WIDTHS.desktop, REVIEW_HEIGHTS.desktop)
    const phone = emptyAudit('Phone 390px', REVIEW_WIDTHS.phone, REVIEW_HEIGHTS.phone)
    return {
      audit: {
        issues: ['The browser could not capture screenshots for this review.'],
        desktop,
        phone,
        screenshot: false,
      },
      screenshot: null,
    }
  }
  if (
    !html.trim() ||
    options.signal?.aborted ||
    typeof window === 'undefined' ||
    typeof document === 'undefined' ||
    typeof window.postMessage !== 'function'
  ) {
    return Promise.resolve(fallback())
  }

  const token = `review-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`
  const host = document.createElement('div')
  host.setAttribute('aria-hidden', 'true')
  host.style.cssText =
    'position:fixed;left:0;top:0;width:1440px;height:900px;overflow:hidden;opacity:0;pointer-events:none;z-index:-2147483647;'
  const specs = [
    {
      key: 'desktop' as const,
      label: 'Desktop 1440px',
      width: REVIEW_WIDTHS.desktop,
      height: REVIEW_HEIGHTS.desktop,
    },
    {
      key: 'phone' as const,
      label: 'Phone 390px',
      width: REVIEW_WIDTHS.phone,
      height: REVIEW_HEIGHTS.phone,
    },
  ]
  document.body.appendChild(host)
  const results = new Map<string, ViewportPayload>()
  let currentFrame: HTMLIFrameElement | null = null
  let currentSpec: (typeof specs)[number] | null = null
  let finished = false
  let timer = 0
  let resolveReview: (value: SiteReviewCapture) => void = () => {}
  const reviewPromise = new Promise<SiteReviewCapture>((resolve) => {
    resolveReview = resolve
  })
  const onAbort = () => {
    if (!finished) void finish()
  }
  const cleanup = () => {
    window.removeEventListener('message', onMessage)
    window.removeEventListener('abort', onAbort)
    options.signal?.removeEventListener('abort', onAbort)
    window.clearTimeout(timer)
    host.remove()
  }
  const finish = async () => {
      if (finished) return
      finished = true
      cleanup()
      const desktopPayload = results.get('desktop') ?? null
      const phonePayload = results.get('phone') ?? null
      const desktop =
        desktopPayload?.audit ??
        emptyAudit('Desktop 1440px', REVIEW_WIDTHS.desktop, REVIEW_HEIGHTS.desktop)
      const phone =
        phonePayload?.audit ?? emptyAudit('Phone 390px', REVIEW_WIDTHS.phone, REVIEW_HEIGHTS.phone)
      if (!desktopPayload) desktop.loaded = false
      if (!phonePayload) phone.loaded = false
      const issues = deriveReviewIssues(desktop, phone, options.kind === 'app' ? 'app' : 'site')
      if (!desktopPayload) issues.push('Desktop 1440px: screenshot and audit timed out.')
      if (!phonePayload) issues.push('Phone 390px: screenshot and audit timed out.')
      const shotError = desktopPayload?.shotError || phonePayload?.shotError
      if (shotError) issues.push(`Screenshot capture note: ${shotError}.`)
      let screenshot: string | null = null
      try {
        screenshot = await composeContactSheet(
          desktopPayload?.shots ?? null,
          phonePayload?.shots ?? null,
        )
      } catch {
        screenshot = null
      }
      if (!screenshot) {
        issues.push('Screenshots could not be rendered in this browser; review used the DOM audit and HTML.')
      }
      resolveReview({
        audit: {
          issues: Array.from(new Set(issues)).slice(0, 20),
          desktop,
          phone,
          screenshot: Boolean(screenshot),
        },
        screenshot,
      })
    }
    const mount = (spec: (typeof specs)[number]) => {
      if (finished) return
      currentSpec = spec
      const frame = document.createElement('iframe')
      frame.setAttribute('sandbox', 'allow-scripts')
      frame.setAttribute('tabindex', '-1')
      frame.setAttribute('title', `Site review ${spec.label}`)
      frame.style.cssText = `width:${spec.width}px;height:${spec.height}px;border:0;`
      frame.srcdoc = injectReviewProbe(html, token, options.kind === 'app')
      host.appendChild(frame)
      currentFrame = frame
    }
    const onMessage = (event: MessageEvent) => {
      if (!currentFrame || !currentSpec || event.source !== currentFrame.contentWindow) return
      const parsed = parseReviewMessage(event.data, token, currentSpec.label, currentSpec.width, currentSpec.height)
      if (!parsed) return
      results.set(currentSpec.key, parsed)
      if (currentFrame.parentNode) currentFrame.parentNode.removeChild(currentFrame)
      currentFrame = null
      currentSpec = null
      const next = specs.find((spec) => !results.has(spec.key))
      if (next) mount(next)
      else void finish()
    }
    window.addEventListener('message', onMessage)
    options.signal?.addEventListener('abort', onAbort, { once: true })
    timer = window.setTimeout(() => {
      if (!finished) void finish()
    }, timeoutMs)
    mount(specs[0])
  return reviewPromise
}
