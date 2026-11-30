# Repair a rigid item in an existing GIF

Use this route for a local material correction when the chosen animation already has the desired motion. Keep the original character PNG, the reviewed parent GIF, its corresponding native PNGs, and its review record. Save the correction in a new directory. The existing generation history remains the source of its provenance and cost.

## Register the part and protect the motion

1. Isolate the specified material from the original artwork at native scale. Define both ends and the measurement axis on the source. For a hammer head measured across its handle, fit the visible wooden shaft and measure the extent of the iron along the unit normal to that shaft. Keep the same definition and alpha threshold throughout.
2. Fit the attachment and save the measurement axis on each parent pose before placing the replacement. Rotate and translate the same source artwork with unit scale. Mirroring the isolated piece can accommodate an opposite-facing reference. Keep the handedness of that transform throughout the cycle. Preserve the hand, free-arm swing and body placement of the chosen animation.
3. Remove residual pixels from the old part. When it crosses a garment, use the visible garment edges to restore just the newly exposed area. Save the local intervention mask and the transformed material mask separately. Inspect the joint and both sides of the silhouette at native resolution over light and dark backgrounds.
4. Use a consistent mapping of material colors across poses. Quantizing each pose separately can change the color of a rigid object even when its size is constant. At playback speed check both supports and the free wrist relative to the pelvis at the end and beginning of the cycle.

## Measure the exported pixels

For a unit normal `n`, the visible support length is `max(p · n) − min(p · n)` over material pixel centers. For this verifier, source coverage uses alpha at least 128. A rectangular bounding box includes empty corners when a part rotates. When an item overlaps opaque clothing, alpha alone includes both materials.

Decode the actual GIF at native size. Recover the material mask using its visible colors inside a local region. When the garment shares those colors, also compare with the same region of the restored, quantized background with the part hidden. The recovered GIF pixels must agree with the transformed material mask. Retain the unrounded length for each frame and evaluate at the requested precision. If an alternate fit to the original handle changes a tenth-pixel result, report the sensitivity separately. Measure before and after encoding. A continuous transform by itself cannot establish the raster result.

## Verify and export the derivative

Use the bundled Python runtime with Pillow. The calls below run locally. The public command checks each input hash and requires a fresh, artifact-bound visual review.

```powershell
& $pythonExe -B scripts/local_rigid_edit_review.py verify --evidence $evidencePath
& $pythonExe -B scripts/local_rigid_edit_review.py verify --evidence $evidencePath --review $reviewPath
& $pythonExe -B scripts/local_rigid_edit_review.py export --evidence $evidencePath --review $reviewPath --output-dir $deliveryPath
```

The evidence uses schema `local_rigid_edit_candidate_v1`. File references contain `path` and `sha256`. Use the actual input frame count and loop setting. This verifier supports 2–16 frames with a uniform delay of 20–1000 ms in 10 ms steps. For a GIF with variable delays, preserve its original timing and report that a variable-delay review is still needed.

| Evidence | Fields |
|---|---|
| Animation | `parent_context`, `parent_gif`, `candidate_gif`, `frame_count`, `frame_ms`, `loop`, ordered `frames` |
| `reference` | Original `source`, native `source_box`, `metal_mask_png`, unit `normal`, optional isolated `piece_png` |
| Each pose | `frame`, `parent_png`, `corrected_png`, `mask_png` for the intervention, `head_mask_png` for the material, `normal`, `head_roi`, `head_colors`, optional `underlay_png` cropped to that region |

For a replacement taken from the original, supply `piece_png` and a `rigid_map` for every pose. Its `linear` 2×2 matrix and `offset` map original crop pixel centers to delivery-canvas pixel centers. The verifier rerenders the isolated piece and checks that its binary mask matches the measured GIF material, with unit scale and consistent reflection.

Outside the intervention compare each format to its own parent. The corrected PNG retains its native pixels and the corrected GIF retains its parent's decoded colors. Inside the edit compare the visible PNG colors and binary transparency to the GIF. Review the original texture, the actual grip, nearby clothing, and motion in every frame. Keep the original parent review intact.

The first verification returns the current evidence and artifact digests. Bind them to a `local_rigid_edit_review_v1` report with the visual checks, source observation and one finding per frame. The complete field names and a runnable fixture are in [the verifier's tests](../scripts/test_local_rigid_edit_review.py). A passing review yields `LOCAL_EDIT_READY_FOR_DELIVERY`. The export rechecks the evidence and records the provenance of the new version.
