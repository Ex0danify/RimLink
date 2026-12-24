#!/usr/bin/env bash
# Installs RimLink into your home folder. Run it without options to get a menu.
# Afterwards the downloaded folder is no longer needed.
set -euo pipefail

APP_ID="io.github.ex0danify.RimLink"
REPO="Ex0danify/RimLink"
COMMIT_URL="${RIMLINK_COMMIT_URL:-https://api.github.com/repos/$REPO/commits/master}"
ARCHIVE_URL="${RIMLINK_ARCHIVE_URL:-https://github.com/$REPO/archive}"
PY_MIN_MINOR=12
DELETE_HINT="You can delete the downloaded folder now."

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
PROGRAM="$DATA_HOME/rimlink"
VENV="$PROGRAM/venv"
CONFIG="${XDG_CONFIG_HOME:-$HOME/.config}/rimlink"
LAUNCHER="$HOME/.local/bin/rimlink"
DESKTOP="$DATA_HOME/applications/$APP_ID.desktop"
ICON="$DATA_HOME/icons/hicolor/scalable/apps/$APP_ID.svg"
RULE_NAME="70-rimlink.rules"
RULE="/etc/udev/rules.d/$RULE_NAME"

if [[ -t 1 && -z "${NO_COLOR:-}" ]]; then
    BOLD=$'\e[1m'; DIM=$'\e[2m'; RESET=$'\e[0m'
    GREEN=$'\e[32m'; RED=$'\e[31m'; YELLOW=$'\e[33m'; GRAY=$'\e[90m'
else
    BOLD='' ; DIM='' ; RESET='' ; GREEN='' ; RED='' ; YELLOW='' ; GRAY=''
fi

WORK=""
clean_up() {
    [[ ! -t 2 ]] || printf '\e[?25h' >&2
    [[ -z "$WORK" ]] || rm -rf "$WORK"
}
trap clean_up EXIT

fail() { printf '  %s%s%s\n' "$RED" "$1" "$RESET" >&2; exit 1; }
good() { printf '  %s✓%s %s\n' "$GREEN" "$RESET" "$1"; }
note() { printf '  %s%s%s\n' "$GRAY" "$1" "$RESET"; }

work_folder() { [[ -n "$WORK" ]] || WORK="$(mktemp -d)"; }

# Runs a slow step and shows its output only if it fails.
run_step() {
    local msg="$1"; shift
    work_folder
    local log="$WORK/step.log" spin='⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏' i=0 pid
    if [[ ! -t 1 ]]; then
        echo "  $msg"
        "$@" >"$log" 2>&1 || { tail -n 25 "$log" >&2; return 1; }
        return 0
    fi
    printf '  %s%s%s  ' "$DIM" "$msg" "$RESET"
    "$@" >"$log" 2>&1 &
    pid=$!
    while kill -0 "$pid" 2>/dev/null; do
        printf '\b%s' "${spin:i++%${#spin}:1}"; sleep 0.1
    done
    if wait "$pid"; then
        printf '\b%s✓%s\n' "$GREEN" "$RESET"
    else
        printf '\b%s✗%s\n' "$RED" "$RESET"
        tail -n 25 "$log" >&2
        return 1
    fi
}

# Asks a question. Enter picks the capital letter, and without a terminal the answer is no.
confirm() {
    local answer="" default=n
    [[ "$2" != "Y/n" ]] || default=y
    [[ -t 0 && -t 2 ]] || return 1
    printf '  %s %s[%s]%s ' "$1" "$DIM" "$2" "$RESET" >&2
    IFS= read -r answer || true
    [[ "${answer:-$default}" =~ ^[Yy] ]]
}

# ── What RimLink needs ────────────────────────────────────────────────────────

# The system's own Python comes first, others may disappear with the tool that brought them.
find_python() {
    local python
    for python in /usr/bin/python3 python3 python3.14 python3.13 python3.12; do
        command -v "$python" >/dev/null 2>&1 || continue
        if "$python" -c "import sys, venv, ensurepip; sys.exit(sys.version_info[:2] < (3, $PY_MIN_MINOR))" \
                >/dev/null 2>&1; then
            command -v "$python"; return 0
        fi
    done
    return 1
}

