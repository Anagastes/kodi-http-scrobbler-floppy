## Kodi Addon Release & Versioning Rules

- Whenever a functional change or bug fix is made to `service.http-scrobbler-floppy`, the `version` attribute in `service.http-scrobbler-floppy/addon.xml` must be incremented in accordance with Semantic Versioning (`MAJOR.MINOR.PATCH`).
- At the same time, update the `<news>` block in `addon.xml` with the new version number and a brief summary of the changes.
- Do not create Git tags and do not attempt to create GitHub releases – the release will be triggered manually via a Git tag once the pull request has been merged.