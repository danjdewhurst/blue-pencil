# Tidewater

## Overview

Tidewater is a powerful, flexible, and blazing-fast tool that seamlessly transforms the way developers manage database migrations. In today's fast-paced development landscape, keeping schemas in sync can be a daunting challenge. Tidewater serves as a robust solution, empowering teams to ship with confidence. It reads plain SQL files from a `migrations/` folder, applies them in order, and records each one in a `tidewater_history` table. If a migration fails, Tidewater rolls back the transaction and stops, so your database is never left half-migrated. It supports PostgreSQL 13+ and SQLite 3.35+.

## Key Features

- **Simple:** Tidewater is simple to use.
- **Safe:** Safety is built in.
- **Fast:** It's fast.
