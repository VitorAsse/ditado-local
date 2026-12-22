import ctypes
import gc
import json
import math
import os
import queue
import sys
import threading
import time
import tkinter as tk
import uuid
from pathlib import Path

import customtkinter as ctk
import numpy as np
import pyperclip
import pystray
import sounddevice as sd
import soxr
from PIL import Image, ImageDraw
from pynput import keyboard as pynput_keyboard


APP_ROOT = Path(os.environ["LOCALAPPDATA"]) / "faster-whisper"
GPU_LIBS = APP_ROOT / "gpu-libs"
WAKE_MODEL_DIR = APP_ROOT / "models" / "wakeword"
ASSETS_ROOT = Path(__file__).resolve().parent / "assets"
APP_ICON_PNG = ASSETS_ROOT / "ditado-local-icon.png"
APP_ICON_ICO = ASSETS_ROOT / "ditado-local.ico"
DLL_DIRECTORY_HANDLE = None
CUDA_RUNTIME_DLLS = (
    "cublas64_12.dll",
    "cublasLt64_12.dll",
    "cudnn_ops_infer64_8.dll",
    "cudnn_cnn_infer64_8.dll",
)
CUDA_PROBE_HANDLES = []

if GPU_LIBS.exists():
    os.environ["PATH"] = f"{GPU_LIBS}{os.pathsep}{os.environ.get('PATH', '')}"
    if hasattr(os, "add_dll_directory"):
        DLL_DIRECTORY_HANDLE = os.add_dll_directory(str(GPU_LIBS))


def is_cuda_runtime_available():
    if CUDA_PROBE_HANDLES:
        return True
    loaded_handles = []
    try:
        for library_name in CUDA_RUNTIME_DLLS:
            loaded_handles.append(ctypes.WinDLL(library_name))
    except OSError:
        return False
    CUDA_PROBE_HANDLES.extend(loaded_handles)
    return True


from faster_whisper import WhisperModel

from ditado_ai import (
    OllamaClient,
    OLLAMA_MODEL,
    OllamaModelMissingError,
    OllamaUnavailableError,
    apply_custom_corrections,
    correction_prompt,
    transcription_vocabulary,
    normalize_agent_conversation,
    select_voice_skills,
)
from ditado_audio import (
    PlaybackMuteController,
    audio_endpoint_names,
    capture_endpoint_signature,
    set_default_endpoint,
)
from ditado_chat import AgentChatWindow
from ditado_fynd import (
    FyndClient,
    FyndError,
    MemoryTokenStore,
    WindowsCredentialStore,
    FYND_CONNECT_NOTICE,
    CLASSIFIER_SYSTEM,
    LOCAL_TASK_NOTICE,
    asks_task_details,
    attach_selection,
    claims_task_action,
    is_fynd_follow_up,
    is_writing_request,
    needs_intent_check,
    is_task_request,
    mentions_fynd,
    route_agent_request,
    awaiting_confirmation,
    fynd_conversation,
    guard_local_task_reply,
    is_fynd_conversation,
    latest_fynd_url,
    local_task_notice_conversation,
    looks_like_task_request,
    open_in_fynd,
    short_summary,
    strip_fynd_trigger,
)
from ditado_desktop import DesktopTextAccess

NO_SELECTION_MESSAGE = "Não consegui ler uma seleção nesse aplicativo. Selecione o texto e tente novamente."
from ditado_notification import ResultNotification
from ditado_quick_correction import (
    CorrectionGesture, QuickCorrectionDialog, CORRECTION_GESTURES, DEFAULT_CORRECTION_GESTURE,
)
from ditado_hotkey import AgentChatHotkey, DEFAULT_CHAT_SHORTCUT, CHAT_SHORTCUT_CHOICES, parse_chat_shortcut
from ditado_ollama import (
    OllamaSetupError,
    find_ollama_executable,
    is_local_ollama_url,
    ollama_api_is_ready,
    prepare_ollama,
)
from ditado_cloud import (
    CloudAuthenticationError,
    CloudError,
    CloudStateStore,
    CloudSyncManager,
    RecoveryKeyRequired,
)
from ditado_storage import AppConfig, HistoryStore, atomic_write_text
from ditado_wakeword import (
    PHRASE_SIMILARITY,
    WAKE_SENSITIVITIES,
    WAKE_WORD_CUSTOM,
    WAKE_WORD_CUSTOM_LABEL,
    WAKE_WORD_OFF,
    WAKE_WORD_OFF_LABEL,
    WAKE_WORDS,
    PhraseSpotter,
    RetryClock,
    SpeechEndpoint,
    WakeListeners,
    WakeWordDetector,
    WakeWordEngine,
    builtin_wake_words,
    custom_wake_phrases,
    ensure_models,
    is_session_locked,
    normalize_phrase,
    resolve_wake_assignment,
    resolve_wake_sensitivity,
    validate_wake_phrase,
    wake_word_actions,
)
from ditado_harness import normalize_identity, normalize_prose_punctuation
from ditado_theme import (
    APP_COLORS,
    app_font,
    get_app_font_family,
    initialize_app_font,
)


SAMPLE_RATE = 16_000
CLOUD_AUTO_SYNC_MS = 30_000
CLOUD_AUTO_SYNC_MAX_MS = 600_000
SKILL_OUTPUT_MODES = {"Automático": "auto", "Mensagem": "chat_message", "Texto": "plain_prose",
                      "Uma linha": "single_line", "Lista": "list", "Código": "code",
                      "JSON": "json", "Preservar estrutura": "preserve_structure"}
OVERLAY_WIDTH = 440
OVERLAY_HEIGHT = 104
INSTANCE_NAMESPACE = "".join(
    character
    if character.isalnum() or character in {"_", "-"}
    else "_"
    for character in os.environ.get(
        "DITADO_INSTANCE_NAMESPACE",
        "DitadoLocalFasterWhisper",
    )[:80]
)
MUTEX_NAME = f"Local\\{INSTANCE_NAMESPACE}Mutex"
SHOW_EVENT_NAME = f"Local\\{INSTANCE_NAMESPACE}ShowWindow"
WAIT_OBJECT_0 = 0
EVENT_ALL_ACCESS = 0x1F0003


TRANSCRIPTION_PROFILES = {
    "balanced": {
        "model": "dropbox-dash/faster-whisper-large-v3-turbo",
        "beam_size": 3,
        "display_name": "Equilibrado",
        "backend_name": "Whisper Large v3 Turbo",
        "description": "Large v3 Turbo com busca equilibrada e revisão local opcional",
    },
    "max_precision": {
        "model": "large-v3",
        "beam_size": 5,
        "display_name": "Precisão máxima",
        "backend_name": "Whisper Large v3",
        "description": "Large v3 com busca completa para áudios mais difíceis",
    },
}

TRANSCRIPTION_PROFILE_IDS_BY_LABEL = {
    profile["display_name"]: profile_id
    for profile_id, profile in TRANSCRIPTION_PROFILES.items()
}

TRANSCRIPTION_LANGUAGES = {
    "auto": {"display_name": "Detectar automaticamente", "code": None},
    "pt": {"display_name": "Português", "code": "pt"},
    "en": {"display_name": "Inglês", "code": "en"},
    "es": {"display_name": "Espanhol", "code": "es"},
    "fr": {"display_name": "Francês", "code": "fr"},
    "de": {"display_name": "Alemão", "code": "de"},
    "it": {"display_name": "Italiano", "code": "it"},
    "ar": {"display_name": "Árabe", "code": "ar"},
}
TRANSCRIPTION_LANGUAGE_IDS_BY_LABEL = {
    language["display_name"]: language_id
    for language_id, language in TRANSCRIPTION_LANGUAGES.items()
}


def resolve_transcription_profile(profile_name):
    return TRANSCRIPTION_PROFILES.get(
        profile_name,
        TRANSCRIPTION_PROFILES["balanced"],
    )


WINDOWS_DEVICE_UNCHANGED = "Não alterar (manter o padrão do Windows)"


def resolve_transcription_language(language_name):
    return TRANSCRIPTION_LANGUAGES.get(
        language_name,
        TRANSCRIPTION_LANGUAGES["auto"],
    )["code"]


def can_continue_agent_conversation(entry):
    return (
        isinstance(entry, dict)
        and entry.get("source") == "agent"
        and normalize_agent_conversation(entry.get("conversation")) is not None
    )


def ensure_single_instance():
    show_event = ctypes.windll.kernel32.CreateEventW(
        None,
        True,
        False,
        SHOW_EVENT_NAME,
    )
    mutex = ctypes.windll.kernel32.CreateMutexW(None, False, MUTEX_NAME)
    if ctypes.windll.kernel32.GetLastError() == 183:
        if "--background" not in sys.argv:
            ctypes.windll.kernel32.SetEvent(show_event)
        ctypes.windll.kernel32.CloseHandle(mutex)
        ctypes.windll.kernel32.CloseHandle(show_event)
        sys.exit(0)
    return mutex, show_event


class FloatingOverlay:
    def __init__(self, root):
        self.root = root
        self.window = tk.Toplevel(root)
        self.window.withdraw()
        self.window.overrideredirect(True)
        self.window.attributes("-topmost", True)
        self.window.configure(bg="#010101")
        try:
            self.window.wm_attributes("-transparentcolor", "#010101")
        except tk.TclError:
            pass

        self.canvas = tk.Canvas(
            self.window,
            width=OVERLAY_WIDTH,
            height=OVERLAY_HEIGHT,
            bg="#010101",
            highlightthickness=0,
        )
        self.canvas.pack()
        self._rounded_rectangle(
            2,
            2,
            OVERLAY_WIDTH - 2,
            OVERLAY_HEIGHT - 2,
            24,
            fill=APP_COLORS["surface_deep"],
            outline=APP_COLORS["border"],
            width=1,
        )
        self.canvas.create_oval(
            18,
            19,
            72,
            73,
            fill=APP_COLORS["surface_muted"],
            outline="",
        )

        self.bar_ids = []
        for index in range(7):
            x = 29 + index * 5
            self.bar_ids.append(
                self.canvas.create_rectangle(
                    x,
                    41,
                    x + 3,
                    51,
                    fill=APP_COLORS["primary"],
                    outline="",
                )
            )

        self.title_id = self.canvas.create_text(
            92,
            33,
            anchor="w",
            text="Ouvindo...",
            fill=APP_COLORS["text_strong"],
            font=(get_app_font_family(), 12, "bold"),
        )
        self.subtitle_id = self.canvas.create_text(
            92,
            58,
            anchor="w",
            text="Solte para transcrever",
            fill=APP_COLORS["text_muted"],
            font=(get_app_font_family(), 9),
        )
        self.dot_id = self.canvas.create_oval(
            402,
            47,
            413,
            58,
            fill=APP_COLORS["primary"],
            outline="",
        )
        self.action_background_id = self._rounded_rectangle(
            274,
            31,
            418,
            75,
            14,
            fill=APP_COLORS["accent"],
            outline=APP_COLORS["accent_hover"],
            width=1,
            state="hidden",
            tags=("overlay_action",),
        )
        self.action_text_id = self.canvas.create_text(
            346,
            53,
            text="Continuar no chat",
            fill=APP_COLORS["text_strong"],
            font=(get_app_font_family(), 9, "bold"),
            state="hidden",
            tags=("overlay_action",),
        )
        self.canvas.tag_bind(
            "overlay_action",
            "<Button-1>",
            self._run_action,
        )
        self.canvas.tag_bind(
            "overlay_action",
            "<Enter>",
            lambda _event: self.canvas.configure(cursor="hand2"),
        )
        self.canvas.tag_bind(
            "overlay_action",
            "<Leave>",
            lambda _event: self.canvas.configure(cursor=""),
        )
        self.on_action = None
        self.state = "hidden"
        self.level = 0.0
        self.phase = 0.0
        self.visible = False
        self._position()
        self.window.update_idletasks()
        self._prevent_activation()
        self._animate()

    def _rounded_rectangle(self, x1, y1, x2, y2, radius, **kwargs):
        points = [
            x1 + radius, y1,
            x2 - radius, y1,
            x2, y1,
            x2, y1 + radius,
            x2, y2 - radius,
            x2, y2,
            x2 - radius, y2,
            x1 + radius, y2,
            x1, y2,
            x1, y2 - radius,
            x1, y1 + radius,
            x1, y1,
        ]
        return self.canvas.create_polygon(points, smooth=True, splinesteps=18, **kwargs)

    def _position(self):
        screen_width = self.window.winfo_screenwidth()
        screen_height = self.window.winfo_screenheight()
        x = (screen_width - OVERLAY_WIDTH) // 2
        y = screen_height - OVERLAY_HEIGHT - 82
        self.window.geometry(f"{OVERLAY_WIDTH}x{OVERLAY_HEIGHT}+{x}+{y}")

    def _prevent_activation(self):
        try:
            hwnd = ctypes.windll.user32.GetParent(self.window.winfo_id())
            current_style = ctypes.windll.user32.GetWindowLongW(hwnd, -20)
            ctypes.windll.user32.SetWindowLongW(
                hwnd,
                -20,
                current_style | 0x08000000 | 0x00000080,
            )
        except Exception:
            pass

    def show(
        self,
        state,
        title,
        subtitle,
        color,
        action_label=None,
        on_action=None,
    ):
        self.state = state
        self.canvas.itemconfigure(self.title_id, text=title)
        self.canvas.itemconfigure(self.subtitle_id, text=subtitle)
        self.canvas.itemconfigure(self.dot_id, fill=color)
        for bar in self.bar_ids:
            self.canvas.itemconfigure(bar, fill=color)
        self.on_action = on_action if callable(on_action) else None
        has_action = bool(action_label and self.on_action)
        self.canvas.itemconfigure(
            self.action_background_id,
            state="normal" if has_action else "hidden",
        )
        self.canvas.itemconfigure(
            self.action_text_id,
            text=action_label or "",
            state="normal" if has_action else "hidden",
        )
        self.canvas.itemconfigure(
            self.dot_id,
            state="hidden" if has_action else "normal",
        )
        self.canvas.itemconfigure(
            self.title_id,
            width=170 if has_action else 300,
        )
        self.canvas.itemconfigure(
            self.subtitle_id,
            width=170 if has_action else 300,
        )
        if not self.visible:
            self.visible = True
            self._position()
            self.window.deiconify()
            self.window.lift()

    def _run_action(self, _event=None):
        action = self.on_action
        if not action:
            return
        self.hide()
        self.root.after(0, action)

    def hide(self):
        self.visible = False
        self.state = "hidden"
        self.level = 0.0
        self.on_action = None
        self.canvas.itemconfigure(self.action_background_id, state="hidden")
        self.canvas.itemconfigure(self.action_text_id, state="hidden")
        self.canvas.itemconfigure(self.dot_id, state="normal")
        self.canvas.configure(cursor="")
        self.window.withdraw()

    def set_level(self, level):
        self.level = max(0.0, min(1.0, level))

    def _animate(self):
        self.phase += 0.32
        if self.visible:
            for index, bar in enumerate(self.bar_ids):
                if self.state in {"recording", "agent_recording"}:
                    movement = 0.35 + 0.65 * abs(math.sin(self.phase + index * 0.72))
                    height = 8 + int(self.level * 34 * movement)
                elif self.state in {"processing", "agent_processing"}:
                    height = 8 + int(16 * abs(math.sin(self.phase + index * 0.55)))
                else:
                    height = 8 + int(5 * abs(math.sin(self.phase + index * 0.45)))
                x1, _, x2, _ = self.canvas.coords(bar)
                center_y = 46
                self.canvas.coords(bar, x1, center_y - height / 2, x2, center_y + height / 2)
        self.root.after(45, self._animate)


