"""Blender headless converter: BVH animation -> Unreal-ready FBX (Z-up, 30 fps).

Usage:
  blender --background --python tools/blender_retarget.py -- <input.bvh> <output.fbx>
"""
import sys
from pathlib import Path

try:
    import bpy
except ImportError:
    raise SystemExit('Run this script inside Blender: blender --background --python tools/blender_retarget.py -- <in.bvh> <out.fbx>')

argv = sys.argv
if '--' not in argv or len(argv) < argv.index('--') + 3:
    raise SystemExit('Expected: -- <input.bvh> <output.fbx>')

src = Path(argv[argv.index('--') + 1]).resolve()
dst = Path(argv[argv.index('--') + 2]).resolve()
if not src.is_file():
    raise SystemExit(f'Missing input file: {src}')

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.context.scene.render.fps = 30

ext = src.suffix.lower()
if ext == '.bvh':
    kimodo = argv[-1]=='kimodo_cm'
    bpy.ops.import_anim.bvh(filepath=str(src), global_scale=0.01 if kimodo else 1.0,
                            use_fps_scale=True, update_scene_duration=True)
    if kimodo:
        frames = next(int(line.split(':')[1]) for line in src.read_text().splitlines() if line.startswith('Frames:'))
        bpy.context.scene.frame_start = 1
        bpy.context.scene.frame_end = frames
elif ext == '.fbx':
    bpy.ops.import_scene.fbx(filepath=str(src))
else:
    raise SystemExit(f'Unsupported input format for Blender export: {ext} (supported: .bvh, .fbx)')

dst.parent.mkdir(parents=True, exist_ok=True)
bpy.ops.export_scene.fbx(
    filepath=str(dst),
    use_selection=False,
    axis_forward='-Y',
    axis_up='Z',
    apply_unit_scale=True,
    apply_scale_options='FBX_SCALE_ALL',
    bake_anim=True,
    bake_anim_use_all_bones=True,
    bake_anim_use_nla_strips=False,
    bake_anim_use_all_actions=False,
    add_leaf_bones=False,
)
print(f'Exported Unreal-ready FBX: {dst}')
