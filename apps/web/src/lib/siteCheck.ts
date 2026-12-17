/**
 * Real browser check for a generated site.
 *
 * The site is loaded into two hidden sandboxed iframes at desktop (1440px)
 * and phone (390px) widths. A small probe inside each frame records console
 * errors and measures layout, then posts the result back to this page.
 */

import { APP_CONTROL_PROBE_JS, type AppControlAudit } from './appControlProbe'

export type { AppControlAudit }

export type SiteCheckViewport = {
  label: string
  width: number
  passed: boolean
  loaded: boolean
  errors: string[]
  overflow: boolean
  scrollWidth: number
  innerWidth: number
  title: string
  sections: number
  textLength: number
  viewportMeta: boolean
  detail: string
  app?: AppControlAudit
}

export type SiteCheckItem = {
  id: string
  label: string
  passed: boolean
  detail: string
}

export type SiteCheckResult = {
  passed: boolean
  checkedAt: string
  desktop: SiteCheckViewport
  phone: SiteCheckViewport
  checks: SiteCheckItem[]
}

type ProbeMessage = {
  type?: unknown
  token?: unknown
  width?: unknown
  scrollWidth?: unknown
  title?: unknown
  sections?: unknown
  textLength?: unknown
  viewportMeta?: unknown
  errors?: unknown
  loaded?: unknown
  app?: unknown
}

export const CHECK_WIDTHS = { desktop: 1440, phone: 390 } as const

