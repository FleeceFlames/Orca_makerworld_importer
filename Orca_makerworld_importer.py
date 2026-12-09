# /// script
# requires-python = ">=3.12"
# dependencies = []
#
# [tool.orcaslicer.plugin]
# name = "MakerWorld Settings Importer"
# description = "Safely imports MakerWorld 3MF process settings onto your active printer — Native Auto-Save plus Zero-Permission / Flatpak Mode."
# author = "FleeceFlames"
# version = "1.0.4"
# ///
# SPDX-License-Identifier: MIT

import base64
import io
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile
import orca  # type: ignore  # Embedded module provided by OrcaSlicer at runtime

# =============================================================================
# EXCLUSION FILTERS
# =============================================================================
# Keys starting with these prefixes belong to physical printer hardware,
# extruder/retraction hardware, G-code macros, or build plate configuration.
# Note: Avoid overly broad prefixes like "gcode_", "max_", or "min_" so
# Process settings (gcode_label_objects, gcode_comments, Arachne min_*,
# max_travel_detour_distance, etc.) are imported properly.
PRINTER_AND_BED_PREFIXES = (
    "machine_",
    "printer_",
    "printable_",
    "print_extruder_",
    "bed_",
    "curr_bed_type",
    "extruder_",
    "nozzle_",
    "default_nozzle_",
    "hotend_",
    "retract_",
    "retraction_",
    "deretraction_",
    "long_retractions_",
    "z_hop",
    "gcode_flavor",
    "host_",
    "print_host",
    "thumbnails",
    "thumbnail_",
    "auxiliary_fan",
    "aux_fan_",
    "sync_auxiliary_fan_",
    "ams_",
    "default_ams_",
    "scan_first_layer",
    "use_relative_e_distances",
    "use_firmware_retraction",
    "emit_machine_limits_to_gcode",
    "upward_compatible_machine",
    "best_object_pos",
    "default_print_profile",
    "default_filament_profile",
    "support_air_filtration",
    "support_chamber_temp_control",
    "support_multi_bed_types",
    "cooling_tube_",
    "flush_volumes_",
    "volumetric_speed_",
)

# Keys starting with these prefixes belong to filament profiles, temperatures,
# cooling fans, and pressure advance. Ignoring them keeps your active filament
# profile intact.
# Note: Use exact cooling keys instead of blanket "slow_down_" so Process
# keys ("slow_down_layers", "slow_down_for_curled_perimeters") are imported.
FILAMENT_PREFIXES = (
    "filament_",
    "nozzle_temperature",
    "hot_plate_temp",
    "cool_plate_temp",
    "eng_plate_temp",
    "textured_plate_temp",
    "textured_cool_plate_temp",
    "supertack_plate_temp",
    "chamber_temperature",
    "fan_",
    "overhang_fan_",
    "enable_overhang_bridge_fan",
    "close_fan_",
    "close_additional_fan_",
    "close_optional_fan_",
    "full_fan_",
    "additional_fan_",
    "additional_cooling_fan",
    "optional_fan_",
    "optional_cooling_fan_",
    "pre_start_fan_",
    "slow_down_for_layer_cooling",
    "slow_down_layer_time",
    "slow_down_min_speed",
    "reduce_fan_",
    "pressure_advance",
    "enable_pressure_advance",
    "adaptive_pressure_advance",
    "activate_air_filtration",
    "during_print_exhaust_fan",
    "complete_print_exhaust_fan",
    "temperature_vitrification",
    "required_nozzle_HRC",
    "idle_temperature",
    "ooze_prevention",
    "compatible_prints",
    "compatible_printers",
    "inherits",
)

# Exact metadata/profile/hardware/security keys that should never be copied from the source 3MF.
EXACT_EXCLUDED_KEYS = {
    "wipe",
    "wipe_distance",
    "wipe_tower_x",
    "wipe_tower_y",
    "default_wipe_tower_pos",
    "z_offset",
    "from",
    "version",
    "name",
    "setting_id",
    "instantiation",
    "is_custom_defined",
    "print_settings_id",
    "print_compatible_printers",
    "post_process",
    "filename_format",
    "start_end_points",
    "wrapping_exclude_area",
    "enable_pre_heating",
    "farthest_point_timelapse",
    "handle_hotend_as_extruder",
    "multi_nozzle_diameter_mode",
    "no_slow_down_for_cooling_on_outwalls",
    "overhang_threshold_participating_cooling",
    "fins_extrude_safe_temp",
    "min_temperature_when_ec",
    "max_layer_height",
    "min_layer_height",
    "single_extruder_multi_material",
    "manual_filament_change",
    "parking_pos_retraction",
    "extra_loading_move",
    "high_current_on_filament_swap",
    "head_wrap_detect_zone",
    "silent_mode",
    "default_filament_colour",
    # v1.0.1 fix: never copy source diff list verbatim
    "different_settings_to_system",
}

# Suffixes that always indicate printer G-code macros or filament cooling fan tables.
EXCLUDED_SUFFIXES = (
    "_gcode",
    "_fan_speed",
    "_fan_speed_layer",
    "_fan_first_x_layers",
)


# =============================================================================
# HELPER FUNCTIONS (Pure Python on Zero-Perm path — zero OS/FS audit events)
# =============================================================================
def is_excluded_key(key: str) -> bool:
    """Returns True if a config key should be preserved from the active printer instead of copied."""
    return (
        key in EXACT_EXCLUDED_KEYS
        or key.endswith(EXCLUDED_SUFFIXES)
        or key.startswith(PRINTER_AND_BED_PREFIXES)
        or key.startswith(FILAMENT_PREFIXES)
    )


def is_stale_slice_cache(filename: str) -> bool:
    """Identifies cached source slice files that should be stripped from converted 3MFs."""
    low = filename.lstrip("/").lower()
    return low == "metadata/slice_info.config" or (
        low.startswith("metadata/plate_")
        and (low.endswith(".gcode") or low.endswith(".gcode.md5"))
    )


def clean_label(name: str) -> str:
    """Strips OrcaSlicer's leading '* ' unsaved-changes indicator from preset names."""
    if not name:
        return ""
    return name[2:] if name.startswith("* ") else name


def sanitize_filename_part(name: str) -> str:
    """
    Converts a printer name into a safe filename suffix across Windows, macOS, and Linux.
    Example: 'Qidi Q2 0.4 nozzle - Copy' -> 'Qidi_Q2_0.4_nozzle_-_Copy'
    """
    safe = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", name)
    safe = re.sub(r"\s+", "_", safe.strip())
    safe = re.sub(r"_+", "_", safe).strip("._")
    return safe or "converted"


