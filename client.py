"""
Optional TavernKeeper addon: save and rebuild groups of objects with their
positions and rotations, then move, turn, drop or delete the whole group at
once. The built-in Save & Load keeps only a name and a spawn string, so its
Spawn All drops everything in a heap at the player -- this keeps the layout.

Delete this whole addons/prefabloader/ folder and the tab disappears with no
changes anywhere in core.
"""
import os
import re
import math
import json
import tkinter as tk
from tkinter import filedialog, messagebox

from tavern_shared.theme import (
    BG, SURF, BORDER, AMBER, PARCH, MUTED, MONO,
    _btn, _mk_scrollbar,
)
from tavern_shared.paths import _tavern_data_dir
from client.core.tavernkeeper.registry import register_tab

STATE_FILE = os.path.join(_tavern_data_dir(), "prefab_collections.json")
NUMBER = re.compile(r"-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?")
NAME_FIELD = re.compile(r'"(?:OriginalName|Name)"\s*:\s*"([^"]*)"')
FIND_ROW = re.compile(r'"Identifier"\s*:\s*(\d+)(?:(?:(?!"Identifier")[\s\S])*?"(?:OriginalName|Name)"\s*:\s*"([^"]*)")?')
IDENT_FIELD = re.compile(r'"Identifier"\s*:\s*(\d+)')

# Respawn Point, Discovery Landmark, VR Player Character New.
SKIP_HASHES = (0, 37940, 49582)

FAILURE_WORDS = (
    "exception", "nullreference", "not found", "no object", "could not",
    "couldn't", "unable to", "invalid", "failed",
)

MOVE_AXIS = {
    "right": (0, 1.0), "left": (0, -1.0),
    "up": (1, 1.0), "down": (1, -1.0),
    "forward": (2, 1.0), "back": (2, -1.0),
}


def _load_state():
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        data = {}
    return data if isinstance(data, dict) else {}


def _save_state(data):
    try:
        os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
    except Exception:
        pass


def _num(value, fallback=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return fallback


def _vec(raw, fallback=(0.0, 0.0, 0.0)):
    if isinstance(raw, dict):
        return (
            _num(raw.get("x", raw.get("X")), fallback[0]),
            _num(raw.get("y", raw.get("Y")), fallback[1]),
            _num(raw.get("z", raw.get("Z")), fallback[2]),
        )
    if isinstance(raw, (list, tuple)) and len(raw) >= 3:
        return (_num(raw[0], fallback[0]), _num(raw[1], fallback[1]), _num(raw[2], fallback[2]))
    return tuple(fallback)


def _fmt_vec(vec):
    return "%.4f,%.4f,%.4f" % (vec[0], vec[1], vec[2])


def _quote_target(name):
    text = str(name or "").strip()
    if not text or (text.startswith('"') and text.endswith('"')):
        return text
    return '"%s"' % text if any(c.isspace() for c in text) else text


def _clean_spawn_string(value):
    text = str(value or "").strip()
    if not text:
        return ""
    for line in reversed(text.splitlines()):
        candidate = line.strip().strip('"').strip("'")
        head = candidate.split(",", 1)[0]
        if head.isdigit():
            return candidate
    return ""


def _first_present(raw, *keys):
    for key in keys:
        if key in raw and raw[key] is not None:
            return raw[key]
    return None


def _entry_from_row(raw, index):
    if not isinstance(raw, dict):
        return None
    spawn = _clean_spawn_string(_first_present(raw, "string", "String", "spawn_string"))
    if not spawn:
        return None
    name = str(_first_present(raw, "Name", "name", "label") or "").strip()
    if not name:
        name = "Item %d" % (index + 1)
    position = _first_present(raw, "Position", "position")
    rotation = _first_present(raw, "Rotation", "rotation")
    return {
        "name": name,
        "string": spawn,
        "position": _vec(position),
        "rotation": _vec(rotation),
        "placed": position is not None,
    }


def _read_collection(path):
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)

    header = {}
    rows = data
    if isinstance(data, dict):
        header = data.get("header") if isinstance(data.get("header"), dict) else {}
        rows = _first_present(data, "prefabs", "items", "entries")

    if not isinstance(rows, list):
        raise ValueError("No prefab list found in this file.")

    entries = []
    for index, raw in enumerate(rows):
        entry = _entry_from_row(raw, index)
        if entry:
            entries.append(entry)

    if not entries:
        raise ValueError("That file has no usable spawn strings.")

    return header, entries


def _write_collection(path, entries):
    rows = []
    for entry in entries:
        row = {"name": entry["name"], "string": entry["string"]}
        if entry["placed"]:
            position = entry["position"]
            rotation = entry["rotation"]
            row["position"] = {"x": position[0], "y": position[1], "z": position[2]}
            row["rotation"] = {"x": rotation[0], "y": rotation[1], "z": rotation[2]}
        rows.append(row)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(rows, f, indent=2)


def _bounds_low(positions):
    if not positions:
        return (0.0, 0.0, 0.0)
    return (
        min(p[0] for p in positions),
        min(p[1] for p in positions),
        min(p[2] for p in positions),
    )


def _centroid(positions):
    if not positions:
        return (0.0, 0.0, 0.0)
    count = float(len(positions))
    return (
        sum(p[0] for p in positions) / count,
        sum(p[1] for p in positions) / count,
        sum(p[2] for p in positions) / count,
    )