export function injectCheckProbe(
  html: string,
  token: string,
  isApp = false,
): string {
  const safeToken = JSON.stringify(token)
  const probe = `<script data-nexus-check>
(function () {
  var token = ${safeToken};
  var isApp = ${isApp ? 'true' : 'false'};
  ${APP_CONTROL_PROBE_JS}
  var errors = [];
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
  var sent = false;
  async function send() {
    if (sent) return;
    sent = true;
    var appAudit = null;
    if (isApp) {
      try { appAudit = await __nexusProbeAppControls(true); } catch (error) {}
    }
    try {
      var doc = document.documentElement;
      var body = document.body;
      window.parent.postMessage({
        type: 'nexus-site-check',
        token: token,
        width: window.innerWidth,
        scrollWidth: Math.max(doc ? doc.scrollWidth : 0, body ? body.scrollWidth : 0),
        title: document.title || '',
        sections: document.querySelectorAll('section,header,footer,main').length,
        textLength: body ? String(body.innerText || '').trim().length : 0,
        viewportMeta: !!document.querySelector('meta[name="viewport"]'),
        errors: errors.slice(0, 8),
        loaded: document.readyState !== 'loading',
        app: appAudit
      }, '*');
    } catch (error) {}
  }
  var scheduled = false;
  function schedule() {
    if (scheduled) return;
    scheduled = true;
    setTimeout(send, 700);
  }
  if (document.readyState !== 'loading') {
    schedule();
  } else {
    document.addEventListener('DOMContentLoaded', schedule);
    window.addEventListener('load', schedule);
  }
  setTimeout(send, 4000);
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

export function parseCheckMessage(
  data: unknown,
  token: string,
  label: string,
  expectedWidth: number,
): SiteCheckViewport | null {
  if (!data || typeof data !== 'object') return null
  const message = data as ProbeMessage
  if (message.type !== 'nexus-site-check' || message.token !== token) return null
  const errors = Array.isArray(message.errors)
    ? message.errors.map((item) => String(item)).filter(Boolean)
    : []
  const innerWidth = Number(message.width) || expectedWidth
  const scrollWidth = Number(message.scrollWidth) || 0
  const title = typeof message.title === 'string' ? message.title.trim() : ''
  const sections = Number(message.sections) || 0
  const textLength = Number(message.textLength) || 0
  const viewportMeta = Boolean(message.viewportMeta)
  const loaded = message.loaded !== false
  const rawApp = message.app && typeof message.app === 'object' ? (message.app as Record<string, unknown>) : null
  const app: AppControlAudit | undefined = rawApp
    ? {
        buttonsTested: Number(rawApp.buttonsTested) || 0,
        buttonsWorking: Number(rawApp.buttonsWorking) || 0,
        deadButtons: Array.isArray(rawApp.deadButtons) ? rawApp.deadButtons.map(String).slice(0, 6) : [],
        formsTested: Number(rawApp.formsTested) || 0,
        formsWorking: Number(rawApp.formsWorking) || 0,
        deadForms: Array.isArray(rawApp.deadForms) ? rawApp.deadForms.map(String).slice(0, 4) : [],
        tabsTested: Number(rawApp.tabsTested) || 0,
        tabsWorking: Number(rawApp.tabsWorking) || 0,
        deadLinks: Array.isArray(rawApp.deadLinks) ? rawApp.deadLinks.map(String).slice(0, 6) : [],
        stateChanges: Number(rawApp.stateChanges) || 0,
      }
    : undefined
  const overflow = scrollWidth > innerWidth + 1
  const problems: string[] = []
  if (!loaded) problems.push('page did not finish loading')
  if (errors.length > 0) problems.push(`${errors.length} console error${errors.length === 1 ? '' : 's'}`)
  if (overflow) problems.push(`page is wider than ${innerWidth}px (${scrollWidth}px)`)
  if (!title) problems.push('missing page title')
  if (sections === 0) problems.push('no page sections found')
  if (textLength === 0) problems.push('page has no visible text')
  if (!viewportMeta) problems.push('missing viewport meta tag')
  return {
    label,
    width: expectedWidth,
    passed: problems.length === 0,
    loaded,
    errors,
    overflow,
    scrollWidth,
    innerWidth,
    title,
    sections,
    textLength,
    viewportMeta,
    detail: problems.length === 0 ? 'Renders cleanly.' : problems.join('; '),
    ...(app ? { app } : {}),
  }
}

function failedViewport(label: string, width: number, detail: string): SiteCheckViewport {
  return {
    label,
    width,
    passed: false,
    loaded: false,
    errors: [],
    overflow: false,
    scrollWidth: 0,
    innerWidth: width,
    title: '',
    sections: 0,
    textLength: 0,
    viewportMeta: false,
    detail,
  }
}

export function buildCheckResult(
  desktop: SiteCheckViewport,
  phone: SiteCheckViewport,
  kind: 'site' | 'app' = 'site',
): SiteCheckResult {
  const bothLoaded = desktop.loaded && phone.loaded
  const totalErrors = desktop.errors.length + phone.errors.length
  const checks: SiteCheckItem[] = [
    {
      id: 'desktop',
      label: 'Desktop 1440px',
      passed: desktop.passed,
      detail: desktop.detail,
    },
    {
      id: 'phone',
      label: 'Phone 390px',
      passed: phone.passed,
      detail: phone.detail,
    },
    {
      id: 'console',
      label: 'No console errors',
      passed: bothLoaded && totalErrors === 0,
      detail: !bothLoaded
        ? 'Could not load the page at both widths.'
        : totalErrors === 0
          ? 'No errors in either width.'
          : [...desktop.errors, ...phone.errors].slice(0, 3).join(' | '),
    },
    {
      id: 'overflow',
      label: 'No sideways scroll',
      passed: bothLoaded && !desktop.overflow && !phone.overflow,
      detail: !bothLoaded
        ? 'Could not load the page at both widths.'
        : !desktop.overflow && !phone.overflow
          ? 'Fits both widths.'
          : `Desktop ${desktop.scrollWidth}px, phone ${phone.scrollWidth}px.`,
    },
  ]
  const appDesktop = desktop.app
  const appPhone = phone.app
  if (kind === 'app' && (!appDesktop || !appPhone)) {
    checks.push({
      id: 'controls',
      label: 'Buttons, tabs and forms work',
      passed: false,
      detail: 'App control audit did not run at both widths.',
    })
    checks.push({
      id: 'dead-links',
      label: 'No dead links',
      passed: false,
      detail: 'App link audit did not run at both widths.',
    })
  } else if (appDesktop || appPhone) {
    const apps = [appDesktop, appPhone].filter((item): item is AppControlAudit => Boolean(item))
    const buttonsTested = apps.reduce((sum, item) => sum + item.buttonsTested, 0)
    const buttonsWorking = apps.reduce((sum, item) => sum + item.buttonsWorking, 0)
    const formsTested = apps.reduce((sum, item) => sum + item.formsTested, 0)
    const formsWorking = apps.reduce((sum, item) => sum + item.formsWorking, 0)
    const tabsTested = apps.reduce((sum, item) => sum + item.tabsTested, 0)
    const tabsWorking = apps.reduce((sum, item) => sum + item.tabsWorking, 0)
    const deadButtons = Array.from(new Set(apps.flatMap((item) => item.deadButtons)))
    const deadForms = Array.from(new Set(apps.flatMap((item) => item.deadForms)))
    const deadLinks = Array.from(new Set(apps.flatMap((item) => item.deadLinks)))
    const controlsPassed =
      buttonsTested + formsTested + tabsTested > 0 &&
      deadButtons.length === 0 &&
      deadForms.length === 0 &&
      (buttonsTested === 0 || buttonsWorking > 0) &&
      (formsTested === 0 || formsWorking > 0) &&
      (tabsTested === 0 || tabsWorking === tabsTested)
    const controlProblems: string[] = []
    if (buttonsTested + formsTested + tabsTested === 0) controlProblems.push('no buttons, tabs or forms found')
    if (deadButtons.length > 0) controlProblems.push(`dead buttons: ${deadButtons.slice(0, 3).join(', ')}`)
    else if (buttonsTested > 0 && buttonsWorking === 0) controlProblems.push('no button changed state')
    if (deadForms.length > 0) controlProblems.push(`dead forms: ${deadForms.slice(0, 2).join(', ')}`)
    else if (formsTested > 0 && formsWorking === 0) controlProblems.push('no form changed state')
    if (tabsTested > 0 && tabsWorking < tabsTested) {
      controlProblems.push(`tabs did not switch panels (${tabsWorking}/${tabsTested})`)
    }
    checks.push({
      id: 'controls',
      label: 'Buttons, tabs and forms work',
      passed: controlsPassed,
      detail: controlsPassed
        ? `${buttonsWorking}/${buttonsTested} buttons, ${tabsWorking}/${tabsTested} tabs and ${formsWorking}/${formsTested} forms changed state.`
        : controlProblems.join('; '),
    })
    checks.push({
      id: 'dead-links',
      label: 'No dead links',
      passed: deadLinks.length === 0,
      detail: deadLinks.length === 0 ? 'No empty or placeholder links.' : `Dead links: ${deadLinks.slice(0, 4).join(', ')}.`,
    })
  }
  return {
    passed: checks.every((item) => item.passed),
    checkedAt: new Date().toISOString(),
    desktop,
    phone,
    checks,
  }
}

export function runSiteCheck(
  html: string,
  options: { timeoutMs?: number; kind?: 'site' | 'app' } = {},
): Promise<SiteCheckResult> {
  const timeoutMs = options.timeoutMs ?? 9000
  if (
    !html.trim() ||
    typeof window === 'undefined' ||
    typeof document === 'undefined' ||
    typeof window.postMessage !== 'function'
  ) {
    const desktop = failedViewport('Desktop 1440px', CHECK_WIDTHS.desktop, 'No site HTML to check.')
    const phone = failedViewport('Phone 390px', CHECK_WIDTHS.phone, 'No site HTML to check.')
    return Promise.resolve(buildCheckResult(desktop, phone, options.kind === 'app' ? 'app' : 'site'))
  }

  const token = `check-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`
  const host = document.createElement('div')
  host.setAttribute('aria-hidden', 'true')
  // Keep the frames clipped on screen (not far off-screen): browsers throttle
  // timers in off-screen frames, which stalls the async app-control probe.
  host.style.cssText =
    'position:fixed;left:0;top:0;width:1440px;height:900px;overflow:hidden;opacity:0;pointer-events:none;z-index:-2147483647;'
  const frames: Array<{ frame: HTMLIFrameElement; label: string; width: number }> = [
    { frame: document.createElement('iframe'), label: 'Desktop 1440px', width: CHECK_WIDTHS.desktop },
    { frame: document.createElement('iframe'), label: 'Phone 390px', width: CHECK_WIDTHS.phone },
  ]
  for (const item of frames) {
    item.frame.setAttribute('sandbox', 'allow-scripts')
    item.frame.setAttribute('tabindex', '-1')
    item.frame.setAttribute('title', `Site check ${item.label}`)
    item.frame.style.cssText = `position:absolute;left:0;top:0;width:${item.width}px;height:900px;border:0;`
    item.frame.srcdoc = injectCheckProbe(html, token, options.kind === 'app')
    host.appendChild(item.frame)
  }
  document.body.appendChild(host)

  return new Promise<SiteCheckResult>((resolve) => {
    const results = new Map<string, SiteCheckViewport>()
    let finished = false
    const cleanup = () => {
      window.removeEventListener('message', onMessage)
      window.clearTimeout(timer)
      host.remove()
    }
    const finish = () => {
      if (finished) return
      finished = true
      cleanup()
      const desktop =
        results.get('desktop') ??
        failedViewport('Desktop 1440px', CHECK_WIDTHS.desktop, 'The page did not finish loading.')
      const phone =
        results.get('phone') ??
        failedViewport('Phone 390px', CHECK_WIDTHS.phone, 'The page did not finish loading.')
      resolve(buildCheckResult(desktop, phone, options.kind === 'app' ? 'app' : 'site'))
    }
    const onMessage = (event: MessageEvent) => {
      if (event.source === frames[0].frame.contentWindow) {
        const parsed = parseCheckMessage(event.data, token, frames[0].label, frames[0].width)
        if (parsed) results.set('desktop', parsed)
      } else if (event.source === frames[1].frame.contentWindow) {
        const parsed = parseCheckMessage(event.data, token, frames[1].label, frames[1].width)
        if (parsed) results.set('phone', parsed)
      }
      if (results.has('desktop') && results.has('phone')) finish()
    }
    window.addEventListener('message', onMessage)
    const timer = window.setTimeout(finish, timeoutMs)
  })
}
