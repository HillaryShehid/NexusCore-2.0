// Sample completed site for the public /demo route. It is a real, complete
// static HTML document so the sandboxed preview and text editor show the same
// shape as a model-built site. Imported only by the lazy demo chunk.

export const DEMO_BUILT_SITE_HTML = `<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Willow &amp; Stone Coffee — Roasted in the neighborhood</title>
  <style>
    :root { --cream: #f4efe5; --ink: #1c241f; --pine: #1f3b31; --moss: #4e6b58; --clay: #b96b45; --line: rgba(28, 36, 31, 0.14); }
    * { box-sizing: border-box; }
    html { scroll-behavior: smooth; }
    body { margin: 0; background: var(--cream); color: var(--ink); font-family: "Avenir Next", "Segoe UI", sans-serif; line-height: 1.6; }
    h1, h2, h3 { margin: 0; font-family: Georgia, "Times New Roman", serif; font-weight: 500; letter-spacing: -0.02em; line-height: 1.05; }
    p { margin: 0; }
    a { color: inherit; }
    .wrap { width: min(1120px, calc(100% - 48px)); margin: 0 auto; }
    .top { position: sticky; top: 0; z-index: 5; background: rgba(244, 239, 229, 0.92); border-bottom: 1px solid var(--line); backdrop-filter: blur(12px); }
    .top-inner { display: flex; align-items: center; justify-content: space-between; gap: 20px; padding: 16px 0; }
    .brand { display: inline-flex; align-items: center; gap: 10px; font-family: Georgia, serif; font-size: 19px; text-decoration: none; }
    .brand-mark { width: 28px; height: 28px; display: grid; place-items: center; border-radius: 50%; background: var(--pine); color: var(--cream); font-size: 13px; }
    .nav { display: flex; align-items: center; gap: 22px; font-size: 13px; }
    .nav a { text-decoration: none; color: var(--moss); }
    .nav a:hover { color: var(--ink); }
    .hero { padding: 86px 0 74px; overflow: hidden; }
    .hero-grid { display: grid; grid-template-columns: minmax(0, 1.15fr) minmax(280px, 0.85fr); gap: 54px; align-items: center; }
    .eyebrow { margin-bottom: 20px; color: var(--clay); font-size: 11px; font-weight: 700; letter-spacing: 0.16em; text-transform: uppercase; }
    .hero h1 { max-width: 650px; font-size: clamp(44px, 6.4vw, 82px); }
    .hero-lede { max-width: 530px; margin-top: 24px; color: var(--moss); font-size: 17px; }
    .actions { display: flex; flex-wrap: wrap; gap: 12px; margin-top: 30px; }
    .button { display: inline-flex; align-items: center; justify-content: center; padding: 13px 22px; border-radius: 999px; text-decoration: none; font-size: 13px; font-weight: 600; }
    .button-dark { background: var(--pine); color: var(--cream); }
    .button-light { border: 1px solid var(--line); color: var(--ink); }
    .hero-art { position: relative; min-height: 390px; display: grid; place-items: center; }
    .halo { position: absolute; inset: 8%; border-radius: 50%; background: radial-gradient(circle at 38% 32%, #f9f4e9, #d9c7a7 48%, #7d8d75 100%); box-shadow: 0 32px 80px -34px rgba(31, 59, 49, 0.55); }
    .bag { position: relative; z-index: 1; width: 186px; padding: 34px 24px 28px; border-radius: 14px 14px 22px 22px; background: linear-gradient(145deg, #27483c, #162a22); color: var(--cream); box-shadow: 0 24px 44px -18px rgba(12, 25, 20, 0.65); transform: rotate(3deg); }
    .bag::before { position: absolute; top: 12px; left: 16px; right: 16px; height: 4px; border-radius: 999px; background: rgba(244, 239, 229, 0.22); content: ""; }
    .bag-kicker { margin-top: 28px; color: #c7d7c8; font-size: 9px; letter-spacing: 0.18em; text-transform: uppercase; }
    .bag-name { margin-top: 10px; font-family: Georgia, serif; font-size: 27px; line-height: 1; }
    .bag-note { margin-top: 28px; color: #c7d7c8; font-size: 11px; }
    .bag-stamp { display: inline-block; margin-top: 18px; padding: 5px 9px; border: 1px solid rgba(244, 239, 229, 0.25); border-radius: 999px; font-size: 9px; letter-spacing: 0.08em; text-transform: uppercase; }
    .stats { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); margin-top: 64px; border-top: 1px solid var(--line); border-bottom: 1px solid var(--line); }
    .stat { padding: 22px 20px; }
    .stat + .stat { border-left: 1px solid var(--line); }
    .stat strong { display: block; font-family: Georgia, serif; font-size: 25px; font-weight: 500; }
    .stat span { display: block; margin-top: 4px; color: var(--moss); font-size: 12px; }
    .section { padding: 78px 0; }
    .section-head { display: flex; align-items: end; justify-content: space-between; gap: 24px; margin-bottom: 34px; }
    .section-head h2 { font-size: clamp(34px, 4.4vw, 54px); }
    .section-head p { max-width: 400px; color: var(--moss); font-size: 14px; }
    .cards { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 18px; }
    .card { padding: 26px; border: 1px solid var(--line); border-radius: 20px; background: rgba(255, 255, 255, 0.38); }
    .card-tag { color: var(--clay); font-size: 10px; font-weight: 700; letter-spacing: 0.12em; text-transform: uppercase; }
    .card h3 { margin-top: 28px; font-size: 28px; }
    .card p { margin-top: 10px; color: var(--moss); font-size: 13px; }
    .card-foot { display: flex; justify-content: space-between; gap: 12px; margin-top: 26px; padding-top: 16px; border-top: 1px solid var(--line); font-size: 12px; }
    .dark { background: var(--pine); color: var(--cream); }
    .dark .eyebrow { color: #d7a37d; }
    .dark p, .dark .muted { color: #c3d2c5; }
    .split { display: grid; grid-template-columns: minmax(0, 1fr) minmax(290px, 0.8fr); gap: 50px; align-items: start; }
    .split h2 { font-size: clamp(34px, 4.4vw, 52px); }
    .split p { margin-top: 18px; max-width: 520px; font-size: 15px; }
    .check-list { display: grid; gap: 12px; margin: 26px 0 0; padding: 0; list-style: none; font-size: 13px; }
    .check-list li { display: flex; gap: 10px; align-items: baseline; }
    .check-list li::before { color: #d7a37d; content: "—"; }
    .price-box { padding: 28px; border: 1px solid rgba(244, 239, 229, 0.2); border-radius: 22px; background: rgba(255, 255, 255, 0.06); }
    .price-box h3 { font-size: 25px; }
    .price { margin-top: 20px; font-family: Georgia, serif; font-size: 48px; line-height: 1; }
    .price small { font-family: inherit; font-size: 13px; color: #c3d2c5; }
    .price-box p { margin-top: 12px; font-size: 12px; }
    .price-box .button { width: 100%; margin-top: 22px; background: var(--cream); color: var(--pine); }
    .visit-grid { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 40px; }
    .info-block { padding-top: 20px; border-top: 1px solid var(--line); }
    .info-block h3 { font-size: 21px; }
    .info-block p { margin-top: 10px; color: var(--moss); font-size: 13px; }
    .info-block a { color: var(--pine); }
    footer { padding: 30px 0; border-top: 1px solid var(--line); color: var(--moss); font-size: 12px; }
    .footer-inner { display: flex; justify-content: space-between; gap: 16px; flex-wrap: wrap; }
    @media (max-width: 820px) {
      .hero { padding: 52px 0 50px; }
      .hero-grid, .split, .visit-grid { grid-template-columns: 1fr; gap: 32px; }
      .hero-art { min-height: 310px; }
      .cards { grid-template-columns: 1fr; }
      .section { padding: 56px 0; }
      .section-head { display: block; }
      .section-head p { margin-top: 12px; }
      .nav { display: none; }
    }
    @media (max-width: 520px) {
      .wrap { width: min(100% - 32px, 1120px); }
      .stats { grid-template-columns: 1fr; }
      .stat + .stat { border-top: 1px solid var(--line); border-left: 0; }
      .hero h1 { font-size: 42px; }
    }
    @media (prefers-reduced-motion: reduce) {
      html { scroll-behavior: auto; }
    }
  </style>
</head>
<body>
  <header class="top">
    <div class="wrap top-inner">
      <a class="brand" href="#hero"><span class="brand-mark">W</span> Willow &amp; Stone</a>
      <nav class="nav" aria-label="Site sections">
        <a href="#coffee">This week</a>
        <a href="#wholesale">Wholesale</a>
        <a href="#visit">Visit</a>
      </nav>
    </div>
  </header>
  <main>
    <section class="hero" id="hero">
      <div class="wrap">
        <div class="hero-grid">
          <div>
            <p class="eyebrow">Roasted in the neighborhood</p>
            <h1>Coffee with a sense of place.</h1>
            <p class="hero-lede">Willow &amp; Stone is a small roastery on the east side. We roast six origins in small batches every Tuesday and pour them by the cup all week.</p>
            <div class="actions">
              <a class="button button-dark" href="#coffee">See this week's coffee</a>
              <a class="button button-light" href="#visit">Plan a visit</a>
            </div>
          </div>
          <div class="hero-art" aria-hidden="true">
            <div class="halo"></div>
            <div class="bag">
              <p class="bag-kicker">Single origin</p>
              <p class="bag-name">Harbor<br>Blend</p>
              <p class="bag-note">Cocoa, orange peel, brown sugar.</p>
              <span class="bag-stamp">12 oz · Roasted Tuesday</span>
            </div>
          </div>
        </div>
        <div class="stats" aria-label="Roastery facts">
          <div class="stat"><strong>6 origins</strong><span>On the shelf each month</span></div>
          <div class="stat"><strong>Every Tuesday</strong><span>Roasting day, open to visitors</span></div>
          <div class="stat"><strong>24 bags</strong><span>Wholesale minimum, shipped weekly</span></div>
        </div>
      </div>
    </section>

    <section class="section" id="coffee">
      <div class="wrap">
        <div class="section-head">
          <h2>This week at the bar</h2>
          <p>Three coffees on the shelf right now. Beans are packed within two days of roasting.</p>
        </div>
        <div class="cards">
          <article class="card">
            <p class="card-tag">Filter</p>
            <h3>Harbor Blend</h3>
            <p>A balanced everyday cup with cocoa, orange peel and a soft brown-sugar finish. Good black or with a splash of milk.</p>
            <div class="card-foot"><span>Whole bean or ground</span><strong>$17 / 12 oz</strong></div>
          </article>
          <article class="card">
            <p class="card-tag">Espresso</p>
            <h3>Stone Street</h3>
            <p>A darker roast built for milk. Cherry syrup, toasted almond and a thick, sweet finish that holds up in a cortado.</p>
            <div class="card-foot"><span>Whole bean</span><strong>$18 / 12 oz</strong></div>
          </article>
          <article class="card">
            <p class="card-tag">Rotating</p>
            <h3>La Esperanza</h3>
            <p>A bright washed lot from Huila, Colombia. White peach, jasmine and a clean tea-like body. Limited to 40 bags.</p>
            <div class="card-foot"><span>Whole bean</span><strong>$21 / 12 oz</strong></div>
          </article>
        </div>
      </div>
    </section>

    <section class="section dark" id="wholesale">
      <div class="wrap split">
        <div>
          <p class="eyebrow">Wholesale</p>
          <h2>Your bar, our roast.</h2>
          <p>We work with nine cafés, two bakeries and a handful of offices across the city. Every account gets a standing roast day, a named contact and a simple reorder sheet.</p>
          <ul class="check-list">
            <li>Roasted to order every Tuesday and delivered Thursday.</li>
            <li>Free loan of grinders and brew guides for new café partners.</li>
            <li>Bag labels printed with your café name at no extra cost.</li>
          </ul>
        </div>
        <aside class="price-box">
          <h3>Wholesale pricing</h3>
          <p class="price">$9 <small>/ 12 oz bag</small></p>
          <p>Minimum order of 24 bags. Mix any coffees on the shelf. Net 14 terms after the first month.</p>
          <a class="button" href="mailto:hello@willowandstone.example?subject=Wholesale%20coffee">Ask about an account</a>
        </aside>
      </div>
    </section>

    <section class="section" id="visit">
      <div class="wrap">
        <div class="section-head">
          <h2>Visit the roastery</h2>
          <p>The bar is open every day. Come for a cup, stay for the Tuesday roast.</p>
        </div>
        <div class="visit-grid">
          <div class="info-block">
            <h3>Hours and address</h3>
            <p>Monday to Friday, 7:30am to 4pm<br>Saturday and Sunday, 8am to 3pm</p>
            <p>142 Stone Street, East Harbor<br>Walk-ins welcome. Dogs welcome outside.</p>
          </div>
          <div class="info-block">
            <h3>Talk to us</h3>
            <p>Wholesale, events and private tastings: <a href="mailto:hello@willowandstone.example">hello@willowandstone.example</a></p>
            <p>For same-day bean availability, call the bar at (555) 014-0188 after 7:30am.</p>
          </div>
        </div>
      </div>
    </section>
  </main>
  <footer>
    <div class="wrap footer-inner">
      <span>Willow &amp; Stone Coffee · 142 Stone Street, East Harbor</span>
      <span>Roasted here, every Tuesday.</span>
    </div>
  </footer>
  <script>
    document.querySelectorAll('a[href^="#"]').forEach(function (link) {
      link.addEventListener('click', function (event) {
        var target = document.querySelector(link.getAttribute('href'));
        if (!target) return;
        event.preventDefault();
        target.scrollIntoView({ behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' });
      });
    });
  </script>
</body>
</html>`