def _lowest_corner(entries):
    return _bounds_low([e["position"] for e in entries if e["placed"]])


def _norm_deg(value):
    value = math.fmod(_num(value), 360.0)
    if value < 0.0:
        value += 360.0
    return 0.0 if abs(value - 360.0) < 1e-9 else value


def _quat_mul(a, b):
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return (
        aw * bx + ax * bw + ay * bz - az * by,
        aw * by + ay * bw + az * bx - ax * bz,
        aw * bz + az * bw + ax * by - ay * bx,
        aw * bw - ax * bx - ay * by - az * bz,
    )


def _euler_to_quat(euler):
    # Unity's Quaternion.Euler(x, y, z) composes as Ry * Rx * Rz.
    hx = math.radians(_num(euler[0])) * 0.5
    hy = math.radians(_num(euler[1])) * 0.5
    hz = math.radians(_num(euler[2])) * 0.5
    qx = (math.sin(hx), 0.0, 0.0, math.cos(hx))
    qy = (0.0, math.sin(hy), 0.0, math.cos(hy))
    qz = (0.0, 0.0, math.sin(hz), math.cos(hz))
    return _quat_mul(_quat_mul(qy, qx), qz)


def _quat_to_euler(quat):
    x, y, z, w = quat
    length = math.sqrt(x * x + y * y + z * z + w * w)
    if length > 0.0:
        x, y, z, w = x / length, y / length, z / length, w / length

    m12 = max(-1.0, min(1.0, 2.0 * (y * z - w * x)))
    pitch = math.asin(-m12)
    if abs(m12) < 0.9999995:
        roll = math.atan2(2.0 * (x * y + w * z), 1.0 - 2.0 * (x * x + z * z))
        yaw = math.atan2(2.0 * (x * z + w * y), 1.0 - 2.0 * (x * x + y * y))
    else:
        # Pitch is +-90, so yaw and roll describe the same turn. Fold it into yaw.
        roll = 0.0
        yaw = math.atan2(-2.0 * (x * z - w * y), 1.0 - 2.0 * (y * y + z * z))
    return (
        _norm_deg(math.degrees(pitch)),
        _norm_deg(math.degrees(yaw)),
        _norm_deg(math.degrees(roll)),
    )


def _yaw_rotation(euler, degrees):
    # `select rotate yaw` right-multiplies about the object's own up axis, which
    # is wrong for a group of tilted items. A world turn is the left-multiply
    # below, which the console cannot do -- hence `rotate exact`.
    half = math.radians(_num(degrees)) * 0.5
    world = (0.0, math.sin(half), 0.0, math.cos(half))
    return _quat_to_euler(_quat_mul(world, _euler_to_quat(euler)))


def _yaw_position(position, pivot, degrees):
    radians = math.radians(_num(degrees))
    cos = math.cos(radians)
    sin = math.sin(radians)
    dx = position[0] - pivot[0]
    dz = position[2] - pivot[2]
    return (
        pivot[0] + dx * cos + dz * sin,
        position[1],
        pivot[2] - dx * sin + dz * cos,
    )


def _move_command(direction, amount):
    return "select move %s %g" % (direction, amount)


def _moved_position(position, direction, amount):
    if position is None or direction not in MOVE_AXIS:
        return position
    index, sign = MOVE_AXIS[direction]
    shifted = list(position)
    shifted[index] += sign * amount
    return tuple(shifted)


def _block_after(text, key):
    match = re.search(r'"%s"\s*:\s*(\{[^}]*\}|\[[^\]]*\])' % key, text)
    if not match:
        return None
    numbers = NUMBER.findall(match.group(1))
    if len(numbers) < 3:
        return None
    return (float(numbers[0]), float(numbers[1]), float(numbers[2]))


def _int_after(text, key):
    match = re.search(r'"%s"\s*:\s*(-?\d+)' % key, text)
    return int(match.group(1)) if match else 0


def _identifier_from_result(result_string, result_data):
    if isinstance(result_data, dict):
        found = int(_num(result_data.get("Identifier"), 0))
        if found:
            return found
    if isinstance(result_data, list):
        for row in result_data:
            if isinstance(row, dict):
                found = int(_num(row.get("Identifier"), 0))
                if found:
                    return found
    match = IDENT_FIELD.search(str(result_string or ""))
    return int(match.group(1)) if match else 0


def _entity_info(result_string, result_data):
    if isinstance(result_data, dict) and result_data.get("Position") is not None:
        return {
            "position": _vec(result_data.get("Position")),
            "rotation": _vec(result_data.get("Rotation")),
            "name": str(result_data.get("Name") or "").strip(),
            "id": int(_num(result_data.get("Identifier"), 0)),
            "hash": int(_num(result_data.get("PrefabHash"), 0)),
            "parent": int(_num(result_data.get("ChunkingParent"), 0)),
        }
    text = str(result_string or "")
    position = _block_after(text, "Position")
    if position is None:
        return None
    name = NAME_FIELD.search(text)
    return {
        "position": position,
        "rotation": _block_after(text, "Rotation") or (0.0, 0.0, 0.0),
        "name": name.group(1).strip() if name else "",
        "id": _int_after(text, "Identifier"),
        "hash": _int_after(text, "PrefabHash"),
        "parent": _int_after(text, "ChunkingParent"),
    }


