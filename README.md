# MakerWorld Settings Importer for OrcaSlicer

An OrcaSlicer 2.5+ Python plugin that converts MakerWorld `.3mf` project files (typically sliced for Bambu Lab printers) to your **currently active printer** without losing the creator's print settings—and without overwriting your printer hardware, build plate, or filament profiles.

## Why Use This?
Normally, when you open a MakerWorld `.3mf` in OrcaSlicer and switch the printer to your own machine, OrcaSlicer resets the creator's process settings (walls, infill, layer height, supports, etc.) or locks the saved preset to the original Bambu printer.

This plugin solves that by taking your active **Printer + Bed + Filament + Process** configuration as a clean baseline, overlaying only the compatible **Process** settings from the MakerWorld `.3mf`, and generating a ready-to-slice `{filename}_{printer}.3mf` alongside a detailed `_report.txt` change log.

## Features
- **Two Workflow Modes (Native Auto-Save + Zero-Permission / Flatpak Mode):**
  - **Native Auto-Save (Default):** Click the main box in the **MakerWorld Importer** tab *(or run **Plugins -> Convert MakerWorld 3MF (Process Only)**)* to auto-save both `{filename}_{printer}.3mf` and `_report.txt` directly into the source folder *(requires Permissions Setup below)*.
  - **Zero-Permission / Flatpak Mode:** Click **Browse (Zero-Perm / Flatpak)**—or drag & drop a `.3mf` file onto the main box—to convert 100% in memory with **zero plugin permissions** and **no `zenity`/`kdialog` required**, then download the converted `.3mf` and report to your **Downloads** folder.
- **Top-Bar Tab UI & Inline Report Viewer:** Dedicated **MakerWorld Importer** top-bar tab displaying your active setup, preset warnings, 1-click **Re-Convert Same File**, and a syntax-highlighted **View Report.txt** viewer with **Copy Report** *(while keeping the classic Plugins menu action)*.
- **Preserves Your Setup:** Keeps your active Printer, Nozzle Variant, Build Plate, Filament(s), and base Process preset intact—blocking foreign hardware, retraction, fan, and post-processing keys (including newer multi-extruder Bambu H2D/H3C profiles).
- **Process-Only Overlay:** Copies Quality, Strength, Speed, Support, and Other print settings while cleanly flattening multi-extruder arrays to match your printer and skipping incompatible Bambu-specific keys.
- **Safer `.3mf` Repackaging:** Strips pre-sliced source G-code (`plate_*.gcode`, `.gcode.md5`) and `slice_info.config` caches so foreign printer start macros, temperatures, or bed limits can never run on your machine and OrcaSlicer always slices fresh.
- **Printer-Named Output:** Automatically names output files using your active printer (e.g., `model_Qidi_Q2_0.4_nozzle.3mf` and `model_Qidi_Q2_0.4_nozzle_report.txt`).
- **Built-In Safety Checks:** Flags nozzle diameter mismatches, multi-color/AMS slot differences, unsaved `* ` printer or process preset changes, and speeds/accelerations that exceed your printer's hardware limits.
- **Categorized Change Log:** Writes every genuinely modified setting (`old --> new`) grouped by OrcaSlicer tab—filtering out unchanged scalar/list noise—highlights notable keys absent from the source `.3mf` (such as `initial_layer_travel_speed` or `gcode_label_objects`), and lists all skipped unsupported and excluded/preserved keys.
- **Cross-Platform (`_any`):** Works on Windows, macOS, Linux, and Linux Flatpak.

## Installation

### Option 1: Orca Cloud / Plugin Hub (Recommended)
1. Open **OrcaSlicer 2.5.0+**.
2. Open the **Plugin Hub**, search for **MakerWorld Settings Importer**, and click **Subscribe**.
3. Check the **Activate** box next to **MakerWorld Settings Importer**.

### Option 2: Manual Install from GitHub
1. Download `makerworld_importer_any.py` from this repository.
2. Open **OrcaSlicer 2.5.0+**.
3. Go to **Plugins** -> **Browse plugins** -> **Install local plugin** and select `makerworld_importer_any.py`.
4. Check the **Activate** box next to **MakerWorld Settings Importer**.

