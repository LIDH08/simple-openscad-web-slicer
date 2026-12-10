# simple-openscad-web-slicer

Write OpenSCAD on your phone, render it on your own server, slice it and send it to your printer, all from the browser.

🇵🇹 [Leia em português](README.pt.md) · Sister project: [simple-arduino-web-compiler](https://github.com/LIDH08/simple-arduino-web-compiler)

Two small Docker containers that work together:

| Service | Port | What it does |
|---|---|---|
| **OpenSCAD Web** | 8096 | Edit or paste `.scad` code, Customizer-style parameter panel, server-side render, 3D viewer with dimensions, export STL / 3MF (SVG / DXF for 2D) |
| **Slicer Web** | 8097 | Slices STL / 3MF / OBJ / STEP with the PrusaSlicer CLI, shows time and filament, layer-by-layer G-code preview, downloads the G-code or sends it to Klipper (Moonraker) or OctoPrint |

Workflow: write code → **▶ Render** → **🔪 Slice** → pick printer, quality and filament → **Slice** → **📡 Send** or **▶ Send and print**.

> The user interface is in Portuguese (pt-PT).

> [!WARNING]
> **Use at your own risk.** This is a quick weekend project, built to solve one specific problem: designing an STL and slicing it using only a phone, without a computer. It works on my printers, but it has not been tested beyond that. Check the G-code before printing, especially the start G-code and bed size.
>
> Built with the help of [Claude](https://claude.ai) (Anthropic), which wrote most of the code from my requirements and testing.

## Features

**OpenSCAD Web**
- Code editor made for phones (syntax highlighting, symbol keys bar, tap an error to jump to the line)
- Parameters at the top of the file become sliders, dropdowns and checkboxes (OpenSCAD Customizer syntax)
- Uses the Manifold backend when available, so renders are fast
- BOSL2 and MCAD included (`include <BOSL2/std.scad>`); add your own in `data/openscad/libraries/`
- Projects saved on the server; import a `.scad` or a `.zip` with several files; add STL/SVG/DXF files for `import()`

**Slicer Web**
- Printer, quality and filament chosen with buttons; layer height, walls, top/bottom layers, infill and pattern, supports, brim, rotation, copies, scale, temperatures
- Settings you change are marked and remembered per printer; one tap resets to the profile
- Printer status (Moonraker): idle / printing %, temperatures
- **Start G-code check**: after slicing, every macro in the start G-code (e.g. `PRINT_START`, `LEVEL_BED`) is checked against the macros Klipper reports; "Send and print" is blocked if one is missing or the printer is busy
- Profiles are plain PrusaSlicer `.ini` files: edit them in the page or drop in configs exported from PrusaSlicer

## Install

Requires Docker with the compose plugin, on any Linux box on your network (it runs fine next to Frigate or Home Assistant).

```bash
git clone https://github.com/LIDH08/simple-openscad-web-slicer.git /opt/simple-openscad-web-slicer
cd /opt/simple-openscad-web-slicer
nano docker-compose.yml          # set APP_PASSWORD
docker compose up -d --build
```

The first build takes a few minutes (OpenSCAD, PrusaSlicer, BOSL2, MCAD). Then open `http://SERVER-IP:8096`.

## Configure your printers

After the first start, edit `data/slicer/printers.json`:

```json
"voron": { "name": "Voron 2.4", "profile": "Voron 2.4.ini", "default_filament": "ASA.ini",
           "type": "moonraker", "url": "http://192.168.1.XXX:7125", "api_key": "" }
```

- `type`: `moonraker` (Klipper / Mainsail / Fluidd), `octoprint` (needs `api_key`) or `none` (download only)
- No restart needed: the page reads it on every load

Profiles live in `data/slicer/profiles/{printer,print,filament}/*.ini`. The included ones are **examples**:

- `Voron 2.4.ini`: Klipper, 350×350, `PRINT_START` / `PRINT_END`
- `Tronxy X5SA 330.ini`: Klipper with a direct-drive extruder, retraction 0.8 mm with wipe, `LEVEL_BED` macro in the start G-code

⚠️ **Check bed size, start/end G-code and macro names against your own printer before the first print.**

## OpenSCAD parameters

```openscad
/* [Dimensions] */
// Width in mm
width = 40;        // [10:1:150]
type = "A";        // [A, B, C]
with_hole = true;
/* [Hidden] */
$fn = 64;
```

## OrcaSlicer engine (branch `orca`, experimental)

The `orca` branch adds a third service, **Orca Web** on port **8098**, that slices with the OrcaSlicer CLI.
Instead of `.ini` profiles, you **import a profile from a G-code sliced in OrcaSlicer on your PC**: Orca writes
every setting it used at the end of the file (`CONFIG_BLOCK`), and Orca Web rebuilds the printer, process and
filament presets from it. Slices then match your desktop OrcaSlicer. The "🔪 Slice" button in OpenSCAD Web
opens Orca Web; the PrusaSlicer service stays on 8097 for comparison.

## Using with an AI assistant

You can ask Claude (or another AI assistant) to write models that import straight into OpenSCAD Web.
Paste this at the start of your request:

```text
Write an OpenSCAD model for "simple-openscad-web-slicer". Rules:
- One self-contained .scad file. If you need several files, give a .zip with main.scad
  and the other files referenced with relative include/use paths.
- Units in mm. The part sits on Z=0 in its print orientation (largest flat face down),
  avoiding supports where possible.
- Every adjustable dimension is a top-level variable before the first module, with
  OpenSCAD Customizer comments: a description line above, "// [min:step:max]" for numbers,
  "// [a, b, c]" for choices, true/false for options, grouped with /* [Group] */.
  Put $fn and internal constants under /* [Hidden] */.
- Use a "clearance" variable (default 0.2) for fits, holes and inserts.
- Several parts: add part = "all"; // [all, part1, part2] and lay them out side by side for "all".
- Only BOSL2 (include <BOSL2/std.scad>) and MCAD are available. No other libraries.
- First line: a comment with suggested print settings, e.g.
  // Print: PLA, 0.2 mm layers, 3 walls, 20% infill, no supports
- echo() the main overall dimensions.
```

Then paste the code into the editor (or import the `.scad` / `.zip` with 📥), tap **▶ Render** and **🔪 Slice**.

## Security

Use it only on your local network or behind a VPN. Authentication is a simple HTTP Basic password, the server runs any OpenSCAD code it is given, and "Send and print" starts the printer remotely.

## Update

```bash
cd /opt/simple-openscad-web-slicer && git pull && docker compose up -d --build
```

If the `openscad/openscad:dev` base image fails to build:
`docker compose build --build-arg BASE=debian:bookworm-slim openscad-web` (older and slower OpenSCAD, but stable).

## License

MIT. OpenSCAD, PrusaSlicer, BOSL2, MCAD, three.js and CodeMirror are downloaded at build time and keep their own licenses.