def _parse_find(result_string, result_data):
    found = []
    if isinstance(result_data, list):
        for row in result_data:
            if isinstance(row, dict) and row.get("Identifier"):
                label = row.get("OriginalName") or row.get("Name") or ""
                found.append((int(row["Identifier"]), str(label).strip()))
    if found:
        return found
    for match in FIND_ROW.finditer(str(result_string or "")):
        found.append((int(match.group(1)), (match.group(2) or "").strip()))
    return found


def _command_failed(result_string, result_data):
    if result_data:
        return False
    text = str(result_string or "").lower()
    return any(word in text for word in FAILURE_WORDS)


def _spawn_failed(result_string, result_data):
    text = str(result_string or "")
    if "Exception" in text or "NullReference" in text:
        return True
    if result_data:
        return False
    return "Identifier" not in text


def _target(window):
    try:
        name = window._current_target()
    except Exception:
        name = window.v_target.get() if hasattr(window, "v_target") else ""
    return str(name or "").strip()


def _offsets(window):
    return (
        _num(window._pl_offset_x.get().strip(), 0.0),
        _num(window._pl_offset_y.get().strip(), 0.0),
        _num(window._pl_offset_z.get().strip(), 0.0),
    )


def _ready(window):
    if window._pl_running:
        messagebox.showinfo("Busy", "Wait for the current job to finish.", parent=window)
        return None
    if not window._connected or not window._ws_client:
        messagebox.showinfo("Not connected", "Connect to a server first.", parent=window)
        return None
    target = _target(window)
    if not target:
        messagebox.showinfo("No player selected",
                            "Pick a player at the top of the window first.", parent=window)
        return None
    return target


def _ready_group(window):
    if window._pl_running:
        messagebox.showinfo("Busy", "Wait for the current job to finish.", parent=window)
        return False
    if not window._connected or not window._ws_client:
        messagebox.showinfo("Not connected", "Connect to a server first.", parent=window)
        return False
    if not window._pl_live:
        messagebox.showinfo(
            "Nothing tracked",
            "Rebuild a collection or Capture Nearby first -- group actions work "
            "on the items this tab has placed or captured.",
            parent=window)
        return False
    return True


def _begin(window, label, total):
    window._pl_running = True
    window._pl_cancel = False
    window._pl_status.set("%s 0/%d" % (label, total))


def _end(window):
    window._pl_running = False
    window._pl_status.set("")


def _on_cancel(window):
    if not window._pl_running:
        return
    window._pl_cancel = True
    window._pl_status.set("cancelling…")
    window._append_log("[Prefabs] Cancelling after the current item.\n", "warn")


def _run_steps(window, label, items, action, done=None):
    """Walk items one at a time. action(item, index, advance) calls advance()
    when its command chain finishes; done(completed, cancelled) ends the job."""
    total = len(items)
    state = {"index": 0}

    def advance():
        state["index"] += 1
        window.after(1, step)

    def step():
        if window._pl_cancel:
            window._append_log("[Prefabs] %s stopped at %d of %d.\n"
                               % (label, state["index"], total), "warn")
            _end(window)
            if done:
                done(state["index"], True)
            return
        if state["index"] >= total:
            _end(window)
            if done:
                done(state["index"], False)
            return
        window._pl_status.set("%s %d/%d" % (label, state["index"] + 1, total))
        action(items[state["index"]], state["index"], advance)

    _begin(window, label, total)
    step()


def _refresh_live_label(window):
    count = len(window._pl_live)
    window._pl_live_var.set("nothing tracked" if not count
                            else "tracking %d item%s" % (count, "" if count == 1 else "s"))


def _track(window, identifier, name, spawn, position, rotation):
    if not identifier:
        return False
    window._pl_live.append({
        "id": int(identifier),
        "name": name,
        "string": spawn,
        "position": position,
        "rotation": rotation,
    })
    return True


def _on_untrack(window):
    if window._pl_running:
        messagebox.showinfo("Busy", "Wait for the current job to finish.", parent=window)
        return
    count = len(window._pl_live)
    if not count:
        return
    if not messagebox.askyesno(
            "Stop tracking",
            "Forget the %d tracked item%s?\n\nThey stay in the world -- this only "
            "means Delete All and the group moves will no longer touch them."
            % (count, "" if count == 1 else "s"),
            parent=window):
        return
    window._pl_live = []
    _refresh_live_label(window)
    window._append_log("[Prefabs] Stopped tracking %d item(s).\n" % count, "warn")


def _refresh_live(window, done):
    """Re-read every tracked item, dropping the ones that are gone. `select get`
    takes an id and does not change the selection, so it is one call per item."""
    rows = list(window._pl_live)
    survivors = []

    def action(row, index, advance):
        def read(result_string, result_data):
            info = _entity_info(result_string, result_data)
            if info is None:
                advance()
                return
            row["position"] = info["position"]
            row["rotation"] = info["rotation"]
            if info["name"]:
                row["name"] = info["name"]
            survivors.append(row)
            advance()

        window._send_and_capture("select get %d" % row["id"], read)

    def finished(completed, cancelled):
        lost = len(rows) - len(survivors)
        if cancelled:
            window._append_log("[Prefabs] Refresh cancelled, tracking left alone.\n", "warn")
            done(False)
            return
        window._pl_live = survivors
        _refresh_live_label(window)
        if lost:
            window._append_log("[Prefabs] %d tracked item(s) are gone from the world.\n"
                               % lost, "warn")
        done(True)

    _run_steps(window, "Reading", rows, action, finished)