mosquitto_command() {
    if   command -v apt-get >/dev/null; then
        # Debian and Ubuntu start their own Mosquitto, which would take our port
        echo "sudo apt-get install -y mosquitto && sudo systemctl disable --now mosquitto"
    elif command -v dnf     >/dev/null; then echo "sudo dnf install -y mosquitto"
    elif command -v pacman  >/dev/null; then echo "sudo pacman -S --needed --noconfirm mosquitto"
    elif command -v zypper  >/dev/null; then echo "sudo zypper install -y mosquitto"
    fi
}

has_mosquitto() {
    [[ -x /usr/sbin/mosquitto ]] || command -v mosquitto >/dev/null
}

ensure_mosquitto() {
    local cmd
    has_mosquitto && return 0
    cmd="$(mosquitto_command)"
    printf '  %sMosquitto is missing.%s RimLink needs it to run.\n' "$YELLOW" "$RESET"
    [[ -n "$cmd" ]] || { note "Install it with the tools of your system."; return 0; }
    note "$cmd"
    if confirm "Install it now? This asks for your password." "Y/n"; then
        bash -c "$cmd" || note "That did not work. RimLink shows what is missing when it starts."
    else
        note "Skipped. RimLink shows this command again when it starts."
    fi
}

# Gives the logged-in user access to Fanatec devices, so RimLink never needs sudo.
ensure_rule() {
    local source="$1"
    cmp -s "$source" "$RULE" && return 0
    printf '  %sYour user needs access to Fanatec devices.%s One small rule file does that.\n' "$BOLD" "$RESET"
    note "$RULE"
    if confirm "Install it now? This asks for your password." "Y/n"; then
        if sudo install -m 644 "$source" "$RULE" && sudo udevadm control --reload \
                && sudo udevadm trigger --subsystem-match=hidraw; then
            good "Access rule installed"
        else
            note "That did not work. RimLink shows what is missing when it starts."
        fi
    else
        note "Skipped. RimLink shows the command again when it starts."
    fi
}

# ── Install ───────────────────────────────────────────────────────────────────

is_source() { [[ -f "$1/pyproject.toml" && -d "$1/src/rimlink" ]]; }

source_commit() {
    local commit=""
    if [[ -e "$SCRIPT_DIR/.git" ]] && command -v git >/dev/null; then
        commit="$(git -C "$SCRIPT_DIR" rev-parse HEAD 2>/dev/null || true)"
        [[ -z "$(git -C "$SCRIPT_DIR" status --porcelain 2>/dev/null)" ]] || commit+="-modified"
    elif [[ -f "$SCRIPT_DIR/commit.txt" ]]; then
        commit="$(<"$SCRIPT_DIR/commit.txt")"
    fi
    [[ "$commit" =~ ^[0-9a-f]{40}(-modified)?$ ]] && echo "$commit" || echo "unknown"
}

is_healthy() {
    "$1/bin/python" -c "import sys, pip; sys.exit(sys.version_info[:2] < (3, $PY_MIN_MINOR))" >/dev/null 2>&1
}

# Replaces a file in one step, so a running copy of it is not disturbed.
put_file() {
    mkdir -p "$(dirname "$2")"
    cat > "$2.new"
    chmod "$1" "$2.new"
    mv -f "$2.new" "$2"
}

refresh_menu() {
    update-desktop-database "$DATA_HOME/applications" >/dev/null 2>&1 || true
    kbuildsycoca6 >/dev/null 2>&1 || true
}

