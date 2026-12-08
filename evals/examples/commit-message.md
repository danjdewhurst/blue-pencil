Refresh session tokens 60 seconds before they expire

Tokens were refreshed after they expired, which caused the intermittent
401 errors reported in #412. auth/session.py now refreshes them 60
seconds early. Adds tests.
