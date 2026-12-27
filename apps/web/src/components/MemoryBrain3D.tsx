import { useEffect, useRef, useState } from 'react'
import * as THREE from 'three'
import type { MemoryBrainItem } from '../lib/api'
import {
  kindColor,
  shapePosition,
  type MorphShape,
} from '../lib/memoryShapes'

type Props = {
  items: MemoryBrainItem[]
  shape: MorphShape
  selectedId: string | null
  onSelect: (dotId: string | null) => void
}

function dotTexture(): THREE.CanvasTexture {
  const canvas = document.createElement('canvas')
  canvas.width = 64
  canvas.height = 64
  const context = canvas.getContext('2d')
  if (context) {
    const gradient = context.createRadialGradient(32, 32, 0, 32, 32, 32)
    gradient.addColorStop(0, 'rgba(255,255,255,1)')
    gradient.addColorStop(0.28, 'rgba(255,255,255,0.95)')
    gradient.addColorStop(0.6, 'rgba(255,255,255,0.35)')
    gradient.addColorStop(1, 'rgba(255,255,255,0)')
    context.fillStyle = gradient
    context.fillRect(0, 0, 64, 64)
  }
  const texture = new THREE.CanvasTexture(canvas)
  texture.colorSpace = THREE.SRGBColorSpace
  return texture
}

function glowTexture(): THREE.CanvasTexture {
  const canvas = document.createElement('canvas')
  canvas.width = 256
  canvas.height = 256
  const context = canvas.getContext('2d')
  if (context) {
    const gradient = context.createRadialGradient(128, 128, 0, 128, 128, 128)
    gradient.addColorStop(0, 'rgba(126,232,208,0.34)')
    gradient.addColorStop(0.38, 'rgba(255,178,122,0.13)')
    gradient.addColorStop(0.7, 'rgba(126,232,208,0.05)')
    gradient.addColorStop(1, 'rgba(0,0,0,0)')
    context.fillStyle = gradient
    context.fillRect(0, 0, 256, 256)
  }
  const texture = new THREE.CanvasTexture(canvas)
  texture.colorSpace = THREE.SRGBColorSpace
  return texture
}

function ringTexture(): THREE.CanvasTexture {
  const canvas = document.createElement('canvas')
  canvas.width = 128
  canvas.height = 128
  const context = canvas.getContext('2d')
  if (context) {
    context.strokeStyle = 'rgba(227,251,176,0.95)'
    context.lineWidth = 7
    context.shadowColor = 'rgba(126,232,208,0.7)'
    context.shadowBlur = 14
    context.beginPath()
    context.arc(64, 64, 42, 0, Math.PI * 2)
    context.stroke()
  }
  const texture = new THREE.CanvasTexture(canvas)
  texture.colorSpace = THREE.SRGBColorSpace
  return texture
}

