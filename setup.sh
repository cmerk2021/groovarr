#!/usr/bin/env bash
# =============================================================================
# Groovarr setup
#
#   ./setup.sh                    interactive install / reconfigure (re-runnable)
#   ./setup.sh --non-interactive  read everything from environment variables
#   ./setup.sh upgrade            pull the latest version, rebuild and restart (keeps all your settings)
#   ./setup.sh uninstall [--yes]  remove Groovarr (never touches your music)
#   ./setup.sh --help
# =============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

ENV_FILE="$SCRIPT_DIR/.env"
COMPOSE_FILE="$SCRIPT_DIR/docker-compose.yml"
CONTAINER_NAME="groovarr"
DEFAULT_IMAGE="groovarr:local"

NON_INTERACTIVE=0
ASSUME_YES=0
MODE="install"

# ----------------------------------------------------------------------------- ui
if [ -t 1 ]; then
    C_B=$'\033[1m'; C_G=$'\033[32m'; C_Y=$'\033[33m'; C_R=$'\033[31m'; C_C=$'\033[36m'; C_0=$'\033[0m'
else
    C_B=""; C_G=""; C_Y=""; C_R=""; C_C=""; C_0=""
fi
info()  { printf '%s\n' "${C_C}==>${C_0} $*"; }
ok()    { printf '%s\n' "${C_G}  ✓${C_0} $*"; }
warn()  { printf '%s\n' "${C_Y}  !${C_0} $*" >&2; }
err()   { printf '%s\n' "${C_R}  ✗${C_0} $*" >&2; }
die()   { err "$*"; exit 1; }
title() { printf '\n%s\n' "${C_B}$*${C_0}"; }

usage() {
    sed -n '2,11p' "$0" | sed 's/^# \{0,1\}//'
    cat <<'EOF'

Environment variables used by --non-interactive (required: MUSIC_PATH, DOWNLOADS_PATH):
  PUID PGID TZ GROOVARR_PORT GROOVARR_IMAGE CONFIG_PATH MUSIC_PATH DOWNLOADS_PATH ORIGINALS_PATH
  SLSKD_URL SLSKD_API_KEY SLSKD_USERNAME SLSKD_PASSWORD SLSKD_DOWNLOAD_PATH SLSKD_SHARE_SCAN
  NAVIDROME_URL NAVIDROME_USERNAME NAVIDROME_PASSWORD
  SPOTIFY_CLIENT_ID SPOTIFY_CLIENT_SECRET SPOTIFY_MARKET
  LIBRARY_FORMAT REPLAYGAIN_TARGET LYRICS_MODE MIN_FREE_GB LOG_LEVEL DOCKER_NETWORKS SKIP_START
EOF
}

# ----------------------------------------------------------------------- args
while [ $# -gt 0 ]; do
    case "$1" in
        uninstall) MODE="uninstall" ;;
        upgrade) MODE="upgrade" ;;
        --non-interactive|-n) NON_INTERACTIVE=1 ;;
        --yes|-y) ASSUME_YES=1 ;;
        -h|--help) usage; exit 0 ;;
        *) usage; die "unknown argument: $1" ;;
    esac
    shift
done

# -------------------------------------------------------------- value helpers
declare -A VAL=()
ENV_KEYS=(
    PUID PGID TZ UMASK GROOVARR_PORT GROOVARR_IMAGE CONFIG_PATH MUSIC_PATH DOWNLOADS_PATH ORIGINALS_PATH
    SLSKD_URL SLSKD_API_KEY SLSKD_USERNAME SLSKD_PASSWORD SLSKD_DOWNLOAD_PATH SLSKD_SHARE_SCAN
    NAVIDROME_URL NAVIDROME_USERNAME NAVIDROME_PASSWORD
    SPOTIFY_CLIENT_ID SPOTIFY_CLIENT_SECRET SPOTIFY_MARKET
    LIBRARY_FORMAT REPLAYGAIN_TARGET LYRICS_MODE MIN_FREE_GB LOG_LEVEL
    GROOVARR_COOKIE_SECURE GROOVARR_MOCK_SERVICES DOCKER_NETWORKS
)
SECRET_KEYS=" SLSKD_API_KEY SLSKD_PASSWORD NAVIDROME_PASSWORD SPOTIFY_CLIENT_SECRET "

is_secret() { [[ "$SECRET_KEYS" == *" $1 "* ]]; }

