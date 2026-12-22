import { useEffect, useRef, useState } from 'react'
import * as THREE from 'three-holo'
import CoreOrb from './CoreOrb'
import { createPointerReaction } from './holoPointer'
import type { OrbState } from '../lib/orbState'

type CoreStatus = 'pending' | 'live' | 'fallback'

type Quality = 'high' | 'balanced' | 'low'

const MAX_PIXEL_RATIO = 2

// Detail is traded for frame time per tier. Pixels are the most expensive thing
// to shade, so the pixel ratio drops along with the geometry.
const qualityProfiles: Record<
  Quality,
  {
    dpr: number
    rings: number
    filaments: number
    sparks: number
    hero: number
    particles: boolean
    ticks: boolean
    fps: number
  }
> = {
      high: { dpr: 1.5, rings: 24, filaments: 34, sparks: 120, hero: 5, particles: true, ticks: true, fps: 60 },
  balanced: { dpr: 1.15, rings: 16, filaments: 18, sparks: 80, hero: 3, particles: true, ticks: true, fps: 50 },
  low: { dpr: 0.85, rings: 7, filaments: 8, sparks: 45, hero: 1, particles: false, ticks: false, fps: 40 },
}

// Motion and colour per shared orb state. Idle drifts slowly, thinking moves a
// little faster, working leans violet and error uses a soft amber warning.
export const ORB_MOTION_PROFILES: Record<
  OrbState,
  {
    speed: number
    pulse: number
    glow: number
    halo: number
    core: number
    edge: number
    nucleus: number
  }
> = {
  idle: { speed: 0.65, pulse: 0.95, glow: 0x5fd0ff, halo: 0x2f8fff, core: 0xe4f9ff, edge: 0x2f9dff, nucleus: 0xf2fdff },
  thinking: { speed: 1.75, pulse: 1.35, glow: 0x6fe8e0, halo: 0x4fc9ff, core: 0xf0fffc, edge: 0x3fd0c0, nucleus: 0xffffff },
  working: { speed: 1.15, pulse: 1.1, glow: 0x7f9dff, halo: 0x8b7cf6, core: 0xe8f1ff, edge: 0x6f8df4, nucleus: 0xf6f4ff },
  error: { speed: 0.35, pulse: 0.8, glow: 0xf0c27a, halo: 0xc9a35c, core: 0xfff1d6, edge: 0xcaa35a, nucleus: 0xfff4dd },
}

/**
 * `?core=high|balanced|low` starts the scene at that tier, so a review can see
 * the detailed orb on a software renderer. It still steps down if frames drop.
 */
function forcedQuality(): Quality | null {
  if (typeof window === 'undefined') {
    return null
  }
  const value = new URLSearchParams(window.location.search).get('core')
  return value === 'high' || value === 'balanced' || value === 'low' ? value : null
}

/**
 * Start from what the device reports, then let real frame timing correct the
 * guess. Software rasterisers (SwiftShader, llvmpipe, Basic Render) never keep
 * up with the full scene, so they begin at the cheapest tier.
 */
function detectQuality(gl: WebGLRenderingContext | WebGL2RenderingContext): Quality {
  let rendererName = ''
  try {
    const debugInfo = gl.getExtension('WEBGL_debug_renderer_info')
    if (debugInfo) {
      rendererName = String(gl.getParameter(debugInfo.UNMASKED_RENDERER_WEBGL))
    }
  } catch {
    rendererName = ''
  }

  if (/swiftshader|llvmpipe|softpipe|software|basic render/i.test(rendererName)) {
    return 'low'
  }

  const cores = navigator.hardwareConcurrency ?? 4
  const memory = (navigator as Navigator & { deviceMemory?: number }).deviceMemory ?? 8
  if (cores <= 4 || memory <= 4) {
    return 'balanced'
  }

  return 'high'
}

