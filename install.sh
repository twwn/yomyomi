#!/usr/bin/env bash
# Installs yomyomi for the current user: OCR, word analysis, speech recognition, voices and local language models.
# No root needed, and nothing here touches the system's packages: docs/install.md lists what they have to provide.
#
# usage: ./install.sh [--only LANGUAGE] [SECTION]...
#
#   check         whether everything needed is there; always runs first
#   program       ~/.local/share/yomyomi, ~/.local/bin/yomyomi*, the man pages, completions for the shell, the script for
#                 mpv, the units for systemd, the icon
#   venv          Python packages, 6 GB (2 GB without an NVIDIA card)
#   models        from Hugging Face and GitHub, 13 GB (Japanese alone 7 GB, Hebrew alone 8 GB)
#   dictionaries  Japanese: JMdict and KANJIDIC2, built for about ten minutes, 2 GB
#   voicevox      Japanese voices, 2 GB
#   ollama        the language models for translation, grammar and Japanese readings, 8 GB
# Without a section: all of these. What is there already is not downloaded again.
#   dictalm       a second language model for Hebrew, slower, 13 GB
#   uninstall     removes yomyomi and tells what else is left
#
# --only ja or --only he sets up one of the languages; "languages" in ~/.config/yomyomi/settings.toml changes it later.
set -euo pipefail

HERE=$(dirname "$(readlink -f "$0")")
BASE="$HOME/.local/share/yomyomi"
BIN="$HOME/.local/bin"
MAN="$HOME/.local/share/man"  # whatever XDG_DATA_HOME says: man looks at ../share/man of each folder in PATH
VENV="$BASE/venv"
CONFIG="${XDG_CONFIG_HOME:-$HOME/.config}"
DATA="${XDG_DATA_HOME:-$HOME/.local/share}"
ICONS="$DATA/icons/hicolor"
UNITS="$CONFIG/systemd/user"
UNIT="$UNITS/voicevox-engine.service"
ENGINES="$HOME/.local/opt"
PY=/usr/bin/python3  # the system's, which the windows run in: another one that comes first in PATH lacks its GTK
SETTINGS="$CONFIG/yomyomi/settings.toml"
OURS=.installed-by-yomyomi  # a file in VOICEVOX's folder: uninstall leaves other ones alone
SECTIONS=(program venv models dictionaries voicevox ollama)

STEP=0 STEPS=0 T0=$SECONDS TS=$SECONDS
say() {  # heading: [k/n], time since the start
    STEP=$((STEP + 1)); TS=$SECONDS
    printf '\n== [%d/%d] %s   (started +%dm%02ds)\n' "$STEP" "$STEPS" "$*" $(((SECONDS - T0) / 60)) $(((SECONDS - T0) % 60))
}
finished() { printf -- '-- done in %ds\n' $((SECONDS - TS)); }
note() { printf '   %s\n' "$*"; }
fail() { printf '\nERROR: %s\n' "$*" >&2; exit 1; }
version_of() {  # KEY.KEY [FILE]: from the versions in use, which updates may have raised above those of the repository
    "$PY" -I -c 'import functools, json, sys
print(functools.reduce(lambda v, k: v[k], sys.argv[2].split("."), json.load(open(sys.argv[1]))))' "${2:-$BASE/versions.json}" "$1"
}
setting() { "$PY" -I -c 'import runpy, sys; v = runpy.run_path(sys.argv[1])[sys.argv[2]]; print(*v if isinstance(v, list | dict) else [v])' "$HERE/share/yomyomi/yomi/settings.py" "$1"; }
speaks() { [[ " $(setting LANGUAGES) " == *" $1 "* ]]; }
has_systemd() { systemctl --user show-environment > /dev/null 2>&1; }  # a container has none for the user
need_program() { [ -x "$BIN/yomyomi-update" ] || fail "run ./install.sh program first"; }
need_venv() { [ -x "$VENV/bin/hf" ] || fail "run ./install.sh venv first"; }

