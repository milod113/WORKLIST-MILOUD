"""
service_manager.py — Installation de WorklistPin comme service Windows.

Un service Windows tourne dans la session 0, isolée du bureau : il ne peut
pas afficher de fenêtre. Le service « WorklistPin » est donc un superviseur :

  * démarrage automatique avec Windows (compte LocalSystem), redémarré par le
    gestionnaire de services s'il plante ;
  * à chaque ouverture de session, il lance l'interface (WorklistPin.exe
    --agent) DANS la session de l'utilisateur connecté, avec son jeton
    (donc sa configuration %APPDATA%, son presse-papiers, son bureau) ;
  * si l'interface plante, il la relance (anti-boucle : 5 plantages en 2 min
    → pause de 5 min) ;
  * si l'utilisateur choisit « Quitter » (code de sortie 0), elle n'est pas
    relancée avant la prochaine ouverture de session ;
  * arrêter le service ferme l'interface (Job Object).

Ligne de commande (exe compilé, droits administrateur) :
    WorklistPin.exe --install-service   [--quiet]
    WorklistPin.exe --uninstall-service [--quiet]
L'installation copie l'exécutable dans %ProgramFiles%\\WorklistPin et crée
un raccourci dans le menu Démarrer.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import sys
import time
from collections import deque
from logging.handlers import RotatingFileHandler
from pathlib import Path

SERVICE_NAME = "WorklistPin"
SERVICE_DISPLAY = "WorklistPin — Worklist radiologie"
SERVICE_DESCRIPTION = ("Affiche la Modality Worklist dans un panneau épinglé pour les postes "
                       "d'acquisition sans option DICOM MWL. Lance et supervise l'interface "
                       "dans la session de l'utilisateur connecté.")
EXIT_USER_QUIT = 0
EXIT_ALREADY_RUNNING = 3
INSTALL_MARKER = "installed_by_service.flag"

log = logging.getLogger("WorklistPin.service")


# ===========================================================================
# Chemins
# ===========================================================================
def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def install_dir() -> Path:
    return Path(os.environ.get("ProgramW6432") or os.environ.get("ProgramFiles", r"C:\Program Files")) / "WorklistPin"


def program_data_dir() -> Path:
    d = Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "WorklistPin"
    d.mkdir(parents=True, exist_ok=True)
    return d


def start_menu_shortcut() -> Path:
    return (Path(os.environ.get("ProgramData", r"C:\ProgramData"))
            / r"Microsoft\Windows\Start Menu\Programs\WorklistPin.lnk")


def setup_service_logging() -> None:
    if log.handlers:
        return
    h = RotatingFileHandler(program_data_dir() / "service.log", maxBytes=1_000_000,
                            backupCount=2, encoding="utf-8")
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log.addHandler(h)
    log.setLevel(logging.INFO)


# ===========================================================================
# Droits / élévation (utilisés par l'interface, sans pywin32)
# ===========================================================================
def is_admin() -> bool:
    if sys.platform != "win32":
        return False
    import ctypes
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def run_elevated(args: list[str], timeout_s: int = 180) -> tuple[bool, str]:
    """Relance cet exécutable avec élévation UAC et renvoie (succès, message)."""
    import ctypes
    import tempfile
    from ctypes import wintypes

    class SHELLEXECUTEINFOW(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("fMask", ctypes.c_ulong), ("hwnd", wintypes.HWND),
                    ("lpVerb", wintypes.LPCWSTR), ("lpFile", wintypes.LPCWSTR),
                    ("lpParameters", wintypes.LPCWSTR), ("lpDirectory", wintypes.LPCWSTR),
                    ("nShow", ctypes.c_int), ("hInstApp", wintypes.HINSTANCE),
                    ("lpIDList", ctypes.c_void_p), ("lpClass", wintypes.LPCWSTR),
                    ("hkeyClass", wintypes.HKEY), ("dwHotKey", wintypes.DWORD),
                    ("hIconOrMonitor", wintypes.HANDLE), ("hProcess", wintypes.HANDLE)]

    if not is_frozen():
        return False, ("L'installation en service n'est possible qu'à partir de WorklistPin.exe "
                       "compilé (voir build.bat).")
    fd, result_file = tempfile.mkstemp(prefix="worklistpin_", suffix=".json")
    os.close(fd)
    params = subprocess.list2cmdline([*args, "--quiet", "--result-file", result_file])
    sei = SHELLEXECUTEINFOW()
    sei.cbSize = ctypes.sizeof(sei)
    sei.fMask = 0x00000040  # SEE_MASK_NOCLOSEPROCESS
    sei.lpVerb = "runas"
    sei.lpFile = sys.executable
    sei.lpParameters = params
    sei.nShow = 0
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    shell32.ShellExecuteExW.argtypes = [ctypes.POINTER(SHELLEXECUTEINFOW)]
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    try:
        if not shell32.ShellExecuteExW(ctypes.byref(sei)):
            err = ctypes.get_last_error()
            if err == 1223:
                return False, "Opération annulée (autorisation administrateur refusée)."
            return False, f"Impossible de lancer l'opération en administrateur (erreur {err})."
        kernel32.WaitForSingleObject(sei.hProcess, timeout_s * 1000)
        code = wintypes.DWORD()
        kernel32.GetExitCodeProcess(sei.hProcess, ctypes.byref(code))
        kernel32.CloseHandle(sei.hProcess)
        try:
            data = json.loads(Path(result_file).read_text(encoding="utf-8"))
            return bool(data["ok"]), str(data["msg"])
        except (OSError, ValueError, KeyError):
            return code.value == 0, ("Opération terminée." if code.value == 0
                                     else f"Échec (code {code.value}).")
    finally:
        try:
            os.remove(result_file)
        except OSError:
            pass


# ===========================================================================
# État / installation / désinstallation (pywin32)
# ===========================================================================
def service_status() -> str:
    """'absent' | 'running' | 'stopped' | 'starting' | 'stopping' | 'unknown'."""
    if sys.platform != "win32":
        return "absent"
    try:
        import pywintypes
        import win32service
        import win32serviceutil
    except ImportError:
        return "unknown"
    try:
        state = win32serviceutil.QueryServiceStatus(SERVICE_NAME)[1]
    except pywintypes.error as exc:
        return "absent" if exc.winerror == 1060 else "unknown"
    return {
        win32service.SERVICE_RUNNING: "running",
        win32service.SERVICE_STOPPED: "stopped",
        win32service.SERVICE_START_PENDING: "starting",
        win32service.SERVICE_STOP_PENDING: "stopping",
    }.get(state, "unknown")


def _stop_service_and_wait(timeout_s: float = 20) -> None:
    import win32service
    import win32serviceutil

    if service_status() in ("running", "starting"):
        try:
            win32serviceutil.StopService(SERVICE_NAME)
        except Exception as exc:
            log.warning("Arrêt du service : %s", exc)
    end = time.time() + timeout_s
    while time.time() < end:
        if win32serviceutil.QueryServiceStatus(SERVICE_NAME)[1] == win32service.SERVICE_STOPPED:
            return
        time.sleep(0.5)


def _copy_with_retry(src: Path, dst: Path, attempts: int = 10) -> None:
    for i in range(attempts):
        try:
            if src.is_dir():
                shutil.copytree(src, dst, dirs_exist_ok=True)
            else:
                shutil.copy2(src, dst)
            return
        except PermissionError:
            if i == attempts - 1:
                raise
            time.sleep(1)


def _create_shortcut(target: Path) -> None:
    lnk = start_menu_shortcut()
    ps = (f"$s=(New-Object -ComObject WScript.Shell).CreateShortcut('{lnk}');"
          f"$s.TargetPath='{target}';$s.WorkingDirectory='{target.parent}';"
          f"$s.Description='WorklistPin';$s.Save()")
    subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
                   creationflags=0x08000000, timeout=30, check=False)  # CREATE_NO_WINDOW


def install_service() -> tuple[bool, str]:
    if sys.platform != "win32":
        return False, "Disponible uniquement sous Windows."
    if not is_frozen():
        return False, "L'installation en service nécessite WorklistPin.exe compilé (build.bat)."
    if not is_admin():
        return False, "Droits administrateur requis."
    import win32service

    try:
        src_exe = Path(sys.executable).resolve()
        dest = install_dir()
        dest_exe = dest / src_exe.name
        exists = service_status() != "absent"
        if exists:
            _stop_service_and_wait()
        dest.mkdir(parents=True, exist_ok=True)
        same_file = dest_exe.exists() and dest_exe.resolve() == src_exe
        if not same_file:
            _copy_with_retry(src_exe, dest_exe)
            internal = src_exe.parent / "_internal"  # build --onedir
            if internal.is_dir():
                _copy_with_retry(internal, dest / "_internal")
            (dest / INSTALL_MARKER).write_text("1", encoding="ascii")
        bin_path = f'"{dest_exe}" --service'

        scm = win32service.OpenSCManager(None, None, win32service.SC_MANAGER_ALL_ACCESS)
        try:
            if exists:
                hs = win32service.OpenService(scm, SERVICE_NAME, win32service.SERVICE_ALL_ACCESS)
                win32service.ChangeServiceConfig(
                    hs, win32service.SERVICE_WIN32_OWN_PROCESS, win32service.SERVICE_AUTO_START,
                    win32service.SERVICE_ERROR_NORMAL, bin_path, None, 0, None, None, None,
                    SERVICE_DISPLAY)
            else:
                hs = win32service.CreateService(
                    scm, SERVICE_NAME, SERVICE_DISPLAY, win32service.SERVICE_ALL_ACCESS,
                    win32service.SERVICE_WIN32_OWN_PROCESS, win32service.SERVICE_AUTO_START,
                    win32service.SERVICE_ERROR_NORMAL, bin_path, None, 0, None, None, None)
            try:
                win32service.ChangeServiceConfig2(hs, win32service.SERVICE_CONFIG_DESCRIPTION,
                                                  SERVICE_DESCRIPTION)
                win32service.ChangeServiceConfig2(hs, win32service.SERVICE_CONFIG_FAILURE_ACTIONS, {
                    "ResetPeriod": 86400, "RebootMsg": None, "Command": None,
                    "Actions": [(win32service.SC_ACTION_RESTART, 5000),
                                (win32service.SC_ACTION_RESTART, 10000),
                                (win32service.SC_ACTION_RESTART, 60000)],
                })
            except Exception as exc:  # non bloquant
                log.warning("Configuration secondaire du service : %s", exc)
            win32service.StartService(hs, None)
            win32service.CloseServiceHandle(hs)
        finally:
            win32service.CloseServiceHandle(scm)
        try:
            _create_shortcut(dest_exe)
        except Exception as exc:
            log.warning("Raccourci menu Démarrer : %s", exc)
        log.info("Service installé : %s", bin_path)
        return True, f"Service « {SERVICE_NAME} » installé et démarré ({dest_exe})."
    except Exception as exc:
        log.exception("Installation du service")
        return False, f"Échec de l'installation du service : {exc}"


def uninstall_service() -> tuple[bool, str]:
    if sys.platform != "win32":
        return False, "Disponible uniquement sous Windows."
    if not is_admin():
        return False, "Droits administrateur requis."
    import win32api
    import win32con
    import win32serviceutil

    try:
        if service_status() == "absent":
            return True, "Le service n'était pas installé."
        _stop_service_and_wait()
        win32serviceutil.RemoveService(SERVICE_NAME)
        try:
            start_menu_shortcut().unlink(missing_ok=True)
        except OSError:
            pass
        dest = install_dir()
        pending = False
        if (dest / INSTALL_MARKER).exists():
            for p in sorted(dest.rglob("*"), key=lambda x: len(x.parts), reverse=True):
                try:
                    p.rmdir() if p.is_dir() else p.unlink()
                except OSError:  # fichier en cours d'utilisation → suppression au redémarrage
                    win32api.MoveFileEx(str(p), None, win32con.MOVEFILE_DELAY_UNTIL_REBOOT)
                    pending = True
            try:
                dest.rmdir()
            except OSError:
                win32api.MoveFileEx(str(dest), None, win32con.MOVEFILE_DELAY_UNTIL_REBOOT)
        log.info("Service désinstallé")
        return True, ("Service désinstallé." +
                      (" Certains fichiers seront supprimés au prochain redémarrage." if pending else ""))
    except Exception as exc:
        log.exception("Désinstallation du service")
        return False, f"Échec de la désinstallation : {exc}"


def run_cli(action: str, argv: list[str]) -> int:
    """--install-service / --uninstall-service depuis la ligne de commande."""
    setup_service_logging()
    ok, msg = install_service() if action == "install" else uninstall_service()
    if "--result-file" in argv:
        try:
            path = argv[argv.index("--result-file") + 1]
            Path(path).write_text(json.dumps({"ok": ok, "msg": msg}, ensure_ascii=False), encoding="utf-8")
        except (IndexError, OSError):
            pass
    if "--quiet" not in argv:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, msg, "WorklistPin", 0x40 if ok else 0x10)
    return 0 if ok else 1


# ===========================================================================
# Le service lui-même
# ===========================================================================
def _make_service_class():
    import pywintypes
    import win32con
    import win32event
    import win32job
    import win32process
    import win32profile
    import win32service
    import win32serviceutil
    import win32ts

    WTS_SESSION_LOGON = 5

    class AgentProcess:
        def __init__(self, session: int, h_process, h_job, pid: int):
            self.session, self.h_process, self.h_job, self.pid = session, h_process, h_job, pid

        def terminate(self) -> None:
            try:
                win32job.TerminateJobObject(self.h_job, 0)
            except pywintypes.error:
                pass

    def user_sessions() -> list[tuple[int, object]]:
        """Sessions actives avec un utilisateur connecté → [(id, jeton)]."""
        ids: list[int] = []
        console = win32ts.WTSGetActiveConsoleSessionId()
        if console != 0xFFFFFFFF:
            ids.append(console)
        try:
            for s in win32ts.WTSEnumerateSessions(win32ts.WTS_CURRENT_SERVER_HANDLE):
                if s["State"] == win32ts.WTSActive and s["SessionId"] not in ids:
                    ids.append(s["SessionId"])
        except pywintypes.error:
            pass
        out = []
        for sid in ids:
            if sid == 0:
                continue
            try:
                out.append((sid, win32ts.WTSQueryUserToken(sid)))
            except pywintypes.error:
                continue  # pas d'utilisateur connecté dans cette session
        return out

    def launch_agent(session: int, token) -> AgentProcess:
        exe = Path(sys.executable)
        cmd = subprocess.list2cmdline([str(exe), "--agent"])
        env = win32profile.CreateEnvironmentBlock(token, False)
        si = win32process.STARTUPINFO()
        si.lpDesktop = "winsta0\\default"
        flags = (win32con.CREATE_UNICODE_ENVIRONMENT | win32con.NORMAL_PRIORITY_CLASS
                 | win32process.CREATE_SUSPENDED)
        h_process, h_thread, pid, _tid = win32process.CreateProcessAsUser(
            token, None, cmd, None, None, False, flags, env, str(exe.parent), si)
        # Job Object : arrêter le service ferme l'interface (et le processus
        # enfant créé par l'exe PyInstaller --onefile).
        job = win32job.CreateJobObject(None, "")
        info = win32job.QueryInformationJobObject(job, win32job.JobObjectExtendedLimitInformation)
        info["BasicLimitInformation"]["LimitFlags"] |= win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        win32job.SetInformationJobObject(job, win32job.JobObjectExtendedLimitInformation, info)
        win32job.AssignProcessToJobObject(job, h_process)
        win32process.ResumeThread(h_thread)
        h_thread.Close()
        return AgentProcess(session, h_process, job, pid)

    class WorklistPinService(win32serviceutil.ServiceFramework):
        _svc_name_ = SERVICE_NAME
        _svc_display_name_ = SERVICE_DISPLAY
        _svc_description_ = SERVICE_DESCRIPTION

        def __init__(self, args):
            super().__init__(args)
            self.stop_event = win32event.CreateEvent(None, True, False, None)
            self.wake_event = win32event.CreateEvent(None, False, False, None)
            self.quit_sessions: set[int] = set()

        def GetAcceptedControls(self):
            return super().GetAcceptedControls() | win32service.SERVICE_ACCEPT_SESSIONCHANGE

        def SvcOtherEx(self, control, event_type, data):
            if control == win32service.SERVICE_CONTROL_SESSIONCHANGE:
                if event_type == WTS_SESSION_LOGON:
                    sid = data[0] if isinstance(data, (tuple, list)) else data
                    self.quit_sessions.discard(sid)
                win32event.SetEvent(self.wake_event)

        def SvcStop(self):
            self.ReportServiceStatus(win32service.SERVICE_STOP_PENDING)
            win32event.SetEvent(self.stop_event)

        def SvcDoRun(self):
            log.info("Service démarré (%s)", sys.executable)
            agents: dict[int, AgentProcess] = {}
            crashes: deque[float] = deque()
            next_launch: dict[int, float] = {}
            try:
                while True:
                    handles = [self.stop_event, self.wake_event] + [a.h_process for a in agents.values()]
                    rc = win32event.WaitForMultipleObjects(handles, False, 5000)
                    if rc == win32event.WAIT_OBJECT_0:
                        break
                    now = time.time()
                    for sid, agent in list(agents.items()):
                        if win32event.WaitForSingleObject(agent.h_process, 0) != win32event.WAIT_OBJECT_0:
                            continue
                        code = win32process.GetExitCodeProcess(agent.h_process)
                        del agents[sid]
                        if code == EXIT_USER_QUIT:
                            log.info("Interface quittée par l'utilisateur (session %s)", sid)
                            self.quit_sessions.add(sid)
                        elif code == EXIT_ALREADY_RUNNING:
                            next_launch[sid] = now + 5
                        else:
                            crashes.append(now)
                            while crashes and now - crashes[0] > 120:
                                crashes.popleft()
                            delay = 300 if len(crashes) >= 5 else 3
                            log.warning("Interface arrêtée (code %s, session %s) — relance dans %ss",
                                        code, sid, delay)
                            next_launch[sid] = now + delay
                    for sid, token in user_sessions():
                        if sid in agents or sid in self.quit_sessions or now < next_launch.get(sid, 0):
                            continue
                        try:
                            agents[sid] = launch_agent(sid, token)
                            log.info("Interface lancée dans la session %s (pid %s)", sid, agents[sid].pid)
                        except pywintypes.error as exc:
                            log.error("Lancement impossible dans la session %s : %s", sid, exc)
                            next_launch[sid] = now + 30
            except Exception:
                log.exception("Erreur du superviseur")
                raise
            finally:
                for agent in agents.values():
                    agent.terminate()
                log.info("Service arrêté")

    return WorklistPinService


def run_service_dispatcher() -> int:
    """Point d'entrée quand le gestionnaire de services lance `WorklistPin.exe --service`."""
    setup_service_logging()
    import servicemanager

    try:
        cls = _make_service_class()
        servicemanager.Initialize()
        servicemanager.PrepareToHostSingle(cls)
        servicemanager.StartServiceCtrlDispatcher()
        return 0
    except Exception:
        log.exception("Démarrage du service impossible")
        return 1
