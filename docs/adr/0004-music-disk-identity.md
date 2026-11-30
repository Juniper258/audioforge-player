# Music disk identity and original library paths

Music folders can outlive a mount point. For example, a USB disk mounted by fstab can disconnect and return under the desktop automounter.

Keep configured paths as library keys and record the volume identity and the folder's location on that volume. Resolve reads through an internal alias when the disk moves. mpv resolves the alias at file-open time, so entries already in its queue keep their original paths. Volume notifications update the alias, and a disconnected folder gets a lightweight retry about every ten seconds. Scans exclude disconnected folders from missing-file detection and pruning.

Rewriting configured paths on remount would require updating every reference to the affected tracks and could create duplicate library entries. Matching volumes by label alone could select a different disk with the same name.
