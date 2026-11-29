# app-life-saver

On a freshly formatted Windows machine, in **PowerShell as Administrator**:

```powershell
irm https://raw.githubusercontent.com/lfaoliveira/app-life-saver/main/init.ps1 | iex
```

On Linux, run the matching bootstrap:

```bash
curl -fsSL https://raw.githubusercontent.com/lfaoliveira/app-life-saver/main/init.sh | bash
```

Both scripts download the repo if needed, install mise and its runtimes, then run the
platform-specific setup. No git or Python needed.

---

## What happens

```
init.ps1 / init.sh  (OS bootstrap)
 ├─ downloads the repo if not already running from inside it
 ├─ installs mise (winget on Windows, mise.run on Linux)
 ├─ mise install      (python, node, java, go, chezmoi…)
 ├─ mise asks: install UniGetUI and sign in to GitHub?   (optional)
 └─ python setup.py <profile>
       ├─ Windows    winget packages, chezmoi, debloater, PowerShell update
       └─ Linux      apt + flatpak packages, docker group, chezmoi
```

| File            | Purpose                                                |
| --------------- | ------------------------------------------------------ |
| `init.ps1`      | Windows bootstrap: winget → mise → UniGetUI → `setup.py` |
| `init.sh`       | Linux bootstrap: mise → UniGetUI → `setup.py`          |
| `setup.py`      | Setup entry point (stdlib only): `Installer` base class, `WindowsInstaller`, `LinuxInstaller` |
| `packages.toml` | Packages grouped by OS and profile, each with its manager |
| `mise.toml`     | Runtimes and CLIs (python, node, java, go, chezmoi…)   |
| `chezmoi/`      | Dotfiles                                               |

## Profiles

- **work** — development machine (the `work` list in `packages.toml`)
- **personal** — `work` + games, media, etc. (the `personal` list)

## Using an already-downloaded repo

```powershell
powershell -ExecutionPolicy Bypass -File .\init.ps1 -Perfil personal   # full flow
mise run setup -- work                                                 # setup.py; works on both OSes
```

`-ExecutionPolicy Bypass` is needed because a freshly installed Windows blocks local `.ps1` files.
On Linux, use `bash init.sh personal` for the full bootstrap or `mise run setup -- personal`
when the repo and mise runtimes are already installed.

## Adding a program

Add an entry with the app name and its manager to the OS and profile table in
`packages.toml` (`[windows.work]`, `[windows.personal]`, `[linux.work]` or
`[linux.personal]`), then run `mise run setup -- <profile>` again:

```toml
[windows.work]
packages = [{ app = "Mozilla.Firefox", manager = "winget" }]   # winget search <name>

[linux.personal]
packages = [{ app = "org.mozilla.firefox", manager = "flatpak" }]
```

Managers: `winget` on Windows; `apt`, `flatpak` and `github-deb` on Linux. An unknown manager or a
malformed entry stops the setup before installing anything.
On Windows, whatever is already installed is recognized and doesn't count as a failure.

## Linux (Debian / Ubuntu)

Only Debian-based distros are supported (`apt-get` is required). `init.sh` bootstraps mise and
the runtimes, then `setup.py` picks `LinuxInstaller` (or `WindowsInstaller` on Windows). The
shared flow lives in the `Installer` base class: profiles, `packages.toml`, `chezmoi init` and the
final summary of failures.

```bash
bash init.sh work
bash init.sh personal
# or, after bootstrap:
mise run setup -- personal
```

The Linux setup installs the selected profile packages (in one batch,
falling back to one by one to pinpoint failures), adds you to the `docker` group and runs
`chezmoi init`. Linux package lists are in `packages.toml`.

`flatpak` entries are installed with `flatpak install --user` from Flathub, after the distro
packages (`flatpak` itself is in the apt list); the Flathub remote is added if missing.

`github-deb` entries take a GitHub repository (`owner/repo`) instead of an app name: the setup looks up the
latest release, downloads its `.deb` for your architecture and installs it with `apt-get`. It is used for
apps that are neither in the Debian repos nor on Flathub, like Hydra Launcher
(`hydralauncher/hydra`, `[linux.personal]`; its releases only ship an `amd64` `.deb`).

Notes:

- **Debian**: `unrar` and `steam-installer` live in `non-free`; enable `contrib non-free non-free-firmware` in `/etc/apt/sources.list`. Steam also needs i386: `sudo dpkg --add-architecture i386`.
- **Docker Desktop** doesn't exist on Linux; the list installs `docker` + `compose` and the script adds you to the `docker` group (log out and back in).
- **VS Code**: not in the Debian repos; use the Microsoft repository or VSCodium.
- **AWS CLI** from the distro is v1; for v2 use the official installer.
- **No Linux equivalent (skipped)**: Claude Desktop, OpenCode Desktop (use the official install script), WinRAR (use `unrar`/`7zip`), Twinkle Tray (use `brightnessctl`/`ddcutil`), MSI Afterburner (use `mangohud`/`corectrl`), Epic Games (use Heroic, listed as a `flatpak` entry in `[linux.personal]`).
- **Not in the distro repos**: Brave, IntelliJ IDEA Community, Bruno, Postman, Obsidian, Spotify, Discord and Heroic are `flatpak` entries in `packages.toml`; Beekeeper Studio is available as an AppImage.

## Recommended app manager

[UniGetUI](https://devolutions.net/unigetui/) (by Devolutions) is a recommended app manager: a single GUI for winget, Scoop, Chocolatey and other package managers, so the rest of the installs can be managed from it.

It is handled by `init.ps1` / `init.sh`, before `setup.py` installs anything. After `mise install`, the
`uniget` task in `mise.toml` (which has a `confirm` prompt) asks whether to install UniGetUI and sign in to
GitHub now, for its cloud backups. Answering no (or running without a terminal) skips both. If you say yes:

- **Windows** — `winget install Devolutions.UniGetUI`.
- **Linux** — the latest `.deb` from GitHub Releases (`apt-get install`).
- **Sign-in** — through UniGetUI's own CLI (`uniget backup github login start` / `complete`, GitHub's
  device flow): the code is printed, you authorize it in the browser and press Enter in the terminal
  (up to 3 attempts). When no UniGetUI session is running, one is started with `--headless` for the login
  and closed afterwards.

To sign in later: `uniget backup github login start --launch-browser`, authorize the code, then
`uniget backup github login complete`.

## Troubleshooting

- **Some package failed**: the summary at the end lists each failure with its code and the last winget message. Just run the setup again.
- **`winget` not recognized right after formatting**: App Installer is still registering. Run `Add-AppxPackage -RegisterByFamilyName -MainPackage Microsoft.DesktopAppInstaller_8wekyb3d8bbwe` and try again.
- **Command not found after setup**: close and reopen the terminal to reload PATH.

Credentials to configure after installation: [AUTH.md](AUTH.md). Dotfiles: [chezmoi/README.md](chezmoi/README.md).