install_app() {
    local python venv="$VENV" commit
    is_source "$SCRIPT_DIR" || fail "This copy cannot install by itself. Use --update."
    echo "  ${BOLD}Installing RimLink${RESET}"
    ensure_mosquitto
    python="$(find_python)" || fail "Python 3.$PY_MIN_MINOR or newer is missing. On Debian and Ubuntu it also needs python3-venv."
    work_folder
    # pip leaves files behind in the folder it installs from
    mkdir -p "$WORK/source"
    cp -r "$SCRIPT_DIR/src" "$SCRIPT_DIR/pyproject.toml" "$SCRIPT_DIR/README.md" "$SCRIPT_DIR/LICENSE" "$WORK/source/"
    find "$WORK/source" -name '*.egg-info' -prune -exec rm -rf {} +
    commit="$(source_commit)"

    mkdir -p "$PROGRAM"
    if ! is_healthy "$VENV"; then
        # a broken one stays until the new one works
        venv="$PROGRAM/venv.new"
        rm -rf "$venv"
        run_step "Creating the Python environment" "$python" -m venv "$venv" \
            || fail "The environment could not be created. On Debian and Ubuntu install python3-venv."
    fi
    run_step "Installing RimLink and Qt, this can take a minute" \
        "$venv/bin/python" -m pip install --disable-pip-version-check --upgrade "$WORK/source[ui]" \
        || fail "The installation failed. Nothing else was changed."
    run_step "Testing the installation" "$venv/bin/python" -c \
        "import rimlink.ui.app, rimlink.backends.fanatec.ui" || fail "RimLink does not start on this system."
    if [[ "$venv" != "$VENV" ]]; then
        rm -rf "$VENV"
        mv "$venv" "$VENV"
    fi

    printf '%s\n' "$commit" | put_file 644 "$PROGRAM/commit"
    put_file 755 "$PROGRAM/setup.sh" < "$SCRIPT_DIR/setup.sh"
    # started as a module, because the scripts in a moved environment point to its old place
    printf '#!/bin/sh\nexec "%s/bin/python" -m rimlink "${@:-run}"\n' "$VENV" | put_file 755 "$LAUNCHER"
    put_file 644 "$ICON" < "$SCRIPT_DIR/assets/rimlink-icon.svg"
    local line
    while IFS= read -r line; do
        printf '%s\n' "${line//@LAUNCHER@/$LAUNCHER}"
    done < "$SCRIPT_DIR/assets/$APP_ID.desktop" | put_file 644 "$DESKTOP"
    refresh_menu
    good "RimLink is installed, you find it in your apps menu"
    ensure_rule "$SCRIPT_DIR/src/rimlink/backends/fanatec/$RULE_NAME"
    case ":$PATH:" in *":$HOME/.local/bin:"*) ;; *) note "To use the rimlink command, add ~/.local/bin to your PATH." ;; esac
}

launch() {
    [[ -x "$LAUNCHER" ]] || fail "RimLink is not installed yet."
    exec "$LAUNCHER" run
}

# ── Update ────────────────────────────────────────────────────────────────────

update_app() {
    local latest current=""
    command -v curl >/dev/null || fail "curl is missing. Install it with the tools of your system."
    latest="$(curl -fsSL --max-time 20 -H 'Accept: application/vnd.github.sha' "$COMMIT_URL")" \
        || fail "GitHub cannot be reached. Try again later."
    [[ "$latest" =~ ^[0-9a-f]{40}$ ]] || fail "GitHub gave an answer that makes no sense. Try again later."
    [[ ! -f "$PROGRAM/commit" ]] || current="$(<"$PROGRAM/commit")"
    if [[ "$latest" == "$current" ]] && is_healthy "$VENV"; then
        good "You are up to date (${latest:0:7})"
        return 0
    fi
    work_folder
    run_step "Downloading the latest version" \
        curl -fsSL --max-time 300 -o "$WORK/rimlink.tar.gz" "$ARCHIVE_URL/$latest.tar.gz" \
        || fail "The download failed. The installed version is unchanged."
    mkdir -p "$WORK/download"
    tar -xzf "$WORK/rimlink.tar.gz" -C "$WORK/download" --strip-components=1 \
        || fail "The download is damaged. The installed version is unchanged."
    is_source "$WORK/download" && [[ -f "$WORK/download/setup.sh" ]] \
        || fail "The download is not complete. The installed version is unchanged."
    bash "$WORK/download/setup.sh" --from-update || exit 1
    good "Updated to ${latest:0:7}. If RimLink is open, start it again."
}

