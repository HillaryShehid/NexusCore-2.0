"""Shared guide-compliant test fixture for Builder tests.

The live 3D guide is now required on every site build and publish. Older tests
in this repo use small static or legal-check fixtures; ``decorate_with_guide``
adds the guide layers (fixed canvas, required story sections, procedural 3D
scene code, studio, materials, cues, interactions, post chain, type/spacing and
rounded CSS) while preserving the original content those tests assert.
"""

from __future__ import annotations

import re

GUIDE_FONT_LINK = (
    '<link rel="preconnect" href="https://fonts.googleapis.com">'
    '<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>'
    '<link href="https://fonts.googleapis.com/css2?family=Schibsted+Grotesk:wght@600&display=swap" rel="stylesheet">'
)

GUIDE_LAYER_CSS = """
*{box-sizing:border-box}
html,body{overflow-x:clip;line-height:1.6}
body{margin:0;font-family:'DM Sans',Arial,sans-serif;line-height:1.6}
h1{font-size:clamp(3rem,8vw,7rem);line-height:1.05;margin:0 0 12px}
h2{font-size:clamp(2.2rem,5vw,4.2rem);line-height:1.08;margin:0 0 12px}
p{line-height:1.6}
#guide-canvas{position:fixed;inset:0;width:100%;height:100%;z-index:0;pointer-events:none;border-radius:24px}
.guide-story{position:relative;z-index:10}
.guide-section{position:relative;min-height:70vh;padding:clamp(64px,10vw,140px) 6vw;display:grid;align-items:center}
.guide-card{padding:32px 28px;border-radius:28px;background:#fbf6ec;color:#1b1612}
.guide-pill{display:inline-flex;padding:8px 16px;border-radius:999px;background:#e7dccb;color:#1b1612}
.guide-btn{padding:12px 20px;border-radius:16px;background:#1c1612;color:#fbf6ec}
.guide-media{border-radius:24px;overflow:hidden}
.guide-grid{display:grid;grid-template-columns:1fr 1fr;gap:32px}
.guide-callout{padding:32px 28px;border-radius:20px;background:rgba(251,246,236,.9);color:#1b1612}
@media (prefers-reduced-motion:reduce){*,*::before,*::after{animation:none!important;transition:none!important;scroll-behavior:auto!important}}
:focus-visible{outline:3px solid #1f5f8b;outline-offset:3px}
@media (max-width:760px){.guide-grid{grid-template-columns:1fr}}
"""

GUIDE_LAYER_SECTIONS = """
<div class="guide-story">
<section class="guide-section" id="close-up"><h2>Close-up</h2><p>Step closer to the brushed edge and the polished face.</p></section>
<section class="guide-section" id="apart"><h2>Apart</h2><p>Every part lifts in order, then waits to come back together.</p></section>
<section class="guide-section" id="around"><h2>Around</h2><p>Move around the form and read its two-column callouts.</p></section>
<section class="guide-section" id="rebuild"><h2>Rebuild</h2><p>Top parts return last and settle into place.</p></section>
<section class="guide-section" id="outro"><h2>Outro</h2><p>One object, built from code and ready to explore.</p></section>
</div>
"""

GUIDE_LAYER_SCRIPT = """
<script type="module">
import * as THREE from 'https://cdn.jsdelivr.net/npm/three@0.160.0/build/three.module.js';
const canvas = document.getElementById('guide-canvas');
const renderer = new THREE.WebGLRenderer({ canvas, antialias: true });
renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.75));
renderer.toneMapping = THREE.ACESFilmicToneMapping;
renderer.compileAsync(new THREE.Scene(), new THREE.PerspectiveCamera());
const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(35, innerWidth / innerHeight, 0.1, 200);
const pmrem = new THREE.PMREMGenerator(renderer);
const studio = new THREE.Scene();
const softbox = new THREE.RectAreaLight('#fff4e6', 4, 22, 14);
studio.add(softbox);
scene.environment = pmrem.fromScene(studio).texture;
const outline = new THREE.Shape();
outline.absarc(0, 0, 3);
const geometry = new THREE.ExtrudeGeometry(outline, { depth: 2, bevelEnabled: true, bevelSize: 0.05, bevelThickness: 0.05 });
const satin = new THREE.MeshPhysicalMaterial({ color: '#a6a29c', metalness: 1, roughness: 0.3, anisotropy: 0.8 });
const polished = new THREE.MeshPhysicalMaterial({ color: '#d8d4cc', metalness: 1, roughness: 0.08, clearcoat: 1 });
const mesh = new THREE.Mesh(geometry, [satin, polished]);
mesh.material = [satin, polished];
scene.add(mesh);
const part = { mesh, base: new THREE.Vector3(), lift: new THREE.Vector3(0, 2, 0), order: 1 };
const parts = [part];
const cues = [
  { id: 'hero', at: 0, shot: { frame: 52, polar: 14 } },
  { id: 'close', at: 0.4, shot: { frame: 12, timeScale: 1 / 12 } },
  { id: 'apart', at: 0.92, shot: { frame: 80, polar: 60, explode: 1 } },
  { id: 'rebuild', at: 1, shot: { frame: 52, polar: 14, explode: 0 } },
];
let progress = 0;
window.addEventListener('scroll', () => {
  const max = document.documentElement.scrollHeight - innerHeight;
  progress = max > 0 ? window.scrollY / max : 0;
});
window.addEventListener('pointermove', (event) => {
  const x = event.clientX / innerWidth - 0.5;
  const y = event.clientY / innerHeight - 0.5;
  scene.environmentRotation.set(y * 0.45, -x * 0.8, 0);
});
function explodeAt(e) {
  for (const p of parts) {
    const delay = (1 - p.order) * 0.42;
    const t = Math.max(0, Math.min(1, (e - delay) / 0.58));
    p.mesh.position.copy(p.base).addScaledVector(p.lift, t);
  }
}
const label = document.createElement('div');
label.className = 'guide-callout';
const point = new THREE.Vector3(0, 1, 0);
function drawLeader() { point.project(camera); label.style.left = ((point.x * 0.5 + 0.5) * innerWidth) + 'px'; }
const blueprintButton = document.getElementById('blueprint');
function toggleBlueprint() { mesh.material = mesh.material === satin ? polished : satin; }
const holdButton = document.getElementById('hold');
let ring = 0;
holdButton.addEventListener('pointerdown', () => { ring = 0.01; audio.tick(); });
holdButton.addEventListener('pointerup', () => { ring = 1; explodeAt(1); });
function makeAudio() { return new (window.AudioContext || window.webkitAudioContext)(); }
const audio = { context: makeAudio(), tick() { const o = this.context.createOscillator(); o.connect(this.context.destination); o.start(); o.stop(this.context.currentTime + 0.02); } };
const composer = { bloom: true, grain: true, render() {} };
const EffectComposer = function () {};
const UnrealBloomPass = function () {};
let last = performance.now();
let fps = 60;
function frame(now) {
  const dt = Math.min(0.05, (now - last) / 1000);
  last = now;
  fps = fps * 0.9 + (1 / Math.max(dt, 0.001)) * 0.1;
  if (fps < 40) renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.25));
  camera.position.set(0, 0, 8);
  camera.lookAt(0, 0, 0);
  explodeAt(Math.sin(progress * Math.PI));
  drawLeader();
  requestAnimationFrame(frame);
}
requestAnimationFrame(frame);
</script>
"""


