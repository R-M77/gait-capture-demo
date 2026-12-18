# Synchronized gait capture

![A synthetic walker, four camera exposures and a trace of the foreground knee angle](figures/gait-capture.svg)

This example uses synthetic poses and timestamps to match camera frames with motion samples from the same instant in a stride. It illustrates a synchronization problem from a fall-detection study in an elder care home. The clinical capture software, resident recordings and fall-detection model are outside this release.

## Run it

Python 3.9 or later is sufficient. From the repository root run

```sh
python sync.py
python render.py
python -m unittest -v
```

[Download the source ZIP](https://github.com/R-M77/gait-capture-demo/archive/refs/heads/main.zip) or clone the repository. The [MIT license](LICENSE) covers the code, synthetic examples, and generated diagrams.

## Use the timing example

[`sync.py`](sync.py) pairs each camera exposure with the nearest motion sample after both clocks have been expressed relative to the same hardware trigger. It reports a missing match when the nearest sample falls outside the tolerance. Equal-distance ties select the earlier sample. Independent device clocks need calibration before using this function.

```python
from sync import match_frames

# Common trigger at zero. All timestamps and the tolerance are microseconds.
list(match_frames([0, 9_900, 20_100], [0, 10_000], tolerance=500))
# [(0, 0), (9900, 1), (20100, None)]   Each pair gives the frame time and motion index.
```

Running the script prints four illustrative camera exposures against a synthetic 100 Hz signal. Redirect stdout to save the CSV. These rates and the plotted joint angle are choices for the demonstration. The original project's sensor rates and placement are not specified here.

### Align timestamp CSVs

Use `align` to check your own camera and sensor logs. Start with these two
synthetic CSVs to see how the output represents ties and missing samples.

```sh
python sync.py align examples/camera.synthetic.csv examples/motion.synthetic.csv --tolerance-us 5000
```

```csv
camera_us,motion_us,offset_us
100,0,-100
9900,10000,100
15000,10000,-5000
30000,,
40200,40000,-200
```

Use UTF-8 CSVs with a `camera_us` column in the first file and a strictly
increasing `motion_us` column in the second. Additional columns are allowed.
Convert both timestamp columns to integer microseconds from a shared trigger
before running the command. Run it once per camera to keep each stream separate.

The output retains every camera timestamp in input order. The signed offset is
the motion timestamp minus the camera timestamp. Matches at the tolerance
boundary are accepted, and the earlier motion sample wins a tie. Blank motion
and offset cells mark a missing match. A motion sample can match multiple frames.
Malformed inputs exit with status 2 before writing a report.

### Check coverage before processing a batch

Use `check` to stop a batch when any camera exposure lacks a motion sample
within tolerance. It uses the same matching rules as `align` and writes a
JSON summary without the raw timestamps or extra CSV columns.

```sh
python sync.py check examples/camera.synthetic.csv examples/motion.synthetic.csv --tolerance-us 5000
```

The synthetic example intentionally exits **1**. The fourth exposure falls
in a gap. Four other exposures match, but two share the same motion sample.

```json
{
  "tolerance_us": 5000,
  "matched_frames": 4,
  "unmatched_frames": 1,
  "first_unmatched_row": 4,
  "distinct_motion_samples": 3,
  "max_abs_offset_us": 5000
}
```

The first unmatched row counts camera data rows starting at 1, skipping
the header and empty lines. The maximum absolute offset covers matches
only and is `null` if none matched.

| Exit | Meaning |
| --- | --- |
| 0 | Every supplied camera row matched. The first unmatched row is `null`. |
| 1 | At least one row missed, including when the motion CSV has only a header. |
| 2 | Invalid input or no camera rows. No JSON is written. |

Use `align` to inspect individual offsets. A passing check only covers the
frames present in the camera log. It cannot detect omitted exposures,
calibrate independent clocks or establish that a tolerance suits your hardware.

## How the stride was checked

[`gait.py`](gait.py) solves a two-link leg in side view. The supporting sole stays on the ground for the first 60% of the cycle. The legs alternate half a cycle apart. The knee bends during loading, extends during stance, bends to about 62° in swing, and extends again before the next heel strike. The silhouette, camera samples, and knee trace all use this function. Four thumbnails sample a one-second synthetic stride at quarter intervals. Playback stretches the stride to 1.8 seconds for inspection.

The phase and peak were chosen against published walking measurements. Table 1 reports a mean stance duration of 60.7% at a comfortable walking speed. Figure 1 describes a representative swing-phase knee peak of about 60°. These are reference landmarks for ordinary level walking. The illustration does not estimate individual gait, identify a fall, or establish clinical accuracy. [Walking kinematics study, Table 1 and Figure 1](https://pmc.ncbi.nlm.nih.gov/articles/PMC1866234/)

[`test_gait.py`](test_gait.py) checks stance contact, swing clearance, joint geometry, left/right timing, knee-angle landmarks, frame timing, trace values, and reproducibility of all four SVGs. It also checks timestamp ties, missing samples, and out-of-tolerance frames. All checks run on synthetic inputs.
