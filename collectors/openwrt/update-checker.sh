#!/bin/sh
# Update checker for OpenWrt routers.
#
# Checks whether a newer stable OpenWrt release exists for this router and sends a
# report to the update receiver. It only looks: it never installs or changes firmware.
# Uses tools that ship with OpenWrt, so nothing has to be installed.
#
#   sh update-checker.sh install http://<pi-address>:8765 <token>   set up the daily check
#   update-checker                 check now and send the report
#   update-checker --print         check now and print the report instead
#   update-checker uninstall       remove everything
#
# Settings live in /etc/update-checker.conf. Report format: docs/report-format.md.

COLLECTOR_VERSION="0.2.0"
INSTALL_PATH="/usr/bin/update-checker"
CONFIG="${UPDATE_CHECKER_CONFIG:-/etc/update-checker.conf}"
CRONTAB="/etc/crontabs/root"
KEEP_LIST="/etc/sysupgrade.conf"

RECEIVER_URL=""
TOKEN=""
CHECK_PACKAGES=0
DOWNLOADS_URL="https://downloads.openwrt.org"
# shellcheck source=/dev/null
[ -r "$CONFIG" ] && . "$CONFIG"

die() { echo "update-checker: $*" >&2; exit 1; }

# --- version helpers -------------------------------------------------------------------

# version_lt A B: true when release A is older than B. A release candidate is older than
# the release itself (25.12.0-rc2 < 25.12.0).
version_lt() {
	awk -v a="$1" -v b="$2" '
		function key(v, out,   rc, p) {
			rc = 9999
			if (match(v, /-rc[0-9]+$/)) { rc = substr(v, RSTART + 3); v = substr(v, 1, RSTART - 1) }
			split(v, p, ".")
			out[1] = p[1] + 0; out[2] = p[2] + 0; out[3] = p[3] + 0; out[4] = rc + 0
		}
		BEGIN {
			key(a, x); key(b, y)
			for (i = 1; i <= 4; i++) if (x[i] != y[i]) exit !(x[i] < y[i])
			exit 1
		}'
}

# 25.12.6 -> 25.12
branch_of() { echo "$1" | cut -d. -f1-2; }

# --- checks ----------------------------------------------------------------------------

add_error() {	# source, message
	ERRORS="${ERRORS}$1|$2
"
}

add_update() {	# source|name|installed|available|security (true, false or null)|detail
	UPDATES="${UPDATES}$1|$2|$3|$4|$5|$6
"
}

fetch() { uclient-fetch -q -T 30 -O - "$1" 2>/dev/null; }

check_firmware() {
	case "$OS_VERSION" in
	[0-9]*.[0-9]*) ;;
	*)
		add_error firmware "can't check '$OS_VERSION' builds, only stable releases"
		return
		;;
	esac

	local latest
	latest="$(fetch "$DOWNLOADS_URL/.versions.json" | jsonfilter -e '@.stable_version' 2>/dev/null)"
	if [ -z "$latest" ]; then
		add_error firmware "couldn't read the latest release from $DOWNLOADS_URL"
		return
	fi
	version_lt "$OS_VERSION" "$latest" || return 0

	# Always marked as security: OpenWrt's stable releases regularly fix security problems, and the
	# release list has no field that says whether a given one does.
	local detail="Release notes: https://openwrt.org/releases/$(branch_of "$latest")/notes-$latest"
	if [ "$(branch_of "$OS_VERSION")" != "$(branch_of "$latest")" ]; then
		# OpenWrt only gives security fixes to its newest stable branch.
		detail="$(branch_of "$OS_VERSION") no longer gets security fixes. $detail"
	fi

	# Is there firmware for this exact model in the new release?
	local profiles="/tmp/update-checker-profiles.$$"
	if [ -n "$BOARD" ] && fetch "$DOWNLOADS_URL/releases/$latest/targets/$TARGET/profiles.json" > "$profiles" && [ -s "$profiles" ]; then
		grep -qF "\"$BOARD\"" "$profiles" ||
			detail="No $latest firmware is published for this model ($BOARD). $detail"
	else
		detail="Couldn't confirm that $latest has firmware for this model. $detail"
	fi
	rm -f "$profiles"

	add_update openwrt "OpenWrt firmware" "$OS_VERSION" "$latest" true "$detail"
}

