# Character identities and painted edits

Use **Shutdown Studio** and reopen the updated desktop app. Closing the window may only hide it. Finish any current jobs first.

## Check the controls without rendering

1. Open a new Chat. Paste or drop a clear front-facing JPG or PNG. Wait for the thumbnail and **Save identity**. For multiple views, add one or two more centered photos of the same person. Use close crops with just one face per photo.
2. Click **Save identity**. Give the character a distinctive name. Start at 0.72 and optionally describe permanent features. Save and check the character chip. The photos leave the attachment tray and the typed draft should stay. Do not press Send.
3. Open **Characters → Edit identity**. Check the name, photos and strength. You can also start here via **New identity**. Removing a photo from a profile leaves its file in the Studio library. **Test Portrait** starts a job, so skip it for this check.
4. Start a fresh Chat and paste a single picture. Click **Paint mask**. Paint a small object, adjust brush size, try Eraser, Undo, Redo and Clear. Undo Clear and click **Apply mask**. Look for **Masked edit**. Reopen **Edit mask** to check your strokes, then close with × to discard any new strokes. **Remove mask** should leave the original picture in place.
5. Stop here for zero inference. Uploading photos stores them locally. The brush is draft-only and the mask file uploads on Send. Changing chat or reloading discards the draft.

## Optional generation checks you control

Set batch to one, disable upscale, and leave the model on Auto. Each Send below requests a render.

- **Identity** — Choose **Characters → Generate in Chat** or **+ → Character Lock**. Do not reattach the same photo. Try “Standing on a railway platform, daylight, waist-up framing.” Check for the Identity chip with the right photo count and strength. For comparison, try a different background or outfit. Compare the face, hair and distinguishing features. A new scene can change the likeness. If the composition copies the portrait, reduce face strength slightly. If the likeness drifts, try a clearer reference before increasing strength.
- **Brush** — Start a separate Chat. Attach one photo, paint the target area, apply, and type the desired change, for example “Make the jacket dark green.” No special keyword is needed. Check for **Masked edit**, then compare outside the painted area. Avoid a separate pose attachment. The edit uses Qwen with the attached original, independently of a saved face.
- **If anything fails** — Record the selected mode, model, chips, prompt, seed, and job log. A missing photo can be replaced under **Edit identity**. A missing face adapter requires the SDXL Plus Face weights. If both new buttons are missing, fully exit the prior process and reopen the updated build.

This feature targets still images. It uses face references at generation time. It does not train a model or guarantee exact identity across different poses.
