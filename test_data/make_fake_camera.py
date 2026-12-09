"""Convert any portrait photo (.jpg, .jpeg, .png) into a Chromium fake-webcam .y4m file.

Uses Playwright's headless Chromium canvas (no ffmpeg or Pillow required) to decode
the image and write a standard YUV4MPEG2 (I420) video stream compatible with:
    --use-fake-device-for-media-stream --use-file-for-fake-video-capture=...

Usage:
    python test_data/make_fake_camera.py path/to/headshot.jpg
"""

import argparse
import base64
from pathlib import Path

from playwright.sync_api import sync_playwright

DEFAULT_OUTPUT = Path(__file__).resolve().parent / "fake_webcam_face.y4m"


def _rgb_to_i420_frame(rgba: list[int], width: int, height: int) -> bytes:
    """Convert flat RGBA byte array into planar YUV420p (I420) frame bytes."""
    y_plane = bytearray(width * height)
    u_plane = bytearray((width // 2) * (height // 2))
    v_plane = bytearray((width // 2) * (height // 2))

    u_idx = 0
    v_idx = 0

    for row in range(height):
        row_offset = row * width
        for col in range(width):
            px = (row_offset + col) * 4
            r = rgba[px]
            g = rgba[px + 1]
            b = rgba[px + 2]

            y_val = ((66 * r + 129 * g + 25 * b + 128) >> 8) + 16
            y_plane[row_offset + col] = max(0, min(255, y_val))

            if row % 2 == 0 and col % 2 == 0:
                u_val = ((-38 * r - 74 * g + 112 * b + 128) >> 8) + 128
                v_val = ((112 * r - 94 * g - 18 * b + 128) >> 8) + 128
                u_plane[u_idx] = max(0, min(255, u_val))
                v_plane[v_idx] = max(0, min(255, v_val))
                u_idx += 1
                v_idx += 1

    return bytes(y_plane) + bytes(u_plane) + bytes(v_plane)


def convert_image_to_y4m(
    image_path: Path,
    output_path: Path = DEFAULT_OUTPUT,
    *,
    width: int = 640,
    height: int = 480,
    fps: int = 5,
    duration_seconds: int = 1,
) -> Path:
    """Render an image centered on a 640x480 canvas and write a looping .y4m stream."""
    if not image_path.exists():
        raise FileNotFoundError(f"Headshot image not found: {image_path}")
    if width % 2 != 0 or height % 2 != 0:
        raise ValueError("Width and height must be even numbers for YUV420p.")

    data_url_mime = {
        ".png": "image/png",
        ".webp": "image/webp",
    }.get(image_path.suffix.lower(), "image/jpeg")

    encoded = base64.b64encode(image_path.read_bytes()).decode("ascii")
    data_uri = f"data:{data_url_mime};base64,{encoded}"

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            rgba: list[int] = page.evaluate(
                """async ({ src, w, h }) => {
                    const img = new Image();
                    await new Promise((resolve, reject) => {
                        img.onload = resolve;
                        img.onerror = () => reject(new Error('Failed to decode image'));
                        img.src = src;
                    });
                    const canvas = document.createElement('canvas');
                    canvas.width = w;
                    canvas.height = h;
                    const ctx = canvas.getContext('2d');
                    ctx.fillStyle = '#e2e8f0';
                    ctx.fillRect(0, 0, w, h);

                    const scale = Math.min(w / img.width, h / img.height);
                    const dw = img.width * scale;
                    const dh = img.height * scale;
                    ctx.drawImage(img, (w - dw) / 2, (h - dh) / 2, dw, dh);
                    return Array.from(ctx.getImageData(0, 0, w, h).data);
                }""",
                {"src": data_uri, "w": width, "h": height},
            )
        finally:
            browser.close()

    frame_yuv = _rgb_to_i420_frame(rgba, width, height)
    total_frames = max(1, fps * duration_seconds)
    header = f"YUV4MPEG2 W{width} H{height} F{fps}:1 Ip A1:1 C420jpeg\n".encode("ascii")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("wb") as handle:
        handle.write(header)
        for _ in range(total_frames):
            handle.write(b"FRAME\n")
            handle.write(frame_yuv)

    return output_path


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Convert a headshot image (.jpg/.png) into a Chromium fake-webcam .y4m file."
    )
    parser.add_argument("image", type=Path, help="Path to a clear, front-facing headshot image")
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help=f"Output .y4m path (default: {DEFAULT_OUTPUT})",
    )
    args = parser.parse_args()

    out = convert_image_to_y4m(args.image.resolve(), args.output.resolve())
    print(f"Created fake-webcam video: {out} ({out.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
