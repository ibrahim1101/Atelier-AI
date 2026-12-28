# Run with the configured Kimodo interpreter. Intermediate BVH stays in the job folder.
import sys
import subprocess
from pathlib import Path
import numpy as np

repo, blender, script, src, dst = sys.argv[1:]
sys.path.insert(0, repo)
with np.load(src, allow_pickle=False) as motion:
    rotations = motion['local_rot_mats']
    roots = motion['root_positions']
    if rotations.shape[1:] != (77,3,3) or roots.shape != (len(rotations),3) or not len(roots):
        raise ValueError('FBX export requires Kimodo SOMA 77 local rotations and root positions.')
    if not (np.isfinite(rotations).all() and np.isfinite(roots).all()):
        raise ValueError('Invalid motion coordinates.')
import torch
from kimodo.exports.bvh import save_motion_bvh
from kimodo.skeleton.definitions import SOMASkeleton77

bvh = Path.cwd()/'motion.bvh'
save_motion_bvh(bvh, torch.from_numpy(rotations), torch.from_numpy(roots),
                skeleton=SOMASkeleton77(), fps=30, standard_tpose=True)
subprocess.run([blender, '--background', '--factory-startup', '--python-exit-code','1',
                '--python', script, '--', str(bvh), dst, 'kimodo_cm'], check=True,
               creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
if not Path(dst).is_file():
    raise RuntimeError('Blender produced no FBX. Check the job log.')
