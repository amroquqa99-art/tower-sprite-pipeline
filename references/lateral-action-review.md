# Lateral action review

Use this workflow for a new side-facing walk, run or attack. The user supplies a PNG, action and direction. Keep their timing, source canvas and stated budget. The agent prepares the following evidence outside the installed skill.

## Source and route

Inspect the original at a useful scale. Choose two visible lengths that can be compared at like angles, such as skull width and forearm plate width. Describe which limb holds the weapon or how each accessory attaches. For a bare-handed or unarmed creature, record the visible limbs. Choose one attack justified by the image when the user requests a generic attack. A specified bite, thrust or descending swing takes precedence.

Example agent input for `generate --subject-file <file>` on a sword attack

```json
{
  "anatomy": "biped",
  "equipment": "The near hand holds the sword at its hilt; the opposite forearm carries the round shield.",
  "scale_anchors": ["skull width", "sword blade length"],
  "attack_method": "One descending sword swing, loading through the knees and torso, then recovering behind the shield."
}
```

Use `quadruped` for a four-legged character. Omit `attack_method` during locomotion. For a genuinely different body plan, describe the observed anatomy with `{"anatomy":"other","description":"..."}` to use the existing generic route. Review the anatomy from each reference. Horizontal flipping can swap the weapon hand or conceal an asymmetry.

Before the first lateral video request, compare the facing of the supplied PNG with the requested direction. If they differ, look for a target-facing pose in the existing references or saved video. Check its anatomy, markings, equipment hand and two scale anchors against the supplied PNG at a common canvas size. When selecting the input for a new trial, prefer a verified target-facing pose and declare the same input for both arms before sealing. Keep the original PNG for final likeness and scale checks. For a target already bound to its source hash, preserve that input and use an alternative view only for purposes covered by its contract.

When preparing a new view of a character carrying a rigid tool or weapon at a fixed grip, measure the distance from the centre of the gripping hand to a recognizable point on the item, along with a dimension of the item itself. Give the guide generator both lengths at source scale, their ratio and the markings on each arm. Choose a pose that shows which hand is free. Check both lengths in the resulting PNG at comparable angles. If a difference persists beyond the uncertainty of the visible edges, correct the guide before sealing the video request. Record original-to-guide and guide-to-animation measurements separately. For a deliberate change of grip, check the hand position for the corresponding phase.

If a hand rests on the belt in the guide and the action calls for a free swing, describe its release from that initial pose. Inspect the empty wrist and the opposite foot at both contacts and at the loop boundary. When only a rigid accessory fails in an otherwise usable walk, retain the sampled cycle for a [local equipment repair](local-rigid-equipment.md) if requested.

Production `auto` retains its established routes. Supply source observations for these three actions on new automatic and explicit video requests. For the candidate arm of an authorized trial, select `--strategy video` for all three. The H3 video carries the motion. For an explicit sheet request the same observations can guide its poses. A resumed historical manifest uses its sealed contract.

## Select and review frames

### Measured equipment

For a biped walking or running with one hand occupied, add `free_arm` to the subject observations when the free arm matters to the request. Identify its anatomical side and a visible marking. Name the gripping hand and its marking in `equipment`. When a rigid dimension must match in **every** frame, add `equipment_span` to the biped or quadruped action profile. Record the actual part, axis and target at delivery scale. A fixed-point string preserves the requested precision, including trailing zeros.

```json
{
  "anatomy": "biped",
  "equipment": "The right hand below the copper forearm brace holds the wooden handle.",
  "free_arm": "The empty left hand belongs to the arm with the copper shoulder cap.",
  "scale_anchors": ["nose to ear", "outer belt buckle width", "iron head across the handle"],
  "equipment_span": {"part": "iron hammer head", "axis": "perpendicular to the wooden handle", "target_px": "159.5"}
}
```

Before paying for cleanup, trace the hand and the attachment through both supports. The `visible_equipment_span` observation covers every selected source index. For `free_arm_swing`, include both loaded supports and the first and last selected indices. When the limb covers one end, inspect nearby phases and other complete strides in the same clip. Choose one complete stride with opposing contacts and a coherent return. A span across several repeated contacts can make individually plausible poses play out of order. If the required swing hides the part on each usable stride, record which poses and ends are hidden.