# ── Uninstall ─────────────────────────────────────────────────────────────────

uninstall_app() {
    if [[ ! -e "$PROGRAM" && ! -e "$LAUNCHER" ]]; then
        note "RimLink is not installed."
        return 0
    fi
    rm -rf "$VENV" "$PROGRAM/venv.new"
    rm -f "$PROGRAM/commit" "$PROGRAM/setup.sh" "$LAUNCHER" "$DESKTOP" "$ICON"
    rmdir "$PROGRAM" 2>/dev/null || true
    refresh_menu
    good "RimLink is removed"
    if [[ -e "$RULE" ]] && confirm "Also remove the access rule? This asks for your password." "y/N"; then
        sudo rm -f "$RULE" && sudo udevadm control --reload && good "Access rule removed"
    fi
    if [[ -d "$CONFIG" ]]; then
        note "$CONFIG holds your button names and the backups of your wheel settings."
        if confirm "Delete them too?" "y/N"; then
            rm -rf "$CONFIG"
            good "Settings deleted"
        else
            note "Kept."
        fi
    fi
}

# ── Menu ──────────────────────────────────────────────────────────────────────

menu_select() {
    local options=("$@") n=$# sel=0 key rest i
    printf '\e[?25l' >&2
    while true; do
        for ((i = 0; i < n; i++)); do
            if (( i == sel )); then
                printf '   %s%s ▸ %s %s\e[K\n' "$GREEN" "$BOLD" "${options[i]}" "$RESET" >&2
            else
                printf '     %s%s%s\e[K\n' "$DIM" "${options[i]}" "$RESET" >&2
            fi
        done
        IFS= read -rsn1 key || return 1
        if [[ $key == $'\e' ]]; then
            read -rsn2 -t 0.1 rest || true
            key+="${rest:-}"
        fi
        case "$key" in
            $'\e[A'|k) sel=$(( (sel - 1 + n) % n ));;
            $'\e[B'|j) sel=$(( (sel + 1) % n ));;
            '') printf '\e[?25h' >&2; printf '%s' "$sel"; return 0;;
            q|$'\e') printf '\e[?25h' >&2; return 1;;
        esac
        printf '\e[%dA' "$n" >&2
    done
}

choose() {
    local index actions=(--launch --update --uninstall quit)
    local labels=("Launch" "Update            get the latest version" "Uninstall" "Quit")
    printf '\n  %sRimLink%s   %sFanatec devices on Linux%s\n' "$BOLD" "$RESET" "$GRAY" "$RESET" >&2
    printf '  %s↑/↓ to move, Enter to choose, Q to quit%s\n\n' "$GRAY" "$RESET" >&2
    if is_source "$SCRIPT_DIR"; then
        actions=(--install "${actions[@]}")
        labels=("Install & Launch  this version" "${labels[@]}")
    fi
    index="$(menu_select "${labels[@]}")" || { echo quit; return 0; }
    echo "${actions[index]}"
}

usage() {
    echo "usage: setup.sh [--install | --install-only | --launch | --update | --uninstall]"
    echo "Without an option it shows a menu."
}

main() {
    local action="${1:-}"
    [[ "$(id -u)" != 0 ]] || fail "Run this as your own user, not with sudo."
    if [[ -z "$action" ]]; then
        [[ -t 0 && -t 2 ]] || { usage; exit 1; }
        action="$(choose)"
    fi
    case "$action" in
        --install)      install_app; note "$DELETE_HINT"; clean_up; launch;;
        --install-only) install_app; note "$DELETE_HINT";;
        --from-update)  install_app;;  # what an older version calls after the download
        --launch)       launch;;
        --update)       update_app;;
        --uninstall)    uninstall_app;;
        quit)           ;;
        -h|--help)      usage;;
        *)              usage >&2; exit 2;;
    esac
}

main "$@"
exit