export default function MemoryBrain3D({
  items,
  shape,
  selectedId,
  onSelect,
}: Props) {
  const mountRef = useRef<HTMLDivElement | null>(null)
  const pointsRef = useRef<THREE.Points | null>(null)
  const targetRef = useRef<Float32Array | null>(null)
  const ringRef = useRef<THREE.Sprite | null>(null)
  const selectedIndexRef = useRef<number>(-1)
  const onSelectRef = useRef(onSelect)
  const [webglError, setWebglError] = useState(false)

  useEffect(() => {
    onSelectRef.current = onSelect
  }, [onSelect])

  useEffect(() => {
    selectedIndexRef.current = items.findIndex((item) => item.dot_id === selectedId)
  }, [items, selectedId])

  useEffect(() => {
    targetRef.current = new Float32Array(items.length * 3)
    items.forEach((_, index) => {
      const [x, y, z] = shapePosition(shape, index, items.length)
      targetRef.current![index * 3] = x
      targetRef.current![index * 3 + 1] = y
      targetRef.current![index * 3 + 2] = z
    })
  }, [items, shape])

  useEffect(() => {
    const mount = mountRef.current
    if (!mount) return
    let renderer: THREE.WebGLRenderer
    try {
      renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true })
    } catch {
      setWebglError(true)
      return
    }
    const width = Math.max(mount.clientWidth, 320)
    const height = Math.max(mount.clientHeight, 320)
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2))
    renderer.setSize(width, height, false)
    renderer.domElement.style.width = '100%'
    renderer.domElement.style.height = '100%'
    renderer.domElement.style.display = 'block'
    renderer.domElement.style.touchAction = 'none'
    renderer.domElement.setAttribute('aria-hidden', 'true')
    mount.appendChild(renderer.domElement)

    const scene = new THREE.Scene()
    const camera = new THREE.PerspectiveCamera(46, width / height, 0.1, 100)
    camera.position.set(0, 0, 4.9)
    const group = new THREE.Group()
    group.rotation.x = 0.12
    scene.add(group)

    const dotMap = dotTexture()
    const glowMap = glowTexture()
    const ringMap = ringTexture()
    const glow = new THREE.Sprite(
      new THREE.SpriteMaterial({
        map: glowMap,
        transparent: true,
        depthWrite: false,
        blending: THREE.AdditiveBlending,
        opacity: 0.85,
      }),
    )
    glow.scale.set(3.8, 3.8, 1)
    scene.add(glow)

    const count = items.length
    let points: THREE.Points | null = null
    let geometry: THREE.BufferGeometry | null = null
    let material: THREE.PointsMaterial | null = null
    if (count > 0) {
      const positions = new Float32Array(count * 3)
      const colors = new Float32Array(count * 3)
      const color = new THREE.Color()
      items.forEach((item, index) => {
        const [x, y, z] = shapePosition(shape, index, count)
        positions[index * 3] = x
        positions[index * 3 + 1] = y
        positions[index * 3 + 2] = z
        color.set(kindColor(item.kind))
        colors[index * 3] = color.r
        colors[index * 3 + 1] = color.g
        colors[index * 3 + 2] = color.b
      })
      geometry = new THREE.BufferGeometry()
      geometry.setAttribute('position', new THREE.BufferAttribute(positions, 3))
      geometry.setAttribute('color', new THREE.BufferAttribute(colors, 3))
      material = new THREE.PointsMaterial({
        size: count <= 6 ? 0.19 : count <= 24 ? 0.13 : 0.085,
        map: dotMap,
        vertexColors: true,
        transparent: true,
        opacity: 0.96,
        depthWrite: false,
        blending: THREE.AdditiveBlending,
        sizeAttenuation: true,
      })
      points = new THREE.Points(geometry, material)
      group.add(points)
      pointsRef.current = points
    }

    const ring = new THREE.Sprite(
      new THREE.SpriteMaterial({
        map: ringMap,
        transparent: true,
        depthTest: false,
        depthWrite: false,
        blending: THREE.AdditiveBlending,
      }),
    )
    ring.scale.set(0.34, 0.34, 1)
    ring.visible = false
    ring.renderOrder = 5
    group.add(ring)
    ringRef.current = ring

    let angleX = 0.12
    let angleY = 0
    let autoSpin = 0.0012
    let dragging = false
    let moved = 0
    let lastX = 0
    let lastY = 0
    let frame = 0
    const raycaster = new THREE.Raycaster()
    const pointer = new THREE.Vector2()

    function pick(event: PointerEvent) {
      if (!points) return
      const rect = renderer.domElement.getBoundingClientRect()
      pointer.x = ((event.clientX - rect.left) / rect.width) * 2 - 1
      pointer.y = -((event.clientY - rect.top) / rect.height) * 2 + 1
      raycaster.setFromCamera(pointer, camera)
      raycaster.params.Points = {
        threshold: count <= 8 ? 0.2 : count <= 30 ? 0.11 : 0.075,
      }
      const hits = raycaster.intersectObject(points, false)
      const hit = hits[0]
      if (hit && typeof hit.index === 'number' && items[hit.index]) {
        onSelectRef.current(items[hit.index].dot_id)
      } else {
        onSelectRef.current(null)
      }
    }

    function onPointerDown(event: PointerEvent) {
      dragging = true
      moved = 0
      lastX = event.clientX
      lastY = event.clientY
      renderer.domElement.setPointerCapture?.(event.pointerId)
    }
    function onPointerMove(event: PointerEvent) {
      if (!dragging) return
      const dx = event.clientX - lastX
      const dy = event.clientY - lastY
      lastX = event.clientX
      lastY = event.clientY
      moved += Math.abs(dx) + Math.abs(dy)
      angleY += dx * 0.006
      angleX = Math.max(-0.85, Math.min(0.85, angleX + dy * 0.004))
    }
    function onPointerUp(event: PointerEvent) {
      if (!dragging) return
      dragging = false
      renderer.domElement.releasePointerCapture?.(event.pointerId)
      if (moved < 5) pick(event)
    }
    function onPointerCancel() {
      dragging = false
    }
    renderer.domElement.addEventListener('pointerdown', onPointerDown)
    renderer.domElement.addEventListener('pointermove', onPointerMove)
    renderer.domElement.addEventListener('pointerup', onPointerUp)
    renderer.domElement.addEventListener('pointercancel', onPointerCancel)

    const observer = new ResizeObserver(() => {
      const nextWidth = Math.max(mount.clientWidth, 280)
      const nextHeight = Math.max(mount.clientHeight, 280)
      renderer.setSize(nextWidth, nextHeight, false)
      camera.aspect = nextWidth / nextHeight
      camera.updateProjectionMatrix()
    })
    observer.observe(mount)

    const clock = new THREE.Clock()
    const animate = () => {
      frame = requestAnimationFrame(animate)
      const delta = Math.min(clock.getDelta(), 0.05)
      const elapsed = clock.elapsedTime
      if (!dragging) angleY += autoSpin * delta * 60

      if (geometry && targetRef.current) {
        const attribute = geometry.getAttribute('position') as THREE.BufferAttribute
        const array = attribute.array as Float32Array
        const target = targetRef.current
        const ease = 1 - Math.pow(0.001, delta)
        for (let index = 0; index < array.length; index += 1) {
          array[index] += (target[index] - array[index]) * ease
        }
        attribute.needsUpdate = true
        geometry.computeBoundingSphere()
      }

      const selected = selectedIndexRef.current
      if (ring && points && selected >= 0 && geometry && items[selected]) {
        const array = geometry.getAttribute('position').array as Float32Array
        ring.visible = true
        ring.position.set(
          array[selected * 3],
          array[selected * 3 + 1],
          array[selected * 3 + 2],
        )
        const pulse = 0.34 + Math.sin(elapsed * 3.2) * 0.04
        ring.scale.set(pulse, pulse, 1)
      } else if (ring) {
        ring.visible = false
      }

      group.rotation.x = angleX
      group.rotation.y = angleY
      glow.material.opacity = 0.72 + Math.sin(elapsed * 1.4) * 0.1
      renderer.render(scene, camera)
    }
    animate()

    return () => {
      cancelAnimationFrame(frame)
      observer.disconnect()
      renderer.domElement.removeEventListener('pointerdown', onPointerDown)
      renderer.domElement.removeEventListener('pointermove', onPointerMove)
      renderer.domElement.removeEventListener('pointerup', onPointerUp)
      renderer.domElement.removeEventListener('pointercancel', onPointerCancel)
      geometry?.dispose()
      material?.dispose()
      dotMap.dispose()
      glowMap.dispose()
      ringMap.dispose()
      glow.material.dispose()
      ring.material.dispose()
      renderer.dispose()
      if (renderer.domElement.parentElement === mount) {
        mount.removeChild(renderer.domElement)
      }
      pointsRef.current = null
      ringRef.current = null
    }
  }, [items, shape])

  if (webglError) {
    return (
      <div className="flex h-full items-center justify-center px-6 text-center text-xs text-slate-400">
        This browser could not start WebGL. Turn on Lite mode for the simple 2D
        memory view.
      </div>
    )
  }

  return <div className="h-full w-full" ref={mountRef} />
}