For a final pass with either field, supply ordered `equipment_frames` in the artifact-bound visual review. For example, one frame could be `{"frame":1,"span_px":[159.46,159.48],"grip":"confirmed","free_wrist_xy":[-84,32]}`. With `equipment_span`, give the lower and upper plausible projections on the stated axis from the **decoded GIF**. Both must round to the target at its requested precision. A fully recovered raster mask with a fixed axis can give equal bounds. A hidden endpoint or unresolved material boundary gives `span_px: null`. A raw video projected to a larger canvas rarely establishes tenths of a pixel by itself.

With `free_arm`, give wrist coordinates relative to the pelvis in delivery pixels (right and down positive), or `null` while hidden. Mark the original grip as `confirmed` where it is visible and `occluded` where continuity is inferred. An unintended hand switch or an item reversing on the shaft calls for rejection. Check the swing and grip visually at the two opposing supports and across the seam. The validator checks coverage and horizontal wrist travel. The reviewer judges the gait and ownership. For an attack that calls for a grip transfer, describe the intended hand at each phase under the attack's equipment check.

### Checking equipped locomotion

On a walk or run, follow the gripping hand relative to its rigid item and the empty wrist relative to the pelvis. Compare both supports and the last-to-first step. Record visible material, the axis and measurement precision for that source and viewing angle. When the wrist passes behind the torso, identify when it reappears. In the [approved guardian walk](../examples/quarry-guardian/approved.gif) the copper-braced right hand keeps the hammer and the left hand swings back behind the body. The recorded native iron-head measurement is 159.5 px in each frame to the nearest tenth on the axis perpendicular to the handle. [Equipment measurement method](local-rigid-equipment.md) · [Public gallery](../examples/README.md)

### Raw clip

When the facade reports `RAW_REVIEW_REQUIRED`, play the raw clip, examine the numbered preview pages and inspect the proposed selection grid with the source. Indices start at zero on the 24 fps analysis timeline. Review the same limb through occlusions, torso involvement, orientation, grip and the two scale references. For a loop watch the transition back to its first frame. For a one-shot inspect its anticipation, single impact and recovery. Judge natural vertical bounce and foreshortening at comparable poses.

Before cleanup, inspect the furthest windup and impact. Track a point on the torso and check the margin beyond each end of the silhouette in both poses. Compare the exposed length of a rigid feature from attachment to tip against a nearby source anchor at a similar angle, including frames where an adjacent joint opens. For a held item, trace each gripping and free hand from the source through the windup and impact. Follow any grip change specified by the user.

Choose the complete stride or strike visible in the clip. If an image-to-video reference faces the opposite direction, find a complete cycle or a full preparation, impact and recovery after the turn, all facing the requested side. Reject the raw clip before cleanup if that sequence is absent. For an authorized retry, prefer an available reference already facing the requested side after checking its anatomy, grip and original body scale. Preserve hand ownership and character size when choosing the reference. An automatic flip can reverse an asymmetric grip.

When `raw_review.edge_contact_hints` is present, inspect each reported border at its first and last index and during the interval. The numbers use the same 24 fps timeline. Uniform backgrounds make these hints easier to measure. A low-contrast tip can escape detection. Confirm clipping in the original frames before recording a defect or skipping cleanup.

When a tail, hoof or weapon tip approaches an edge during a repeatable action, inspect it at native video resolution even if the preview shows no alert. If two selections preserve the same supports, cadence and loop closure, measure the smallest visible gap from the tip to the border in each selection and prefer the one with more clearance. Record both sets of indices, their minimum margins and the last-to-first check before cleanup. A near miss alone does not establish clipping.

When a paw, hoof or foot appears to land and lift again during its swing, step through the neighboring source frames. Follow that same limb from toe-off to weight-bearing contact and check which other limb supports the body. If a nearby frame shows the intended passing pose, substitute it in the selection and replay all poses at game cadence, including the loop seam. Record the old and new indices before releasing cleanup. If the extra contact still reads in every complete stride, record it as a raw-motion defect.

If the current grid misses an event, extract a new selection offline. The indices below illustrate the command and belong to a specific clip. Read the new grid before approving it.