# The venv's Python is a program of its own: a firewall per program (OpenSnitch) may
# block it while curl and /usr/bin/python3 work. Better told now than after an hour.
net_check() {
    local python
    python=$(readlink -f "$VENV/bin/python")
    note "checking that $python can reach huggingface.co ..."
    timeout 10 "$VENV/bin/python" -I -c 'import socket; socket.create_connection(("huggingface.co", 443), timeout=5).close()' 2> /dev/null && return
    if curl -sS -m 8 -o /dev/null https://huggingface.co 2> /dev/null; then
        fail "$python cannot connect to huggingface.co:443, but curl can: a firewall per program blocks it. Allow it there, then run this again."
    fi
    fail "huggingface.co cannot be reached"
}

do_check() {
    local lacks=() optional=() c name memory
    [ "$(uname -m)" = x86_64 ] || fail "only for x86-64 computers"
    for c in uv git curl ffmpeg setpriv systemd-run pw-play wl-paste slurp grim notify-send; do command -v "$c" > /dev/null || lacks+=("$c"); done
    [[ ":${XDG_CURRENT_DESKTOP:-}:" != *:KDE:* ]] || command -v spectacle > /dev/null || lacks+=(spectacle)  # grim cannot
    if speaks ja; then
        command -v 7z > /dev/null || lacks+=(7z)
        node --permission -e 0 > /dev/null 2>&1 || lacks+=("node 22.13 or newer")  # runs Mecari without access to anything else
    fi
    if speaks he; then command -v espeak-ng > /dev/null || lacks+=(espeak-ng); fi  # English words in Hebrew text
    for c in ja he; do
        ! speaks "$c" || [ -n "$(fc-list ":lang=$c" family 2> /dev/null)" ] || lacks+=("a font for $c")
    done
    # Loaded, not only asked for: a description that they need (cairo, xlib) can be missing
    for c in Gtk:3.0 WebKit2:4.1; do
        "$PY" -c "import gi; gi.require_version('${c%:*}', '${c#*:}'); from gi.repository import ${c%:*}" 2> /dev/null || lacks+=("${c/:/ } for Python (PyGObject)")
    done
    command -v mpv > /dev/null || optional+=(mpv)
    "$PY" -c "import cairo, gi; gi.require_version('GtkLayerShell', '0.1'); from gi.repository import GtkLayerShell" 2> /dev/null || optional+=("GtkLayerShell and cairo for Python")
    [ ${#lacks[@]} = 0 ] || fail "missing: $(printf '%s, ' "${lacks[@]}" | sed 's/, $//'). docs/install.md names the packages"
    [ ${#optional[@]} = 0 ] || note "without $(printf '%s, ' "${optional[@]}" | sed 's/, $//') there is no text over videos"
    command -v mpv > /dev/null || note "without mpv yomyomi-subs does not work either"
    command -v ollama > /dev/null || note "without ollama there are no translations and notes, and no meanings of Hebrew words"
    if IFS=, read -r name memory < <(nvidia-smi --query-gpu=name,memory.total --format=csv,noheader,nounits 2> /dev/null) && [ -n "$memory" ]; then
        memory=${memory//[^0-9]/}  # may be [N/A]
        note "graphics card: $name, $(((${memory:-0} + 512) / 1024)) GB"
        [ "${memory:-0}" -ge 15000 ] || note "less than 16 GB: docs/install.md, Requirements, says what that means"
    else
        note "no NVIDIA card: the processor does everything, slower. docs/install.md, Requirements, has the times"
    fi
    note "languages: $(setting LANGUAGES); free: $(df -h --output=avail "$HOME" | tail -n 1 | tr -d ' ')"
}

do_program() {
    say "The program"
    mkdir -p "$BASE" "$BIN" "$UNITS" "$CONFIG/mpv/scripts"
    rm -rf "$BASE/yomi" "$BASE/selftest"
    # versions.json: the one there may be newer
    (cd "$HERE/share/yomyomi" && tar -c --exclude=versions.json --exclude=__pycache__ .) | tar -x -C "$BASE"
    local release commit='' name page
    release=$(sed -n '/^## /{s///p;q}' "$HERE/ChangeLog.md")
    [ ! -e "$HERE/.git" ] || commit=$(git -C "$HERE" describe --always --dirty --exclude '*' 2> /dev/null) || true
    printf '%s\n' "$release${commit:+ ($commit)}" > "$BASE/version"
    install -m 755 "$HERE"/bin/* "$BIN/"
    "$BIN/yomyomi-update" --adopt "$HERE/share/yomyomi/versions.json" | if [ "$ALL" = 1 ]; then cat > /dev/null; else cat; fi  # it names what else to run
    install -m 644 "$HERE/share/mpv/yomyomi.lua" "$CONFIG/mpv/scripts/"
    install -m 644 "$HERE"/share/systemd/* "$UNITS/"
    for page in "$HERE"/share/man/man?/*; do install -D -m 644 "$page" "$MAN/${page#"$HERE/share/man/"}"; done
    # bash looks for a file with the name of the command
    for name in yomyomi{,-subs,-update}; do install -D -m 644 "$HERE/share/completions/yomyomi.bash" "$DATA/bash-completion/completions/$name"; done
    install -D -m 644 -t "$DATA/fish/vendor_completions.d" "$HERE"/share/completions/*.fish
    install -D -m 644 -t "$DATA/zsh/site-functions" "$HERE/share/completions/_yomyomi"
    install -D -m 644 -t "$DATA/nushell/vendor/autoload" "$HERE/share/completions/yomyomi.nu"
    install -D -m 644 "$HERE/share/yomyomi/yomyomi.svg" "$ICONS/scalable/apps/yomyomi.svg"
    touch "$ICONS"  # or GTK trusts an older icon-theme.cache there
    "$BIN/yomyomi" --quit > /dev/null 2>&1 || true  # it would go on with the old files
    if has_systemd; then
        systemctl --user daemon-reload
        systemctl --user cat yomyomi-update.timer > /dev/null 2>&1 ||
            note "systemd does not look into $UNITS: set XDG_CONFIG_HOME for the whole session, not only in the shell (~/.config/environment.d)"
        systemctl --user is-enabled --quiet yomyomi-update.timer || note "a weekly look for updates: systemctl --user enable --now yomyomi-update.timer"
    else
        note "systemd does not run for this user (systemctl --user status): yomyomi is installed, but needs it to start"
    fi
    [[ ":$PATH:" == *":$BIN:"* ]] || note "$BIN is not in your PATH: add it, or the commands and their man pages are not found"
    finished
}

do_venv() {
    say "Python packages"
    need_program
    local backend=${TORCH_BACKEND:-} tested=(-c "$HERE/constraints.txt") theirs="$HERE/share/yomyomi/versions.json"
    # Packages that yomyomi-update has raised since the repository's versions were tested stay as they are
    if [ -x "$VENV/bin/python" ] && [[ $(version_of date) > $(version_of date "$theirs") ]]; then tested=(); fi
    # PyPI has PyTorch for NVIDIA cards. For others uv finds the build that fits: AMD, or the processor alone
    [ -n "$backend" ] || nvidia-smi > /dev/null 2>&1 || backend=auto
    if [ -n "$backend" ]; then echo "$backend" > "$BASE/torch-backend"; else rm -f "$BASE/torch-backend"; fi
    # uv's own Python, or the packages would be lost when the system gets a newer one
    "$VENV/bin/python" -c 'import sys; sys.exit(sys.version_info[:2] != (3, 14))' 2> /dev/null || uv venv --clear --managed-python --python 3.14 "$VENV"
    uv pip install --python "$VENV/bin/python" ${backend:+--torch-backend "$backend"} -r "$HERE/requirements.in" "${tested[@]}"
    # Without what they ask for: paddleocr-hebrew wants opencv-python, which gets into
    # the way of the build without windows that meikiocr uses. Charspot is not on PyPI.
    uv pip install --python "$VENV/bin/python" --no-deps paddleocr-hebrew==0.1.2 \
        "manga-ocr-charspot @ git+https://github.com/$(version_of git.repo)@$(version_of git.rev)"
    "$VENV/bin/python" -I -c 'import sys; sys.path.insert(0, sys.argv[1])
import torch; from yomi.card import choose; print(f"   PyTorch {torch.__version__}; the speech recognition runs on {choose()[1]}")' "$BASE"
    finished
}

do_models() {
    say "Models (Hugging Face and GitHub, the revisions in versions.json)"
    need_program; need_venv; net_check
    "$BIN/yomyomi-update" --fetch
    finished
}

do_dictionaries() {
    speaks ja || { say "Dictionaries: only for Japanese"; return; }
    say "Japanese dictionaries: JMdict, KANJIDIC2 and Kanjium's accents (about ten minutes)"
    need_program; need_venv
    if [ -e "$BASE/dictionaries/ready" ] && [ "$ALL" = 1 ]; then
        note "built already ($(date -r "$BASE/dictionaries/ready" +%F)); ./install.sh dictionaries builds them again"
    else
        "$BIN/yomyomi-update" --dictionaries
    fi
    finished
}

do_voicevox() {
    speaks ja || { say "VOICEVOX: only for Japanese"; return; }
    need_program
    has_systemd || fail "systemd does not run for this user (systemctl --user status), and starts VOICEVOX"
    local version folder file run
    version=$(version_of voicevox.version)
    say "VOICEVOX $version, the Japanese voices (official build for the processor)"
    folder="$ENGINES/voicevox_engine-$version"
    if [ -e "$UNIT" ] && ! grep -q yomyomi "$UNIT"; then
        note "$UNIT is your own: yomyomi uses it"; finished; return
    fi
    if [ -x "$folder/run" ]; then  # moved there in one step when complete
        note "already in $folder"
    else
        file="voicevox_engine-linux-cpu-x64-$version.7z.001"
        mkdir -p "$ENGINES"
        part=$(mktemp -d "$ENGINES/.voicevox-XXXXXX")  # on the same disk: the last step is a rename. Global, for the trap
        trap 'rm -rf "$part"' EXIT
        note "downloading 1.9 GB"
        curl -fL --progress-bar -o "$part/$file" "https://github.com/VOICEVOX/voicevox_engine/releases/download/$version/$file"
        note "checking its SHA-256 ..."
        echo "$(version_of voicevox.sha256)  $part/$file" | sha256sum -c --quiet -
        note "unpacking ..."
        7z x -bso0 -bsp1 -o"$part/x" "$part/$file"
        run=$(find "$part/x" -maxdepth 2 -type f -name run | head -n 1)
        [ -n "$run" ] || fail "the archive has no program in it"
        touch "$(dirname "$run")/$OURS"
        rm -rf "$folder"
        mv "$(dirname "$run")" "$folder"
        rm -r "$part"; trap - EXIT
    fi
    # Not enabled: yomyomi starts and stops it, as it takes 1 GB of memory
    cat > "$UNIT" << EOF
[Unit]
Description=VOICEVOX engine (Japanese voices for yomyomi, http://127.0.0.1:50021)

[Service]
ExecStart="$folder/run" --host 127.0.0.1 --port 50021
# It would log every text that it speaks
StandardOutput=null
StandardError=null
Restart=on-failure
EOF
    systemctl --user daemon-reload
    for run in "$ENGINES"/voicevox_engine-*; do  # an earlier version
        if [ "$run" != "$folder" ] && [ -e "$run/$OURS" ]; then rm -rf "$run"; fi
    done
    finished
}

do_ollama() {
    say "Language models: Gemma 4 12B, and jasmine-yomi for Japanese, unless settings.toml names others only"
    if ! command -v ollama > /dev/null; then note "ollama is not installed: left out"; return; fi
    need_program
    curl -sf -m 5 -o /dev/null "$OLLAMA_HOST/api/version" || fail "Ollama does not run (systemctl status ollama), then: ./install.sh ollama"
    "$BIN/yomyomi-update" --join  # with the files from the section models
    finished
}

do_dictalm() {
    say "Language model: DictaLM 3.0 24B, for Hebrew"
    ollama pull dicta-il/DictaLM-3.0-24B-Thinking:iq4_xs
    finished
}

do_uninstall() {
    say "Remove yomyomi"
    local f hub there=() files=("$BASE" "$BIN"/yomyomi{,-subs,-update} "$CONFIG/mpv/scripts/yomyomi.lua" "$UNITS"/yomyomi-update.{service,timer}
        "$MAN"/man1/yomyomi{,-subs,-update}.1 "$MAN/man5/yomyomi.5" "$ICONS/scalable/apps/yomyomi.svg"
        "$DATA"/bash-completion/completions/yomyomi{,-subs,-update} "$DATA"/fish/vendor_completions.d/yomyomi{,-subs,-update}.fish
        "$DATA/zsh/site-functions/_yomyomi" "$DATA/nushell/vendor/autoload/yomyomi.nu"
        "$ENGINES"/.voicevox-* "${XDG_STATE_HOME:-$HOME/.local/state}/yomyomi")
    # Only what was installed here, not somebody's own VOICEVOX
    for f in "$ENGINES"/voicevox_engine-*; do [ ! -e "$f/$OURS" ] || files+=("$f"); done
    if grep -qs yomyomi "$UNIT"; then files+=("$UNIT"); fi
    for f in "${files[@]}"; do [ ! -e "$f" ] || there+=("$f"); done
    [ ${#there[@]} -gt 0 ] || { note "nothing is installed"; return; }
    hub=$(cat "$BASE/models-folder" 2> /dev/null || echo "$HOME/.cache/huggingface/hub")
    du -shc "${there[@]}"
    read -rp "   Delete all of these? [y/N] " f
    [[ $f == [yY]* ]] || exit 1
    systemctl --user disable --now yomyomi-update.timer > /dev/null 2>&1 || true
    if grep -qs yomyomi "$UNIT"; then systemctl --user stop voicevox-engine > /dev/null 2>&1 || true; fi
    "$BIN/yomyomi" --quit > /dev/null 2>&1 || true
    rm -rf -- "${there[@]}"
    systemctl --user daemon-reload 2> /dev/null || true
    note "Left, as other programs may use them:"
    note "  the models in $hub: uvx --from huggingface_hub hf cache ls, and hf cache rm in the same way"
    note "  the Python packages in uv's cache: uv cache clean, and uv python uninstall 3.14"
    note "  Ollama's: ollama rm gemma4:12b-it-qat gemma4:12b-it-qat-drafted jasmine-yomi:0.8b dicta-il/DictaLM-3.0-24B-Thinking:iq4_xs"
    note "  your settings: $CONFIG/yomyomi"
}

# Before anything reads the settings: an older Python stops at their syntax
[[ ${1:-} =~ ^(-h|--help)$ ]] || "$PY" -c 'import sys; sys.exit(sys.version_info < (3, 14))' 2> /dev/null ||
    fail "$PY is missing, or older than 3.14. docs/install.md, Requirements, says what helps"
ALL=0 only='' chosen=()
while [ $# -gt 0 ]; do
    case $1 in
        --only) only=${2:-}; [[ -n $only && " $(setting LLM) " == *" $only "* ]] || fail "--only needs one of these: $(setting LLM)"; shift ;;
        -h | --help) sed -n '2,/^set /{/^set /!s/^# \{0,1\}//p}' "$0"; exit ;;
        check | program | venv | models | dictionaries | voicevox | ollama | dictalm | uninstall) chosen+=("$1") ;;
        *) fail "there is no section $1 (./install.sh --help)" ;;
    esac
    shift
done
[ "$(id -u)" != 0 ] || fail "run it as yourself, not as root"
if [ -n "$only" ]; then
    mkdir -p "$(dirname "$SETTINGS")"; touch "$SETTINGS"
    "$PY" -I - "$SETTINGS" "$only" << 'EOF'
import re, sys, tomllib
path, language = sys.argv[1:]
with open(path, encoding="utf-8") as f:
    old = f.read()
line = f'languages = ["{language}"]'
top = re.split(r"^[ \t]*\[", old, maxsplit=1, flags=re.M)[0]  # below the first [table] it would belong to that
new, found = re.subn(r"^[ \t]*languages\s*=\s*\[[^\]]*\]", line, top, count=1, flags=re.M)
new = (new if found else f"{line}\n{top}") + old[len(top):]
try:
    if tomllib.loads(new)["languages"] != [language]:
        raise ValueError("another value of languages stands there")
except ValueError as e:
    sys.exit(f"\nERROR: {path} was left as it is ({e}). Write {line} at its top yourself, and run this without --only")
with open(path, "w", encoding="utf-8") as f:
    f.write(new)
EOF
fi
OLLAMA_HOST=$(setting OLLAMA); export OLLAMA_HOST
[ ${#chosen[@]} -gt 0 ] || { chosen=("${SECTIONS[@]}"); ALL=1; }
[ "${chosen[*]}" = uninstall ] || do_check
for s in "${chosen[@]}"; do [ "$s" = check ] || STEPS=$((STEPS + 1)); done
for s in "${chosen[@]}"; do [ "$s" = check ] || "do_$s"; done
[ "${chosen[*]}" = check ] || [ "${chosen[*]}" = uninstall ] || printf '\n== all done in %dm%02ds\n' $(((SECONDS - T0) / 60)) $(((SECONDS - T0) % 60))
