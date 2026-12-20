# SPDX-License-Identifier: Apache-2.0

"""Recording timeline SVG for the Run Integrity report view.

Reads the trial's MCAP at evaluation time, within :data:`mcap_reader.STANDARD_CAPS`,
and emits ``recording-timeline.svg`` when a readable MCAP recording was checked.
The SVG uses only the reporter's colour names as CSS variables, with plain
fallbacks, carries ``<title>Recording over time</title>`` and an accessible
plain-text ``<desc>`` alternative, and contains no scripts or event handlers.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING
from xml.sax.saxutils import escape as xml_escape

from livingproof_evaluator_run import mcap_reader, plain

if TYPE_CHECKING:
    from livingproof_evaluator_run import recording

TIMELINE_FILENAME = "recording-timeline.svg"
TIMELINE_TITLE = "Recording over time"

# Labels for recorded trial stop reasons, matching termination.py's vocabulary.
STOP_LABELS: dict[str, str] = {
    "crossed_exit": "Reached the exit",
    "mission-done": "Reached the exit",
    "left_hallway": "Left the hallway",
    "left_world": "Left the world",
    "left-world": "Left the world",
    "time_limit": "Time limit",
    "time-limit": "Time limit",
    "non_finite_state": "Simulation broke",
    "simulation-broken": "Simulation broke",
    "verdict_settled": "Verdict settled",
    "verdict-settled": "Verdict settled",
}

_WIDTH = 760
_HEADER_HEIGHT = 54
_ROW_HEIGHT = 48
_ROW_GAP = 8
_AXIS_HEIGHT = 36
_LABEL_X = 16
_LABEL_MAX_CHARS = 24
_TRACK_X = 212
_TRACK_W = 516
_BAR_H = 14
_MAX_TICK_MESSAGES = 140
_DENSITY_BINS = 180
_MAX_BACKWARD_MARKERS = 40
_MAX_GAP_BUCKETS = 120
_MIN_GAP_PX = 6.0


@dataclass(frozen=True)
class TimelineArtifact:
    """Self-describing timeline SVG written alongside result.json."""

    filename: str
    title: str
    description: str
    svg: str


@dataclass(frozen=True)
class _Gap:
    start_ns: int
    end_ns: int
    seconds: float


@dataclass(frozen=True)
class _ChannelTimeline:
    topic: str
    ordered_times: list[int]
    gaps: list[_Gap]
    backwards: list[tuple[int, int]]


def stop_reason_label(raw_end: object, trial_termination: object) -> tuple[str, str]:
    """Return a plain display label and CSS tone variable name for how the trial stopped."""
    if isinstance(raw_end, str) and raw_end:
        if raw_end in STOP_LABELS:
            label = STOP_LABELS[raw_end]
            if label == "Reached the exit":
                return label, "--pass"
            if label == "Simulation broke":
                return label, "--fail"
            return label, "--inconclusive"
        return plain.shown(raw_end), "--muted"
    if trial_termination == "timeout":
        return "Timed out", "--inconclusive"
    if trial_termination == "crash":
        return "Trial crashed", "--fail"
    return "No stop reason recorded", "--muted"


def _format_duration(seconds: float) -> str:
    if seconds <= 0:
        return "0 s"
    if seconds < 0.1:
        return f"{seconds:.3f} s"
    if seconds < 10:
        return f"{seconds:.2f} s"
    return f"{seconds:.1f} s"


def _format_limit(limit: float) -> str:
    return f"{limit:g} s"


def _short_topic(topic: str) -> str:
    clipped = (
        topic if len(topic) <= _LABEL_MAX_CHARS else "\u2026" + topic[-(_LABEL_MAX_CHARS - 1) :]
    )
    return plain.escape(clipped)


def _tone_fallback(token: str) -> str:
    return {
        "--pass": "#1a7f37",
        "--fail": "#cf222e",
        "--inconclusive": "#9a6700",
        "--muted": "#59636e",
        "--text": "#1f2328",
        "--surface": "#ffffff",
        "--bg": "#f4f7fb",
        "--border": "#d5dee9",
    }[token]


def _color(token: str) -> str:
    return f"var({token}, {_tone_fallback(token)})"


def _x_pos(t_ns: int, start_ns: int, span_ns: int) -> float:
    if span_ns <= 0:
        return _TRACK_X + 6.0
    ratio = (t_ns - start_ns) / span_ns
    clamped = max(0.0, min(1.0, ratio))
    return _TRACK_X + clamped * _TRACK_W


def _analyze_channels(
    mcap_path: Path,
    required_channels: list[str],
    max_gap_seconds: float,
) -> tuple[int, int, list[_ChannelTimeline]] | None:
    channels = list(dict.fromkeys(required_channels))
    required_set = set(channels)
    raw_by_topic: dict[str, list[int]] = {topic: [] for topic in channels}
    last_by_topic: dict[str, int] = {}
    backwards_by_topic: dict[str, list[tuple[int, int]]] = {topic: [] for topic in channels}
    min_ns: int | None = None
    max_ns: int | None = None

    try:
        for msg in mcap_reader.messages(mcap_path, caps=mcap_reader.STANDARD_CAPS):
            t = msg.log_time
            if min_ns is None or t < min_ns:
                min_ns = t
            if max_ns is None or t > max_ns:
                max_ns = t
            if msg.topic in required_set:
                raw_by_topic[msg.topic].append(t)
                prev = last_by_topic.get(msg.topic)
                if prev is not None and t < prev:
                    backwards_by_topic[msg.topic].append((prev, t))
                last_by_topic[msg.topic] = t
    except mcap_reader.ReadError:
        return None

    if min_ns is None or max_ns is None:
        min_ns, max_ns = 0, 0

    timelines: list[_ChannelTimeline] = []
    for topic in channels:
        ordered = sorted(raw_by_topic[topic])
        gaps: list[_Gap] = []
        for idx in range(len(ordered) - 1):
            a = ordered[idx]
            b = ordered[idx + 1]
            seconds = (b - a) / 1e9
            if seconds > max_gap_seconds:
                gaps.append(_Gap(a, b, seconds))
        timelines.append(
            _ChannelTimeline(
                topic=topic,
                ordered_times=ordered,
                gaps=gaps,
                backwards=backwards_by_topic[topic],
            )
        )
    return min_ns, max_ns, timelines


def _healthy_segments(ordered: list[int], max_gap_seconds: float) -> list[tuple[int, int]]:
    if not ordered:
        return []
    segments: list[tuple[int, int]] = []
    seg_start = ordered[0]
    seg_end = ordered[0]
    for ts in ordered[1:]:
        if (ts - seg_end) / 1e9 > max_gap_seconds:
            segments.append((seg_start, seg_end))
            seg_start = ts
            seg_end = ts
        else:
            seg_end = ts
    segments.append((seg_start, seg_end))
    return segments


def _describe(
    channels: list[_ChannelTimeline],
    duration_s: float,
    limit_s: float,
    stop_label: str,
    *,
    robot_checked: bool = False,
) -> str:
    prefix = "Primary simulator recording" if robot_checked else "Recording"
    parts = [
        (
            f"{prefix} timeline across {_format_duration(duration_s)} "
            f"(stop: {stop_label}). Allowed gap limit: {_format_limit(limit_s)}."
        )
    ]
    if robot_checked:
        parts.append("Companion robot recording was also checked by recording check.")
    for ch in channels:
        name = plain.shown(ch.topic)
        count = len(ch.ordered_times)
        if count == 0:
            parts.append(f"Channel {name}: 0 messages recorded (missing required channel).")
            continue
        issues: list[str] = []
        if ch.gaps:
            longest = max(g.seconds for g in ch.gaps)
            issues.append(
                f"{len(ch.gaps)} gap{'s' if len(ch.gaps) != 1 else ''} over the "
                f"{_format_limit(limit_s)} limit (longest {longest:.3f} s)"
            )
        if ch.backwards:
            issues.append(
                f"{len(ch.backwards)} timestamp{'s' if len(ch.backwards) != 1 else ''} "
                "went backwards"
            )
        if issues:
            parts.append(f"Channel {name}: {count} messages, {'; '.join(issues)}.")
        else:
            max_gap = (
                max((b - a) / 1e9 for a, b in zip(ch.ordered_times, ch.ordered_times[1:]))
                if count > 1
                else 0.0
            )
            parts.append(
                f"Channel {name}: {count} messages recorded cleanly (longest gap {max_gap:.3f} s)."
            )
    return plain.escape(" ".join(parts))


def _render_channel_arrivals(
    parts: list[str],
    ch: _ChannelTimeline,
    bar_y: float,
    start_ns: int,
    span_ns: int,
    max_gap_seconds: float,
) -> None:
    if not ch.ordered_times:
        parts.append(
            f'<rect x="{_TRACK_X}" y="{bar_y:.1f}" width="{_TRACK_W}" height="{_BAR_H}" '
            f'rx="4" fill="{_color("--bg")}" stroke="{_color("--fail")}" '
            'stroke-width="1.2" stroke-dasharray="4 3"/>'
        )
        cx = _TRACK_X + _TRACK_W / 2
        ty = bar_y + 10.5
        parts.append(
            f'<text x="{cx:.1f}" y="{ty:.1f}" text-anchor="middle" font-size="10.5" '
            f'font-weight="600" fill="{_color("--fail")}">No messages recorded</text>'
        )
        return

    parts.append(
        f'<rect x="{_TRACK_X}" y="{bar_y:.1f}" width="{_TRACK_W}" height="{_BAR_H}" '
        f'rx="4" fill="{_color("--bg")}" stroke="{_color("--border")}" stroke-width="1"/>'
    )

    for seg_start, seg_end in _healthy_segments(ch.ordered_times, max_gap_seconds):
        x1 = _x_pos(seg_start, start_ns, span_ns)
        x2 = _x_pos(seg_end, start_ns, span_ns)
        w = max(3.0, x2 - x1)
        if x1 + w > _TRACK_X + _TRACK_W:
            x1 = max(float(_TRACK_X), _TRACK_X + _TRACK_W - w)
        parts.append(
            f'<rect x="{x1:.1f}" y="{bar_y:.1f}" width="{w:.1f}" height="{_BAR_H}" '
            f'rx="3" fill="{_color("--pass")}" opacity="0.28"/>'
        )

    if len(ch.ordered_times) <= _MAX_TICK_MESSAGES:
        for ts in ch.ordered_times:
            tx = _x_pos(ts, start_ns, span_ns)
            tx = min(tx, _TRACK_X + _TRACK_W - 2.0)
            parts.append(
                f'<rect x="{tx:.1f}" y="{bar_y + 1:.1f}" width="2" height="{_BAR_H - 2}" '
                f'rx="1" fill="{_color("--pass")}"/>'
            )
    else:
        occupied = [False] * _DENSITY_BINS
        bin_w = _TRACK_W / _DENSITY_BINS
        if span_ns <= 0:
            occupied[0] = True
        else:
            for ts in ch.ordered_times:
                idx = int(((ts - start_ns) / span_ns) * _DENSITY_BINS)
                idx = max(0, min(_DENSITY_BINS - 1, idx))
                occupied[idx] = True
        idx = 0
        while idx < _DENSITY_BINS:
            if not occupied[idx]:
                idx += 1
                continue
            end_idx = idx
            while end_idx + 1 < _DENSITY_BINS and occupied[end_idx + 1]:
                end_idx += 1
            bx = _TRACK_X + idx * bin_w
            bw = max(2.0, (end_idx - idx + 1) * bin_w)
            parts.append(
                f'<rect x="{bx:.1f}" y="{bar_y + 2:.1f}" width="{bw:.1f}" '
                f'height="{_BAR_H - 4}" rx="2" fill="{_color("--pass")}"/>'
            )
            idx = end_idx + 1

    buckets: dict[int, tuple[float, float, int, float]] = {}
    for gap in ch.gaps:
        gx1 = _x_pos(gap.start_ns, start_ns, span_ns)
        gx2 = _x_pos(gap.end_ns, start_ns, span_ns)
        gw = max(_MIN_GAP_PX, gx2 - gx1)
        if gx2 - gx1 < _MIN_GAP_PX:
            center = (gx1 + gx2) / 2
            gx1 = max(float(_TRACK_X), min(_TRACK_X + _TRACK_W - gw, center - gw / 2))
        gx2 = min(float(_TRACK_X + _TRACK_W), gx1 + gw)
        if span_ns <= 0:
            bucket = 0
        else:
            ratio = (gap.start_ns - start_ns) / span_ns
            bucket = max(0, min(_MAX_GAP_BUCKETS - 1, int(ratio * _MAX_GAP_BUCKETS)))
        prev = buckets.get(bucket)
        if prev is None:
            buckets[bucket] = (gx1, gx2, 1, gap.seconds)
        else:
            buckets[bucket] = (
                min(prev[0], gx1),
                max(prev[1], gx2),
                prev[2] + 1,
                max(prev[3], gap.seconds),
            )

    merged: list[tuple[float, float, int, float]] = []
    for bucket in sorted(buckets):
        gx1, gx2, gap_count, longest = buckets[bucket]
        if merged and gx1 <= merged[-1][1] and len(merged) >= _MAX_GAP_BUCKETS:
            p1, p2, pc, pl = merged[-1]
            merged[-1] = (p1, max(p2, gx2), pc + gap_count, max(pl, longest))
        else:
            merged.append((gx1, gx2, gap_count, longest))

    for gx1, gx2, gap_count, longest in merged[:_MAX_GAP_BUCKETS]:
        gw = max(_MIN_GAP_PX, gx2 - gx1)
        if gap_count == 1:
            tip_text = f"Gap of {longest:.3f} s (limit {_format_limit(max_gap_seconds)})"
        else:
            tip_text = (
                f"{gap_count} gaps in this interval "
                f"(longest {longest:.3f} s, limit {_format_limit(max_gap_seconds)})"
            )
        tip = xml_escape(tip_text)
        parts.append(
            f'<rect x="{gx1:.1f}" y="{bar_y - 2:.1f}" width="{gw:.1f}" height="{_BAR_H + 4}" '
            f'rx="2" fill="{_color("--fail")}" opacity="0.24" stroke="{_color("--fail")}" '
            f'stroke-width="1.5"><title>{tip}</title></rect>'
        )

    drawn_backwards = 0
    seen_px: set[int] = set()
    for _prev_ns, curr_ns in ch.backwards:
        bx = _x_pos(curr_ns, start_ns, span_ns)
        bucket = round(bx)
        if bucket in seen_px:
            continue
        seen_px.add(bucket)
        if drawn_backwards >= _MAX_BACKWARD_MARKERS:
            break
        drawn_backwards += 1
        cy = bar_y + _BAR_H / 2
        pts = f"{bx - 5:.1f},{cy:.1f} {bx:.1f},{cy - 5:.1f} {bx + 5:.1f},{cy:.1f} {bx:.1f},{cy + 5:.1f}"
        parts.append(
            f'<polygon points="{pts}" fill="{_color("--fail")}" stroke="{_color("--surface")}" '
            'stroke-width="1"><title>Timestamp went backwards</title></polygon>'
        )


def _render_svg(
    channels: list[_ChannelTimeline],
    start_ns: int,
    end_ns: int,
    max_gap_seconds: float,
    stop_label: str,
    stop_tone: str,
    description: str,
) -> str:
    span_ns = max(0, end_ns - start_ns)
    duration_s = span_ns / 1e9
    total_rows_h = len(channels) * _ROW_HEIGHT + max(0, len(channels) - 1) * _ROW_GAP
    height = _HEADER_HEIGHT + total_rows_h + _AXIS_HEIGHT
    tracks_top = _HEADER_HEIGHT + 8
    axis_y = _HEADER_HEIGHT + total_rows_h + 6

    parts: list[str] = [
        (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {_WIDTH} {height}" '
            f'width="{_WIDTH}" height="{height}" role="img" '
            'aria-labelledby="recording-timeline-title recording-timeline-desc" '
            'font-family="system-ui, sans-serif">'
        ),
        f'<title id="recording-timeline-title">{xml_escape(TIMELINE_TITLE)}</title>',
        f'<desc id="recording-timeline-desc">{xml_escape(description)}</desc>',
        (
            f'<rect x="0" y="0" width="{_WIDTH}" height="{height}" rx="10" '
            f'fill="{_color("--surface")}" stroke="{_color("--border")}" stroke-width="1"/>'
        ),
    ]

    # Header summary and legend.
    header_text = (
        f"Limit: {_format_limit(max_gap_seconds)}   \u00b7   "
        f"Duration: {_format_duration(duration_s)}"
    )
    parts.append(
        f'<text x="{_LABEL_X}" y="26" font-size="12.5" font-weight="600" '
        f'fill="{_color("--text")}">{xml_escape(header_text)}</text>'
    )
    legend_y = 26
    legend_items = [
        (_TRACK_X + 185, _color("--pass"), "Messages", "rect"),
        (_TRACK_X + 275, _color("--fail"), "Gap > limit", "rect"),
        (_TRACK_X + 370, _color("--fail"), "Backwards", "diamond"),
        (_TRACK_X + 462, _color(stop_tone), "Stop", "line"),
    ]
    for lx, lcolor, llabel, shape in legend_items:
        if shape == "rect":
            parts.append(
                f'<rect x="{lx}" y="{legend_y - 9}" width="10" height="10" rx="2" fill="{lcolor}"/>'
            )
        elif shape == "diamond":
            cx = lx + 5
            cy = legend_y - 4
            pts = f"{cx - 5},{cy} {cx},{cy - 5} {cx + 5},{cy} {cx},{cy + 5}"
            parts.append(f'<polygon points="{pts}" fill="{lcolor}"/>')
        else:
            parts.append(
                f'<line x1="{lx + 4}" y1="{legend_y - 10}" x2="{lx + 4}" y2="{legend_y + 1}" '
                f'stroke="{lcolor}" stroke-width="2" stroke-dasharray="2 2"/>'
            )
        parts.append(
            f'<text x="{lx + 14}" y="{legend_y}" font-size="11" '
            f'fill="{_color("--muted")}">{xml_escape(llabel)}</text>'
        )

    parts.append(
        f'<line x1="{_LABEL_X}" y1="{_HEADER_HEIGHT - 8}" x2="{_WIDTH - _LABEL_X}" '
        f'y2="{_HEADER_HEIGHT - 8}" stroke="{_color("--border")}" stroke-width="1"/>'
    )

    for idx, ch in enumerate(channels):
        row_y = _HEADER_HEIGHT + idx * (_ROW_HEIGHT + _ROW_GAP)
        bar_y = row_y + 12.0
        safe_topic = plain.shown(ch.topic)
        display_topic = _short_topic(ch.topic)
        count = len(ch.ordered_times)
        if count == 0:
            sub = "0 msgs \u00b7 missing"
            sub_color = _color("--fail")
        elif ch.gaps or ch.backwards:
            flags: list[str] = []
            if ch.gaps:
                flags.append(f"{len(ch.gaps)} gap{'s' if len(ch.gaps) != 1 else ''}")
            if ch.backwards:
                flags.append(f"{len(ch.backwards)} backwards")
            sub = f"{count} msgs \u00b7 {', '.join(flags)}"
            sub_color = _color("--fail")
        else:
            sub = f"{count} msg{'s' if count != 1 else ''}"
            sub_color = _color("--muted")

        parts.append(
            f'<text x="{_LABEL_X}" y="{row_y + 18}" font-size="12.5" font-weight="600" '
            f'fill="{_color("--text")}"><title>{xml_escape(safe_topic)}</title>'
            f"{xml_escape(display_topic)}</text>"
        )
        parts.append(
            f'<text x="{_LABEL_X}" y="{row_y + 34}" font-size="11" '
            f'fill="{sub_color}">{xml_escape(sub)}</text>'
        )
        _render_channel_arrivals(parts, ch, bar_y, start_ns, span_ns, max_gap_seconds)

    # Stop marker at the end of the trial.
    stop_x = _TRACK_X + _TRACK_W
    parts.append(
        f'<line x1="{stop_x}" y1="{tracks_top - 4}" x2="{stop_x}" y2="{axis_y}" '
        f'stroke="{_color(stop_tone)}" stroke-width="2" stroke-dasharray="4 3"/>'
    )

    # Time axis and ticks.
    parts.append(
        f'<line x1="{_TRACK_X}" y1="{axis_y}" x2="{stop_x}" y2="{axis_y}" '
        f'stroke="{_color("--border")}" stroke-width="1"/>'
    )
    if duration_s > 0:
        mid_x = _TRACK_X + _TRACK_W / 2
        ticks = [
            (_TRACK_X, "start", "0 s"),
            (mid_x, "middle", _format_duration(duration_s / 2)),
        ]
    else:
        ticks = [(_TRACK_X, "start", "0 s")]
    for tx, anchor, tlabel in ticks:
        parts.append(
            f'<line x1="{tx:.1f}" y1="{axis_y - 3}" x2="{tx:.1f}" y2="{axis_y + 4}" '
            f'stroke="{_color("--border")}" stroke-width="1"/>'
        )
        parts.append(
            f'<text x="{tx:.1f}" y="{axis_y + 16}" text-anchor="{anchor}" font-size="11" '
            f'fill="{_color("--muted")}">{xml_escape(tlabel)}</text>'
        )

    stop_caption = f"{_format_duration(duration_s)} \u00b7 Stop: {stop_label}"
    parts.append(
        f'<text x="{stop_x}" y="{axis_y + 16}" text-anchor="end" font-size="11" '
        f'font-weight="600" fill="{_color(stop_tone)}">{xml_escape(stop_caption)}</text>'
    )
    parts.append("</svg>")
    return "\n".join(parts) + "\n"


def build_recording_timeline(
    read: recording.MediaRead | None,
    recording_outcome: recording.Outcome,
    raw_end: object = None,
    trial_termination: object = None,
) -> TimelineArtifact | None:
    """Build ``recording-timeline.svg`` when a readable MCAP recording was checked."""
    if not recording_outcome.applicable or read is None or read.listed is None:
        return None
    listed = read.listed
    mcap_path = listed.path
    inspection = listed.inspection
    if (
        mcap_path is None
        or inspection is None
        or inspection.cap_exceeded
        or not mcap_path.is_file()
    ):
        return None
    required = list(recording_outcome.required_channels or [])
    limits = recording_outcome.limits or {}
    limit = limits.get("max_gap_seconds")
    if not required or not isinstance(limit, (int, float)) or limit <= 0:
        return None

    analyzed = _analyze_channels(mcap_path, required, float(limit))
    if analyzed is None:
        return None
    start_ns, end_ns, channels = analyzed
    duration_s = max(0.0, (end_ns - start_ns) / 1e9)
    stop_label, stop_tone = stop_reason_label(raw_end, trial_termination)
    description = _describe(
        channels,
        duration_s,
        float(limit),
        stop_label,
        robot_checked=listed.robot,
    )
    svg = _render_svg(channels, start_ns, end_ns, float(limit), stop_label, stop_tone, description)
    return TimelineArtifact(
        filename=TIMELINE_FILENAME,
        title=TIMELINE_TITLE,
        description=description,
        svg=svg,
    )
