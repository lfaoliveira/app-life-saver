"""Setup da máquina: pacotes do perfil -> chezmoi (-> debloater no Windows).

Uso: python setup.py [work|personal]
Windows usa winget; Linux (Debian/Ubuntu) usa apt-get e flatpak.
UniGetUI e o login do GitHub ficam no init.ps1/init.sh, antes deste script.
Falhas não interrompem nada: aparecem só no resumo do fim.

O fluxo comum fica em `Installer`; `WindowsInstaller` e `LinuxInstaller` só
dizem como instalar os pacotes de cada sistema.
"""

import getpass
import io
import json
import platform
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
import urllib.request
from abc import ABC, abstractmethod
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import TracebackType

PACOTES_TOML = Path(__file__).resolve().parent / "packages.toml"

# fmt: off
CHEZMOI_INIT = ["mise", "x", "--", "chezmoi", "init"]
# fmt: on

Erro = str | None  # None = deu certo
Pacote = dict[str, str]  # {"app": "Mozilla.Firefox", "manager": "winget"}


class Progresso:
    """Linha temporária no pé da tela: barra ASCII, tempo e pacotes em andamento.

    As mensagens normais são impressas acima dela. A linha some ao sair do
    `with`, seja ao chegar em 100% ou por erro. Fora de um terminal (saída
    redirecionada) só as mensagens são impressas.
    """

    LARGURA_BARRA = 20

    def __init__(self, pacotes: list[str]) -> None:
        self.total = len(pacotes)
        self.largura_nome = max(map(len, pacotes), default=0)
        self.concluidos = 0
        self.em_andamento: list[str] = []
        self.inicio = time.monotonic()
        self.terminal = sys.stdout.isatty()
        self.lock = threading.Lock()
        self.parar = threading.Event()

    def __enter__(self) -> "Progresso":
        threading.Thread(target=self._relogio, daemon=True).start()
        return self

    def __exit__(
        self,
        tipo: type[BaseException] | None,
        erro: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.parar.set()
        with self.lock:
            self._apagar()

    def comecou(self, pacote: str, status: str) -> None:
        with self.lock:
            self.em_andamento.append(pacote)
            self._imprimir(pacote, status)

    def avisar(self, pacote: str, status: str) -> None:
        with self.lock:
            self._imprimir(pacote, status)

    def terminou(self, pacote: str, status: str) -> None:
        with self.lock:
            self.em_andamento.remove(pacote)
            self.concluidos += 1
            self._imprimir(pacote, status)

    # Os métodos abaixo assumem que o lock já está com quem chamou.
    def _imprimir(self, pacote: str, status: str) -> None:
        """Nome do pacote alinhado à esquerda, status à direita."""
        self._apagar()
        print(f"  {pacote:<{self.largura_nome}}  {status}")
        self._desenhar()

    def _desenhar(self) -> None:
        if not self.terminal or self.parar.is_set():
            return
        cheio = self.LARGURA_BARRA * self.concluidos // self.total
        barra = "#" * cheio + "-" * (self.LARGURA_BARRA - cheio)
        minutos, segundos = divmod(int(time.monotonic() - self.inicio), 60)
        linha = (
            f"[{barra}] {self.concluidos}/{self.total} "
            f"{minutos:02}:{segundos:02} | {', '.join(self.em_andamento)}"
        )
        largura = shutil.get_terminal_size().columns - 1
        sys.stdout.write("\r" + linha[:largura].ljust(largura))
        sys.stdout.flush()

    def _apagar(self) -> None:
        if self.terminal:
            largura = shutil.get_terminal_size().columns - 1
            sys.stdout.write("\r" + " " * largura + "\r")

    def _relogio(self) -> None:
        while not self.parar.wait(1):
            with self.lock:
                self._desenhar()


def ultima_linha(texto: str) -> str:
    linhas = [linha.strip() for linha in texto.splitlines() if linha.strip()]
    return linhas[-1] if linhas else ""


def rodar(comando: list[str]) -> Erro:
    codigo = subprocess.run(comando).returncode
    return None if codigo == 0 else f"saiu com código {codigo}"


def capturar(comando: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(comando, capture_output=True, text=True, encoding="utf-8", errors="replace")


# --- Escolha de perfil e resumo, comuns aos instaladores ---------------------


def escolher_perfil(perfis: list[str]) -> str:
    if len(sys.argv) > 1:
        perfil = sys.argv[1]
    else:
        try:
            perfil = input(f"Perfil ({'/'.join(perfis)}): ").strip()
        except EOFError:
            sys.exit(f"Perfil não informado: use python setup.py {'|'.join(perfis)}")

    if perfil not in perfis:
        sys.exit(f"Perfil inválido: {perfil!r}")
    return perfil


def pacotes_do_perfil(listas: dict[str, dict[str, list[Pacote]]], perfil: str) -> list[Pacote]:
    """`work` é a base de todos os perfis; os outros somam a própria lista."""
    if perfil == "work":
        return listas["work"]["packages"]
    return listas["work"]["packages"] + listas[perfil]["packages"]


def mostrar_resumo(erros: dict[str, Erro]) -> None:
    falhas = {nome: erro for nome, erro in erros.items() if erro is not None}
    print("\n== resumo")
    if not falhas:
        print("  tudo certo")
        return
    for nome, erro in falhas.items():
        print(f"  {nome}: {erro}")
    print(f"  {len(falhas)} falha(s)")


# --- Instaladores ---------------------------------------------------------------


class Installer(ABC):
    """Fluxo comum: perfil -> pacotes -> instalar -> chezmoi -> pós -> resumo."""

    sistema: str  # chave do sistema no packages.toml
    gerenciadores: frozenset[str]  # valores aceitos em `manager`

    def __init__(self, listas: dict) -> None:
        self.listas = listas[self.sistema]

    def run(self) -> None:
        perfil = escolher_perfil(list(self.listas))
        pacotes = pacotes_do_perfil(self.listas, perfil)
        self.validar(pacotes)

        erros = self.instalar(perfil, pacotes)

        print("\n== chezmoi")
        erros["chezmoi"] = rodar(CHEZMOI_INIT)

        erros |= self.pos_instalacao()
        mostrar_resumo(erros)
        self.finalizar()

    def validar(self, pacotes: list[Pacote]) -> None:
        """Falha cedo (e com clareza) em entrada malformada ou gerenciador desconhecido."""
        for pacote in pacotes:
            if set(pacote) != {"app", "manager"}:
                sys.exit(f"packages.toml: entrada inválida {pacote} (use app e manager)")
            if pacote["manager"] not in self.gerenciadores:
                sys.exit(
                    f"packages.toml: gerenciador {pacote['manager']!r} de "
                    f"{pacote['app']!r} não é suportado no {self.sistema} "
                    f"({', '.join(sorted(self.gerenciadores))})"
                )

    @staticmethod
    def apps_do(pacotes: list[Pacote], gerenciador: str) -> list[str]:
        return [p["app"] for p in pacotes if p["manager"] == gerenciador]

    @abstractmethod
    def instalar(self, perfil: str, pacotes: list[Pacote]) -> dict[str, Erro]:
        """Instala os pacotes do perfil e devolve o erro (ou None) de cada um."""

    def pos_instalacao(self) -> dict[str, Erro]:
        """Etapas do sistema que vêm depois do chezmoi."""
        return {}

    def finalizar(self) -> None:
        """Avisos finais, depois do resumo."""


class WindowsInstaller(Installer):
    sistema = "windows"
    gerenciadores = frozenset({"winget"})

    PARALELO = 4
    TENTATIVAS = 3
    ESPERA_ENTRE_TENTATIVAS = 10  # segundos, multiplicado pela tentativa

    # winget devolve HRESULTs; estes contam como sucesso (0 = instalou/atualizou)
    STATUS_WINGET = {0x8A150061: "já instalado", 0x8A15002B: "já na última versão"}

    # fmt: off
    WINGET_INSTALL = [
        "winget", "install", "--exact", "--source", "winget", "--silent",
        "--disable-interactivity",
        "--accept-package-agreements", "--accept-source-agreements",
    ]
    DEBLOATER = [
        "powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command",
        "function Clear-Host {}; & ([scriptblock]::Create((irm 'https://debloat.raphi.re/')))",
    ]
    UPDATE_PS1 = ["winget", "upgrade", "Microsoft.PowerShell"]
    # fmt: on

    def instalar(self, perfil: str, pacotes: list[Pacote]) -> dict[str, Erro]:
        apps = self.apps_do(pacotes, "winget")
        print(f"\n== winget ({perfil}, {len(apps)} pacotes)")
        return self.instalar_apps(apps)

    def pos_instalacao(self) -> dict[str, Erro]:
        print("\n== debloater")
        return {
            "debloater": rodar(self.DEBLOATER),
            "powershell": rodar(self.UPDATE_PS1),
        }

    def instalados(self) -> set[str]:
        """IDs já instalados, com um único `winget export` (em minúsculas)."""
        with tempfile.TemporaryDirectory() as pasta:
            arquivo = Path(pasta) / "instalados.json"
            subprocess.run(
                ["winget", "export", "-o", str(arquivo), "--source", "winget",
                 "--accept-source-agreements"],
                capture_output=True,
            )  # fmt: skip
            if not arquivo.exists():
                return set()
            dados = json.loads(arquivo.read_text("utf-8-sig"))
        return {
            pacote["PackageIdentifier"].lower()
            for origem in dados["Sources"]
            for pacote in origem["Packages"]
        }

    def instalar_apps(self, apps: list[str]) -> dict[str, Erro]:
        print("  verificando o que já está instalado...")
        instalados = self.instalados()

        with Progresso(apps) as progresso, ThreadPoolExecutor(self.PARALELO) as executor:
            erros = executor.map(
                lambda app: self.instalar_app(app, app.lower() in instalados, progresso),
                apps,
            )
            return dict(zip(apps, erros, strict=True))

    def instalar_app(self, app: str, ja_instalado: bool, progresso: Progresso) -> Erro:
        """Instala (ou atualiza) um pacote do winget, tentando de novo se falhar."""
        progresso.comecou(app, "atualizando..." if ja_instalado else "instalando...")

        erro = "não executado"
        for tentativa in range(self.TENTATIVAS):
            if tentativa > 0:
                progresso.avisar(app, f"tentando de novo ({tentativa + 1}/{self.TENTATIVAS})")
                # MSI só aceita uma instalação por vez: espera e tenta de novo
                time.sleep(self.ESPERA_ENTRE_TENTATIVAS * tentativa)

            resultado = capturar([*self.WINGET_INSTALL, "--id", app])
            codigo = resultado.returncode & 0xFFFFFFFF  # HRESULT como inteiro sem sinal
            if codigo == 0 or codigo in self.STATUS_WINGET:
                status = self.STATUS_WINGET.get(codigo, "atualizado" if ja_instalado else "instalado")
                progresso.terminou(app, f"ok, {status}")
                return None
            erro = f"0x{codigo:08X} {ultima_linha(resultado.stdout)}"

        progresso.terminou(app, "FALHOU (detalhes no resumo)")
        return erro


class LinuxInstaller(Installer):
    """Debian/Ubuntu: apt-get, flatpak (Flathub) e .deb de releases do GitHub."""

    sistema = "linux"
    gerenciadores = frozenset({"apt", "flatpak", "github-deb"})

    FLATHUB = "https://dl.flathub.org/repo/flathub.flatpakrepo"

    # fmt: off
    APT_INSTALL = ["sudo", "apt-get", "install", "-y"]
    FLATPAK_INSTALL = [
        "flatpak", "install", "--user", "--noninteractive", "--assumeyes", "flathub",
    ]
    # fmt: on

    def __init__(self, listas: dict) -> None:
        if not shutil.which("apt-get"):
            sys.exit("Linux não suportado: só Debian/Ubuntu (apt-get).")
        super().__init__(listas)

    def instalar(self, perfil: str, pacotes: list[Pacote]) -> dict[str, Erro]:
        nativos = self.apps_do(pacotes, "apt")
        print(f"\n== apt ({perfil}, {len(nativos)} pacotes)")
        erros = self.instalar_apt(nativos)
        erros |= self.instalar_flatpak(self.apps_do(pacotes, "flatpak"))
        for repo in self.apps_do(pacotes, "github-deb"):
            print(f"\n== github-deb ({repo})")
            erros[repo] = self.instalar_github_deb(repo)
        erros |= self.configurar_docker()
        return erros

    def finalizar(self) -> None:
        print("  abra um terminal novo para recarregar o PATH e o grupo docker.")

    def instalar_apt(self, apps: list[str]) -> dict[str, Erro]:
        if apps:
            rodar(["sudo", "apt-get", "update"])
        return self.instalar_em_lote(self.APT_INSTALL, apps)

    def instalar_flatpak(self, apps: list[str]) -> dict[str, Erro]:
        """Depois do apt, que instala o próprio flatpak."""
        if not apps:
            return {}
        print(f"\n== flatpak ({len(apps)} apps)")
        if not shutil.which("flatpak"):
            return dict.fromkeys(apps, "flatpak não instalado (liste `flatpak` no apt)")
        erro = rodar(["flatpak", "remote-add", "--user", "--if-not-exists", "flathub", self.FLATHUB])
        if erro:
            return dict.fromkeys(apps, f"não consegui adicionar o flathub: {erro}")
        return self.instalar_em_lote(self.FLATPAK_INSTALL, apps)

    def instalar_github_deb(self, repo: str) -> Erro:
        """Último .deb da release `owner/repo` (para apps fora dos repositórios)."""
        arch = "arm64" if platform.machine().lower() in ("aarch64", "arm64") else "amd64"
        try:
            with urllib.request.urlopen(
                f"https://api.github.com/repos/{repo}/releases/latest", timeout=30
            ) as resposta:
                assets = json.load(resposta)["assets"]
        except (OSError, ValueError, KeyError) as erro:
            return f"não consegui consultar a release: {erro}"
        asset = next((a for a in assets if a["name"].endswith(f"_{arch}.deb")), None)
        if asset is None:
            return f"a última release não tem .deb {arch}"

        with tempfile.TemporaryDirectory() as pasta:
            arquivo = Path(pasta) / asset["name"]
            print(f"  baixando {asset['name']}...")
            try:
                urllib.request.urlretrieve(asset["browser_download_url"], arquivo)
            except OSError as erro:
                return f"download falhou: {erro}"
            return rodar([*self.APT_INSTALL, str(arquivo)])

    @staticmethod
    def instalar_em_lote(comando: list[str], pacotes: list[str]) -> dict[str, Erro]:
        """Instala em lote; se algo falhar, tenta um por um para achar o culpado."""
        if not pacotes:
            return {}
        if rodar([*comando, *pacotes]) is None:
            return dict.fromkeys(pacotes)

        print("  instalação em lote falhou; tentando um por um...")
        erros: dict[str, Erro] = {}
        for pacote in pacotes:
            resultado = capturar([*comando, pacote])
            erros[pacote] = (
                None
                if resultado.returncode == 0
                else ultima_linha(resultado.stderr or resultado.stdout)
                or f"saiu com código {resultado.returncode}"
            )
        return erros

    @staticmethod
    def configurar_docker() -> dict[str, Erro]:
        """Docker usável sem sudo depois de sair e entrar na sessão."""
        if not shutil.which("docker"):
            return {}
        print("\n== docker")
        return {
            "docker (grupo)": rodar(["sudo", "groupadd", "-f", "docker"])
            or rodar(["sudo", "usermod", "-aG", "docker", getpass.getuser()])
        }


def main() -> None:
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    classe = platform.system().lower()

    if classe not in ["windows", "linux"]:
        sys.exit(f"Sistema operacional não suportado: {platform.system()}")

    listas = tomllib.loads(PACOTES_TOML.read_text("utf-8"))
    if classe == "windows":
        instalador = WindowsInstaller(listas)
    else:
        instalador = LinuxInstaller(listas)
    instalador.run()


if __name__ == "__main__":
    main()