*(Configure the Permissions Setup below if you want **Native Auto-Save**. If you are using **Flatpak** or prefer **Zero-Permission Mode**, you can skip permissions completely.)*

## How to Use
1. **Prep Your Baseline:** Start a clean project (`Ctrl + N`) and select your desired **Printer**, **Filament**, and base **Process** preset.
2. **Convert:** Open the **MakerWorld Importer** tab in the top bar:
   - **Native Auto-Save:** Click the main box and select the downloaded MakerWorld `.3mf` file *(or run **Plugins -> Convert MakerWorld 3MF (Process Only)**)*. Both `{filename}_{printer}.3mf` and `{filename}_{printer}_report.txt` save automatically in the original folder.
   - **Zero-Permission / Flatpak Mode:** Click **Browse (Zero-Perm / Flatpak)** or drag & drop your `.3mf` onto the box, then click **Download Converted .3mf** *(and **Download Report.txt** if desired)* to save them to your **Downloads** folder.
3. **Review & Slice:** Click **View Report.txt** inside the tab (or open `{filename}_{printer}_report.txt`) to check for any warnings or skipped settings, then open `{filename}_{printer}.3mf` in OrcaSlicer and slice.

## Permissions Setup (Only Needed for Native Auto-Save)

> **Using Flatpak or don't want to grant permissions?** Skip this section completely—open the **MakerWorld Importer** top-bar tab and use **Browse (Zero-Perm / Flatpak)** or drag & drop your `.3mf` file.

OrcaSlicer 2.5.0+ runs plugins inside a strict security sandbox. To use **Native Auto-Save** (or the classic Plugins menu action), open **Plugins -> MakerWorld Settings Importer -> Permissions** and choose either **Option A (1-Click)** or **Option B (Strict Granular Setup)**.

### Option A: 1-Click Setup (Easiest)
- Toggle **Full access** to **ON** at the top of the **Permissions** tab.
- *(Note: This plugin is 100% offline, single-file open-source Python and never uses network access.)*

---

### Option B: Strict Granular Setup (Without Full Access)
If you prefer to keep **Full access** turned **OFF**, configure the sections in the **Permissions** tab exactly as shown below:

#### 1. Files and folders
Add the folder where you store/download your `.3mf` files (ending with `\*` on Windows or `/*` on macOS/Linux) to **BOTH** **Read** and **Read and write**:
- **Read:**
  `C:\Users\YourName\Desktop\3DPrinter\Projects\*` *(or `C:\Users\YourName\Downloads\*`)*
- **Read and write:**
  `C:\Users\YourName\Desktop\3DPrinter\Projects\*` *(or `C:\Users\YourName\Downloads\*`)*

*(Why: Grants permission to read the original MakerWorld `.3mf` and write the converted `.3mf` and `_report.txt` in that directory.)*

#### 2. Network access
- Leave completely **empty / disabled** (this plugin works 100% offline).

#### 3. Execution -> Processes
Add the file-picker process command(s) for your operating system:
- **Windows (add both entries):**
  1. `powershell`
  2. `powershell -NoProfile -STA -Command "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; Add-Type -AssemblyName System.Windows.Forms; $f = New-Object System.Windows.Forms.OpenFileDialog; $f.Title = 'Select MakerWorld 3MF File'; $f.Filter = '3MF Files (*.3mf)|*.3mf'; if ($f.ShowDialog() -eq 'OK') { Write-Output $f.FileName }"`
- **macOS:**
  - `osascript`
- **Linux (Non-Flatpak):**
  - `zenity` *(or `kdialog`)*

