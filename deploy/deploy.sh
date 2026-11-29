#!/usr/bin/env bash
# Deploy origin/main to the Raspberry Pi. Run it from this repo on the Mac, on the home
# network (the Pi only accepts ssh from the LAN):
#
#   deploy/deploy.sh
#
# The same file runs on both ends. On the Mac it builds the frontend from a clean export
# of HEAD and rsyncs that over; then it runs itself on the Pi with --on-pi, which installs
# the Python dependencies, backs up and migrates the database, and restarts the service.
# coach and menuplanner carry the same script; only the settings block differs.
set -euo pipefail

# ---- Settings ---------------------------------------------------------------------------
APP=coach                          # systemd unit, /srv/$APP, ~/backups/$APP
PI=pi                              # Host alias in ~/.ssh/config
SITE=coach.baldivieso.com
PY_DIR=backend                     # where pyproject.toml and uv.lock live
PYTHON=3.14
UV_EXTRA=""                        # extra `uv sync` flags
DB_VAR=COACH_DB                    # the env var holding the database path
EXTRA_MANAGE=""                    # manage.py commands to run after migrate
HEALTH_PATH=/.well-known/oauth-protected-resource
HEALTH_EXPECT=https://coach.baldivieso.com/mcp   # the MCP resource id; wrong = Claude breaks
KEEP=/backend/staticfiles/         # made on the Pi by collectstatic; rsync leaves it alone
build_frontend() { (cd frontend && npm ci --no-audit --no-fund && npm run build); }
# -----------------------------------------------------------------------------------------

say() { printf '\n==> %s\n' "$1"; }

on_mac() {
    cd "$(git rev-parse --show-toplevel)"

    say "Checking what ships"
    git fetch --quiet origin main
    if [ "$(git rev-parse HEAD)" != "$(git rev-parse origin/main)" ]; then
        echo "HEAD is not origin/main. Push it, or check out main, first." >&2
        exit 1
    fi
    if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
        echo "(Uncommitted changes stay here. This ships $(git rev-parse --short HEAD).)"
    fi
    if ! ssh -o ConnectTimeout=5 "$PI" true; then
        echo "Can't reach $PI. Deploys only work from the home network." >&2
        exit 1
    fi

    say "Building $(git rev-parse --short HEAD) from a clean export"
    stage=$(mktemp -d)
    # mktemp makes it 700, and rsync -a copies that onto /srv/$APP/app, where nginx
    # (www-data) has to get through to read the static files.
    chmod 755 "$stage"
    trap 'rm -rf "$stage"' EXIT
    git archive HEAD | tar -x -C "$stage"
    git rev-parse HEAD > "$stage/REVISION"
    (cd "$stage" && build_frontend)

    say "Copying to the Pi"
    # What git tracks, plus the build. --delete drops files deleted from the repo;
    # excluded paths are neither sent nor deleted.
    rsync -az --delete --exclude=node_modules/ --exclude="$KEEP" "$stage/" "$PI:/srv/$APP/app/"

    ssh "$PI" "bash /srv/$APP/app/deploy/deploy.sh --on-pi"

    say "Copying backups to this Mac"
    mkdir -p "$HOME/Backups/pi/$APP"
    rsync -a "$PI:backups/$APP/" "$HOME/Backups/pi/$APP/"

    printf '\n==> Deployed %s to https://%s/\n' "$(git rev-parse --short HEAD)" "$SITE"
}

on_pi() {
    local root=/srv/$APP
    local uv=$HOME/.local/bin/uv
    cd "$root/app"

    say "Checking $root/env against deploy/env.example"
    local missing
    missing=$(comm -23 <(grep -oE '^[A-Z_]+=' deploy/env.example | tr -d = | sort) \
                       <(grep -oE '^[A-Z_]+=' "$root/env" | tr -d = | sort))
    if [ -n "$missing" ]; then
        echo "$root/env is missing: $missing (see deploy/env.example)" >&2
        exit 1
    fi
    set -a; . "$root/env"; set +a
    local db=${!DB_VAR}
    py() { "$root/venv/bin/python" "$@" </dev/null; }

    if [ -f "$db" ]; then
        say "Backing up the database"
        mkdir -p "$HOME/backups/$APP"
        # Not cp: .backup is a consistent copy even of a database mid-write.
        sqlite3 "$db" ".backup '$HOME/backups/$APP/$APP-predeploy-$(date +%F-%H%M%S).sqlite3'"
    fi

    say "Python dependencies"
    # Into $root/venv, outside the rsynced tree. No dev tools. Precompiled, because the
    # service can't write __pycache__ (ProtectSystem=strict).
    # shellcheck disable=SC2086 # UV_EXTRA is deliberately word-split
    (cd "$PY_DIR" && UV_PROJECT_ENVIRONMENT="$root/venv" "$uv" sync --quiet --frozen \
        --no-dev $UV_EXTRA --python "$PYTHON" --compile-bytecode)

    say "Migrating"
    py backend/manage.py migrate --noinput
    for cmd in $EXTRA_MANAGE; do py backend/manage.py "$cmd"; done

    say "Collecting static files"
    py backend/manage.py collectstatic --noinput >/dev/null

    say "Installing the nginx site and systemd unit"
    # Links to the files in deploy/, so what runs is what's committed.
    sudo ln -sfn "$root/app/deploy/nginx.conf" "/etc/nginx/sites-enabled/$APP"
    [ -L "/etc/systemd/system/$APP.service" ] || sudo systemctl link "$root/app/deploy/$APP.service"
    sudo systemctl daemon-reload
    sudo systemctl enable --quiet "$APP"
    sudo nginx -t -q
    sudo systemctl reload nginx

    say "Restarting $APP"
    sudo systemctl restart "$APP"

    say "Checking it answers"
    # Through nginx, as cloudflared would reach it.
    local out="" code=""
    for _ in $(seq 1 20); do
        out=$(curl -s -H "Host: $SITE" -w '\n%{http_code}' "http://127.0.0.1$HEALTH_PATH" || true)
        code=${out##*$'\n'}
        if [ "$code" = 200 ] && [[ $out == *"$HEALTH_EXPECT"* ]]; then return 0; fi
        sleep 1
    done
    echo "$SITE$HEALTH_PATH answered '$code'. Recent logs:" >&2
    sudo journalctl -u "$APP" -n 30 --no-pager >&2
    exit 1
}

if [ "${1:-}" = --on-pi ]; then on_pi; else on_mac; fi
