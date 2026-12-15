import * as THREE from 'three'

export type NexusSceneHandle = {
  /** Start the live rendering loop. A reduced-motion scene stays static. */
  start: () => void
  stop: () => void
  /** Draw one composed hero frame without starting an animation loop. */
  renderStatic: () => void
  /** Move the scene toward a chapter pose. Progress is the 0..1 scroll within it. */
  setChapter: (chapter: number, progress?: number) => void
  dispose: () => void
}

export type NexusSceneOptions = {
  reducedMotion?: boolean
}

type Point3 = [number, number, number]

type Pose = {
  camX: number
  camY: number
  camZ: number
  lookX: number
  lookY: number
  formX: number
  formY: number
  phoneY: number
  scale: number
  lattice: number
  rings: number
  keyX: number
  keyY: number
  keyZ: number
  rimX: number
  rimY: number
  rimZ: number
  fillX: number
  fillY: number
  fillZ: number
  spin: number
  ringSpeed: number
  exposure: number
}

const POSE_KEYS: (keyof Pose)[] = [
  'camX',
  'camY',
  'camZ',
  'lookX',
  'lookY',
  'formX',
  'formY',
  'phoneY',
  'scale',
  'lattice',
  'rings',
  'keyX',
  'keyY',
  'keyZ',
  'rimX',
  'rimY',
  'rimZ',
  'fillX',
  'fillY',
  'fillZ',
  'spin',
  'ringSpeed',
  'exposure',
]

// Hand-set poses: hero, chat, NexusRoute, business, websites. Every pose keeps
// teal in front and moves the studio key/rim and camera by only a little, so
// the form reads as one object being circled rather than a slideshow.
const POSES: Pose[] = [
  {
    camX: 0,
    camY: 0.1,
    camZ: 8.6,
    lookX: 0,
    lookY: 0,
    formX: 1.45,
    formY: 0.02,
    phoneY: -2.02,
    scale: 1,
    lattice: 1,
    rings: 1,
    keyX: -5.2,
    keyY: 4.8,
    keyZ: 6.2,
    rimX: 5.4,
    rimY: 2.4,
    rimZ: -4.8,
    fillX: 2.4,
    fillY: -3,
    fillZ: 4.2,
    spin: 0.07,
    ringSpeed: 1,
    exposure: 1.1,
  },
  {
    camX: -0.32,
    camY: 0.32,
    camZ: 8.15,
    lookX: 0.08,
    lookY: 0.02,
    formX: 1.42,
    formY: 0.03,
    phoneY: 0.82,
    scale: 1.02,
    lattice: 1.035,
    rings: 1.025,
    keyX: -6.2,
    keyY: 5.2,
    keyZ: 5.5,
    rimX: 4.6,
    rimY: 1.8,
    rimZ: -5.8,
    fillX: 2.8,
    fillY: -2.6,
    fillZ: 4.6,
    spin: 0.078,
    ringSpeed: 1.05,
    exposure: 1.1,
  },
  {
    camX: 0.38,
    camY: 0.02,
    camZ: 7.95,
    lookX: -0.08,
    lookY: 0,
    formX: -1.32,
    formY: 0.01,
    phoneY: 0.72,
    scale: 1.04,
    lattice: 1.12,
    rings: 1.08,
    keyX: -4.4,
    keyY: 5.6,
    keyZ: 6,
    rimX: 6.2,
    rimY: 3,
    rimZ: -4.2,
    fillX: 1.6,
    fillY: -3.2,
    fillZ: 4.8,
    spin: 0.09,
    ringSpeed: 1.28,
    exposure: 1.12,
  },
  {
    camX: -0.26,
    camY: -0.22,
    camZ: 8.1,
    lookX: 0.06,
    lookY: -0.03,
    formX: 1.48,
    formY: 0.05,
    phoneY: 0.82,
    scale: 1.02,
    lattice: 0.935,
    rings: 0.955,
    keyX: -6.6,
    keyY: 3.8,
    keyZ: 6.4,
    rimX: 4.8,
    rimY: 2.2,
    rimZ: -5.4,
    fillX: 3,
    fillY: -2.8,
    fillZ: 4,
    spin: 0.08,
    ringSpeed: 0.9,
    exposure: 1.08,
  },
  {
    camX: 0.22,
    camY: 0.36,
    camZ: 8.7,
    lookX: 0.02,
    lookY: 0.02,
    formX: -1.32,
    formY: 0.03,
    phoneY: 0.68,
    scale: 1.06,
    lattice: 1.18,
    rings: 1.14,
    keyX: -5.6,
    keyY: 5.1,
    keyZ: 5.8,
    rimX: 5.8,
    rimY: 2,
    rimZ: -5,
    fillX: 2.2,
    fillY: -3.1,
    fillZ: 4.4,
    spin: 0.074,
    ringSpeed: 1.12,
    exposure: 1.13,
  },
]