const coreVertexShader = /* glsl */ `
  uniform float uTime;
  uniform float uPulse;
  varying float vNoise;
  varying vec3 vNormal;
  varying vec3 vView;

  float hash(vec3 p) {
    return fract(sin(dot(p, vec3(127.1, 311.7, 74.7))) * 43758.5453123);
  }

  float noise(vec3 p) {
    vec3 cell = floor(p);
    vec3 local = fract(p);
    local = local * local * (3.0 - 2.0 * local);

    float n000 = hash(cell + vec3(0.0, 0.0, 0.0));
    float n100 = hash(cell + vec3(1.0, 0.0, 0.0));
    float n010 = hash(cell + vec3(0.0, 1.0, 0.0));
    float n110 = hash(cell + vec3(1.0, 1.0, 0.0));
    float n001 = hash(cell + vec3(0.0, 0.0, 1.0));
    float n101 = hash(cell + vec3(1.0, 0.0, 1.0));
    float n011 = hash(cell + vec3(0.0, 1.0, 1.0));
    float n111 = hash(cell + vec3(1.0, 1.0, 1.0));

    return mix(
      mix(mix(n000, n100, local.x), mix(n010, n110, local.x), local.y),
      mix(mix(n001, n101, local.x), mix(n011, n111, local.x), local.y),
      local.z
    );
  }

  void main() {
    float swell = noise(normal * 2.1 + vec3(0.0, uTime * 0.22, uTime * 0.16));
    float grain = noise(normal * 5.4 - vec3(uTime * 0.18));
    float breathing = sin(uTime * 1.25 + normal.y * 4.0) * 0.01;
    float displacement = (swell - 0.5) * 0.17 + (grain - 0.5) * 0.05 + breathing * uPulse;

    vNoise = swell;
    vNormal = normalize(normalMatrix * normal);
    vec4 viewPosition = modelViewMatrix * vec4(position + normal * displacement, 1.0);
    vView = normalize(-viewPosition.xyz);
    gl_Position = projectionMatrix * viewPosition;
  }
`

const coreFragmentShader = /* glsl */ `
  uniform float uTime;
  uniform float uPulse;
  uniform vec3 uColorCore;
  uniform vec3 uColorEdge;
  varying float vNoise;
  varying vec3 vNormal;
  varying vec3 vView;

  void main() {
    float fresnel = pow(1.0 - clamp(dot(normalize(vNormal), normalize(vView)), 0.0, 1.0), 2.1);
    float scan = smoothstep(0.34, 0.5, abs(sin(vNoise * 9.0 - uTime * 1.1)));
    vec3 color = mix(uColorEdge, uColorCore, clamp(vNoise + fresnel * 0.5, 0.0, 1.0));
    float alpha = 0.016 + fresnel * 0.24 + scan * 0.035 + uPulse * 0.02;

    gl_FragColor = vec4(color * (0.24 + fresnel * 0.85 + scan * 0.12), alpha);
  }
`

function createGlowTexture(): THREE.CanvasTexture {
  const size = 256
  const canvas = document.createElement('canvas')
  canvas.width = size
  canvas.height = size
  const context = canvas.getContext('2d')

  if (context) {
    const gradient = context.createRadialGradient(size / 2, size / 2, 0, size / 2, size / 2, size / 2)
    gradient.addColorStop(0, 'rgba(198, 240, 255, 0.62)')
    gradient.addColorStop(0.22, 'rgba(88, 184, 255, 0.28)')
    gradient.addColorStop(0.55, 'rgba(44, 118, 224, 0.08)')
    gradient.addColorStop(1, 'rgba(0, 0, 0, 0)')
    context.fillStyle = gradient
    context.fillRect(0, 0, size, size)
  }

  const texture = new THREE.CanvasTexture(canvas)
  texture.colorSpace = THREE.SRGBColorSpace
  return texture
}

/**
 * Wispy plasma filaments that crawl over the sphere, like the strands in the
 * reference hologram. Each one is a short random walk on the surface.
 */
function createFilaments(count: number): {
  object: THREE.LineSegments
  counts: number[]
  vertexCounts: number[]
} {
  const palette = [0x8fe6ff, 0x4fc9ff, 0xd6f6ff]
  const positions: number[] = []
  const colors: number[] = []
  const counts: number[] = []
  const vertexCounts: number[] = []
  const color = new THREE.Color()

  for (let index = 0; index < count; index += 1) {
    const points: THREE.Vector3[] = []
    const direction = new THREE.Vector3().randomDirection()
    const radius = 1.42 + Math.random() * 0.55
    const steps = 9 + Math.floor(Math.random() * 12)

    for (let step = 0; step < steps; step += 1) {
      direction
        .add(new THREE.Vector3().randomDirection().multiplyScalar(0.42))
        .normalize()
      points.push(direction.clone().multiplyScalar(radius * (0.94 + Math.random() * 0.12)))
    }

    // One shared buffer with per-vertex colour: thirty-odd strands cost a
    // single draw call, which leaves room for sparks on slower machines.
    color.setHex(palette[index % palette.length]).multiplyScalar(0.7 + Math.random() * 0.6)
    for (let step = 0; step < points.length - 1; step += 1) {
      const current = points[step]
      const next = points[step + 1]
      positions.push(current.x, current.y, current.z, next.x, next.y, next.z)
      colors.push(color.r, color.g, color.b, color.r, color.g, color.b)
    }
    counts.push(Math.max(points.length - 1, 0))
    vertexCounts.push(positions.length / 3)
  }

  const geometry = new THREE.BufferGeometry()
  geometry.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3))
  geometry.setAttribute('color', new THREE.Float32BufferAttribute(colors, 3))
  const material = new THREE.LineBasicMaterial({
    vertexColors: true,
    transparent: true,
    opacity: 0.32,
    blending: THREE.AdditiveBlending,
    depthWrite: false,
  })

  return { object: new THREE.LineSegments(geometry, material), counts, vertexCounts }
}