def _on_refresh_world(window):
    if not _ready_group(window):
        return

    def done(ok):
        if not ok:
            return
        rows = window._pl_live
        if not rows:
            window._append_log("[Prefabs] Nothing left to read.\n", "warn")
            return
        entries = [{
            "name": row["name"],
            "string": row["string"],
            "position": row["position"] or (0.0, 0.0, 0.0),
            "rotation": row["rotation"] or (0.0, 0.0, 0.0),
            "placed": True,
        } for row in rows]
        _adopt(window, entries, {}, "", "read from the world (%d items)" % len(entries))
        window._append_log("[Prefabs] List now shows the %d tracked item(s) as they "
                           "stand in the world. Save Collection to keep this layout.\n"
                           % len(entries), "ok")

    window._append_log("[Prefabs] Reading %d tracked item(s) from the world…\n"
                       % len(window._pl_live), "ok")
    _refresh_live(window, done)


def _on_delete_all(window):
    if not _ready_group(window):
        return
    rows = list(window._pl_live)
    if not messagebox.askyesno(
            "Delete the whole group?",
            "Destroy %d tracked item%s in the world?\n\nThis cannot be undone."
            % (len(rows), "" if len(rows) == 1 else "s"),
            parent=window):
        window._append_log("[Prefabs] Delete cancelled -- %d item(s) left alone.\n"
                           % len(rows), "warn")
        return

    tally = {"gone": 0, "missing": 0}

    def action(row, index, advance):
        def destroyed(result_string, result_data):
            tally["gone"] += 1
            advance()

        def selected(result_string, result_data):
            # `destroy` acts on the current selection, so a select we cannot
            # confirm must not be followed by one.
            if _command_failed(result_string, result_data):
                tally["missing"] += 1
                advance()
                return
            window._send_and_capture("select destroy", destroyed)

        window._send_and_capture("select %d" % row["id"], selected)

    def finished(completed, cancelled):
        window._pl_live = rows[completed:]
        _refresh_live_label(window)
        window._append_log("[Prefabs] Deleted %d of %d.%s\n"
                           % (tally["gone"], len(rows),
                              " %d were already gone." % tally["missing"] if tally["missing"] else ""),
                           "err" if tally["missing"] else "ok")

    window._append_log("[Prefabs] Deleting %d item(s)…\n" % len(rows), "warn")
    _run_steps(window, "Deleting", rows, action, finished)


def _on_move_group(window, direction):
    if not _ready_group(window):
        return
    amount = _num(window._pl_step.get().strip(), 0.0)
    if amount <= 0:
        messagebox.showinfo("Invalid step", "Enter a step size greater than zero.", parent=window)
        return

    rows = list(window._pl_live)
    command = _move_command(direction, amount)
    moved = {"count": 0}

    def action(row, index, advance):
        def shifted(result_string, result_data):
            row["position"] = _moved_position(row["position"], direction, amount)
            moved["count"] += 1
            advance()

        def selected(result_string, result_data):
            if _command_failed(result_string, result_data):
                advance()
                return
            window._send_and_capture(command, shifted)

        window._send_and_capture("select %d" % row["id"], selected)

    def finished(completed, cancelled):
        _refresh_list_from_live(window)
        window._append_log("[Prefabs] Moved %d of %d %s %g.\n"
                           % (moved["count"], len(rows), direction, amount), "ok")

    window._append_log("[Prefabs] %s %g on %d item(s)…\n"
                       % (direction.capitalize(), amount, len(rows)), "ok")
    _run_steps(window, "Moving", rows, action, finished)


def _on_snap_ground(window):
    if not _ready_group(window):
        return
    rows = list(window._pl_live)
    snapped = {"count": 0}

    def action(row, index, advance):
        def dropped(result_string, result_data):
            snapped["count"] += 1
            advance()

        def selected(result_string, result_data):
            if _command_failed(result_string, result_data):
                advance()
                return
            window._send_and_capture("select snap-ground", dropped)

        window._send_and_capture("select %d" % row["id"], selected)

    def finished(completed, cancelled):
        window._append_log("[Prefabs] Snapped %d of %d to the ground. Press "
                           "⟳ From World to pull the new heights into the list.\n"
                           % (snapped["count"], len(rows)), "ok")

    window._append_log("[Prefabs] Snapping %d item(s) to the ground…\n" % len(rows), "ok")
    _run_steps(window, "Snapping", rows, action, finished)


def _on_rotate_group(window, degrees):
    if not _ready_group(window):
        return
    degrees = _num(degrees, 0.0)
    if not degrees:
        return

    # Read first: items may have been nudged by hand since the rebuild, and a
    # stale pivot swings the whole group somewhere wrong.
    window._append_log("[Prefabs] Reading %d item(s) before turning %g°…\n"
                       % (len(window._pl_live), degrees), "ok")

    def done(ok):
        if ok and window._pl_live:
            window.after(1, lambda: _rotate_apply(window, degrees))

    _refresh_live(window, done)