# Turns "name-1.2-r3 arch {origin} (license) [upgradable from: name-1.1-r1]" into "name|1.1-r1|1.2-r3".
# Versions start with a digit after a dash; some have no -rN part, and names can contain digits.
parse_apk_upgradable() {
	sed -n 's/^\([^ ]*\) .*\[upgradable from: \([^]]*\)\].*$/\1 \2/p' |
		sed -n 's/^\([^ ]*\)-\([0-9][^ -]*\(-r[0-9]*\)\{0,1\}\) \1-\([0-9][^ ]*\)$/\1|\4|\2/p'
}

# Turns "name - 1.1-r1 - 1.2-r3" into "name|1.1-r1|1.2-r3"
parse_opkg_upgradable() { sed -n 's/^\([^ ]*\) - \([^ ]*\) - \([^ ]*\)$/\1|\2|\3/p'; }

check_packages() {
	[ "$CHECK_PACKAGES" = 1 ] || return 0
	local list name installed available
	if command -v apk >/dev/null; then
		apk update >/dev/null 2>&1 || { add_error packages "apk update failed"; return; }
		list="$(apk list --upgradable 2>/dev/null | parse_apk_upgradable)"
	else
		opkg update >/dev/null 2>&1 || { add_error packages "opkg update failed"; return; }
		list="$(opkg list-upgradable 2>/dev/null | parse_opkg_upgradable)"
	fi
	while IFS='|' read -r name installed available; do
		[ -n "$name" ] && add_update package "$name" "$installed" "$available" null "OpenWrt package"
	done <<-LIST
		$list
	LIST
}

# --- report ----------------------------------------------------------------------------

build_report() {
	local board lan dev mac ip os_name revision model
	local source name installed available security detail message

	board="$(ubus call system board)" || die "couldn't read the system information (ubus)"
	HOST="$(echo "$board" | jsonfilter -e '@.hostname')"
	BOARD="$(echo "$board" | jsonfilter -e '@.board_name')"
	OS_VERSION="$(echo "$board" | jsonfilter -e '@.release.version')"
	TARGET="$(echo "$board" | jsonfilter -e '@.release.target')"
	model="$(echo "$board" | jsonfilter -e '@.model')"
	os_name="$(echo "$board" | jsonfilter -e '@.release.distribution')"
	revision="$(echo "$board" | jsonfilter -e '@.release.revision')"

	# The LAN side is what other devices, and NetAlertX, see.
	lan="$(ubus call network.interface.lan status 2>/dev/null)"
	dev="$(echo "$lan" | jsonfilter -e '@.l3_device' 2>/dev/null)"
	ip="$(echo "$lan" | jsonfilter -e '@["ipv4-address"][0].address' 2>/dev/null)"
	mac="$(cat "/sys/class/net/${dev:-br-lan}/address" 2>/dev/null)"

	UPDATES=""
	ERRORS=""
	check_firmware
	check_packages

	. /usr/share/libubox/jshn.sh
	json_init
	json_add_int schema_version 1
	json_add_string collector_version "$COLLECTOR_VERSION"
	json_add_string hostname "$HOST"
	json_add_string device_type openwrt
	json_add_string model "$model"
	json_add_string collected_at "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
	json_add_object os
	json_add_string name "$os_name"
	json_add_string version "$OS_VERSION"
	json_add_string build "$revision"
	json_close_object
	json_add_object network
	json_add_array macs
	[ -n "$mac" ] && json_add_string "" "$mac"
	json_close_array
	json_add_array ips
	[ -n "$ip" ] && json_add_string "" "$ip"
	json_close_array
	json_close_object
	json_add_boolean reboot_required 0
	json_add_array updates
	while IFS='|' read -r source name installed available security detail; do
		[ -n "$source" ] || continue
		json_add_object ""
		json_add_string source "$source"
		json_add_string name "$name"
		json_add_string installed "$installed"
		json_add_string available "$available"
		case "$security" in
		true) json_add_boolean security 1 ;;
		false) json_add_boolean security 0 ;;
		*) json_add_null security ;;
		esac
		json_add_string detail "$detail"
		json_close_object
	done <<-LIST
		$UPDATES
	LIST
	json_close_array
	json_add_array errors
	while IFS='|' read -r source message; do
		[ -n "$source" ] || continue
		json_add_object ""
		json_add_string source "$source"
		json_add_string message "$message"
		json_close_object
	done <<-LIST
		$ERRORS
	LIST
	json_close_array
	REPORT="$(json_dump)"
}