/**
 * A few thicker strands built as tubes, so the plasma reads at card size
 * instead of collapsing into one-pixel lines.
 */
function createHeroFilaments(count: number): THREE.Group {
  const group = new THREE.Group()
  const palette = [0xa9ecff, 0x4fc9ff, 0xdff6ff]

  for (let index = 0; index < count; index += 1) {
    const direction = new THREE.Vector3().randomDirection()
    const radius = 1.5 + Math.random() * 0.42
    const points: THREE.Vector3[] = []
    const steps = 14 + Math.floor(Math.random() * 10)

    for (let step = 0; step < steps; step += 1) {
      direction
        .add(new THREE.Vector3().randomDirection().multiplyScalar(0.32))
        .normalize()
      points.push(direction.clone().multiplyScalar(radius * (0.95 + Math.random() * 0.1)))
    }

    const curve = new THREE.CatmullRomCurve3(points)
    // Thick enough to read at card size; thinner tubes were sub-pixel.
    const geometry = new THREE.TubeGeometry(curve, 36, 0.026 + Math.random() * 0.012, 5, false)
    const material = new THREE.MeshBasicMaterial({
      color: palette[index % palette.length],
      transparent: true,
      opacity: 0.32 + Math.random() * 0.28,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
    })
    group.add(new THREE.Mesh(geometry, material))
  }

  return group
}

function createArcRing(
  radius: number,
  tube: number,
  arcCount: number,
  arcSpan: number,
  color: number,
  opacity: number,
): THREE.Group {
  const group = new THREE.Group()
  const step = (Math.PI * 2) / arcCount

  for (let index = 0; index < arcCount; index += 1) {
    const geometry = new THREE.TorusGeometry(radius, tube, 6, 44, arcSpan)
    const material = new THREE.MeshBasicMaterial({
      color,
      transparent: true,
      opacity,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
    })
    const arc = new THREE.Mesh(geometry, material)
    arc.rotation.z = index * step
    group.add(arc)
  }

  return group
}

