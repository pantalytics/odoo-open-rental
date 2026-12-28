#!/usr/bin/env bash
# Install the modules of this repository in fresh databases, run their tests,
# rent something, run random days beside a second bookkeeping (with Inventory),
# and take the modules off again. Three times:
#   alone     pan_rental only, so without Inventory, Website and the timeline
#   with      everything here but pan_rental_planning, with Inventory, the website and the timeline
#   planning  everything, with Planning as well: the tests of pan_rental, pan_rental_stock and pan_rental_planning
#
# Default: the official Odoo image, Docker only (CI and laptops).
# GANTT=/path/to/odoo-open-planning: where pan_web_gantt is, the timeline of
#   Open Planning, and Planning itself. Default the folder beside this one; not there, it is fetched
#   from GitHub (GANTT_REF, default main). It is never copied into this repository.
# ODOO_SRC=/path/to/odoo ODOO_PYTHON=/path/to/python: a local Odoo instead,
#   against the Postgres in DB_HOST/DB_USER/DB_PASSWORD (default localhost,
#   odoo, odoo).
# RUNS="alone": only that one.
# RANDOM_STEPS / RANDOM_SEED: how long and which random run (300, 1).
# ODOO_IMAGE / PG_IMAGE override the images (e.g. a registry mirror).
# CI_NAME: the name its containers and network start with.
set -euo pipefail
here="$(cd "$(dirname "$0")/.." && pwd)"
runs="${RUNS:-alone with planning}"
work="$(mktemp -d)"
net="${CI_NAME:-open-rental-ci}-$$"
made=()
cleanup() {
  if [[ -z "${ODOO_SRC:-}" ]]; then
    docker rm -f -v "$net-odoo" "$net-db" >/dev/null 2>&1 || true
    docker volume rm "$net-data" >/dev/null 2>&1 || true
    docker network rm "$net" >/dev/null 2>&1 || true
  else
    for db in "${made[@]}"; do
      PGPASSWORD="${DB_PASSWORD:-odoo}" dropdb -h "${DB_HOST:-localhost}" -U "${DB_USER:-odoo}" --if-exists "$db" || true
    done
  fi
  rm -rf "$work"
}
trap cleanup EXIT
fail() { echo "FAILED: $1"; exit 1; }

gantt="${GANTT:-$here/../odoo-open-planning}"
if [[ " $runs " =~ \ (with|planning)\  && ! -d "$gantt/pan_web_gantt" ]]; then
  [[ -z "${GANTT:-}" ]] || fail "no pan_web_gantt in $GANTT."
  gantt="$work/planning"
  git clone -q --depth 1 --branch "${GANTT_REF:-main}" https://github.com/pantalytics/odoo-open-planning "$gantt"
  [[ -d "$gantt/pan_web_gantt" ]] || fail "no pan_web_gantt in odoo-open-planning at ${GANTT_REF:-main}."
fi
# Planning is there to be installed; only the run `planning` does.
mkdir "$work/addons"
for module in pan_web_gantt pan_web_gantt_resource pan_planning pan_planning_sale; do
  if [[ -d "$gantt/$module" ]]; then
    cp -r "$gantt/$module" "$work/addons/"
  elif [[ " $runs " == *" planning "* ]]; then
    fail "no $module in $gantt."
  fi
done
chmod -R a+rX "$work"

if [[ -z "${ODOO_SRC:-}" ]]; then
  docker network create "$net" >/dev/null
  docker run -d --name "$net-db" --network "$net" \
    -e POSTGRES_USER=odoo -e POSTGRES_PASSWORD=odoo -e POSTGRES_DB=postgres "${PG_IMAGE:-postgres:16}" \
    -c fsync=off -c full_page_writes=off >/dev/null
  for _ in $(seq 1 30); do docker exec "$net-db" pg_isready -U odoo >/dev/null 2>&1 && break; sleep 1; done
fi