def _rotate_apply(window, degrees):
    rows = list(window._pl_live)
    positions = [r["position"] for r in rows if r["position"] is not None]
    if not positions:
        window._append_log("[Prefabs] No positions to turn around.\n", "err")
        return
    pivot = _bounds_low(positions) if window._pl_pivot.get() == "corner" else _centroid(positions)
    turned = {"count": 0}

    window._append_log("[Prefabs] Turning %d item(s) %g° about %s\n"
                       % (len(rows), degrees, _fmt_vec(pivot)), "ok")

    def action(row, index, advance):
        if row["position"] is None:
            advance()
            return
        position = _yaw_position(row["position"], pivot, degrees)
        rotation = _yaw_rotation(row["rotation"] or (0.0, 0.0, 0.0), degrees)

        def moved(result_string, result_data):
            row["position"] = position
            row["rotation"] = rotation
            turned["count"] += 1
            advance()

        def rotated(result_string, result_data):
            window._send_and_capture("select move exact %s" % _fmt_vec(position), moved)

        def selected(result_string, result_data):
            if _command_failed(result_string, result_data):
                advance()
                return
            window._send_and_capture("select rotate exact %s" % _fmt_vec(rotation), rotated)

        window._send_and_capture("select %d" % row["id"], selected)

    def finished(completed, cancelled):
        _refresh_list_from_live(window)
        window._append_log("[Prefabs] Turned %d of %d.\n" % (turned["count"], len(rows)), "ok")

    _run_steps(window, "Turning", rows, action, finished)