def normalize_orca_value(val):
    """
    Converts Python types returned by bundle.full_config_value() into the
    string/list format expected inside OrcaSlicer's project_settings.config JSON.
    """
    if isinstance(val, bool):
        return "1" if val else "0"
    if isinstance(val, int):
        return str(val)
    if isinstance(val, float):
        if val.is_integer():
            return str(int(val))
        return f"{val:.6f}".rstrip("0").rstrip(".")
    if isinstance(val, list):
        return [normalize_orca_value(v) for v in val]
    return val


def align_value_shape(new_val, old_val):
    """
    Aligns Bambu vs. OrcaSlicer scalar/list representation differences (including
    multi-extruder arrays from printers like Bambu H2D/H3C) so single-extruder
    targets receive clean scalar values and identical values aren't falsely
    flagged as changed.
    """
    if isinstance(old_val, str) and isinstance(new_val, list):
        return str(new_val[0]) if new_val else ""
    if isinstance(old_val, list):
        if isinstance(new_val, str):
            return [new_val] * max(1, len(old_val))
        if isinstance(new_val, list):
            if not new_val:
                return list(old_val)
            if len(new_val) < len(old_val):
                return new_val + [new_val[-1]] * (len(old_val) - len(new_val))
            if len(new_val) > len(old_val):
                return new_val[: len(old_val)]
    return new_val


def format_report_value(val) -> str:
    """Compacts repetitive multi-slot arrays so skipped settings stay readable."""
    if isinstance(val, list):
        if len(val) > 3 and len(set(str(x) for x in val)) == 1:
            return f"[{val[0]!r} x{len(val)}]"
        if len(val) > 5:
            preview = ", ".join(repr(x) for x in val[:3])
            return f"[{preview}, ... ({len(val)} items)]"
    return str(val)


def is_percentage(val) -> bool:
    """Returns True if a scalar or list value is expressed as a percentage string."""
    if isinstance(val, list) and val:
        val = val[0]
    return isinstance(val, str) and val.strip().endswith("%")


def to_float(val):
    """Safely extracts a float from a string, number, percentage string, or single-item list."""
    if isinstance(val, list) and val:
        val = val[0]
    try:
        return float(str(val).replace("%", "").strip())
    except (ValueError, TypeError):
        return None


def categorize_setting(key: str) -> str:
    """Groups OrcaSlicer process keys into UI tab names for a readable TXT report."""
    k = key.lower()
    if any(t in k for t in ("speed", "accel", "jerk", "travel", "slow_down_layers")):
        return "Speed"
    if any(t in k for t in ("support", "raft", "tree_support")):
        return "Support"
    if any(t in k for t in (
        "precise_",
        "line_width",
        "layer_height",
        "initial_layer_print_height",
        "first_layer",
        "seam",
        "ironing",
        "bridge",
        "overhang",
        "elefant",
        "xy_",
        "scarf",
        "arachne",
        "min_bead",
        "min_feature",
        "wall_generator",
        "wall_sequence",
        "wall_order",
        "wall_transition",
        "wall_distribution",
    )):
        return "Quality"
    if any(t in k for t in ("wall", "infill", "shell", "sparse", "solid", "top_shell", "bottom_shell")):
        return "Strength"
    return "Other"


def _is_flatpak_runtime() -> bool:
    """Detects Linux Flatpak containers without failing under strict plugin sandboxes."""
    if os.environ.get("FLATPAK_ID"):
        return True
    try:
        return os.path.exists("/.flatpak-info")
    except Exception:
        return False