send_report() {
	[ -n "$RECEIVER_URL" ] && [ -n "$TOKEN" ] || die "no receiver set up; run: update-checker install <url> <token>"
	local name
	name="$(echo "$HOST" | sed 's/[^A-Za-z0-9._-]/-/g' | cut -c1-64)"
	uclient-fetch -q -T 30 -O /dev/null \
		--header="Authorization: Bearer $TOKEN" \
		--header="Content-Type: application/json" \
		--post-data="$REPORT" \
		"${RECEIVER_URL%/}/reports/$name" ||
		die "couldn't send the report to $RECEIVER_URL (is the address right, and does the token match?)"
	echo "Sent report for $HOST to $RECEIVER_URL"
}

# --- install / uninstall ---------------------------------------------------------------

remove_cron() {
	[ -f "$CRONTAB" ] && sed -i "\\#$INSTALL_PATH#d" "$CRONTAB"
	return 0
}

remove_keep() {
	[ -f "$KEEP_LIST" ] && sed -i -e "\\#^$INSTALL_PATH\$#d" -e "\\#^$CONFIG\$#d" "$KEEP_LIST"
	return 0
}

do_install() {
	local url="$1" token="$2"
	case "$url" in
	http://* | https://*) ;;
	*) die "usage: sh update-checker.sh install http://<pi-address>:8765 <token>" ;;
	esac
	case "$token" in
	"" | *[!A-Za-z0-9._~+/=-]*) die "the token is missing or has unexpected characters" ;;
	esac
	case "$url" in
	*[!A-Za-z0-9._~:/%\[\]-]*) die "the address has unexpected characters" ;;
	esac

	[ "$0" -ef "$INSTALL_PATH" ] || cp "$0" "$INSTALL_PATH" || die "couldn't write $INSTALL_PATH"
	chmod 755 "$INSTALL_PATH"

	(
		umask 077
		cat > "$CONFIG" <<-CONF
			RECEIVER_URL='$url'
			TOKEN='$token'
			# Set to 1 to list package updates too, not just new OpenWrt releases
			CHECK_PACKAGES=$CHECK_PACKAGES
		CONF
	) || die "couldn't write $CONFIG"
	chmod 600 "$CONFIG"

	# Keep the check through firmware upgrades (crontabs are kept anyway).
	remove_keep
	printf '%s\n%s\n' "$INSTALL_PATH" "$CONFIG" >> "$KEEP_LIST"

	remove_cron
	mkdir -p "${CRONTAB%/*}"
	echo "40 6 * * * $INSTALL_PATH 2>&1 | logger -t update-checker" >> "$CRONTAB"
	/etc/init.d/cron enable
	/etc/init.d/cron restart
	echo "Installed. It checks every day at 06:40 router time. Running the first check now..."
	exec "$INSTALL_PATH"
}

do_uninstall() {
	remove_cron
	remove_keep
	/etc/init.d/cron restart
	rm -f "$CONFIG" "$INSTALL_PATH"
	echo "Removed the update checker."
}

# Tests load the functions above without running anything.
[ -n "$UPDATE_CHECKER_LIB" ] && return 0

case "$1" in
install) do_install "$2" "$3" ;;
uninstall) do_uninstall ;;
--print) build_report && echo "$REPORT" ;;
"") build_report && send_report ;;
*) die "unknown option '$1' (use install, uninstall, --print or nothing)" ;;
esac
