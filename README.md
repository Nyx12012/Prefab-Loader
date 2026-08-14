# Prefab Loader

A TavernKeeper addon for A Township Tale. Saves and rebuilds groups of objects
**with their positions and rotations**, and then lets you move, turn, drop and
delete the whole group as one thing.

TavernKeeper's built-in Save & Load keeps only a name and a spawn string, so
"Spawn All" drops everything in a heap at your feet. This keeps the layout.

## Install

Copy the `prefabloader` folder into your launcher's `addons` directory, then
open **Addons** in TavernKeeper and switch it on. Restart TavernKeeper and a
**Prefab Loader** tab appears. Use **Reorder Tabs** if you want it somewhere
else.

If the tab doesn't show up, check
`%APPDATA%\TheModdingTavern\addon_load_errors.log` — an addon that fails to load
is otherwise invisible.

## Using it

Pick a player at the top of the TavernKeeper window first; that is who things
spawn in front of and who Capture searches around.

**Open Collection** reads a JSON file. It takes Prefabulator's `{header,
prefabs[]}` format, the built-in Save & Load flat list, and its own files.
**Save Collection** writes a flat list with `position` and `rotation` on each
row, so the built-in Save & Load can still open it.

**Capture Nearby** scans around the selected player and builds a collection from
what it finds, skipping respawn points, landmarks and player characters. Docked
items are skipped too — they come back automatically inside their container.

**Rebuild Collection** spawns everything and puts it back where it was. Choose
*Original coordinates* to rebuild in place, or *Rebuild at selected player* to
drop the whole layout wherever you're standing. The XYZ offset shifts everything
by a fixed amount.

### The placed group

Everything below the divider works on the items this tab has placed or captured
this session — the counter shows how many. It does not need a player selected.

- **Move** — nudges the whole group along world axes by the step size.
- **Snap to Ground** — drops every item to the floor in one pass.
- **Turn** — rotates the group about its centre or its lowest corner. This is a
  true world rotation, so tilted items turn correctly; the console's own
  `rotate yaw` turns each object about its own axis, which is not the same thing.
- **From World** — re-reads every tracked item and shows the result in the list,
  so you can rebuild, adjust things by hand in game, then save the real layout.
- **Untrack** — forgets the group without deleting anything.
- **Delete All** — destroys the whole group. Asks first, and names the count.
- **Stop** — ends any running job after the current item.

Rebuilding twice adds to the group rather than replacing it, so Delete All will
take both. Untrack first if you want to protect an earlier build.

Big collections take a while: each item costs 2 console calls to move or delete,
3 to rebuild and 4 to turn. The counter next to Rebuild shows progress and Stop
works throughout.

## Notes

Spawn strings carry a component version table after a `|`. Files saved by older
tools sometimes have it stripped, and the game then fails to spawn them —
silently, from the client's point of view. If old files rebuild as "did not
spawn", that is usually why; re-capturing the items fixes it.

Scale is baked into the spawn string, so rebuilt items keep it automatically.
