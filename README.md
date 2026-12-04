# OldhamLab

OldhamLab is an offline-first constant-velocity shaft-misalignment coupling math studio and 3D-printable mechanism kit.  It is built around one exact kinematic fact:

```text
theta_out(t) = theta_in(t)
```

A classic Oldham coupling does not average or approximate the speed of two misaligned parallel shafts.  In the ideal model it transmits the same angular position and the same angular velocity, while the floating center disk pays for the misalignment with two perpendicular sliding motions.

## What is in the kit

- `index.html`, `styles.css`, `src/oldham-math.js`, and `src/app.js`: a dependency-free interactive canvas studio.
- `cad/generate_oldham.py`: a pure Python standard-library parametric CAD generator.
- `cad/oldham_hub_pair.stl`: two identical flanged hubs laid flat, each with a centered diametral tongue and a hand-turn knurled collar.
- `cad/oldham_center_disk.stl`: two captive split center-disk halves laid flat with grooves upward, plus four shear alignment pins.  Flip the lower half during assembly to form orthogonal 0 degree and 90 degree opposite-face grooves.
- `cad/oldham_offset_stand.stl`: a flat-base stand with two parallel V bearing cradles offset by exactly e = 6.0 mm horizontally.  The cradle bottoms sit 34 mm above the bed, which puts both shaft axes at 38.24 mm.
- `cad/dimensions.json`: machine-readable geometry, kinematics, clearances, print settings, triangle counts, byte counts, and signed volumes.
- `tests/test_suite.py`: a pure Python `unittest` verification suite, including a real headless-Chrome smoke test.
- `INSTRUCTABLES_WORKSHEET.md`: a student-authored prompt worksheet with explicit real-photo placeholders.

Everything runs locally.  There is no package manager requirement, no JavaScript dependency, no CDN, no analytics beacon, and no server-side application.

## Exact mathematics

Let the input shaft axis be `(0, 0)` and the output shaft axis be `(e, 0)` in the transverse plane.  If the input tongue angle is `theta`, sliding constraint coincidence gives

```text
x_c = e cos^2(theta)
y_c = e sin(theta) cos(theta)
```

for the center `(x_c, y_c)` of the floating disk.  Therefore

```text
(x_c - e/2)^2 + y_c^2 = (e/2)^2
x_c = e/2 + (e/2) cos(2 theta)
y_c =       (e/2) sin(2 theta)
```

The center disk center moves around a circle of radius `e/2` at angular frequency `2*omega`.  For the nominal CAD design, `e = 6.0 mm`, so the orbit radius is exactly `3.0 mm`.

The two sliding coordinates are

```text
s_input  = e cos(theta)
s_output = e sin(theta)
```

At shaft angular rate `omega`, the sliding velocities are

```text
ds_input/dt  = -e omega sin(theta)
ds_output/dt = +e omega cos(theta)
```

so the sliding velocity amplitude is `e * omega` in each joint.  The output angle remains exactly the input angle: `theta_out(t) = theta_in(t)`.

## Nominal CAD dimensions

Every value below is a CAD nominal.  Nothing has been printed or measured.  The geometry was checked digitally against the STL files, and printed parts will differ with printer, filament, and calibration.

- Nominal disk and hub-flange OD: `52.0 mm`
- Parallel shaft offset: `e = 6.0 mm`
- Tongue width: `6.0 mm`
- Groove width: `6.6 mm`
- Tongue-to-groove clearance: `+0.30 mm` per side
- Tongue length: `36.0 mm`
- Effective groove length at the groove sidewalls: `51.579 mm` (a true diametral strip open through both circular perimeter ends)
- Minimum dynamic tongue end clearance at full sliding travel: `1.790 mm` measured to the groove sidewalls
- Minimum tongue corner-to-rim margin at full sliding travel: `1.813 mm` (the shortest distance from a tongue end corner to the 26 mm disk rim)
- Tongue height: `3.8 mm`
- Groove depth: `4.0 mm`
- Axial clearance above tongue: `0.2 mm`
- Nominal axle diameter: `6.0 mm`
- Axle bore ideal inscribed diameter: `6.25 mm`
- Axle diametral clearance: `+0.25 mm` (radial gap `+0.125 mm` per side)
- Hand-turn knurled collar diameter: `40.0 mm` before shallow print-friendly transition to the flange
- Axle bore polygon: 96 sides with inscribed-bore compensation
- Offset range in the studio: `0` to `7.8 mm`.  A tongue end corner reaches the disk rim at `7.83 mm`, so the slider stops one 0.1 mm step short of that limit.
- Stand clearance: the center disk center orbits `3.0 mm` below the shaft axis at its lowest pose and its rim still clears the stand base top by `4.24 mm`.  The hub flanges clear it by `7.24 mm`.  The required minimum is `4.0 mm`.
- Shaft axis height above the bed: `38.24 mm`, from the 34 mm cradle bottom plus the 4.24 mm rise of a 6 mm shaft seated in the 90 degree V cradle.