def pick_3mf_file():
    """
    Opens a native OS file picker for direct same-folder auto-save.
    Returns a tuple: (selected_filepath, error_message_or_None).
    """
    try:
        if sys.platform == "win32":
            ps_script = (
                "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; "
                "Add-Type -AssemblyName System.Windows.Forms; "
                "$f = New-Object System.Windows.Forms.OpenFileDialog; "
                "$f.Title = 'Select MakerWorld 3MF File'; "
                "$f.Filter = '3MF Files (*.3mf)|*.3mf'; "
                "if ($f.ShowDialog() -eq 'OK') { Write-Output $f.FileName }"
            )
            result = subprocess.run(
                ["powershell", "-NoProfile", "-STA", "-Command", ps_script],
                capture_output=True,
                text=True,
                encoding="utf-8",
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            return result.stdout.strip(), None

        elif sys.platform == "darwin":
            script = 'POSIX path of (choose file of type {"3mf"} with prompt "Select MakerWorld 3MF File")'
            result = subprocess.run(
                ["osascript", "-e", script],
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            return result.stdout.strip(), None

        else:
            if _is_flatpak_runtime():
                return "", (
                    "Flatpak sandbox isolates host pickers (zenity/kdialog). "
                    "Use 'Browse (Zero-Perm / Flatpak)' below or drag & drop your .3mf onto the box — "
                    "it works natively inside Flatpak with zero permissions."
                )
            if shutil.which("zenity"):
                cmd = [
                    "zenity",
                    "--file-selection",
                    "--title=Select MakerWorld 3MF File",
                    "--file-filter=3MF files (*.3mf) | *.3mf",
                ]
            elif shutil.which("kdialog"):
                cmd = [
                    "kdialog",
                    "--getopenfilename",
                    os.path.expanduser("~"),
                    "*.3mf | 3MF Files",
                ]
            else:
                return "", (
                    "No host picker ('zenity' or 'kdialog') found. "
                    "Use 'Browse (Zero-Perm / Flatpak)' below or drag & drop your .3mf — "
                    "no zenity/kdialog or permissions needed."
                )

            result = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
            return result.stdout.strip(), None

    except Exception as e:
        return "", (
            f"Native Auto-Save requires plugin permissions ({e}). "
            "Enable Permissions for same-folder auto-save, or use 'Browse (Zero-Perm / Flatpak)' / drag & drop."
        )


# =============================================================================
# SHARED CONVERSION LOGIC (Direct-to-Disk Default + Pure In-Memory Secondary)
# =============================================================================
def get_active_setup():
    """Reads active OrcaSlicer presets using only orca.host (zero OS/FS calls)."""
    bundle = orca.host.preset_bundle()
    printer = bundle.current_printer_preset()
    raw_printer_label = printer.label() if printer else ""
    printer_name = clean_label(raw_printer_label) if raw_printer_label else "None"
    filament_names = [clean_label(f) for f in (bundle.current_filament_preset_names() or [])]
    process = bundle.current_process_preset()
    raw_process_label = process.label() if process else ""
    process_name = clean_label(raw_process_label) if raw_process_label else "None"

    nozzle_display = "0.4"
    try:
        nozzle_val = normalize_orca_value(bundle.full_config_value("nozzle_diameter"))
        if isinstance(nozzle_val, list):
            clean_nozzles = [str(x) for x in nozzle_val if x is not None and str(x).strip()]
            if clean_nozzles:
                nozzle_display = ", ".join(clean_nozzles)
        elif nozzle_val is not None and str(nozzle_val).strip():
            nozzle_display = str(nozzle_val)
    except Exception:
        pass

    return {
        "has_printer": bool(printer),
        "raw_printer_label": raw_printer_label,
        "raw_process_label": raw_process_label,
        "printer": printer_name,
        "nozzle": nozzle_display,
        "filaments": filament_names,
        "process": process_name,
    }


def convert_makerworld_3mf_bytes(raw_3mf_bytes: bytes, source_filename: str, saved_3mf_label: str = ""):
    """
    Core pure-memory converter (zero OS permissions required).
    Returns converted .3mf bytes, filenames, categorized report text, and summary stats.
    """
    bundle = orca.host.preset_bundle()
    printer = bundle.current_printer_preset()
    if not printer:
        raise ValueError("No active printer detected. Select your printer first.")

    raw_printer_label = printer.label()
    printer_name = clean_label(raw_printer_label)
    filament_names = [clean_label(f) for f in (bundle.current_filament_preset_names() or [])]
    process = bundle.current_process_preset()
    raw_process_label = process.label() if process else ""
    process_name = clean_label(raw_process_label) if raw_process_label else ""
    valid_keys = set(bundle.full_config_keys())

    warnings = []

    # Guardrail 1: Warn if active Printer or Process preset has unsaved modifications ('* ')
    if raw_printer_label.startswith("* "):
        warnings.append(
            f"Unsaved printer changes detected ('{raw_printer_label}'). "
            "For best results, start from a clean New Project (Ctrl+N)."
        )
    if raw_process_label.startswith("* "):
        warnings.append(
            f"Unsaved process changes detected ('{raw_process_label}'). "
            "Save your custom process preset or start from a clean New Project (Ctrl+N) "
            "so OrcaSlicer does not reset unmodified baseline settings on load."
        )

    # 2. Snapshot the active Printer + Bed + Filament + Process baseline
    converted_config = {}
    for k in valid_keys:
        try:
            val = bundle.full_config_value(k)
            if val is not None:
                converted_config[k] = normalize_orca_value(val)
        except Exception:
            pass

    # 3. Extract Metadata/project_settings.config from the .3mf ZIP archive in memory
    try:
        with zipfile.ZipFile(io.BytesIO(raw_3mf_bytes), "r") as zin:
            target_entry = next(
                (n for n in zin.namelist() if n.lstrip("/").lower() == "metadata/project_settings.config"),
                None,
            )
            if not target_entry:
                raise ValueError("No 'Metadata/project_settings.config' found in this 3MF.")
            raw_config = zin.read(target_entry)
            mw_settings = json.loads(raw_config.decode("utf-8-sig"))
    except ValueError:
        raise
    except Exception as e:
        raise ValueError(f"Failed to read 3MF: {e}") from e

    # Guardrail 2: Warn if the MakerWorld file was sliced for a different nozzle size
    mw_nozzle = to_float(mw_settings.get("nozzle_diameter"))
    my_nozzle = to_float(converted_config.get("nozzle_diameter"))
    if mw_nozzle and my_nozzle and abs(mw_nozzle - my_nozzle) > 0.01:
        warnings.append(
            f"Nozzle mismatch: MakerWorld file uses a {mw_nozzle}mm nozzle, "
            f"but your active printer is {my_nozzle}mm. Review layer height and line widths."
        )

    # Guardrail 3: Warn if the MakerWorld file uses more AMS/filament slots than loaded
    mw_filaments = mw_settings.get("filament_settings_id")
    if isinstance(mw_filaments, list) and len(mw_filaments) > max(1, len(filament_names)):
        warnings.append(
            f"Multi-color project: MakerWorld file uses {len(mw_filaments)} filament slots, "
            f"but your active setup has {len(filament_names)}. Check object filament assignments."
        )

    # Guardrail 4: Read active printer speed/acceleration hardware limits
    max_speed_x = to_float(converted_config.get("machine_max_speed_x"))
    max_accel_x = to_float(converted_config.get("machine_max_acceleration_x"))

    # Capture any explicit process overrides declared by the MakerWorld author
    source_proc_diffs = set()
    mw_diff_list = mw_settings.get("different_settings_to_system")
    if isinstance(mw_diff_list, list) and mw_diff_list and isinstance(mw_diff_list[0], str):
        for k in mw_diff_list[0].split(";"):
            k = k.strip()
            if k and k in mw_settings and k in valid_keys and not is_excluded_key(k):
                source_proc_diffs.add(k)

    # 4. Overlay ONLY supported Process settings onto the active baseline
    categorized_changes = {
        "Quality": [],
        "Strength": [],
        "Speed": [],
        "Support": [],
        "Other": [],
    }
    changed_process_keys = set()
    unchanged_count = 0
    excluded_keys = []
    skipped_unsupported = []

    for key, value in mw_settings.items():
        if is_excluded_key(key):
            excluded_keys.append(key)
        elif key not in valid_keys:
            skipped_unsupported.append(f"{key} = {format_report_value(value)}")
        else:
            old_val = converted_config.get(key)
            new_val = align_value_shape(normalize_orca_value(value), old_val)

            # Flag speeds/accelerations that exceed the active printer's limits
            num_val = to_float(new_val)
            if num_val is not None and not is_percentage(new_val):
                if max_speed_x and key.endswith("_speed"):
                    if num_val > max_speed_x:
                        warnings.append(
                            f"Speed exceeds printer limit: {key} ({num_val} mm/s > max {max_speed_x} mm/s)."
                        )
                elif max_accel_x and key.endswith("_acceleration"):
                    if num_val > max_accel_x:
                        warnings.append(
                            f"Acceleration exceeds printer limit: {key} ({num_val} mm/s^2 > max {max_accel_x} mm/s^2)."
                        )

            # Record only values that actually differ from the active preset
            if old_val != new_val:
                changed_process_keys.add(key)
                cat = categorize_setting(key)
                categorized_changes[cat].append(
                    f"{key}: {format_report_value(old_val)}  -->  {format_report_value(new_val)}"
                )
            else:
                unchanged_count += 1

            converted_config[key] = new_val

    for cat in categorized_changes:
        categorized_changes[cat].sort()
    skipped_unsupported.sort()
    excluded_keys.sort()
    total_changed = sum(len(v) for v in categorized_changes.values())
    ignored_printer_or_filament = len(excluded_keys)

    # 5. Lock the output 3MF to your active Printer, Filament, and Process IDs
    converted_config["printer_settings_id"] = printer_name
    converted_config["compatible_printers_condition"] = ""
    if filament_names:
        converted_config["filament_settings_id"] = filament_names
    if process_name:
        converted_config["print_settings_id"] = process_name

    # Register EVERY changed process key AND every valid process override from
    # the source 3MF's different_settings_to_system[0] so OrcaSlicer never
    # resets keys back to the stock base process preset on load.
    num_filaments = max(1, len(filament_names))
    expected_slots = num_filaments + 2  # [0]=process, [1..N]=filaments, [N+1]=printer
    raw_diffs = converted_config.get("different_settings_to_system")
    new_diff_list = [""] * expected_slots
    if isinstance(raw_diffs, list) and raw_diffs:
        clean_raw = [str(x) if x is not None else "" for x in raw_diffs]
        new_diff_list[0] = clean_raw[0]
        if len(clean_raw) >= 2:
            new_diff_list[-1] = clean_raw[-1]
            middle = clean_raw[1:-1]
            for i in range(min(num_filaments, len(middle))):
                new_diff_list[1 + i] = middle[i]

    existing_proc_diffs = {k.strip() for k in new_diff_list[0].split(";") if k.strip()}
    existing_proc_diffs.update(changed_process_keys)
    existing_proc_diffs.update(source_proc_diffs)
    new_diff_list[0] = ";".join(sorted(existing_proc_diffs))
    converted_config["different_settings_to_system"] = new_diff_list

    # 6. Build output filenames
    clean_base_name = os.path.basename(source_filename or "model.3mf")
    stem, ext = os.path.splitext(clean_base_name)
    ext = ext or ".3mf"
    printer_suffix = sanitize_filename_part(printer_name)
    output_filename = f"{stem}_{printer_suffix}{ext}"
    report_filename = f"{stem}_{printer_suffix}_report.txt"

    # 7. Repackage the .3mf archive in memory (stripping stale source G-code caches)
    out_buf = io.BytesIO()
    patched_config_bytes = json.dumps(converted_config, indent=4).encode("utf-8")
    try:
        with zipfile.ZipFile(io.BytesIO(raw_3mf_bytes), "r") as zin, zipfile.ZipFile(
            out_buf, "w", zipfile.ZIP_DEFLATED
        ) as zout:
            for item in zin.infolist():
                if is_stale_slice_cache(item.filename):
                    continue
                zi = zipfile.ZipInfo(item.filename, date_time=item.date_time)
                zi.compress_type = zipfile.ZIP_DEFLATED
                if item.is_dir():
                    zout.writestr(zi, b"")
                elif item.filename == target_entry:
                    zout.writestr(zi, patched_config_bytes)
                else:
                    zout.writestr(zi, zin.read(item.filename))
    except Exception as e:
        raise ValueError(f"Failed to repackage 3MF: {e}") from e

    # 8. Format the human-readable conversion report (.txt)
    notable_absent_notes = []
    for check_key, friendly_name in (
        ("initial_layer_travel_speed", "First layer travel speed"),
        ("gcode_label_objects", "Label objects"),
    ):
        if check_key not in mw_settings and check_key in converted_config:
            raw_cur = converted_config[check_key]
            cur_val = (
                str(raw_cur[0])
                if isinstance(raw_cur, list) and len(raw_cur) == 1
                else format_report_value(raw_cur)
            )
            notable_absent_notes.append(
                f"  - {check_key} ({friendly_name}): not in source 3MF — kept your active value ({cur_val})."
            )

    lines = [
        "============================================================",
        "             MAKERWORLD 3MF CONVERSION REPORT               ",
        "============================================================",
        f"Source File : {clean_base_name}",
        f"Saved 3MF   : {saved_3mf_label or output_filename}",
        "",
        "--- Locked Active Presets ---",
        f"Printer     : {printer_name}",
        f"Filament(s) : {', '.join(filament_names) if filament_names else 'None'}",
        f"Process     : {process_name or 'None'}",
        "",
        "--- Summary ---",
        f"Settings Changed           : {total_changed}",
        f"Settings Already Matching  : {unchanged_count}",
        f"Printer/Filament Preserved : {ignored_printer_or_filament}",
        f"Unsupported Skipped        : {len(skipped_unsupported)}",
        "Note: Keys not listed below either already matched your active preset",
        "      or were not present in the source MakerWorld 3MF.",
        "",
    ]

    if notable_absent_notes:
        lines.append("--- Not Present in Source 3MF (Active Preset Kept) ---")
        lines.extend(notable_absent_notes)
        lines.append("")

    if warnings:
        lines.append("============================================================")
        lines.append(f"  WARNINGS ({len(warnings)}) - REVIEW BEFORE SLICING")
        lines.append("============================================================")
        for w in warnings:
            lines.append(f"  [!] {w}")
        lines.append("")

    lines.append("============================================================")
    lines.append(f"  CHANGED PROCESS SETTINGS ({total_changed})")
    lines.append("============================================================")
    if total_changed == 0:
        lines.append("  No process settings differed from your active preset.")
    else:
        for cat, items in categorized_changes.items():
            if items:
                lines.append(f"\n  [{cat}] ({len(items)})")
                for entry in items:
                    lines.append(f"    - {entry}")

    lines.append("")
    lines.append("============================================================")
    lines.append(f"  SKIPPED UNSUPPORTED SETTINGS ({len(skipped_unsupported)})")
    lines.append("============================================================")
    if skipped_unsupported:
        for entry in skipped_unsupported:
            lines.append(f"  - {entry}")
    else:
        lines.append("  All process settings were compatible with your printer!")

    lines.append("")
    lines.append("============================================================")
    lines.append(f"  EXCLUDED / PRESERVED KEYS ({ignored_printer_or_filament})")
    lines.append("============================================================")
    if excluded_keys:
        for i in range(0, len(excluded_keys), 4):
            lines.append("  " + ", ".join(excluded_keys[i:i + 4]))
    else:
        lines.append("  None.")

    report_text = "\n".join(lines) + "\n"

    return {
        "output_bytes": out_buf.getvalue(),
        "output_filename": output_filename,
        "report_filename": report_filename,
        "report_text": report_text,
        "total_changed": total_changed,
        "unchanged_count": unchanged_count,
        "ignored_printer_or_filament": ignored_printer_or_filament,
        "skipped_count": len(skipped_unsupported),
        "warnings": warnings,
    }


def convert_makerworld_3mf_file(input_path: str):
    """Converts input_path and writes <base>_<printer>.3mf + <base>_<printer>_report.txt in the same folder."""
    try:
        with open(input_path, "rb") as f:
            raw_bytes = f.read()
    except Exception as e:
        raise ValueError(f"Failed to read 3MF file: {e}") from e

    ctx = get_active_setup()
    if not ctx["has_printer"]:
        raise ValueError("No active printer detected. Select your printer first.")

    folder = os.path.dirname(input_path)
    base_name = os.path.basename(input_path)
    stem, ext = os.path.splitext(base_name)
    ext = ext or ".3mf"
    printer_suffix = sanitize_filename_part(ctx["printer"])
    output_path = os.path.join(folder, f"{stem}_{printer_suffix}{ext}")
    report_path = os.path.join(folder, f"{stem}_{printer_suffix}_report.txt")

    res = convert_makerworld_3mf_bytes(raw_bytes, base_name, saved_3mf_label=output_path)

    try:
        with open(output_path, "wb") as f:
            f.write(res["output_bytes"])
    except Exception as e:
        raise ValueError(f"Failed to write converted 3MF: {e}") from e

    try:
        with open(report_path, "w", encoding="utf-8") as f:
            f.write(res["report_text"])
    except Exception as e:
        raise ValueError(f"3MF converted, but failed to save report TXT: {e}") from e

    return {
        "mode": "disk",
        "input_path": input_path,
        "output_path": output_path,
        "report_path": report_path,
        "output_filename": res["output_filename"],
        "report_filename": res["report_filename"],
        "report_text": res["report_text"],
        "total_changed": res["total_changed"],
        "unchanged_count": res["unchanged_count"],
        "ignored_printer_or_filament": res["ignored_printer_or_filament"],
        "skipped_count": res["skipped_count"],
        "warnings": res["warnings"],
    }


# =============================================================================
# TOP-BAR PAGE UI (Default Native Auto-Save + Secondary Zero-Perm / Flatpak)
# =============================================================================
APP_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<style>
  :root {
    --bg:#1e2227; --panel:#282d35; --panel-dark:#21262d; --border:#3a414d;
    --text:#e6edf3; --muted:#9da7b3; --teal:#2dd4bf; --blue:#60a5fa;
    --amber:#fbbf24; --green:#4ade80; --danger:#f87171;
  }
  * { box-sizing:border-box; }
  body { font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif; background:var(--bg); color:var(--text); margin:0; padding:24px; line-height:1.45; }
  .wrap { max-width:780px; margin:0 auto; }
  .header { margin-bottom:16px; }
  .header h1 { margin:0; font-size:20px; color:var(--teal); }
  .header p { margin:3px 0 0; font-size:12px; color:var(--muted); }
  .card { background:var(--panel); border:1px solid var(--border); border-radius:10px; padding:16px 18px; margin-bottom:14px; }
  .row-between { display:flex; align-items:center; justify-content:space-between; gap:10px; flex-wrap:wrap; margin-bottom:10px; }
  .section-title { font-size:12px; font-weight:700; text-transform:uppercase; letter-spacing:0.6px; color:var(--muted); margin:0; }
  .badge { font-size:11px; font-weight:700; padding:2px 8px; border-radius:999px; background:#1b3636; color:var(--teal); border:1px solid #2b5452; }
  .badge-muted { background:#2b313b; color:var(--muted); border:1px solid #3f4754; }
  .ctx-grid { display:grid; grid-template-columns:repeat(4,1fr); gap:8px; }
  .stat { background:var(--panel-dark); border:1px solid #303640; border-radius:6px; padding:9px 11px; font-size:12px; }
  .stat span { display:block; font-size:10px; color:var(--muted); text-transform:uppercase; margin-bottom:3px; }
  .stat strong { color:var(--text); font-size:13px; word-break:break-word; }
  .picker-box { border:2px dashed var(--teal); border-radius:8px; padding:24px 16px; text-align:center; cursor:pointer; background:var(--panel-dark); transition:background 0.15s; }
  .picker-box:hover, .picker-box.drag { background:#243238; }
  .picker-box.busy { opacity:0.6; pointer-events:none; }
  .picker-box strong { display:block; font-size:15px; margin-bottom:4px; }
  .picker-box small { color:var(--muted); font-size:12px; }
  .secondary-row {
    display:flex;
    align-items:center;
    justify-content:space-between;
    gap:12px;
    flex-wrap:wrap;
    margin-top:12px;
    padding:10px 12px;
    background:var(--panel-dark);
    border:1px solid #303640;
    border-radius:7px;
  }
  .secondary-info { font-size:12px; color:var(--muted); }
  .secondary-info strong { color:var(--text); }
  .warn-box { background:#2b271c; border:1px solid #6b5424; color:#fde68a; border-radius:7px; padding:10px 12px; font-size:12px; margin-top:10px; }
  .warn-box div + div { margin-top:4px; }
  .result-summary { font-size:13px; color:var(--text); margin-bottom:10px; }
  .result-summary strong { color:var(--green); }
  .path-box { background:var(--panel-dark); border:1px solid #303640; border-radius:6px; padding:10px 12px; font-family:monospace; font-size:12px; color:#cbd5e1; word-break:break-all; }
  .path-box div + div { margin-top:5px; }
  .path-label { color:var(--teal); font-weight:700; }
  .path-note { font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif; font-size:11px; color:var(--muted); }
  .actions { display:flex; align-items:center; justify-content:space-between; gap:10px; flex-wrap:wrap; margin-top:12px; }
  .btn { background:var(--teal); color:#0e1418; border:none; border-radius:7px; padding:9px 15px; font-weight:700; font-size:13px; cursor:pointer; }
  .btn:hover { filter:brightness(1.06); }
  .btn-secondary { background:#333a45; color:var(--text); border:1px solid var(--border); }
  .btn-sm { padding:6px 11px; font-size:12px; }
  #statusMsg { font-size:12px; color:var(--muted); }
  #statusMsg.ok { color:var(--green); }
  #statusMsg.err { color:var(--danger); }
  .report-content {
    background:#171a1f;
    border:1px solid #303640;
    border-radius:7px;
    padding:12px 14px;
    font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;
    font-size:12px;
    line-height:1.5;
    color:#d1d9e0;
    white-space:pre-wrap;
    word-break:break-word;
    max-height:440px;
    overflow-y:auto;
  }
  .rep-sep { color:#4b5563; }
  .rep-head { color:var(--teal); font-weight:700; }
  .rep-cat { color:var(--blue); font-weight:700; }
  .rep-warn { color:var(--amber); font-weight:600; }
  .hidden { display:none !important; }
  @media (max-width:680px) { .ctx-grid { grid-template-columns:1fr 1fr; } }
</style>
</head>
<body>
<div class="wrap">
  <div class="header">
    <h1>MakerWorld Settings Importer</h1>
    <p>Transfers MakerWorld .3mf process settings onto your active printer — Native Auto-Save by default, plus Zero-Permission Mode for Flatpak and sandboxed installs.</p>
  </div>

  <div class="card">
    <div class="row-between">
      <div class="section-title">Target Active Setup</div>
      <button class="btn btn-secondary btn-sm" onclick="requestContext()">Refresh Presets</button>
    </div>
    <div class="ctx-grid">
      <div class="stat"><span>Printer</span><strong id="ctxPrinter">Loading...</strong></div>
      <div class="stat"><span>Nozzle</span><strong id="ctxNozzle">...</strong></div>
      <div class="stat"><span>Filament(s)</span><strong id="ctxFilament">...</strong></div>
      <div class="stat"><span>Process</span><strong id="ctxProcess">...</strong></div>
    </div>
    <div id="printerWarnBox" class="warn-box hidden"></div>
  </div>

  <div class="card">
    <div class="row-between">
      <div class="section-title">1. Choose a MakerWorld .3mf File</div>
      <span class="badge badge-muted">Default: Native Auto-Save (Requires Permissions)</span>
    </div>
    <div id="pickerBox" class="picker-box" onclick="selectAndConvertNative()">
      <strong id="pickerTitle">Click to Select a MakerWorld .3mf (Native Auto-Save)</strong>
      <small id="pickerSub">Auto-saves converted .3mf &amp; report.txt directly into the source folder &middot; Or drag &amp; drop a .3mf here for Zero-Permission Mode</small>
    </div>
    <input type="file" id="webFileInput" accept=".3mf" style="display:none" />

    <div class="secondary-row">
      <div class="secondary-info">
        <strong>Zero-Permission / Flatpak Mode</strong>
        <span class="badge" style="margin-left:6px;">No Permissions Needed</span>
        <div>Works inside Flatpak, Linux without zenity/kdialog, or without configuring Permissions — downloads to your Downloads folder.</div>
      </div>
      <button class="btn btn-secondary btn-sm" onclick="openWebPicker()">Browse (Zero-Perm / Flatpak)</button>
    </div>
  </div>

  <div id="resultCard" class="card hidden">
    <div class="result-summary" id="resultSummary"></div>
    <div class="path-box" id="pathBox"></div>
    <div id="warningsBox" class="warn-box hidden"></div>
    <div class="actions" id="resultActions">
      <div id="statusMsg">Ready.</div>
      <div style="display:flex;gap:8px;flex-wrap:wrap;">
        <button class="btn btn-secondary" id="toggleReportBtn" onclick="toggleReport()">View Report.txt</button>
        <button class="btn btn-secondary hidden" id="dlReportBtn" onclick="downloadReport()">Download Report.txt</button>
        <button class="btn btn-secondary" onclick="reconvertLast()">Re-Convert Same File</button>
        <button class="btn hidden" id="dl3mfBtn" onclick="download3mf()">Download Converted .3mf</button>
        <button class="btn" id="convertAnotherBtn" onclick="convertAnother()">Convert Another .3mf</button>
      </div>
    </div>
  </div>

  <div id="reportCard" class="card hidden">
    <div class="row-between">
      <div class="section-title" id="reportCardTitle">Conversion Report (report.txt)</div>
      <div style="display:flex;gap:6px;flex-wrap:wrap;">
        <button class="btn btn-secondary btn-sm" onclick="copyReport()">Copy Report</button>
        <button class="btn btn-secondary btn-sm" onclick="toggleReport(false)">Close</button>
      </div>
    </div>
    <div class="report-content" id="reportContent"></div>
  </div>
</div>

<script>
  const MAX_WARN_MB = 40;
  const MAX_BLOCK_MB = 100;

  let state = {
    lastMode: "disk",
    reportText: "",
    reportFilename: "report.txt",
    convertedB64: "",
    convertedFilename: "",
    busy: false,
  };

  function esc(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  }

  function setBusy(isBusy) {
    state.busy = isBusy;
    document.getElementById("pickerBox").classList.toggle("busy", isBusy);
  }

  function setStatus(text, tone = "") {
    const el = document.getElementById("statusMsg");
    el.textContent = text;
    el.className = tone;
  }

  function requestContext() {
    window.orca.postMessage({ type: "get_context" });
  }

  function updateContext(ctx) {
    document.getElementById("ctxPrinter").textContent = ctx.printer || "None";
    document.getElementById("ctxNozzle").textContent = (ctx.nozzle || "0.4") + " mm";
    document.getElementById("ctxFilament").textContent = (ctx.filaments && ctx.filaments.length) ? ctx.filaments.join(", ") : "None";
    document.getElementById("ctxProcess").textContent = ctx.process || "None";

    const warnBox = document.getElementById("printerWarnBox");
    const warns = [];
    if (ctx.raw_printer_label && ctx.raw_printer_label.startsWith("* ")) {
      warns.push(`&#9888; Unsaved printer changes detected ('${esc(ctx.raw_printer_label)}'). For best results, start from a clean New Project (Ctrl+N).`);
    }
    if (ctx.raw_process_label && ctx.raw_process_label.startsWith("* ")) {
      warns.push(`&#9888; Unsaved process changes detected ('${esc(ctx.raw_process_label)}'). Save your preset or start from a clean New Project (Ctrl+N) so baseline tweaks are not reset on load.`);
    }
    if (warns.length > 0) {
      warnBox.innerHTML = warns.map((w) => `<div>${w}</div>`).join("");
      warnBox.classList.remove("hidden");
    } else {
      warnBox.classList.add("hidden");
    }
  }

  function formatReportHtml(rawText) {
    const lines = String(rawText || "").split("\n");
    return lines.map((line) => {
      const trimmed = line.trim();
      const safe = esc(line);
      if (trimmed.startsWith("====")) {
        return `<span class="rep-sep">${safe}</span>`;
      }
      if (trimmed.startsWith("--- ") && trimmed.endsWith(" ---")) {
        return `<span class="rep-head">${safe}</span>`;
      }
      if (/^\[(Quality|Strength|Speed|Support|Other)\]/i.test(trimmed)) {
        return `<span class="rep-cat">${safe}</span>`;
      }
      if (trimmed.startsWith("[!]") || trimmed.startsWith("WARNINGS (")) {
        return `<span class="rep-warn">${safe}</span>`;
      }
      if (
        trimmed === "MAKERWORLD 3MF CONVERSION REPORT" ||
        trimmed.startsWith("CHANGED PROCESS SETTINGS") ||
        trimmed.startsWith("SKIPPED UNSUPPORTED SETTINGS") ||
        trimmed.startsWith("EXCLUDED / PRESERVED KEYS")
      ) {
        return `<span class="rep-head">${safe}</span>`;
      }
      return safe;
    }).join("\n");
  }

  function toggleReport(forceState) {
    const card = document.getElementById("reportCard");
    const btn = document.getElementById("toggleReportBtn");
    const shouldOpen = typeof forceState === "boolean" ? forceState : card.classList.contains("hidden");
    card.classList.toggle("hidden", !shouldOpen);
    btn.textContent = shouldOpen ? "Hide Report.txt" : "View Report.txt";
    if (shouldOpen) {
      card.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }
  }

  function copyReport() {
    if (!state.reportText) return;
    const ta = document.createElement("textarea");
    ta.value = state.reportText;
    document.body.appendChild(ta);
    ta.select();
    try { document.execCommand("copy"); } catch (e) {}
    document.body.removeChild(ta);
    setStatus("Report copied to clipboard!", "ok");
  }

  function triggerBlobDownload(filename, data, mimeType) {
    const url = URL.createObjectURL(new Blob([data], { type: mimeType }));
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    setTimeout(() => URL.revokeObjectURL(url), 2000);
  }

  function download3mf() {
    if (!state.convertedB64 || !state.convertedFilename) return;
    const bin = atob(state.convertedB64);
    const bytes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    triggerBlobDownload(state.convertedFilename, bytes, "application/octet-stream");
    setStatus(`Downloaded ${state.convertedFilename} (check your Downloads folder).`, "ok");
  }

  function downloadReport() {
    if (!state.reportText) return;
    const fname = state.reportFilename || "report.txt";
    triggerBlobDownload(fname, state.reportText, "text/plain;charset=utf-8");
    setStatus(`Downloaded ${fname} (check your Downloads folder).`, "ok");
  }

  function openWebPicker() {
    if (state.busy) return;
    document.getElementById("webFileInput").click();
  }

  function selectAndConvertNative() {
    if (state.busy) return;
    setBusy(true);
    setStatus("Waiting for native file selection...");
    window.orca.postMessage({ type: "select_and_convert" });
  }

  function convertAnother() {
    if (state.lastMode === "memory") {
      openWebPicker();
    } else {
      selectAndConvertNative();
    }
  }

  function handleWebFile(file) {
    if (!file || state.busy) return;
    const sizeMb = file.size / (1024 * 1024);
    if (sizeMb > MAX_BLOCK_MB) {
      document.getElementById("resultCard").classList.remove("hidden");
      document.getElementById("resultSummary").innerHTML =
        `<span style="color:var(--danger);font-weight:700;">Error: File too large (${sizeMb.toFixed(1)} MB) for Zero-Permission Mode (limit ${MAX_BLOCK_MB} MB). Re-save without embedded G-code, or use Native Auto-Save.</span>`;
      document.getElementById("pathBox").classList.add("hidden");
      document.getElementById("warningsBox").classList.add("hidden");
      document.getElementById("resultActions").classList.add("hidden");
      toggleReport(false);
      return;
    }

    setBusy(true);
    document.getElementById("pickerTitle").textContent = file.name;
    document.getElementById("pickerSub").textContent =
      sizeMb > MAX_WARN_MB
        ? `Large file (${sizeMb.toFixed(1)} MB) — converting in memory, please wait...`
        : `Converting ${Math.round(file.size / 1024)} KB in memory...`;
    setStatus("Converting .3mf in memory...");

    const reader = new FileReader();
    reader.onload = () => {
      const b64 = String(reader.result || "").split(",")[1] || "";
      window.orca.postMessage({
        type: "convert_uploaded",
        filename: file.name,
        content_b64: b64,
      });
    };
    reader.onerror = () => {
      setBusy(false);
      setStatus("Failed to read selected .3mf file.", "err");
    };
    reader.readAsDataURL(file);
  }

  function reconvertLast() {
    if (state.busy) return;
    setBusy(true);
    setStatus("Re-converting with current presets...");
    window.orca.postMessage({ type: "reconvert_last" });
  }

  window.orca.onMessage((msg) => {
    if (msg.type === "context") {
      updateContext(msg.data);
    } else if (msg.type === "canceled") {
      setBusy(false);
      setStatus("Conversion canceled.");
    } else if (msg.type === "conversion_result") {
      setBusy(false);
      if (msg.error) {
        document.getElementById("resultCard").classList.remove("hidden");
        document.getElementById("resultSummary").innerHTML =
          `<span style="color:var(--danger);font-weight:700;">Error: ${esc(msg.error)}</span>`;
        document.getElementById("pathBox").classList.add("hidden");
        document.getElementById("warningsBox").classList.add("hidden");
        document.getElementById("resultActions").classList.add("hidden");
        toggleReport(false);
        return;
      }
      if (msg.context) updateContext(msg.context);
      const r = msg.result;
      state.lastMode = r.mode || "disk";
      state.reportText = r.report_text || "";
      state.reportFilename = r.report_filename || "report.txt";
      state.convertedB64 = r.output_b64 || "";
      state.convertedFilename = r.output_filename || "converted.3mf";

      document.getElementById("reportCardTitle").textContent = state.reportFilename;
      document.getElementById("reportContent").innerHTML = formatReportHtml(state.reportText);

      document.getElementById("pickerTitle").textContent = r.input_path || r.source_filename || "Converted .3mf";
      document.getElementById("pickerSub").textContent =
        "Converted! Click for Native Auto-Save, or drop another .3mf for Zero-Permission Mode.";
      document.getElementById("resultCard").classList.remove("hidden");
      document.getElementById("pathBox").classList.remove("hidden");
      document.getElementById("resultActions").classList.remove("hidden");

      document.getElementById("resultSummary").innerHTML =
        `<strong>Done!</strong> Changed: <strong>${r.total_changed}</strong> &middot; ` +
        `Matching: ${r.unchanged_count} &middot; ` +
        `Kept: ${r.ignored_printer_or_filament} &middot; ` +
        `Skipped: ${r.skipped_count}`;

      const dl3mfBtn = document.getElementById("dl3mfBtn");
      const dlReportBtn = document.getElementById("dlReportBtn");
      const convertAnotherBtn = document.getElementById("convertAnotherBtn");

      if (state.lastMode === "memory") {
        document.getElementById("pathBox").innerHTML =
          `<div><span class="path-label">Converted 3MF:</span> ${esc(state.convertedFilename)}</div>` +
          `<div><span class="path-label">Report File:</span> ${esc(state.reportFilename)}</div>` +
          `<div class="path-note">Downloads save to your system Downloads folder (Zero-Permission / Flatpak Mode).</div>`;
        dl3mfBtn.classList.remove("hidden");
        dlReportBtn.classList.remove("hidden");
        convertAnotherBtn.className = "btn btn-secondary";
        setStatus("Ready — click 'Download Converted .3mf' (saves to Downloads).", "ok");
      } else {
        document.getElementById("pathBox").innerHTML =
          `<div><span class="path-label">3MF:</span> ${esc(r.output_path)}</div>` +
          `<div><span class="path-label">Report:</span> ${esc(r.report_path)}</div>`;
        dl3mfBtn.classList.add("hidden");
        dlReportBtn.classList.add("hidden");
        convertAnotherBtn.className = "btn";
        setStatus("Saved directly in the source project folder.", "ok");
      }

      const warnBox = document.getElementById("warningsBox");
      if (r.warnings && r.warnings.length > 0) {
        warnBox.innerHTML = r.warnings.map((w) => `<div>&#9888; ${esc(w)}</div>`).join("");
        warnBox.classList.remove("hidden");
      } else {
        warnBox.classList.add("hidden");
      }
    }
  });

  document.getElementById("webFileInput").addEventListener("change", (e) => {
    handleWebFile(e.target.files[0]);
    e.target.value = "";
  });

  const dz = document.getElementById("pickerBox");
  dz.addEventListener("dragover", (e) => { e.preventDefault(); dz.classList.add("drag"); });
  dz.addEventListener("dragleave", () => dz.classList.remove("drag"));
  dz.addEventListener("drop", (e) => {
    e.preventDefault();
    dz.classList.remove("drag");
    handleWebFile(e.dataTransfer.files[0]);
  });

  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) requestContext();
  });

  requestContext();
</script>
</body>
</html>
"""


# =============================================================================
# ORCASLICER PLUGIN CAPABILITIES & REGISTRATION
# =============================================================================
class MakerWorldImporterPage(orca.pages.PagesPluginCapabilityBase):
    """Top-bar tab UI with Native Auto-Save default + Zero-Permission / Flatpak secondary."""

    def __init__(self):
        super().__init__()
        self._last_mode = ""
        self._last_input_path = ""
        self._last_upload_name = ""
        self._last_upload_bytes = None

    def get_name(self):
        return "MakerWorld Importer"

    def get_ui(self):
        return APP_HTML

    def _run_disk_conversion(self, input_path: str):
        try:
            ctx = get_active_setup()
            res = convert_makerworld_3mf_file(input_path)
            self._last_mode = "disk"
            self._last_input_path = input_path
            self._last_upload_name = ""
            self._last_upload_bytes = None
            self.post_message({
                "type": "conversion_result",
                "context": ctx,
                "result": res,
            })
        except Exception as e:
            self.post_message({"type": "conversion_result", "error": str(e)})

    def _run_memory_conversion(self, filename: str, raw_bytes: bytes):
        try:
            ctx = get_active_setup()
            if not ctx["has_printer"]:
                raise ValueError("No active printer detected. Select your printer first.")
            res = convert_makerworld_3mf_bytes(raw_bytes, filename)
            self._last_mode = "memory"
            self._last_input_path = ""
            self._last_upload_name = filename
            self._last_upload_bytes = raw_bytes
            self.post_message({
                "type": "conversion_result",
                "context": ctx,
                "result": {
                    "mode": "memory",
                    "source_filename": filename,
                    "output_filename": res["output_filename"],
                    "report_filename": res["report_filename"],
                    "output_b64": base64.b64encode(res["output_bytes"]).decode("ascii"),
                    "report_text": res["report_text"],
                    "total_changed": res["total_changed"],
                    "unchanged_count": res["unchanged_count"],
                    "ignored_printer_or_filament": res["ignored_printer_or_filament"],
                    "skipped_count": res["skipped_count"],
                    "warnings": res["warnings"],
                },
            })
        except Exception as e:
            self.post_message({"type": "conversion_result", "error": str(e)})

    def on_message(self, data):
        msg_type = data.get("type")

        if msg_type == "get_context":
            self.post_message({
                "type": "context",
                "data": get_active_setup(),
            })

        elif msg_type == "select_and_convert":
            ctx = get_active_setup()
            if not ctx["has_printer"]:
                self.post_message({
                    "type": "conversion_result",
                    "error": "No active printer detected. Select your printer first.",
                })
                return

            input_path, picker_err = pick_3mf_file()
            if picker_err:
                self.post_message({"type": "conversion_result", "error": picker_err})
                return
            if not input_path:
                self.post_message({"type": "canceled"})
                return

            self._run_disk_conversion(input_path)

        elif msg_type == "convert_uploaded":
            filename = str(data.get("filename") or "model.3mf")
            try:
                raw_bytes = base64.b64decode(data.get("content_b64", ""))
                if not raw_bytes:
                    raise ValueError("Uploaded file was empty.")
            except Exception as e:
                self.post_message({"type": "conversion_result", "error": f"Failed to decode 3MF: {e}"})
                return
            self._run_memory_conversion(filename, raw_bytes)

        elif msg_type == "reconvert_last":
            if self._last_mode == "memory":
                if not self._last_upload_bytes:
                    self.post_message({
                        "type": "conversion_result",
                        "error": "No uploaded .3mf cached. Select or drop it again.",
                    })
                    return
                self._run_memory_conversion(self._last_upload_name, self._last_upload_bytes)
            else:
                if not self._last_input_path or not os.path.exists(self._last_input_path):
                    self.post_message({
                        "type": "conversion_result",
                        "error": "Original .3mf file not found. Select it again.",
                    })
                    return
                self._run_disk_conversion(self._last_input_path)


class MakerWorldImporterScript(orca.script.ScriptPluginCapabilityBase):
    """Original Plugins-menu script action (Native Auto-Save, requires plugin permissions)."""

    def get_name(self):
        return "Convert MakerWorld 3MF (Process Only)"

    def execute(self):
        ctx = get_active_setup()
        if not ctx["has_printer"]:
            return orca.ExecutionResult.error(
                "No active printer detected. Select your printer first."
            )

        input_path, picker_err = pick_3mf_file()
        if picker_err:
            return orca.ExecutionResult.error(picker_err)
        if not input_path:
            return orca.ExecutionResult.success("Conversion canceled.")

        try:
            res = convert_makerworld_3mf_file(input_path)
        except Exception as e:
            return orca.ExecutionResult.error(str(e))

        warn_count = len(res["warnings"])
        warn_note = f" | {warn_count} WARNING(S) - check report!" if warn_count else ""
        summary = (
            f"Done! Changed: {res['total_changed']} | Skipped: {res['skipped_count']}{warn_note}\n"
            f"3MF: {res['output_path']}\n"
            f"Report: {res['report_path']}"
        )
        return orca.ExecutionResult.success(summary)


@orca.plugin
class MakerWorldSmartImporter(orca.base):
    """Main plugin entry point discovered by OrcaSlicer."""
    def register_capabilities(self):
        orca.register_capability(MakerWorldImporterPage)
        orca.register_capability(MakerWorldImporterScript)
