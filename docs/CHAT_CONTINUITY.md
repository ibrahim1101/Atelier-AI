# Chat continuity, review and local edits

## First launch and no-render checks

Finish existing work. Use Shutdown Studio, then reopen the desktop shortcut. The health build should read continuity-review-2. Start ComfyUI through Studio for the optional H3 extensions. An already running standalone ComfyUI does not pick up the new node path until restarted. No need to open Director.

- Open Chat → +. Select an H3 mode. Look for the mode chip. Choose Classic to remove it.
- Type details in Image review, check the total-attempt cap chip, then clear the text to switch it off. This setting stays in the current chat until cleared or the chat changes. It also applies to edits opened from an image.
- Open an existing Chat image. Wheel or use + and − to zoom, click the percentage to fit, drag with Pan. Select Brush or Circle and mark a region. Undo, redo and erase work in source coordinates. Close without pressing Apply edit to avoid a job.
- For an existing video or audio result choose Edit range. Scrub, mark start and end, and pick an action. Blur uses a fixed screen rectangle for video. Drag on the video to set it. Closing without Save edit makes no changes.

## When you decide to render

Use one job at a time. For a car chase choose Video → Auto model → + → H3 video → Motion continuity. Describe the direction of travel and camera position. For example, request one 12-second rear tracking shot. Check the job log for motion guides, duration errors, possible cuts or freezes. Each continuation reuses 39 frames of latent context. Bridge anchors suits a stable shot of 15 seconds or more. It generates equally long anchor clips with a shared seed, then fills gaps using both adjoining takes. Shorter requests use motion continuation. A saved character's first photo can supply the opening frame when no other picture is attached. This is not an identity guarantee.

Low-res preview requests 608 × 352 at 8 steps without Turbo. Up to 40 seconds are attempted together. Longer requests use linked low-resolution takes. A full 40-second pass may exceed available memory. Try a shorter duration first. Refine only after approving the preview. 720p and 1080p use the installed H3 3D latent upscaler, 3.5-second sampling windows with 1 second overlap, 3-second decode windows and the saved audio. Refinement is a separate GPU job. Preserve ComfyUI/output/StudioH3 and Studio data/jobs for repair, resume or refinement. Repair regenerates the selected section and dependent transitions. For motion continuation this includes subsequent sections. Resume uses completed takes, not partially sampled steps. No automatic scene repair. Classic retains the older pipeline.

For images use one JPG/PNG or a saved identity and batch 1. Enter only what must survive, for example “dark hair with red streaks, silver jacket buttons”. The main prompt describes what should change. Use a cap of 1 to check a single candidate or 2 for at most one retry. A local Ollama vision model must advertise vision support. A pass requires both preserved details and the requested change. Failure or uncertain review stops publication. See Log for reasons. Review is visual estimation and can misjudge details. Temporary files and job candidate folders can still contain rejected candidates. The next attempt uses a new seed, reviewer feedback and stronger SDXL reference weighting when likeness failed.

Time-range edits run FFmpeg only. Extract, mute or adjust volume for the selected interval, or blur a fixed rectangle. Results are new files. No tracking, generative video repainting or music composition is provided.

## Integration notes

Source modules are studio/continuity.py, studio/reference_review.py, studio/range_edit.py, web/continuity.js and web/identity.js. The portable ComfyUI launcher reads data/h3-extension/paths.yaml. Preserve this separate directory when moving Studio. Node packages and their licenses are under data/h3-extension/nodes. No global ComfyUI installation files were modified.

- [OBVPM Timeline](https://github.com/chanon/comfyui-obvpm-timeline/tree/068a97b4786daef8d67277fe323297fb86d54a3f) GPLv3, for H3 sidecars, motion pins and overlapping refinement.
- [H3 latent upscaler](https://github.com/LBH-123-AI/Comfyui_Minimax_h3_latent_Upscaler/tree/f34cadb19f10fee7e36091b690cac39b4eb40573) MIT, for 3D upscale.

Only offline logic and syntax were checked. No model, live node loader, native window or generated content was exercised. Tool compatibility, memory requirements and output quality need user verification.


## Second tutorial review

User-supplied 12:19 video, I can't believe these AI tools are FREE & LOCAL #1. These are observations and future options, not additional installs.

- 00:33 and 02:05. H3 Image and H3 Character Sheet Designer are the strongest fit for reusable identity. Keep a front view, a three-quarter view and a separate clothing reference. Compare against the real original before approving new angles. Avoid using a whole grid as one face.
- 02:35 and 03:44. TRELLIS Studio for 3D and ZenTrainer for LoRAs. Validate the existing 3D path first. For training, use approved varied originals, avoiding repeated generations with drift.
- 05:45. PAN2 describes ordered events before video synthesis. Consider one action per time interval and fixed subject/camera constraints without requiring Director.
- 06:53 onward. Volumetric capture and 360-degree scene tools are a separate 3D investigation.
- 11:04 to 11:33. Paint a Plate demonstrates a drawn guide for replacing an arm in footage. Extending the image brush to this needs time-varying masks, tracking, consistent video inpainting and compositing. Current video blur is fixed in screen coordinates.