function HoloCore({
  className = '',
  still = false,
  state = 'idle',
}: {
  className?: string
  still?: boolean
  state?: OrbState
}) {
  const mountRef = useRef<HTMLDivElement | null>(null)
  const stateRef = useRef<OrbState>(state)
  stateRef.current = state
  const [status, setStatus] = useState<CoreStatus>('pending')

  useEffect(() => {
    const mount = mountRef.current
    if (!mount) return

    // jsdom and blocked GPUs have no WebGL context; fall back to the CSS orb.
    if (
      typeof WebGLRenderingContext === 'undefined' &&
      typeof WebGL2RenderingContext === 'undefined'
    ) {
      setStatus('fallback')
      return
    }

    let renderer: THREE.WebGLRenderer
    try {
      renderer = new THREE.WebGLRenderer({
        antialias: true,
        alpha: true,
        powerPreference: 'high-performance',
      })
    } catch {
      setStatus('fallback')
      return
    }

    const forced = forcedQuality()
    let quality: Quality = forced ?? (still ? 'balanced' : detectQuality(renderer.getContext()))

    const scene = new THREE.Scene()
    const camera = new THREE.PerspectiveCamera(42, 1, 0.1, 100)
    camera.position.set(0, 0.55, 8.4)
    camera.lookAt(0, -0.05, 0)

    renderer.setPixelRatio(
      Math.min(window.devicePixelRatio || 1, MAX_PIXEL_RATIO, qualityProfiles[quality].dpr),
    )
    renderer.setClearColor(0x000000, 0)
    renderer.toneMapping = THREE.ACESFilmicToneMapping
    renderer.toneMappingExposure = 0.95
    renderer.domElement.style.display = 'block'
    renderer.domElement.style.width = '100%'
    renderer.domElement.style.height = '100%'
    mount.appendChild(renderer.domElement)

    const world = new THREE.Group()
    scene.add(world)

    const glowTexture = createGlowTexture()
    const glowMaterial = new THREE.SpriteMaterial({
      map: glowTexture,
      color: 0x5fd0ff,
      transparent: true,
      opacity: 0.72,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
    })
    const glow = new THREE.Sprite(glowMaterial)
    glow.scale.setScalar(4.2)
    world.add(glow)

    // A second, wider halo gives the blue bloom of the reference without a
    // post-processing pass.
    const haloMaterial = glowMaterial.clone()
    haloMaterial.color = new THREE.Color(0x2f8fff)
    haloMaterial.opacity = 0.3
    const halo = new THREE.Sprite(haloMaterial)
    halo.scale.setScalar(6.4)
    world.add(halo)

    const coreGroup = new THREE.Group()
    world.add(coreGroup)

    const coreMaterial = new THREE.ShaderMaterial({
      uniforms: {
        uTime: { value: 0 },
        uPulse: { value: 0.5 },
        uColorCore: { value: new THREE.Color(0xe4f9ff) },
        uColorEdge: { value: new THREE.Color(0x2f9dff) },
      },
      vertexShader: coreVertexShader,
      fragmentShader: coreFragmentShader,
      transparent: true,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
      side: THREE.FrontSide,
    })
    const coreGeometry = new THREE.IcosahedronGeometry(1.45, 3)
    const core = new THREE.Mesh(coreGeometry, coreMaterial)
    coreGroup.add(core)

    const nucleusMaterial = new THREE.MeshBasicMaterial({
      color: 0xf2fdff,
      transparent: true,
      opacity: 0.9,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
    })
    const nucleus = new THREE.Mesh(new THREE.IcosahedronGeometry(0.46, 3), nucleusMaterial)
    coreGroup.add(nucleus)

    const latticeGeometry = new THREE.EdgesGeometry(new THREE.IcosahedronGeometry(1.74, 1))
    const latticeMaterial = new THREE.LineBasicMaterial({
      color: 0x63d8ff,
      transparent: true,
      opacity: 0.5,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
    })
    const lattice = new THREE.LineSegments(latticeGeometry, latticeMaterial)
    coreGroup.add(lattice)

    const shellGeometry = new THREE.EdgesGeometry(new THREE.IcosahedronGeometry(1.98, 0))
    const shellMaterial = new THREE.LineBasicMaterial({
      color: 0x66c9f2,
      transparent: true,
      opacity: 0.07,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
    })
    const shell = new THREE.LineSegments(shellGeometry, shellMaterial)
    shell.rotation.set(0.5, 0.8, 0.2)
    coreGroup.add(shell)

    // A dense filament shell: the fine, hand-drawn-looking mesh of the
    // reference hologram rather than four flat edges per face.
    const filamentGeometry = new THREE.EdgesGeometry(new THREE.IcosahedronGeometry(1.62, 2))
    const filamentMaterial = new THREE.LineBasicMaterial({
      color: 0x8fe6ff,
      transparent: true,
      opacity: 0.26,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
    })
    const filament = new THREE.LineSegments(filamentGeometry, filamentMaterial)
    coreGroup.add(filament)

    // Two more wire shells at different radii turn the sphere into a layered
    // hologram instead of a single cage.
    const innerFilament = new THREE.LineSegments(
      new THREE.EdgesGeometry(new THREE.IcosahedronGeometry(1.28, 2)),
      new THREE.LineBasicMaterial({
        color: 0xa9ecff,
        transparent: true,
        opacity: 0.12,
        blending: THREE.AdditiveBlending,
        depthWrite: false,
      }),
    )
    coreGroup.add(innerFilament)

    const outerShell = new THREE.LineSegments(
      new THREE.EdgesGeometry(new THREE.IcosahedronGeometry(2.12, 1)),
      new THREE.LineBasicMaterial({
        color: 0x3fb6ff,
        transparent: true,
        opacity: 0.12,
        blending: THREE.AdditiveBlending,
        depthWrite: false,
      }),
    )
    coreGroup.add(outerShell)

    // Many orbital rings, in the spirit of the original neural orb. Each one
    // sits on its own tilted plane, so the silhouette reads as a sphere of
    // orbits rather than a single hoop.
    const orbRings: { group: THREE.Group; speed: number }[] = []
    const accentArcs = new Set<THREE.Group>()
    for (let index = 0; index < 22; index += 1) {
      const radius = 1.72 + (index % 5) * 0.21
      const arcCount = 1 + (index % 4)
      const arcSpan = Math.PI * (0.24 + (index % 6) * 0.11)
      const color = index % 2 === 0 ? 0x4fc9ff : 0x8fe4ff
      const ring = createArcRing(
        radius,
        0.0019 + (index % 3) * 0.0009,
        arcCount,
        arcSpan,
        color,
        0.18 + (index % 3) * 0.08,
      )
      ring.rotation.set((index * 0.41) % Math.PI, (index * 0.67) % Math.PI, (index * 0.29) % Math.PI)
      world.add(ring)
      orbRings.push({
        group: ring,
        speed: (index % 2 === 0 ? 1 : -1) * (0.12 + (index % 5) * 0.07),
      })
    }

    // Wispy blue filaments over the shell, the strongest cue in the reference.
    const filaments = createFilaments(qualityProfiles.high.filaments)
    const filamentVertexCounts = filaments.vertexCounts
    world.add(filaments.object)

    const heroFilaments = createHeroFilaments(qualityProfiles.high.hero)
    heroFilaments.rotation.set(0.4, 0.2, -0.3)
    world.add(heroFilaments)

    // Two brighter arcs give the orb its gyroscopic silhouette.
    for (const [radius, span] of [
      [2.55, 2.2],
      [2.05, 1.4],
    ] as const) {
      const accent = createArcRing(radius, 0.012, 1, span, 0xd6f6ff, 0.85)
      accent.rotation.set(radius * 0.5, 0.8, 0.4)
      world.add(accent)
      orbRings.push({ group: accent, speed: 0.24 })
      // Kept out of the ring budget: these two arcs carry the silhouette and
      // must survive every tier.
      accentArcs.add(accent)
    }

    // Two bright rim arcs give the sphere the lit edge of the reference.
    const rimMaterial = new THREE.MeshBasicMaterial({
      color: 0xbfeaff,
      transparent: true,
      opacity: 0.5,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
    })
    const rimGeometry = new THREE.TorusGeometry(1.79, 0.0065, 8, 128)
    const rimOne = new THREE.Mesh(rimGeometry, rimMaterial)
    rimOne.rotation.set(1.24, 0.2, 0.4)
    const rimTwo = new THREE.Mesh(rimGeometry, rimMaterial)
    rimTwo.rotation.set(1.05, 0.9, -0.5)
    rimTwo.scale.setScalar(0.96)
    world.add(rimOne, rimTwo)

    const tickMaterial = new THREE.MeshBasicMaterial({
      color: 0x9fe0ff,
      transparent: true,
      opacity: 0.34,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
      side: THREE.DoubleSide,
    })
    const tickGeometry = new THREE.PlaneGeometry(0.012, 0.075)
    const ticks = new THREE.Group()
    for (let index = 0; index < 32; index += 1) {
      const angle = (index / 32) * Math.PI * 2
      const tick = new THREE.Mesh(tickGeometry, tickMaterial)
      tick.position.set(Math.cos(angle) * 2.88, Math.sin(angle) * 2.88, 0)
      tick.rotation.z = angle
      ticks.add(tick)
    }
    ticks.rotation.x = 0.32
    world.add(ticks)

    const particleCount = 320
    const positions = new Float32Array(particleCount * 3)
    for (let index = 0; index < particleCount; index += 1) {
      const radius = 1.55 + Math.random() * 1.9
      const theta = Math.random() * Math.PI * 2
      const phi = Math.acos(2 * Math.random() - 1)
      positions[index * 3] = radius * Math.sin(phi) * Math.cos(theta)
      positions[index * 3 + 1] = radius * Math.cos(phi) * 0.85
      positions[index * 3 + 2] = radius * Math.sin(phi) * Math.sin(theta)
    }
    const particleGeometry = new THREE.BufferGeometry()
    particleGeometry.setAttribute('position', new THREE.BufferAttribute(positions, 3))
    const particleMaterial = new THREE.PointsMaterial({
      color: 0x8ff5ff,
      size: 0.042,
      sizeAttenuation: true,
      transparent: true,
      opacity: 0.8,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
    })
    const particleField = new THREE.Points(particleGeometry, particleMaterial)
    world.add(particleField)

    // Hot knots: small bright nodes that read as the energy centres in the
    // reference, and make the sphere legible at card size.
    const knotCount = 22
    const knotPositions = new Float32Array(knotCount * 3)
    for (let index = 0; index < knotCount; index += 1) {
      const direction = new THREE.Vector3().randomDirection()
      const radius = 1.5 + Math.random() * 0.42
      knotPositions[index * 3] = direction.x * radius
      knotPositions[index * 3 + 1] = direction.y * radius
      knotPositions[index * 3 + 2] = direction.z * radius
    }
    const knotGeometry = new THREE.BufferGeometry()
    knotGeometry.setAttribute('position', new THREE.BufferAttribute(knotPositions, 3))
    const knotMaterial = new THREE.PointsMaterial({
      color: 0xdff6ff,
      size: 0.11,
      sizeAttenuation: true,
      transparent: true,
      opacity: 0.95,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
    })
    const knots = new THREE.Points(knotGeometry, knotMaterial)
    world.add(knots)

    // Bright sparks close to the shell, like the crackle in the reference.
    const sparkCount = qualityProfiles.high.sparks
    const sparkPositions = new Float32Array(sparkCount * 3)
    for (let index = 0; index < sparkCount; index += 1) {
      const radius = 1.9 + Math.random() * 0.95
      const theta = Math.random() * Math.PI * 2
      const phi = Math.acos(2 * Math.random() - 1)
      sparkPositions[index * 3] = radius * Math.sin(phi) * Math.cos(theta)
      sparkPositions[index * 3 + 1] = radius * Math.cos(phi)
      sparkPositions[index * 3 + 2] = radius * Math.sin(phi) * Math.sin(theta)
    }
    const sparkGeometry = new THREE.BufferGeometry()
    sparkGeometry.setAttribute('position', new THREE.BufferAttribute(sparkPositions, 3))
    const sparkMaterial = new THREE.PointsMaterial({
      color: 0xd9fbff,
      size: 0.055,
      sizeAttenuation: true,
      transparent: true,
      opacity: 0.9,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
    })
    const sparks = new THREE.Points(sparkGeometry, sparkMaterial)
    world.add(sparks)

    // A star field far behind the core. It turns very slowly, so the orb sits
    // in space instead of on a flat panel.
    const starCount = 480
    const starPositions = new Float32Array(starCount * 3)
    for (let index = 0; index < starCount; index += 1) {
      const radius = 7 + Math.random() * 6
      const theta = Math.random() * Math.PI * 2
      const phi = Math.acos(2 * Math.random() - 1)
      starPositions[index * 3] = radius * Math.sin(phi) * Math.cos(theta)
      starPositions[index * 3 + 1] = radius * Math.cos(phi)
      starPositions[index * 3 + 2] = radius * Math.sin(phi) * Math.sin(theta)
    }
    const starGeometry = new THREE.BufferGeometry()
    starGeometry.setAttribute('position', new THREE.BufferAttribute(starPositions, 3))
    const starMaterial = new THREE.PointsMaterial({
      color: 0xbfefff,
      size: 0.04,
      sizeAttenuation: true,
      transparent: true,
      opacity: 0.7,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
    })
    const stars = new THREE.Points(starGeometry, starMaterial)
    scene.add(stars)

    const scanMaterial = new THREE.MeshBasicMaterial({
      color: 0xcdf0ff,
      transparent: true,
      opacity: 0.34,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
    })
    const scan = new THREE.Mesh(new THREE.TorusGeometry(1, 0.0045, 6, 96), scanMaterial)
    scan.rotation.x = 1.38
    world.add(scan)

    const base = new THREE.Group()
    base.position.y = -2.18
    const baseRingGeometry = new THREE.TorusGeometry(2.1, 0.004, 6, 100)
    const baseRingMaterial = new THREE.MeshBasicMaterial({
      color: 0x3fb8ff,
      transparent: true,
      opacity: 0.24,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
    })
    const baseRing = new THREE.Mesh(baseRingGeometry, baseRingMaterial)
    baseRing.rotation.x = Math.PI / 2
    const innerBaseRing = new THREE.Mesh(baseRingGeometry, baseRingMaterial)
    innerBaseRing.rotation.x = Math.PI / 2
    innerBaseRing.scale.setScalar(0.66)
    base.add(baseRing, innerBaseRing)
    world.add(base)

    const pointer = still ? null : createPointerReaction(mount)
    const smoothed = { x: 0, y: 0 }
    const colorScratch = new THREE.Color()
    let stateSpeed = ORB_MOTION_PROFILES[stateRef.current].speed
    let statePulse = ORB_MOTION_PROFILES[stateRef.current].pulse
    let frame = 0
    let running = false
    let renderStillFrame: (() => void) | null = null

    const resize = () => {
      const width = mount.clientWidth
      const height = mount.clientHeight
      if (width === 0 || height === 0) return
      renderer.setSize(width, height, false)
      camera.aspect = width / height
      camera.updateProjectionMatrix()
      renderStillFrame?.()
    }
    resize()

    let observer: ResizeObserver | null = null
    if (typeof ResizeObserver !== 'undefined') {
      observer = new ResizeObserver(resize)
      observer.observe(mount)
    } else {
      window.addEventListener('resize', resize)
    }

    const applyQuality = (next: Quality) => {
      quality = next
      const profile = qualityProfiles[next]
      renderer.setPixelRatio(
        Math.min(window.devicePixelRatio || 1, MAX_PIXEL_RATIO, profile.dpr),
      )
      resize()
      orbRings.forEach((ring, index) => {
        ring.group.visible = accentArcs.has(ring.group) || index < profile.rings
      })
      particleField.visible = profile.particles
      sparks.visible = true
      sparkGeometry.setDrawRange(0, Math.min(profile.sparks, sparkCount))
      stars.visible = profile.particles
      ticks.visible = profile.ticks
      filaments.object.geometry.setDrawRange(
        0,
        filamentVertexCounts[Math.min(profile.filaments, filamentVertexCounts.length) - 1] ?? 0,
      )
      heroFilaments.children.forEach((hero, index) => {
        hero.visible = index < profile.hero
      })
      knots.visible = true
      // Readable in devtools so the tier a device earned is checkable.
      mount.dataset.coreQuality = next
    }
    applyQuality(quality)

    // Stop the loop completely while the tab is hidden or the orb is off
    // screen. A still frame renders once and never starts the loop.
    const initialRect = mount.getBoundingClientRect()
    const viewportWidth = window.innerWidth || document.documentElement.clientWidth
    const viewportHeight = window.innerHeight || document.documentElement.clientHeight
    let inView =
      initialRect.width === 0 || initialRect.height === 0
        ? true
        : initialRect.bottom > 0 &&
          initialRect.right > 0 &&
          initialRect.top < viewportHeight &&
          initialRect.left < viewportWidth
    let visibilityObserver: IntersectionObserver | null = null

    const clock = new THREE.Clock()
    let elapsed = 0
    let lastFrame = 0
    // Frame timing also drives quality: two slow windows in a row step the scene
    // down instead of letting it stutter.
    let previousTick = 0
    let windowTime = 0
    let windowFrames = 0
    let windowHitches = 0
    let slowWindows = 0
    let qualitySteps = 0

    const sampleFrame = (timestamp: number) => {
      if (timestamp <= 0) return
      if (previousTick === 0) {
        previousTick = timestamp
        return
      }

      const interval = timestamp - previousTick
      previousTick = timestamp
      // Long gaps mean a hidden tab or a blocked main thread, not a slow GPU.
      if (interval <= 0 || interval > 200) {
        windowTime = 0
        windowFrames = 0
        return
      }

      const target = 1000 / qualityProfiles[quality].fps
      windowTime += interval
      windowFrames += 1
      if (interval > target * 1.5) windowHitches += 1
      if (windowTime < 1200) return

      const average = windowTime / windowFrames
      const hitchRatio = windowHitches / windowFrames
      windowTime = 0
      windowFrames = 0
      windowHitches = 0
      // A missed frame now and then is normal; a steady stream of them is a
      // device that cannot keep up with this tier.
      slowWindows =
        average > target * 1.2 || hitchRatio > 0.1 ? slowWindows + 1 : 0

      if (slowWindows >= 2 && quality !== 'low' && qualitySteps < 2) {
        slowWindows = 0
        qualitySteps += 1
        applyQuality(quality === 'high' ? 'balanced' : 'low')
      }
    }

    const drawFrame = (delta: number) => {
      elapsed += delta
      pointer?.decay(delta)
      const boost = pointer?.boost ?? 0
      const profile = ORB_MOTION_PROFILES[stateRef.current]
      // Smoothly move between states so a state change never jumps.
      const blend = still ? 1 : 0.05
      stateSpeed += (profile.speed - stateSpeed) * blend
      statePulse += (profile.pulse - statePulse) * blend
      glowMaterial.color.lerp(colorScratch.setHex(profile.glow), blend)
      haloMaterial.color.lerp(colorScratch.setHex(profile.halo), blend)
      coreMaterial.uniforms.uColorCore.value.lerp(colorScratch.setHex(profile.core), blend)
      coreMaterial.uniforms.uColorEdge.value.lerp(colorScratch.setHex(profile.edge), blend)
      nucleusMaterial.color.lerp(colorScratch.setHex(profile.nucleus), blend)
      const time = elapsed * stateSpeed
      smoothed.x += ((pointer?.target.x ?? 0) - smoothed.x) * 0.06
      smoothed.y += ((pointer?.target.y ?? 0) - smoothed.y) * 0.06

      const pulse = 0.45 + Math.sin(time * 1.35) * 0.28 * statePulse + boost * 0.4
      coreMaterial.uniforms.uTime.value = time
      coreMaterial.uniforms.uPulse.value = pulse

      coreGroup.rotation.y = time * 0.22
      coreGroup.rotation.x = Math.sin(time * 0.4) * 0.12
      coreGroup.scale.setScalar(1 + Math.sin(time * 1.1) * 0.015 + boost * 0.035)

      nucleus.scale.setScalar(1 + Math.sin(time * 2.1) * 0.06 + boost * 0.2)
      lattice.rotation.y = -time * 0.15
      lattice.rotation.z = Math.sin(time * 0.3) * 0.08
      shell.rotation.y = 0.8 + time * 0.08
      shell.rotation.x = 0.5 + Math.sin(time * 0.26) * 0.1

      for (const { group, speed } of orbRings) {
        group.rotation.z += speed * delta * stateSpeed
      }

      particleField.rotation.y = time * 0.07
      particleField.rotation.x = Math.sin(time * 0.2) * 0.1
      ticks.rotation.z = -time * 0.22
      rimOne.rotation.z = 0.4 + time * 0.09
      rimTwo.rotation.z = -0.5 - time * 0.07

      sparks.rotation.y = -time * 0.24
      sparks.rotation.z = time * 0.12
      sparkMaterial.opacity = 0.6 + Math.sin(time * 2.2) * 0.25
      stars.rotation.y = time * 0.012
      stars.rotation.x = Math.sin(time * 0.06) * 0.05
      filament.rotation.y = -time * 0.1
      filamentMaterial.opacity = 0.12 + pulse * 0.09
      filaments.object.rotation.y = time * 0.16
      filaments.object.rotation.x = Math.sin(time * 0.23) * 0.12
      heroFilaments.rotation.y = 0.2 - time * 0.11
      heroFilaments.rotation.z = -0.3 + Math.sin(time * 0.19) * 0.16
      knots.rotation.y = -time * 0.12
      knotMaterial.opacity = 0.7 + Math.sin(time * 1.9) * 0.25
      innerFilament.rotation.y = time * 0.18
      innerFilament.rotation.z = -time * 0.12
      outerShell.rotation.y = -time * 0.08
      outerShell.rotation.x = 0.4 + Math.sin(time * 0.2) * 0.2

      const cycle = (time % 3.4) / 3.4
      scan.scale.setScalar(1 + cycle * 2.1)
      scanMaterial.opacity = (1 - cycle) * 0.32

      world.rotation.y = smoothed.x * 0.32 + Math.sin(time * 0.25) * 0.06
      world.rotation.x = smoothed.y * -0.16 + Math.sin(time * 0.2) * 0.03
      world.position.y = Math.sin(time * 0.9) * 0.035 - boost * 0.02

      renderer.render(scene, camera)
    }

    function stopLoop() {
      if (!running) return
      running = false
      cancelAnimationFrame(frame)
      frame = 0
    }

    function startLoop() {
      if (still || running || document.hidden || !inView) return
      running = true
      clock.getDelta()
      previousTick = 0
      frame = requestAnimationFrame(animate)
    }

    function animate(now = 0) {
      if (!running) return
      frame = requestAnimationFrame(animate)
      const delta = Math.min(clock.getDelta(), 0.05)
      if (document.hidden || !inView) {
        stopLoop()
        return
      }
      sampleFrame(now)
      // Skip work a slow GPU cannot finish instead of queueing it.
      if (now - lastFrame < 15) return
      lastFrame = now
      drawFrame(delta)
    }

    const handleVisibilityChange = () => {
      if (document.hidden) stopLoop()
      else startLoop()
    }

    if (still) {
      mount.dataset.coreStatic = 'true'
      elapsed = 1.1
      renderStillFrame = () => drawFrame(0)
      drawFrame(0)
    } else {
      document.addEventListener('visibilitychange', handleVisibilityChange)
      if (typeof IntersectionObserver !== 'undefined') {
        visibilityObserver = new IntersectionObserver((entries) => {
          inView = entries.some((entry) => entry.isIntersecting)
          if (inView) startLoop()
          else stopLoop()
        })
        visibilityObserver.observe(mount)
      }
      startLoop()
    }

    const disposeScene = () => {
      scene.traverse((object) => {
        const mesh = object as THREE.Mesh
        mesh.geometry?.dispose()
        const material = mesh.material
        if (Array.isArray(material)) {
          material.forEach((entry) => entry.dispose())
        } else {
          material?.dispose()
        }
      })
      glowTexture.dispose()
    }

    setStatus('live')

    return () => {
      stopLoop()
      pointer?.dispose()
      document.removeEventListener('visibilitychange', handleVisibilityChange)
      observer?.disconnect()
      visibilityObserver?.disconnect()
      window.removeEventListener('resize', resize)
      renderStillFrame = null
      disposeScene()
      renderer.dispose()
      if (renderer.domElement.parentNode === mount) {
        mount.removeChild(renderer.domElement)
      }
    }
  }, [still])

  return (
    <div
      className={`holo-core ${className}`.trim()}
      data-static={still ? 'true' : undefined}
    >
      <div className="holo-core-canvas" ref={mountRef} />
      {status !== 'live' && <CoreOrb />}
    </div>
  )
}

export default HoloCore
