#!/usr/bin/env bash
set -euo pipefail

REPO="lfaoliveira/app-life-saver"
DESTINO="$HOME/app-life-saver"
RAIZ=""
UNIGETUI_RELEASES="https://github.com/Devolutions/UniGetUI/releases/latest/download"

# UniGetUI: .deb da última release (não está nos repositórios).
instalar_unigetui() {
    local arch deb
    case "$(uname -m)" in
        x86_64 | amd64) arch="x64" ;;
        aarch64 | arm64) arch="arm64" ;;
        *) echo "  UniGetUI: unsupported architecture $(uname -m)" >&2; return 1 ;;
    esac
    deb="$(mktemp --suffix=.deb)"
    if curl -fsSL "$UNIGETUI_RELEASES/UniGetUI.linux-$arch.deb" -o "$deb" &&
        sudo apt-get install -y "$deb"; then
        rm -f "$deb"
    else
        rm -f "$deb"
        return 1
    fi
}

# Login do GitHub pela CLI do UniGetUI (device flow). O flow precisa de uma sessão
# do app: usa a aberta ou sobe uma --headless e encerra no fim.
autenticar_unigetui() {
    local uniget exe=/opt/unigetui/UniGetUI pid="" i ok=1
    uniget="$(command -v uniget || echo /opt/unigetui/uniget)"

    if ! timeout 15 "$uniget" app status >/dev/null 2>&1; then
        "$exe" --headless >/dev/null 2>&1 &
        pid=$!
        for i in $(seq 24); do
            sleep 5
            timeout 15 "$uniget" app status >/dev/null 2>&1 && break
        done
    fi

    "$uniget" backup github login start --launch-browser || ok=0
    if ((ok)); then
        ok=0
        for i in 1 2 3; do
            read -r -p "  authorize the code in the browser, then press Enter... " _ || true
            if "$uniget" backup github login complete; then
                ok=1
                break
            fi
            echo "  not authorized yet; try again." >&2
        done
    fi

    if [[ -n "$pid" ]]; then
        "$uniget" app quit >/dev/null 2>&1 || true
        wait "$pid" 2>/dev/null || true
    fi
    ((ok))
}

if [[ -f "${BASH_SOURCE[0]:-}" ]]; then
    CANDIDATO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
    if [[ -f "$CANDIDATO/setup.py" ]]; then
        RAIZ="$CANDIDATO"
    fi
fi

if [[ -z "$RAIZ" && -f "$PWD/setup.py" && -f "$PWD/init.sh" ]]; then
    RAIZ="$PWD"
fi

if [[ -z "$RAIZ" ]]; then
    if [[ -f "$DESTINO/setup.py" ]]; then
        RAIZ="$DESTINO"
    elif [[ -e "$DESTINO" ]]; then
        echo "Destination exists but is not an app-life-saver checkout: $DESTINO" >&2
        exit 1
    else
        echo "Downloading $REPO to $DESTINO ..."
        TMP="$(mktemp -d)"
        trap 'rm -rf "$TMP"' EXIT
        curl -fsSL "https://github.com/$REPO/archive/refs/heads/main.tar.gz" \
            -o "$TMP/repo.tar.gz"
        tar -xzf "$TMP/repo.tar.gz" -C "$TMP"
        mv "$TMP/app-life-saver-main" "$DESTINO"
        RAIZ="$DESTINO"
    fi
fi

if ! command -v mise >/dev/null 2>&1; then
    curl -fsSL https://mise.run | sh
    export PATH="$HOME/.local/bin:$PATH"
fi
command -v mise >/dev/null 2>&1 || {
    echo "mise installation failed or mise is not on PATH." >&2
    exit 1
}

cd "$RAIZ"
mise trust
mise install
PYTHON="$(mise which python)"
if [[ -z "$PYTHON" ]]; then
    echo "mise could not install Python." >&2
    exit 1
fi

# UniGetUI antes do resto, para gerenciar as instalações por ele. O mise pergunta
# (task com `confirm`); recusar ou falhar não interrompe o setup.
echo
echo "== UniGetUI"
if [[ "$(mise run uniget || true)" == *CONFIRMADO* ]]; then
    if instalar_unigetui; then
        autenticar_unigetui ||
            echo "  GitHub login failed; run 'uniget backup github login start --launch-browser' later." >&2
    else
        echo "  UniGetUI installation failed; skipping the GitHub login." >&2
    fi
else
    echo "  skipped."
fi

"$PYTHON" setup.py "$@"
