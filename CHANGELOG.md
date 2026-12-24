# Changelog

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