def _build_prefabs_tab(parent, window):
    window._pl_entries = []
    window._pl_live = []
    window._pl_header = {}
    window._pl_path = ""
    window._pl_label = ""
    window._pl_running = False
    window._pl_cancel = False
    window._pl_status = tk.StringVar(value="")

    tk.Label(parent, text="Rebuild a prefab collection with its saved positions and rotations, or capture one from the world.",
             bg=BG, fg=MUTED, font=("Segoe UI", 9), wraplength=680, justify="left"
    ).pack(anchor="w", padx=8, pady=(10, 8))

    row = tk.Frame(parent, bg=BG)
    row.pack(fill="x", padx=8, pady=(0, 6))
    _btn(row, "Open Collection", lambda: _on_open(window), "primary",
         font=("Segoe UI", 9, "bold"), pady=6, padx=12).pack(side="left")
    _btn(row, "Save Collection", lambda: _on_save(window),
         font=("Segoe UI", 9), pady=6, padx=12).pack(side="left", padx=6)
    window._pl_count_var = tk.StringVar(value="nothing loaded")
    tk.Label(row, textvariable=window._pl_count_var, bg=BG, fg=MUTED,
             font=("Segoe UI", 8)).pack(side="right")

    grab = tk.Frame(parent, bg=BG)
    grab.pack(fill="x", padx=8, pady=(0, 6))
    _btn(grab, "Capture Nearby", lambda: _on_capture(window),
         font=("Segoe UI", 9), pady=6, padx=12).pack(side="left")
    tk.Label(grab, text="Diameter", bg=BG, fg=MUTED, font=("Segoe UI", 9)).pack(side="left", padx=(10, 3))
    window._pl_diameter = tk.StringVar(value="10")
    tk.Entry(grab, textvariable=window._pl_diameter, bg=SURF, fg=PARCH, insertbackground=AMBER,
             relief="flat", font=("Consolas", 10), bd=4, width=7).pack(side="left")

    window._pl_source_var = tk.StringVar(value="")
    tk.Label(parent, textvariable=window._pl_source_var, bg=BG, fg=PARCH,
             font=MONO, wraplength=680, justify="left", anchor="w"
    ).pack(anchor="w", padx=8, pady=(0, 8))

    placement = tk.Frame(parent, bg=BG)
    placement.pack(fill="x", padx=8, pady=(0, 4))
    window._pl_mode = tk.StringVar(value="exact")
    for value, text in (("exact", "Original coordinates"), ("player", "Rebuild at selected player")):
        tk.Radiobutton(placement, text=text, value=value, variable=window._pl_mode,
                       bg=BG, fg=PARCH, selectcolor=SURF, activebackground=BG,
                       activeforeground=AMBER, highlightthickness=0, bd=0,
                       font=("Segoe UI", 9)).pack(side="left", padx=(0, 14))

    nudge = tk.Frame(parent, bg=BG)
    nudge.pack(fill="x", padx=8, pady=(0, 8))
    tk.Label(nudge, text="Offset", bg=BG, fg=PARCH, font=("Segoe UI", 9, "bold")).pack(side="left")
    window._pl_offset_x = tk.StringVar(value="0")
    window._pl_offset_y = tk.StringVar(value="0")
    window._pl_offset_z = tk.StringVar(value="0")
    for label, var in (("X", window._pl_offset_x), ("Y", window._pl_offset_y), ("Z", window._pl_offset_z)):
        tk.Label(nudge, text=label, bg=BG, fg=MUTED, font=("Segoe UI", 9)).pack(side="left", padx=(10, 3))
        tk.Entry(nudge, textvariable=var, bg=SURF, fg=PARCH, insertbackground=AMBER,
                 relief="flat", font=("Consolas", 10), bd=4, width=7).pack(side="left")

    container = tk.Frame(parent, bg=BG)
    container.pack(fill="both", expand=True, padx=8, pady=(0, 8))
    scroll = _mk_scrollbar(container, lambda *a: window._pl_listbox.yview(*a))
    scroll.pack(side="right", fill="y")
    window._pl_listbox = tk.Listbox(container, bg=SURF, fg=PARCH, font=MONO,
                                    height=12,
                                    selectbackground=AMBER, selectforeground=BG,
                                    activestyle="none", highlightthickness=1,
                                    highlightbackground=BORDER, relief="flat", bd=0,
                                    yscrollcommand=scroll.set)
    window._pl_listbox.pack(side="left", fill="both", expand=True)

    actions = tk.Frame(parent, bg=BG)
    actions.pack(fill="x", padx=8, pady=(0, 6))
    _btn(actions, "▶ Rebuild Collection", lambda: _on_rebuild(window), "success",
         font=("Georgia", 10, "bold"), pady=8, padx=14).pack(side="left")
    _btn(actions, "Clear", lambda: _clear(window), "danger",
         font=("Segoe UI", 9), pady=8, padx=12).pack(side="left", padx=6)
    _btn(actions, "■ Stop", lambda: _on_cancel(window),
         font=("Segoe UI", 9), pady=8, padx=12).pack(side="left")
    tk.Label(actions, textvariable=window._pl_status, bg=BG, fg=AMBER,
             font=MONO).pack(side="right")

    tk.Frame(parent, bg=BORDER, height=1).pack(fill="x", padx=8, pady=(2, 8))

    head = tk.Frame(parent, bg=BG)
    head.pack(fill="x", padx=8, pady=(0, 6))
    tk.Label(head, text="Placed group", bg=BG, fg=PARCH,
             font=("Segoe UI", 9, "bold")).pack(side="left")
    window._pl_live_var = tk.StringVar(value="nothing tracked")
    tk.Label(head, textvariable=window._pl_live_var, bg=BG, fg=MUTED,
             font=("Segoe UI", 8)).pack(side="left", padx=8)
    _btn(head, "✖ Delete All", lambda: _on_delete_all(window), "danger",
         font=("Segoe UI", 9, "bold"), pady=5, padx=12).pack(side="right")
    _btn(head, "Untrack", lambda: _on_untrack(window), "dim",
         font=("Segoe UI", 9), pady=5, padx=10).pack(side="right", padx=6)
    _btn(head, "⟳ From World", lambda: _on_refresh_world(window),
         font=("Segoe UI", 9), pady=5, padx=10).pack(side="right")

    shift = tk.Frame(parent, bg=BG)
    shift.pack(fill="x", padx=8, pady=(0, 6))
    tk.Label(shift, text="Move", bg=BG, fg=PARCH, font=("Segoe UI", 9, "bold")).pack(side="left")
    window._pl_step = tk.StringVar(value="1")
    tk.Entry(shift, textvariable=window._pl_step, bg=SURF, fg=PARCH, insertbackground=AMBER,
             relief="flat", font=("Consolas", 10), bd=4, width=6).pack(side="left", padx=(8, 8))
    for direction, text in (("left", "◀ Left"), ("right", "Right ▶"),
                            ("down", "▼ Down"), ("up", "▲ Up"),
                            ("back", "◣ Back"), ("forward", "Fwd ◥")):
        _btn(shift, text, lambda d=direction: _on_move_group(window, d),
             font=("Segoe UI", 9), pady=5, padx=8).pack(side="left", padx=2)
    _btn(shift, "⤓ Snap to Ground", lambda: _on_snap_ground(window),
         font=("Segoe UI", 9), pady=5, padx=10).pack(side="right")

    spin = tk.Frame(parent, bg=BG)
    spin.pack(fill="x", padx=8, pady=(0, 10))
    tk.Label(spin, text="Turn", bg=BG, fg=PARCH, font=("Segoe UI", 9, "bold")).pack(side="left")
    window._pl_angle = tk.StringVar(value="90")
    tk.Entry(spin, textvariable=window._pl_angle, bg=SURF, fg=PARCH, insertbackground=AMBER,
             relief="flat", font=("Consolas", 10), bd=4, width=6).pack(side="left", padx=(8, 2))
    tk.Label(spin, text="°", bg=BG, fg=MUTED, font=("Segoe UI", 9)).pack(side="left", padx=(0, 8))
    _btn(spin, "⟲ Left", lambda: _on_rotate_group(window, -_num(window._pl_angle.get().strip(), 0.0)),
         font=("Segoe UI", 9), pady=5, padx=10).pack(side="left", padx=2)
    _btn(spin, "⟳ Right", lambda: _on_rotate_group(window, _num(window._pl_angle.get().strip(), 0.0)),
         font=("Segoe UI", 9), pady=5, padx=10).pack(side="left", padx=2)
    tk.Label(spin, text="around", bg=BG, fg=MUTED, font=("Segoe UI", 9)).pack(side="left", padx=(12, 4))
    window._pl_pivot = tk.StringVar(value="centre")
    for value, text in (("centre", "its centre"), ("corner", "its lowest corner")):
        tk.Radiobutton(spin, text=text, value=value, variable=window._pl_pivot,
                       bg=BG, fg=PARCH, selectcolor=SURF, activebackground=BG,
                       activeforeground=AMBER, highlightthickness=0, bd=0,
                       font=("Segoe UI", 9)).pack(side="left", padx=(0, 8))

    remembered = _load_state().get("last_file", "")
    if remembered and os.path.isfile(remembered):
        _load_path(window, remembered, announce=False)


