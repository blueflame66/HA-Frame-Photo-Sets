# Frame Photo Sets

Selectable photo sets for a Samsung Frame TV in Home Assistant, built on the
[SamsungTV Smart](https://github.com/TheFab21/ha-samsungtv-smart) integration.

Put each set of photos in its own subdirectory, pick the set in Home
Assistant, and press **Load photo set**. The Frame's *My Photos* is made to
match that folder:

- photos already on the Frame are **kept** — not deleted and re-uploaded;
- only photos missing from the Frame are **uploaded**, each with its saved
  matte;
- kept photos have their matte **updated from the set folder**;
- My Photos that are not in the set are **deleted** from the Frame
  (Art Store content is never touched);
- matte style/colour you choose on the TV is **saved back into the set
  folder** and reapplied next time the set is loaded.

## Layout

```
/media/Frame/
  Christmas 2026/
    IMG_001.jpg
    IMG_002.jpg
    frame.json        <- written by this integration; holds the mattes
  Western/
    ...
    frame.json
  Family/
    ...
```

- One subdirectory per set, directly under the root folder. Photos in the
  root folder itself are ignored.
- Supported files: `.jpg`, `.jpeg`, `.png`, `.heic`, `.heif`, `.webp`
  (SamsungTV Smart normalises uploads for the panel, HEIC included).
- `frame.json` is the only file written into your folders. It maps each
  filename to its matte, file hash, and current TV content id:

```json
{
  "version": 1,
  "default_matte_id": "modernthin_polar",
  "slideshow": {"duration": "3min", "shuffle": true},
  "photos": {
    "IMG_001.jpg": {
      "matte_id": "shadowbox_antique",
      "portrait_matte_id": "shadowbox_antique",
      "content_id": "MY_F0384",
      "sha256": "…",
      "size": 1234567
    }
  }
}
```

`default_matte_id` and `slideshow` in `frame.json` are optional per-set
overrides; edit them by hand if you like. A corrupt `frame.json` stops a
load rather than being overwritten — it holds your matte choices.

## How identity works

A photo in the folder is recognised as already on the Frame by, in order:

1. this set's `frame.json` entry (filename + file hash → content id);
2. any other set's `frame.json` entry with the same file hash, so a photo
   shared between sets is kept when you switch, and its matte is then
   updated to the newly chosen set's matte;
3. optionally, a strict perceptual-hash match against the thumbnails
   SamsungTV Smart already downloaded, which adopts photos put on the TV
   before this integration existed. Ambiguous matches are never adopted;
   the photo is uploaded instead. TV photos already recorded in any
   `frame.json`, and files converted by Clean, are never adopted.

If a file's contents change, it is re-uploaded and the old copy deleted.
Duplicate files in a set each get their own copy on the TV.

## Refresh photo sets

The **Refresh photo sets** button (and the `frame_photo_sets.refresh`
service) rescans the root folder, then reconciles every set's
`frame.json` with the files on disk:

1. **Copy in** — a file with no entry under its filename in its own
   set's `frame.json` is looked up by filename in every other set's
   `frame.json`. A match's entry — matte, TV content id, hash, size —
   is copied into this set's `frame.json`. Matching here is by
   filename only; everywhere else (recognising a photo already on the
   Frame, sharing between sets on load) identity remains the file
   contents hash, so if the file was edited since that entry was
   recorded, the next load re-uploads it, deletes the old TV copy, and
   keeps the matte.
2. **Prune** — entries naming files that are no longer in their folder
   are removed from that folder's `frame.json`.

Copying before pruning means moving a file from one set to another
carries its matte across before the old set's entry is pruned. The
result (entries copied in, entries pruned, any failures) is in the
**Loaded photo set** sensor's `last_result` attribute and returned by
the service. The automatic rescan every 5 minutes only refreshes the
set list; it never touches `frame.json`.

## Frame Sets sidebar

With **Show Frame Sets in the sidebar** on (the default; turn it off in
the integration's Configure options), Home Assistant's sidebar gains a
**Frame Sets** panel showing the artwork currently on the Frame inside
its matte. Below the artwork, the photoset in use is highlighted, with
the file name and matte, an editable file-name field, and pull-downs
for matte type and matte colour.

- Changing the file name renames the file in the photoset folder and
  moves its `frame.json` entry at once. The extension must stay the
  same, and an existing file or entry is never overwritten.
- Changing the matte type or colour applies it on the TV and updates
  the photoset's `frame.json` entry immediately, so the next load
  keeps it. Matte options come from the TV itself
  (`art_get_matte_list`), and changes go through SamsungTV Smart's own
  matte select entities where available, so the artwork re-displays
  with the new frame straight away.
- The **Rotation** section shows whether the slideshow is active, and
  lets you set the rotation frequency (every 3 or 15 minutes, hourly,
  12-hourly, daily, weekly) and whether photos rotate shuffled or in
  order, with **Apply rotation** and **Stop rotation** buttons.
  Rotation runs over My Photos and is recorded in the loaded set's
  `frame.json`, so the next load of the set re-applies it (stopping
  records it stopped).
- The preview matte is an approximation. The panel refreshes itself
  while open, including when rotation moves to the next artwork; a
  matte or rename is refused if the artwork changed since it was
  shown, rather than applied to the wrong picture.

## Matte round-trip

- **Load** applies each photo's saved matte: uploaded photos are sent with
  it, kept photos are updated with `art_change_matte` when it differs.
  A kept photo with no saved matte keeps its current TV matte, which is
  then recorded. A new photo with no saved matte gets the configured
  default (`modernthin_polar` unless you change it).
- **Save mattes to folder** (button or `frame_photo_sets.save_mattes`)
  reads the mattes currently on the TV into the loaded set's `frame.json`.
  Use it after changing mattes with the TV remote or the SmartThings app.
- **Switching sets saves automatically**: loading a different set first
  saves the outgoing set's mattes from the TV, so shared photos keep each
  set's own matte. Reloading the *same* set applies the folder's mattes,
  so press Save first if you changed mattes on the TV and want to keep them.

## Safety

- An empty or missing set folder aborts before touching the TV — a share
  that is down must never read as "delete everything".
- Uploads and matte updates happen before deletions. If an upload fails,
  nothing is deleted, the successful uploads are recorded in `frame.json`,
  and pressing Load again retries only what is missing.
- After loading, the TV's My Photos list is read back and verified against
  the set; the result (kept / uploaded / adopted / matte updates / deleted
  / failures) is in the **Loaded photo set** sensor's `last_result`
  attribute and returned by the service.
- `frame_photo_sets.load_set` with `dry_run: true` returns the full
  keep/upload/delete/matte plan without touching the TV or any folder.
  Try it first.

## Install

Requires Home Assistant 2025.6+ and the SamsungTV Smart integration with a
Frame TV configured.

1. In HACS (Marketplace), add this repository as a custom **Integration**
   repository: `https://github.com/blueflame66/HA-Frame-Photo-Sets`
2. Install **Frame Photo Sets** and restart Home Assistant.
3. Settings → Devices & Services → Add Integration → **Frame Photo Sets**.
   Choose the Frame's media player entity and the root folder
   (default `/media/Frame`, which must already exist).
4. Create set subdirectories under the root folder and copy photos in.
5. Add the entities to a dashboard, for example:

```yaml
type: entities
title: Frame photo sets
entities:
  - entity: select.frame_photo_sets_photo_set
  - entity: button.frame_photo_sets_load_photo_set
  - entity: button.frame_photo_sets_save_mattes_to_folder
  - entity: sensor.frame_photo_sets_loaded_photo_set
```

Entity ids depend on your device naming; check the Frame Photo Sets device
page for the exact ids.

For a progress bar while a set loads, add a gauge (or your favourite bar
card) for the progress sensor; its `message` attribute says what is
happening right now, e.g. "uploading IMG_001.jpg (3/21)":

```yaml
type: gauge
entity: sensor.frame_photo_sets_load_progress
name: Loading photo set
min: 0
max: 100
unit: "%"
```

## Entities and services

| Entity | Purpose |
| --- | --- |
| `select.…_photo_set` | Choose a set (options are the root folder's subdirectories, rescanned every 5 minutes) |
| `button.…_load_photo_set` | Load the selected set (diff, as above) |
| `button.…_save_mattes_to_folder` | Save the TV's current mattes into the loaded set |
| `button.…_refresh_photo_sets` | Rescan the root folder now, copy frame.json entries in for new files, prune entries for missing files |
| `sensor.…_loaded_photo_set` | Loaded set, status, and last result in attributes |
| `select.…_default_matte_type` | Default matte type for uploads with no frame.json matte |
| `select.…_default_matte_colour` | Default matte colour for uploads with no frame.json matte |
| `select.…_ai_task` | AI task used to name pictures |
| `text.…_ai_instructions` | Instructions sent to the AI task when naming a picture |
| `button.…_convert_set` | Clean Photos in Photoset: AI naming + 3840×2160 conversion in place, originals backed up |
| `button.…_remove_all_photos` | Delete every My Photos picture from the Frame (Art Store untouched) |
| `sensor.…_load_progress` | Load/save progress in percent, with phase, message, and step counts in attributes |

Services: `frame_photo_sets.load_set` (`set`, `dry_run`),
`frame_photo_sets.save_mattes` (`set`), `frame_photo_sets.refresh`,
`frame_photo_sets.clean_set` (`set`),
`frame_photo_sets.remove_all_photos`.
All return response data when called with a response variable.

## Options

Root folder, default matte for new photos, slideshow duration/shuffle
applied after a load, delay between uploads, whether to adopt existing
TV photos by thumbnail match, and whether to show the Frame Sets
sidebar panel. Per-set `frame.json` values override the
default matte and slideshow.

## Notes and limits

- One Frame TV per Home Assistant instance.
- Loading a set switches the TV to Art Mode if mattes need updating or a
  slideshow is started; uploads alone do not interrupt viewing.
- SamsungTV Smart's single-image upload stamps the upload date, not the
  photo's EXIF date, so the Frame may sort newly uploaded photos by load
  date. Kept photos keep their original date.
- Only the landscape matte is reapplied; the TV derives the portrait
  variant itself. The portrait matte reported by the TV is recorded in
  `frame.json` for reference.

## Development

The diff/matte planning logic lives in `sets.py` with no Home Assistant
imports and is covered by `tests/test_sets.py`:

```bash
python -m pytest tests/
```
