---
title: "Check an archive"
slug: archive-check
---

# Check an archive

Run `crate check` before you upload the archive. It reads the archive without changing it.

```sh
crate check "./June's copy.zip" \
  --format "short"
```

## Errors

If the archive is empty, the command prints this message and exits with status 2.

> “Can’t read archive: no entries.”

See the [error guide](../errors.md?view=cli&lang=en#empty).