function escapeHtml(value: string): string {
  return value
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
}

export function demoBuiltSiteTitle(prompt: string, preset?: string | null): string {
  const cleaned = prompt.replace(/\s+/g, ' ').trim()
  if (!cleaned) {
    const label = (preset ?? 'new site').replace(/\b\w/g, (letter) => letter.toUpperCase())
    return `${label} website`
  }
  const words = cleaned.split(' ').slice(0, 7).join(' ').replace(/[.,:;!?]+$/, '')
  const title = words.charAt(0).toUpperCase() + words.slice(1)
  return title.slice(0, 72)
}

/** A fresh demo page for the build box, with five real sections. */
export function demoBuiltSiteHtml(prompt: string, preset?: string | null): string {
  const brief = escapeHtml(prompt.replace(/\s+/g, ' ').trim().slice(0, 240))
  const presetLabel = escapeHtml((preset ?? 'new website').replace(/\b\w/g, (letter) => letter.toUpperCase()))
  const title = escapeHtml(demoBuiltSiteTitle(prompt, preset))
  const palette =
    preset === 'restaurant'
      ? { bg: '#f7f0e3', ink: '#241b15', accent: '#9a4f2d', soft: '#725744', card: '#fffaf1' }
      : preset === 'personal portfolio'
        ? { bg: '#eef4f2', ink: '#14211e', accent: '#2d7a6b', soft: '#48645d', card: '#ffffff' }
        : preset === 'agency'
          ? { bg: '#eef0f7', ink: '#1d2030', accent: '#4a4aa3', soft: '#555b75', card: '#ffffff' }
          : { bg: '#f3f5ef', ink: '#18231d', accent: '#2f6f4f', soft: '#52655a', card: '#ffffff' }
  return `<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>${title}</title>
  <style>
    :root { --bg: ${palette.bg}; --ink: ${palette.ink}; --accent: ${palette.accent}; --soft: ${palette.soft}; --card: ${palette.card}; --line: rgba(20, 30, 25, 0.14); }
    * { box-sizing: border-box; }
    body { margin: 0; background: var(--bg); color: var(--ink); font-family: "Segoe UI", Arial, sans-serif; line-height: 1.6; }
    h1, h2, h3 { margin: 0; font-family: Georgia, "Times New Roman", serif; font-weight: 500; line-height: 1.05; letter-spacing: -0.02em; }
    p { margin: 0; }
    a { color: inherit; }
    .wrap { width: min(1080px, calc(100% - 44px)); margin: 0 auto; }
    header { display: flex; align-items: center; justify-content: space-between; gap: 18px; padding: 20px 0; border-bottom: 1px solid var(--line); }
    .brand { font-family: Georgia, serif; font-size: 19px; text-decoration: none; }
    nav { display: flex; gap: 20px; font-size: 13px; }
    nav a { color: var(--soft); text-decoration: none; }
    section { padding: 76px 0; }
    .hero { padding: 88px 0 72px; }
    .eyebrow { margin-bottom: 18px; color: var(--accent); font-size: 11px; font-weight: 700; letter-spacing: 0.15em; text-transform: uppercase; }
    .hero h1 { max-width: 760px; font-size: clamp(42px, 6vw, 72px); }
    .hero p { max-width: 560px; margin-top: 22px; color: var(--soft); font-size: 16px; }
    .hero-meta { display: flex; flex-wrap: wrap; gap: 10px; margin-top: 28px; }
    .chip { padding: 8px 13px; border: 1px solid var(--line); border-radius: 999px; font-size: 12px; }
    .button { display: inline-flex; margin-top: 28px; padding: 12px 20px; border-radius: 999px; background: var(--accent); color: #fff; font-size: 13px; font-weight: 600; text-decoration: none; }
    .grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 16px; margin-top: 30px; }
    .card { padding: 24px; border: 1px solid var(--line); border-radius: 18px; background: var(--card); }
    .card h3 { margin-top: 18px; font-size: 25px; }
    .card p { margin-top: 9px; color: var(--soft); font-size: 13px; }
    .split { display: grid; grid-template-columns: minmax(0, 1fr) minmax(260px, 0.75fr); gap: 40px; align-items: start; }
    .split h2 { font-size: clamp(32px, 4vw, 48px); }
    .split p { margin-top: 14px; color: var(--soft); font-size: 14px; }
    .panel { padding: 26px; border-radius: 20px; background: var(--ink); color: var(--bg); }
    .panel h3 { font-size: 24px; }
    .panel p { color: rgba(255, 255, 255, 0.72); }
    .panel .button { background: var(--bg); color: var(--ink); }
    footer { padding: 26px 0; border-top: 1px solid var(--line); color: var(--soft); font-size: 12px; }
    @media (max-width: 780px) {
      nav { display: none; }
      section { padding: 52px 0; }
      .hero { padding: 58px 0 52px; }
      .grid, .split { grid-template-columns: 1fr; gap: 22px; }
      .hero h1 { font-size: 42px; }
    }
  </style>
</head>
<body>
  <header class="wrap">
    <a class="brand" href="#top">${title}</a>
    <nav aria-label="Site sections"><a href="#offer">Offer</a><a href="#plans">Plans</a><a href="#contact">Contact</a></nav>
  </header>
  <main>
    <section class="hero" id="top">
      <div class="wrap">
        <p class="eyebrow">${presetLabel}</p>
        <h1>${brief}</h1>
        <p>A complete, responsive page shaped around your brief. Clear structure, useful copy and a calm look that works on any screen.</p>
        <div class="hero-meta"><span class="chip">Built from your prompt</span><span class="chip">Ready to edit</span><span class="chip">Publish when you are</span></div>
        <a class="button" href="#contact">Start a conversation</a>
      </div>
    </section>
    <section id="offer">
      <div class="wrap">
        <p class="eyebrow">What you get</p>
        <h2>Built around what matters</h2>
        <div class="grid">
          <article class="card"><h3>Clear story</h3><p>Every section explains one part of the offer, in plain words a visitor can scan in seconds.</p></article>
          <article class="card"><h3>Useful detail</h3><p>Concrete features, practical answers and next steps instead of filler copy and empty claims.</p></article>
          <article class="card"><h3>Real contact</h3><p>A direct way to get in touch, with no dead forms and no tracking scripts watching visitors.</p></article>
        </div>
      </div>
    </section>
    <section id="plans">
      <div class="wrap split">
        <div>
          <p class="eyebrow">Plans</p>
          <h2>Simple options, easy to compare.</h2>
          <p>Choose the scope that fits today. The page stays editable after it is built, so the wording and details can grow with you.</p>
        </div>
        <aside class="panel">
          <h3>Start with a clear next step</h3>
          <p>Tell visitors what happens after they reach out, and how quickly they can expect a reply.</p>
          <a class="button" href="#contact">Get in touch</a>
        </aside>
      </div>
    </section>
    <section id="contact">
      <div class="wrap split">
        <div>
          <p class="eyebrow">Contact</p>
          <h2>Let's talk about your project.</h2>
          <p>Edit this text in the text panel, then save and publish when the page sounds right.</p>
        </div>
        <div class="card">
          <h3>Response time</h3>
          <p>Replies usually go out within one working day. Include a few details about what you need so the first answer can be useful.</p>
        </div>
      </div>
    </section>
  </main>
  <footer><div class="wrap">${title}</div></footer>
</body>
</html>`
}
