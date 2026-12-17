/**
 * Shared in-iframe probe for generated apps.
 *
 * It fills and submits local forms, clicks visible buttons and switches tabs,
 * and records whether the page state actually changed. It runs inside the
 * hidden sandboxed review/check iframes, so it must be self-contained plain JS.
 */

export type AppControlAudit = {
  buttonsTested: number
  buttonsWorking: number
  deadButtons: string[]
  formsTested: number
  formsWorking: number
  deadForms: string[]
  tabsTested: number
  tabsWorking: number
  deadLinks: string[]
  stateChanges: number
}

export const APP_CONTROL_PROBE_JS = `
  function __nexusAppText(el) {
    if (!el) return '';
    return String(el.textContent || '').replace(/\\s+/g, ' ').trim();
  }
  function __nexusAppDesc(el) {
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
  function __nexusAppLabel(el) {
    if (!el) return 'control';
    var text = __nexusAppText(el) || el.getAttribute('aria-label') || el.getAttribute('title') || el.id || __nexusAppDesc(el);
    return String(text).replace(/\\s+/g, ' ').trim().slice(0, 44) || 'control';
  }
  function __nexusAppVisible(el) {
    try {
      var style = getComputedStyle(el);
      if (!style || style.display === 'none' || style.visibility === 'hidden') return false;
      var rect = el.getBoundingClientRect();
      return rect.width > 1 && rect.height > 1 && rect.right > 0 && rect.left < window.innerWidth;
    } catch (error) { return false; }
  }
  function __nexusAppIsActive(el) {
    try {
      if (!el) return false;
      if (el.getAttribute('aria-pressed') === 'true' || el.getAttribute('aria-selected') === 'true' || el.getAttribute('aria-current')) return true;
      var cls = el.classList;
      return !!(cls && (cls.contains('active') || cls.contains('is-active') || cls.contains('selected') || cls.contains('current')));
    } catch (error) { return false; }
  }
  function __nexusAppUnique(list) {
    var out = [];
    for (var i = 0; i < list.length; i += 1) { if (list[i] && out.indexOf(list[i]) < 0) out.push(list[i]); }
    return out;
  }
  function __nexusAppWait(ms) { return new Promise(function (resolve) { setTimeout(resolve, ms); }); }
  function __nexusAppSignature() {
    var body = document.body;
    var html = body ? String(body.innerHTML || '') : '';
    var styleBits = '';
    var styled = document.querySelectorAll('[style]');
    for (var i = 0; i < styled.length && i < 140; i += 1) styleBits += String(styled[i].getAttribute('style') || '') + ';';
    var states = '';
    var stateNodes = document.querySelectorAll('[aria-selected="true"],[aria-expanded="true"],[aria-pressed="true"],dialog[open]');
    for (var j = 0; j < stateNodes.length && j < 80; j += 1) states += __nexusAppDesc(stateNodes[j]) + ';';
    var values = '';
    var fields = document.querySelectorAll('input,select,textarea');
    for (var k = 0; k < fields.length && k < 120; k += 1) {
      var field = fields[k];
      values += String(field.value || '') + '|' + (field.checked ? '1' : '0') + ';';
    }
    return html + '|' + styleBits + '|' + states + '|' + values + '|' + String(location.hash || '');
  }
  async function __nexusProbeAppControls(isApp) {
    var result = {
      buttonsTested: 0,
      buttonsWorking: 0,
      deadButtons: [],
      formsTested: 0,
      formsWorking: 0,
      deadForms: [],
      tabsTested: 0,
      tabsWorking: 0,
      deadLinks: [],
      stateChanges: 0
    };
    if (!isApp) return result;
    var deadLinks = [];
    Array.prototype.forEach.call(document.querySelectorAll('a'), function (link) {
      if (!__nexusAppVisible(link)) return;
      var href = String(link.getAttribute('href') || '').trim();
      if (!href || href === '#' || /^javascript:/i.test(href)) deadLinks.push(__nexusAppLabel(link));
    });
    result.deadLinks = __nexusAppUnique(deadLinks).slice(0, 6);
    var originalConfirm = window.confirm;
    var originalAlert = window.alert;
    var originalPrompt = window.prompt;
    try { window.confirm = function () { return true; }; } catch (error) {}
    try { window.alert = function () {}; } catch (error) {}
    try { window.prompt = function () { return 'Sample'; }; } catch (error) {}
    function blockNav(event) {
      if (event.type === 'submit') { event.preventDefault(); return; }
      var target = event.target && event.target.closest ? event.target.closest('a,button') : null;
      if (!target) return;
      if (target.tagName === 'A') { event.preventDefault(); return; }
      if (target.tagName === 'BUTTON' && String(target.getAttribute('type') || 'submit').toLowerCase() === 'submit') {
        event.preventDefault();
      }
    }
    document.addEventListener('click', blockNav, true);
    document.addEventListener('submit', blockNav, true);
    function closeOverlays() {
      try { document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })); } catch (error) {}
      try {
        var openDialog = document.querySelector('dialog[open]');
        if (openDialog) {
          var closeBtn = openDialog.querySelector('button[aria-label*="close" i],button[data-close],.close');
          if (closeBtn) closeBtn.click();
        }
      } catch (error) {}
    }

    // 1. Forms first: a login or request form may reveal the main workspace.
    var demoEmail = '';
    var demoPassword = '';
    try {
      var pageText = String((document.body && document.body.innerText) || '');
      var emailMatch = pageText.match(/[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\\.[A-Za-z]{2,}/);
      if (emailMatch) demoEmail = emailMatch[0];
      var passMatch = pageText.match(/(?:password|passcode|pass|pin)\\s*[:\\-]?\\s*([A-Za-z0-9!@#$%^&*_.-]{4,24})/i);
      if (passMatch) demoPassword = passMatch[1];
    } catch (error) {}
    var forms = Array.prototype.slice.call(document.querySelectorAll('form')).filter(__nexusAppVisible).slice(0, 6);
    for (var f = 0; f < forms.length; f += 1) {
      var form = forms[f];
      if (!__nexusAppVisible(form)) continue;
      var fields = Array.prototype.slice.call(form.querySelectorAll('input,select,textarea')).filter(function (field) {
        if (!__nexusAppVisible(field)) return false;
        var type = String(field.getAttribute('type') || '').toLowerCase();
        return type !== 'hidden' && type !== 'submit' && type !== 'button' && type !== 'checkbox' && type !== 'radio';
      });
      fields.forEach(function (field, index) {
        try {
          var type = String(field.getAttribute('type') || field.tagName || '').toLowerCase();
          if (field.tagName === 'SELECT') {
            if (field.options && field.options.length > 1) field.selectedIndex = Math.min(1, field.options.length - 1);
          } else if (type === 'email') field.value = demoEmail || 'demo@example.com';
          else if (type === 'number') field.value = '2';
          else if (type === 'tel') field.value = '5551234567';
          else if (type === 'date') field.value = new Date().toISOString().slice(0, 10);
          else if (type === 'password') field.value = demoPassword || 'demo1234';
          else if (type === 'time') field.value = '10:00';
          else if (type === 'url') field.value = 'https://example.com';
          else field.value = index === 0 ? 'Sample request' : 'Sample detail';
          field.dispatchEvent(new Event('input', { bubbles: true }));
          field.dispatchEvent(new Event('change', { bubbles: true }));
        } catch (error) {}
      });
      Array.prototype.forEach.call(form.querySelectorAll('input[type="checkbox"],input[type="radio"]'), function (box) {
        try {
          if (box.required || box.type === 'radio') {
            box.checked = true;
            box.dispatchEvent(new Event('change', { bubbles: true }));
          }
        } catch (error) {}
      });
      var formBefore = __nexusAppSignature();
      var submitter = form.querySelector('button[type="submit"],button:not([type]),input[type="submit"]');
      try {
        if (submitter && __nexusAppVisible(submitter) && !submitter.disabled) submitter.click();
        else form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
      } catch (error) {}
      await __nexusAppWait(100);
      var formAfter = __nexusAppSignature();
      result.formsTested += 1;
      if (formAfter !== formBefore) {
        result.formsWorking += 1;
        result.stateChanges += 1;
      } else {
        result.deadForms.push(__nexusAppLabel(form));
      }
      closeOverlays();
      await __nexusAppWait(20);
    }

    // 2. Buttons (tabs are tested separately below).
    var buttons = Array.prototype.slice.call(document.querySelectorAll('button:not([role="tab"]),[role="button"]:not([role="tab"])')).filter(function (el) {
      if (!__nexusAppVisible(el)) return false;
      if (el.disabled || el.getAttribute('aria-disabled') === 'true') return false;
      if (__nexusAppIsActive(el)) return false;
      if (el.closest && el.closest('[aria-hidden="true"]')) return false;
      return true;
    }).slice(0, 24);
    for (var b = 0; b < buttons.length; b += 1) {
      var btn = buttons[b];
      if (!__nexusAppVisible(btn)) continue;
      var isSubmit = btn.tagName === 'BUTTON' && String(btn.getAttribute('type') || 'submit').toLowerCase() === 'submit' && btn.form;
      if (isSubmit) continue;
      var label = __nexusAppLabel(btn);
      var before = __nexusAppSignature();
      var beforeHash = String(location.hash || '');
      var beforeActive = document.activeElement;
      try { btn.click(); } catch (error) {}
      await __nexusAppWait(60);
      var after = __nexusAppSignature();
      var changed = after !== before || String(location.hash || '') !== beforeHash || document.activeElement !== beforeActive;
      if (changed) {
        result.buttonsTested += 1;
        result.buttonsWorking += 1;
        result.stateChanges += 1;
      } else if (!/^(reset|clear|cancel|close|dismiss|back|sign out|log out|logout)\\b/i.test(label)) {
        result.buttonsTested += 1;
        result.deadButtons.push(label);
      }
      closeOverlays();
      await __nexusAppWait(20);
    }

    // 3. Tabs with role="tab".
    var tabs = Array.prototype.slice.call(document.querySelectorAll('[role="tab"]')).filter(__nexusAppVisible).slice(0, 12);
    for (var t = 0; t < tabs.length; t += 1) {
      var tab = tabs[t];
      if (!__nexusAppVisible(tab)) continue;
      var tabBefore = __nexusAppSignature();
      try { tab.click(); } catch (error) {}
      await __nexusAppWait(60);
      var tabAfter = __nexusAppSignature();
      result.tabsTested += 1;
      if (tabAfter !== tabBefore) {
        result.tabsWorking += 1;
        result.stateChanges += 1;
      }
      closeOverlays();
      await __nexusAppWait(20);
    }
    document.removeEventListener('click', blockNav, true);
    document.removeEventListener('submit', blockNav, true);
    try { window.confirm = originalConfirm; } catch (error) {}
    try { window.alert = originalAlert; } catch (error) {}
    try { window.prompt = originalPrompt; } catch (error) {}
    result.deadButtons = __nexusAppUnique(result.deadButtons).slice(0, 6);
    result.deadForms = __nexusAppUnique(result.deadForms).slice(0, 4);
    return result;
  }
`
