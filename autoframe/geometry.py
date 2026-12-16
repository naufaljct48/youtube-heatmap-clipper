# Adapted from AutoClip 8801281, MIT. See LICENSE-AutoClip.txt.
"""Crop window geometry, cut-frame alignment, and FFmpeg layout filter generation."""

from __future__ import annotations

from typing import Any

MIN_JUMP = 0.12
_EDGE_TOUCH = 0.02  # a box this close to the frame border is cut off by the source, not a full head
CUT_EDGE = 0.006  # seconds; a track start rounded to 0.01 s can land up to 5 ms after its cut frame


def window_fraction(source_w: int, source_h: int, out_w: int, out_h: int) -> float:
    """Width of the crop window as a fraction of the source width, for a cover-scaled crop."""
    scale = max(out_w / source_w, out_h / source_h)
    return min(1.0, out_w / (source_w * scale))


def crop_x_for_center(center_x: float, fraction: float) -> float:
    """crop filter uses x=(iw-ow)*crop_x; place the window so `center_x` (0..1) sits in its middle."""
    if fraction >= 1:
        return 0.5
    return max(0.0, min(1.0, (center_x - fraction / 2) / (1 - fraction)))


def crop_x_for_subject(center_x: float, width: float, fraction: float) -> float:
    """Place the window on a face box.

    A box that sits inside the frame uses the same position as `crop_x_for_center`. A box that
    touches the left or right border is a head the source already sliced. The portrait window
    then shifts inward by about one face width (capped at half the window) so the inward side
    of the head and shoulder stays inside. The sliver already on the frame border may fall
    outside. A box that touches both borders, or that is wider than the window, keeps the
    plain centre; the caller fits when the face itself cannot fit.
    """
    if fraction >= 1 or width <= 1e-6:
        return crop_x_for_center(center_x, fraction)
    left = center_x - width / 2
    right = center_x + width / 2
    touches_left = left <= _EDGE_TOUCH
    touches_right = right >= 1 - _EDGE_TOUCH
    if touches_left == touches_right:
        return crop_x_for_center(center_x, fraction)
    pad = min(width, fraction / 2)
    if touches_left:
        need_left, need_right = center_x, min(1.0, right + pad)
    else:
        need_left, need_right = max(0.0, left - pad), center_x
    if need_right - need_left > fraction + 1e-6:
        return crop_x_for_center(center_x, fraction)
    return crop_x_for_center((need_left + need_right) / 2, fraction)


def merge_points(
    points: list[dict[str, Any]], min_jump: float = MIN_JUMP
) -> list[dict[str, Any]]:
    """Drop points that do not change anything visible (same mode, near-identical position)."""
    merged: list[dict[str, Any]] = []
    for point in points:
        last = merged[-1] if merged else None
        if (
            last
            and last["mode"] == point["mode"]
            and (
                point["mode"] == "fit"
                or abs(last["crop_x"] - point["crop_x"]) < min_jump
            )
        ):
            continue
        merged.append(point)
    return merged
