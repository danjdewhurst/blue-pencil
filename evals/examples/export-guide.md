# Export a catalogue

The tool reads records in ascending ID order and writes one record per line to `items.ndjson`. It never changes the catalogue.

## Start a fresh export

Run `shelf export` in the destination directory. If either `items.ndjson` or `cursor.txt` exists, the command stops and leaves both files alone.

After each batch of 100 records goes to `items.ndjson`, the tool saves the last ID in `cursor.txt`. The final batch can be smaller. The cursor stays on disk after the export finishes.

## Resume an export

Run `shelf export --resume` in the same directory. You need both files. The command reads the saved ID from `cursor.txt` and appends records with higher IDs to `items.ndjson`. It doesn't check the last line of the output file.

## Check the result

If the export stops after it writes a batch but before it saves the cursor, a resumed export may append that batch again. Check for duplicate IDs before you import the file.
