#!/bin/sh
# Restarts an OpenWrt internet connection that has had no IPv4 address for about 3 minutes.
#
# On PPPoE the provider can end the IPv4 half of a connection while the IPv6 half stays up.
# OpenWrt then never retries by itself. This does the same as pressing Restart on the
# interface in LuCI. If that doesn't help, it waits longer each time (5, 10, 20, then every
# 30 minutes). It leaves the interface alone if it was stopped on purpose or the cable is out.
#
#   sh wan-watchdog.sh install [interface]   install and start it (the interface defaults to wan)
#   wan-watchdog uninstall                   remove it
#   logread -e wan-watchdog                  see what it did

INSTALL_PATH="/usr/bin/wan-watchdog"
SERVICE="/etc/init.d/wan-watchdog"
KEEP_LIST="/etc/sysupgrade.conf"

die() { echo "wan-watchdog: $*" >&2; exit 1; }

say() { logger -t wan-watchdog "$*"; }

reset() { missing=0; next=3; wait=5; }

watch() {	# interface, seconds between checks
	local iface="$1" tick="${2:-60}" status dev missing next wait
	reset
	while sleep "$tick"; do
		status="$(ubus call "network.interface.$iface" status 2>/dev/null)" || continue
		if [ -n "$(echo "$status" | jsonfilter -e '@["ipv4-address"][0].address' 2>/dev/null)" ]; then
			[ "$missing" -ge 3 ] && say "$iface has an IPv4 address again"
			reset
			continue
		fi
		dev="$(echo "$status" | jsonfilter -e '@.device' 2>/dev/null)"
		if [ "$(echo "$status" | jsonfilter -e '@.autostart' 2>/dev/null)" != true ] ||
			[ "$(cat "/sys/class/net/$dev/carrier" 2>/dev/null)" = 0 ]; then
			reset
			continue
		fi
		missing=$((missing + 1))
		[ "$missing" -ge "$next" ] || continue
		say "$iface has had no IPv4 address for $missing checks, restarting it"
		ifup "$iface"
		next=$((missing + wait))
		wait=$((wait * 2))
		[ "$wait" -gt 30 ] && wait=30
	done
}

remove_keep() {
	[ -f "$KEEP_LIST" ] && sed -i '\#^/.*/\(S99\)\{0,1\}wan-watchdog$#d' "$KEEP_LIST"
	return 0
}

do_install() {
	local iface="${1:-wan}"
	case "$iface" in
	*[!A-Za-z0-9_]*) die "'$iface' isn't a valid interface name" ;;
	esac
	ubus call "network.interface.$iface" status >/dev/null 2>&1 ||
		die "there is no interface called '$iface' (see Network > Interfaces in LuCI)"

	[ "$0" -ef "$INSTALL_PATH" ] || cp "$0" "$INSTALL_PATH" || die "couldn't write $INSTALL_PATH"
	cat > "$SERVICE" <<-INIT || die "couldn't write $SERVICE"
		#!/bin/sh /etc/rc.common
		START=99
		USE_PROCD=1
		start_service() {
			procd_open_instance
			procd_set_param command $INSTALL_PATH watch $iface
			procd_set_param respawn
			procd_close_instance
		}
	INIT
	chmod 755 "$INSTALL_PATH" "$SERVICE"

	# Keep it through firmware upgrades.
	remove_keep
	printf '%s\n' "$INSTALL_PATH" "$SERVICE" /etc/rc.d/S99wan-watchdog >> "$KEEP_LIST"

	"$SERVICE" enable
	"$SERVICE" stop 2>/dev/null
	"$SERVICE" start
	sleep 2
	[ "$("$SERVICE" status)" = running ] || die "it was installed but isn't running; see logread"
	echo "Installed and running. It checks '$iface' every minute."
}

do_uninstall() {
	if [ -f "$SERVICE" ]; then
		"$SERVICE" stop 2>/dev/null
		"$SERVICE" disable
	fi
	remove_keep
	rm -f "$SERVICE" "$INSTALL_PATH"
	echo "Removed the WAN watchdog."
}

case "$1" in
install) do_install "$2" ;;
uninstall) do_uninstall ;;
watch) watch "${2:-wan}" "$3" ;;
*) die "unknown option '$1' (use install or uninstall)" ;;
esac
