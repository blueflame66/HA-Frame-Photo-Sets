# Changelog

## 0.7.1

- Frame Sets sidebar: the photo filter is gone — no filter shown on
  the current artwork and no filter pull-down.
- The photoset in use is highlighted below the artwork, with an
  editable file-name field: renaming renames the file in the photoset
  folder and moves its frame.json entry immediately (extension must
  stay the same, nothing is overwritten).
- Matte type/colour changes now update the photoset's frame.json
  entry immediately as well as applying on the TV.
- New Rotation section: shows whether the slideshow is active, with
  rotation frequency and shuffle/in-order pull-downs and Apply
  rotation / Stop rotation buttons. Rotation is recorded in the
  loaded set's frame.json, so the next load re-applies it.

## 0.7.0

- Frame Sets sidebar panel: a "Show Frame Sets in the sidebar" switch
  in the integration configuration (on by default) adds a Frame Sets
  panel to Home Assistant's sidebar. It shows the artwork currently on
  the Frame with its matte type, matte colour and photo filter, and a
  pull-down for each underneath. Matte options come from the TV
  (art_get_matte_list) and changes go through SamsungTV Smart's matte
  select entities so the artwork re-displays with the new frame;
  photo filter options are the TV's own list
  (art_get_photo_filter_list) applied with art_set_photo_filter. The
  TV does not report the current filter, so the panel remembers the
  last filter it set per artwork. Matte changes apply to the TV only;
  Save mattes to folder keeps one in the set.

## 0.6.5

- Refresh photo sets frame.json reconciliation matches on filename
  only, both when copying an entry in for a new file and when pruning
  orphaned entries. Photo identity everywhere else in the integration
  remains the contents hash, unchanged.

## 0.6.4

- Refresh photo sets button (and the refresh service) now reconciles
  every set's frame.json after rescanning the root folder: a new file
  (no entry in its own set's frame.json) inherits the entry for the
  same file contents from another set's frame.json when one exists,
  and entries for files no longer in their folder are then pruned.
  Copying before pruning carries a moved file's matte to its new set.
  The 5-minute automatic rescan still only refreshes the set list.
- New default AI naming instructions: paintings/posters are named
  'Art - <artist> - <title>', photos 'Photo - <short description>',
  anything else keeps its original filename. A stored copy of the old
  default is replaced; customised instructions are kept.
- The Frame Ready Directory is gone entirely: no control, no stored
  setting, and no folder excluded from the set scan. A leftover
  FrameReady folder under the root would now appear as a set.

## 0.6.3

- Fix an edited photo staying on its old version after Save mattes (or
  the automatic save when switching sets).
- Fix thumbnail adoption matching an edited or converted photo to its old
  copy on the TV. Only TV photos that no frame.json records are adopted.

## 0.6.2

- Brand icon (Frame TV with sunset and palm tree) in
  custom_components/frame_photo_sets/brand/, shown by Home Assistant
  2026.3+ on Devices & Services and the device page.

## 0.6.1

- Fix AI names being prefixed with "Photo - " when the artist has
  initials (e.g. C.M. Russell): the validity check stripped everything
  after the last dot as if it were a file extension.

## 0.6.0

- Convert photo set to FrameReady becomes Clean Photos in Photoset
  (button and clean_set service), cleaning the selected set in place.
  Each picture gets two checks: its filename must follow
  'Art - <artist> - <title>' or 'Photo - <description>' — otherwise the
  selected AI task names it from the image — and it must be exactly
  3840x2160, otherwise it is converted frame_convert style. Before
  either treatment the original is copied to an 'originals'
  subdirectory (never uploaded, never in frame.json); renames move the
  frame.json entry, and converted pictures keep their matte but are
  re-uploaded on the next load.
- New device controls: AI task for photo naming (select) and AI naming
  instructions (text, with a default instruction). The Frame Ready
  Directory control is retired; a leftover FrameReady folder still does
  not appear as a set.

## 0.5.0

- Remove all photos from Frame button (and remove_all_photos service):
  deletes every My Photos picture from the Frame, verifies the Frame is
  empty, and clears the loaded set. Art Store content and the set
  folders/manifests are untouched, so a set loads again afterwards with
  its saved mattes. Progress shows on the Load progress sensor.

## 0.4.0

- Frame Ready Directory text control on the device (default
  /media/Frame/FrameReady), excluded from the photo-set scan so it never
  appears as a set on Refresh.
- Convert photo set to FrameReady button (and convert_set service):
  converts every picture in the selected set to exactly 3840x2160 —
  landscape cropped around the subject, portrait kept whole on a blurred
  fill — into the Frame Ready Directory. Pictures whose output name
  already exists there are skipped and logged as a warning. Progress
  shows on the Load progress sensor.

## 0.3.0

- Default matte type and Default matte colour selects on the device.
  Uploaded photos use their own frame.json matte first, then the set's
  frame.json default, then this device default (initially modernthin /
  polar). Choices persist across restarts.

## 0.2.0

- Load progress sensor (`Load progress`, percent) with phase, message,
  and step counts in attributes, updated at every upload, matte change,
  deletion, outgoing-matte save, and the final verify. Put it in a gauge
  or bar card to watch a load. Progress attributes also added to the
  loaded-set status sensor.

## 0.1.1

- NAS system folders such as Synology's `@eaDir` no longer appear as
  photo sets in the selector.

## 0.1.0

- First release: selectable photo sets under a root folder (default
  `/media/Frame`), diff loading (keep / upload only missing / delete extras
  from My Photos), per-photo matte save-back to `frame.json` in each set
  folder and reapply on load, automatic matte save when switching sets,
  thumbnail adoption of photos already on the TV, dry-run planning, and a
  status sensor with the full last result.