def _refresh_list(window):
    window._pl_listbox.delete(0, "end")
    entries = window._pl_entries
    for entry in entries:
        if entry["placed"]:
            position = entry["position"]
            suffix = "%9.1f %9.1f %9.1f" % (position[0], position[1], position[2])
        else:
            suffix = "    no saved position"
        window._pl_listbox.insert("end", "%-34s %s" % (entry["name"][:34], suffix))

    placed = sum(1 for e in entries if e["placed"])
    if not entries:
        window._pl_count_var.set("nothing loaded")
    else:
        window._pl_count_var.set("%d item%s, %d placed" % (len(entries), "" if len(entries) == 1 else "s", placed))


def _refresh_list_from_live(window):
    live = window._pl_live
    entries = window._pl_entries
    if len(live) != len(entries):
        return
    for entry, row in zip(entries, live):
        if row["position"] is not None:
            entry["position"] = row["position"]
            entry["rotation"] = row["rotation"] or entry["rotation"]
            entry["placed"] = True
    _refresh_list(window)


def _describe(window):
    header = window._pl_header or {}
    bits = []
    if window._pl_label:
        bits.append(window._pl_label)
    if header.get("player"):
        bits.append("saved by %s" % header["player"])
    if header.get("timestamp"):
        bits.append(str(header["timestamp"]))
    window._pl_source_var.set("  ·  ".join(bits))


def _adopt(window, entries, header, path, label):
    window._pl_entries = entries
    window._pl_header = header
    window._pl_path = path
    window._pl_label = label
    _describe(window)
    _refresh_list(window)


def _clear(window):
    _adopt(window, [], {}, "", "")


def _load_path(window, path, announce=True):
    try:
        header, entries = _read_collection(path)
    except Exception as exc:
        window._append_log("[Prefabs] Couldn't read %s: %s\n" % (os.path.basename(path), exc), "err")
        if announce:
            messagebox.showerror("Couldn't load", str(exc), parent=window)
        return False

    offset = _vec(header.get("offset"))
    if offset != (0.0, 0.0, 0.0):
        for entry in entries:
            entry["position"] = (
                entry["position"][0] + offset[0],
                entry["position"][1] + offset[1],
                entry["position"][2] + offset[2],
            )

    _adopt(window, entries, header, path, os.path.basename(path))

    state = _load_state()
    state["last_file"] = path
    _save_state(state)

    if announce:
        window._append_log("[Prefabs] Loaded %s (%d items)\n" % (os.path.basename(path), len(entries)), "ok")
    return True


def _on_open(window):
    path = filedialog.askopenfilename(
        parent=window,
        title="Open prefab collection",
        filetypes=[("JSON files", "*.json"), ("All files", "*.*")],
    )
    if path:
        window._append_log("[Prefabs] Opening %s\n" % path, "warn")
        _load_path(window, path)


def _on_save(window):
    if not window._pl_entries:
        messagebox.showinfo("Nothing loaded", "Open or capture a collection first.", parent=window)
        return
    path = filedialog.asksaveasfilename(
        parent=window,
        title="Save prefab collection",
        defaultextension=".json",
        filetypes=[("JSON files", "*.json"), ("All files", "*.*")],
    )
    if not path:
        return
    try:
        _write_collection(path, window._pl_entries)
    except Exception as exc:
        messagebox.showerror("Couldn't save", str(exc), parent=window)
        return
    window._append_log("[Prefabs] Saved %s (%d items)\n" % (os.path.basename(path), len(window._pl_entries)), "ok")
    messagebox.showinfo("Saved", "Wrote %d item(s) to %s." % (len(window._pl_entries), os.path.basename(path)),
                        parent=window)