# odoo DATABASE ARGS...: ARGS as for odoo-bin, `shell` first when it is a shell.
odoo() {
  local db="$1" command=()
  shift
  [[ "$1" == shell ]] && { command=(shell); shift; }
  if [[ -n "${ODOO_SRC:-}" ]]; then
    "${ODOO_PYTHON:-python3}" "$ODOO_SRC/odoo-bin" "${command[@]}" -d "$db" \
      --db_host="${DB_HOST:-localhost}" --db_user="${DB_USER:-odoo}" --db_password="${DB_PASSWORD:-odoo}" \
      --addons-path="$ODOO_SRC/addons,$here,$work/addons" --http-port="${HTTP_PORT:-18570}" "$@"
  else
    # The image's entrypoint takes the database from HOST / USER / PASSWORD and waits for it.
    docker run --rm -i --name "$net-odoo" --network "$net" -v "$here:/mnt/extra-addons:ro" -v "$work/addons:/mnt/gantt:ro" \
      -v "$net-data:/var/lib/odoo" -e HOST="$net-db" -e USER=odoo -e PASSWORD=odoo "${ODOO_IMAGE:-odoo:19.0}" \
      odoo "${command[@]}" -d "$db" \
      --addons-path=/usr/lib/python3/dist-packages/odoo/addons,/mnt/extra-addons,/mnt/gantt "$@"
  fi
}

# run NAME INSTALL OURS: install, test, rent and uninstall in a database of its own.
run() {
  local name="$1" install="$2" ours="$3" db="rental_ci_$1_$$" log="$work/$1.log" code=0 summary bad module
  made+=("$db")
  echo "== $name: $install"
  odoo "$db" -i "$install" --test-enable --test-tags="/${ours//,/,/}" --stop-after-init --log-level=test \
    </dev/null 2>&1 | tee "$log" || code=$?
  summary="$(grep -E "[0-9]+ failed, [0-9]+ error\(s\) of [0-9]+ tests" "$log" | tail -1 || true)"
  echo "summary $name: ${summary:-none}"
  [[ -n "$summary" ]] || fail "no test summary, the tests did not run (exit code $code)."
  [[ "$summary" =~ \ 0\ failed,\ 0\ error ]] || fail "tests failed."
  (( code == 0 )) || fail "Odoo stopped with exit code $code."
  bad="$(grep -E "odoo\.addons\.[a-z0-9_.]+: skipped " "$log" || true)"
  [[ -z "$bad" ]] || { echo "$bad"; fail "tests were skipped."; }
  for module in ${ours//,/ }; do
    grep -qE "odoo\.addons\.$module\.tests\..*Starting " "$log" || fail "no test of $module ran."
  done
  if [[ ",$ours," == *",pan_rental_stock,"* ]]; then
    { echo "SEED, STEPS = ${RANDOM_SEED:-1}, ${RANDOM_STEPS:-300}"; cat "$here"/tools/random_run/*.py; } \
      | odoo "$db" shell --no-http --log-level=error >"$log" 2>&1 || { tail -40 "$log"; fail "the random run stopped."; }
    grep "^RANDOM RUN:" "$log" || { tail -40 "$log"; fail "the random run did not finish."; }
    grep -q "^RANDOM RUN:.* 0 differences" "$log" || { grep "^DIFFERENCE" "$log" | head -20; fail "the random run found differences."; }
  fi
  odoo "$db" shell --no-http --log-level=info <"$here/tools/ci_uninstall.py" >"$log" 2>&1 \
    || { tail -40 "$log"; fail "uninstall stopped."; }
  bad="$(grep -E " (WARNING|ERROR|CRITICAL) |LEFT BEHIND|NOT CLEAN|Traceback|Error:" "$log" || true)"
  [[ -z "$bad" ]] && grep -q "^.*UNINSTALLED" "$log" || { echo "$bad"; tail -20 "$log"; fail "the uninstall was not clean."; }
  echo "uninstall $name: clean"
}

all=""
for file in "$here"/*/__manifest__.py; do
  [[ "$file" == */pan_rental_planning/* ]] || all+="${all:+,}$(basename "$(dirname "$file")")"
done
[[ " $runs " != *" alone "* ]] || run alone pan_rental pan_rental
[[ " $runs " != *" with "* ]] || run with "$all" "$all"
[[ " $runs " != *" planning "* ]] || run planning "$all,pan_rental_planning" pan_rental,pan_rental_stock,pan_rental_planning