load_env_file() {
    # Parse KEY=VALUE lines without executing the file.
    local line key value
    [ -f "$ENV_FILE" ] || return 0
    while IFS= read -r line || [ -n "$line" ]; do
        [[ "$line" =~ ^[[:space:]]*# ]] && continue
        [[ "$line" =~ ^[[:space:]]*([A-Z_][A-Z0-9_]*)=(.*)$ ]] || continue
        key="${BASH_REMATCH[1]}"; value="${BASH_REMATCH[2]}"
        if [[ "$value" =~ ^\"(.*)\"$ ]]; then
            value="${BASH_REMATCH[1]}"; value="${value//\\\$/\$}"; value="${value//\\\"/\"}"; value="${value//\\\\/\\}"
        elif [[ "$value" =~ ^\'(.*)\'$ ]]; then value="${BASH_REMATCH[1]}"; fi
        VAL[$key]="$value"
    done < "$ENV_FILE"
}

# ask KEY "Prompt" "default" [secret] [required]
ask() {
    local key="$1" prompt="$2" def="${3:-}" secret="${4:-}" required="${5:-}"
    local cur="${VAL[$key]:-$def}" shown answer
    if [ "$NON_INTERACTIVE" = 1 ]; then
        VAL[$key]="${!key:-$cur}"
        if [ -n "$required" ] && [ -z "${VAL[$key]}" ]; then die "$key is required (set it in the environment)"; fi
        return 0
    fi
    while true; do
        if [ -n "$secret" ] && [ -n "$cur" ]; then shown="(saved, Enter to keep)"; else shown="${cur:+[$cur]}"; fi
        if [ -n "$secret" ]; then
            read -r -s -p "  $prompt $shown: " answer; echo
        else
            read -r -p "  $prompt $shown: " answer
        fi
        answer="${answer:-$cur}"
        if [ -n "$required" ] && [ -z "$answer" ]; then warn "a value is required"; continue; fi
        VAL[$key]="$answer"
        return 0
    done
}

setdefault() { # setdefault KEY default  (env var wins in --non-interactive mode)
    local key="$1" def="$2"
    if [ "$NON_INTERACTIVE" = 1 ] && [ -n "${!key:-}" ]; then VAL[$key]="${!key}"; return; fi
    : "${VAL[$key]:=$def}"
}

confirm() { # confirm "Question" default(y|n)
    local q="$1" def="${2:-y}" a
    if [ "$NON_INTERACTIVE" = 1 ] || [ "$ASSUME_YES" = 1 ]; then [ "$def" = y ]; return; fi
    if [ "$def" = y ]; then read -r -p "  $q [Y/n]: " a; a="${a:-y}"; else read -r -p "  $q [y/N]: " a; a="${a:-n}"; fi
    [[ "$a" =~ ^[Yy] ]]
}

abspath() { # resolve a path relative to the script dir without requiring it to exist
    local p="$1"
    case "$p" in
        "") echo "" ;;
        /*) echo "$p" ;;
        "~"*) echo "${HOME}${p#\~}" ;;
        *) echo "$SCRIPT_DIR/${p#./}" ;;
    esac
}

# ------------------------------------------------------------------- docker
COMPOSE=()
check_docker() {
    title "Checking Docker"
    command -v docker >/dev/null 2>&1 || die "Docker is not installed. See https://docs.docker.com/engine/install/"
    docker info >/dev/null 2>&1 || die "Cannot talk to the Docker daemon (is it running, and is your user in the 'docker' group?)"
    ok "Docker $(docker version --format '{{.Server.Version}}' 2>/dev/null || echo '?')"
    if docker compose version >/dev/null 2>&1; then
        COMPOSE=(docker compose)
    elif command -v docker-compose >/dev/null 2>&1; then
        COMPOSE=(docker-compose)
    else
        die "Docker Compose is not installed. See https://docs.docker.com/compose/install/"
    fi
    ok "Compose: $("${COMPOSE[@]}" version --short 2>/dev/null || echo present)"
}

find_container() { # find_container regex -> first running container whose name or image matches
    docker ps --format '{{.Names}}\t{{.Image}}' 2>/dev/null | awk -v re="$1" 'BEGIN{IGNORECASE=1} $1 ~ re || $2 ~ re {print $1; exit}' || true
}

container_ids() { # prints "uid gid" for a container, best effort
    local c="$1" user env_uid env_gid
    user="$(docker inspect -f '{{.Config.User}}' "$c" 2>/dev/null || true)"
    if [[ "$user" =~ ^([0-9]+):([0-9]+)$ ]]; then echo "${BASH_REMATCH[1]} ${BASH_REMATCH[2]}"; return; fi
    env_uid="$(docker inspect -f '{{range .Config.Env}}{{println .}}{{end}}' "$c" 2>/dev/null | sed -n 's/^PUID=//p' | head -1)"
    env_gid="$(docker inspect -f '{{range .Config.Env}}{{println .}}{{end}}' "$c" 2>/dev/null | sed -n 's/^PGID=//p' | head -1)"
    if [ -n "$env_uid" ] && [ -n "$env_gid" ]; then echo "$env_uid $env_gid"; return; fi
    if [[ "$user" =~ ^([0-9]+)$ ]]; then echo "${BASH_REMATCH[1]} ${BASH_REMATCH[1]}"; return; fi
    # docker top needs a pid column in the ps output, or it errors out
    docker top "$c" -eo pid,uid,gid 2>/dev/null | awk 'NR==2 && $2 != 0 {print $2, $3}' || true
}

container_networks() {
    docker inspect -f '{{range $k, $v := .NetworkSettings.Networks}}{{$k}} {{end}}' "$1" 2>/dev/null \
        | tr ' ' '\n' | grep -vE '^(bridge|host|none|)$' || true
}

mount_source() { # mount_source container dest-regex -> host path of first matching mount
    docker inspect -f '{{range .Mounts}}{{.Source}}{{"\t"}}{{.Destination}}{{"\n"}}{{end}}' "$1" 2>/dev/null \
        | awk -F'\t' -v re="$2" '$2 ~ re {print $1 "\t" $2; exit}' || true
}

published_port() { # published_port container internal_port -> host port
    docker port "$1" "$2/tcp" 2>/dev/null | head -1 | sed 's/.*://' || true
}

# ---------------------------------------------------------- connection tests
HTTP() { curl -fsS --max-time 10 "$@"; }

url_for_host_test() { # map http://container:port -> http://127.0.0.1:published if needed
    local url="$1" container="$2" port="$3" host pub
    host="$(echo "$url" | sed -E 's#^[a-z]+://([^/:]+).*#\1#')"
    if getent hosts "$host" >/dev/null 2>&1 || [ "$host" = "localhost" ] || [[ "$host" =~ ^[0-9.]+$ ]]; then
        echo "$url"; return
    fi
    if [ -n "$container" ] && [ "$host" = "$container" ]; then
        pub="$(published_port "$container" "$port")"
        if [ -n "$pub" ]; then echo "http://127.0.0.1:$pub"; return; fi
    fi
    echo ""
}

test_slskd() {
    local base
    base="$(url_for_host_test "${VAL[SLSKD_URL]}" "${SLSKD_CONTAINER:-}" 5030)"
    if [ -z "$base" ]; then warn "slskd: ${VAL[SLSKD_URL]} isn't reachable from this host; it will be tested in the web wizard"; return 0; fi
    if [ -n "${VAL[SLSKD_API_KEY]:-}" ]; then
        if HTTP -H "X-API-Key: ${VAL[SLSKD_API_KEY]}" "$base/api/v0/application" >/dev/null 2>&1; then ok "slskd: API key accepted"
        else warn "slskd: request with the API key failed (check the key and that slskd's web API is enabled)"; fi
    elif [ -n "${VAL[SLSKD_USERNAME]:-}" ]; then
        if HTTP -H 'Content-Type: application/json' \
            -d "{\"username\":\"${VAL[SLSKD_USERNAME]}\",\"password\":\"${VAL[SLSKD_PASSWORD]:-}\"}" \
            "$base/api/v0/session" >/dev/null 2>&1; then ok "slskd: username/password accepted"
        else warn "slskd: login failed"; fi
    else
        warn "slskd: no credentials entered yet"
    fi
}

test_navidrome() {
    local base salt token
    base="$(url_for_host_test "${VAL[NAVIDROME_URL]}" "${NAVIDROME_CONTAINER:-}" 4533)"
    if [ -z "$base" ]; then warn "Navidrome: ${VAL[NAVIDROME_URL]} isn't reachable from this host; it will be tested in the web wizard"; return 0; fi
    [ -n "${VAL[NAVIDROME_USERNAME]:-}" ] || { warn "Navidrome: no username entered yet"; return 0; }
    salt="$(head -c 6 /dev/urandom | od -An -tx1 | tr -d ' \n')"
    token="$(printf '%s%s' "${VAL[NAVIDROME_PASSWORD]:-}" "$salt" | md5sum | cut -d' ' -f1)"
    if HTTP -G "$base/rest/ping.view" --data-urlencode "u=${VAL[NAVIDROME_USERNAME]}" \
        -d "t=$token" -d "s=$salt" -d v=1.16.1 -d c=groovarr-setup -d f=json 2>/dev/null | grep -q '"status":"ok"'; then
        ok "Navidrome: login OK"
    else
        warn "Navidrome: ping failed (check URL, username and password)"
    fi
}

test_spotify() {
    [ -n "${VAL[SPOTIFY_CLIENT_ID]:-}" ] && [ -n "${VAL[SPOTIFY_CLIENT_SECRET]:-}" ] || { warn "Spotify: no credentials entered yet"; return 0; }
    if HTTP -u "${VAL[SPOTIFY_CLIENT_ID]}:${VAL[SPOTIFY_CLIENT_SECRET]}" -d grant_type=client_credentials \
        https://accounts.spotify.com/api/token 2>/dev/null | grep -q access_token; then
        ok "Spotify: credentials accepted"
    else
        warn "Spotify: credentials rejected or accounts.spotify.com unreachable"
    fi
}

# ------------------------------------------------------------- write files
quote_env() { # quote a value for .env so Compose reads it literally
    local v="$1"
    if [[ "$v" != *"'"* ]]; then printf "'%s'" "$v"; return; fi
    v="${v//\\/\\\\}"; v="${v//\"/\\\"}"; v="${v//\$/\\\$}"
    printf '"%s"' "$v"
}

write_env() {
    local tmp
    tmp="$(mktemp "$SCRIPT_DIR/.env.XXXXXX")"
    chmod 600 "$tmp"
    {
        echo "# Written by setup.sh on $(date -u +%Y-%m-%dT%H:%M:%SZ). Re-run ./setup.sh to change values."
        echo "# Connection values only seed Groovarr's settings on first start; afterwards use the web UI."
        for k in "${ENV_KEYS[@]}"; do
            printf '%s=%s\n' "$k" "$(quote_env "${VAL[$k]:-}")"
        done
    } > "$tmp"
    mv -f "$tmp" "$ENV_FILE"
    chmod 600 "$ENV_FILE"
    ok "wrote $ENV_FILE (mode 600)"
}

write_compose() {
    local image="${VAL[GROOVARR_IMAGE]:-$DEFAULT_IMAGE}" nets=() n
    read -r -a nets <<< "${VAL[DOCKER_NETWORKS]:-}"
    if [ -f "$COMPOSE_FILE" ]; then cp -f "$COMPOSE_FILE" "$COMPOSE_FILE.bak"; fi
    {
        echo "# Generated by setup.sh — re-run ./setup.sh to regenerate (previous version saved as .bak)."
        echo "services:"
        echo "  groovarr:"
        echo "    image: $image"
        if [ "$image" = "$DEFAULT_IMAGE" ]; then echo "    build: ."; fi
        echo "    container_name: $CONTAINER_NAME"
        echo "    restart: unless-stopped"
        echo "    env_file: .env"
        echo "    ports:"
        echo "      - \"\${GROOVARR_PORT:-8484}:8484\""
        echo "    volumes:"
        echo "      - \${CONFIG_PATH}:/config"
        echo "      - \${MUSIC_PATH}:/music"
        echo "      - \${DOWNLOADS_PATH}:/downloads"
        if [ -n "${VAL[ORIGINALS_PATH]:-}" ]; then echo "      - \${ORIGINALS_PATH}:/music-originals"; fi
        if [ ${#nets[@]} -gt 0 ]; then
            echo "    networks:"
            echo "      - default"
            for n in "${nets[@]}"; do echo "      - $n"; done
            echo "networks:"
            for n in "${nets[@]}"; do echo "  $n:"; echo "    external: true"; done
        fi
    } > "$COMPOSE_FILE"
    ok "wrote $COMPOSE_FILE"
}

# ------------------------------------------------------------------- install
detect_services() {
    title "Looking for slskd and Navidrome containers"
    SLSKD_CONTAINER="$(find_container 'slskd')"
    NAVIDROME_CONTAINER="$(find_container 'navidrome')"
    local nets=() m
    if [ -n "$SLSKD_CONTAINER" ]; then
        ok "found slskd container: $SLSKD_CONTAINER"
        : "${VAL[SLSKD_URL]:=http://$SLSKD_CONTAINER:5030}"
        m="$(mount_source "$SLSKD_CONTAINER" 'downloads')"
        if [ -n "$m" ] && [ -z "${VAL[DOWNLOADS_PATH]:-}" ]; then
            VAL[DOWNLOADS_PATH]="${m%%$'\t'*}"
            ok "slskd downloads folder on the host: ${VAL[DOWNLOADS_PATH]}"
            local dest="${m#*$'\t'}"
            if [ "$dest" != "/downloads" ] && [ -z "${VAL[SLSKD_DOWNLOAD_PATH]:-}" ]; then VAL[SLSKD_DOWNLOAD_PATH]="$dest"; fi
        fi
        while IFS= read -r n; do [ -n "$n" ] && nets+=("$n"); done < <(container_networks "$SLSKD_CONTAINER")
    else
        warn "no running slskd container found (that's fine if slskd runs elsewhere)"
    fi
    if [ -n "$NAVIDROME_CONTAINER" ]; then
        ok "found Navidrome container: $NAVIDROME_CONTAINER"
        : "${VAL[NAVIDROME_URL]:=http://$NAVIDROME_CONTAINER:4533}"
        m="$(mount_source "$NAVIDROME_CONTAINER" '^/music')"
        if [ -n "$m" ] && [ -z "${VAL[MUSIC_PATH]:-}" ]; then
            VAL[MUSIC_PATH]="${m%%$'\t'*}"
            ok "Navidrome music folder on the host: ${VAL[MUSIC_PATH]}"
        fi
        while IFS= read -r n; do [ -n "$n" ] && nets+=("$n"); done < <(container_networks "$NAVIDROME_CONTAINER")
    else
        warn "no running Navidrome container found (that's fine if Navidrome runs elsewhere)"
    fi
    if [ ${#nets[@]} -gt 0 ] && [ -z "${VAL[DOCKER_NETWORKS]:-}" ]; then
        local uniq
        uniq="$(printf '%s\n' "${nets[@]}" | sort -u | tr '\n' ' ' | sed 's/ $//')"
        if confirm "Join Docker network(s) '$uniq' so Groovarr can reach them by container name?" y; then
            VAL[DOCKER_NETWORKS]="$uniq"
        fi
    fi
    local ids src=""
    if [ -n "$SLSKD_CONTAINER" ]; then ids="$(container_ids "$SLSKD_CONTAINER")"; src="slskd"; fi
    if [ -z "${ids:-}" ] && [ -n "$NAVIDROME_CONTAINER" ]; then ids="$(container_ids "$NAVIDROME_CONTAINER")"; src="Navidrome"; fi
    if [ -n "${ids:-}" ] && [ -z "${VAL[PUID]:-}" ]; then
        if confirm "Run Groovarr as UID:GID ${ids% *}:${ids#* } to match $src (recommended for file permissions)?" y; then
            VAL[PUID]="${ids% *}"; VAL[PGID]="${ids#* }"
        fi
    fi
}

validate_dir() { # validate_dir KEY description create_ok
    local key="$1" what="$2" create="${3:-}" p
    p="$(abspath "${VAL[$key]}")"
    VAL[$key]="$p"
    if [ -d "$p" ]; then
        if [ -w "$p" ]; then ok "$what: $p"; else warn "$what: $p exists but is not writable by $(id -un); make sure PUID/PGID can write to it"; fi
        return 0
    fi
    if [ -n "$create" ] && confirm "$what '$p' does not exist. Create it?" y; then
        mkdir -p "$p" && ok "created $p" && return 0
    fi
    if [ "$NON_INTERACTIVE" = 1 ]; then die "$what '$p' does not exist"; fi
    warn "$what '$p' does not exist"
    return 1
}

prompt_all() {
    title "Container"
    ask PUID "User ID to run as (PUID)" "$(id -u)"
    ask PGID "Group ID to run as (PGID)" "$(id -g)"
    ask TZ "Time zone" "$(cat /etc/timezone 2>/dev/null || echo UTC)"
    ask GROOVARR_PORT "Web UI port" "8484"
    ask GROOVARR_IMAGE "Image (groovarr:local builds from this folder)" "$DEFAULT_IMAGE"
    setdefault UMASK 002
    setdefault DOCKER_NETWORKS ""

    title "Folders (host paths)"
    ask CONFIG_PATH "Groovarr data folder (database, cache, key)" "./config" "" required
    until validate_dir CONFIG_PATH "Config folder" create; do VAL[CONFIG_PATH]=""; ask CONFIG_PATH "Groovarr data folder" "./config" "" required; done
    ask MUSIC_PATH "Music library folder (the one Navidrome reads)" "" "" required
    until validate_dir MUSIC_PATH "Music library"; do VAL[MUSIC_PATH]=""; ask MUSIC_PATH "Music library folder" "" "" required; done
    ask DOWNLOADS_PATH "slskd downloads folder" "" "" required
    until validate_dir DOWNLOADS_PATH "slskd downloads"; do VAL[DOWNLOADS_PATH]=""; ask DOWNLOADS_PATH "slskd downloads folder" "" "" required; done
    ask ORIGINALS_PATH "Optional archive for lossless originals (blank = none)" ""
    if [ -n "${VAL[ORIGINALS_PATH]}" ]; then validate_dir ORIGINALS_PATH "Originals archive" create || VAL[ORIGINALS_PATH]=""; fi
    local c m o
    c="$(abspath "${VAL[CONFIG_PATH]}")"; m="$(abspath "${VAL[MUSIC_PATH]}")"; o="$(abspath "${VAL[DOWNLOADS_PATH]}")"
    if [ "$c" = "$m" ] || [ "$c" = "$o" ] || [[ "$m/" == "$c/"* ]] || [[ "$o/" == "$c/"* ]]; then
        die "The config folder must not be (or contain) the music or downloads folder"
    fi

    title "slskd"
    ask SLSKD_URL "slskd URL (as seen from the Groovarr container)" "http://slskd:5030"
    ask SLSKD_API_KEY "slskd API key (blank to use username/password)" "" secret
    if [ -z "${VAL[SLSKD_API_KEY]}" ]; then
        ask SLSKD_USERNAME "slskd web username" ""
        ask SLSKD_PASSWORD "slskd web password" "" secret
    fi
    ask SLSKD_DOWNLOAD_PATH "slskd's own downloads path, only if NOT /downloads (path mapping)" ""
    ask SLSKD_SHARE_SCAN "Trigger an slskd share rescan after imports? (true/false)" "false"
    echo "  Tip: Soulseek works best when you share. Sharing your music folder in slskd's own settings"
    echo "       makes other users far more willing to send you files. Groovarr never changes slskd's config."

    title "Navidrome"
    ask NAVIDROME_URL "Navidrome URL" "http://navidrome:4533"
    ask NAVIDROME_USERNAME "Navidrome username" ""
    ask NAVIDROME_PASSWORD "Navidrome password" "" secret

    title "Spotify (create an app at https://developer.spotify.com/dashboard)"
    ask SPOTIFY_CLIENT_ID "Client ID" ""
    ask SPOTIFY_CLIENT_SECRET "Client secret" "" secret
    ask SPOTIFY_MARKET "Market (country code)" "US"

    title "Library defaults (changeable later in the UI)"
    ask LIBRARY_FORMAT "Library format: mp3_320 | mp3_v0 | aac_256 | opus_160 | flac | keep" "keep"
    ask REPLAYGAIN_TARGET "ReplayGain target LUFS" "-14"
    ask LYRICS_MODE "Lyrics: both | embed | sidecar | off" "both"
    ask MIN_FREE_GB "Pause downloads below this free space (GB)" "5"
    setdefault LOG_LEVEL INFO
    setdefault GROOVARR_COOKIE_SECURE auto
    setdefault GROOVARR_MOCK_SERVICES false
}

do_install() {
    echo "${C_B}Groovarr setup${C_0}"
    check_docker
    command -v curl >/dev/null 2>&1 || warn "curl not found: connection tests will be skipped"

    local reuse=0
    if [ -f "$ENV_FILE" ] && [ "$NON_INTERACTIVE" != 1 ] && existing_install; then
        title "An existing Groovarr install was found"
        echo "  Upgrading keeps your settings, library and database (a backup of the database is made automatically)."
        if confirm "Upgrade it now (git pull, rebuild, restart)?" y; then
            do_upgrade
            return 0
        fi
        info "continuing with the regular setup instead"
    fi
    if [ -f "$ENV_FILE" ]; then
        load_env_file
        if [ "$NON_INTERACTIVE" = 1 ]; then
            info "existing .env found; environment variables override its values"
        else
            title "An existing .env was found"
            echo "  [k] keep it and just (re)start Groovarr"
            echo "  [e] edit values (current values are offered as defaults)"
            echo "  [o] overwrite with fresh answers"
            local choice
            read -r -p "  Choose [k/e/o] (default e): " choice
            case "${choice:-e}" in
                k|K) reuse=1 ;;
                o|O) cp -f "$ENV_FILE" "$ENV_FILE.bak.$(date +%s)"; chmod 600 "$ENV_FILE".bak.*; VAL=() ; ok "old .env backed up" ;;
                *) ;;
            esac
        fi
    fi

    if [ "$reuse" = 0 ]; then
        detect_services
        prompt_all
        if command -v curl >/dev/null 2>&1; then
            title "Testing connections"
            test_slskd; test_navidrome; test_spotify
            echo "  (Anything not tested here can be tested from the setup wizard in the web UI.)"
        fi
        title "Writing configuration"
        write_env
        write_compose
    else
        [ -f "$COMPOSE_FILE" ] || write_compose
    fi

    if [ "${SKIP_START:-0}" = 1 ]; then ok "SKIP_START=1: not starting the container"; return 0; fi
    title "Starting Groovarr"
    local image="${VAL[GROOVARR_IMAGE]:-$DEFAULT_IMAGE}"
    if [ "$image" = "$DEFAULT_IMAGE" ]; then
        info "building the image (first build takes a few minutes)"
        "${COMPOSE[@]}" -f "$COMPOSE_FILE" build
    else
        "${COMPOSE[@]}" -f "$COMPOSE_FILE" pull
    fi
    "${COMPOSE[@]}" -f "$COMPOSE_FILE" up -d
    local port="${VAL[GROOVARR_PORT]:-8484}" ip
    ip="$(hostname -I 2>/dev/null | awk '{print $1}')"
    ip="${ip:-localhost}"
    info "waiting for Groovarr to become healthy"
    for _ in $(seq 1 60); do
        if curl -fsS --max-time 3 "http://127.0.0.1:$port/api/health" >/dev/null 2>&1; then
            ok "Groovarr is running: open http://$ip:$port"
            echo "  The setup wizard will ask you to create the admin account."
            return 0
        fi
        sleep 2
    done
    warn "Groovarr did not answer yet. Check: ${COMPOSE[*]} logs -f groovarr"
}

# ------------------------------------------------------------------- upgrade
existing_install() { # a .env plus a compose file, or an existing groovarr container
    [ -f "$ENV_FILE" ] && { [ -f "$COMPOSE_FILE" ] || docker ps -a --format '{{.Names}}' 2>/dev/null | grep -qx "$CONTAINER_NAME"; }
}

do_upgrade() {
    echo "${C_B}Groovarr upgrade${C_0}"
    check_docker
    [ -f "$ENV_FILE" ] || die "no .env found in $SCRIPT_DIR: this doesn't look like an installed copy. Run ./setup.sh to install."
    load_env_file
    [ -f "$COMPOSE_FILE" ] || { warn "docker-compose.yml is missing; regenerating it from .env"; write_compose; }
    local image="${VAL[GROOVARR_IMAGE]:-$DEFAULT_IMAGE}" port="${VAL[GROOVARR_PORT]:-8484}" config
    config="$(abspath "${VAL[CONFIG_PATH]:-./config}")"

    title "Fetching the latest version"
    if [ -d "$SCRIPT_DIR/.git" ] && command -v git >/dev/null 2>&1; then
        if git pull --ff-only; then ok "source is up to date"
        else die "git pull failed (local changes or diverged history?). Resolve it, then run ./setup.sh upgrade again. Nothing was restarted."; fi
    else
        info "not a git checkout; skipping git pull (the image will be pulled/rebuilt as configured)"
    fi

    title "Rebuilding and restarting"
    info "on first start of a new major version Groovarr backs up its database to $config/backups before migrating"
    if [ "$image" = "$DEFAULT_IMAGE" ]; then
        "${COMPOSE[@]}" -f "$COMPOSE_FILE" build
    else
        "${COMPOSE[@]}" -f "$COMPOSE_FILE" pull
    fi
    "${COMPOSE[@]}" -f "$COMPOSE_FILE" up -d
    info "waiting for Groovarr to become healthy"
    for _ in $(seq 1 60); do
        if curl -fsS --max-time 3 "http://127.0.0.1:$port/api/health" >/dev/null 2>&1; then
            ok "Groovarr is running again: open http://localhost:$port"
            echo "  Your settings, queue and library were kept. See About in the sidebar for the version."
            echo "  To roll back: pin the previous image tag in .env (GROOVARR_IMAGE) and restore the pre-v2 backup (see README)."
            return 0
        fi
        sleep 2
    done
    warn "Groovarr did not answer yet. Check: ${COMPOSE[*]} logs -f groovarr"
}

# ----------------------------------------------------------------- uninstall
do_uninstall() {
    echo "${C_B}Groovarr uninstall${C_0}"
    check_docker
    load_env_file
    local config music downloads originals image
    config="$(abspath "${VAL[CONFIG_PATH]:-./config}")"
    music="${VAL[MUSIC_PATH]:-}"; downloads="${VAL[DOWNLOADS_PATH]:-}"; originals="${VAL[ORIGINALS_PATH]:-}"
    image="${VAL[GROOVARR_IMAGE]:-$DEFAULT_IMAGE}"

    # Safety: only delete a config folder that looks like Groovarr's and isn't a parent of user data.
    local delete_config=1
    case "$config" in "/"|"$HOME"|"$HOME/"|"") delete_config=0 ;; esac
    for p in "$music" "$downloads" "$originals"; do
        [ -n "$p" ] || continue
        p="$(abspath "$p")"
        if [ "$p" = "$config" ] || [[ "$p/" == "$config/"* ]]; then delete_config=0; fi
    done
    if [ -d "$config" ] && [ ! -f "$config/groovarr.db" ] && [ ! -f "$config/secret.key" ] && [ -n "$(ls -A "$config" 2>/dev/null)" ]; then
        delete_config=0
    fi

    title "This will remove:"
    echo "  - the '$CONTAINER_NAME' container and its Compose network"
    echo "  - the Groovarr image ($image)"
    if [ "$delete_config" = 1 ]; then echo "  - Groovarr's data folder: $config (database, cache, encryption key, logs, backups)"
    else echo "  - (NOT the config folder $config: it doesn't look like a Groovarr-only folder; remove it yourself)"; fi
    [ -f "$ENV_FILE" ] && echo "  - $ENV_FILE"
    [ -f "$COMPOSE_FILE" ] && echo "  - $COMPOSE_FILE"
    title "This will NOT touch:"
    echo "  - your music library${music:+ ($music)}, including every audio file, .m3u8 playlist, .lrc lyrics file and cover.jpg"
    echo "  - slskd's downloads folder${downloads:+ ($downloads)}"
    [ -n "$originals" ] && echo "  - the originals archive ($originals)"
    echo "  - slskd, Navidrome, or their configuration"
    echo

    if [ "$ASSUME_YES" != 1 ]; then
        [ "$NON_INTERACTIVE" = 1 ] && die "refusing to uninstall non-interactively without --yes"
        local typed
        read -r -p "  Type 'uninstall' to confirm: " typed
        [ "$typed" = "uninstall" ] || die "aborted; nothing was removed"
    fi

    title "Removing"
    if [ -f "$COMPOSE_FILE" ]; then
        "${COMPOSE[@]}" -f "$COMPOSE_FILE" down --remove-orphans || warn "compose down reported an error"
    fi
    if docker ps -a --format '{{.Names}}' | grep -x "$CONTAINER_NAME" >/dev/null; then docker rm -f "$CONTAINER_NAME" >/dev/null && ok "container removed"; fi

    if [ "$delete_config" = 1 ] && [ -d "$config" ]; then
        if rm -rf -- "$config" 2>/dev/null; then
            ok "removed $config"
        elif docker image inspect "$image" >/dev/null 2>&1; then
            # files are owned by PUID; clean them from inside a throwaway container
            if docker run --rm --entrypoint sh -v "$config:/target" "$image" -c 'rm -rf /target/* /target/.[!.]* /target/..?*'; then
                rmdir "$config" 2>/dev/null || true
                ok "removed $config"
            else
                warn "could not remove $config. Remove it with: sudo rm -rf '$config'"
            fi
        else
            warn "could not remove $config (permission denied). Remove it with: sudo rm -rf '$config'"
        fi
    fi
    if docker image inspect "$image" >/dev/null 2>&1; then
        if docker rmi "$image" >/dev/null; then ok "image $image removed"; else warn "could not remove image $image"; fi
    fi
    rm -f -- "$ENV_FILE" "$ENV_FILE".bak.* "$COMPOSE_FILE.bak"
    [ -f "$COMPOSE_FILE" ] && rm -f -- "$COMPOSE_FILE"
    ok "removed .env and docker-compose.yml"

    title "Done. Groovarr is uninstalled."
    echo "  Your music library, slskd downloads${originals:+, originals archive} and all in-library files"
    echo "  (audio, .m3u8, .lrc, cover.jpg) were left exactly as they were."
}

case "$MODE" in
    uninstall) do_uninstall ;;
    upgrade) do_upgrade ;;
    *) do_install ;;
esac