function clamp(value: number, min: number, max: number): number {
  return Math.min(max, Math.max(min, value))
}

function makeLinear(hex: string): THREE.Color {
  return new THREE.Color(hex)
}

function createStudioEnvironment(renderer: THREE.WebGLRenderer): {
  texture: THREE.Texture
  dispose: () => void
} {
  const studio = new THREE.Scene()
  studio.background = new THREE.Color('#02090a')
  const disposables: { dispose: () => void }[] = []

  // Large soft key at upper left, a narrow bright rim strip behind on the
  // right, cool teal fill, and a dark bounce card. All panels are code.
  const addPanel = (
    width: number,
    height: number,
    position: Point3,
    target: Point3,
    hex: string,
    intensity: number,
  ) => {
    const geometry = new THREE.PlaneGeometry(width, height)
    const material = new THREE.MeshBasicMaterial({
      color: makeLinear(hex).multiplyScalar(intensity),
      side: THREE.DoubleSide,
      toneMapped: false,
    })
    const mesh = new THREE.Mesh(geometry, material)
    mesh.position.set(position[0], position[1], position[2])
    mesh.lookAt(target[0], target[1], target[2])
    studio.add(mesh)
    disposables.push(geometry, material)
  }

  addPanel(10, 6.6, [-6.5, 5.2, 6.5], [0, 0, 0], '#d7fff9', 3.4)
  addPanel(1.1, 11, [6.4, 3.2, -4.4], [0, 0, 0], '#c7fbff', 4.8)
  addPanel(1.6, 8.5, [7.2, -1.5, 4.6], [0, 0, 0], '#4bd9c6', 1.35)
  addPanel(8.5, 4.5, [-6.2, -5.2, 3.6], [0, 0, 0], '#124d48', 0.9)
  addPanel(9, 3, [0.5, 8.5, -1.5], [0, 0, 0], '#a9e9e1', 1.6)

  const pmrem = new THREE.PMREMGenerator(renderer)
  const target = pmrem.fromScene(studio, 0.035, 0.1, 100)
  pmrem.dispose()
  for (const item of disposables) item.dispose()

  return {
    texture: target.texture,
    dispose: () => target.dispose(),
  }
}

function seededRandom(seed: number): () => number {
  let state = seed >>> 0
  return () => {
    state += 0x6d2b79f5
    let value = state
    value = Math.imul(value ^ (value >>> 15), value | 1)
    value ^= value + Math.imul(value ^ (value >>> 7), value | 61)
    return ((value ^ (value >>> 14)) >>> 0) / 4294967296
  }
}

/**
 * Builds the live, code-only Nexus core: a satin icosahedral core inside an
 * evolving wire lattice, orbit rings and small satellite nodes. Lighting comes
 * from a procedural PMREM studio with large softboxes and strip reflectors.
 * Returns null when WebGL is unavailable so the page can show its CSS fallback.
 */