def _has_google_font(html: str) -> bool:
    return "fonts.googleapis.com" in html


def decorate_with_guide(html: str) -> str:
    """Add the guide layer to an existing HTML fixture for legacy tests."""
    document = html or ""
    head_extra = ""
    if not _has_google_font(document):
        head_extra += GUIDE_FONT_LINK
    if "og:image" not in document:
        head_extra += (
            '<meta property="og:image" '
            'content="https://example.com/share.png">'
        )
    head_extra += f"<style>{GUIDE_LAYER_CSS}</style>"
    if "</head>" in document.lower():
        index = document.lower().find("</head>")
        document = document[:index] + head_extra + "\n" + document[index:]
    else:
        document = head_extra + document

    body_extra = '\n<div id="guide-canvas-wrap"><canvas id="guide-canvas" aria-hidden="true"></canvas></div>\n'
    missing_sections = []
    for section_id, heading in (
        ("hero", "Hero"),
        ("close-up", "Close-up"),
        ("apart", "Apart"),
        ("around", "Around"),
        ("rebuild", "Rebuild"),
        ("outro", "Outro"),
    ):
        if not re.search(
            rf"id\s*=\s*[\"']{re.escape(section_id)}[\"']", document, re.IGNORECASE
        ):
            missing_sections.append(
                f'<section class="guide-section" id="{section_id}"><h2>{heading}</h2>'
                f"<p>{heading} of the object, built from code.</p></section>"
            )
    # Keep the existing hero section when the fixture already has one.
    if not re.search(r"id\s*=\s*[\"']hero[\"']", document, re.IGNORECASE):
        pass
    lines = [
        line
        for line in GUIDE_LAYER_SECTIONS.splitlines()
        if not any(
            f'id="{name}"' in line
            for name in ("close-up", "apart", "around", "rebuild", "outro")
        )
    ]
    body_extra += "\n<div class=\"guide-story\">\n" + "\n".join(missing_sections) + "\n</div>\n"
    body_extra += '<button id="blueprint" type="button">Blueprint</button>\n'
    body_extra += '<button id="hold" type="button">Hold</button>\n'
    body_extra += GUIDE_LAYER_SCRIPT
    if "</body>" in document.lower():
        index = document.lower().find("</body>")
        document = document[:index] + body_extra + "\n" + document[index:]
    else:
        document += body_extra
    return document


HARBOR_BASE_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Harbor Coffee Roasters</title>
  <style>
    body { margin: 0; background: #f4efe6; color: #1b1612; font-family: 'DM Sans', Arial, sans-serif; }
    .hero { padding: 96px 6vw; min-height: 70vh; }
    header, section, footer { padding: 48px 6vw; }
    .hero { background: linear-gradient(135deg, #1f2b24, #6b4f3a); color: #fff8ee; }
  </style>
</head>
<body>
  <header class="site-head"><a href="#menu">Menu</a><a href="#contact">Visit</a></header>
  <main>
    <section class="hero" id="hero">
      <h1>Slow-roasted coffee from the harbor</h1>
      <p>Small batches, roasted every Tuesday and delivered across the city.</p>
    </section>
    <section id="menu">
      <h2>This week's menu</h2>
      <p>House filter, oat cortado, and a rotating single origin by the cup.</p>
    </section>
    <section id="contact">
      <h2>Visit the roastery</h2>
      <p>Open daily from 8am at 14 Harbor Lane. Bring a friend.</p>
    </section>
  </main>
  <footer><p>Harbor Coffee Roasters</p></footer>
</body>
</html>
"""

GUIDE_SITE_HTML = decorate_with_guide(HARBOR_BASE_HTML)

__all__ = [
    "GUIDE_LAYER_CSS",
    "GUIDE_LAYER_SCRIPT",
    "GUIDE_LAYER_SECTIONS",
    "GUIDE_SITE_HTML",
    "HARBOR_BASE_HTML",
    "decorate_with_guide",
]
