---
name: fuji-drift
description: >-
  Reference skill for diffusionstudio/fuji-drift (MIT), a Three.js driving demo whose
  terrain, grass, tree, shader and LOD techniques scale to large outdoor scenes. Load when
  building Three.js worlds, shaders, instanced vegetation, scroll-driven 3D or performance
  work. Contains notes and pointers; the upstream demo is not vendored here.
license: MIT
metadata:
  source: diffusionstudio/fuji-drift
  commit: main (2027-01)
---

# Fuji Drift — Three.js world, vegetation and LOD reference

Upstream: https://github.com/diffusionstudio/fuji-drift (MIT, Diffusion Studio Inc.).
It is a full game demo (~365 MB of assets), so this folder is a reference skill only.
Do not copy the app. Read the techniques and apply them to NexusCore work.

Get the source when you need to read code:

```bash
mkdir -p ~/.cache/nexuscore && git clone --depth 1 https://github.com/diffusionstudio/fuji-drift.git ~/.cache/nexuscore/fuji-drift
```

Then read `DEVELOPMENT.md`, `PRECOMPUTATION.md` and the files below under `src/`.

## Techniques worth reusing

### Terrain
- Heightfield terrain with detail normals from a separate `terrain-detail.ts` shader; colour and packed relief share UVs to stay inside the fragment sampler limit (`materials.ts`).
- Static sun: bake landscape shadows once at startup into a wide depth map plus fine depth tiles near the road (`landscapeShadow.ts`, `roadShadow.ts`). Driving and reflections reuse the baked maps.
- Baked ambient occlusion from a top-down height field: sample the horizon around each ground patch so banks, walls, trunks and rocks soften skylight near their bases (`ambientOcclusion.ts`).
- Terrain occlusion culling: skip a batch only when a ridge covers the full bounding box from the camera cell (`terrainOcclusion.ts`). Fall back to normal frustum checks outside the terrain.

### Grass and ground cover
- Precompute planting masks and height bounds on the CPU. In the vertex/fragment shader, skip bare cells in visible 8 x 8 blocks.
- GPU places each root on a terrain triangle using its world cell, so the pattern stays stable when the camera moves.
- Instanced curved blades near the camera; cheaper grass and seed heads at distance; fade small plants with dither before culling a group.
- Wind and interaction: inject shader chunks via `material.onBeforeCompile` (see `grass.ts` `brushVerge`, `fadePlants`, and `meadow.ts`). A `carSpace` matrix and `airflow` uniform advect nearby stems and loose petals in the car wake.
- Skylight/canopy shade field (`light.ts`) darkens ground under tree crowns and around roots.

### Trees
- Merge branch geometry with `mergeGeometries`; use `InstancedMesh` for repeated crowns and trunks.
- Distance blend: distant crowns blend into branches that stay in place as you approach (`treeDetail.ts`, `treeCrowns.ts`). Fine shoots and petals fade in separately.
- Shared vertex attributes with two index buffers: a near buffer and a far buffer for the same geometry, selected by camera distance (`visibility.ts` `indexLevels` / `distantIndex`). Normals and weathering stay identical.
- Leaf shader adds wind, backlighting and a soft sheen. Sun bake and reflections use the simpler models.

### Shaders and sky
- Mountains use a custom `ShaderMaterial` with atmospheric scattering (molecular and aerosol column density), ridge relief and detail textures, and explicit `textureLod` LOD for tiny distant dwellings (`mountains.ts`).
- Water: shared reflection of the ranges for lake and car; 256-pixel cube map per face for road and car, each face caches visible props (`reflectionBatches.ts`).
- Temporal reprojection and short-range contact shading share one car mask (`temporal.ts`).

### Visibility and frame budget
- Precompute bounds per road section, guardrail and retaining wall after shaping surfaces; skip out-of-view sections for the main camera and each reflection face (`visibility.ts`).
- Adaptive render scale (`resolution.ts`): cap the drawing buffer at about 2.3 million pixels and DPR at 1.65; step down to 85% / 70% when the moving average drops below 56 fps, and recover after smooth seconds.

## How to use it
1. State the scene problem: terrain, vegetation, tree LOD, water, sky or frame budget.
2. Open the matching `src/` file in the cache clone and copy the idea, not the file.
3. Keep Hilal's design rules: teal main colour, soft glow, no purple wash.
4. Measure frame time before and after. Do not claim a speedup without a measurement.
