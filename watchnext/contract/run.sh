#!/usr/bin/env bash
set -euo pipefail

# Checks that Watch Next's queries still fit the Yamtrack version pinned in
# docker-compose.yml. CI runs this on every push; it also runs anywhere with
# Docker and python3.
#
# watchnext/tests/ can't do this job: test_queries.py writes its own copy of
# Yamtrack's schema, so it passes whatever upstream changes. Here the pinned
# image creates and fills the database itself. That database is a throwaway in a
# temp directory; the live one is never involved.

cd "$(dirname "$0")"

image="$(sed -nE 's/^ *image: *(ghcr\.io\/fuzzygrim\/yamtrack:[^ ]+).*/\1/p' ../../docker-compose.yml)"
if [ -z "$image" ]; then
  echo "Error: no Yamtrack image found in docker-compose.yml." >&2
  exit 1
fi

db="$(mktemp -d)"
trap 'rm -rf "$db"' EXIT

echo "==> Building a database with $image"
# As this user rather than the image's root, so the check below can open the
# files. That skips the image's entrypoint, hence migrating by hand.
docker run --rm -i --user "$(id -u):$(id -g)" \
  -e SECRET=contract-test -e REDIS_URL=redis://unused:6379 \
  -v "$db:/yamtrack/db" "$image" \
  sh -c 'python manage.py migrate --noinput --verbosity 0 && python manage.py shell --verbosity 0' <seed.py

echo "==> Querying it"
python3 check_query.py "$db/db.sqlite3"