```powershell
& $pythonExe -B scripts/generic_sprite_workflow.py select-frames --run-manifest $manifest --indices 24 26 30 33 36 40 42 46
& $pythonExe -B scripts/generic_sprite_workflow.py inspect --run-manifest $manifest
& $pythonExe -B scripts/generic_sprite_workflow.py review-raw --run-manifest $manifest --review-file $observations
```

If a frame selected after cleanup needs a local matte, compare its fine silhouette with the adjacent poses on dark and light backgrounds at native size. Inspect the PNG and the decoded GIF. Hair, bristles and equipment tips can reveal a change in edge color or softness during playback.

For a looping walk or run, `select-frames --run-manifest $manifest --stride-contacts 79 89 99` uses three observed contacts on the 24 fps preview. Supply the first loaded support, its opposite, and the next occurrence of the first. The example yields `79 81 84 86 89 91 94 96`. The closing contact belongs to the next cycle. The review is bound to all three contacts. Use the first two as the load phases in the review. With a declared free arm, inspect the wrist at the closing contact too. Play the seam at game cadence. Use explicit indices when a different sample is needed to retain a short action event or a visible equipment edge.

Build the review from the current `raw_review` object. Copy its `target_sha256` to bind it to this clip and selection. For a pass, record all phase IDs in chronological order with their actual source indices, all check IDs with concrete observations and the named anchors. Each check takes `{"status":"pass","frames":[24,36],"notes":"specific observation from those source frames"}`. Use the anchor names as keys under `anchors`, each with its own observation. A pass record has `target_sha256`, `decision`, `phases`, `checks` and `anchors`.

With enough output frames, include each key phase in the selected grid. A two-frame walk or run must represent both loaded supports. A two-frame strike must include its impact and either preparation or recovery. Observe the complete action in the raw clip even when the requested export has few frames. The agent supplies the observations. The facade verifies their linkage, chronology and coverage. The final PNG sequence and GIF receive a separate visual review at game cadence.

If the raw motion itself fails, use `decision: reject` and record the failed check IDs with `status: fail`, frame indices and the specific defect. A run with weak automatic cycle scores can still be inspected and resampled before deciding. Reject clipping in a required phase, a camera zoom, a changing rigid-feature scale or an unintended hand joining the grip. A complete silhouette with background fringe or a horizontal offset can proceed to alpha cleanup or X-only alignment after raw approval.

After `RAW_APPROVED`, continue with `resume`. Carry the original scale-anchor names into the final review of the transparent, aligned delivery. After `RAW_REJECTED`, keep the retained clip. For a directed revision copy the exact `raw_motion:...` defect and `raw_review.review_evidence` into the structured correction. In its `plan`, name the clipped extremity and phase, the two source landmarks that bound the growing feature, or the hand that should stay free, as applicable. Preserve the parts of the action that passed. The default allows two primary attempts in total within the shared task cap. Repeated raw defects close that strategy across runs of the same target.

New profiled videos using the source canvas seal `video_scale_policy=source_video_projection_v1`. When the sampled grid and cleaned PNG have identical dimensions and square cells, assembly restores one camera scale for all frames by dividing the original PNG's long side by the cell side. It preserves relative Y and uses one shared viewport. If the visible motion cannot fit at that scale, assembly reports `CELL_CLIPPED`. Check `normalization.video_scale` in the QA report. An unavailable or incompatible grid records the reason for using the previous fit. Compare the named anatomical lengths against the original PNG even when camera geometry matches.

Repeating an identical video request returns its existing manifest. If the new limit differs from that run's sealed authorization, `EXISTING_RUN_AUTHORIZATION_MISMATCH` points to the existing work for offline inspection. Honor the newly stated limit when determining whether any paid continuation is eligible.

## Extending and qualifying an action

Define ordered visible phases for each supported body plan, action-specific checks and loop or one-shot behavior. Exercise the same criteria in prompting, extraction and review. Existing idle, hit, death and fly inputs remain on their current routes.

Compare the previous automatic route and its candidate on matching new sources, both directions and both anatomies, with the same frame count, cadence and attempt limits. Blind the reviewer to the arm. Record first-attempt approvals, primary retries, conditional cleanups, local reselections, unresolved targets, conservative reservations and verified charges separately. Promote an action only after comparable or better fidelity in all four cells. A higher cost calls for an observable visual improvement within the authorized cap. Keep comparison outputs and the previous skill snapshot outside the installed skill.
