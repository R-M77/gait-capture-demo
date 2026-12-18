"""Pair camera exposures with motion samples on a common trigger clock."""

import argparse
from bisect import bisect_left
import csv
import json
from pathlib import Path
import sys
from gait import state


def match_frames(frame_ticks, motion_ticks, tolerance):
    """Return (frame tick, nearest motion index or None); earlier wins a tie.

    Both sequences must use the same time unit and trigger origin.
    """
    if tolerance < 0:
        raise ValueError("tolerance must be nonnegative")
    if any(a >= b for a, b in zip(motion_ticks, motion_ticks[1:])):
        raise ValueError("motion timestamps must increase strictly")
    for tick in frame_ticks:
        i = bisect_left(motion_ticks, tick)
        neighbors = [j for j in (i - 1, i) if 0 <= j < len(motion_ticks)]
        closest = min(
            neighbors, key=lambda j: abs(motion_ticks[j] - tick), default=None
        )
        if closest is not None and abs(motion_ticks[closest] - tick) > tolerance:
            closest = None
        yield tick, closest


def example(stream):
    # Integer microseconds avoid float comparisons at exposure boundaries.
    # One synthetic second is stretched to 1.8 seconds in the presentation.
    ticks = list(range(0, 1_000_000, 10_000))
    exposures = range(0, 1_000_000, 250_000)
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(["camera_us", "motion_us", "offset_us", "knee_flexion_deg"])
    for frame, i in match_frames(exposures, ticks, 5_000):
        sample = ticks[i]
        writer.writerow(
            [frame, sample, sample - frame, f"{state(sample/1_000_000)['near'][1]:.2f}"]
        )


def read_ticks(path, column):
    ticks = []
    with path.open(encoding="utf-8-sig", newline="") as source:
        reader = csv.reader(source, strict=True)
        header = next(reader, [])
        if header.count(column) != 1:
            raise ValueError(f"expected one {column} column")
        index = header.index(column)
        for row in reader:
            if not row:
                continue
            if len(row) != len(header):
                raise ValueError(f"{column} CSV line {reader.line_num}: wrong number of fields")
            try:
                ticks.append(int(row[index]))
            except ValueError as error:
                raise ValueError(
                    f"{column} CSV line {reader.line_num}: expected integer microseconds"
                ) from error
    return ticks


def coverage(pairs, motion_ticks, tolerance):
    """Count camera rows separately from the motion samples they use."""
    matched = missing = 0
    first_missing = peak = None
    used = set()
    for row, (frame, index) in enumerate(pairs, 1):
        if index is None:
            missing += 1
            if first_missing is None:
                first_missing = row
        else:
            matched += 1
            used.add(index)
            offset = abs(motion_ticks[index] - frame)
            if peak is None or offset > peak:
                peak = offset
    if not matched and not missing:
        raise ValueError("coverage requires at least one camera row")
    return {
        "tolerance_us": tolerance,
        "matched_frames": matched,
        "unmatched_frames": missing,
        "first_unmatched_row": first_missing,
        "distinct_motion_samples": len(used),
        "max_abs_offset_us": peak,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command")
    for name, help_text in (
        ("align", "write one CSV row per camera exposure"),
        ("check", "summarize coverage as JSON and exit 1 for unmatched exposures"),
    ):
        command = commands.add_parser(name, help=help_text)
        command.add_argument("camera_csv", type=Path, help="CSV with a camera_us column")
        command.add_argument("motion_csv", type=Path, help="CSV with a motion_us column")
        command.add_argument("--tolerance-us", required=True, type=int, help="maximum distance in microseconds")
        command.set_defaults(subparser=command)
    args = parser.parse_args(argv)
    if args.command is None:
        example(sys.stdout)
        return 0

    try:
        camera_ticks = read_ticks(args.camera_csv, "camera_us")
        motion_ticks = read_ticks(args.motion_csv, "motion_us")
        matches = match_frames(camera_ticks, motion_ticks, args.tolerance_us)
        if args.command == "check":
            report = coverage(matches, motion_ticks, args.tolerance_us)
        else:
            pairs = list(matches)
    except (OSError, ValueError, csv.Error) as error:
        args.subparser.error(str(error))

    if args.command == "check":
        print(json.dumps(report))
        return 1 if report["unmatched_frames"] else 0

    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(["camera_us", "motion_us", "offset_us"])
    for frame, index in pairs:
        if index is None:
            writer.writerow([frame, None, None])
        else:
            motion = motion_ticks[index]
            writer.writerow([frame, motion, motion - frame])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
