# Changelog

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