class DitadoLocalApp:
    CTRL_KEYS = {pynput_keyboard.Key.ctrl, pynput_keyboard.Key.ctrl_l, pynput_keyboard.Key.ctrl_r}
    LEFT_AGENT_KEYS = {pynput_keyboard.Key.ctrl_l, pynput_keyboard.Key.alt_l}
    LEFT_AGENT_VIRTUAL_KEYS = (0xA2, 0xA4)

    def __init__(self):
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("dark-blue")
        initialize_app_font()

        self.start_hidden = "--background" in sys.argv
        self.cloud_state = CloudStateStore()
        config_path, history_path = self.cloud_state.active_profile_paths()
        self.config = AppConfig(path=config_path)
        self.history = HistoryStore(
            limit=int(self.config.get("history_limit", 150)),
            path=history_path,
        )
        self.cloud = CloudSyncManager(
            self.cloud_state,
            self.config,
            self.history,
        )
        self.ollama = OllamaClient(
            model=os.environ.get("DITADO_OLLAMA_MODEL") or self.config.get("agent_model", OLLAMA_MODEL),
            keep_alive=self.config.get("agent_keep_alive", "5m"),
        )
        try:
            fynd_store = WindowsCredentialStore()
        except Exception:
            fynd_store = MemoryTokenStore()
        self.fynd = FyndClient(fynd_store)
        self.fynd_connect_cancel = None
        self.playback_mute = PlaybackMuteController()

        self.root = ctk.CTk()
        self.root.title("Ditado local")
        self.root.geometry("790x770")
        self.root.minsize(740, 690)
        self.root.configure(fg_color=APP_COLORS["background"])
        self.window_icon = None
        self._set_window_icon()

        self.events = queue.SimpleQueue()
        self.model_lock = threading.Lock()
        self.model = None
        self.runtime_status_path = APP_ROOT / f"runtime-{INSTANCE_NAMESPACE}.json"
        self.runtime_status_lock = threading.Lock()
        self.runtime_status = {"pid": os.getpid(), "ready": False}
        self.model_profile_id = None
        initial_profile_id = self.config.get("transcription_profile", "balanced")
        initial_profile = resolve_transcription_profile(initial_profile_id)
        initial_language_id = self.config.get("transcription_language", "auto")
        initial_language = TRANSCRIPTION_LANGUAGES.get(
            initial_language_id,
            TRANSCRIPTION_LANGUAGES["auto"],
        )
        self.model_backend = (
            f"Preparando {initial_profile['backend_name']}..."
        )
        self.agent_backend = "Preparando agente local..."
        self.recording = False
        self.processing = False
        self.recording_mode = "dictation"
        self.closing = False
        self.stream = None
        self.audio_chunks = []
        self.input_sample_rate = SAMPLE_RATE
        self.current_level = 0.0
        self.target_window = None
        self.agent_selected_text = ""
        self.selection_ready = threading.Event()
        self.agent_selection_cancelled = threading.Event()
        self.keys_down = set()
        self.dictation_chord_active = False
        self.agent_chord_active = False
        self.hotkey_session_counter = 0
        self.dictation_hotkey_session = None
        self.agent_hotkey_session = None
        self.hotkey_lock = threading.RLock()
        self.cancelled_agent_hotkey_sessions = set()
        self.active_hotkey_session = None
        self.latest_dictation_hotkey_session = 0
        self.agent_chat_window = None
        self.chat_hotkey = None
        self.agent_chat_entry_id = None
        self.agent_chat_profile_path = None
        self.voice_chat_target = None
        self.ignore_clipboard_until = 0.0
        self.history_dirty = True
        self.last_clipboard_text = self._read_clipboard_text()
        self.keyboard_controller = pynput_keyboard.Controller()

        self.auto_paste = tk.BooleanVar(value=bool(self.config.get("auto_paste", True)))
        self.grammar_correction = tk.BooleanVar(value=bool(self.config.get("grammar_correction", True)))
        self.capture_clipboard_history = tk.BooleanVar(
            value=bool(self.config.get("capture_clipboard_history", False))
        )
        self.mute_playback_while_recording = tk.BooleanVar(
            value=bool(self.config.get("mute_playback_while_recording", True))
        )
        self.transcription_profile = tk.StringVar(
            value=initial_profile["display_name"]
        )
        self.transcription_language = tk.StringVar(
            value=initial_language["display_name"]
        )
        self.profile_description_text = tk.StringVar(
            value=initial_profile["description"]
        )
        self.status = tk.StringVar(value="Preparando transcrição e agente local...")
        self.backend_text = tk.StringVar(value=self.model_backend)
        self.agent_status_text = tk.StringVar(value=self.agent_backend)
        self.fynd_status_text = tk.StringVar(value="")
        self.rules_status_text = tk.StringVar(value=self._rules_status())
        self.skills_status_text = tk.StringVar(value=self._skills_status())
        self.cloud_status_text = tk.StringVar(value="Nuvem ainda não configurada.")
        self.cloud_account_text = tk.StringVar(value="Nenhuma conta conectada")
        self.cloud_last_sync_text = tk.StringVar(value="Nunca sincronizado")
        self.cloud_account_ids_by_label = {}
        self.cloud_devices = []
        self.cloud_task_in_progress = False
        self.editing_rule_id = None
        self.editing_skill_id = None
        self.ollama_setup_action = None
        self.ollama_setup_message = ""
        self.ollama_setup_in_progress = False
        self.wake_enabled = tk.BooleanVar(value=bool(self.config.get("wake_word_enabled", False)))
        self.wake_words = {
            action: tk.StringVar(value=self._wake_word_label(
                self._wake_assignment()[action]
                or self.config.get(f"wake_word_{action}", WAKE_WORD_OFF)
            ))
            for action in ("dictation", "agent")
        }
        self.wake_phrase_entries = {}
        self.wake_agent_selection = None
        self.wake_sensitivity = tk.StringVar(
            value=WAKE_SENSITIVITIES[
                resolve_wake_sensitivity(self.config.get("wake_word_sensitivity"))
            ]["display_name"]
        )
        self.wake_status_text = tk.StringVar(value="Desligada. O microfone só abre enquanto você grava.")
        self.wake_engine = None
        self.wake_engine_words = None
        self.wake_loading = False
        self.wake_stream = None
        self.wake_stream_rate = SAMPLE_RATE
        self.wake_retry = RetryClock()
        self.wake_endpoint = None
        self.wake_locked = False
        self.wake_lock_checked_at = 0.0

        self.input_devices = self._get_input_devices()
        self._build_interface()
        self.overlay = FloatingOverlay(self.root)
        self.result_notification = ResultNotification(self.root)
        self.desktop = DesktopTextAccess()
        self.quick_correction_request = None
        self.quick_correction_dialog = None
        self.quick_correction_active = False
        self.quick_replacement = None
        self.correction_gesture = CorrectionGesture(
            lambda: self.config.get("quick_correction_gesture", DEFAULT_CORRECTION_GESTURE),
            self._on_quick_correction_gesture)
        self.correction_gesture.start()
        self.paste_target = None
        self.capture_error = ""
        threading.Thread(target=self.desktop.prepare, daemon=True).start()
        if self.start_hidden:
            self.root.withdraw()

        self.listener = pynput_keyboard.Listener(
            on_press=self._on_key_press,
            on_release=self._on_key_release,
        )
        self.listener.start()
        self._refresh_agent_shortcut()
        self.tray_icon = self._create_tray_icon()
        threading.Thread(target=self.tray_icon.run, daemon=True).start()

        self.root.protocol("WM_DELETE_WINDOW", self._hide_main_window)
        self.root.after(50, self._process_events)
        self.root.after(450, self._poll_clipboard)
        self.root.after(700, self._refresh_lazy_views)
        self.root.after(250, self._start_ollama_probe)
        self.root.after(300, self._start_model_preload)
        self.root.after(1200, self._cloud_auto_sync)
        if self.wake_enabled.get():
            self.root.after(1500, self._load_wake_engine)

    def _set_window_icon(self):
        try:
            if APP_ICON_ICO.exists():
                self.root.iconbitmap(str(APP_ICON_ICO))
            if APP_ICON_PNG.exists():
                self.window_icon = tk.PhotoImage(file=str(APP_ICON_PNG))
                self.root.iconphoto(True, self.window_icon)
        except (OSError, tk.TclError):
            self.window_icon = None

    @staticmethod
    def _load_app_icon():
        try:
            with Image.open(APP_ICON_PNG) as icon:
                return icon.convert("RGBA").resize(
                    (256, 256),
                    Image.Resampling.LANCZOS,
                )
        except (FileNotFoundError, OSError):
            icon_image = Image.new("RGBA", (64, 64), "#111116")
            draw = ImageDraw.Draw(icon_image)
            draw.rounded_rectangle((6, 6, 58, 58), radius=18, fill="#7C5CFC")
            draw.rounded_rectangle((27, 16, 37, 39), radius=5, fill="#FFFFFF")
            draw.arc((19, 24, 45, 48), 0, 180, fill="#FFFFFF", width=4)
            draw.line((32, 47, 32, 54), fill="#FFFFFF", width=4)
            return icon_image

    def _start_ollama_probe(self):
        if self.closing or not is_local_ollama_url(self.ollama.url):
            return

        def probe():
            if ollama_api_is_ready(self.ollama.url):
                return
            if find_ollama_executable() is None:
                message = (
                    "Modo Agente indisponível: o Ollama não está instalado. "
                    "Clique em Instalar Ollama para configurar tudo automaticamente."
                )
                action = "install"
            else:
                message = (
                    "Modo Agente indisponível: o Ollama está instalado, mas não está "
                    "em execução. Clique em Iniciar Ollama."
                )
                action = "start"
            self.events.put(
                ("agent_setup_required", (message, action, False))
            )

        threading.Thread(target=probe, daemon=True).start()

    def _ollama_setup_payload(self, error, show_overlay):
        action = None
        message = str(error)
        if is_local_ollama_url(self.ollama.url):
            if isinstance(error, OllamaModelMissingError):
                action = "model"
            elif isinstance(error, OllamaUnavailableError):
                if find_ollama_executable() is None:
                    action = "install"
                    message = (
                        "Modo Agente indisponível: o Ollama não está instalado. "
                        "Clique em Instalar Ollama para instalar o aplicativo e o modelo."
                    )
                else:
                    action = "start"
                    message = (
                        "Modo Agente indisponível: o Ollama está instalado, mas não está "
                        "em execução. Clique em Iniciar Ollama."
                    )
        return message, action, show_overlay

    def _set_agent_setup_action(self, action):
        self.ollama_setup_action = action
        labels = {
            "install": "Instalar Ollama",
            "start": "Iniciar Ollama",
            "model": "Baixar modelo",
        }
        label = labels.get(action)
        if not label:
            self.agent_setup_button.pack_forget()
            return
        self.agent_setup_button.configure(
            text=label,
            state="disabled" if self.ollama_setup_in_progress else "normal",
        )
        if not self.agent_setup_button.winfo_manager():
            self.agent_setup_button.pack(
                anchor="w",
                padx=16,
                pady=(0, 13),
            )

    def _handle_agent_setup_required(self, payload):
        message, action, show_overlay = payload
        self.ollama_setup_message = message
        self.agent_backend = message
        self.agent_status_text.set(message)
        self._set_agent_setup_action(action)
        if not show_overlay:
            return

        self.recording = False
        self.processing = False
        self.status.set(message)
        self.status_dot.configure(text_color="#FB7185")
        self.ready_badge.configure(text="CONFIGURAR", fg_color="#47202A")
        overlay_copy = {
            "install": (
                "Ollama não instalado",
                "Instale para ativar o modo Agente",
                "Instalar",
            ),
            "start": (
                "Ollama está fechado",
                "Inicie o serviço local do Agente",
                "Iniciar",
            ),
            "model": (
                "Modelo não instalado",
                "Baixe o modelo local do Agente",
                "Baixar",
            ),
        }
        title, subtitle, action_label = overlay_copy.get(
            action,
            ("Agente indisponível", message[:48], None),
        )
        self.overlay.show(
            "error",
            title,
            subtitle,
            "#FB7185",
            action_label=action_label,
            on_action=self._start_ollama_setup if action_label else None,
        )
        if not action_label:
            self.root.after(6000, self.overlay.hide)

    def _start_ollama_setup(self):
        if self.ollama_setup_in_progress:
            return
        self.ollama_setup_in_progress = True
        self._set_agent_setup_action(self.ollama_setup_action or "install")
        self._show_main_window()
        self.tabs.set("Agente")
        self.overlay.show(
            "agent_processing",
            "Preparando o Agente...",
            "Acompanhe o progresso na aba Agente",
            "#E879F9",
        )

        def notify(title, detail):
            self.events.put(("ollama_setup_progress", (title, detail)))

        def run_setup():
            try:
                prepare_ollama(
                    self.ollama.model,
                    self.ollama.url,
                    on_status=notify,
                )
                self.ollama.warm_up()
                self.events.put(("ollama_setup_complete", None))
            except (OllamaSetupError, OllamaUnavailableError, OllamaModelMissingError) as error:
                self.events.put(("ollama_setup_failed", str(error)))
            except Exception:
                self.events.put(
                    (
                        "ollama_setup_failed",
                        "A instalação automática encontrou um erro inesperado. "
                        "Tente novamente ou instale o Ollama manualmente.",
                    )
                )

        threading.Thread(target=run_setup, daemon=True).start()

    def _update_ollama_setup_progress(self, payload):
        title, detail = payload
        self.agent_status_text.set(f"{title} {detail}")
        self.status.set(title)
        self.agent_setup_button.configure(text="Aguarde...", state="disabled")
        self.overlay.show("agent_processing", title, detail[:48], "#E879F9")

    def _finish_ollama_setup(self):
        self.ollama_setup_in_progress = False
        self.ollama_setup_message = ""
        self.agent_backend = f"{self.ollama.model}  •  Ollama local  •  pronto"
        self.agent_status_text.set(self.agent_backend)
        self._set_agent_setup_action(None)
        self.status.set("Modo Agente pronto para usar.")
        self.status_dot.configure(text_color="#4ADE80")
        self.ready_badge.configure(text="PRONTO", fg_color="#173727")
        self.overlay.show(
            "success",
            "Agente configurado",
            "O Ollama e o modelo estão prontos",
            "#4ADE80",
        )
        self.root.after(1800, self.overlay.hide)

    def _fail_ollama_setup(self, message):
        self.ollama_setup_in_progress = False
        if find_ollama_executable() is None:
            action = "install"
        elif ollama_api_is_ready(self.ollama.url):
            action = "model"
        else:
            action = "start"
        full_message = f"Não foi possível concluir a configuração. {message}"
        self._handle_agent_setup_required((full_message, action, True))

    def _get_input_devices(self):
        devices = []
        default_input = sd.default.device[0]
        for index, device in enumerate(sd.query_devices()):
            if device["max_input_channels"] > 0:
                devices.append(
                    {
                        "index": index,
                        "name": device["name"],
                        "sample_rate": int(device["default_samplerate"]),
                        "default": index == default_input,
                    }
                )
        devices.sort(key=lambda item: 0 if item["default"] else 1)
        return devices

    def _build_interface(self):
        shell = ctk.CTkFrame(self.root, fg_color="transparent")
        shell.pack(fill="both", expand=True, padx=26, pady=(20, 16))

        header = ctk.CTkFrame(shell, fg_color="transparent")
        header.pack(fill="x")
        ctk.CTkLabel(
            header,
            text="  D  ",
            width=48,
            height=48,
            corner_radius=16,
            fg_color=APP_COLORS["accent"],
            text_color=APP_COLORS["text_strong"],
            font=app_font(size=18, weight="bold"),
        ).pack(side="left")
        title_group = ctk.CTkFrame(header, fg_color="transparent")
        title_group.pack(side="left", padx=14)
        ctk.CTkLabel(
            title_group,
            text="Ditado local",
            text_color=APP_COLORS["text_strong"],
            font=app_font(size=22, weight="bold"),
        ).pack(anchor="w")
        ctk.CTkLabel(
            title_group,
            text="Ditado, revisão e ações por voz no Windows",
            text_color=APP_COLORS["text_muted"],
            font=app_font(size=12),
        ).pack(anchor="w", pady=(2, 0))
        self.ready_badge = ctk.CTkLabel(
            header,
            text="PREPARANDO",
            width=104,
            height=30,
            corner_radius=15,
            fg_color=APP_COLORS["primary_tint"],
            text_color=APP_COLORS["primary"],
            font=app_font(size=10, weight="bold"),
        )
        self.ready_badge.pack(side="right")

        self.tabs = ctk.CTkTabview(
            shell,
            fg_color=APP_COLORS["surface_deep"],
            segmented_button_fg_color=APP_COLORS["surface_muted"],
            segmented_button_selected_color=APP_COLORS["primary"],
            segmented_button_selected_hover_color=APP_COLORS["primary_hover"],
            segmented_button_unselected_color=APP_COLORS["surface_muted"],
            segmented_button_unselected_hover_color=APP_COLORS["surface_hover"],
            border_width=1,
            border_color=APP_COLORS["border"],
            corner_radius=20,
        )
        self.tabs.pack(fill="both", expand=True, pady=(20, 14))
        for tab_name in [
            "Ditado",
            "Correções",
            "Histórico",
            "Agente",
            "Regras",
            "Skills",
            "Nuvem",
        ]:
            self.tabs.add(tab_name)

        self._build_dictation_tab(self.tabs.tab("Ditado"))
        self._build_corrections_tab(self.tabs.tab("Correções"))
        self._build_history_tab(self.tabs.tab("Histórico"))
        self._build_agent_tab(self.tabs.tab("Agente"))
        self._build_rules_tab(self.tabs.tab("Regras"))
        self._build_skills_tab(self.tabs.tab("Skills"))
        self._build_cloud_tab(self.tabs.tab("Nuvem"))

        status_card = ctk.CTkFrame(
            shell,
            fg_color=APP_COLORS["surface_deep"],
            corner_radius=15,
            border_width=1,
            border_color=APP_COLORS["border"],
        )
        status_card.pack(fill="x")
        status_inner = ctk.CTkFrame(status_card, fg_color="transparent")
        status_inner.pack(fill="x", padx=16, pady=12)
        self.status_dot = ctk.CTkLabel(
            status_inner,
            text="●",
            width=18,
            text_color=APP_COLORS["primary"],
            font=app_font(size=13),
        )
        self.status_dot.pack(side="left")
        status_group = ctk.CTkFrame(status_inner, fg_color="transparent")
        status_group.pack(side="left", fill="x", expand=True, padx=(6, 0))
        ctk.CTkLabel(
            status_group,
            textvariable=self.status,
            text_color=APP_COLORS["text"],
            font=app_font(size=11, weight="bold"),
        ).pack(anchor="w")
        ctk.CTkLabel(
            status_group,
            textvariable=self.backend_text,
            text_color=APP_COLORS["text_subtle"],
            font=app_font(size=10),
        ).pack(anchor="w", pady=(2, 0))
        ctk.CTkButton(
            status_inner,
            text="Ocultar",
            width=80,
            height=30,
            corner_radius=10,
            fg_color="#1C1C23",
            hover_color="#292932",
            command=self._hide_main_window,
        ).pack(side="right")

    def _build_dictation_tab(self, tab):
        canvas = ctk.CTkScrollableFrame(
            tab,
            fg_color="#111116",
            corner_radius=0,
        )
        canvas.pack(fill="both", expand=True, padx=4, pady=4)
        tab = canvas

        hero = ctk.CTkFrame(tab, fg_color="#17171D", corner_radius=20, border_width=1, border_color="#2A2A34")
        hero.pack(fill="x", padx=12, pady=(12, 10))
        hero_grid = ctk.CTkFrame(hero, fg_color="transparent")
        hero_grid.pack(fill="x", padx=22, pady=20)

        hotkey_group = ctk.CTkFrame(hero_grid, fg_color="transparent")
        hotkey_group.pack(side="left")
        ctk.CTkLabel(
            hotkey_group,
            text="SEGURE PARA DITAR",
            text_color="#8F8F9D",
            font=app_font(size=10, weight="bold"),
        ).pack(anchor="w")
        hotkey = ctk.CTkFrame(hotkey_group, fg_color="transparent")
        hotkey.pack(anchor="w", pady=(9, 7))
        for label in ["Ctrl", "+", "Espaço"]:
            if label == "+":
                ctk.CTkLabel(hotkey, text=label, text_color="#777785", width=22).pack(side="left")
            else:
                ctk.CTkLabel(
                    hotkey,
                    text=label,
                    height=40,
                    corner_radius=11,
                    fg_color="#7C5CFC",
                    text_color="#FFFFFF",
                    font=app_font(size=14, weight="bold"),
                    padx=14,
                ).pack(side="left")
        ctk.CTkLabel(
            hotkey_group,
            text="Fale e solte Espaço para inserir o texto",
            text_color="#B0B0BC",
            font=app_font(size=11),
        ).pack(anchor="w")

        action_group = ctk.CTkFrame(hero_grid, fg_color="transparent")
        action_group.pack(side="right", anchor="e")
        ctk.CTkButton(
            action_group,
            text="Copiar última transcrição",
            width=190,
            height=40,
            corner_radius=12,
            fg_color="#2B2750",
            hover_color="#373063",
            text_color="#E9E4FF",
            command=self._copy_latest_transcription,
        ).pack()
        ctk.CTkLabel(
            action_group,
            text="Sempre disponível na área de transferência",
            text_color="#72727F",
            font=app_font(size=9),
        ).pack(pady=(7, 0))

        settings = ctk.CTkFrame(tab, fg_color="#17171D", corner_radius=17)
        settings.pack(fill="x", padx=12, pady=8)
        inner = ctk.CTkFrame(settings, fg_color="transparent")
        inner.pack(fill="x", padx=18, pady=16)

        ctk.CTkLabel(
            inner,
            text="Microfone fixo",
            text_color="#DADAE2",
            font=app_font(size=12, weight="bold"),
        ).pack(anchor="w")
        microphone_labels = [self._device_label(device) for device in self.input_devices]
        self.microphone = ctk.CTkComboBox(
            inner,
            values=microphone_labels or ["Nenhum microfone encontrado"],
            command=self._microphone_changed,
            height=38,
            corner_radius=10,
            fg_color="#202027",
            border_color="#30303A",
            button_color="#2B2B35",
            button_hover_color="#383844",
            dropdown_fg_color="#202027",
            text_color="#EFEFF4",
        )
        self.microphone.pack(fill="x", pady=(7, 14))
        self._select_saved_microphone()

        self.windows_device_controls = {}
        for key, flow, title in (
            ("output_device_name", "render", "Saída de som do Windows"),
            ("windows_microphone_name", "capture", "Microfone padrão do Windows (outros apps)"),
        ):
            ctk.CTkLabel(
                inner,
                text=title,
                text_color="#DADAE2",
                font=app_font(size=12, weight="bold"),
            ).pack(anchor="w")
            control = ctk.CTkComboBox(
                inner,
                values=[WINDOWS_DEVICE_UNCHANGED],
                command=lambda label, key=key, flow=flow: self._windows_device_changed(key, flow, label),
                height=38,
                corner_radius=10,
                fg_color="#202027",
                border_color="#30303A",
                button_color="#2B2B35",
                button_hover_color="#383844",
                dropdown_fg_color="#202027",
                text_color="#EFEFF4",
            )
            control.pack(fill="x", pady=(7, 14))
            self.windows_device_controls[key] = (control, flow)
        ctk.CTkLabel(
            inner,
            text=(
                "O Ditado mantém esses dispositivos como padrão do Windows. Prefira um microfone "
                "que não seja Bluetooth: quando um app abre o microfone de um fone ou caixa "
                "Bluetooth, o som passa para o modo de chamada e pode sumir nos jogos."
            ),
            text_color="#72727F",
            font=app_font(size=10),
            justify="left",
            wraplength=600,
        ).pack(anchor="w", pady=(0, 14))
        self._refresh_windows_device_options()
        self.root.after(1500, self._apply_windows_audio_defaults)

        ctk.CTkLabel(
            inner,
            text="Idioma falado",
            text_color="#DADAE2",
            font=app_font(size=12, weight="bold"),
        ).pack(anchor="w")
        self.transcription_language_control = ctk.CTkComboBox(
            inner,
            values=[
                language["display_name"]
                for language in TRANSCRIPTION_LANGUAGES.values()
            ],
            variable=self.transcription_language,
            command=self._transcription_language_changed,
            height=38,
            corner_radius=10,
            fg_color="#202027",
            border_color="#30303A",
            button_color="#2B2B35",
            button_hover_color="#383844",
            dropdown_fg_color="#202027",
            text_color="#EFEFF4",
            state="readonly",
        )
        self.transcription_language_control.pack(fill="x", pady=(7, 14))

        switches = ctk.CTkFrame(inner, fg_color="transparent")
        switches.pack(fill="x")
        self._build_switch_row(
            switches,
            "Corrigir gramática e pontuação com IA local",
            self.grammar_correction,
            self._settings_changed,
        ).pack(fill="x", pady=(0, 8))
        self._build_switch_row(
            switches,
            "Colar automaticamente no aplicativo em foco",
            self.auto_paste,
            self._settings_changed,
        ).pack(fill="x", pady=(0, 8))
        self._build_switch_row(
            switches,
            "Mutar o áudio do computador enquanto falo",
            self.mute_playback_while_recording,
            self._settings_changed,
        ).pack(fill="x", pady=(0, 8))
        self._build_switch_row(
            switches,
            "Guardar também textos copiados em outros aplicativos",
            self.capture_clipboard_history,
            self._settings_changed,
        ).pack(fill="x")

        details = ctk.CTkFrame(tab, fg_color="#121217", corner_radius=15)
        details.pack(fill="x", padx=12, pady=(8, 12))
        ctk.CTkLabel(
            details,
            text="MODO DE TRANSCRIÇÃO",
            text_color="#9B87F5",
            font=app_font(size=10, weight="bold"),
        ).pack(anchor="w", padx=16, pady=(13, 7))
        self.transcription_profile_control = ctk.CTkSegmentedButton(
            details,
            values=[
                TRANSCRIPTION_PROFILES["balanced"]["display_name"],
                TRANSCRIPTION_PROFILES["max_precision"]["display_name"],
            ],
            variable=self.transcription_profile,
            command=self._transcription_profile_changed,
            height=32,
            corner_radius=10,
            fg_color="#202027",
            selected_color="#6F52E5",
            selected_hover_color="#7C5CFC",
            unselected_color="#202027",
            unselected_hover_color="#2B2B35",
            text_color="#EFEFF4",
        )
        self.transcription_profile_control.pack(fill="x", padx=16)
        ctk.CTkLabel(
            details,
            textvariable=self.profile_description_text,
            text_color="#B8B8C3",
            font=app_font(size=11),
        ).pack(anchor="w", padx=16, pady=(7, 13))

        self._build_wake_word_controls(tab)

    def _build_wake_word_controls(self, tab):
        card = ctk.CTkFrame(tab, fg_color="#121217", corner_radius=15)
        card.pack(fill="x", padx=12, pady=(0, 12))
        ctk.CTkLabel(
            card,
            text="ATIVAÇÃO POR VOZ",
            text_color="#9B87F5",
            font=app_font(size=10, weight="bold"),
        ).pack(anchor="w", padx=16, pady=(13, 7))
        self._build_switch_row(
            card,
            "Começar a gravar quando eu disser a palavra de ativação",
            self.wake_enabled,
            self._wake_enabled_changed,
        ).pack(fill="x", padx=16, pady=(0, 10))

        segmented = dict(
            height=30,
            corner_radius=10,
            fg_color="#202027",
            selected_color="#6F52E5",
            selected_hover_color="#7C5CFC",
            unselected_color="#202027",
            unselected_hover_color="#2B2B35",
            text_color="#EFEFF4",
        )
        word_labels = [item["display_name"] for item in WAKE_WORDS.values()] + [
            WAKE_WORD_CUSTOM_LABEL, WAKE_WORD_OFF_LABEL,
        ]
        for action, title in (("dictation", "Para ditar no app em foco"),
                              ("agent", "Para falar com o agente")):
            ctk.CTkLabel(
                card,
                text=title,
                text_color="#DADAE2",
                font=app_font(size=11, weight="bold"),
            ).pack(anchor="w", padx=16)
            ctk.CTkSegmentedButton(
                card,
                values=word_labels,
                variable=self.wake_words[action],
                command=lambda _value, action=action: self._wake_word_changed(action),
                **segmented,
            ).pack(fill="x", padx=16, pady=(5, 6))
            entry = ctk.CTkEntry(
                card,
                placeholder_text="Frase personalizada, por exemplo: Ok computador (Enter salva)",
                height=32,
                fg_color="#222229",
                border_color="#33333D",
            )
            phrase = self.config.get(f"wake_phrase_{action}", "")
            if phrase:
                entry.insert(0, phrase)
            entry.pack(fill="x", padx=16, pady=(0, 12))
            entry.bind("<Return>", lambda _event, action=action: self._wake_phrase_changed(action))
            entry.bind("<FocusOut>", lambda _event, action=action: self._wake_phrase_changed(action))
            self.wake_phrase_entries[action] = entry
        ctk.CTkLabel(
            card,
            text="Sensibilidade",
            text_color="#DADAE2",
            font=app_font(size=11, weight="bold"),
        ).pack(anchor="w", padx=16)
        ctk.CTkSegmentedButton(
            card,
            values=[item["display_name"] for item in WAKE_SENSITIVITIES.values()],
            variable=self.wake_sensitivity,
            command=self._wake_settings_changed,
            **segmented,
        ).pack(fill="x", padx=16, pady=(5, 8))
        ctk.CTkLabel(
            card,
            textvariable=self.wake_status_text,
            text_color="#B8B8C3",
            font=app_font(size=11),
            justify="left",
            wraplength=640,
        ).pack(anchor="w", padx=16)
        ctk.CTkLabel(
            card,
            text=(
                "Com a ativação ligada, o microfone fica aberto e é analisado só neste PC; "
                "nada é gravado até ouvir a palavra. A gravação termina numa pausa da fala "
                "ou com Esc para cancelar. Fica pausada com a tela bloqueada. Frases "
                "personalizadas são reconhecidas por transcrição local de falas curtas "
                "seguidas de pausa. Com o chat do agente aberto, a palavra do agente continua "
                "a mesma conversa; feche o chat para começar outra. Texto selecionado no app "
                "em foco vai junto para o agente."
            ),
            text_color="#72727F",
            font=app_font(size=10),
            justify="left",
            wraplength=640,
        ).pack(anchor="w", padx=16, pady=(4, 13))

    def _build_switch_row(self, parent, label, variable, command):
        row = ctk.CTkFrame(parent, fg_color="transparent")
        ctk.CTkLabel(
            row,
            text=label,
            text_color="#C8C8D2",
            font=app_font(size=11),
        ).pack(side="left")
        ctk.CTkSwitch(
            row,
            text="",
            variable=variable,
            command=command,
            width=42,
            progress_color="#7C5CFC",
            button_color="#FFFFFF",
        ).pack(side="right")
        return row

    def _build_corrections_tab(self, tab):
        ctk.CTkLabel(
            tab,
            text="Ensine as grafias que devem ser usadas",
            text_color="#FFFFFF",
            font=app_font(size=17, weight="bold"),
        ).pack(anchor="w", padx=18, pady=(18, 4))
        ctk.CTkLabel(
            tab,
            text="A versão correta influencia o reconhecimento e substitui a forma errada no texto final.",
            text_color="#9696A3",
            font=app_font(size=11),
        ).pack(anchor="w", padx=18)

        add_card = ctk.CTkFrame(tab, fg_color="#17171D", corner_radius=16)
        quick_row = ctk.CTkFrame(tab, fg_color="transparent")
        quick_row.pack(fill="x", padx=18, pady=(12, 0))
        ctk.CTkLabel(quick_row, text="Correção rápida:").pack(side="left", padx=(0, 10))
        self.correction_gesture_option = ctk.CTkOptionMenu(
            quick_row, values=list(CORRECTION_GESTURES), width=230,
            command=self._save_correction_gesture)
        self.correction_gesture_option.set(self.config.get("quick_correction_gesture", DEFAULT_CORRECTION_GESTURE))
        self.correction_gesture_option.pack(side="left")
        ctk.CTkLabel(quick_row, text="Salvo com sua conta").pack(side="left", padx=10)
        add_card.pack(fill="x", padx=18, pady=16)
        form = ctk.CTkFrame(add_card, fg_color="transparent")
        form.pack(fill="x", padx=14, pady=14)
        self.wrong_entry = ctk.CTkEntry(
            form,
            placeholder_text="Como o ditado costuma escrever",
            height=38,
            fg_color="#222229",
            border_color="#33333D",
        )
        self.wrong_entry.pack(side="left", fill="x", expand=True)
        ctk.CTkLabel(form, text="→", width=34, text_color="#777785").pack(side="left")
        self.correct_entry = ctk.CTkEntry(
            form,
            placeholder_text="Grafia correta",
            height=38,
            fg_color="#222229",
            border_color="#33333D",
        )
        self.correct_entry.pack(side="left", fill="x", expand=True)
        ctk.CTkButton(
            form,
            text="Adicionar",
            width=96,
            height=38,
            corner_radius=10,
            fg_color="#7C5CFC",
            hover_color="#8D73FF",
            command=self._add_correction,
        ).pack(side="left", padx=(10, 0))

        self.corrections_frame = ctk.CTkScrollableFrame(
            tab,
            fg_color="#121217",
            corner_radius=15,
            label_text="Dicionário personalizado",
            label_text_color="#D9D9E2",
        )
        self.corrections_frame.pack(fill="both", expand=True, padx=18, pady=(0, 16))
        self._rebuild_corrections()

    def _build_history_tab(self, tab):
        header = ctk.CTkFrame(tab, fg_color="transparent")
        header.pack(fill="x", padx=18, pady=(18, 10))
        title_group = ctk.CTkFrame(header, fg_color="transparent")
        title_group.pack(side="left")
        ctk.CTkLabel(
            title_group,
            text="Histórico local",
            text_color="#FFFFFF",
            font=app_font(size=17, weight="bold"),
        ).pack(anchor="w")
        ctk.CTkLabel(
            title_group,
            text="Transcrições, ações e cópias opcionais protegidas pelo Windows",
            text_color="#858592",
            font=app_font(size=10),
        ).pack(anchor="w", pady=(3, 0))
        ctk.CTkButton(
            header,
            text="Limpar histórico",
            width=112,
            height=34,
            corner_radius=10,
            fg_color="#312026",
            hover_color="#482B35",
            text_color="#FFB3C0",
            command=self._clear_history,
        ).pack(side="right")
        ctk.CTkButton(
            header,
            text="Copiar última",
            width=108,
            height=34,
            corner_radius=10,
            fg_color=APP_COLORS["surface_muted"],
            hover_color=APP_COLORS["surface_hover"],
            border_width=1,
            border_color=APP_COLORS["border"],
            text_color=APP_COLORS["text"],
            font=app_font(11, "bold"),
            command=self._copy_latest_transcription,
        ).pack(side="right", padx=(0, 8))

        self.history_frame = ctk.CTkScrollableFrame(
            tab,
            fg_color=APP_COLORS["surface_deep"],
            corner_radius=15,
            border_width=1,
            border_color=APP_COLORS["border"],
        )
        self.history_frame.pack(fill="both", expand=True, padx=18, pady=(0, 16))

    def _build_agent_tab(self, tab):
        canvas = ctk.CTkScrollableFrame(tab, fg_color="transparent", corner_radius=0)
        canvas.pack(fill="both", expand=True)
        tab = canvas
        hero = ctk.CTkFrame(
            tab,
            fg_color=APP_COLORS["accent_tint"],
            corner_radius=20,
            border_width=1,
            border_color=APP_COLORS["accent"],
        )
        hero.pack(fill="x", padx=16, pady=(16, 12))
        ctk.CTkLabel(
            hero,
            text="MODO AGENTE LOCAL",
            text_color=APP_COLORS["accent"],
            font=app_font(size=10, weight="bold"),
        ).pack(anchor="w", padx=20, pady=(18, 4))
        ctk.CTkLabel(
            hero,
            text="Fale com o agente sem abrir o aplicativo",
            text_color=APP_COLORS["text_strong"],
            font=app_font(size=16, weight="bold"),
        ).pack(anchor="w", padx=20)
        ctk.CTkLabel(
            hero,
            text=(
                "Em qualquer aplicativo, segure Ctrl esquerdo + Alt esquerdo e fale. "
                "Depois da primeira resposta, clique em Continuar no chat no overlay "
                "flutuante para digitar os próximos ajustes sem abrir a janela principal."
            ),
            text_color=APP_COLORS["text_muted"],
            wraplength=650,
            justify="left",
            font=app_font(size=11),
        ).pack(anchor="w", padx=20, pady=(7, 18))

        self._build_agent_shortcut_controls(tab)
        self._build_fynd_controls(tab)
        examples = ctk.CTkFrame(
            tab,
            fg_color=APP_COLORS["surface"],
            corner_radius=17,
            border_width=1,
            border_color=APP_COLORS["border"],
        )
        examples.pack(fill="x", padx=16, pady=8)
        ctk.CTkLabel(
            examples,
            text="EXEMPLOS DE COMANDO",
            text_color=APP_COLORS["text_subtle"],
            font=app_font(size=10, weight="bold"),
        ).pack(anchor="w", padx=18, pady=(16, 9))
        for example in [
            "O atalho configurado acima abre o chat com ou sem seleção",
            "No chat: clique em Falar e depois em Parar e enviar",
            "Com seleção: Formate este texto como uma lista clara",
            "No chat: Agora deixe mais direto",
            "No chat: Mantenha o tom, mas reduza pela metade",
            "Com seleção: Traduza para inglês sem alterar os dados",
            "Com seleção: Use a skill Resposta profissional",
        ]:
            ctk.CTkLabel(
                examples,
                text=f"•  {example}",
                text_color=APP_COLORS["text"],
                font=app_font(size=11),
            ).pack(anchor="w", padx=18, pady=3)
        ctk.CTkLabel(examples, text="", height=8).pack()

        agent_status = ctk.CTkFrame(
            tab,
            fg_color=APP_COLORS["surface_deep"],
            corner_radius=15,
            border_width=1,
            border_color=APP_COLORS["border"],
        )
        agent_status.pack(fill="x", padx=16, pady=(8, 16))
        ctk.CTkLabel(
            agent_status,
            text="AGENTE",
            text_color=APP_COLORS["primary"],
            font=app_font(size=10, weight="bold"),
        ).pack(anchor="w", padx=16, pady=(13, 2))
        ctk.CTkLabel(
            agent_status,
            textvariable=self.agent_status_text,
            text_color=APP_COLORS["text_muted"],
            wraplength=640,
            justify="left",
            font=app_font(size=11),
        ).pack(anchor="w", padx=16, pady=(0, 13))
        self.agent_setup_button = ctk.CTkButton(
            agent_status,
            text="Instalar Ollama",
            width=142,
            height=34,
            corner_radius=10,
            fg_color=APP_COLORS["accent"],
            hover_color=APP_COLORS["accent_hover"],
            text_color=APP_COLORS["text_strong"],
            font=app_font(size=11, weight="bold"),
            command=self._start_ollama_setup,
        )
        ctk.CTkLabel(
            agent_status,
            textvariable=self.rules_status_text,
            text_color=APP_COLORS["accent"],
            font=app_font(size=10),
        ).pack(anchor="w", padx=16, pady=(0, 6))
        ctk.CTkLabel(
            agent_status,
            textvariable=self.skills_status_text,
            text_color=APP_COLORS["primary"],
            font=app_font(size=10),
        ).pack(anchor="w", padx=16, pady=(0, 13))

        identity_card = ctk.CTkFrame(tab, fg_color=APP_COLORS["surface"], corner_radius=15)
        identity_card.pack(fill="x", padx=16, pady=(0, 16))
        ctk.CTkLabel(identity_card, text="Como você aparece nas conversas", font=app_font(size=13, weight="bold")).pack(anchor="w", padx=16, pady=(12, 4))
        ctk.CTkLabel(identity_card, text="Opcional. Ajuda o agente a reconhecer suas falas. Esta preferência acompanha sua conta.",
                     wraplength=590, justify="left", font=app_font(size=10)).pack(anchor="w", padx=16)
        self.agent_identity_name = ctk.CTkEntry(identity_card, placeholder_text="Seu nome nas conversas")
        self.agent_identity_name.pack(fill="x", padx=16, pady=(8, 4))
        self.agent_identity_aliases = ctk.CTkEntry(identity_card, placeholder_text="Outras formas do nome, separadas por vírgula")
        self.agent_identity_aliases.pack(fill="x", padx=16, pady=4)
        ctk.CTkButton(identity_card, text="Salvar identificação", command=self._save_agent_identity).pack(anchor="e", padx=16, pady=(4, 12))
        self._refresh_agent_identity()

    def _build_fynd_controls(self, tab):
        card = ctk.CTkFrame(tab, fg_color=APP_COLORS["surface"], corner_radius=15)
        card.pack(fill="x", padx=16, pady=(0, 12))
        ctk.CTkLabel(card, text="Fynd", font=app_font(size=13, weight="bold")).pack(anchor="w", padx=16, pady=(12, 4))
        ctk.CTkLabel(
            card,
            text=(
                "O modo agente continua sendo o agente geral (melhorar texto, perguntar, escrever). "
                "Com a conta conectada, pedidos de tarefa, reunião, lembrete ou agenda vão ao Fynd, "
                "sem precisar dizer \"Fynd\". Ex.: \"anota duas reuniões hoje, uma às duas e outra "
                "às três\". Citar o Fynd em qualquer parte do pedido também manda a ele. Só o texto "
                "transcrito desses pedidos vai ao Fynd; o áudio nunca sai do computador."
            ),
            wraplength=600, justify="left", font=app_font(size=10),
        ).pack(anchor="w", padx=16)
        if not hasattr(self, "fynd_default_agent"):
            self.fynd_default_agent = tk.BooleanVar(
                master=self.root, value=bool(self.config.get("fynd_default_agent", True)))
        self._build_switch_row(
            card,
            "Mandar pedidos do agente ao Fynd sem dizer Fynd",
            self.fynd_default_agent,
            self._fynd_default_changed,
        ).pack(fill="x", padx=16, pady=(10, 0))
        ctk.CTkLabel(
            card,
            text="Desligado, só vai ao Fynd o pedido que começa com \"Fynd\".",
            text_color=APP_COLORS["text_muted"], font=app_font(size=10),
        ).pack(anchor="w", padx=16)
        row = ctk.CTkFrame(card, fg_color="transparent")
        row.pack(fill="x", padx=16, pady=(10, 12))
        ctk.CTkLabel(row, textvariable=self.fynd_status_text, font=app_font(size=11),
                     text_color=APP_COLORS["text_muted"], wraplength=420, justify="left").pack(side="left")
        self.fynd_disconnect_button = ctk.CTkButton(row, text="Desconectar", width=120, height=34,
                                                    command=self._fynd_disconnect)
        self.fynd_connect_button = ctk.CTkButton(row, text="Conectar", width=120, height=34,
                                                 command=self._fynd_connect)
        self._refresh_fynd_view()

    def _fynd_default_changed(self):
        self.config.set("fynd_default_agent", bool(self.fynd_default_agent.get()))

    def _refresh_fynd_view(self, message=None):
        connecting = getattr(self, "fynd_connect_cancel", None) is not None
        connected = self.fynd.is_connected()
        if message is None:
            message = ("Aguardando a aprovação no navegador..." if connecting
                       else "Conectado ao Fynd." if connected else "Não conectado.")
        self.fynd_status_text.set(message)
        connect_button = getattr(self, "fynd_connect_button", None)
        disconnect_button = getattr(self, "fynd_disconnect_button", None)
        if connect_button is None or disconnect_button is None:
            return
        connect_button.pack_forget()
        disconnect_button.pack_forget()
        if connecting:
            connect_button.configure(text="Cancelar")
            connect_button.pack(side="right")
        elif connected:
            disconnect_button.pack(side="right")
        else:
            connect_button.configure(text="Conectar")
            connect_button.pack(side="right")

    def _fynd_connect(self):
        if self.fynd_connect_cancel is not None:
            self.fynd_connect_cancel.set()
            return
        cancel = threading.Event()
        self.fynd_connect_cancel = cancel

        def run():
            try:
                self.fynd.connect(cancel=cancel)
                message = "Conectado ao Fynd."
            except FyndError as error:
                message = str(error)
            except Exception:
                message = "Não consegui conectar o Fynd. Tente de novo."
            self.events.put(("fynd_status", (cancel, message)))

        threading.Thread(target=run, daemon=True).start()
        self._refresh_fynd_view()

    def _fynd_disconnect(self):
        def run():
            try:
                self.fynd.disconnect()
                message = "Desconectado. Nenhum pedido vai ao Fynd."
            except Exception as error:
                message = str(error) if isinstance(error, FyndError) else "Não consegui desconectar o Fynd."
            self.events.put(("fynd_status", (None, message)))

        threading.Thread(target=run, daemon=True).start()

    def _finish_fynd_status(self, payload):
        cancel, message = payload
        if cancel is not None and cancel is self.fynd_connect_cancel:
            self.fynd_connect_cancel = None
        self._refresh_fynd_view(message)

    def _build_agent_shortcut_controls(self, tab):
        card = ctk.CTkFrame(tab, fg_color=APP_COLORS["surface"], corner_radius=15)
        card.pack(fill="x", padx=16, pady=(0, 12))
        ctk.CTkLabel(card, text="Atalho para abrir o Agente", font=app_font(size=13, weight="bold")).pack(anchor="w", padx=16, pady=(12, 4))
        ctk.CTkLabel(card, text="Escolha uma opção ou digite outra combinação. Abre com a seleção para editar, sem enviar. O atalho acompanha sua conta.",
                     wraplength=600, justify="left", font=app_font(size=10)).pack(anchor="w", padx=16)
        row = ctk.CTkFrame(card, fg_color="transparent")
        row.pack(fill="x", padx=16, pady=(10, 6))
        self.agent_shortcut_entry = ctk.CTkComboBox(row, values=CHAT_SHORTCUT_CHOICES, height=36)
        self.agent_shortcut_entry.pack(side="left", fill="x", expand=True, padx=(0, 10))
        self.agent_shortcut_entry.set(self.config.get("agent_chat_hotkey", DEFAULT_CHAT_SHORTCUT))
        ctk.CTkButton(row, text="Salvar atalho", width=120, height=36, command=self._save_agent_shortcut).pack(side="right")
        self.agent_shortcut_status = tk.StringVar(master=self.root, value="")
        ctk.CTkLabel(card, textvariable=self.agent_shortcut_status, wraplength=600,
                     justify="left", font=app_font(size=10)).pack(anchor="w", padx=16, pady=(0, 12))

    def _on_agent_chat_shortcut(self):
        self._cancel_agent_hotkey_for_secure_attention()
        self.events.put(("prefill_agent_chat", self.desktop.basic_focus()))

    def _configure_agent_shortcut(self, value):
        try:
            spec = parse_chat_shortcut(value)
        except ValueError as error:
            self.agent_shortcut_status.set(str(error))
            return False
        current = self.chat_hotkey
        if current and current.registered and current.spec.label == spec.label:
            self.agent_shortcut_status.set(f"Ativo: {spec.label}")
            return True
        candidate = AgentChatHotkey(
            on_press=self._on_agent_chat_shortcut,
            on_status=lambda ok, message: self.events.put(("chat_hotkey_status", (candidate, ok, message))),
            shortcut=spec.label,
        )
        candidate.start()
        if not candidate.ready.wait(timeout=1.5) or not candidate.registered:
            candidate.stop()
            message = candidate.error or "O Windows não respondeu. Tente salvar o atalho novamente."
            if current and current.registered:
                message += f" {current.spec.label} continua ativo."
            self.agent_shortcut_status.set(message)
            return False
        self.chat_hotkey = candidate
        if current:
            current.stop()
        self.agent_shortcut_status.set(f"Ativo: {spec.label}")
        return True

    def _save_agent_shortcut(self):
        value = self.agent_shortcut_entry.get()
        if not self._configure_agent_shortcut(value):
            return
        value = self.chat_hotkey.spec.label
        self.config.set("agent_chat_hotkey", value)
        self.agent_shortcut_entry.set(value)
        self._shown_agent_shortcut = value
        self._sync_after_local_change("Atalho salvo.", success_message="Atalho salvo na nuvem.")

    def _refresh_agent_shortcut(self):
        if not hasattr(self, "agent_shortcut_entry"):
            return
        value = self.config.get("agent_chat_hotkey", DEFAULT_CHAT_SHORTCUT)
        if value != getattr(self, "_shown_agent_shortcut", None):
            self.agent_shortcut_entry.set(value)
            self._shown_agent_shortcut = value
        self._configure_agent_shortcut(value)

    def _refresh_agent_identity(self):
        identity = normalize_identity(self.config.get("user_identity", {}))
        if not hasattr(self, "agent_identity_name") or identity == getattr(self, "_shown_agent_identity", None):
            return
        self.agent_identity_name.delete(0, tk.END)
        self.agent_identity_name.insert(0, identity["display_name"])
        self.agent_identity_aliases.delete(0, tk.END)
        self.agent_identity_aliases.insert(0, ", ".join(identity["aliases"]))
        self._shown_agent_identity = identity

    def _save_agent_identity(self):
        identity = normalize_identity({"display_name": self.agent_identity_name.get(),
                                       "aliases": self.agent_identity_aliases.get().split(",")})
        self.config.set("user_identity", identity)
        self._shown_agent_identity = identity
        self._sync_after_local_change("Identificação salva.", success_message="Nome e aliases salvos na nuvem.")

    def _build_rules_tab(self, tab):
        canvas = ctk.CTkScrollableFrame(
            tab,
            fg_color="#111116",
            corner_radius=0,
        )
        canvas.pack(fill="both", expand=True, padx=8, pady=8)

        ctk.CTkLabel(
            canvas,
            text="Regras permanentes",
            text_color="#FFFFFF",
            font=app_font(size=18, weight="bold"),
        ).pack(anchor="w", padx=10, pady=(8, 3))
        ctk.CTkLabel(
            canvas,
            text=(
                "Defina preferências que devem valer em toda ação do agente. "
                "Pedidos explícitos de idioma ou formato valem para a resposta atual."
            ),
            text_color="#9696A3",
            wraplength=650,
            justify="left",
            font=app_font(size=11),
        ).pack(anchor="w", padx=10)

        form = ctk.CTkFrame(canvas, fg_color="#17171D", corner_radius=16)
        form.pack(fill="x", padx=10, pady=14)
        self.rule_form_title = ctk.CTkLabel(
            form,
            text="NOVA REGRA",
            text_color="#F0ABFC",
            font=app_font(size=10, weight="bold"),
        )
        self.rule_form_title.pack(anchor="w", padx=14, pady=(13, 7))

        self.rule_name_entry = ctk.CTkEntry(
            form,
            placeholder_text="Nome, por exemplo: Preservar o idioma",
            height=36,
            fg_color="#222229",
            border_color="#33333D",
        )
        self.rule_name_entry.pack(fill="x", padx=14)

        ctk.CTkLabel(
            form,
            text="INSTRUÇÕES DA REGRA",
            text_color="#8C8C99",
            font=app_font(size=9, weight="bold"),
        ).pack(anchor="w", padx=14, pady=(10, 3))
        self.rule_instructions_text = ctk.CTkTextbox(
            form,
            height=100,
            fg_color="#222229",
            border_width=1,
            border_color="#33333D",
            wrap="word",
            font=app_font(size=11),
        )
        self.rule_instructions_text.pack(fill="x", padx=14)

        actions = ctk.CTkFrame(form, fg_color="transparent")
        actions.pack(fill="x", padx=14, pady=12)
        self.cancel_rule_button = ctk.CTkButton(
            actions,
            text="Cancelar edição",
            width=112,
            height=34,
            corner_radius=9,
            fg_color="#282830",
            hover_color="#353540",
            command=self._reset_rule_form,
        )
        self.cancel_rule_button.pack(side="right")
        self.cancel_rule_button.pack_forget()
        ctk.CTkButton(
            actions,
            text="Salvar regra",
            width=106,
            height=34,
            corner_radius=9,
            fg_color="#A855F7",
            hover_color="#C084FC",
            command=self._save_rule,
        ).pack(side="right", padx=(0, 8))

        self.rules_frame = ctk.CTkFrame(canvas, fg_color="transparent")
        self.rules_frame.pack(fill="x", padx=10, pady=(0, 12))
        self._rebuild_rules()

    def _build_skills_tab(self, tab):
        canvas = ctk.CTkScrollableFrame(
            tab,
            fg_color="#111116",
            corner_radius=0,
        )
        canvas.pack(fill="both", expand=True, padx=8, pady=8)

        ctk.CTkLabel(
            canvas,
            text="Skills do agente",
            text_color="#FFFFFF",
            font=app_font(size=18, weight="bold"),
        ).pack(anchor="w", padx=10, pady=(8, 3))
        ctk.CTkLabel(
            canvas,
            text=(
                "Crie comportamentos reutilizáveis. Ative uma skill pelo nome "
                "ou por uma frase cadastrada. Combine até 4 skills por pedido."
            ),
            text_color="#9696A3",
            wraplength=650,
            justify="left",
            font=app_font(size=11),
        ).pack(anchor="w", padx=10)

        ctk.CTkButton(
            canvas, text="Adicionar skills padrão",
            command=self._add_builtin_skills,
        ).pack(anchor="w", padx=10, pady=(10, 3))
        ctk.CTkLabel(
            canvas, text="Adiciona as skills que faltam, sem substituir suas versões pessoais.",
            text_color="#9696A3", wraplength=650, justify="left",
            font=app_font(size=11),
        ).pack(anchor="w", padx=10)

        form = ctk.CTkFrame(canvas, fg_color="#17171D", corner_radius=16)
        form.pack(fill="x", padx=10, pady=14)
        self.skill_form_title = ctk.CTkLabel(
            form,
            text="NOVA SKILL",
            text_color="#C4B5FD",
            font=app_font(size=10, weight="bold"),
        )
        self.skill_form_title.pack(anchor="w", padx=14, pady=(13, 7))

        first_row = ctk.CTkFrame(form, fg_color="transparent")
        first_row.pack(fill="x", padx=14)
        self.skill_name_entry = ctk.CTkEntry(
            first_row,
            placeholder_text="Nome, por exemplo: Resposta profissional",
            height=36,
            fg_color="#222229",
            border_color="#33333D",
        )
        self.skill_name_entry.pack(side="left", fill="x", expand=True)
        self.skill_triggers_entry = ctk.CTkEntry(
            first_row,
            placeholder_text="Ativações separadas por vírgula",
            width=250,
            height=36,
            fg_color="#222229",
            border_color="#33333D",
        )
        self.skill_triggers_entry.pack(side="left", padx=(8, 0))

        self.skill_description_entry = ctk.CTkEntry(
            form,
            placeholder_text="Quando esta skill deve ser usada",
            height=36,
            fg_color="#222229",
            border_color="#33333D",
        )
        self.skill_description_entry.pack(fill="x", padx=14, pady=(8, 0))

        options = ctk.CTkFrame(form, fg_color="transparent")
        options.pack(fill="x", padx=14, pady=(8, 0))
        self.skill_kind_option = ctk.CTkOptionMenu(options, values=["Tarefa", "Estilo complementar"])
        self.skill_kind_option.pack(side="left")
        self.skill_output_option = ctk.CTkOptionMenu(options, values=list(SKILL_OUTPUT_MODES))
        self.skill_output_option.pack(side="left", padx=8)

        ctk.CTkLabel(
            form,
            text="INSTRUÇÕES",
            text_color="#8C8C99",
            font=app_font(size=9, weight="bold"),
        ).pack(anchor="w", padx=14, pady=(10, 3))
        self.skill_instructions_text = ctk.CTkTextbox(
            form,
            height=82,
            fg_color="#222229",
            border_width=1,
            border_color="#33333D",
            wrap="word",
            font=app_font(size=11),
        )
        self.skill_instructions_text.pack(fill="x", padx=14)

        ctk.CTkLabel(
            form,
            text="EXEMPLOS OPCIONAIS, UM POR LINHA",
            text_color="#8C8C99",
            font=app_font(size=9, weight="bold"),
        ).pack(anchor="w", padx=14, pady=(10, 3))
        self.skill_examples_text = ctk.CTkTextbox(
            form,
            height=58,
            fg_color="#222229",
            border_width=1,
            border_color="#33333D",
            wrap="word",
            font=app_font(size=10),
        )
        self.skill_examples_text.pack(fill="x", padx=14)

        actions = ctk.CTkFrame(form, fg_color="transparent")
        actions.pack(fill="x", padx=14, pady=12)
        self.cancel_skill_button = ctk.CTkButton(
            actions,
            text="Cancelar edição",
            width=112,
            height=34,
            corner_radius=9,
            fg_color="#282830",
            hover_color="#353540",
            command=self._reset_skill_form,
        )
        self.cancel_skill_button.pack(side="right")
        self.cancel_skill_button.pack_forget()
        ctk.CTkButton(
            actions,
            text="Salvar skill",
            width=106,
            height=34,
            corner_radius=9,
            fg_color="#7C5CFC",
            hover_color="#8D73FF",
            command=self._save_skill,
        ).pack(side="right", padx=(0, 8))

        self.skills_frame = ctk.CTkFrame(canvas, fg_color="transparent")
        self.skills_frame.pack(fill="x", padx=10, pady=(0, 12))
        self._rebuild_skills()

    def _build_cloud_tab(self, tab):
        canvas = ctk.CTkScrollableFrame(
            tab,
            fg_color=APP_COLORS["surface_deep"],
            corner_radius=0,
        )
        canvas.pack(fill="both", expand=True, padx=8, pady=8)

        ctk.CTkLabel(
            canvas,
            text="Sincronização privada na nuvem",
            text_color=APP_COLORS["text_strong"],
            font=app_font(size=18, weight="bold"),
        ).pack(anchor="w", padx=10, pady=(8, 3))
        ctk.CTkLabel(
            canvas,
            text=(
                "Cada conta tem seus próprios dados. Correções, regras, skills, "
                "preferências e histórico são cifrados neste PC antes do envio. "
                "Áudio, microfone, modelos e GPU nunca são enviados."
            ),
            text_color=APP_COLORS["text_muted"],
            wraplength=650,
            justify="left",
            font=app_font(size=11),
        ).pack(anchor="w", padx=10)

        backend_card = ctk.CTkFrame(
            canvas,
            fg_color=APP_COLORS["surface"],
            corner_radius=16,
            border_width=1,
            border_color=APP_COLORS["border"],
        )
        backend_card.pack(fill="x", padx=10, pady=(14, 8))
        ctk.CTkLabel(
            backend_card,
            text="PROJETO SUPABASE",
            text_color=APP_COLORS["primary"],
            font=app_font(size=10, weight="bold"),
        ).pack(anchor="w", padx=14, pady=(12, 7))
        backend_row = ctk.CTkFrame(backend_card, fg_color="transparent")
        backend_row.pack(fill="x", padx=14)
        self.cloud_url_entry = ctk.CTkEntry(
            backend_row,
            placeholder_text="https://seu-projeto.supabase.co",
            height=36,
            fg_color=APP_COLORS["surface_muted"],
            border_color=APP_COLORS["border"],
        )
        self.cloud_url_entry.pack(side="left", fill="x", expand=True)
        self.cloud_key_entry = ctk.CTkEntry(
            backend_row,
            placeholder_text="sb_publishable_...",
            show="•",
            width=250,
            height=36,
            fg_color=APP_COLORS["surface_muted"],
            border_color=APP_COLORS["border"],
        )
        self.cloud_key_entry.pack(side="left", padx=(8, 0))
        ctk.CTkButton(
            backend_card,
            text="Salvar conexão",
            width=120,
            height=32,
            corner_radius=9,
            fg_color=APP_COLORS["surface_muted"],
            hover_color=APP_COLORS["surface_hover"],
            command=self._save_cloud_backend,
        ).pack(anchor="e", padx=14, pady=(8, 12))

        account_card = ctk.CTkFrame(
            canvas,
            fg_color=APP_COLORS["surface"],
            corner_radius=16,
            border_width=1,
            border_color=APP_COLORS["border"],
        )
        account_card.pack(fill="x", padx=10, pady=8)
        account_header = ctk.CTkFrame(account_card, fg_color="transparent")
        account_header.pack(fill="x", padx=14, pady=(12, 7))
        ctk.CTkLabel(
            account_header,
            text="CONTA",
            text_color=APP_COLORS["accent"],
            font=app_font(size=10, weight="bold"),
        ).pack(side="left")
        self.cloud_account_menu = ctk.CTkOptionMenu(
            account_header,
            values=["Nenhuma conta salva"],
            width=260,
            height=30,
            fg_color=APP_COLORS["surface_muted"],
            button_color=APP_COLORS["primary"],
            command=self._cloud_account_selected,
        )
        self.cloud_account_menu.pack(side="right")
        login_row = ctk.CTkFrame(account_card, fg_color="transparent")
        login_row.pack(fill="x", padx=14)
        self.cloud_email_entry = ctk.CTkEntry(
            login_row,
            placeholder_text="seu@email.com",
            height=36,
            fg_color=APP_COLORS["surface_muted"],
            border_color=APP_COLORS["border"],
        )
        self.cloud_email_entry.pack(side="left", fill="x", expand=True)
        self.cloud_password_entry = ctk.CTkEntry(
            login_row,
            placeholder_text="Senha (mínimo 8 caracteres)",
            show="•",
            width=245,
            height=36,
            fg_color=APP_COLORS["surface_muted"],
            border_color=APP_COLORS["border"],
        )
        self.cloud_password_entry.pack(side="left", padx=(8, 0))
        login_actions = ctk.CTkFrame(account_card, fg_color="transparent")
        login_actions.pack(fill="x", padx=14, pady=(8, 12))
        ctk.CTkButton(
            login_actions,
            text="Criar conta",
            width=108,
            height=32,
            corner_radius=9,
            fg_color=APP_COLORS["surface_muted"],
            hover_color=APP_COLORS["surface_hover"],
            command=lambda: self._cloud_authenticate(create=True),
        ).pack(side="right")
        ctk.CTkButton(
            login_actions,
            text="Entrar",
            width=92,
            height=32,
            corner_radius=9,
            fg_color=APP_COLORS["primary"],
            hover_color=APP_COLORS["primary_hover"],
            command=lambda: self._cloud_authenticate(create=False),
        ).pack(side="right", padx=(0, 8))
        ctk.CTkButton(
            login_actions,
            text="Usar sem conta",
            width=126,
            height=32,
            corner_radius=9,
            fg_color="#312026",
            hover_color="#482B35",
            text_color="#FFB3C0",
            command=self._cloud_sign_out,
        ).pack(side="left")
        ctk.CTkButton(
            login_actions,
            text="Reenviar confirmação",
            width=154,
            height=32,
            corner_radius=9,
            fg_color=APP_COLORS["surface_muted"],
            hover_color=APP_COLORS["surface_hover"],
            command=self._cloud_resend_confirmation,
        ).pack(side="left", padx=(8, 0))

        recovery_card = ctk.CTkFrame(
            canvas,
            fg_color=APP_COLORS["surface"],
            corner_radius=16,
            border_width=1,
            border_color=APP_COLORS["border"],
        )
        recovery_card.pack(fill="x", padx=10, pady=8)
        ctk.CTkLabel(
            recovery_card,
            text="CHAVE DE RECUPERAÇÃO",
            text_color="#FBBF24",
            font=app_font(size=10, weight="bold"),
        ).pack(anchor="w", padx=14, pady=(12, 3))
        ctk.CTkLabel(
            recovery_card,
            text=(
                "Necessária somente no primeiro acesso de um novo PC. O servidor "
                "não consegue recuperar seu conteúdo sem ela."
            ),
            text_color=APP_COLORS["text_muted"],
            wraplength=630,
            justify="left",
            font=app_font(size=10),
        ).pack(anchor="w", padx=14)
        recovery_row = ctk.CTkFrame(recovery_card, fg_color="transparent")
        recovery_row.pack(fill="x", padx=14, pady=(8, 12))
        self.cloud_recovery_entry = ctk.CTkEntry(
            recovery_row,
            placeholder_text="XXXX-XXXX-XXXX-XXXX-XXXX-XXXX-XXXX-XXXX",
            height=34,
            fg_color=APP_COLORS["surface_muted"],
            border_color=APP_COLORS["border"],
        )
        self.cloud_recovery_entry.pack(side="left", fill="x", expand=True)
        ctk.CTkButton(
            recovery_row,
            text="Desbloquear",
            width=108,
            height=34,
            corner_radius=9,
            fg_color="#A16207",
            hover_color="#B7790A",
            command=self._cloud_unlock,
        ).pack(side="right", padx=(8, 0))

        sync_card = ctk.CTkFrame(
            canvas,
            fg_color=APP_COLORS["surface"],
            corner_radius=16,
            border_width=1,
            border_color=APP_COLORS["border"],
        )
        sync_card.pack(fill="x", padx=10, pady=8)
        sync_body = ctk.CTkFrame(sync_card, fg_color="transparent")
        sync_body.pack(fill="x", padx=14, pady=12)
        sync_text = ctk.CTkFrame(sync_body, fg_color="transparent")
        sync_text.pack(side="left", fill="x", expand=True)
        ctk.CTkLabel(
            sync_text,
            textvariable=self.cloud_account_text,
            text_color=APP_COLORS["text_strong"],
            font=app_font(size=12, weight="bold"),
        ).pack(anchor="w")
        ctk.CTkLabel(
            sync_text,
            textvariable=self.cloud_status_text,
            text_color=APP_COLORS["text_muted"],
            font=app_font(size=10),
        ).pack(anchor="w", pady=(3, 0))
        ctk.CTkLabel(
            sync_text,
            textvariable=self.cloud_last_sync_text,
            text_color=APP_COLORS["text_subtle"],
            font=app_font(size=9),
        ).pack(anchor="w", pady=(2, 0))
        ctk.CTkButton(
            sync_body,
            text="Sincronizar agora",
            width=132,
            height=36,
            corner_radius=10,
            fg_color=APP_COLORS["primary"],
            hover_color=APP_COLORS["primary_hover"],
            command=self._cloud_sync_now,
        ).pack(side="right")

        devices_header = ctk.CTkFrame(canvas, fg_color="transparent")
        devices_header.pack(fill="x", padx=10, pady=(10, 4))
        ctk.CTkLabel(
            devices_header,
            text="DISPOSITIVOS DA CONTA",
            text_color=APP_COLORS["text_subtle"],
            font=app_font(size=10, weight="bold"),
        ).pack(side="left")
        ctk.CTkButton(
            devices_header,
            text="Atualizar",
            width=80,
            height=28,
            corner_radius=8,
            fg_color=APP_COLORS["surface_muted"],
            hover_color=APP_COLORS["surface_hover"],
            command=self._cloud_load_devices,
        ).pack(side="right")
        self.cloud_devices_frame = ctk.CTkFrame(canvas, fg_color="transparent")
        self.cloud_devices_frame.pack(fill="x", padx=10, pady=(0, 12))
        self._refresh_cloud_view()

    def _device_label(self, device):
        return f"{device['index']}: {device['name']}"

    def _select_saved_microphone(self):
        saved_name = self.config.get("microphone_name", "")
        selected = None
        if saved_name:
            selected = next(
                (device for device in self.input_devices if device["name"] == saved_name),
                None,
            )
            if selected is None:
                self.microphone.set(f"Indisponível: {saved_name}")
                return
        if selected is None and self.input_devices:
            selected = self.input_devices[0]
        if selected:
            self.microphone.set(self._device_label(selected))
            if saved_name != selected["name"]:
                self.config.set("microphone_name", selected["name"])

    def _selected_device(self):
        selection = self.microphone.get()
        if not selection or not self.input_devices:
            raise RuntimeError("Selecione um microfone antes de gravar.")
        for device in self.input_devices:
            if self._device_label(device) == selection:
                return device
        raise RuntimeError(
            "O microfone selecionado não está disponível. Reconecte-o ou escolha outro microfone."
        )

    def _refresh_audio_devices(self, force=False):
        sd.stop()
        # Restarting PortAudio re-probes every audio driver, including Bluetooth
        # hands-free ones, which can switch a Bluetooth speaker to call mode. Only
        # restart it when Windows reports a different set of microphones.
        signature = capture_endpoint_signature()
        changed = signature is None or signature != getattr(self, "audio_endpoint_signature", None)
        terminate = getattr(sd, "_terminate", None)
        initialize = getattr(sd, "_initialize", None)
        if (force or changed) and callable(terminate) and callable(initialize):
            terminate()
            initialize()
        self.audio_endpoint_signature = signature
        if changed and getattr(self, "audio_endpoint_signature_seen", False):
            # A reconnected device may have taken over the Windows defaults.
            self._apply_windows_audio_defaults()
        self.audio_endpoint_signature_seen = True

        self.input_devices = self._get_input_devices()
        microphone_labels = [self._device_label(device) for device in self.input_devices]
        self.microphone.configure(
            values=microphone_labels or ["Nenhum microfone encontrado"]
        )
        self._select_saved_microphone()

    def _start_input_stream(self, device, callback=None):
        stream = sd.InputStream(
            samplerate=device["sample_rate"],
            device=device["index"],
            channels=1,
            dtype="float32",
            callback=callback or self._capture_audio,
        )
        try:
            stream.start()
        except Exception:
            try:
                stream.close()
            except Exception:
                pass
            raise
        return stream

    def _open_input_stream_with_recovery(self):
        # PortAudio caches indices: after hotplug an old index can successfully
        # open a different microphone (including a Bluetooth hands-free input).
        # Re-enumerate and resolve the saved name before opening any stream.
        self._refresh_audio_devices()
        device = self._selected_device()
        try:
            return device, self._start_input_stream(device)
        except sd.PortAudioError:
            self._refresh_audio_devices(force=True)
            device = self._selected_device()
            return device, self._start_input_stream(device)

    def _refresh_windows_device_options(self):
        for key, (control, flow) in getattr(self, "windows_device_controls", {}).items():
            names = audio_endpoint_names(flow)
            control.configure(values=[WINDOWS_DEVICE_UNCHANGED] + names)
            saved = self.config.get(key, "")
            if not saved:
                control.set(WINDOWS_DEVICE_UNCHANGED)
            elif saved in names:
                control.set(saved)
            else:
                control.set(f"Indisponível: {saved}")

    def _windows_device_changed(self, key, flow, label):
        if label.startswith("Indisponível: "):
            return
        name = "" if label == WINDOWS_DEVICE_UNCHANGED else label
        self.config.set(key, name)
        self._sync_after_local_change(
            f"Dispositivo padrão do Windows: {name}." if name else "O Ditado não altera mais esse dispositivo do Windows."
        )
        if name:
            self._apply_windows_audio_defaults()

    def _apply_windows_audio_defaults(self):
        """Keep the chosen speaker and microphone as Windows defaults, when present."""
        if self.recording or getattr(self.playback_mute, "active", False):
            return
        missing = []
        for key, flow in (("output_device_name", "render"), ("windows_microphone_name", "capture")):
            name = self.config.get(key, "")
            if not name:
                continue
            try:
                if not set_default_endpoint(flow, name):
                    missing.append(name)
            except Exception:
                missing.append(name)
        self._refresh_windows_device_options()
        if missing:
            self.status.set(f"Dispositivo indisponível: {', '.join(missing)}. O padrão do Windows foi mantido.")

    def _refresh_wake_from_config(self):
        self.wake_enabled.set(bool(self.config.get("wake_word_enabled", False)))
        assignment = self._wake_assignment()
        for action in ("dictation", "agent"):
            self.wake_words[action].set(self._wake_word_label(
                assignment[action] or self.config.get(f"wake_word_{action}", WAKE_WORD_OFF)
            ))
            entry = self.wake_phrase_entries.get(action)
            if entry is not None:
                entry.delete(0, "end")
                entry.insert(0, self.config.get(f"wake_phrase_{action}", ""))
        sensitivity = resolve_wake_sensitivity(self.config.get("wake_word_sensitivity"))
        self.wake_sensitivity.set(WAKE_SENSITIVITIES[sensitivity]["display_name"])
        if self.wake_engine is not None:
            self.wake_engine.set_sensitivity(sensitivity)
        if self.wake_enabled.get():
            self._load_wake_engine()
        else:
            self._stop_wake_listener()
        self._update_wake_status()
        self._refresh_tray_menu()

    def _microphone_changed(self, selected_label):
        try:
            device_index = int(selected_label.split(":", 1)[0])
            device = next(item for item in self.input_devices if item["index"] == device_index)
            self.config.set("microphone_name", device["name"])
            # The wake listener reopens on the newly fixed microphone.
            self._stop_wake_listener()
            self.wake_retry.succeeded()
            self._sync_after_local_change(f"Microfone fixado: {device['name']}.")
        except (ValueError, StopIteration):
            self.status.set("Não foi possível salvar o microfone selecionado.")

    def _wake_enabled_changed(self):
        enabled = bool(self.wake_enabled.get())
        self.config.set("wake_word_enabled", enabled)
        self.wake_retry.succeeded()
        if enabled:
            self._load_wake_engine()
        else:
            self._stop_wake_listener()
        self._update_wake_status()
        self._refresh_tray_menu()
        self._sync_after_local_change(
            "Ativação por voz ligada." if enabled else "Ativação por voz desligada."
        )

    def _toggle_wake_from_tray(self):
        self.wake_enabled.set(not self.wake_enabled.get())
        self._wake_enabled_changed()

    def _wake_phrase_settings(self):
        return {action: self.config.get(f"wake_phrase_{action}", "") for action in ("dictation", "agent")}

    def _wake_assignment(self):
        return resolve_wake_assignment(
            self.config.get("wake_word_dictation"), self.config.get("wake_word_agent"),
            self._wake_phrase_settings(),
        )

    @staticmethod
    def _wake_word_label(word):
        if word in WAKE_WORDS:
            return WAKE_WORDS[word]["display_name"]
        if word and str(word).startswith(WAKE_WORD_CUSTOM):
            return WAKE_WORD_CUSTOM_LABEL
        return WAKE_WORD_OFF_LABEL

    def _wake_signature(self):
        """What the listener must recognize: built-in words and typed phrases."""
        assignment = self._wake_assignment()
        phrases = custom_wake_phrases(assignment, self._wake_phrase_settings())
        return builtin_wake_words(assignment), tuple(sorted(phrases.items()))

    def _wake_word_changed(self, action):
        label = self.wake_words[action].get()
        if label == WAKE_WORD_CUSTOM_LABEL:
            word = WAKE_WORD_CUSTOM
        else:
            word = next((key for key, item in WAKE_WORDS.items()
                         if item["display_name"] == label), WAKE_WORD_OFF)
        other = "agent" if action == "dictation" else "dictation"
        assignment = self._wake_assignment()
        if word in WAKE_WORDS and assignment[other] == word:
            # One word per action: choosing the other action's word swaps them.
            swapped = assignment[action] if assignment[action] in WAKE_WORDS else WAKE_WORD_OFF
            self.config.set(f"wake_word_{other}", swapped)
            self.wake_words[other].set(self._wake_word_label(swapped))
        self.config.set(f"wake_word_{action}", word)
        if self.wake_enabled.get():
            self._load_wake_engine()
        self._update_wake_status()
        if word == WAKE_WORD_CUSTOM and self._wake_assignment()[action] is None:
            self.wake_phrase_entries[action].focus_set()
        else:
            self._sync_after_local_change("Palavra de ativação salva.")

    def _wake_phrase_changed(self, action):
        entry = self.wake_phrase_entries[action]
        clean, error = validate_wake_phrase(entry.get())
        saved = self.config.get(f"wake_phrase_{action}", "")
        if not clean:
            if saved:
                self.config.set(f"wake_phrase_{action}", "")
                self._load_wake_engine()
                self._sync_after_local_change("Frase personalizada removida.")
            self._update_wake_status()
            return
        other = "agent" if action == "dictation" else "dictation"
        if (error is None and self.config.get(f"wake_word_{other}") == WAKE_WORD_CUSTOM
                and normalize_phrase(clean) == normalize_phrase(self.config.get(f"wake_phrase_{other}", ""))):
            error = "Use frases diferentes para ditar e para o agente."
        if error:
            self.wake_status_text.set(error)
            return
        if clean == saved and self.config.get(f"wake_word_{action}") == WAKE_WORD_CUSTOM:
            return
        self.config.set(f"wake_phrase_{action}", clean)
        self.config.set(f"wake_word_{action}", WAKE_WORD_CUSTOM)
        self.wake_words[action].set(WAKE_WORD_CUSTOM_LABEL)
        if self.wake_enabled.get():
            self._load_wake_engine()
        self._update_wake_status()
        self._sync_after_local_change(f"Frase de ativação salva: “{clean}”.")

    def _wake_settings_changed(self, _value=None):
        sensitivity = next((key for key, item in WAKE_SENSITIVITIES.items()
                            if item["display_name"] == self.wake_sensitivity.get()),
                           resolve_wake_sensitivity(None))
        self.config.set("wake_word_sensitivity", sensitivity)
        if self.wake_engine is not None:
            self.wake_engine.set_sensitivity(sensitivity)
        self._update_wake_status()
        self._sync_after_local_change("Sensibilidade da ativação salva.")

    def _load_wake_engine(self):
        if self.wake_loading or self.closing or not self.wake_enabled.get():
            return
        signature = self._wake_signature()
        if not any(signature):
            self._stop_wake_listener()
            if self.wake_engine is not None:
                self.wake_engine.close()
            self.wake_engine, self.wake_engine_words = None, None
            self._update_wake_status()
            return
        if self.wake_engine is not None and self.wake_engine_words == signature:
            return
        self.wake_loading = True
        self._update_wake_status()
        threading.Thread(target=self._prepare_wake_engine, args=(signature,), daemon=True).start()

    def _prepare_wake_engine(self, signature):
        words = signature[0]
        detector = None
        try:
            if words:
                paths = ensure_models(WAKE_MODEL_DIR, words)
                detector = WakeWordDetector.from_files(paths, words)
        except Exception as error:
            self.events.put(("wake_engine_failed", f"Não foi possível preparar a ativação por voz: {error}"))
            return
        self.events.put(("wake_engine_ready", (signature, detector)))

    def _finish_wake_engine(self, payload):
        signature, detector = payload
        self.wake_loading = False
        self._stop_wake_listener()
        if self.wake_engine is not None:
            self.wake_engine.close()
        sensitivity = resolve_wake_sensitivity(self.config.get("wake_word_sensitivity"))

        def on_detect(trigger, _score):
            self.events.put(("wake_word", trigger))

        listeners = []
        if detector is not None:
            listeners.append(WakeWordEngine(detector, WAKE_SENSITIVITIES[sensitivity]["threshold"], on_detect))
        if signature[1]:
            listeners.append(PhraseSpotter(
                self._transcribe_wake_phrase, dict(signature[1]),
                PHRASE_SIMILARITY[sensitivity], on_detect,
            ))
        self.wake_engine = WakeListeners(listeners)
        self.wake_engine_words = signature
        if signature != self._wake_signature():
            self._load_wake_engine()
        self._update_wake_status()

    def _transcribe_wake_phrase(self, audio):
        """Transcribe a short utterance heard while idle, to compare with custom phrases."""
        model = self.model
        if model is None or self.recording or self.processing:
            return ""
        segments, _info = model.transcribe(
            audio,
            language=resolve_transcription_language(self.config.get("transcription_language", "auto")),
            beam_size=1,
            temperature=0,
            vad_filter=False,
            condition_on_previous_text=False,
            without_timestamps=True,
        )
        return " ".join(segment.text for segment in segments if segment.no_speech_prob < 0.6)

    def _fail_wake_engine(self, message):
        self.wake_loading = False
        self.wake_status_text.set(message + " Desligue e ligue a ativação para tentar de novo.")

    def _wake_audio(self, indata, _frames, _time_info, _status):
        engine = self.wake_engine
        if engine is not None:
            engine.feed(indata[:, 0], self.wake_stream_rate)

    def _start_wake_listener(self):
        try:
            # Recording re-enumerates PortAudio, so the listener only runs while idle.
            self._refresh_audio_devices()
            device = self._selected_device()
            self.wake_engine.reset()
            stream = self._start_input_stream(device, callback=self._wake_audio)
        except Exception as error:
            self.wake_retry.failed()
            self.wake_status_text.set(
                f"Microfone indisponível para a ativação por voz ({error}). Tentando de novo em instantes."
            )
            return
        self.wake_stream_rate = device["sample_rate"]
        self.wake_stream = stream
        self.wake_retry.succeeded()
        self._update_wake_status()

    def _stop_wake_listener(self):
        stream = getattr(self, "wake_stream", None)
        self.wake_stream = None
        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass
        engine = getattr(self, "wake_engine", None)
        if engine is not None:
            engine.reset()

    def _wake_listener_wanted(self):
        if not self.wake_enabled.get() or self.wake_engine is None or self.closing:
            return False
        if self.recording or self.processing:
            return False
        now = time.monotonic()
        if now - self.wake_lock_checked_at >= 1.0:
            self.wake_lock_checked_at = now
            locked = is_session_locked()
            if locked != self.wake_locked:
                self.wake_locked = locked
                self._update_wake_status()
        return not self.wake_locked

    def _update_wake_listener(self):
        if getattr(self, "wake_enabled", None) is None:
            return
        wanted = self._wake_listener_wanted()
        if wanted and self.wake_stream is None and self.wake_retry.ready():
            self._start_wake_listener()
        elif not wanted and self.wake_stream is not None:
            self._stop_wake_listener()
            self._update_wake_status()

    def _update_wake_status(self):
        assignment = self._wake_assignment()
        phrases = custom_wake_phrases(assignment, self._wake_phrase_settings())
        heard = []
        for action, purpose in (("dictation", "para ditar"), ("agent", "para o agente")):
            trigger = assignment[action]
            if trigger is not None:
                name = phrases.get(trigger) or WAKE_WORDS[trigger]["display_name"]
                heard.append(f"“{name}” {purpose}")
        missing_phrase = any(
            self.config.get(f"wake_word_{action}") == WAKE_WORD_CUSTOM and assignment[action] is None
            for action in ("dictation", "agent")
        )
        if not self.wake_enabled.get():
            message = "Desligada. O microfone só abre enquanto você grava."
        elif missing_phrase:
            message = "Digite a frase personalizada e pressione Enter para salvar."
        elif not heard:
            message = "Escolha uma palavra para ditar ou para o agente."
        elif self.wake_loading:
            message = "Preparando a palavra de ativação (download único de cerca de 3 MB na primeira vez)..."
        elif self.wake_engine is None:
            return
        elif self.wake_locked:
            message = "Pausada enquanto a tela está bloqueada."
        elif self.wake_stream is not None:
            message = f"Escutando {' e '.join(heard)}. Diga a palavra, espere o aviso e fale."
        elif self.recording or self.processing:
            message = "Pausada durante a gravação e o processamento."
        else:
            message = "Abrindo o microfone..."
        self.wake_status_text.set(message)

    def _start_wake_recording(self, word):
        if self.wake_stream is None or self.recording or self.processing:
            return
        action = wake_word_actions(self._wake_assignment()).get(word)
        if action is None:
            return
        self._stop_wake_listener()
        session_id = self._next_hotkey_session()
        if action == "agent":
            chat = self.agent_chat_window
            reusable = bool(chat and chat.is_open()
                            and self.agent_chat_profile_path == str(self.history.path))
            # An open chat keeps the conversation; closing it starts a new one.
            if reusable and chat.loading:
                self.status.set("Aguarde a resposta do agente antes de falar de novo.")
                self._update_wake_status()
                return
            target = self.desktop.basic_focus()
            if self._focus_is_ditado(target):
                if reusable:
                    chat.window.deiconify()
                    chat._focus_input()
                else:
                    self._open_new_agent_chat()
                    chat = self.agent_chat_window
                if chat and chat.is_open():
                    self._toggle_chat_recording(chat)
            else:
                # Record at once, but read the selection before the chat takes
                # focus so the copy reaches the user's app.
                self.start_recording("agent_chat")
                if self.recording and self.recording_mode == "agent_chat":
                    self._capture_wake_agent_selection(session_id, target)
            mode, title = "agent_chat", "Agente ouvindo..."
            color, state = "#E879F9", "agent_recording"
        else:
            self.start_recording("dictation")
            mode, title = "dictation", "Ouvindo..."
            color, state = "#A78BFA", "recording"
        if not (self.recording and self.recording_mode == mode):
            self._update_wake_status()
            return
        payload = ("wake", session_id)
        self.active_hotkey_session = payload
        self.wake_endpoint = (session_id, SpeechEndpoint(self.input_sample_rate))
        self.overlay.show(
            state,
            title,
            "Fale; eu paro quando você fizer uma pausa",
            color,
            action_label="Cancelar",
            on_action=lambda: self.events.put(("cancel", payload)),
        )
        self._update_wake_status()

    def _finish_wake_recording(self, payload):
        session_id, result = payload
        if self.active_hotkey_session != ("wake", session_id) or not self.recording:
            return
        pending = self.wake_agent_selection
        if pending is not None and pending["session"] == session_id:
            if result != "no_speech":
                # The chat opens once the selection is read; finish then.
                pending["stop"] = result
                return
            self.wake_agent_selection = None
            pending["cancel"].set()
        self.wake_endpoint = None
        chat = self.agent_chat_window if self.recording_mode == "agent_chat" else None
        if result == "no_speech":
            if chat:
                chat.set_recording(False)
            self._cancel_recording()
            self.status.set("Não ouvi nenhum pedido depois da palavra de ativação.")
        elif chat and chat.is_open():
            self._toggle_chat_recording(chat)
        else:
            self.stop_recording()

    @staticmethod
    def _focus_is_ditado(target):
        """True when a Ditado window has focus, or nothing does: no selection to read."""
        if not target.window:
            return True
        process_id = ctypes.c_ulong()
        ctypes.windll.user32.GetWindowThreadProcessId(target.window, ctypes.byref(process_id))
        return process_id.value == os.getpid()

    def _capture_wake_agent_selection(self, session_id, target):
        request = {"session": session_id, "cancel": threading.Event(), "stop": None}
        self.wake_agent_selection = request

        def capture():
            text, error = "", ""
            try:
                text, _snapshot = self.desktop.capture_selection(target, request["cancel"])
                if len(text) > 32000:
                    raise ValueError("A seleção está longa demais. Selecione um trecho menor para enviar ao agente.")
            except Exception as problem:
                text = ""
                error = str(problem) if isinstance(problem, ValueError) else ""
            self.events.put(("wake_agent_selection", (request, text, error)))

        threading.Thread(target=capture, daemon=True).start()
        self.root.after(4000, lambda: self._finish_wake_agent_selection((request, "", "")))

    def _finish_wake_agent_selection(self, payload):
        request, text, error = payload
        if self.wake_agent_selection is not request:
            return
        self.wake_agent_selection = None
        request["cancel"].set()
        if self.closing or not (self.recording and self.recording_mode == "agent_chat"):
            return
        chat = self.agent_chat_window
        if (chat and chat.is_open() and not chat.loading
                and self.agent_chat_profile_path == str(self.history.path)):
            chat.prefill(text)
            chat.window.deiconify()
            chat._focus_input()
        else:
            if chat and chat.is_open():
                # Detach first so closing it does not cancel this recording.
                self.agent_chat_window = None
                chat.close()
            chat = self._create_agent_chat(text)
        if error:
            chat.show_error(error)
        self.voice_chat_target = (self.agent_chat_entry_id, str(self.history.path))
        chat.set_recording(True)
        if request["stop"] is not None:
            self._finish_wake_recording((request["session"], request["stop"]))

    def _settings_changed(self):
        self.config.set("auto_paste", bool(self.auto_paste.get()))
        self.config.set("grammar_correction", bool(self.grammar_correction.get()))
        self.config.set(
            "capture_clipboard_history",
            bool(self.capture_clipboard_history.get()),
        )
        self.config.set(
            "mute_playback_while_recording",
            bool(self.mute_playback_while_recording.get()),
        )
        self._sync_after_local_change("Preferências salvas.")

    def _transcription_language_changed(self, selected_label):
        language_id = TRANSCRIPTION_LANGUAGE_IDS_BY_LABEL.get(selected_label)
        if language_id is None:
            language_id = "auto"
            self.transcription_language.set(
                TRANSCRIPTION_LANGUAGES[language_id]["display_name"]
            )
        self.config.set("transcription_language", language_id)
        if language_id == "auto":
            message = "O idioma será detectado automaticamente."
        else:
            message = f"Idioma fixado: {selected_label}."
        self._sync_after_local_change(message)

    def _transcription_profile_changed(self, selected_label):
        current_profile_id = self.config.get("transcription_profile", "balanced")
        current_profile = resolve_transcription_profile(current_profile_id)
        selected_profile_id = TRANSCRIPTION_PROFILE_IDS_BY_LABEL.get(selected_label)
        if selected_profile_id is None:
            self.transcription_profile.set(current_profile["display_name"])
            return
        if self.recording or self.processing:
            self.transcription_profile.set(current_profile["display_name"])
            self.status.set("Aguarde a transcrição atual antes de trocar o modo.")
            return
        if selected_profile_id == current_profile_id:
            return

        selected_profile = resolve_transcription_profile(selected_profile_id)
        self.config.set("transcription_profile", selected_profile_id)
        self.profile_description_text.set(selected_profile["description"])
        self.model_backend = (
            f"Preparando {selected_profile['backend_name']}..."
        )
        self.backend_text.set(self.model_backend)
        self.status.set("Preparando o modo de transcrição selecionado...")
        self.status_dot.configure(text_color="#9B87F5")
        self.ready_badge.configure(text="PREPARANDO", fg_color="#25232D")
        threading.Thread(
            target=self._reload_transcription_model,
            daemon=True,
        ).start()

    def _add_correction(self):
        wrong = self.wrong_entry.get()
        correct = self.correct_entry.get()
        if self.config.add_correction(wrong, correct):
            self.wrong_entry.delete(0, tk.END)
            self.correct_entry.delete(0, tk.END)
            self._rebuild_corrections()
            self._sync_corrections_after_change(
                "Correção adicionada ao dicionário."
            )
        else:
            self.status.set("Preencha a forma errada e a forma correta.")

    def _save_correction_gesture(self, value):
        if value not in CORRECTION_GESTURES:
            return
        self.config.set("quick_correction_gesture", value)
        self._sync_after_local_change("Gesto de correção salvo.", success_message="Gesto de correção salvo na nuvem.")

    def _on_quick_correction_gesture(self, x, y):
        # Called on the mouse hook: capture only metadata and enqueue; never block input.
        if (self.closing or self.recording or self.processing
                or self.quick_correction_request or self.quick_correction_active):
            return False
        target = self.desktop.basic_focus()
        if not self.desktop.target_at_point(target, x, y):
            return False
        request = (threading.Event(), str(self.history.path), (x, y), target)
        self.quick_correction_request = request
        self.events.put(("quick_correction_capture", request))
        return True

    def _capture_quick_correction(self, request):
        if self.quick_correction_request is not request:
            return
        def capture():
            text, hint, snapshot = "", "", request[3]
            try:
                text, snapshot = self.desktop.capture_selection(request[3], request[0], max_chars=2048)
                if not text:
                    hint = "Seleção indisponível neste aplicativo. Cole a forma errada abaixo."
            except Exception:
                hint = "Não consegui ler a seleção. Cole um trecho de até 2.048 caracteres."
            self.events.put(("quick_correction_ready", (request, text, hint, snapshot)))
        threading.Thread(target=capture, daemon=True).start()
        self.root.after(4000, lambda: self._finish_quick_correction(
            (request, "", "A seleção demorou para responder. Cole a forma errada abaixo.")))

    def _finish_quick_correction(self, payload):
        request, text, hint, *snapshots = payload
        if self.quick_correction_request is not request:
            return
        self.quick_correction_request = None
        request[0].set()
        if self.closing or request[1] != str(self.history.path):
            return
        self.quick_correction_active = True
        dialog = QuickCorrectionDialog(
            self.root, text, request[2],
            lambda wrong, correct: self._save_quick_correction(request[1], wrong, correct), hint,
            on_saved=lambda wrong, correct: self._apply_quick_correction(
                request[1], snapshots[0] if snapshots else request[3], text, wrong, correct))
        self.quick_correction_dialog = dialog
        def check_closed():
            if not dialog.is_open():
                self.quick_correction_active = False
            elif not self.closing:
                self.root.after(250, check_closed)
        check_closed()

    def _apply_quick_correction(self, profile, target, original, wrong, correct):
        if profile != str(self.history.path) or self.closing:
            return
        if getattr(self, "quick_replacement", None):
            self.quick_replacement[0].set()
        cancellation = threading.Event()
        request = (cancellation, profile)
        self.quick_replacement = request
        foreground = self.desktop.basic_focus().window
        def replace():
            applied = False
            try:
                if self.desktop.basic_focus().window == foreground:
                    # Sem seleção, localiza a forma errada no campo em foco.
                    selected = original or self.desktop.select_occurrence(target, wrong, cancellation)
                    fixed = apply_custom_corrections(selected, [{"wrong": wrong, "correct": correct}])
                    if fixed == selected:
                        # Preserva o espaço que o duplo clique inclui na seleção.
                        lead = selected[:len(selected) - len(selected.lstrip())]
                        fixed = lead + correct + selected[len(selected.rstrip()):]
                    applied = self.desktop.replace_selected_text(target, selected, fixed, cancellation)
            except Exception:
                pass
            self.events.put(("quick_correction_applied", (request, applied, correct)))
        threading.Thread(target=replace, daemon=True).start()

    def _finish_quick_correction_applied(self, payload):
        request, applied, correct = payload
        if (getattr(self, "quick_replacement", None) is not request
                or request[0].is_set() or request[1] != str(self.history.path) or self.closing):
            return
        self.quick_replacement = None
        if not applied:
            self._copy_to_clipboard(correct)
        self.result_notification.show_correction(applied)

    def _save_quick_correction(self, profile, wrong, correct):
        if profile != str(self.history.path):
            raise ValueError("A conta mudou. Feche e abra a correção novamente.")
        wrong, correct = wrong.strip(), correct.strip()
        if not wrong or not correct:
            raise ValueError("Preencha a forma errada e a grafia correta.")
        if max(len(wrong), len(correct)) > 2048:
            raise ValueError("Use até 2.048 caracteres em cada campo.")
        if wrong == correct:
            raise ValueError("As duas grafias são iguais.")
        existing = self.config.get("corrections", [])
        if len(existing) >= 200 and not any(item.get("wrong", "").casefold() == wrong.casefold() for item in existing):
            raise ValueError("O dicionário tem 200 correções. Remova uma antes de adicionar outra.")
        if not self.config.add_correction(wrong, correct):
            raise ValueError("Não foi possível salvar a correção.")
        self._rebuild_corrections()
        self._sync_corrections_after_change("Correção salva.")
        return self.status.get()

    def _remove_correction(self, wrong):
        self.config.remove_correction(wrong)
        self._rebuild_corrections()
        self._sync_corrections_after_change(
            "Correção removida do dicionário."
        )

    def _sync_corrections_after_change(self, local_message):
        return self._sync_after_local_change(
            local_message, success_message="Correções salvas na nuvem.",
        )

    def _sync_after_local_change(self, local_message, *, success_message="Alterações salvas na nuvem."):
        cloud_status = self.cloud.status()
        if not (
            cloud_status.get("configured")
            and cloud_status.get("signed_in")
        ):
            self.status.set(
                f"{local_message} Dados salvos neste PC; conecte a nuvem para sincronizar."
            )
            return False
        if self.cloud_task_in_progress:
            self.status.set(
                f"{local_message} Será enviada na próxima sincronização."
            )
            return False

        def operation():
            sync_result = self.cloud.sync_once()
            return {
                "message": success_message,
                "profile_changed": bool(sync_result.get("remote_changed")),
                "sync": sync_result,
            }

        self.status.set(f"{local_message} Enviando para a nuvem...")
        self._start_cloud_task(operation)
        return True

    def _rebuild_corrections(self):
        # Só cria/remove o que mudou: redesenhar 140 linhas travava a tela por segundos.
        corrections = self.config.get("corrections", [])
        keys = [(item.get("wrong", ""), item.get("correct", "")) for item in corrections]
        previous = getattr(self, "correction_rows", {})
        rows = {key: previous[key] for key in keys if key in previous}
        kept = set(rows.values())
        for child in self.corrections_frame.winfo_children():
            if child not in kept:
                child.destroy()
        self.correction_rows = rows
        if not corrections:
            ctk.CTkLabel(
                self.corrections_frame,
                text="Nenhuma correção personalizada ainda.",
                text_color="#777784",
            ).pack(pady=20)
            return
        below = None
        for key, item in zip(reversed(keys), reversed(corrections)):
            if key in rows:
                below = rows[key]
                continue
            row = ctk.CTkFrame(self.corrections_frame, fg_color="#1A1A21", corner_radius=11)
            row.pack(fill="x", pady=4, padx=4, **({"before": below} if below else {}))
            rows[key] = below = row
            ctk.CTkLabel(
                row,
                text=item.get("wrong", ""),
                text_color="#FFB5C1",
                anchor="w",
                width=190,
            ).pack(side="left", padx=(12, 4), pady=9)
            ctk.CTkLabel(row, text="→", text_color="#777784", width=26).pack(side="left")
            ctk.CTkLabel(
                row,
                text=item.get("correct", ""),
                text_color="#B9F6C9",
                anchor="w",
            ).pack(side="left", fill="x", expand=True, pady=9)
            ctk.CTkButton(
                row,
                text="Remover",
                width=72,
                height=28,
                corner_radius=8,
                fg_color="#302127",
                hover_color="#472B34",
                command=lambda wrong=item.get("wrong", ""): self._remove_correction(wrong),
            ).pack(side="right", padx=9)

    def _rules_status(self):
        total = len(self.config.get_rules())
        active = len(self.config.get_rules(enabled_only=True))
        if total == 0:
            return "Nenhuma regra permanente. Adicione preferências na aba Regras."
        if active == 1:
            return "1 regra permanente ativa."
        return f"{active} regras permanentes ativas de {total} cadastradas."

    def _save_rule(self):
        rule_id = self.config.save_rule(
            self.editing_rule_id,
            self.rule_name_entry.get(),
            self.rule_instructions_text.get("1.0", "end-1c"),
        )
        if not rule_id:
            self.status.set("Preencha o nome e as instruções da regra.")
            return
        was_editing = self.editing_rule_id is not None
        self._reset_rule_form()
        self._rebuild_rules()
        self._sync_after_local_change("Regra atualizada." if was_editing else "Regra criada e ativada.")

    def _reset_rule_form(self):
        self.editing_rule_id = None
        self.rule_form_title.configure(text="NOVA REGRA")
        self.rule_name_entry.delete(0, tk.END)
        self.rule_instructions_text.delete("1.0", tk.END)
        self.cancel_rule_button.pack_forget()

    def _edit_rule(self, rule_id):
        rule = next(
            (
                item
                for item in self.config.get_rules()
                if item.get("id") == rule_id
            ),
            None,
        )
        if not rule:
            return
        self._reset_rule_form()
        self.editing_rule_id = rule_id
        self.rule_form_title.configure(text="EDITANDO REGRA")
        self.rule_name_entry.insert(0, rule.get("name", ""))
        self.rule_instructions_text.insert("1.0", rule.get("instructions", ""))
        self.cancel_rule_button.pack(side="right", padx=(0, 8))
        self.status.set(f"Editando a regra {rule.get('name', '')}.")

    def _remove_rule(self, rule_id):
        self.config.remove_rule(rule_id)
        if self.editing_rule_id == rule_id:
            self._reset_rule_form()
        self._rebuild_rules()
        self._sync_after_local_change("Regra removida.")

    def _toggle_rule(self, rule_id, enabled):
        self.config.set_rule_enabled(rule_id, bool(enabled))
        self.rules_status_text.set(self._rules_status())
        self._sync_after_local_change("Regra ativada." if enabled else "Regra pausada.")

    def _rebuild_rules(self):
        for child in self.rules_frame.winfo_children():
            child.destroy()
        rules = self.config.get_rules()
        self.rules_status_text.set(self._rules_status())
        if not rules:
            empty = ctk.CTkFrame(
                self.rules_frame,
                fg_color="#15151B",
                corner_radius=14,
            )
            empty.pack(fill="x")
            ctk.CTkLabel(
                empty,
                text=(
                    "Exemplo: preserve o idioma do texto, exceto quando eu pedir "
                    "explicitamente uma tradução."
                ),
                text_color="#858592",
                wraplength=610,
                justify="left",
                font=app_font(size=11),
            ).pack(anchor="w", padx=14, pady=16)
            return

        for rule in rules:
            card = ctk.CTkFrame(
                self.rules_frame,
                fg_color="#17171D",
                corner_radius=14,
                border_width=1,
                border_color="#292933",
            )
            card.pack(fill="x", pady=5)
            header = ctk.CTkFrame(card, fg_color="transparent")
            header.pack(fill="x", padx=13, pady=(11, 4))
            ctk.CTkLabel(
                header,
                text=rule.get("name", "Regra"),
                text_color="#FFFFFF",
                font=app_font(size=13, weight="bold"),
            ).pack(side="left")
            enabled_variable = tk.BooleanVar(value=rule.get("enabled", True))
            ctk.CTkSwitch(
                header,
                text="Ativa",
                variable=enabled_variable,
                width=62,
                command=lambda rule_id=rule.get("id"), variable=enabled_variable: self._toggle_rule(
                    rule_id,
                    variable.get(),
                ),
            ).pack(side="right")
            ctk.CTkLabel(
                card,
                text=rule.get("instructions", ""),
                text_color="#B7B7C2",
                wraplength=610,
                justify="left",
                font=app_font(size=10),
            ).pack(anchor="w", padx=13)
            actions = ctk.CTkFrame(card, fg_color="transparent")
            actions.pack(fill="x", padx=10, pady=(7, 10))
            ctk.CTkButton(
                actions,
                text="Editar",
                width=66,
                height=28,
                corner_radius=8,
                fg_color="#2B2750",
                hover_color="#3A3464",
                command=lambda rule_id=rule.get("id"): self._edit_rule(rule_id),
            ).pack(side="right")
            ctk.CTkButton(
                actions,
                text="Remover",
                width=74,
                height=28,
                corner_radius=8,
                fg_color="#302127",
                hover_color="#472B34",
                command=lambda rule_id=rule.get("id"): self._remove_rule(rule_id),
            ).pack(side="right", padx=(0, 7))

    def _skills_status(self):
        total = len(self.config.get_skills())
        active = len(self.config.get_skills(enabled_only=True))
        if total == 0:
            return "Nenhuma skill criada. Adicione comportamentos na aba Skills."
        if active == 1:
            return "1 skill ativa para ativação por nome ou frase."
        return f"{active} skills ativas de {total} cadastradas."

    def _add_builtin_skills(self):
        try:
            added = self.config.add_builtin_skills()
        except (ValueError, OSError) as error:
            self.status.set(str(error))
            return
        self._rebuild_skills()
        if added:
            self._sync_after_local_change(f"{added} skills padrão adicionadas.")
        else:
            self.status.set("As skills padrão já estão no perfil. Suas versões foram preservadas.")

    def _save_skill(self):
        triggers = [
            item.strip()
            for item in self.skill_triggers_entry.get().replace(";", ",").split(",")
            if item.strip()
        ]
        examples = [
            item.strip()
            for item in self.skill_examples_text.get("1.0", "end-1c").splitlines()
            if item.strip()
        ]
        try:
            skill_id = self.config.save_skill(
                self.editing_skill_id,
                self.skill_name_entry.get(),
                self.skill_description_entry.get(),
                triggers,
                self.skill_instructions_text.get("1.0", "end-1c"),
                examples,
                kind=("modifier" if self.skill_kind_option.get() == "Estilo complementar" else "primary") if hasattr(self, "skill_kind_option") else None,
                output_mode=SKILL_OUTPUT_MODES.get(self.skill_output_option.get(), "auto") if hasattr(self, "skill_output_option") else None,
            )
        except ValueError as error:
            self.status.set(str(error))
            return
        if not skill_id:
            self.status.set("Preencha nome, quando usar e instruções da skill.")
            return
        was_editing = self.editing_skill_id is not None
        self._reset_skill_form()
        self._rebuild_skills()
        self._sync_after_local_change("Skill atualizada." if was_editing else "Skill criada e ativada.")

    def _reset_skill_form(self):
        self.editing_skill_id = None
        self.skill_form_title.configure(text="NOVA SKILL")
        self.skill_name_entry.delete(0, tk.END)
        self.skill_triggers_entry.delete(0, tk.END)
        self.skill_description_entry.delete(0, tk.END)
        self.skill_instructions_text.delete("1.0", tk.END)
        self.skill_examples_text.delete("1.0", tk.END)
        self.cancel_skill_button.pack_forget()
        self.skill_kind_option.set("Tarefa")
        self.skill_output_option.set("Automático")

    def _edit_skill(self, skill_id):
        skill = next(
            (
                item
                for item in self.config.get_skills()
                if item.get("id") == skill_id
            ),
            None,
        )
        if not skill:
            return
        self._reset_skill_form()
        self.editing_skill_id = skill_id
        self.skill_form_title.configure(text="EDITANDO SKILL")
        self.skill_name_entry.insert(0, skill.get("name", ""))
        self.skill_triggers_entry.insert(0, ", ".join(skill.get("triggers", [])))
        self.skill_description_entry.insert(0, skill.get("description", ""))
        self.skill_instructions_text.insert("1.0", skill.get("instructions", ""))
        self.skill_examples_text.insert("1.0", "\n".join(skill.get("examples", [])))
        self.skill_kind_option.set("Estilo complementar" if skill.get("kind") == "modifier" else "Tarefa")
        self.skill_output_option.set(next((label for label, mode in SKILL_OUTPUT_MODES.items() if mode == skill.get("output_mode")), "Automático"))
        self.cancel_skill_button.pack(side="right", padx=(0, 8))
        self.status.set(f"Editando a skill {skill.get('name', '')}.")

    def _remove_skill(self, skill_id):
        self.config.remove_skill(skill_id)
        if self.editing_skill_id == skill_id:
            self._reset_skill_form()
        self._rebuild_skills()
        self._sync_after_local_change("Skill removida.")

    def _toggle_skill(self, skill_id, enabled):
        self.config.set_skill_enabled(skill_id, bool(enabled))
        self.skills_status_text.set(self._skills_status())
        self._sync_after_local_change("Skill ativada." if enabled else "Skill pausada.")

    def _rebuild_skills(self):
        for child in self.skills_frame.winfo_children():
            child.destroy()
        skills = self.config.get_skills()
        self.skills_status_text.set(self._skills_status())
        if not skills:
            empty = ctk.CTkFrame(
                self.skills_frame,
                fg_color="#15151B",
                corner_radius=14,
            )
            empty.pack(fill="x")
            ctk.CTkLabel(
                empty,
                text="Sua primeira skill pode ensinar tom, formato ou um fluxo recorrente.",
                text_color="#858592",
                wraplength=610,
                justify="left",
                font=app_font(size=11),
            ).pack(anchor="w", padx=14, pady=16)
            return

        for skill in skills:
            card = ctk.CTkFrame(
                self.skills_frame,
                fg_color="#17171D",
                corner_radius=14,
                border_width=1,
                border_color="#292933",
            )
            card.pack(fill="x", pady=5)
            header = ctk.CTkFrame(card, fg_color="transparent")
            header.pack(fill="x", padx=13, pady=(11, 4))
            ctk.CTkLabel(
                header,
                text=skill.get("name", "Skill"),
                text_color="#FFFFFF",
                font=app_font(size=13, weight="bold"),
            ).pack(side="left")
            enabled_variable = tk.BooleanVar(value=skill.get("enabled", True))
            ctk.CTkSwitch(
                header,
                text="Ativa",
                variable=enabled_variable,
                width=62,
                command=lambda skill_id=skill.get("id"), variable=enabled_variable: self._toggle_skill(
                    skill_id,
                    variable.get(),
                ),
            ).pack(side="right")
            ctk.CTkLabel(
                card,
                text=skill.get("description", ""),
                text_color="#B7B7C2",
                wraplength=610,
                justify="left",
                font=app_font(size=10),
            ).pack(anchor="w", padx=13)
            triggers = ", ".join(skill.get("triggers", []))
            if triggers:
                ctk.CTkLabel(
                    card,
                    text=f"Ativação: {triggers}",
                    text_color="#A78BFA",
                    wraplength=610,
                    justify="left",
                    font=app_font(size=9),
                ).pack(anchor="w", padx=13, pady=(5, 0))
            actions = ctk.CTkFrame(card, fg_color="transparent")
            actions.pack(fill="x", padx=10, pady=(7, 10))
            ctk.CTkButton(
                actions,
                text="Editar",
                width=66,
                height=28,
                corner_radius=8,
                fg_color="#2B2750",
                hover_color="#3A3464",
                command=lambda skill_id=skill.get("id"): self._edit_skill(skill_id),
            ).pack(side="right")
            ctk.CTkButton(
                actions,
                text="Remover",
                width=74,
                height=28,
                corner_radius=8,
                fg_color="#302127",
                hover_color="#472B34",
                command=lambda skill_id=skill.get("id"): self._remove_skill(skill_id),
            ).pack(side="right", padx=(0, 7))

    def _refresh_cloud_view(self):
        cloud_status = self.cloud.status()
        backend = self.cloud_state.backend()
        if hasattr(self, "cloud_url_entry") and not self.cloud_url_entry.get():
            self.cloud_url_entry.insert(0, backend.get("url", ""))
        if hasattr(self, "cloud_key_entry") and not self.cloud_key_entry.get():
            self.cloud_key_entry.insert(0, backend.get("publishable_key", ""))

        accounts = cloud_status.get("accounts", [])
        self.cloud_account_ids_by_label = {}
        labels = []
        active_label = "Nenhuma conta ativa"
        for account in accounts:
            label = f"{account['email']} · {account['user_id'][:8]}"
            labels.append(label)
            self.cloud_account_ids_by_label[label] = account["user_id"]
            if account.get("active"):
                active_label = label
        menu_values = labels or ["Nenhuma conta salva"]
        if hasattr(self, "cloud_account_menu"):
            self.cloud_account_menu.configure(values=menu_values)
            self.cloud_account_menu.set(
                active_label if active_label in menu_values else menu_values[0]
            )

        if not cloud_status["configured"]:
            self.cloud_account_text.set("Nuvem ainda não configurada")
            self.cloud_status_text.set(
                "Informe o projeto Supabase dedicado ao Ditado Local."
            )
        elif not cloud_status["signed_in"]:
            self.cloud_account_text.set("Nenhuma conta conectada")
            self.cloud_status_text.set(
                "Entre, crie uma conta ou selecione uma conta salva neste PC."
            )
        else:
            self.cloud_account_text.set(cloud_status["email"])
            if cloud_status["has_local_key"]:
                pending = cloud_status.get("pending", 0)
                self.cloud_status_text.set(
                    "Sincronização automática ativa"
                    + (f" · {pending} alteração(ões) pendente(s)" if pending else "")
                )
            else:
                self.cloud_status_text.set(
                    "Digite a chave de recuperação para abrir os dados desta conta."
                )

        last_sync = cloud_status.get("last_sync", "")
        if last_sync:
            readable = last_sync.replace("T", " ").replace("+00:00", " UTC")
            self.cloud_last_sync_text.set(f"Última sincronização: {readable}")
        else:
            self.cloud_last_sync_text.set("Nunca sincronizado neste PC")

    def _save_cloud_backend(self):
        try:
            self.cloud.configure_backend(
                self.cloud_url_entry.get(),
                self.cloud_key_entry.get(),
            )
        except CloudError as error:
            self.cloud_status_text.set(str(error))
            return
        self.cloud_status_text.set("Conexão salva com proteção do Windows.")
        self.status.set("Projeto de nuvem configurado.")
        self._refresh_cloud_view()

    def _start_cloud_task(self, operation, *, automatic=False):
        if self.cloud_task_in_progress:
            if not automatic:
                self.cloud_status_text.set("Aguarde a operação atual terminar.")
            return
        self.cloud_task_in_progress = True
        if not automatic:
            self.cloud_status_text.set("Conectando com segurança...")

        def run():
            try:
                result = operation()
                self.events.put(
                    (
                        "cloud_result",
                        {
                            "result": result,
                            "automatic": automatic,
                        },
                    )
                )
            except RecoveryKeyRequired as error:
                self.events.put(
                    (
                        "cloud_recovery_required",
                        {
                            "message": str(error),
                            "automatic": automatic,
                        },
                    )
                )
            except (CloudError, OSError) as error:
                self.events.put(
                    (
                        "cloud_error",
                        {
                            "message": str(error),
                            "automatic": automatic,
                        },
                    )
                )

        threading.Thread(target=run, daemon=True).start()

    def _cloud_authenticate(self, create=False):
        email = self.cloud_email_entry.get().strip()
        password = self.cloud_password_entry.get()
        self.cloud_password_entry.delete(0, tk.END)

        def operation():
            auth_result = (
                self.cloud.sign_up(email, password)
                if create
                else self.cloud.sign_in(email, password)
            )
            if auth_result.get("confirmation_required"):
                return {
                    "message": (
                        "Conta criada. Confirme o e-mail e depois clique em Entrar. "
                        "Se não chegar, use Reenviar confirmação."
                    ),
                    "profile_changed": False,
                }
            sync_result = self.cloud.sync_once()
            return {
                "message": "Conta conectada e dados sincronizados.",
                "profile_changed": True,
                "sync": sync_result,
            }

        self._start_cloud_task(operation)

    def _cloud_resend_confirmation(self):
        email = self.cloud_email_entry.get().strip()

        def operation():
            self.cloud.resend_signup_confirmation(email)
            return {
                "message": (
                    "E-mail de confirmação reenviado. Verifique também spam e promoções."
                ),
                "profile_changed": False,
            }

        self._start_cloud_task(operation)

    def _cloud_sync_now(self):
        recovery_code = self.cloud_recovery_entry.get().strip() or None

        def operation():
            sync_result = self.cloud.sync_once(recovery_code=recovery_code)
            return {
                "message": "Sincronização concluída.",
                "profile_changed": bool(sync_result.get("remote_changed")),
                "sync": sync_result,
            }

        self._start_cloud_task(operation)

    def _cloud_unlock(self):
        if not self.cloud_recovery_entry.get().strip():
            self.cloud_status_text.set("Digite a chave de recuperação.")
            return
        self._cloud_sync_now()

    def _cloud_account_selected(self, label):
        user_id = self.cloud_account_ids_by_label.get(label)
        active = self.cloud_state.active_session()
        if not user_id or (active and active.get("user_id") == user_id):
            return

        def operation():
            self.cloud.switch_account(user_id)
            sync_result = self.cloud.sync_once()
            return {
                "message": "Conta trocada e dados sincronizados.",
                "profile_changed": True,
                "sync": sync_result,
            }

        self._start_cloud_task(operation)

    def _cloud_sign_out(self):
        def operation():
            self.cloud.sign_out(forget=False)
            return {
                "message": "Modo sem conta ativado. O perfil conectado foi preservado.",
                "profile_changed": True,
            }

        self._start_cloud_task(operation)

    def _cloud_auto_sync(self):
        if self.closing:
            return
        cloud_status = self.cloud.status()
        if (
            cloud_status["configured"]
            and cloud_status["signed_in"]
            and cloud_status["has_local_key"]
            and not self.cloud_task_in_progress
        ):
            self._start_cloud_task(
                lambda: {
                    "message": "Sincronização automática concluída.",
                    "profile_changed": self.cloud.sync_once().get(
                        "remote_changed",
                        False,
                    ),
                },
                automatic=True,
            )
        # Back off while the cloud keeps failing (offline, paused project), up to 10 min.
        failures = min(getattr(self, "cloud_auto_failures", 0), 5)
        self.root.after(min(CLOUD_AUTO_SYNC_MS * (2 ** failures), CLOUD_AUTO_SYNC_MAX_MS), self._cloud_auto_sync)

    def _cloud_load_devices(self):
        self._start_cloud_task(
            lambda: {
                "message": "Lista de dispositivos atualizada.",
                "devices": self.cloud.list_devices(),
            }
        )

    def _cloud_revoke_device(self, device_id):
        def operation():
            self.cloud.revoke_device(device_id)
            return {
                "message": "Dispositivo removido da conta.",
                "devices": self.cloud.list_devices(),
            }

        self._start_cloud_task(operation)

    def _refresh_after_cloud_profile_change(self):
        replacement = getattr(self, "quick_replacement", None)
        if replacement and replacement[1] != str(self.history.path):
            replacement[0].set()
        if hasattr(self, "correction_gesture_option"):
            self.correction_gesture_option.set(self.config.get("quick_correction_gesture", DEFAULT_CORRECTION_GESTURE))
        self._refresh_agent_identity()
        self._refresh_agent_shortcut()
        self.auto_paste.set(bool(self.config.get("auto_paste", True)))
        self.grammar_correction.set(bool(self.config.get("grammar_correction", True)))
        if hasattr(self, "fynd_default_agent"):
            self.fynd_default_agent.set(bool(self.config.get("fynd_default_agent", True)))
        self.capture_clipboard_history.set(
            bool(self.config.get("capture_clipboard_history", False))
        )
        self.mute_playback_while_recording.set(
            bool(self.config.get("mute_playback_while_recording", True))
        )
        language_id = self.config.get("transcription_language", "auto")
        language = TRANSCRIPTION_LANGUAGES.get(
            language_id,
            TRANSCRIPTION_LANGUAGES["auto"],
        )
        self.transcription_language.set(language["display_name"])
        self.history.limit = int(self.config.get("history_limit", 150))
        self._select_saved_microphone()
        self._refresh_wake_from_config()
        self._apply_windows_audio_defaults()
        self._rebuild_profile_views_when_visible()
        self.history_dirty = True
        if self.tabs.get() == "Histórico":
            self._rebuild_history()

    def _finish_cloud_result(self, payload):
        self.cloud_task_in_progress = False
        if payload.get("automatic"):
            self.cloud_auto_failures = 0
        result = payload.get("result") or {}
        if result.get("profile_changed"):
            self._refresh_after_cloud_profile_change()
        sync_result = result.get("sync") or {}
        recovery_code = sync_result.get("recovery_code")
        if recovery_code:
            self._show_recovery_code(recovery_code)
        if "devices" in result:
            self.cloud_devices = result["devices"]
            self._rebuild_cloud_devices()
        self._refresh_cloud_view()
        if not payload.get("automatic"):
            message = result.get("message", "Operação de nuvem concluída.")
            self.cloud_status_text.set(message)
            self.status.set(message)

    def _finish_cloud_error(self, payload, recovery_required=False):
        self.cloud_task_in_progress = False
        automatic = bool(payload.get("automatic"))
        if automatic:
            self.cloud_auto_failures = getattr(self, "cloud_auto_failures", 0) + 1
        # A failed automatic sync usually changed nothing; rebuilding every settings
        # view here froze the UI for seconds every 30 s while the cloud was offline.
        if not automatic or getattr(self.cloud, "last_attempt_changed_local", True):
            self._refresh_after_cloud_profile_change()
        self._refresh_cloud_view()
        message = payload.get("message", "A sincronização não pôde ser concluída.")
        if recovery_required or not payload.get("automatic"):
            self.cloud_status_text.set(message)
        if not payload.get("automatic"):
            self.status.set(message)

    def _show_recovery_code(self, recovery_code):
        window = ctk.CTkToplevel(self.root)
        window.title("Chave de recuperação")
        window.geometry("570x285")
        window.resizable(False, False)
        window.transient(self.root)
        window.grab_set()
        window.configure(fg_color=APP_COLORS["background"])
        ctk.CTkLabel(
            window,
            text="Salve esta chave agora",
            text_color=APP_COLORS["text_strong"],
            font=app_font(size=19, weight="bold"),
        ).pack(anchor="w", padx=24, pady=(24, 6))
        ctk.CTkLabel(
            window,
            text=(
                "Ela abre seus dados em outro PC. O Ditado Local e o Supabase não "
                "conseguem recuperá-la. Guarde-a em um gerenciador de senhas."
            ),
            text_color=APP_COLORS["text_muted"],
            wraplength=510,
            justify="left",
            font=app_font(size=11),
        ).pack(anchor="w", padx=24)
        code_entry = ctk.CTkEntry(
            window,
            height=42,
            fg_color=APP_COLORS["surface_muted"],
            border_color="#FBBF24",
            justify="center",
            font=app_font(size=13, weight="bold"),
        )
        code_entry.pack(fill="x", padx=24, pady=18)
        code_entry.insert(0, recovery_code)
        code_entry.configure(state="readonly")
        actions = ctk.CTkFrame(window, fg_color="transparent")
        actions.pack(fill="x", padx=24)

        def copy_code():
            self._copy_to_clipboard(recovery_code)
            self.cloud_status_text.set("Chave de recuperação copiada.")

        ctk.CTkButton(
            actions,
            text="Copiar chave",
            width=120,
            fg_color="#A16207",
            hover_color="#B7790A",
            command=copy_code,
        ).pack(side="left")
        ctk.CTkButton(
            actions,
            text="Já salvei",
            width=110,
            fg_color=APP_COLORS["primary"],
            hover_color=APP_COLORS["primary_hover"],
            command=window.destroy,
        ).pack(side="right")

    def _rebuild_cloud_devices(self):
        for child in self.cloud_devices_frame.winfo_children():
            child.destroy()
        if not self.cloud_devices:
            ctk.CTkLabel(
                self.cloud_devices_frame,
                text="Clique em Atualizar depois de entrar na conta.",
                text_color=APP_COLORS["text_subtle"],
                font=app_font(size=10),
            ).pack(anchor="w", pady=8)
            return
        current_device_id = self.cloud_state.data.get("device_id")
        for device in self.cloud_devices:
            row = ctk.CTkFrame(
                self.cloud_devices_frame,
                fg_color=APP_COLORS["surface"],
                corner_radius=12,
                border_width=1,
                border_color=APP_COLORS["border"],
            )
            row.pack(fill="x", pady=4)
            label = device.get("name", "Dispositivo")
            if device.get("device_id") == current_device_id:
                label += " · este PC"
            if device.get("revoked_at"):
                label += " · removido"
            ctk.CTkLabel(
                row,
                text=label,
                text_color=APP_COLORS["text"],
                font=app_font(size=10, weight="bold"),
            ).pack(side="left", padx=12, pady=9)
            if (
                device.get("device_id") != current_device_id
                and not device.get("revoked_at")
            ):
                ctk.CTkButton(
                    row,
                    text="Remover",
                    width=76,
                    height=28,
                    corner_radius=8,
                    fg_color="#312026",
                    hover_color="#482B35",
                    text_color="#FFB3C0",
                    command=lambda device_id=device.get("device_id"): self._cloud_revoke_device(
                        device_id
                    ),
                ).pack(side="right", padx=9, pady=6)

    def _is_left_agent_chord_physically_down(self):
        return all(
            ctypes.windll.user32.GetAsyncKeyState(virtual_key) & 0x8000
            for virtual_key in self.LEFT_AGENT_VIRTUAL_KEYS
        )

    def _is_ctrl_physically_down(self):
        try:
            return bool(ctypes.windll.user32.GetAsyncKeyState(0x11) & 0x8000)
        except Exception:
            return True

    def _get_hotkey_lock(self):
        hotkey_lock = getattr(self, "hotkey_lock", None)
        if hotkey_lock is None:
            hotkey_lock = threading.RLock()
            self.hotkey_lock = hotkey_lock
        return hotkey_lock

    def _cancel_agent_hotkey_for_secure_attention(self):
        with self._get_hotkey_lock():
            session_id = getattr(self, "agent_hotkey_session", None)
            if session_id is None:
                return
            self.agent_chord_active = False
            self.agent_hotkey_session = None
            cancelled_sessions = getattr(
                self,
                "cancelled_agent_hotkey_sessions",
                None,
            )
            if cancelled_sessions is None:
                cancelled_sessions = set()
                self.cancelled_agent_hotkey_sessions = cancelled_sessions
            cancelled_sessions.add(session_id)
            self.events.put(("cancel", ("agent", session_id)))

    def _next_hotkey_session(self):
        self.hotkey_session_counter = (
            getattr(self, "hotkey_session_counter", 0) + 1
        )
        return self.hotkey_session_counter

    def _on_key_press(self, key, injected=False):
        if injected:
            return
        self.keys_down.add(key)
        ctrl_down = bool(self.keys_down & self.CTRL_KEYS)
        left_agent_down = self.LEFT_AGENT_KEYS.issubset(self.keys_down)

        if key == pynput_keyboard.Key.delete and left_agent_down:
            self._cancel_agent_hotkey_for_secure_attention()
            return

        active_session = getattr(self, "active_hotkey_session", None)
        if key == pynput_keyboard.Key.esc and active_session and active_session[0] == "wake":
            self.events.put(("cancel", active_session))
            return

        shift_down = bool(self.keys_down & {pynput_keyboard.Key.shift, pynput_keyboard.Key.shift_l, pynput_keyboard.Key.shift_r})
        if key == pynput_keyboard.Key.space and ctrl_down and not self._is_ctrl_physically_down():
            # Games and fullscreen apps can swallow the Ctrl release; drop the stale state
            # so a plain Space never opens the microphone.
            self.keys_down -= self.CTRL_KEYS
            ctrl_down = False
        if key == pynput_keyboard.Key.space and ctrl_down and not shift_down:
            if not self.dictation_chord_active:
                session_id = self._next_hotkey_session()
                self.agent_chord_active = False
                self.agent_hotkey_session = None
                self.dictation_chord_active = True
                self.dictation_hotkey_session = session_id
                self.latest_dictation_hotkey_session = session_id
                self.events.put(("start", ("dictation", session_id)))
        elif (
            key in self.LEFT_AGENT_KEYS
            and left_agent_down
            and self._is_left_agent_chord_physically_down()
            and not self.agent_chord_active
            and not self.dictation_chord_active
        ):
            session_id = self._next_hotkey_session()
            self.agent_chord_active = True
            self.agent_hotkey_session = session_id
            self.events.put(("start", ("agent", session_id)))

    def _on_key_release(self, key, injected=False):
        if injected:
            return
        if self.dictation_chord_active and key == pynput_keyboard.Key.space:
            session_id = self.dictation_hotkey_session
            self.dictation_chord_active = False
            self.dictation_hotkey_session = None
            if session_id is not None:
                self.events.put(("stop", ("dictation", session_id)))
        if self.agent_chord_active and key in self.LEFT_AGENT_KEYS:
            session_id = self.agent_hotkey_session
            self.agent_chord_active = False
            self.agent_hotkey_session = None
            if session_id is not None:
                self.events.put(("stop", ("agent", session_id)))
        self.keys_down.discard(key)

    def start_recording(self, mode):
        if self.recording:
            if mode == "dictation" and self.recording_mode == "agent":
                self._switch_agent_recording_to_dictation()
            return
        if self.processing:
            return
        if mode in {"agent", "agent_chat"} and self.ollama_setup_in_progress:
            self.status.set("A configuração do modo Agente ainda está em andamento.")
            return
        if mode in {"agent", "agent_chat"} and self.ollama_setup_action:
            message = self.ollama_setup_message or (
                "O modo Agente precisa concluir a configuração do Ollama."
            )
            self._handle_agent_setup_required(
                (message, self.ollama_setup_action, True)
            )
            return
        try:
            self.target_window = ctypes.windll.user32.GetForegroundWindow()
            self.wake_endpoint = None
            self._stop_wake_listener()
            self.recording_mode = mode
            self.audio_chunks = []
            self.audio_capture_errors = 0
            self.current_level = 0.0
            self._begin_text_capture(mode)
            if bool(self.mute_playback_while_recording.get()):
                self.playback_mute.mute_for_recording()
            device, self.stream = self._open_input_stream_with_recovery()
            self.input_sample_rate = device["sample_rate"]
            self.recording = True

            if mode == "agent_chat":
                self.agent_selection_cancelled.set()
                self.selection_ready.set()
                self.status.set("Agente ouvindo... clique em Parar e enviar no chat.")
                self.status_dot.configure(text_color="#E879F9")
                self.ready_badge.configure(text="AGENTE", fg_color="#3C2045")
            elif mode == "agent":
                self.status.set("Modo agente: ouvindo sua instrução...")
                self.status_dot.configure(text_color="#E879F9")
                self.ready_badge.configure(text="AGENTE", fg_color="#3C2045")
                self.overlay.show(
                    "agent_recording",
                    "Agente ouvindo...",
                    "Capturando a seleção enquanto você fala",
                    "#E879F9",
                )
            else:
                self.status.set("Ouvindo sua voz...")
                self.status_dot.configure(text_color="#A78BFA")
                self.ready_badge.configure(text="OUVINDO", fg_color="#2D2347")
                self.overlay.show(
                    "recording",
                    "Ouvindo...",
                    "Solte Espaço para transcrever",
                    "#A78BFA",
                )
        except Exception as error:
            self.agent_selection_cancelled.set()
            self.recording = False
            stream = self.stream
            self.stream = None
            if stream is not None:
                try:
                    stream.stop()
                    stream.close()
                except Exception:
                    pass
            self.playback_mute.restore()
            self._show_error(f"Não foi possível acessar o microfone: {error}")

    def _switch_agent_recording_to_dictation(self):
        self.recording_mode = "dictation"
        self.agent_selection_cancelled.set()
        self.agent_selected_text = ""
        self.selection_ready.set()
        self.status.set("Ouvindo sua voz...")
        self.status_dot.configure(text_color="#A78BFA")
        self.ready_badge.configure(text="OUVINDO", fg_color="#2D2347")
        self.overlay.show(
            "recording",
            "Ouvindo...",
            "Solte Espaço para transcrever",
            "#A78BFA",
        )

    def _capture_audio(self, indata, _frames, _time_info, _status):
        if _status:
            self.audio_capture_errors = getattr(self, "audio_capture_errors", 0) + 1
        channel = indata[:, 0].copy()
        self.audio_chunks.append(channel)
        rms = float(np.sqrt(np.mean(np.square(channel)))) if channel.size else 0.0
        self.current_level = min(1.0, rms * 12.0)
        wake = getattr(self, "wake_endpoint", None)
        if wake is not None:
            session_id, endpoint = wake
            result = endpoint.feed(channel)
            if result:
                self.events.put(("wake_stop", (session_id, result)))

    def _begin_text_capture(self, mode):
        self.agent_selection_cancelled.set()
        self.agent_selection_cancelled = threading.Event()
        self.selection_ready = threading.Event()
        self.agent_selected_text = ""
        self.capture_error = ""
        self.paste_target = None
        if mode not in {"agent", "dictation"}:
            self.selection_ready.set()
            return
        target = self.desktop.basic_focus()
        callback = self._capture_selected_text if mode == "agent" else self._capture_paste_target
        threading.Thread(target=callback, args=(self.agent_selection_cancelled, self.selection_ready, target), daemon=True).start()

    def _capture_paste_target(self, cancellation, ready, target):
        try:
            snapshot = self.desktop.describe_focus(target)
            if not cancellation.is_set():
                self.paste_target = snapshot
        finally:
            ready.set()

    def _capture_selected_text(self, cancellation, ready, target):
        try:
            copied, snapshot = self.desktop.selected_text(target, cancellation)
            if not copied and not cancellation.is_set() and self.desktop.copy_native_selection(target):
                copied = self._read_clipboard_text()
                snapshot = self.desktop.describe_focus(target)
            if cancellation.is_set() or self.closing:
                return
            self.paste_target = snapshot
            if copied:
                if len(copied) > 32000:
                    raise ValueError("A seleção está longa demais. Use um trecho menor; nenhum texto foi cortado.")
                self.ignore_clipboard_until = time.monotonic() + 1.2
                pyperclip.copy(copied)
                self.agent_selected_text = copied
                self.history.add(copied, "selection")
                self.last_clipboard_text = copied
                self.history_dirty = True
                self.events.put(("selection_captured", cancellation))
            else:
                self.capture_error = NO_SELECTION_MESSAGE
        except Exception as error:
            if not cancellation.is_set():
                self.agent_selected_text = ""
                self.capture_error = str(error) if isinstance(error, ValueError) else "Não foi possível capturar a seleção nesse aplicativo."
        finally:
            ready.set()

    def stop_recording(self):
        if not self.recording:
            return
        self.active_hotkey_session = None
        self.wake_endpoint = None
        self.recording = False
        self.processing = True
        stream = self.stream
        self.stream = None
        try:
            stream.stop()
            stream.close()
            audio = np.concatenate(self.audio_chunks) if self.audio_chunks else np.array([], dtype=np.float32)
        except Exception as error:
            self.processing = False
            self._show_error(f"Não foi possível concluir a gravação: {error}")
            return
        finally:
            self.playback_mute.restore()
            try:
                self.root.after(500, self.playback_mute.reassert_defaults)
            except Exception:
                pass

        if len(audio) < self.input_sample_rate // 4:
            self.processing = False
            self._show_error("Gravação muito curta. Segure o atalho por mais tempo.")
            return

        if self.recording_mode == "agent":
            self.status.set("Entendendo sua instrução...")
            self.status_dot.configure(text_color="#F0A6FF")
            self.ready_badge.configure(text="AGINDO", fg_color="#3C2045")
            self.overlay.show(
                "agent_processing",
                "Entendendo o pedido...",
                "Aplicando sua instrução ao texto selecionado",
                "#E879F9",
            )
        else:
            profile = resolve_transcription_profile(
                self.config.get("transcription_profile", "balanced")
            )
            self.status.set("Transformando sua fala em texto...")
            self.status_dot.configure(text_color="#60A5FA")
            self.ready_badge.configure(text="PROCESSANDO", fg_color="#172B46")
            self.overlay.show(
                "processing",
                "Transcrevendo...",
                f"Usando {profile['backend_name']}",
                "#60A5FA",
            )
        threading.Thread(
            target=self._transcribe_and_process,
            args=(audio, self.recording_mode),
            daemon=True,
        ).start()

    def _cancel_recording(self):
        self.active_hotkey_session = None
        self.wake_endpoint = None
        if not self.recording:
            return
        chat = getattr(self, "agent_chat_window", None)
        if getattr(self, "recording_mode", None) == "agent_chat" and chat and chat.is_open():
            chat.set_recording(False)
        self.recording = False
        self.processing = False
        self.agent_selection_cancelled.set()
        self.selection_ready.set()
        self.agent_selected_text = ""
        stream = self.stream
        self.stream = None
        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass
        self.audio_chunks = []
        self.current_level = 0.0
        self.playback_mute.restore()
        try:
            self.root.after(500, self.playback_mute.reassert_defaults)
        except Exception:
            pass
        self.status.set("Pronto. Gravação cancelada.")
        self.status_dot.configure(text_color="#4ADE80")
        self.ready_badge.configure(text="PRONTO", fg_color="#173727")
        self.overlay.hide()

    def _resample_to_16khz(self, audio):
        if self.input_sample_rate == SAMPLE_RATE:
            return audio.astype(np.float32, copy=False)
        return soxr.resample(
            audio,
            self.input_sample_rate,
            SAMPLE_RATE,
            quality="HQ",
        ).astype(np.float32, copy=False)

    def _start_model_preload(self):
        if self.closing:
            return
        threading.Thread(target=self._preload_models, daemon=True).start()

    def _write_runtime_status(self, **changes):
        """Local operational evidence only; never write audio, text or prompts."""
        if not hasattr(self, "runtime_status_path"):
            return
        try:
            with self.runtime_status_lock:
                self.runtime_status.update(changes, updated_at=time.time())
                atomic_write_text(self.runtime_status_path, json.dumps(self.runtime_status, ensure_ascii=False, indent=2))
        except OSError:
            pass  # Diagnostics must not interrupt dictation.

    def _preload_models(self):
        try:
            self._ensure_whisper_model()
            silence = np.zeros(SAMPLE_RATE // 2, dtype=np.float32)
            warmup_language = (
                resolve_transcription_language(
                    self.config.get("transcription_language", "auto")
                )
                or "en"
            )
            segments, _ = self.model.transcribe(
                silence,
                language=warmup_language,
                beam_size=1,
            )
            list(segments)
            self.events.put(("status", "Whisper pronto. Preparando revisão local..."))
            self.events.put(("model_ready", None))
            self._write_runtime_status(ready=True, transcription_backend=self.model_backend)
        except Exception as error:
            self.events.put(("error", f"Não foi possível preparar o Whisper: {error}"))
            return

        last_agent_error = None
        for _attempt in range(15):
            try:
                self.ollama.warm_up()
                self.agent_backend = f"{self.ollama.model}  •  Ollama local  •  pronto"
                self._write_runtime_status(agent_model=self.ollama.model, agent_ready=True)
                self.events.put(("agent_ready", None))
                return
            except (OllamaUnavailableError, OllamaModelMissingError) as error:
                last_agent_error = error
                break
            except Exception as error:
                last_agent_error = error
                time.sleep(2)

        if isinstance(
            last_agent_error,
            (OllamaUnavailableError, OllamaModelMissingError),
        ):
            self.events.put(
                (
                    "agent_setup_required",
                    self._ollama_setup_payload(last_agent_error, False),
                )
            )
        else:
            self.agent_backend = f"Agente local indisponível: {last_agent_error}"
            self.events.put(
                (
                    "agent_setup_required",
                    (self.agent_backend, None, False),
                )
            )

    def _reload_transcription_model(self):
        try:
            self._ensure_whisper_model()
            silence = np.zeros(SAMPLE_RATE // 2, dtype=np.float32)
            warmup_language = (
                resolve_transcription_language(
                    self.config.get("transcription_language", "auto")
                )
                or "en"
            )
            segments, _ = self.model.transcribe(
                silence,
                language=warmup_language,
                beam_size=1,
            )
            list(segments)
            self.events.put(("model_ready", None))
        except Exception as error:
            self.events.put(("error", f"Não foi possível trocar o modo: {error}"))

    def _ensure_whisper_model(self):
        profile_id = self.config.get("transcription_profile", "balanced")
        profile = resolve_transcription_profile(profile_id)
        if self.model is not None and self.model_profile_id == profile_id:
            return
        with self.model_lock:
            profile_id = self.config.get("transcription_profile", "balanced")
            profile = resolve_transcription_profile(profile_id)
            if self.model is not None and self.model_profile_id == profile_id:
                return
            previous_model = self.model
            self.model = None
            self.model_profile_id = None
            if previous_model is not None:
                del previous_model
                gc.collect()
            gpu_error = "bibliotecas CUDA 12 e cuDNN 8 não encontradas"
            if is_cuda_runtime_available():
                try:
                    compute_type = self.config.get("transcription_compute_type", "float16")
                    if compute_type not in {"float16", "int8_float16"}:
                        compute_type = "float16"
                    self.model = WhisperModel(
                        profile["model"],
                        device="cuda",
                        compute_type=compute_type,
                        num_workers=1,
                    )
                    self.model_profile_id = profile_id
                    self.model_backend = (
                        f"{profile['backend_name']}  •  CUDA  •  GPU"
                    )
                    self._write_runtime_status(
                        transcription_model=profile["model"], device="cuda", compute_type=compute_type,
                        degraded=False,
                    )
                    return
                except Exception as error:
                    gpu_error = str(error)

            self.model = WhisperModel(
                "small",
                device="cpu",
                compute_type="int8",
                cpu_threads=min(8, os.cpu_count() or 4),
                num_workers=1,
            )
            self.model_profile_id = profile_id
            self.model_backend = (
                f"Whisper Small  •  CPU  •  GPU indisponível: {gpu_error}"
            )
            self._write_runtime_status(
                transcription_model="small", device="cpu", compute_type="int8",
                degraded=True, ready=False,
            )

    def _transcribe_and_process(self, audio, mode):
        started_at = time.perf_counter()
        try:
            self._ensure_whisper_model()
            corrections = self.config.get("corrections", [])
            vocabulary = self.config.get("transcription_vocabulary", [])
            resampled_audio = self._resample_to_16khz(audio)
            profile = resolve_transcription_profile(
                self.config.get("transcription_profile", "balanced")
            )
            transcription_language = resolve_transcription_language(
                self.config.get("transcription_language", "auto")
            )
            asr_started = time.perf_counter()
            segments, _info = self.model.transcribe(
                resampled_audio,
                language=transcription_language,
                beam_size=profile["beam_size"],
                temperature=0,
                vad_filter=True,
                vad_parameters={"min_silence_duration_ms": 250},
                condition_on_previous_text=False,
                initial_prompt=correction_prompt(corrections, vocabulary, transcription_language),
            )
            spoken_text = " ".join(segment.text.strip() for segment in segments).strip()
            asr_seconds = time.perf_counter() - asr_started
            spoken_text = apply_custom_corrections(spoken_text, corrections)
            spoken_text = normalize_prose_punctuation(spoken_text)
            if not spoken_text:
                raise RuntimeError("Não detectei fala. Verifique o microfone e tente novamente.")

            if mode == "agent_chat":
                self.events.put(("agent_chat_voice", (self.voice_chat_target, spoken_text)))
                return

            if mode == "agent":
                # A captura da seleção usa a área de transferência: copia o pedido
                # só depois dela, para não perder o prompt se o agente falhar.
                self.selection_ready.wait(timeout=2.0)
                self.events.put(("agent_prompt", spoken_text))
                fynd_request = self._fynd_request_for_agent(spoken_text)
                if fynd_request is not None:
                    self._run_fynd_from_hotkey(fynd_request, started_at)
                    return
                if looks_like_task_request(spoken_text):
                    # O Ollama não grava no Fynd: nada é colado nem enviado.
                    raise RuntimeError(LOCAL_TASK_NOTICE)
                if not self.selection_ready.wait(timeout=2.0):
                    self.agent_selection_cancelled.set()
                    raise RuntimeError("Solte as teclas do atalho e tente novamente.")
                if not self.agent_selected_text:
                    if self.capture_error and self.capture_error != NO_SELECTION_MESSAGE:
                        raise RuntimeError(self.capture_error)
                    # Sem seleção: conversa direta com o agente local, no mini chat.
                    self._run_free_agent_from_hotkey(spoken_text, corrections, started_at)
                    return
                rules = self.config.get_rules(enabled_only=True)
                skills = self.config.get_skills(enabled_only=True)
                selected_skills = select_voice_skills(spoken_text, skills)
                if selected_skills:
                    pipeline_subtitle = (
                        f"Skills ({len(selected_skills)}/4): "
                        + ", ".join(s.get("name", "ativa") for s in selected_skills)
                    )
                elif skills:
                    pipeline_subtitle = (
                        "Nenhuma skill ativada; aplicando sua instrução"
                    )
                else:
                    pipeline_subtitle = "Aplicando sua instrução localmente"
                self.events.put(
                    (
                        "pipeline_status",
                        (
                            "Agindo sobre a seleção...",
                            pipeline_subtitle,
                            "#E879F9",
                        ),
                    )
                )
                final_text, conversation = (
                    self.ollama.start_selected_text_conversation(
                        self.agent_selected_text,
                        spoken_text,
                        skills=skills,
                        rules=rules,
                        user_identity=self.config.get("user_identity", {}),
                    )
                )
                claim = self._resolve_local_claim(spoken_text, final_text, self.agent_selected_text)
                if claim and claim[0] == "fynd":
                    self._post_fynd_hotkey_reply(spoken_text.strip(), claim[1], started_at)
                    return
                if claim:
                    raise RuntimeError(claim[1])  # nada é colado
                final_text = apply_custom_corrections(final_text, corrections)
                final_text = normalize_prose_punctuation(
                    final_text, (conversation or {}).get("harness", {}).get("context", {}))
                if conversation:
                    conversation = dict(conversation)
                    conversation["messages"] = [
                        dict(message) for message in conversation["messages"]
                    ]
                    conversation["messages"][-1]["content"] = final_text
                    conversation = normalize_agent_conversation(conversation)
            else:
                conversation = None
                final_text = spoken_text
                if bool(self.config.get("grammar_correction", True)):
                    self.events.put(
                        (
                            "pipeline_status",
                            ("Revisando o texto...", "Corrigindo gramática sem mudar o sentido", "#60A5FA"),
                        )
                    )
                    try:
                        final_text = self.ollama.correct_grammar(
                            final_text, protected_terms=transcription_vocabulary(corrections, vocabulary)
                        )
                        final_text = apply_custom_corrections(final_text, corrections)
                    except Exception:
                        final_text = spoken_text
                final_text = normalize_prose_punctuation(final_text)

            elapsed = time.perf_counter() - started_at
            self._write_runtime_status(last_transcription={
                "mode": mode, "language": transcription_language,
                "audio_seconds": round(len(resampled_audio) / SAMPLE_RATE, 3),
                "asr_seconds": round(asr_seconds, 3), "total_seconds": round(elapsed, 3),
                "grammar_enabled": bool(self.config.get("grammar_correction", True)),
                "capture_errors": getattr(self, "audio_capture_errors", 0),
            })
            self.events.put(
                (
                    "finish",
                    (
                        final_text if mode == "agent" else final_text.strip(),
                        elapsed,
                        mode,
                        conversation,
                    ),
                )
            )
        except (OllamaUnavailableError, OllamaModelMissingError) as error:
            self.events.put(
                (
                    "agent_setup_required",
                    self._ollama_setup_payload(error, True),
                )
            )
        except Exception as error:
            self.events.put(("error", str(error)))

    def _classify_intent(self, text):
        """Classificador local de saída fechada: "fynd" ou "local"."""
        # A chamada pode terminar depois (aquece o modelo); a decisão espera só 1,5 s.
        return self.ollama.chat(CLASSIFIER_SYSTEM, "FRASE: " + text, timeout=30)

    def _resolve_local_claim(self, request, reply, selection=""):
        """O agente local disse que anotou, salvou ou vai lembrar: essa resposta
        nunca aparece. O pedido original vai ao Fynd; sem Fynd, avisa que nada foi salvo.

        Devolve None (resposta normal), ("fynd", FyndReply) ou ("notice", texto)."""
        writing = is_writing_request(request, selection)
        if not (claims_task_action(reply, writing)
                or (asks_task_details(reply) and is_task_request(request))):
            return None
        fynd = getattr(self, "fynd", None)
        if fynd is None or not fynd.is_connected():
            return ("notice", "Nada foi salvo. " + FYND_CONNECT_NOTICE)
        if not self._fynd_by_default():
            return ("notice", "Nada foi salvo. Para guardar no Fynd, comece o pedido com \"Fynd\".")
        try:
            return ("fynd", fynd.turn(request.strip()))
        except FyndError as error:
            return ("notice", "Nada foi salvo: " + str(error))
        except Exception:
            return ("notice", "Nada foi salvo: o Fynd não respondeu. Tente de novo.")

    def _post_fynd_hotkey_reply(self, request, reply, started_at):
        conversation = fynd_conversation(None, request, reply)
        self.events.put(("fynd_hotkey_reply", (
            None, conversation, reply.reply, time.perf_counter() - started_at, str(self.history.path))))

    def _run_free_agent_from_hotkey(self, spoken_text, corrections, started_at):
        self.events.put(("pipeline_status", (
            "Pensando...", "Sem seleção: conversa direta com o agente local", "#E879F9")))
        result, conversation = self.ollama.start_free_conversation(
            spoken_text,
            skills=self.config.get_skills(enabled_only=True),
            rules=self.config.get_rules(enabled_only=True),
            user_identity=self.config.get("user_identity", {}),
        )
        claim = self._resolve_local_claim(spoken_text, result)
        if claim and claim[0] == "fynd":
            self._post_fynd_hotkey_reply(spoken_text.strip(), claim[1], started_at)
            return
        if claim:
            result = claim[1]
        result = apply_custom_corrections(result, corrections)
        result = normalize_prose_punctuation(
            result, (conversation or {}).get("harness", {}).get("context", {}))
        result = guard_local_task_reply(spoken_text, result)
        conversation = dict(conversation)
        conversation["messages"] = [dict(message) for message in conversation["messages"]]
        conversation["messages"][-1]["content"] = result
        conversation = normalize_agent_conversation(conversation)
        if conversation is None:
            raise RuntimeError("A resposta não pôde ser preservada nesta conversa.")
        self.events.put(("free_hotkey_reply", (
            conversation, result, time.perf_counter() - started_at, str(self.history.path))))

    def _finish_free_hotkey_reply(self, payload):
        conversation, reply, elapsed, profile = payload
        self.processing = False
        self.status.set(f"O agente respondeu em {elapsed:.1f} s. A conversa está no mini chat.")
        self.backend_text.set(self.model_backend)
        self.status_dot.configure(text_color="#4ADE80")
        self.ready_badge.configure(text="PRONTO", fg_color="#173727")
        self.overlay.show("success", "Agente respondeu", short_summary(reply, 80), "#4ADE80")
        self.root.after(5000, self.overlay.hide)
        if profile != str(self.history.path):
            return
        saved_id = self.history.add(reply, "agent", conversation=conversation)
        self._open_agent_chat({"id": saved_id, "conversation": conversation})
        self.history_dirty = True

    def _fynd_by_default(self):
        config = getattr(self, "config", None)
        return bool(config.get("fynd_default_agent", True)) if config is not None else True

    def _fynd_request_for_agent(self, spoken_text):
        """Pedido do atalho do agente que vai ao Fynd, ou None (fica no agente local).

        O agente local é o padrão. Com o interruptor ligado, vai ao Fynd sem dizer
        "Fynd" só o pedido claramente de tarefa, reunião, lembrete ou agenda.
        Sem conta conectada, um pedido do Fynd não sai do computador.
        """
        fynd = getattr(self, "fynd", None)
        if fynd is None:
            return None
        by_default = self._fynd_by_default()
        chat = getattr(self, "agent_chat_window", None)
        chat_conversation = None
        if chat is not None and not chat.closed and is_fynd_conversation(chat.conversation):
            chat_conversation = chat.conversation
        called = strip_fynd_trigger(spoken_text)
        if called is None and chat_conversation is None and not by_default:
            return None
        selection_ready = self.selection_ready.wait(timeout=2.0)
        if not selection_ready:
            self.agent_selection_cancelled.set()
        selection = (self.agent_selected_text or "") if selection_ready else ""
        route = route_agent_request(spoken_text, selection, by_default, self._classify_intent)
        if route is None and chat_conversation is not None:
            # Conversa aberta com o Fynd: continua com a confirmação pedida por ele
            # e com respostas curtas ("sim", "desfaz", "muda pra 15h"). Sem o
            # interruptor, vale a regra antiga: tudo sem seleção continua no Fynd.
            follow_up = (awaiting_confirmation(chat_conversation)
                         or (is_fynd_follow_up(spoken_text) and not selection)
                         or (not by_default and not selection))
            if follow_up:
                route = {"text": spoken_text.strip(), "explicit": True}
        if route is None:
            return None
        if not fynd.is_connected():
            if route["explicit"] or route.get("task_like"):
                raise RuntimeError(FYND_CONNECT_NOTICE)
            return None
        return {
            "text": route["text"],
            "conversation": chat_conversation,
            "entry_id": self.agent_chat_entry_id if chat_conversation else None,
        }

    def _run_fynd_from_hotkey(self, request, started_at):
        self.events.put(("pipeline_status", (
            "Enviando ao Fynd...", "Só este pedido sai do computador, como texto", "#38BDF8")))
        reply = self.fynd.turn(request["text"])
        conversation = fynd_conversation(request["conversation"], request["text"], reply)
        self.events.put(("fynd_hotkey_reply", (
            request["entry_id"], conversation, reply.reply,
            time.perf_counter() - started_at, str(self.history.path))))

    def _finish_fynd_hotkey_reply(self, payload):
        entry_id, conversation, reply, elapsed, profile = payload
        self.processing = False
        self.status.set(f"O Fynd respondeu em {elapsed:.1f} s.")
        self.backend_text.set(self.model_backend)
        self.status_dot.configure(text_color="#4ADE80")
        self.ready_badge.configure(text="PRONTO", fg_color="#173727")
        task_url = latest_fynd_url(conversation)
        if task_url:
            self.overlay.show("success", "Fynd respondeu", short_summary(reply, 50), "#4ADE80",
                              action_label="Abrir no Fynd",
                              on_action=lambda: self._open_fynd_url(task_url))
            self.root.after(12000, self.overlay.hide)
        else:
            self.overlay.show("success", "Fynd respondeu", short_summary(reply, 80), "#4ADE80")
            self.root.after(5000, self.overlay.hide)
        if profile != str(self.history.path):
            return
        chat = self.agent_chat_window
        if (entry_id and chat and chat.is_open() and not chat.loading
                and self.agent_chat_entry_id == entry_id
                and self.history.update_conversation(entry_id, reply, conversation)):
            chat.show_reply(conversation)
        else:
            saved_id = self.history.add(reply, "agent", conversation=conversation)
            self._open_agent_chat({"id": saved_id, "conversation": conversation})
        self.history_dirty = True

    def _open_fynd_url(self, url=None):
        def run():
            try:
                open_in_fynd(url)
            except Exception:
                self.events.put(("status", "Não consegui abrir o Fynd."))
        threading.Thread(target=run, daemon=True).start()

    def _open_fynd_conversation(self, conversation):
        self._open_fynd_url(latest_fynd_url(conversation))

    def _fynd_text_for_chat(self, conversation, instruction):
        """Texto do mini chat que vai ao Fynd, None (segue para o Ollama) ou
        FYND_CONNECT_NOTICE quando o pedido é do Fynd e a conta não está conectada."""
        fynd = getattr(self, "fynd", None)
        if fynd is None:
            return None
        by_default = self._fynd_by_default()
        request = strip_fynd_trigger(instruction)
        if is_fynd_conversation(conversation):
            return request if request is not None else instruction.strip()
        if conversation is not None:
            # Conversa local: tarefa ou "Fynd" em qualquer posição passam ao Fynd.
            if request is not None:
                route = {"text": request, "explicit": True}
            elif by_default and route_agent_request(instruction, "", True) is not None:
                route = {"text": instruction.strip(), "explicit": True}
            else:
                return None
        else:
            # Seleção inserida no chat seguida do pedido falado: "Fynd, transforma isso em tarefa".
            head, _separator, tail = instruction.strip().rpartition("\n")
            if head.strip():
                route = route_agent_request(tail, head, by_default)
            else:
                route = route_agent_request(instruction, "", by_default)
            if route is None:
                return None
        if not fynd.is_connected():
            if route["explicit"] or route.get("task_like"):
                return FYND_CONNECT_NOTICE
            return None
        return route["text"]

    def _fynd_chat_turn_now(self, entry_id, conversation, text, profile_path):
        try:
            reply = self.fynd.turn(text)
            updated = fynd_conversation(conversation, text, reply)
            self.events.put(("agent_chat_reply", (entry_id, reply.reply, updated, profile_path)))
        except Exception as error:
            message = str(error) if isinstance(error, FyndError) else "O Fynd não respondeu. Tente de novo."
            self.events.put(("fynd_chat_error", (entry_id, message)))

    def _send_fynd_chat_turn(self, entry_id, conversation, text, profile_path):
        threading.Thread(target=lambda: self._fynd_chat_turn_now(entry_id, conversation, text, profile_path),
                         daemon=True).start()

    def _show_fynd_chat_error(self, payload):
        entry_id, message = payload
        self.status.set(message)
        chat = self.agent_chat_window
        if chat and self.agent_chat_entry_id == entry_id and chat.is_open():
            chat.show_error(message)

    def _finish_result(self, payload):
        text, elapsed, mode, conversation = payload
        self.processing = False
        source = "agent" if mode == "agent" else "transcription"
        saved_entry_id = self._copy_text(
            text,
            source,
            conversation=conversation,
        )
        self.status.set(f"Pronto em {elapsed:.1f} s. O resultado está copiado.")
        self.backend_text.set(self.model_backend)
        self.status_dot.configure(text_color="#4ADE80")
        self.ready_badge.configure(text="PRONTO", fg_color="#173727")
        has_chat_action = bool(
            mode == "agent"
            and conversation
            and saved_entry_id
        )
        if has_chat_action:
            self.overlay.show(
                "success",
                "Resultado pronto",
                "Clique para continuar por texto",
                "#4ADE80",
                action_label="Continuar no chat",
                on_action=self._open_latest_agent_chat,
            )
        else:
            self.overlay.show(
                "success",
                "Resultado pronto",
                f"Copiado em {elapsed:.1f} s",
                "#4ADE80",
            )

        should_paste = mode == "agent" or bool(
            self.config.get("auto_paste", True)
        )
        if should_paste:
            threading.Thread(target=self._deliver_result,
                             args=(text, mode, self.paste_target), daemon=True).start()
        else:
            self.result_notification.show(mode)
        hide_delay = 12000 if has_chat_action else 1200
        self.root.after(hide_delay, self.overlay.hide)

    def _copy_text(self, text, source, conversation=None):
        self._copy_to_clipboard(text)
        entry_id = self.history.add(
            text,
            source,
            conversation=conversation,
        )
        self.history_dirty = True
        return entry_id

    def _preserve_agent_prompt(self, text):
        """Copia o pedido falado ao agente; se o agente falhar, ele não se perde."""
        text = (text or "").strip()
        if not text:
            return
        try:
            self._copy_to_clipboard(text)
        except Exception:
            pass

    def _copy_to_clipboard(self, text):
        pyperclip.copy(text)
        self.last_clipboard_text = text
        self.ignore_clipboard_until = time.monotonic() + 0.8

    def _copy_latest_transcription(self):
        latest = self.history.latest_transcription()
        if not latest:
            self.status.set("Ainda não existe uma transcrição no histórico.")
            return
        self._copy_to_clipboard(latest)
        self.status.set("Última transcrição copiada novamente.")

    def _copy_history_item(self, text):
        self._copy_to_clipboard(text)
        self.status.set("Item do histórico copiado.")

    def _clear_history(self):
        self.history.clear()
        self.history_dirty = True
        self.status.set("Histórico local apagado.")
        self._rebuild_history()

    def _read_clipboard_text(self):
        try:
            value = pyperclip.paste()
            return value if isinstance(value, str) else ""
        except Exception:
            return ""

    def _poll_clipboard(self):
        if self.closing:
            return
        current = self._read_clipboard_text()
        if not bool(self.capture_clipboard_history.get()):
            self.last_clipboard_text = current
            self.root.after(450, self._poll_clipboard)
            return
        if (
            current
            and current != self.last_clipboard_text
            and time.monotonic() >= self.ignore_clipboard_until
        ):
            self.last_clipboard_text = current
            self.history.add(current, "clipboard")
            self.history_dirty = True
        self.root.after(450, self._poll_clipboard)

    def _main_window_visible(self):
        try:
            return self.root.state() in {"normal", "zoomed"}
        except Exception:
            return True

    def _rebuild_profile_views_when_visible(self):
        """Rebuilding these CTk lists takes seconds; do it only when someone can see them."""
        if self._main_window_visible():
            self.profile_views_dirty = False
            self._rebuild_corrections()
            self._rebuild_rules()
            self._rebuild_skills()
        else:
            self.profile_views_dirty = True

    def _refresh_lazy_views(self):
        if self.closing:
            return
        if getattr(self, "profile_views_dirty", False) and self._main_window_visible():
            self._rebuild_profile_views_when_visible()
        if self.history_dirty and self.tabs.get() == "Histórico":
            self._rebuild_history()
        self.root.after(700, self._refresh_lazy_views)

    def _rebuild_history(self):
        self.history_dirty = False
        for child in self.history_frame.winfo_children():
            child.destroy()
        entries = self.history.all()
        if not entries:
            ctk.CTkLabel(
                self.history_frame,
                text="O histórico está vazio. Tudo que você copiar aparecerá aqui.",
                text_color=APP_COLORS["text_subtle"],
                font=app_font(11),
            ).pack(pady=24)
            return
        source_names = {
            "transcription": "Transcrição",
            "agent": "Agente",
            "clipboard": "Copiado",
            "selection": "Seleção",
        }
        for entry in entries:
            card = ctk.CTkFrame(
                self.history_frame,
                fg_color=APP_COLORS["surface"],
                corner_radius=14,
                border_width=1,
                border_color=APP_COLORS["border"],
            )
            card.pack(fill="x", pady=5, padx=4)
            body = ctk.CTkFrame(card, fg_color="transparent")
            body.pack(side="left", fill="both", expand=True, padx=12, pady=9)
            metadata = f"{source_names.get(entry.get('source'), 'Copiado')}  •  {entry.get('timestamp', '').replace('T', ' ')}"
            ctk.CTkLabel(
                body,
                text=metadata,
                text_color=(
                    APP_COLORS["primary"]
                    if entry.get("source") == "agent"
                    else APP_COLORS["text_subtle"]
                ),
                font=app_font(size=9),
            ).pack(anchor="w")
            text = entry.get("text", "")
            preview = text if len(text) <= 280 else text[:277] + "..."
            ctk.CTkLabel(
                body,
                text=preview,
                text_color=APP_COLORS["text"],
                wraplength=520,
                justify="left",
                anchor="w",
                font=app_font(size=10),
            ).pack(anchor="w", pady=(4, 0))
            actions = ctk.CTkFrame(card, fg_color="transparent")
            actions.pack(side="right", padx=10, pady=9)
            if can_continue_agent_conversation(entry):
                ctk.CTkButton(
                    actions,
                    text="Continuar",
                    width=88,
                    height=30,
                    corner_radius=9,
                    fg_color=APP_COLORS["accent"],
                    hover_color=APP_COLORS["accent_hover"],
                    text_color=APP_COLORS["text_strong"],
                    font=app_font(10, "bold"),
                    command=lambda entry=entry: self._open_agent_chat(entry),
                ).pack(pady=(0, 6))
            ctk.CTkButton(
                actions,
                text="Copiar",
                width=70,
                height=30,
                corner_radius=9,
                fg_color=APP_COLORS["surface_muted"],
                hover_color=APP_COLORS["surface_hover"],
                border_width=1,
                border_color=APP_COLORS["border"],
                text_color=APP_COLORS["text"],
                font=app_font(10, "bold"),
                command=lambda text=text: self._copy_history_item(text),
            ).pack()

    def _open_agent_chat(self, entry):
        conversation = normalize_agent_conversation(entry.get("conversation"))
        entry_id = entry.get("id")
        if conversation is None or not isinstance(entry_id, str):
            self.status.set(
                "Esta resposta antiga não guardou o contexto necessário para continuar."
            )
            return
        if self.agent_chat_window and self.agent_chat_window.is_open():
            self.agent_chat_window.close()
        self.agent_chat_entry_id = entry_id
        self.agent_chat_profile_path = str(self.history.path)
        chat = AgentChatWindow(
            self.root,
            conversation,
            on_send=lambda instruction: self._send_from_agent_chat(chat, instruction),
            on_copy=self._copy_agent_chat_response,
            on_voice=lambda: self._toggle_chat_recording(chat),
            on_close=lambda: self._close_chat_recording(chat),
            on_open_fynd=self._open_fynd_conversation,
        )
        self.agent_chat_window = chat

    def _request_agent_chat_prefill(self, target=None):
        if self.recording or self.processing:
            self.status.set("Aguarde a gravação ou processamento atual para abrir o chat.")
            return
        current = self.agent_chat_window
        if current and current.is_open() and current.loading:
            current._focus_input()
            self.status.set("Aguarde a resposta atual antes de inserir outra seleção.")
            return
        if getattr(self, "chat_prefill_request", None):
            return
        cancellation = threading.Event()
        profile = str(self.history.path)
        request = (cancellation, profile)
        self.chat_prefill_request = request
        target = target or self.desktop.basic_focus()

        def capture():
            text, error = "", ""
            try:
                text, _snapshot = self.desktop.capture_selection(target, cancellation)
                if len(text) > 32000:
                    raise ValueError("A seleção está longa demais. Selecione um trecho menor para editar no chat.")
            except Exception as problem:
                text = ""
                error = str(problem) if isinstance(problem, ValueError) else "Não consegui ler a seleção. Você pode colar o texto no campo abaixo."
            self.events.put(("agent_chat_prefill_ready", (request, text, error)))

        threading.Thread(target=capture, daemon=True).start()
        self.root.after(4000, lambda: self._expire_agent_chat_prefill(request))

    def _expire_agent_chat_prefill(self, request):
        if getattr(self, "chat_prefill_request", None) is request:
            request[0].set()
            self._finish_agent_chat_prefill((request, "", "A seleção demorou para responder. Cole o texto aqui para continuar."))

    def _finish_agent_chat_prefill(self, payload):
        request, text, error = payload
        if getattr(self, "chat_prefill_request", None) is not request:
            return
        self.chat_prefill_request = None
        if self.closing or request[1] != str(self.history.path):
            return
        if self.recording or self.processing or (self.agent_chat_window and self.agent_chat_window.is_open() and self.agent_chat_window.loading):
            self.status.set("Aguarde a operação atual e use o atalho novamente para inserir a seleção.")
            return
        self._open_new_agent_chat(initial_text=text)
        if error and self.agent_chat_window and self.agent_chat_window.is_open():
            self.agent_chat_window.show_error(error)

    def _open_new_agent_chat(self, initial_text=""):
        if self.recording or self.processing:
            self.status.set("Aguarde a gravação ou processamento atual para abrir uma nova conversa.")
            return
        current = self.agent_chat_window
        if current and current.is_open():
            # Repeated shortcut focuses a draft or busy window without discarding it.
            if self.agent_chat_profile_path == str(self.history.path) and (current.loading or current.conversation is None or current.input.get("1.0", "end-1c").strip()):
                if initial_text:
                    current.prefill(initial_text)
                current._focus_input()
                return
            current.close()
        self._create_agent_chat(initial_text)

    def _create_agent_chat(self, initial_text=""):
        self.agent_chat_entry_id = "draft:" + str(uuid.uuid4())
        self.agent_chat_profile_path = str(self.history.path)
        chat = AgentChatWindow(
            self.root, None,
            on_send=lambda instruction: self._send_from_agent_chat(chat, instruction),
            on_copy=self._copy_agent_chat_response,
            on_voice=lambda: self._toggle_chat_recording(chat),
            on_close=lambda: self._close_chat_recording(chat),
            on_open_fynd=self._open_fynd_conversation,
        )
        self.agent_chat_window = chat
        if initial_text:
            chat.prefill(initial_text)
        return chat

    def _send_from_agent_chat(self, chat, instruction):
        if self.agent_chat_window is not chat or not chat.is_open():
            return
        if self.agent_chat_profile_path != str(self.history.path):
            chat.show_error("A conta mudou. Abra uma nova conversa para continuar.")
            return
        self._send_agent_chat_follow_up(self.agent_chat_entry_id, chat.conversation, instruction,
                                       attachment_paths=list(chat.attachment_paths))

    def _toggle_chat_recording(self, chat):
        if self.agent_chat_window is not chat or not chat.is_open() or chat.loading:
            return
        if self.agent_chat_profile_path != str(self.history.path):
            chat.show_error("A conta mudou. Abra uma nova conversa para continuar.")
            return
        if self.recording:
            if self.recording_mode == "agent_chat":
                chat.set_recording(False)
                self.stop_recording()
                if self.processing:
                    chat.set_loading(True)
            return
        if self.processing:
            chat.show_error("Aguarde o processamento atual antes de falar.")
            return
        self.voice_chat_target = (self.agent_chat_entry_id, str(self.history.path))
        self.start_recording("agent_chat")
        chat.set_recording(self.recording and self.recording_mode == "agent_chat")

    def _close_chat_recording(self, chat):
        if self.agent_chat_window is chat and self.recording and self.recording_mode == "agent_chat":
            self._cancel_recording()

    def _finish_chat_voice(self, payload):
        target, text = payload
        self._preserve_agent_prompt(text)
        self.processing = False
        self.overlay.hide()
        chat = self.agent_chat_window
        if (target != (self.agent_chat_entry_id, str(self.history.path))
                or not chat or not chat.is_open()):
            return
        chat.set_loading(False)
        chat.submit_voice(text)

    def _open_latest_agent_chat(self):
        entry = self.history.latest_agent_conversation()
        if not can_continue_agent_conversation(entry):
            self._open_new_agent_chat()
            return
        self._open_agent_chat(entry)

    def _send_agent_chat_follow_up(self, entry_id, conversation, instruction, attachment_paths=None):
        profile_path = str(self.history.path)
        fynd_text = self._fynd_text_for_chat(conversation, instruction)
        if fynd_text == FYND_CONNECT_NOTICE:
            self.events.put(("agent_chat_error", (entry_id, FYND_CONNECT_NOTICE)))
            return
        if fynd_text is not None:
            self._send_fynd_chat_turn(entry_id, conversation, fynd_text, profile_path)
            return
        if looks_like_task_request(instruction):
            # Pedido de tarefa sem "Fynd": fica no computador e não passa pelo Ollama,
            # que poderia responder "anotado" sem gravar nada.
            updated = normalize_agent_conversation(
                local_task_notice_conversation(conversation, instruction.strip()))
            if updated is not None:
                self.events.put(("agent_chat_reply",
                                 (entry_id, LOCAL_TASK_NOTICE, updated, profile_path)))
                return
        options = dict(skills=self.config.get_skills(enabled_only=True),
                       rules=self.config.get_rules(enabled_only=True),
                       user_identity=self.config.get("user_identity", {}))
        corrections = self.config.get("corrections", [])
        def run_follow_up():
            try:
                if (conversation is None or not is_fynd_conversation(conversation)) \
                        and self._fynd_by_default() and needs_intent_check(instruction) \
                        and getattr(self, "fynd", None) is not None and self.fynd.is_connected() \
                        and route_agent_request(instruction, "", True, self._classify_intent) is not None:
                    self._fynd_chat_turn_now(entry_id, conversation, instruction.strip(), profile_path)
                    return
                if attachment_paths:
                    from ditado_attachments import read_attachment, normalize_attachments
                    options["attachments"] = normalize_attachments([read_attachment(p) for p in attachment_paths])
                if conversation is None:
                    result, updated = self.ollama.start_free_conversation(instruction, **options)
                else:
                    result, updated = self.ollama.continue_selected_text_conversation(conversation, instruction, **options)
                claim = self._resolve_local_claim(instruction, result)
                if claim and claim[0] == "fynd":
                    rerouted = fynd_conversation(None, instruction.strip(), claim[1])
                    self.events.put(("agent_chat_reply", (entry_id, claim[1].reply, rerouted, profile_path)))
                    return
                if claim:
                    result = claim[1]
                result = apply_custom_corrections(
                    result,
                    corrections,
                )
                result = normalize_prose_punctuation(
                    result, updated.get("harness", {}).get("context", {}))
                result = guard_local_task_reply(instruction, result)
                updated = dict(updated)
                updated["messages"] = [
                    dict(message) for message in updated["messages"]
                ]
                updated["messages"][-1]["content"] = result
                updated = normalize_agent_conversation(updated)
                if updated is None:
                    raise RuntimeError(
                        "A resposta não pôde ser preservada nesta conversa."
                    )
                self.events.put(
                    (
                        "agent_chat_reply",
                        (entry_id, result, updated, profile_path),
                    )
                )
            except (OllamaUnavailableError, OllamaModelMissingError) as error:
                self.events.put(
                    (
                        "agent_chat_error",
                        (entry_id, str(error)),
                    )
                )
                self.events.put(
                    (
                        "agent_setup_required",
                        self._ollama_setup_payload(error, True),
                    )
                )
            except Exception as error:
                self.events.put(
                    (
                        "agent_chat_error",
                        (entry_id, str(error)),
                    )
                )

        threading.Thread(target=run_follow_up, daemon=True).start()

    def _finish_agent_chat_reply(self, payload):
        entry_id, result, conversation, *profile = payload
        if profile and profile[0] != str(self.history.path):
            return
        if entry_id.startswith("draft:") and conversation.get("kind") in ("free", "fynd"):
            saved_id = self.history.add(result, "agent", conversation=conversation)
            if self.agent_chat_entry_id == entry_id:
                self.agent_chat_entry_id = saved_id
            entry_id = saved_id
        elif not self.history.update_conversation(
            entry_id,
            result,
            conversation,
        ):
            if (
                self.agent_chat_window
                and self.agent_chat_entry_id == entry_id
                and self.agent_chat_window.is_open()
            ):
                self.agent_chat_window.show_error(
                    "A resposta chegou, mas a conversa não pôde ser salva."
                )
            return
        self.history_dirty = True
        self.status.set(
            "O Fynd respondeu no mini chat." if is_fynd_conversation(conversation) else
            "O agente respondeu. Revise no mini chat e copie quando estiver satisfeito."
        )
        if (
            self.agent_chat_window
            and self.agent_chat_entry_id == entry_id
            and self.agent_chat_window.is_open()
        ):
            self.agent_chat_window.show_reply(conversation)
        if self.tabs.get() == "Histórico":
            self._rebuild_history()

    def _show_agent_chat_error(self, payload):
        entry_id, message = payload
        ollama_messages = (
            "O Ollama está funcionando, mas o modelo ",
            "O modo Agente precisa do Ollama",
        )
        safe_messages = (
            "O agente não conseguiu cumprir o formato ou preservar os dados. Tente reformular o pedido; o resultado não foi colado.",
            "O Ollama demorou demais para responder. Tente novamente.",
            "O modelo local não retornou texto.",
            "A resposta atingiu o limite do modelo. Peça um resultado menor; o texto incompleto não foi colado.",
            "O contexto está longo demais para o agente local. Selecione um trecho menor ou inicie uma nova conversa; nenhum trecho foi cortado.",
            "Esta conversa não tem contexto válido para continuar.",
            "Digite o ajuste que o agente deve fazer.",
            "O ajuste está muito longo. Resuma o pedido antes de enviar.",
            "A conversa atingiu o limite local. Inicie uma nova transformação.",
        )
        if message.startswith(ollama_messages):
            user_message = message
        else:
            user_message = next(
                (
                    safe_message
                    for safe_message in safe_messages
                    if message.startswith(safe_message)
                ),
                (
                    "O agente local não respondeu ao ajuste. A conversa foi preservada e "
                    "seu texto continua no campo. Verifique se o Ollama está disponível e "
                    "tente novamente."
                ),
            )
        self.status.set(user_message)
        if (
            self.agent_chat_window
            and self.agent_chat_entry_id == entry_id
            and self.agent_chat_window.is_open()
        ):
            self.agent_chat_window.show_error(user_message)

    def _copy_agent_chat_response(self, text):
        self._copy_to_clipboard(text)
        self.status.set("Resposta do agente copiada.")

    def _restore_target_window(self):
        if self.target_window and ctypes.windll.user32.IsWindow(self.target_window):
            try:
                ctypes.windll.user32.SetForegroundWindow(self.target_window)
            except Exception:
                pass

    def _deliver_result(self, text, mode, target):
        pasted = False
        try:
            # The hotkey is released key by key; Ctrl often stays down a moment after
            # Space. Wait briefly for a clean keyboard instead of silently skipping.
            deadline = time.monotonic() + getattr(self, "paste_modifier_wait_seconds", 1.5)
            while self.desktop.modifiers_down() and time.monotonic() < deadline:
                time.sleep(0.02)
            if (self._read_clipboard_text() == text and not self.desktop.modifiers_down()
                    and self.desktop.can_paste(target) and self.desktop.same_window(target)
                    and self._read_clipboard_text() == text):
                pasted = self._paste_into_active_app()
        except Exception:
            pass
        if not pasted:
            self.events.put(("clipboard_result_ready", (mode, text)))

    def _paste_into_active_app(self):
        try:
            self.keyboard_controller.press(pynput_keyboard.Key.ctrl)
            try:
                self.keyboard_controller.press("v")
                self.keyboard_controller.release("v")
            finally:
                self.keyboard_controller.release(pynput_keyboard.Key.ctrl)
            return True
        except Exception:
            return False

    def _show_error(self, message):
        self.agent_selection_cancelled.set()
        self.recording = False
        self.processing = False
        if getattr(self, "recording_mode", None) == "agent_chat":
            chat = getattr(self, "agent_chat_window", None)
            if chat and chat.is_open():
                chat.set_recording(False)
                chat.show_error(message)
        self.status.set(message)
        self.status_dot.configure(text_color="#FB7185")
        self.ready_badge.configure(text="ATENÇÃO", fg_color="#47202A")
        self.overlay.show("error", "Algo não funcionou", message[:48], "#FB7185")
        self.root.after(2800, self.overlay.hide)

    def _process_events(self):
        if ctypes.windll.kernel32.WaitForSingleObject(SHOW_EVENT_HANDLE, 0) == WAIT_OBJECT_0:
            ctypes.windll.kernel32.ResetEvent(SHOW_EVENT_HANDLE)
            self._show_main_window()
        while True:
            try:
                event, payload = self.events.get_nowait()
            except queue.Empty:
                break
            if event == "start":
                mode, session_id = payload
                cancelled_sessions = getattr(
                    self,
                    "cancelled_agent_hotkey_sessions",
                    set(),
                )
                if mode == "agent" and session_id in cancelled_sessions:
                    cancelled_sessions.discard(session_id)
                    continue
                latest_dictation_session = getattr(
                    self,
                    "latest_dictation_hotkey_session",
                    0,
                )
                if (
                    mode == "agent"
                    and latest_dictation_session > session_id
                ):
                    continue
                self.start_recording(mode)
                if self.recording and self.recording_mode == mode:
                    self.active_hotkey_session = (mode, session_id)
            elif event == "stop":
                mode, session_id = payload
                latest_dictation_session = getattr(
                    self,
                    "latest_dictation_hotkey_session",
                    0,
                )
                if (
                    mode == "agent"
                    and latest_dictation_session > session_id
                ):
                    continue
                if getattr(self, "active_hotkey_session", None) != payload:
                    continue
                self.stop_recording()
            elif event == "cancel":
                mode, session_id = payload
                cancelled_sessions = getattr(
                    self,
                    "cancelled_agent_hotkey_sessions",
                    set(),
                )
                if getattr(self, "active_hotkey_session", None) == payload:
                    self._cancel_recording()
                cancelled_sessions.discard(session_id)
            elif event == "wake_word":
                self._start_wake_recording(payload)
            elif event == "wake_stop":
                self._finish_wake_recording(payload)
            elif event == "wake_agent_selection":
                self._finish_wake_agent_selection(payload)
            elif event == "wake_engine_ready":
                self._finish_wake_engine(payload)
            elif event == "wake_engine_failed":
                self._fail_wake_engine(payload)
            elif event == "toggle_wake":
                self._toggle_wake_from_tray()
            elif event == "status":
                self.status.set(payload)
            elif event == "pipeline_status":
                title, subtitle, color = payload
                self.status.set(title)
                self.overlay.show("processing", title, subtitle, color)
            elif event == "quick_correction_applied":
                self._finish_quick_correction_applied(payload)
            elif event == "quick_correction_capture":
                self._capture_quick_correction(payload)
            elif event == "quick_correction_ready":
                self._finish_quick_correction(payload)
            elif event == "chat_hotkey_status":
                source, ok, message = payload
                if source is not self.chat_hotkey:
                    continue
                self.chat_hotkey_error = "" if ok else message
                self.agent_shortcut_status.set(message)
                if not ok:
                    self.overlay.show("error", "Atalho do Agente indisponível", message, "#FB7185")
                    self.root.after(8000, self.overlay.hide)
            elif event == "prefill_agent_chat":
                self._request_agent_chat_prefill(target=payload)
            elif event == "agent_chat_prefill_ready":
                self._finish_agent_chat_prefill(payload)
            elif event == "selection_captured":
                if payload is self.agent_selection_cancelled and self.recording and self.recording_mode == "agent":
                    self.overlay.show("agent_recording", "Seleção capturada", "Pode mudar de janela e continuar falando", "#E879F9")
            elif event == "clipboard_result_ready":
                mode, text = payload
                self.result_notification.show(mode, self._read_clipboard_text() == text)
            elif event == "model_ready":
                self.backend_text.set(self.model_backend)
                self.status.set("Transcrição pronta. Verificando o modo Agente...")
                self.status_dot.configure(text_color="#4ADE80")
                self.ready_badge.configure(text="DITADO PRONTO", fg_color="#173727")
            elif event == "agent_ready":
                self.agent_status_text.set(self.agent_backend)
                self.ollama_setup_message = ""
                self._set_agent_setup_action(None)
                self.status.set(
                    "Pronto. Ctrl + Espaço dita; Ctrl esquerdo + Alt esquerdo "
                    "fala com o agente."
                )
                self.status_dot.configure(text_color="#4ADE80")
                self.ready_badge.configure(text="PRONTO", fg_color="#173727")
            elif event == "agent_setup_required":
                self._handle_agent_setup_required(payload)
            elif event == "ollama_setup_progress":
                self._update_ollama_setup_progress(payload)
            elif event == "ollama_setup_complete":
                self._finish_ollama_setup()
            elif event == "ollama_setup_failed":
                self._fail_ollama_setup(payload)
            elif event == "finish":
                self._finish_result(payload)
            elif event == "agent_chat_reply":
                self._finish_agent_chat_reply(payload)
            elif event == "agent_prompt":
                self._preserve_agent_prompt(payload)
            elif event == "agent_chat_voice":
                self._finish_chat_voice(payload)
            elif event == "agent_chat_error":
                self._show_agent_chat_error(payload)
            elif event == "fynd_chat_error":
                self._show_fynd_chat_error(payload)
            elif event == "fynd_hotkey_reply":
                self._finish_fynd_hotkey_reply(payload)
            elif event == "free_hotkey_reply":
                self._finish_free_hotkey_reply(payload)
            elif event == "fynd_status":
                self._finish_fynd_status(payload)
            elif event == "cloud_result":
                self._finish_cloud_result(payload)
            elif event == "cloud_recovery_required":
                self._finish_cloud_error(payload, recovery_required=True)
            elif event == "cloud_error":
                self._finish_cloud_error(payload)
            elif event == "error":
                self._show_error(payload)
            elif event == "show_window":
                self._show_main_window()
            elif event == "open_agent_chat":
                self._open_latest_agent_chat()
            elif event == "new_agent_chat":
                self._open_new_agent_chat()
            elif event == "copy_latest":
                self._copy_latest_transcription()
            elif event == "exit":
                self._exit_app()
        if self.recording:
            self.overlay.set_level(self.current_level)
        self._update_wake_listener()
        if not self.closing:
            self.root.after(50, self._process_events)

    def _create_tray_icon(self):
        icon_image = self._load_app_icon()
        menu = pystray.Menu(
            pystray.MenuItem(
                "Abrir Ditado local",
                lambda _icon, _item: self.events.put(("show_window", None)),
            ),
            pystray.MenuItem(
                "Nova conversa com o agente",
                lambda _icon, _item: self.events.put(("new_agent_chat", None)),
            ),
            pystray.MenuItem(
                "Conversar com o agente",
                lambda _icon, _item: self.events.put(
                    ("open_agent_chat", None)
                ),
            ),
            pystray.MenuItem(
                "Copiar última transcrição",
                lambda _icon, _item: self.events.put(("copy_latest", None)),
            ),
            pystray.MenuItem(
                "Ativação por voz",
                lambda _icon, _item: self.events.put(("toggle_wake", None)),
                checked=lambda _item: bool(self.config.get("wake_word_enabled", False)),
            ),
            pystray.MenuItem(
                "Encerrar",
                lambda _icon, _item: self.events.put(("exit", None)),
            ),
        )
        return pystray.Icon(
            "ditado_local",
            icon_image,
            "Ditado local: ditado e agente por voz",
            menu,
        )

    def _refresh_tray_menu(self):
        tray_icon = getattr(self, "tray_icon", None)
        if tray_icon is not None:
            try:
                tray_icon.update_menu()
            except Exception:
                pass

    def _hide_main_window(self):
        self.root.withdraw()

    def _show_main_window(self):
        self.root.deiconify()
        if getattr(self, "profile_views_dirty", False):
            self.root.after(0, self._rebuild_profile_views_when_visible)
        self.root.lift()
        self.root.attributes("-topmost", True)
        self.root.focus_force()
        self.root.after(300, lambda: self.root.attributes("-topmost", False))

    def _exit_app(self):
        self.closing = True
        if getattr(self, "correction_gesture", None):
            self.correction_gesture.stop()
        if getattr(self, "quick_correction_request", None):
            self.quick_correction_request[0].set()
        if getattr(self, "quick_replacement", None):
            self.quick_replacement[0].set()
        if self.chat_hotkey:
            self.chat_hotkey.stop()
        self.agent_selection_cancelled.set()
        self._stop_wake_listener()
        if getattr(self, "wake_engine", None) is not None:
            self.wake_engine.close()
        if self.stream is not None:
            try:
                self.stream.stop()
                self.stream.close()
            except Exception:
                pass
        self.playback_mute.restore()
        try:
            self.listener.stop()
        except Exception:
            pass
        try:
            self.tray_icon.stop()
        except Exception:
            pass
        self.root.destroy()

    def run(self):
        self.root.mainloop()


if __name__ == "__main__":
    INSTANCE_MUTEX, SHOW_EVENT_HANDLE = ensure_single_instance()
    DitadoLocalApp().run()
