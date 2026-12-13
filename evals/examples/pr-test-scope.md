## Change

A double click on Save could create two invoices. This disables Save while the request is in flight and enables it again if the request fails.

## Risk

I think keyboard submission may still send two requests.

## Tests

I ran `pytest tests/test_invoice.py` locally. It passed. I didn't run the browser tests. CI is still queued.
