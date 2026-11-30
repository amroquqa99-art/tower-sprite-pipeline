# Coverage and known limits

The 30 November 2026 release adds camera-relative views, action-specific review, walking turns, local clip composition and public examples. The evidence below distinguishes what the planner can express from what someone has actually seen in motion.

| Area | Evidence in this release | Open question |
| --- | --- | --- |
| Walk and attack | The planner and tests cover both sides, front, back and four three-quarter views. A single request creates one clip. | Every new character and angle needs a visual review. |
| Run | The planner preserves details such as “de manera salvaje” and accepts left and right. Asking for a frontal run returns `NEEDS_INPUT`. | A depth-running profile and broader equipped-run trials remain open. |
| Walking turns and chains | Eight side-to-depth or depth-to-side transitions, two compatible guide poses, clip timing and local composition are covered by tests. | A seamless join for a particular character still depends on the two poses around the join. |
| Raw motion and opaque sheets | The workflow records evidence before paid cleanup. Existing video can be sampled again. Artifact-bound reviews check the selected phases and landmarks. | A numeric signal alone cannot establish handedness, impact or a convincing gait. |
| Local repairs | There are workflows for rigid equipment and bounded appearance repairs. Review compares protected pixels, source style and the existing motion. | A flattened grip, hidden limb or foreshortened weapon can require an angle-specific reference. |
| Gallery | Four reviewed MIT clips ship with their exact native GIFs and lossless sheets. The two walks include their source PNGs and right-facing guides. The game-size previews rebuild offline. | They demonstrate the exporter. A provider success rate needs separate trials. |

## What has been seen in motion

The earlier four-character exercise recorded 11 approved deliveries out of 12. The golem run was the unresolved case in that exercise. Later development reviews included the zombie's side walk and turn, front walk and attack, plus the back-walk loop and the wolf's frontal bite as game-size review cases. These observations describe individual clips. The gallery publishes the two approved right walks, the zombie's frontal sword attack with its local face correction, and the wolf's frontal bite. Other development assets and run history stay outside the public copy.

Record user acceptance separately from a technical review. To decide whether a route improves quality or cost, include unresolved attempts, the same source and timing for both arms, and verified charges separately from reserved budget. No general first-attempt success rate or cost per approved delivery has been established. [Comparison protocol](../references/lateral-action-review.md) · [Next evaluations](../ROADMAP.md)

## Route and runtime details

Automatic side walks use video. Front, back and three-quarter walks and attacks use video and a reviewed angle-specific guide on the automatic route. Walking turns bind start and end guides. Lateral runs and attacks retain the automatic sheet route. An explicit `--strategy video` selects the candidate video workflow for these lateral trials. Existing jobs resume against their saved contract. [Workflow](../references/generic-sprite-sheet-workflow.md) · [Guides and sequences](../references/directional-views.md)

A technical pass leaves an export pending visual review. Play loops across the seam at game size and attacks through recovery. Engine integration, a new paid generation and Linux/macOS installation remain outside the checks for this publication. Legacy reconstruction and provider-specific experiments have additional inputs and runtime requirements. [Validation](VALIDATION.md)
