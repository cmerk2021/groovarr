#!/bin/sh
# linuxserver-style entrypoint: run as PUID/PGID, only chown /config (never the library).
set -eu

PUID="${PUID:-1000}"
PGID="${PGID:-1000}"
UMASK="${UMASK:-002}"

if [ "$(id -u)" = "0" ]; then
    if getent group groovarr >/dev/null 2>&1; then
        groupmod -o -g "$PGID" groovarr
    else
        groupadd -o -g "$PGID" groovarr
    fi
    if id groovarr >/dev/null 2>&1; then
        usermod -o -u "$PUID" -g "$PGID" groovarr
    else
        useradd -o -u "$PUID" -g "$PGID" -d /config -s /usr/sbin/nologin -M groovarr
    fi

    mkdir -p /config
    # /config is Groovarr's own data: make sure it is ours.
    if ! chown -R "$PUID:$PGID" /config 2>/dev/null || ! chmod 0750 /config 2>/dev/null; then
        echo "WARNING: could not take ownership of /config (on SELinux hosts add ':Z' to the volume)." >&2
    fi

    for d in /music /downloads; do
        if [ -d "$d" ] && ! gosu "$PUID:$PGID" test -w "$d"; then
            echo "WARNING: $d is not writable by PUID=$PUID PGID=$PGID. Fix ownership on the host or set PUID/PGID to match slskd/Navidrome." >&2
        fi
    done

    umask "$UMASK"
    echo "Starting Groovarr as uid=$PUID gid=$PGID (umask $UMASK)"
    exec gosu "$PUID:$PGID" "$@"
fi

umask "$UMASK"
exec "$@"
