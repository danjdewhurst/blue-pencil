# Export a catalogue

Our powerful export tool provides a seamless experience for developers who need to export a catalogue. It is important to note that the tool reads records in ascending order of ID. Each record goes on a separate line in `items.ndjson`. The tool never changes the catalogue.

## Start a fresh export

Run `shelf export` from the directory where you want the files. If either `items.ndjson` or `cursor.txt` already exists, the command stops without changing either file. This safeguard plays a pivotal role in ensuring that you can keep the results of an earlier export.

The tool writes a batch of 100 records to `items.ndjson` and then saves the last ID in `cursor.txt`. It repeats these steps for each batch. The final batch can be smaller. The cursor stays on disk after the export finishes.

## Resume an export

In the event that an export is interrupted, you can leverage `shelf export --resume` in the same directory to pick up where you left off. This command requires both files. It reads the saved ID from `cursor.txt` and appends records with higher IDs to `items.ndjson`. It does not check the last line of the output file.

## Check the result

If the export stops after a batch is written but before the cursor is saved, a resumed export may append that batch again. Check for duplicate IDs before you import the file. This is a crucial step in the process.