The bore is polygonal because the STL format is faceted.  The generator uses inscribed-bore compensation: polygon vertices are placed slightly outside the ideal circle so the flats of the 96-sided polygon preserve the intended inscribed diameter.

## Print orientation and zero-support design

All STL files are already arranged as flat print plates.

- Hub pair: print with the back face on the bed and tongues upward.  The blind axle socket terminates in a 45 degree cone rather than a flat blind roof.
- Center disk: print both split halves with grooves upward, plus four small alignment pins in the center gap.  This split design has zero blind overhangs.  Each groove is a genuine diametral strip open at both ends of the 52 mm disk.  Four blind alignment sockets per half open on the flat backs and terminate in 45 degree cones.
- Offset stand: print flat.  Both V cradles open upward.

The four alignment pins touch the bed on small chamfered pads, so a brim helps them as much as the hub collars and disk halves.

Suggested settings are recorded in `cad/dimensions.json`: 0.2 mm layers, 4 walls, 5 top layers, 4 bottom layers, 25 percent infill, no support.  These are educational mechanism parts, not load-rated machine components.

## Build and verify

From this directory:

```text
python3 cad/generate_oldham.py
python3 -m unittest discover -s tests -v
```

The generator rewrites the STL and dimensions files deterministically, and the suite rebuilds the kit in memory to confirm the committed files regenerate byte for byte.  The test suite checks exact binary STL structure, degenerate triangles, watertight manifold edge incidence, oriented normals, positive signed volumes, exact kinematic constraints across 360 shaft angles, positive clearances, interference counts solved pose by pose, the fit of the placed hub and disk geometry on the stand across a full rotation, offline/privacy hygiene, and the real browser behavior of the canvas studio and 30-second Judge Demo.

## Using the interactive studio

Open `index.html` in a browser, or serve the directory with any local static file server.  The page does not need network access.  Use the offset slider to vary `e` from 0 to 7.8 mm.  The canvas shows:

- the two fixed shaft centers,
- the input and output tongues,
- the floating center disk,
- the circular center orbit and live trace,
- the sliding coordinate arrow,
- the quadrature sliding-velocity phase plot,
- the deterministic SHA-256 design digest.

The design checker compares each clearance with a print-fit minimum and reports the number of solved poses in which a tongue would contact solid disk.  Above about `7.3 mm` of offset it shows GUARD because the tongue corner-to-rim margin drops below the `0.5 mm` print minimum, even though the tongue still stays inside the rim.

The 1-click Judge Demo runs for 30 seconds in three phases: circular orbit geometry, exact 1:1 constant velocity, and clearance/print audit.  Cancel stops the clock early and deliberately emits no demo completion digest.  A full run emits a deterministic demo completion digest that covers both the design and the results of the clearance and interference checks.

## Assembly notes

1. Print the three plates and remove them carefully.
2. Use two smooth 6 mm axle shafts or printed/dowel equivalents cut to a safe length.
3. Seat the input and output shafts in the two V cradles.  Their centerlines are horizontally offset by exactly 6.0 mm.
4. Insert the four short alignment pins into the blind sockets of one center-disk half.
5. Put the two center-disk halves flat-back to flat-back so the pins enter the opposite sockets and rotationally lock the pair as one rigid disk; the exposed grooves must be orthogonal.
6. Slide one hub tongue into the upper groove and the other hub tongue into the lower groove.
7. Bond each hub to its shaft.  The axle socket is a smooth slip fit and does not grip the shaft by itself, so seat the shaft fully and add one drop of cyanoacrylate or hot-melt adhesive at the socket mouth.  Keep adhesive away from the tongue and groove.
8. Spin one knurled collar gently.  The other shaft should turn at the same speed, in the same direction, while the center disk slides and orbits.

If the fit is tight, first clean stringing from the grooves with a blunt plastic-safe tool.  Do not force the tongues.  FDM clearance varies by printer, filament, temperature, and first-layer calibration.

## Contest and safety scope

This repository is a local educational artifact.  Nothing in this repository submits, deploys, registers, or uploads anything.  It does not create an Instructables account, does not certify eligibility, and does not provide legal or contest advice.  A student entrant should read the official rules with a parent or guardian, including age, consent, deadline, originality, and safety requirements.

The code and CAD in this repository were produced with AI coding assistance.  Describe that assistance honestly wherever the contest rules ask about it.

Wear appropriate eye protection and adult-appropriate supervision when using tools.  Keep fingers, hair, and loose clothing away from rotating shafts.  The printed coupling is a demonstration model and is not a load-rated machine component.

## License

MIT licensed.  See `LICENSE`.  The planar triangulator adapted from Mapbox earcut keeps its ISC copyright and permission notice in `THIRD_PARTY_NOTICES.md`.
