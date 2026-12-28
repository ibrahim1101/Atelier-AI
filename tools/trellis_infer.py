"""Isolated TRELLIS image-to-3D runner invoked with TRELLIS's own Python environment."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

req = json.loads(Path(sys.argv[1]).read_text(encoding='utf8'))
image_path = Path(req['input'])
out_glb = Path(req['output'])
model_id = req.get('model') or 'microsoft/TRELLIS-image-large'
seed = int(req.get('seed', 42))

os.environ.setdefault('SPCONV_ALGO', 'native')

from PIL import Image
from trellis.pipelines import TrellisImageTo3DPipeline
from trellis.utils import postprocessing_utils

print(f'Loading TRELLIS pipeline: {model_id}', flush=True)
pipeline = TrellisImageTo3DPipeline.from_pretrained(model_id)
pipeline.cuda()

image = Image.open(image_path).convert('RGBA')
print(f'Generating 3D asset from {image_path.name} (seed={seed})...', flush=True)
outputs = pipeline.run(image, seed=seed)

out_glb.parent.mkdir(parents=True, exist_ok=True)
glb = postprocessing_utils.to_glb(
    outputs['gaussian'][0],
    outputs['mesh'][0],
    simplify=0.95,
    texture_size=1024,
)
glb.export(str(out_glb))
print(f'Saved 3D GLB: {out_glb} ({out_glb.stat().st_size:,} bytes)', flush=True)
