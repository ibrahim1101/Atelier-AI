# Chat results, model retries and H3

## Start here

Use Shutdown Studio, then reopen the installed desktop shortcut. The tray close button alone can leave the old server running. Test the standalone edition on a separate PC or after quitting the installed edition.

- Open Tools & Models > Jobs and use View in Chat on an existing completed job. Studio uses the active chat or creates a jobs chat when necessary. Repeating this action should reuse the existing card. Open Job details for status, model and a live log. Existing outputs remain in Gallery.
- Use Compare / Retry on a Chat result. In the image viewer the same button is available alongside the editor. Pick the earlier file and drag the divider. Video uses two overlapping players with shared play and sync controls. Audio and GLBs use two independent players or viewers. Gallery details also offer Compare. PNG, JPEG, WebP and common video formats depend on WebView decoding.
- Open Alerts for up to 80 events from this session. Turn desktop previews off to keep only in-app alerts. Windows notification settings can suppress tray balloons. Browser notification permission is separate. The desktop bridge verifies origin. Keep private content out of preview text.
- In Chat open + > Generation settings > Rescan installed models. Visible Chat also checks for inventory changes approximately once a minute. New compatible files must be in configured model categories and visible to ComfyUI. Open + > Continuity & review > Video direction to prepare a draft without starting a render.

## Tests that spend compute

1. Start a single image generation. With an active Chat click Animate, Upscale or 3D. Watch the new card in that conversation and check its status, details, cancellation and completed result. Reopen the chat and verify the result still appears.
2. Retry a Z-Image result with an installed SDXL checkpoint. The action submits one alternative only after confirmation by the generation button. Compare the result to its source. Seeds are reused where recorded. Cross-architecture seeds do not guarantee matching composition.
3. On a masked edit, compare against the input or use Retry the original before this edit to switch the original model. Masks require a compatible editing workflow. Arbitrary graphs, audio, missing recipes and unsupported model families can offer comparison only.
4. For H3, choose Balanced to use the compatible first-frame 8-step LoRA when present. Quality requests 20 base steps. Compare at a fixed seed. Vertical or 9:16 selects 544 by 960 for Chat H3. Default landscape is 960 by 544. Frame counts round up on the 17k+5 grid at 24 fps. Ten seconds becomes 243 frames. Long direct FL2VA requests retain Studio's continuation behavior.
5. To test identity-driven video, install compatible Ref2VA safetensors in diffusion_models and ensure ComfyUI provides MiniMaxH3ReferenceToVideo, the H3 vision-language encoder and both VAEs. Select Classic, H3 Ref2V, one image or one saved identity with a face photo, and at most 15 seconds. Keep appearance, movement, framing and timeline directions separate. The reference route uses a single image and 20 base steps. The first-frame turbo LoRA is excluded. Explicit first-frame animation still uses FL2VA.

## Design and limitations

The supplied AiSeek JSON is an editor export with reference conditioning, optional loaders, extra LoRAs and a separate interpolation branch. The supplied HTML contains examples of explicit subject binding, framing, action beats and continuity constraints. Both were inspected as data. Nothing was executed, installed or bundled from either file. At the initial audit the local shared model inventory contained FL2VA W6A8 and its 8-step LoRA. Ref2VA, Singularity and the facial-realism LoRA were absent. The native adapter avoids third-party node dependencies in that graph. GGUF, RIFE, additional style LoRAs and multi-reference video are outside this adapter. See the [ComfyUI H3 workflow guide](https://github.com/Comfy-Org/docs/blob/main/tutorials/video/minimax/minimax-h3.mdx).

New job buttons send X-Studio-Chat. studio/api.py scopes the request and studio/core.py writes the linked assistant row in the same transaction as enqueue. Chat sends keep the existing router message plus a replay recipe. Completed results also resolve via results.json for deduplicated assets. Jobs launched independently without a chat can be attached through Jobs. Nested Director and pipeline internals retain their own parent controls. web/activity.js provides alerts, details, model selection, comparison and inventory refresh. Output lists use loaded assets plus retrieved chat results. Old jobs without saved prompts may have no alternate model choices.

Keep the existing Auto model route. studio/local_models.py recognizes additional H3, Wan and TRELLIS naming variants. studio/character_bridge.py adds Ref2VA and face-adapter matching. studio/comfyui.py selects available native TRELLIS components. Installed custom nodes and model variants can have different schemas. Runtime preflight and manual tests remain important. Automatic discovery cannot infer arbitrary custom model wiring.

Verification used isolated temporary databases with scheduling disabled, mocked model inventories, JavaScript fixtures, syntax checks and release archive inspection. No running UI, GPU generation, real notifications or live model tests were used.

## Singularity V2 update

Installed separately in the shared Models directory from Hugging Face. The installer checks byte length and LFS SHA256 before renaming partial files.

- WarmBloodAban/Minimax-h3_Singularity, Ref2VA V2 pruned INT8, d7637c2c35cd30facd9e93778c491f6d82f91c4a441aecbdb4c384a62a5f3d9f
- lightx2v/Minimax-h3-Turbo, Ref2V four-step BF16, 5b9ab5ade15d0775676d01a907268a69a1468dc6033b3b0d3ded5502f3ebb84c
- prithivMLmods/MiniMax-H3-Facial-Realism-CloseUp, cp2000, df2e588dee147f58d6344910ec758c50d2696761afe2294a0887235336a3d83a

In Chat select Video and Classic with one reference, then choose Singularity V2 or ask Auto for a reference video. One shot up to 15 seconds. Euler with beta schedule. Fast targets 640 by 384 and four steps, Balanced 960 by 544 and ten. Quality skips Turbo and uses twenty. Portrait keywords can add Facial Realism. Disabling LoRAs skips both adapters and uses twenty steps. Silent or no audio removes the audio decoder and stream. This differs from AiSeek's larger resolution and uses the installed video VAE. The checkpoint exceeds 16 GB. ComfyUI memory offload is required. No RTX 5080 render or visual quality result is claimed.
