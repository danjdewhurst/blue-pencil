# Tidewater

## Overview

Tidewater runs database migrations from plain SQL files. It reads the files in a `migrations/` folder, applies them in order, and records each one in a `tidewater_history` table. If a migration fails, Tidewater rolls back the transaction and stops, so the database is never left half-migrated.

It supports PostgreSQL 13+ and SQLite 3.35+.