*(Why: Allows Native Auto-Save to open your operating system's native file selection window.)*

#### 4. Execution -> Threading
- Toggle **Allow this plugin to create threads** to **ON**.

*(Why: Python's `subprocess.run()` internally spawns reader threads to capture the file path returned by the OS file picker.)*

#### 5. Audit events -> Events
Add both of these file-operation events (click **Add** after each one):
- `FsRead:open`
- `FsWrite:open`

*(Why: Required by Python's `zipfile` module, report writer, and subprocess pipe handles when opening and saving files in Native Auto-Save mode.)*

## Notes
- **Linux / Flatpak Users:** Flatpak isolates host binaries (`zenity`/`kdialog`), so use **Browse (Zero-Perm / Flatpak)** or drag & drop inside the **MakerWorld Importer** top-bar tab—it works natively via the desktop portal with zero extra permissions. Native (non-Flatpak) Linux installs can also use `zenity` (GNOME/GTK) or `kdialog` (KDE/Qt) for Native Auto-Save.
- **File Naming:** The single cross-platform plugin file is `makerworld_importer_any.py`.

## Changelog
- **v1.0.4:**
  - **Zero-Permission / Flatpak Mode:** Added an in-memory conversion option (**Browse (Zero-Perm / Flatpak)** + drag & drop on the main box) inside the **MakerWorld Importer** tab that works natively on Linux Flatpak, Linux without `zenity`/`kdialog`, and installs without plugin permissions—letting you download the converted `.3mf` and `_report.txt` directly to your **Downloads** folder while keeping **Native Auto-Save** as the default *(thanks to @orca_5b354c649b for reporting!)*.
  - **Clearer Flatpak Guidance:** Detects Flatpak containers if Native Auto-Save or the Plugins menu action is triggered and directs you to Zero-Permission Mode instead of asking to install `zenity`.
- **v1.0.3:**
  - **New Top-Bar Page UI:** Added a **MakerWorld Importer** top-bar tab with live active preset summary, inline syntax-highlighted `report.txt` viewer, **Copy Report**, and **Re-Convert Same File** (while keeping the original Plugins menu action).
  - **Fixed Process Filter & Override Retention:** Narrowed overly broad `gcode_`, `max_`, `min_`, and `slow_down_` exclusions so valid Process settings (`gcode_label_objects`, `gcode_comments`, `slow_down_layers`, Arachne `min_*`, etc.) import properly, and merged valid source overrides into `different_settings_to_system[0]` so settings like `precise_outer_wall` stay checked on load *(thanks to @orca_350eee414a for reporting!)*.
  - **Multi-Extruder & Newer Bambu Profile Fixes:** Collapses multi-extruder arrays (e.g., from Bambu H2D/H3C `.3mf` files) cleanly for single-extruder printers and blocks newly introduced hardware, fan, hotend, retraction, and `post_process` keys from leaking into converted files.
  - **Clearer Report & Guardrails:** Added **Not Present in Source 3MF** (calling out omitted keys like `initial_layer_travel_speed` and `gcode_label_objects` when absent) and **Excluded / Preserved Keys** sections to `report.txt` *(thanks to @orca_350eee414a for the feedback!)*, compacted repetitive arrays in skipped settings, improved category grouping (`Quality` vs. `Strength`), added an unsaved `* ` Process preset warning, and improved picker error/UTF-8 BOM handling.
- **v1.0.2:**
  - **Cleaner Report Diffs:** Aligns Bambu vs. OrcaSlicer scalar and list value formats (`1` vs. `['1']`) to eliminate false-positive diffs in `_report.txt` and preserve expected JSON types across single and multi-toolhead printers.
- **v1.0.1:**
  - **Layer Height & Preset-Default Retention:** Fixed `layer_height`, `initial_layer_print_height`, and other preset-default keys resetting to your base preset on load by registering all changed process keys in `different_settings_to_system[0]` and preserving active filament/printer diff slots *(thanks to @orca_5c685f038f for reporting!)*.
  - **Safer `.3mf` Repackaging:** Strips pre-sliced source G-code (`plate_*.gcode`, `.gcode.md5`) and `slice_info.config` caches for hardware safety—preventing foreign printer start macros, temperatures, or bed limits from accidentally running on your machine and forcing a clean re-slice—and adds case-insensitive `Metadata/project_settings.config` lookup.
- **v1.0.0:** Initial release.

## License
MIT