def _on_capture(window):
    target = _ready(window)
    if not target:
        return

    diameter = _num(window._pl_diameter.get().strip(), 10.0)
    if diameter <= 0:
        messagebox.showinfo("Invalid diameter", "Enter a search diameter greater than zero.", parent=window)
        return

    window._pl_running = True
    window._pl_cancel = False
    window._append_log("[Prefabs] Scanning %gm around %s\n" % (diameter, target), "ok")
    collected = []

    def found(result_string, result_data):
        candidates = _parse_find(result_string, result_data)
        if not candidates:
            _end(window)
            window._append_log("[Prefabs] Nothing found nearby.\n", "warn")
            return

        window._append_log("[Prefabs] %d candidate(s)\n" % len(candidates), "warn")

        def action(candidate, index, advance):
            identifier = candidate[0]

            def exported(info, result_string, result_data):
                spawn = _clean_spawn_string(result_string)
                if spawn:
                    name = info["name"] or "Item %d" % (len(collected) + 1)
                    collected.append({
                        "name": name,
                        "string": spawn,
                        "position": info["position"],
                        "rotation": info["rotation"],
                        "placed": True,
                    })
                    _track(window, identifier, name, spawn, info["position"], info["rotation"])
                advance()

            def inspected(result_string, result_data):
                info = _entity_info(result_string, result_data)
                # Docked children ride along inside the parent's spawn string.
                if info is None or info["hash"] in SKIP_HASHES or info["parent"]:
                    advance()
                    return
                window._send_and_capture("select tostring",
                                         lambda rs, rd: exported(info, rs, rd))

            def selected(result_string, result_data):
                window._send_and_capture("select get", inspected)

            window._send_and_capture("select %d" % identifier, selected)

        def finished(completed, cancelled):
            if not collected:
                window._append_log("[Prefabs] Nothing worth capturing.\n", "warn")
                return
            _adopt(window, collected, {}, "", "captured around %s" % target)
            _refresh_live_label(window)
            window._append_log("[Prefabs] Captured %d item(s), now tracking %d.\n"
                               % (len(collected), len(window._pl_live)), "ok")

        _run_steps(window, "Capturing", candidates, action, finished)

    window._send_and_capture("select find %s %g" % (_quote_target(target), diameter), found)


def _on_rebuild(window):
    if not window._pl_entries:
        messagebox.showinfo("Nothing loaded", "Open or capture a collection first.", parent=window)
        return
    target = _ready(window)
    if not target:
        return

    entries = list(window._pl_entries)
    anchored = window._pl_mode.get() == "player"
    nudge = _offsets(window)
    base = _lowest_corner(entries) if anchored else (0.0, 0.0, 0.0)
    placeable = sum(1 for e in entries if e["placed"])

    window._append_log("[Prefabs] Rebuilding %d item(s) as %s\n" % (len(entries), target), "ok")
    if not placeable:
        window._append_log("[Prefabs] No saved positions in this file, everything spawns at the player.\n", "warn")

    state = {"anchor": None, "ok": 0, "failed": 0, "untracked": 0}
    before = len(window._pl_live)

    def action(entry, index, advance):
        def done(identifier, position, rotation):
            state["ok"] += 1
            if not _track(window, identifier, entry["name"], entry["string"], position, rotation):
                state["untracked"] += 1
            advance()

        def place(identifier):
            if not entry["placed"]:
                done(identifier, None, None)
                return
            anchor = state["anchor"] or (0.0, 0.0, 0.0)
            position = (
                entry["position"][0] - base[0] + anchor[0] + nudge[0],
                entry["position"][1] - base[1] + anchor[1] + nudge[1],
                entry["position"][2] - base[2] + anchor[2] + nudge[2],
            )
            window._send_and_capture(
                "select rotate exact %s" % _fmt_vec(entry["rotation"]),
                lambda rs, rd: window._send_and_capture(
                    "select move exact %s" % _fmt_vec(position),
                    lambda rs2, rd2: done(identifier, position, entry["rotation"]),
                ),
            )

        def read_back(identifier, result_string, result_data):
            info = _entity_info(result_string, result_data)
            if info is not None:
                identifier = identifier or info["id"]
                if state["anchor"] is None and anchored and entry["placed"]:
                    state["anchor"] = info["position"]
                    window._append_log("[Prefabs] Anchor %s\n" % _fmt_vec(info["position"]), "warn")
            if anchored and entry["placed"] and state["anchor"] is None:
                window._append_log("[Prefabs] Couldn't read the anchor position, stopping.\n", "err")
                window._pl_cancel = True
                advance()
                return
            place(identifier)

        def spawned(result_string, result_data):
            if _spawn_failed(result_string, result_data):
                state["failed"] += 1
                window._append_log("[Prefabs] %s did not spawn\n" % entry["name"], "err")
                advance()
                return
            identifier = _identifier_from_result(result_string, result_data)
            need_anchor = anchored and entry["placed"] and state["anchor"] is None
            if not identifier or need_anchor:
                window._send_and_capture("select get",
                                         lambda rs, rd: read_back(identifier, rs, rd))
                return
            place(identifier)

        window._append_log("> %s\n" % entry["name"], "cyan")
        window._send_and_capture(
            "spawn string %s %s" % (_quote_target(target), entry["string"]),
            spawned,
        )

    def finished(completed, cancelled):
        _refresh_live_label(window)
        tag = "err" if state["failed"] else "ok"
        window._append_log("[Prefabs] Done. %d placed, %d failed.\n" % (state["ok"], state["failed"]), tag)
        if state["failed"]:
            window._append_log("[Prefabs] Failures usually mean the saved string predates this game version.\n", "warn")
        if state["untracked"]:
            window._append_log("[Prefabs] %d item(s) spawned but gave no id, so the group "
                               "actions cannot reach them.\n" % state["untracked"], "warn")
        if before:
            window._append_log("[Prefabs] Tracking %d item(s) now (%d from this rebuild). "
                               "Use Untrack to protect the earlier ones from Delete All.\n"
                               % (len(window._pl_live), len(window._pl_live) - before), "warn")

    _run_steps(window, "Rebuilding", entries, action, finished)


register_tab("prefabloader", "Prefab Loader", _build_prefabs_tab)
