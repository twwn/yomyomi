# Install

## Requirements

Developed and tested on one computer: Arch Linux, sway and an RTX 5070 Ti. [Measured numbers](#measured-numbers) says what else was tried.

### System

- Linux on x86-64, with systemd and PipeWire.
- Wayland, with [sway](https://swaywm.org/), [Hyprland](https://hypr.land/), [niri](https://github.com/niri-wm/niri) or KDE Plasma 6. [GNOME and other compositors](#other-compositors) work with less comfort.
- Programs as new as those in Ubuntu 26.04: Python 3.14, GTK 3.24, WebKitGTK 2.52, mpv 0.41, Node.js 22.22. Older ones were not tried.
  - The installer refuses Python before 3.14 and Node.js before 22.13.
  - New enough: Ubuntu 26.04, Fedora 44, openSUSE Tumbleweed, the coming Debian 14.
  - Too old: Debian 13, although it is the current Debian (Python 3.13, Node.js 20), and Ubuntu 24.04 (Python 3.12, Node.js 18).
  - Upgrading single programs by hand does not solve that. It works for [Node.js](https://nodejs.org/en/download), but the windows need the system's own Python, with its GTK. Do not replace that one: other programs of the system need it as it is.
  - Upgrading the whole system does: to Debian testing, which becomes Debian 14, or to Ubuntu 26.04.

### Graphics card

Reading the screen needs none: text recognition, word analysis and voices run on the processor.
Translations and videos are much faster with an NVIDIA card:

- **16 GB:** everything at the same time.
- **8 to 12 GB:** when there is not enough room, Ollama puts a part of the language model on the processor. With half of it there, it writes 18 tokens per second. For videos, choose one:
  - [`speech_on = "processor"`](settings.md#processor-and-graphics-card) leaves the card to the language model.
  - [`yomyomi-subs`](subtitles.md) hears first and translates afterwards: each has the card for itself.
  - A [smaller language model](settings.md#language-model) needs less room.
- **6 GB:** the speech recognition hears fewer parts at once when the memory runs out. That was not tried on such a card.
- **Less than 6 GB, or a card that PyTorch no longer supports** (older than the GTX 16 and RTX 20 series): videos are heard on the processor.
- **No NVIDIA card:** the installer takes PyTorch for the processor. A video is then heard twice as fast as it plays in Hebrew, 4 to 5 times in Japanese.
- **AMD:** cards may work through ROCm; nobody has tried. `TORCH_BACKEND=… ./install.sh venv` takes another build of PyTorch, with the values of uv's `--torch-backend`. Set it at every later run, too.

What | Graphics memory | On the RTX 5070 Ti | On the processor (i7-13700K)
-----|-----------------|--------------------|-----------------------------
Translation and grammar (Gemma 4 12B) | 8.2 GB | 214 tokens per second | 15 tokens per second
Readings of Japanese words (jasmine-yomi 0.8B) | 1.1 GB | 0.07 s for a sentence | 0.45 s for a sentence
Hearing Japanese | up to 6.2 GB | 10 minutes of talk in 9 s | 2 minutes in 26 s
Hearing Hebrew | up to 5.2 GB | 10 minutes of talk in 9 s | 2 minutes in 60 s
DictaLM 3.0 24B, optional | 12 GB and more | not measured | too slow

A token is about three quarters of an English word.

### Memory

16 GB, or 32 GB without a graphics card.

- Hebrew: up to 5.5 GB. Japanese: less than 1 GB, and 1 GB for the voices. All of it is freed 15 minutes after the window closes.
- Without a graphics card, the language models take 9 GB more, and hearing a video up to 10 GB.
- Building the Japanese dictionaries takes 6 GB for a few minutes.

### Disk

33 GB for both languages, 26 GB for Japanese alone, 22 GB for Hebrew alone. [Each part](#disk-in-parts)

## Packages

On Arch Linux:

```bash
sudo pacman -S --needed uv git curl ffmpeg pipewire-audio wl-clipboard slurp grim libnotify \
    python-gobject gtk3 webkit2gtk-4.1 noto-fonts noto-fonts-cjk nodejs 7zip espeak-ng
```

On Ubuntu 26.04, and [uv](https://docs.astral.sh/uv/getting-started/installation/) from its own installer:

```bash
sudo apt install --no-install-recommends ca-certificates git curl ffmpeg pipewire-bin wl-clipboard slurp grim libnotify-bin \
    python3-gi gir1.2-gtk-3.0 gir1.2-webkit2-4.1 fonts-noto-core fonts-noto-cjk nodejs 7zip espeak-ng
```

On Fedora 44:

```bash
sudo dnf install git curl ffmpeg-free pipewire-utils wl-clipboard slurp grim libnotify uv \
    python3-gobject gobject-introspection gtk3 webkit2gtk4.1 nodejs 7zip espeak-ng \
    google-noto-{sans,serif}-hebrew-fonts google-noto-{sans,serif}-cjk-fonts
```

Fedora's own ffmpeg decodes no HEVC video, neither for yomyomi nor for mpv; [RPM Fusion](https://rpmfusion.org/) has a full one.

`nodejs` and `7zip` are for Japanese only, `espeak-ng` is for Hebrew only.

Other distributions have the same programs under other names. `./install.sh check` tells what is missing.

### For translations and videos

On Arch Linux (without an NVIDIA card: `ollama` in place of `ollama-cuda`):

```bash
sudo pacman -S --needed ollama-cuda mpv gtk-layer-shell python-cairo xdg-utils
sudo systemctl enable --now ollama
```

On Ubuntu 26.04, and [Ollama](https://ollama.com/download/linux) from its own installer:

```bash
sudo apt install --no-install-recommends mpv gir1.2-gtklayershell-0.1 python3-gi-cairo xdg-utils
```

On Fedora 44, and [Ollama](https://ollama.com/download/linux) from its own installer:

```bash
sudo dnf install mpv gtk-layer-shell python3-cairo xdg-utils
```

- Ollama has to run before you start the installer: `systemctl status ollama`.
- Installed later: `./install.sh ollama` gets the language models.

What each one adds, and what else there is:

Package | Adds
--------|-----
Ollama | translations, grammar notes, meanings of Hebrew words
`mpv` | `yomyomi-subs`
`mpv`, and the packages for GTK's layer shell and cairo | text over videos
`mkvtoolnix-cli` (Ubuntu and Fedora: `mkvtoolnix`) | `yomyomi-subs --mkv`
[GoldenDict-ng](https://github.com/xiaoyifang/goldendict-ng) | a dictionary for clicks on words; others: [Settings](settings.md#dictionaries)
`xdg-utils` | websites as dictionaries
The font [Frank Ruhl Libre](https://fonts.google.com/specimen/Frank+Ruhl+Libre) | larger vowel signs in Hebrew; otherwise Noto Serif Hebrew

## Run the installer

```bash
git clone https://github.com/twwn/yomyomi
cd yomyomi
./install.sh
```

For one language: `./install.sh --only ja` or `./install.sh --only he`.

It downloads about 26 GB, for one language 18 to 19 GB, and shows what it is doing. Building the Japanese dictionaries takes about ten minutes.
Stopped or failed, it can be run again: what is there is not downloaded twice, and updates are kept.
Keep the folder `yomyomi`: updates and the removal start from it.

Without git: take `yomyomi-….tar.xz` from the [latest release](https://github.com/twwn/yomyomi/releases/latest), and for an update the next one.
This shows that GitHub built it from this repository:

```bash
gh attestation verify yomyomi-*.tar.xz --repo twwn/yomyomi
```

Section | What it does
--------|-------------
`check` | looks whether everything needed is there; always runs first
`program` | copies the program, its man pages and [completions for the shell](#completions-for-the-shell), and starts nothing
`venv` | Python packages, the versions in `constraints.txt`
`models` | the models, at the revisions in `versions.json`
`dictionaries` | builds the Japanese dictionaries from JMdict, KANJIDIC2 and Kanjium
`voicevox` | the Japanese voices
`ollama` | the language models
`dictalm` | a second language model for Hebrew, 13 GB; only when asked for
`uninstall` | removes yomyomi

One section alone: `./install.sh models`.

## Give it keys

### sway

In `~/.config/sway/config` ([the same as a file](../examples/sway.conf)). `Mod4` is the Windows or Super key:

```
# Select an area of the screen
bindsym --no-repeat Mod4+u exec ~/.local/bin/yomyomi
# The text marked with the mouse
bindsym --no-repeat Mod4+Shift+u exec ~/.local/bin/yomyomi -p

for_window [app_id="^yomyomi(-update)?$"] floating enable
```

Then reload sway:

```bash
swaymsg reload
```

### Hyprland

In `~/.config/hypr/hyprland.lua` ([the same as a file](../examples/hyprland.lua)). `SUPER` is the Windows key:

```lua
-- Select an area of the screen
hl.bind("SUPER + U", hl.dsp.exec_cmd("~/.local/bin/yomyomi"))
-- The text marked with the mouse
hl.bind("SUPER + SHIFT + U", hl.dsp.exec_cmd("~/.local/bin/yomyomi -p"))

hl.window_rule({ match = { class = "^yomyomi(-update)?$" }, float = true })
-- Without these the frame of the selection fades into the picture, and the text over videos fades in
hl.layer_rule({ match = { namespace = "^(selection|yomyomi)$" }, no_anim = true })
```

Hyprland reads the file again when you save it.

Hyprland 0.53 and 0.54, e.g. in Ubuntu 26.04, read `~/.config/hypr/hyprland.conf`:

```
bind = SUPER, U, exec, ~/.local/bin/yomyomi
bind = SUPER SHIFT, U, exec, ~/.local/bin/yomyomi -p

windowrule = match:class ^yomyomi(-update)?$, float on
layerrule = match:namespace ^(selection|yomyomi)$, no_anim on
```

### niri

In `~/.config/niri/config.kdl` ([the same as a file](../examples/niri.kdl)). `Mod` is the Windows or Super key:

```kdl
// These go into the "binds" that are there. niri's own configuration uses both keys already: remove those lines
binds {
    // Select an area of the screen
    Mod+U { spawn-sh "~/.local/bin/yomyomi"; }
    // The text marked with the mouse
    Mod+Shift+U { spawn-sh "~/.local/bin/yomyomi -p"; }
}

window-rule {
    match app-id="^yomyomi(-update)?$"
    open-floating true
}
```

niri reads the file again when you save it. `niri validate` shows mistakes.

### labwc

In `~/.config/labwc/rc.xml`, inside `<labwc_config>` ([the same as a file](../examples/labwc.xml)). `W` is the Windows or Super key:

```xml
<keyboard>
  <default />
  <!-- Select an area of the screen -->
  <keybind key="W-u">
    <action name="Execute" command="~/.local/bin/yomyomi" />
  </keybind>
  <!-- The text marked with the mouse -->
  <keybind key="W-S-u">
    <action name="Execute" command="~/.local/bin/yomyomi -p" />
  </keybind>
</keyboard>
```

Then `labwc --reconfigure`.
[Other compositors](#other-compositors) says what is different there.

### KDE

In System Settings › Keyboard › Shortcuts, for each of the two:

1. Choose *Add New › Command or Script…*. Enter the command and press *Add*.
2. Open the new entry. Press *Add…* under *Custom shortcuts*, then the key.
3. Press *Apply*.

Command | Key
--------|----
`sh -c "~/.local/bin/yomyomi"` | Meta+U
`sh -c "~/.local/bin/yomyomi -p"` | Meta+Shift+U

KDE does not let `grim` take the picture. Spectacle does it. Most installations of KDE have it. Its package is `spectacle`, in Ubuntu `kde-spectacle`.

### GNOME

In Settings › Keyboard › View and Customize Shortcuts › Custom Shortcuts, press *Add Shortcut* for each of the two:

Name | Command | Shortcut
-----|---------|---------
yomyomi | `sh -c "~/.local/bin/yomyomi"` | Super+U
yomyomi, marked text | `sh -c "~/.local/bin/yomyomi -p"` | Super+Shift+U

GNOME's own screenshot tool opens. Choose *Selection* if it is not chosen. Draw the area, then press Enter.
The tool also copies the picture to the clipboard.

The text over videos needs Xwayland there. Most installations of GNOME have it.
[Other compositors](#other-compositors) says what else is different there.

### Other compositors

In GNOME, labwc and all others, yomyomi cannot ask where windows are, or move them:

- The window opens where the compositor puts it, not beside the text.
- The text over videos stands at the foot of the screen that mpv is on. So it fits a video in full screen.
- It also stays when another window covers mpv.

niri does not say where a tiled window is. There the text is over the picture when mpv floats or fills the screen, and otherwise at the foot of the screen.

Where `slurp` cannot work, as in GNOME, yomyomi asks the desktop portal for the picture. `yomyomi -i FILE` reads a picture that is there already.

### Then

Press the key and select a sentence: [Text on the screen](window.md) explains what you see.
In mpv, `Ctrl+u` works after a restart of mpv: [Videos](videos.md).

## Completions for the shell

`Tab` completes the options of the three commands.

- **bash:** needs the package `bash-completion`.
- **fish, Nushell:** nothing to do.
- **zsh:** has no folder of its own for this below the home folder. Put this line into `~/.zshrc`, before `compinit`:

```zsh
fpath=(~/.local/share/zsh/site-functions $fpath)
```

They work from the next shell that you open.

## Check it

```bash
~/.local/share/yomyomi/venv/bin/python -I ~/.local/share/yomyomi/selftest.py
```

It reads, analyses and speaks known examples, and hears a short talk, in about a minute.
The last line should be `all right`. A line that begins with `WRONG` names what failed.
`--voicevox` and `--llm gemma4:12b-it-qat-drafted` add the Japanese voice and the language model.

## Updates

`yomyomi-update` looks for newer models, packages and dictionaries, and shows a window with their sizes.
Nothing is installed without a click.
After an update it runs the self-test. If something comes out wrong, the versions from before return.
They also return when you cancel an update. After an interruption, such as a power cut, open the window again: it puts them back first.

![The window with one update: what it is for, both versions, its size, and that it brings new program code](images/updates.avif)

A look every week, with a notification when there is something:

```bash
systemctl --user enable --now yomyomi-update.timer
```

`yomyomi-update --check` prints them in the terminal.

It does not look for a new version of yomyomi itself. For that, in the folder you cloned:

```bash
git pull
./install.sh
```

[The changelog](../ChangeLog.md) says what is new.

## Remove it

In the folder you cloned:

```bash
./install.sh uninstall
```

It lists what it deletes and asks first.
These stay: the models in the shared folders, what `uv` keeps, and your settings. It prints the commands for the first two, and the folder of the settings.

## What it puts where

- `~/.local/share/yomyomi` – the program, its Python packages, the dictionaries
- `~/.local/bin/yomyomi`, `yomyomi-subs`, `yomyomi-update`
- `~/.local/share/man/man1/yomyomi.1`, `yomyomi-subs.1`, `yomyomi-update.1`, and `yomyomi.5` in `man5` beside it: the man pages
- In `~/.local/share`, the completions: `bash-completion/completions/yomyomi`, `yomyomi-subs` and `yomyomi-update`, `fish/vendor_completions.d/yomyomi.fish`, `yomyomi-subs.fish` and `yomyomi-update.fish`, `zsh/site-functions/_yomyomi`, `nushell/vendor/autoload/yomyomi.nu`
- `~/.local/share/icons/hicolor/scalable/apps/yomyomi.svg`, the icon
- `~/.local/opt/voicevox_engine-*`
- `~/.config/mpv/scripts/yomyomi.lua`
- `~/.config/systemd/user/yomyomi-update.service`, `yomyomi-update.timer`, `voicevox-engine.service` – none of them enabled
- `~/.local/state/yomyomi` – what the window remembers, logs
- `~/.cache/huggingface` – the models, shared with other programs
- `~/.cache/uv` – the Python packages once more; on the same disk these are links
- `~/.local/share/uv` – Python 3.14 for them
- Ollama's own folder – the language model
- `~/.config/yomyomi` – your [settings](settings.md); the installer writes there only with `--only`

If you have set `XDG_CONFIG_HOME` or `XDG_STATE_HOME`, they replace `~/.config` and `~/.local/state`. `XDG_DATA_HOME` counts for the icon and the completions only. uv, Hugging Face and Ollama have variables of their own.
Set them for the whole session, not only in the shell: the key and systemd have to know them too.

Another folder for the models: `HF_HUB_CACHE=/path ./install.sh`. yomyomi remembers it.

## Measured numbers

Every number on this page was measured on one computer: Arch Linux (December 2026), sway 1.12, RTX 5070 Ti with 16 GB, i7-13700K, 32 GB of memory.

- The installation without an NVIDIA card was tried too, in a container with nothing but the packages above.
- On Ubuntu 26.04 and Fedora 44, also in containers, only the packages, `./install.sh check` and the tests without models were tried.
- Hyprland 0.57, niri 26.04, KDE's KWin 6.8, GNOME Shell 51 and labwc 0.20 were tried without a real screen: the window, and the text over mpv. Of Hyprland 0.53 only the commands that place windows.
- KWin 6.6 and GNOME Shell 50, the versions of Ubuntu 26.04, were tried the same way.
- The keys were pressed there too, except in GNOME Shell 50 and in KWin 6.6.
- In KWin 6.8 also a mouse, a screen at 125 and 150 %, and two screens of which one is at 150 %.
- Other systems and cards should work, but nobody has tried them.

### Disk in parts

Part | Both | Japanese | Hebrew
-----|------|----------|-------
Python packages | 6.6 GB | 6.6 GB | 6.6 GB
Models | 13.3 GB | 6.8 GB | 7.6 GB
Japanese dictionaries | 2 GB | 2 GB | –
Hebrew word list, unpacked | 0.5 GB | – | 0.5 GB
VOICEVOX | 2.2 GB | 2.2 GB | –
Ollama's models | 8.2 GB | 8.2 GB | 7.4 GB
**Together** | **33 GB** | **26 GB** | **22 GB**

Without an NVIDIA card the Python packages take 2 GB.

### Memory in detail

- Ollama keeps the last sentences whose readings it was asked for, up to 2 GB. yomyomi frees that from time to time.
- The analysis, the speech recognition and the building of the dictionaries have a limit (`MemoryMax`): when memory runs out, they end alone. Ollama and VOICEVOX have none.
