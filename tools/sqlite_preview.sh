#!/usr/bin/env bash
set -euo pipefail

DB_PATH="${1:-data/mining_platform.sqlite3}"
OUT_DIR="${2:-data/sqlite_preview}"
LIMIT="${SQLITE_PREVIEW_LIMIT:-50}"

if ! command -v sqlite3 >/dev/null 2>&1; then
  echo "sqlite3 command not found" >&2
  exit 1
fi

if [ ! -f "$DB_PATH" ]; then
  echo "Database not found: $DB_PATH" >&2
  exit 1
fi

mkdir -p "$OUT_DIR"

sqlite3 "$DB_PATH" ".schema" > "$OUT_DIR/schema.sql"
sqlite3 "$DB_PATH" \
  "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name;" \
  > "$OUT_DIR/tables.txt"

{
  echo "# SQLite Preview"
  echo
  echo "Database: \`$DB_PATH\`"
  echo "Generated: $(date '+%Y-%m-%d %H:%M:%S')"
  echo "Rows per table preview: $LIMIT"
  echo
  echo "| Table | Rows | CSV Preview |"
  echo "| --- | ---: | --- |"
  while IFS= read -r table; do
    [ -n "$table" ] || continue
    safe_name="$(printf '%s' "$table" | tr -c '[:alnum:]_.-' '_')"
    csv_file="$safe_name.csv"
    count="$(sqlite3 "$DB_PATH" "SELECT COUNT(*) FROM \"$table\";")"
    sqlite3 -header -csv "$DB_PATH" "SELECT * FROM \"$table\" LIMIT $LIMIT;" > "$OUT_DIR/$csv_file"
    echo "| \`$table\` | $count | [$csv_file]($csv_file) |"
  done < "$OUT_DIR/tables.txt"
} > "$OUT_DIR/README.md"

echo "SQLite preview exported to $OUT_DIR"
echo "Open $OUT_DIR/README.md or $OUT_DIR/schema.sql in VS Code."
