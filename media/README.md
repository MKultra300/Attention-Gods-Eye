# Dallas eclipse • illustrated review cuts

Five silent, 37-second, vertical films share seven beats. The language codes are `en`, `ko`, `vi`, `ja` and `hi`. Each bundle includes an H.264/MP4 film at 720 × 1280 and 24 fps, its one-second frame as a JPEG, a synchronized WebVTT transcript and a UTF-8 JSON script. Captions are visible in the film. Enabling the separate VTT as an overlay will duplicate them.

The contact sheet in [cuts.jpg](cuts.jpg) shows one frame from every beat, with rows ordered by the language codes above. [cuts.json](cuts.json) records the frame positions, full render times, movie sizes and digests.

These are review drafts. They have no narration or soundtrack. A competent speaker of each language still needs to check phrasing, timing, accuracy, naturalness, hook, payoff and readability. Pronunciation and audio balance cannot be checked until there is a recording. No editorial or publication authorization is implied by technical checks.

## Illustrations and provenance

All scenes are procedural drawings in `render.py`. A seeded noise field supplies the star field, cloud texture, lunar terrain and solar streamers. The skyline and approximate Texas outline are drawn with primitives. The map, celestial sizes, speed and low sky placement are explanatory illustrations. Do not rely on them for contact times, exact track boundaries or observed weather. The central eclipse claim is supported separately in `../evidence/story.json`.

The scripts, adaptations and illustrations were generated for this project with no external clips, photography, samples or music. The renderer uses system Noto Sans, Noto Sans CJK and Noto Sans Devanagari under the SIL Open Font License. Font files are not redistributed. These notes identify inputs and do not substitute for legal or editorial review.

## Reproduce and check

Use Python 3.12 with `media/requirements.txt`, Pillow with libraqm, system fonts as above under `/usr/share/fonts`, and FFmpeg with ffprobe, libx264 and SSIM. The reference run used Debian FFmpeg 7.1.5. From the project root, render to a fresh output directory to leave the pinned cuts unchanged.

```sh
python media/render.py en ko vi ja hi --out .runtime/alternate
python media/render.py en --sheet --out .runtime/alternate
python media/check.py
```

The checks read the saved releases in `media/`. They fully decode the video with errors treated as failures, compare one frame per cue to expected caption glyphs, verify thumbnail agreement, check timing and reject script drift. They include deliberately broken ratios, reversed wording, duplicate captions, a swapped cover and missing caption pixels. A fixed candidate digest catches edits and triggers re-review. It does not evaluate factual accuracy or translation quality by itself.

To develop another language individually, create its JSON script using the common seven cue boundaries, supply all translated diagram labels, choose a correctly shaped font in `typeface`, and render just its language code to an alternate directory. Confirm fit, line breaks, factual qualifiers and expected reading speed with a reviewer before adding a new candidate reference. Do not change any active bundle or the control-plane language list as part of a preview.

## Matched local benchmark

`python media/benchmark.py` replaces `media/benchmark.json` with a fresh local run. The 20 paired cases are five 37-second language cuts of the same story at four preview profiles. Each pair uses the same decoded YUV420p frames with 8 or 12 fps at 270 × 480 or 360 × 640. The two FFmpeg libx264 configurations share CRF 18, two encoder threads and MP4 fast start. Pair order alternates. The baseline is `veryfast` and the candidate is `ultrafast`. The recorded hardware, input and output hashes, SSIM against the raw reference, bytes, CPU seconds and wall time are in the result. The shared CPU can be busy with other local jobs. Percentiles use nearest rank for p95 and midpoint for median.

Preview time includes decoding, resizing and one encode. It excludes filming, authoring, generating a source edition, approval and delivery. CPU seconds and bytes measure resource use. A price per usable edition requires measured approval and delivery, billing rates and a denominator of accepted editions. These fields are unknown here. No wait, charge or failure has been imputed as zero. The profile variants do not establish performance on 20 unrelated stories, different models or production connectors.

A failed process, changed input, missing frame, incompatible stream, SSIM below 0.95, SSIM drop over 0.02, preview over 30 seconds, CPU use over 40 seconds or output above 8 MB stops the experiment. These are local test limits. Original movie files stay read-only to the benchmark. Temporary previews are discarded. Switching presets requires no data migration. Keep the baseline if quality or compatibility regresses. Reverting the preset affects future encodes only. No distribution or remote rollback is performed.

### Recorded result

On the shared Intel Xeon Platinum 8573C with a four-CPU quota, all 40 encodes passed the local gates. The 20 inputs were four variants of each of five language editions of this one story.

| Preset | Median preview | p95 preview | Median CPU | Median output | Median SSIM |
| --- | ---: | ---: | ---: | ---: | ---: |
| veryfast | 7.66 s | 13.57 s | 13.05 s | 1.11 MB | 0.9926 |
| ultrafast | 6.76 s | 12.52 s | 10.54 s | 4.53 MB | 0.9955 |

Keep `veryfast` for this draft. The candidate saved about 0.9 seconds at the median while producing roughly four times the bytes. Neither profile has been assessed for delivery quality by human reviewers. See [benchmark.json](benchmark.json) for individual cases and exact values.
