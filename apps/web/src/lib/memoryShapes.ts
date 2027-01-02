export type MorphShape = 'brain' | 'dna' | 'galaxy'

export type MemoryKind = 'chats' | 'jobs' | 'lessons' | 'files' | 'goals'

export const MORPH_SHAPES: { id: MorphShape; label: string }[] = [
  { id: 'brain', label: 'Brain' },
  { id: 'dna', label: 'DNA' },
  { id: 'galaxy', label: 'Galaxy' },
]

export const KIND_ORDER: MemoryKind[] = ['chats', 'jobs', 'lessons', 'files', 'goals']

export const KIND_LABELS: Record<MemoryKind, string> = {
  chats: 'Chats',
  jobs: 'Jobs',
  lessons: 'Lessons',
  files: 'Files',
  goals: 'Goals',
}

export const KIND_COLORS: Record<MemoryKind, string> = {
  chats: '#7ee8d0',
  jobs: '#b8f5d9',
  lessons: '#a78bfa',
  files: '#3cc4b4',
  goals: '#f3b7aa',
}

export function kindColor(kind: string): string {
  return KIND_COLORS[kind as MemoryKind] ?? '#94a3b8'
}

export function kindIndex(kind: string): number {
  const index = KIND_ORDER.indexOf(kind as MemoryKind)
  return index < 0 ? 0 : index
}

function scatter(index: number, seed: number): number {
  const value = Math.sin(index * 127.1 + seed * 311.7) * 43758.5453
  return value - Math.floor(value)
}

/**
 * One position for one real item. Index and count only: no random state, so
 * a dot keeps a stable place while it moves between the three shapes.
 */
export function shapePosition(
  shape: MorphShape,
  index: number,
  count: number,
): [number, number, number] {
  const n = Math.max(count, 1)
  const t = (index + 0.5) / n
  const jitter = 0.07 * (scatter(index, 1) - 0.5)

  if (shape === 'dna') {
    const angle = t * Math.PI * 5
    const strand = index % 2
    const radius = 0.6
    const x = Math.cos(angle + strand * Math.PI) * radius + jitter
    const z = Math.sin(angle + strand * Math.PI) * radius + jitter
    const y = (t - 0.5) * 3.0 + jitter * 0.6
    return [x, y, z]
  }

  if (shape === 'galaxy') {
    const arm = index % 3
    const scale = 0.0026
    const radius = 0.3 + t * 1.25 + 0.05 * (scatter(index, 2) - 0.5)
    const angle =
      (arm * 2 * Math.PI) / 3 + t * Math.PI * 3.4 + (scatter(index, 3) - 0.5) * 0.36
    const x = Math.cos(angle) * radius
    const z = Math.sin(angle) * radius * 0.72
    const y = (scatter(index, 4) - 0.5) * 0.34 * (1.2 - radius * scale * 300)
    return [x, y * 2.2, z]
  }

  // Brain: two soft lobes on a rounded shell.
  const phi = Math.acos(1 - 2 * t)
  const theta = Math.PI * (1 + Math.sqrt(5)) * index
  let x = Math.sin(phi) * Math.cos(theta)
  let y = Math.cos(phi)
  let z = Math.sin(phi) * Math.sin(theta)
  x *= 1.18 + 0.12 * Math.sin(theta * 3)
  y *= 0.86
  z *= 0.92
  x += (x >= 0 ? 1 : -1) * 0.1
  return [x * 1.32 + jitter, y * 1.42 + jitter, z * 1.3 + jitter]
}
