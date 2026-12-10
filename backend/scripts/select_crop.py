"""Proposes a fixed square crop for a talking-head recording from landmarks.

Samples frames across the video (FFmpeg applies the camera rotation), detects
the 68-point face landmarks on each sample with face_alignment (CPU, on a
downscaled copy), and chooses one square crop so that the median jaw width
maps to ``--target-face-width`` pixels in the ``--out-size`` output and the
face centre sits at ``--face-y`` of the crop height. Writes a JSON proposal
with the FFmpeg filter string used by an experiment's prepare step, plus
preview images.
"""

import argparse
import json
import subprocess
import tempfile
from pathlib import Path


def choose_crop(
    measurements,
    frame_w,
    frame_h,
    target_face_width=250,
    out_size=512,
    face_y=0.55,
    min_size=512,
):
    """Chooses one square crop that frames the median face of all samples.

    Args:
        measurements: (cx, cy, jaw_width) per sampled frame, in source pixels.
        frame_w: Width of the source frame.
        frame_h: Height of the source frame.
        target_face_width: Jaw width wanted in the output, in pixels.
        out_size: Side of the output the crop is scaled to.
        face_y: Height of the face centre in the crop, as a fraction.
        min_size: Smallest crop side, unless the frame is smaller.

    Returns:
        A dict with the crop's ``x``, ``y`` and ``size``, the median
        ``face_center`` and the median ``jaw_width``.

    Raises:
        ValueError: ``measurements`` is empty.
    """
    if not measurements:
        raise ValueError("no face measurements")
    xs = sorted(m[0] for m in measurements)
    ys = sorted(m[1] for m in measurements)
    ws = sorted(m[2] for m in measurements)
    cx, cy, jaw = xs[len(xs) // 2], ys[len(ys) // 2], ws[len(ws) // 2]
    size = round(jaw * out_size / target_face_width)
    size = max(min_size, min(size, frame_w, frame_h))
    x = round(cx - size / 2)
    y = round(cy - face_y * size)
    x = max(0, min(x, frame_w - size))
    y = max(0, min(y, frame_h - size))
    return {
        "x": x,
        "y": y,
        "size": size,
        "face_center": [cx, cy],
        "jaw_width": jaw,
    }


def measure(image_rgb, fa, scale: float) -> list[float] | None:
    """Returns [cx, cy, jaw_width] of the first face found, or None.

    Landmarks are found on a copy downscaled by ``scale`` and mapped back to
    full-size pixels.
    """
    import cv2

    small = cv2.resize(
        image_rgb,
        None,
        fx=1 / scale,
        fy=1 / scale,
        interpolation=cv2.INTER_AREA,
    )
    preds = fa.get_landmarks(small)
    if not preds:
        return None
    lms = preds[0][:, :2] * scale
    return [
        float(lms[:, 0].mean()),
        float(lms[:, 1].mean()),
        float(lms[16, 0] - lms[0, 0]),
    ]


def main() -> None:
    """Measures the face in sampled frames and writes the crop proposal."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--samples", type=int, default=8)
    parser.add_argument("--target-face-width", type=float, default=250.0)
    parser.add_argument("--out-size", type=int, default=512)
    parser.add_argument("--face-y", type=float, default=0.55)
    parser.add_argument("--detect-scale", type=float, default=4.0)
    parser.add_argument(
        "--output",
        type=Path,
        required=True,
        help="JSON proposal; previews go next to it",
    )
    args = parser.parse_args()
    import cv2
    import face_alignment

    duration = float(
        subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                str(args.source),
            ],
            text=True,
        )
    )
    times = [
        3 + (duration - 6) * i / (args.samples - 1) for i in range(args.samples)
    ]
    fa = face_alignment.FaceAlignment(
        face_alignment.LandmarksType.TWO_D, flip_input=False, device="cpu"
    )
    measurements, frames = [], []
    with tempfile.TemporaryDirectory() as tmp:
        for t in times:
            path = Path(tmp) / f"{t:.2f}.png"
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-y",
                    "-ss",
                    f"{t:.3f}",
                    "-i",
                    str(args.source),
                    "-frames:v",
                    "1",
                    str(path),
                ],
                check=True,
            )
            bgr = cv2.imread(str(path))
            m = measure(
                cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB), fa, args.detect_scale
            )
            if m:
                measurements.append(m)
                frames.append((t, bgr))
    h, w = frames[0][1].shape[:2]
    crop = choose_crop(
        measurements, w, h, args.target_face_width, args.out_size, args.face_y
    )
    crop.update(
        frame_width=w,
        frame_height=h,
        samples_seconds=[round(t, 2) for t in times],
        faces_found=len(measurements),
        measurements=measurements,
        filter=f"crop={crop['size']}:{crop['size']}:{crop['x']}:{crop['y']},"
        f"scale={args.out_size}:{args.out_size}:flags=lanczos,fps=25,setsar=1",
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(crop, indent=2) + "\n")
    previews = []
    for _, bgr in frames[:: max(1, len(frames) // 4)][:4]:
        c = bgr[
            crop["y"] : crop["y"] + crop["size"],
            crop["x"] : crop["x"] + crop["size"],
        ]
        previews.append(
            cv2.resize(
                c, (args.out_size, args.out_size), interpolation=cv2.INTER_AREA
            )
        )
    import numpy as np

    cv2.imwrite(
        str(args.output.with_suffix(".preview.jpg")),
        np.concatenate(previews, axis=1),
        [cv2.IMWRITE_JPEG_QUALITY, 85],
    )
    print(
        json.dumps(
            {
                k: crop[k]
                for k in [
                    "x",
                    "y",
                    "size",
                    "jaw_width",
                    "faces_found",
                    "filter",
                ]
            }
        )
    )


if __name__ == "__main__":
    main()