export function createNexusScene(
  canvas: HTMLCanvasElement,
  { reducedMotion = false }: NexusSceneOptions = {},
): NexusSceneHandle | null {
  if (typeof window === 'undefined' || typeof document === 'undefined') {
    return null
  }
  if (
    typeof WebGL2RenderingContext === 'undefined' &&
    typeof WebGLRenderingContext === 'undefined'
  ) {
    return null
  }

  const isPhoneAt = (): boolean => {
    if (typeof window.matchMedia === 'function') {
      return window.matchMedia('(max-width: 760px)').matches
    }
    return window.innerWidth <= 760
  }
  let isPhone = isPhoneAt()
  const hasFinePointer =
    typeof window.matchMedia === 'function' &&
    window.matchMedia('(pointer: fine)').matches

  let renderer: THREE.WebGLRenderer
  try {
    renderer = new THREE.WebGLRenderer({
      canvas,
      alpha: true,
      antialias: !isPhone,
      powerPreference: 'high-performance',
    })
  } catch {
    return null
  }

  renderer.setClearColor(0x000000, 0)
  renderer.outputColorSpace = THREE.SRGBColorSpace
  renderer.toneMapping = THREE.ACESFilmicToneMapping
  renderer.toneMappingExposure = POSES[0].exposure

  const scene = new THREE.Scene()
  scene.background = null
  const environment = createStudioEnvironment(renderer)
  scene.environment = environment.texture
  scene.environmentIntensity = 1.05

  const camera = new THREE.PerspectiveCamera(34, 1, 0.1, 60)
  camera.position.set(0, POSES[0].camY, POSES[0].camZ)

  // Soft studio key and rim, plus a quiet teal fill. Positions are directed by
  // the scroll poses below.
  const keyLight = new THREE.DirectionalLight('#d5fff8', 2.35)
  keyLight.position.set(POSES[0].keyX, POSES[0].keyY, POSES[0].keyZ)
  const rimLight = new THREE.DirectionalLight('#b9fbff', 3.05)
  rimLight.position.set(POSES[0].rimX, POSES[0].rimY, POSES[0].rimZ)
  const fillLight = new THREE.PointLight('#2ec4b2', 6.5, 13, 2)
  fillLight.position.set(POSES[0].fillX, POSES[0].fillY, POSES[0].fillZ)
  const hemisphere = new THREE.HemisphereLight('#4a8f88', '#010405', 0.48)
  scene.add(keyLight, rimLight, fillLight, hemisphere)

  const form = new THREE.Group()
  scene.add(form)
  const spinner = new THREE.Group()
  form.add(spinner)

  // Satin core with a machined equator band. Phones use the lighter standard
  // PBR shader (no clearcoat lobe) to hold a steadier frame rate; desktop keeps
  // the full physical material.
  const coreGeometry = new THREE.IcosahedronGeometry(0.78, 3)
  const coreMaterial = isPhone
    ? new THREE.MeshStandardMaterial({
        color: '#2c978c',
        roughness: 0.24,
        metalness: 0.72,
        envMapIntensity: 1.35,
        emissive: '#0a3c37',
        emissiveIntensity: 0.55,
      })
    : new THREE.MeshPhysicalMaterial({
        color: '#2c978c',
        roughness: 0.24,
        metalness: 0.72,
        clearcoat: 0.8,
        clearcoatRoughness: 0.18,
        envMapIntensity: 1.35,
        emissive: '#0a3c37',
        emissiveIntensity: 0.55,
      })
  const core = new THREE.Mesh(coreGeometry, coreMaterial)
  spinner.add(core)

  const bandGeometry = new THREE.TorusGeometry(0.825, 0.022, 10, isPhone ? 64 : 112)
  const bandMaterial = isPhone
    ? new THREE.MeshStandardMaterial({
        color: '#a5f4e5',
        metalness: 0.88,
        roughness: 0.2,
        envMapIntensity: 1.45,
      })
    : new THREE.MeshPhysicalMaterial({
        color: '#a5f4e5',
        metalness: 0.88,
        roughness: 0.2,
        clearcoat: 0.55,
        clearcoatRoughness: 0.16,
        envMapIntensity: 1.45,
      })
  const band = new THREE.Mesh(bandGeometry, bandMaterial)
  band.rotation.set(Math.PI / 2 + 0.18, 0.1, 0.28)
  spinner.add(band)

  // Evolving lattice: two geodesic shells of thin teal edges and vertex points.
  const latticeGroup = new THREE.Group()
  spinner.add(latticeGroup)

  const shellGeometry = new THREE.IcosahedronGeometry(1.08, isPhone ? 1 : 2)
  const shellEdges = new THREE.EdgesGeometry(shellGeometry, 1)
  shellGeometry.dispose()
  const shellLines = new THREE.LineSegments(
    shellEdges,
    new THREE.LineBasicMaterial({
      color: '#5ff0d3',
      transparent: true,
      opacity: isPhone ? 0.34 : 0.32,
      depthWrite: false,
    }),
  )
  latticeGroup.add(shellLines)

  const outerGeometry = new THREE.IcosahedronGeometry(1.42, 1)
  const outerEdges = new THREE.EdgesGeometry(outerGeometry, 1)
  outerGeometry.dispose()
  const outerLines = new THREE.LineSegments(
    outerEdges,
    new THREE.LineBasicMaterial({
      color: '#4ad8c2',
      transparent: true,
      opacity: isPhone ? 0.14 : 0.17,
      depthWrite: false,
    }),
  )
  latticeGroup.add(outerLines)

  const pointSource = new THREE.IcosahedronGeometry(1.24, isPhone ? 1 : 2)
  const sourcePositions = pointSource.getAttribute('position')
  const vertexKeys = new Set<string>()
  const vertexCoords: number[] = []
  for (let index = 0; index < sourcePositions.count; index += 1) {
    const x = sourcePositions.getX(index)
    const y = sourcePositions.getY(index)
    const z = sourcePositions.getZ(index)
    const key = `${x.toFixed(2)},${y.toFixed(2)},${z.toFixed(2)}`
    if (!vertexKeys.has(key)) {
      vertexKeys.add(key)
      vertexCoords.push(x, y, z)
    }
  }
  pointSource.dispose()
  const pointGeometry = new THREE.BufferGeometry()
  pointGeometry.setAttribute(
    'position',
    new THREE.Float32BufferAttribute(vertexCoords, 3),
  )
  const pointMaterial = new THREE.PointsMaterial({
    color: '#9cf8e7',
    size: isPhone ? 0.028 : 0.036,
    sizeAttenuation: true,
    transparent: true,
    opacity: 0.55,
    depthWrite: false,
  })
  latticeGroup.add(new THREE.Points(pointGeometry, pointMaterial))

  // Orbit lines and satellites. One small violet bead is the only violet note.
  const ringsGroup = new THREE.Group()
  spinner.add(ringsGroup)

  type Satellite = { angle: number; size: number; color: string }
  type RingDef = {
    radius: number
    tube: number
    tiltX: number
    tiltY: number
    phase: number
    speed: number
    opacity: number
    satellites: Satellite[]
  }
  const ringDefs: RingDef[] = isPhone
    ? [
        {
          radius: 1.64,
          tube: 0.011,
          tiltX: 1.2,
          tiltY: 0.26,
          phase: 0.2,
          speed: 0.062,
          opacity: 0.54,
          satellites: [{ angle: 0.4, size: 0.052, color: '#d4fff8' }],
        },
        {
          radius: 1.95,
          tube: 0.008,
          tiltX: 1.78,
          tiltY: -0.4,
          phase: 1.4,
          speed: -0.044,
          opacity: 0.3,
          satellites: [{ angle: 2.5, size: 0.058, color: '#8b7cf6' }],
        },
      ]
    : [
        {
          radius: 1.55,
          tube: 0.012,
          tiltX: 1.18,
          tiltY: 0.24,
          phase: 0.15,
          speed: 0.066,
          opacity: 0.58,
          satellites: [
            { angle: 0.5, size: 0.052, color: '#d4fff8' },
            { angle: 3.6, size: 0.032, color: '#5ff0d3' },
          ],
        },
        {
          radius: 1.78,
          tube: 0.01,
          tiltX: 1.68,
          tiltY: -0.46,
          phase: 1.1,
          speed: -0.046,
          opacity: 0.34,
          satellites: [{ angle: 2.5, size: 0.058, color: '#8b7cf6' }],
        },
        {
          radius: 2,
          tube: 0.007,
          tiltX: 1.42,
          tiltY: 0.62,
          phase: 2.3,
          speed: 0.032,
          opacity: 0.22,
          satellites: [{ angle: 4.2, size: 0.04, color: '#d4fff8' }],
        },
      ]

  const rings: {
    pivot: THREE.Group
    phase: number
    baseSpeed: number
  }[] = []

  for (const def of ringDefs) {
    const geometry = new THREE.TorusGeometry(
      def.radius,
      def.tube,
      6,
      isPhone ? 64 : 120,
    )
    const material = new THREE.MeshBasicMaterial({
      color: '#63ead4',
      transparent: true,
      opacity: def.opacity,
      depthWrite: false,
    })
    const pivot = new THREE.Group()
    pivot.rotation.set(def.tiltX, def.tiltY, def.phase)
    pivot.add(new THREE.Mesh(geometry, material))

    for (const satellite of def.satellites) {
      const satelliteGeometry = new THREE.SphereGeometry(
        satellite.size,
        isPhone ? 10 : 14,
        isPhone ? 8 : 10,
      )
      const satelliteMaterial = new THREE.MeshBasicMaterial({
        color: satellite.color,
        toneMapped: false,
      })
      const mesh = new THREE.Mesh(satelliteGeometry, satelliteMaterial)
      mesh.position.set(
        Math.cos(satellite.angle) * def.radius,
        Math.sin(satellite.angle) * def.radius,
        0,
      )
      pivot.add(mesh)
    }

    ringsGroup.add(pivot)
    rings.push({ pivot, phase: def.phase, baseSpeed: def.speed })
  }

  // Sparse dust for depth when the camera drifts. Seeded, so it stays still
  // between loads.
  const dustCount = isPhone ? 32 : 96
  const random = seededRandom(20261215)
  const dustCoords = new Float32Array(dustCount * 3)
  for (let index = 0; index < dustCount; index += 1) {
    const radius = 2.8 + random() * 3.2
    const theta = random() * Math.PI * 2
    const phi = Math.acos(2 * random() - 1)
    dustCoords[index * 3] = radius * Math.sin(phi) * Math.cos(theta)
    dustCoords[index * 3 + 1] = radius * Math.cos(phi) * 0.72
    dustCoords[index * 3 + 2] = radius * Math.sin(phi) * Math.sin(theta)
  }
  const dustGeometry = new THREE.BufferGeometry()
  dustGeometry.setAttribute(
    'position',
    new THREE.Float32BufferAttribute(dustCoords, 3),
  )
  const dustMaterial = new THREE.PointsMaterial({
    color: '#5ff0d3',
    size: isPhone ? 0.016 : 0.02,
    sizeAttenuation: true,
    transparent: true,
    opacity: 0.32,
    depthWrite: false,
  })
  const dust = new THREE.Points(dustGeometry, dustMaterial)
  scene.add(dust)

  let width = 1
  let height = 1
  let pixelRatio = 0

  const resize = () => {
    // Match the canvas's CSS box (the viewport without a scrollbar) so the
    // drawing buffer is never stretched on desktop.
    width = Math.max(
      1,
      canvas.clientWidth ||
        document.documentElement.clientWidth ||
        window.innerWidth ||
        1,
    )
    height = Math.max(
      1,
      canvas.clientHeight || window.innerHeight || 1,
    )
    isPhone = isPhoneAt()
    camera.fov = isPhone ? 36 : 34
    camera.aspect = width / height
    camera.updateProjectionMatrix()
    if (pixelRatio === 0) {
      pixelRatio = Math.min(window.devicePixelRatio || 1, isPhone ? 1.25 : 1.75)
    }
    renderer.setPixelRatio(pixelRatio)
    renderer.setSize(width, height, false)
  }
  resize()

  const currentPose: Pose = { ...POSES[0] }
  let desiredChapter = 0
  let desiredProgress = 0

  const targetPose = (): Pose => {
    const base = POSES[clamp(desiredChapter, 0, POSES.length - 1)]
    const swing = desiredProgress - 0.5
    return {
      ...base,
      camZ: base.camZ - swing * 0.16,
      keyY: base.keyY + swing * 0.5,
      rimY: base.rimY - swing * 0.35,
      lattice: base.lattice + swing * 0.035,
    }
  }

  const pointer = { targetX: 0, targetY: 0, x: 0, y: 0 }
  const handlePointer = (event: PointerEvent) => {
    pointer.targetX = clamp((event.clientX / Math.max(1, width) - 0.5) * 2, -1, 1)
    pointer.targetY = clamp((event.clientY / Math.max(1, height) - 0.5) * 2, -1, 1)
  }
  if (hasFinePointer) {
    window.addEventListener('pointermove', handlePointer, { passive: true })
  }

  let time = 0
  let spinY = 0.38
  let ringClock = 0.55
  let disposed = false
  let started = false
  let visible = true
  let pageVisible = typeof document.hidden === 'boolean' ? !document.hidden : true
  let frameId = 0
  let lastTime = 0
  let running = false
  let qualitySamples = 0
  let qualityTime = 0

  const applyFrame = () => {
    const phoneCameraZ = 10.8 + (currentPose.camZ - 8.6) * 0.5
    camera.position.set(
      isPhone ? 0 : currentPose.camX,
      isPhone ? 0.05 + currentPose.camY * 0.45 : currentPose.camY,
      isPhone ? phoneCameraZ : currentPose.camZ,
    )
    camera.lookAt(
      isPhone ? 0 : currentPose.lookX,
      isPhone ? 0.05 : currentPose.lookY,
      0,
    )

    form.position.set(
      (isPhone ? 0 : currentPose.formX) + pointer.x * 0.06,
      (isPhone ? currentPose.phoneY : currentPose.formY) - pointer.y * 0.04,
      0,
    )
    form.scale.setScalar(currentPose.scale * (isPhone ? 0.68 : 1))

    spinner.rotation.y = spinY + pointer.x * 0.14
    spinner.rotation.x = pointer.y * 0.08 + Math.sin(time * 0.23) * 0.025
    spinner.rotation.z = Math.sin(time * 0.17) * 0.035
    core.rotation.y = time * 0.035
    core.rotation.x = Math.sin(time * 0.19) * 0.06

    const breathe = 1 + Math.sin(time * 0.55) * 0.012
    latticeGroup.scale.setScalar(currentPose.lattice * breathe)
    latticeGroup.rotation.y = -spinY * 0.32
    latticeGroup.rotation.x = Math.sin(time * 0.16) * 0.06
    ringsGroup.scale.setScalar(currentPose.rings)

    for (const ring of rings) {
      ring.pivot.rotation.z = ring.phase + ringClock * ring.baseSpeed
    }

    dust.rotation.y = time * 0.012
    dust.rotation.x = Math.sin(time * 0.08) * 0.04

    keyLight.position.set(
      currentPose.keyX + Math.sin(time * 0.2) * 0.25,
      currentPose.keyY,
      currentPose.keyZ,
    )
    rimLight.position.set(
      currentPose.rimX,
      currentPose.rimY + Math.sin(time * 0.24 + 1.2) * 0.2,
      currentPose.rimZ,
    )
    fillLight.position.set(
      currentPose.fillX,
      currentPose.fillY,
      currentPose.fillZ,
    )
    renderer.toneMappingExposure = currentPose.exposure
  }

  const renderNow = () => {
    applyFrame()
    renderer.render(scene, camera)
  }

  const syncLoop = () => {
    const shouldRun =
      started && !reducedMotion && visible && pageVisible && !disposed
    if (shouldRun && !running) {
      running = true
      lastTime = performance.now()
      qualitySamples = 0
      qualityTime = 0
      frameId = window.requestAnimationFrame(frame)
    } else if (!shouldRun && running) {
      running = false
      if (frameId) {
        window.cancelAnimationFrame(frameId)
        frameId = 0
      }
    }
  }

  const frame = (now: number) => {
    if (!running || disposed) return
    frameId = window.requestAnimationFrame(frame)
    const rawDelta = (now - lastTime) / 1000
    const delta = clamp(rawDelta, 0.001, 0.05)
    lastTime = now
    time += delta

    // Adaptive phone quality: if the device cannot hold close to 60fps, step
    // the drawing buffer down from 1.25 to 1.0 once every ~0.6s. Never step
    // back up, so resolution cannot oscillate. Real phones with a GPU stay at
    // the 1.25 DPR cap.
    if (isPhone && started && visible && pageVisible && rawDelta > 0 && rawDelta < 0.12) {
      qualitySamples += 1
      qualityTime += rawDelta
      if (qualitySamples >= 36) {
        const average = qualityTime / qualitySamples
        qualitySamples = 0
        qualityTime = 0
        if (average > 0.0215 && pixelRatio > 1) {
          pixelRatio = Math.max(1, Math.round((pixelRatio - 0.125) * 100) / 100)
          renderer.setPixelRatio(pixelRatio)
          renderer.setSize(width, height, false)
        }
      }
    }

    const pointerEase = 1 - Math.exp(-delta * 3)
    pointer.x += (pointer.targetX - pointer.x) * pointerEase
    pointer.y += (pointer.targetY - pointer.y) * pointerEase

    const next = targetPose()
    const poseEase = 1 - Math.exp(-delta * 2.1)
    for (const key of POSE_KEYS) {
      currentPose[key] += (next[key] - currentPose[key]) * poseEase
    }

    spinY += delta * currentPose.spin
    ringClock += delta * currentPose.ringSpeed

    renderNow()
  }

  const renderStatic = () => {
    const pose = POSES[0]
    for (const key of POSE_KEYS) currentPose[key] = pose[key]
    pointer.x = 0
    pointer.y = 0
    pointer.targetX = 0
    pointer.targetY = 0
    time = 1.15
    spinY = 0.36
    ringClock = 0.55
    renderNow()
  }

  const setChapter = (chapter: number, progress = 0) => {
    if (reducedMotion) return
    desiredChapter = clamp(Math.round(chapter), 0, POSES.length - 1)
    desiredProgress = clamp(progress, 0, 1)
  }

  const start = () => {
    if (disposed) return
    started = true
    if (reducedMotion) {
      renderStatic()
      return
    }
    syncLoop()
  }

  const stop = () => {
    started = false
    syncLoop()
  }

  let observer: IntersectionObserver | null = null
  if (typeof IntersectionObserver !== 'undefined') {
    observer = new IntersectionObserver(
      (entries) => {
        const entry = entries[entries.length - 1]
        if (!entry) return
        visible = entry.isIntersecting
        syncLoop()
      },
      { threshold: 0.01 },
    )
    observer.observe(canvas)
  }

  const handleVisibility = () => {
    pageVisible = !document.hidden
    syncLoop()
  }
  document.addEventListener('visibilitychange', handleVisibility)

  const handleResize = () => {
    resize()
    if (reducedMotion) {
      renderStatic()
    } else if (started && visible && pageVisible) {
      renderNow()
    }
  }
  window.addEventListener('resize', handleResize, { passive: true })

  const dispose = () => {
    if (disposed) return
    disposed = true
    started = false
    running = false
    if (frameId) {
      window.cancelAnimationFrame(frameId)
      frameId = 0
    }
    observer?.disconnect()
    document.removeEventListener('visibilitychange', handleVisibility)
    window.removeEventListener('resize', handleResize)
    if (hasFinePointer) {
      window.removeEventListener('pointermove', handlePointer)
    }

    const geometries = new Set<THREE.BufferGeometry>()
    const materials = new Set<THREE.Material>()
    scene.traverse((object) => {
      const drawable = object as THREE.Object3D & {
        geometry?: THREE.BufferGeometry
        material?: THREE.Material | THREE.Material[]
      }
      if (drawable.geometry) geometries.add(drawable.geometry)
      if (Array.isArray(drawable.material)) {
        for (const material of drawable.material) materials.add(material)
      } else if (drawable.material) {
        materials.add(drawable.material)
      }
    })
    for (const geometry of geometries) geometry.dispose()
    for (const material of materials) material.dispose()
    environment.dispose()
    renderer.dispose()
  }

  return { start, stop, renderStatic, setChapter, dispose }
}
