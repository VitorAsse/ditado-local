import customtkinter as ctk
import tkinter as tk
from tkinter import filedialog
from pathlib import Path

from ditado_ai import normalize_agent_conversation
from ditado_theme import APP_COLORS, app_font


class AgentChatWindow:
    def __init__(self, root, conversation, on_send, on_copy, on_voice=None, on_close=None, on_open_fynd=None):
        normalized = normalize_agent_conversation(conversation)
        if conversation is not None and normalized is None:
            raise ValueError("Esta conversa não tem contexto válido para continuar.")

        self.conversation = normalized
        self.on_send = on_send
        self.on_copy = on_copy
        self.on_voice = on_voice
        self.on_close = on_close
        self.on_open_fynd = on_open_fynd
        self.recording = False
        self.loading = False
        self.closed = False
        self.attachment_paths = []

        self.window = ctk.CTkToplevel(root)
        self.window.title("Agente local")
        self.window.geometry("620x650")
        self.window.minsize(480, 600)
        self.window.configure(fg_color=APP_COLORS["background"])
        self.window.protocol("WM_DELETE_WINDOW", self.close)
        self.window.transient(root)

        shell = ctk.CTkFrame(self.window, fg_color="transparent")
        shell.pack(fill="both", expand=True, padx=20, pady=20)

        header = ctk.CTkFrame(
            shell,
            fg_color=APP_COLORS["surface_deep"],
            corner_radius=18,
            border_width=1,
            border_color=APP_COLORS["border"],
        )
        header.pack(fill="x", pady=(0, 12))
        icon = ctk.CTkLabel(
            header,
            text="AI",
            width=42,
            height=42,
            corner_radius=13,
            fg_color=APP_COLORS["primary_tint"],
            text_color=APP_COLORS["primary"],
            font=app_font(13, "bold"),
        )
        icon.pack(side="left", padx=(16, 12), pady=14)
        title_group = ctk.CTkFrame(header, fg_color="transparent")
        title_group.pack(side="left", fill="x", expand=True, pady=12)
        self.title_label = ctk.CTkLabel(
            title_group,
            text="Agente local",
            text_color=APP_COLORS["text_strong"],
            font=app_font(18, "bold"),
        )
        self.title_label.pack(anchor="w")
        ctk.CTkLabel(
            title_group,
            text="Converse por voz ou texto, sem precisar selecionar nada.",
            text_color=APP_COLORS["text_muted"],
            font=app_font(11),
        ).pack(anchor="w", pady=(2, 0))

        self.messages_frame = ctk.CTkScrollableFrame(
            shell,
            fg_color=APP_COLORS["surface_deep"],
            corner_radius=18,
            border_width=1,
            border_color=APP_COLORS["border"],
        )

        composer = ctk.CTkFrame(
            shell,
            fg_color=APP_COLORS["surface"],
            corner_radius=18,
            border_width=1,
            border_color=APP_COLORS["border"],
        )
        composer.pack(fill="x", side="bottom", pady=(12, 0))
        self.messages_frame.pack(fill="both", expand=True)
        self.input = ctk.CTkTextbox(
            composer,
            height=88,
            corner_radius=12,
            border_width=1,
            border_color=APP_COLORS["border"],
            fg_color=APP_COLORS["surface_muted"],
            text_color=APP_COLORS["text"],
            font=app_font(13),
            wrap="word",
        )
        self.input.pack(fill="x", padx=12, pady=(12, 8))
        self.input.bind("<Control-Return>", self._submit_from_event)
        self.attachment_label = ctk.CTkLabel(composer, text="", anchor="w", wraplength=420)
        self.attachment_label.pack(fill="x", padx=12)
        attachment_row = ctk.CTkFrame(composer, fg_color="transparent")
        attachment_row.pack(fill="x", padx=12, pady=(0, 6))
        self.attach_button = ctk.CTkButton(attachment_row, text="Anexar", width=90, command=self._pick_attachments)
        self.attach_button.pack(side="left")
        self.clear_attachments_button = ctk.CTkButton(attachment_row, text="Remover anexos", width=120, command=self._clear_attachments)
        self.clear_attachments_button.pack(side="left", padx=8)

        self.status_label = ctk.CTkLabel(
            composer,
            text="Ctrl + Enter para enviar",
            text_color=APP_COLORS["text_subtle"],
            font=app_font(10),
            anchor="w",
            justify="left",
            wraplength=420,
        )
        self.status_label.pack(fill="x", padx=12, pady=(0, 8))
        composer.bind("<Configure>", lambda event: self.status_label.configure(
            wraplength=max(180, event.width - 24)), add="+")
        action_row = ctk.CTkFrame(composer, fg_color="transparent")
        action_row.pack(fill="x", padx=12, pady=(0, 12))
        self.copy_button = ctk.CTkButton(
            action_row,
            text="Copiar resposta",
            width=116,
            height=34,
            corner_radius=10,
            fg_color=APP_COLORS["surface_muted"],
            hover_color=APP_COLORS["surface_hover"],
            border_width=1,
            border_color=APP_COLORS["border"],
            text_color=APP_COLORS["text"],
            font=app_font(11, "bold"),
            command=self._copy_latest,
        )
        self.copy_button.pack(side="right", padx=(8, 0))
        self.send_button = ctk.CTkButton(
            action_row,
            text="Enviar",
            width=112,
            height=34,
            corner_radius=10,
            fg_color=APP_COLORS["accent"],
            hover_color=APP_COLORS["accent_hover"],
            text_color=APP_COLORS["text_strong"],
            font=app_font(11, "bold"),
            command=self.submit,
        )
        self.send_button.pack(side="right")
        self.fynd_button = ctk.CTkButton(
            action_row,
            text="Abrir no Fynd",
            width=120,
            height=34,
            corner_radius=10,
            fg_color=APP_COLORS["primary_tint"],
            hover_color=APP_COLORS["surface_hover"],
            border_width=1,
            border_color=APP_COLORS["primary"],
            text_color=APP_COLORS["primary"],
            font=app_font(11, "bold"),
            command=self._open_fynd,
        )
        self.voice_button = ctk.CTkButton(
            attachment_row, text="Falar", height=28, width=100,
            command=self._toggle_voice,
        )
        if self.on_voice:
            self.voice_button.pack(side="right")

        self._render_messages()
        self.window.after(100, self._focus_input)

    def _focus_input(self):
        if self.is_open():
            self.window.lift()
            self.input.focus_set()

    def prefill(self, text):
        """Insert an editable draft; never submit or replace an existing draft."""
        if not text or self.loading or self.recording or not self.is_open():
            return
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        existing = self.input.get("1.0", "end-1c")
        self.input.insert("end", ("\n\n" if existing else "") + text)
        self.input.mark_set("insert", "end-1c")
        self.input.see("end")
        self.status_label.configure(text="Edite · Ctrl + Enter para enviar")

    def is_fynd(self):
        return (self.conversation or {}).get("kind") == "fynd"

    def _open_fynd(self):
        if self.on_open_fynd and self.is_fynd():
            self.on_open_fynd(self.conversation)

    def _render_messages(self):
        for child in self.messages_frame.winfo_children():
            child.destroy()
        self.title_label.configure(text="Fynd" if self.is_fynd() else "Agente local")
        if self.is_fynd() and self.on_open_fynd:
            self.fynd_button.pack(side="left")
        else:
            self.fynd_button.pack_forget()
        if self.conversation is None:
            ctk.CTkLabel(self.messages_frame, text="Como posso ajudar?\nDigite abaixo ou clique em Falar.",
                         text_color=APP_COLORS["text_muted"], font=app_font(13)).pack(padx=16, pady=28)
        assistant_label = "Fynd" if (self.conversation or {}).get("kind") == "fynd" else "Agente"
        for message in (self.conversation or {}).get("messages", []):
            is_user = message["role"] == "user"
            row = ctk.CTkFrame(self.messages_frame, fg_color="transparent")
            row.pack(fill="x", padx=10, pady=5)
            bubble = ctk.CTkFrame(
                row,
                fg_color=(
                    APP_COLORS["accent_tint"]
                    if is_user
                    else APP_COLORS["surface_muted"]
                ),
                corner_radius=14,
                border_width=1,
                border_color=(
                    APP_COLORS["accent"]
                    if is_user
                    else APP_COLORS["border"]
                ),
            )
            bubble.pack(
                side="right" if is_user else "left",
                fill="x",
                expand=True,
                padx=(72, 0) if is_user else (0, 72),
            )
            ctk.CTkLabel(
                bubble,
                text="Você" if is_user else assistant_label,
                text_color=(
                    APP_COLORS["accent"]
                    if is_user
                    else APP_COLORS["primary"]
                ),
                font=app_font(10, "bold"),
            ).pack(anchor="w", padx=12, pady=(9, 2))
            self._message_text(bubble, message["content"])
            if message.get("attachments"):
                self._message_text(bubble, "Anexos: " + ", ".join(a["name"] for a in message["attachments"]))
        self.messages_frame.after(
            60,
            lambda: self.messages_frame._parent_canvas.yview_moveto(1.0)
            if self.is_open()
            else None,
        )

    def _message_text(self, bubble, content):
        text = tk.Text(
            bubble, width=1, height=1, wrap="word", font=app_font(12),
            background=bubble._apply_appearance_mode(bubble.cget("fg_color")),
            foreground=bubble._apply_appearance_mode(APP_COLORS["text"]),
            selectbackground=bubble._apply_appearance_mode(APP_COLORS["primary"]),
            selectforeground="white", borderwidth=0, highlightthickness=0,
            padx=0, pady=0, cursor="xterm", exportselection=False,
        )
        text.insert("1.0", content)
        text.configure(state="disabled")
        text.pack(fill="x", padx=12, pady=(0, 10))

        def resize(_event=None):
            lines = text.count("1.0", "end", "displaylines")
            height = max(1, lines[0] if lines else 1)
            if int(text.cget("height")) != height:
                text.configure(height=height)

        def copy_selection(_event=None):
            if text.tag_ranges("sel"):
                self.on_copy(text.get("sel.first", "sel.last"))
            return "break"

        def scroll(event):
            self.messages_frame._parent_canvas.yview_scroll(
                -int(event.delta / 120) if abs(event.delta) >= 120 else (-1 if event.delta > 0 else 1),
                "units")
            return "break"

        text.bind("<Configure>", resize)
        text.bind("<<Copy>>", copy_selection)
        text.bind("<Control-c>", copy_selection)
        text.bind("<MouseWheel>", scroll)
        text.after_idle(resize)
        return text

    def _submit_from_event(self, _event):
        self.submit()
        return "break"

    def submit(self):
        if self.loading or self.recording or not self.is_open():
            return
        instruction = self.input.get("1.0", "end").strip()
        if not instruction and self.attachment_paths:
            instruction = "Descreva o conteúdo dos anexos."
        if not instruction:
            self.status_label.configure(
                text="Digite uma mensagem antes de enviar.",
                text_color=APP_COLORS["danger"],
            )
            return
        self.set_loading(True)
        self.on_send(instruction)

    def _pick_attachments(self):
        if self.loading or self.recording:
            return
        paths = filedialog.askopenfilenames(parent=self.window, title="Anexar imagens ou documentos",
            filetypes=[("Imagens e documentos", "*.png *.jpg *.jpeg *.webp *.bmp *.pdf *.docx *.txt *.md *.csv *.tsv *.json *.log *.yaml *.yml *.xml *.html *.css *.js *.ts *.py *.sql"), ("Todos os arquivos", "*.*")])
        combined = list(dict.fromkeys(self.attachment_paths + list(paths)))
        if len(combined) > 4:
            self.show_error("Envie até quatro anexos por mensagem.")
            return
        self.attachment_paths = combined
        self.attachment_label.configure(text="\n".join(Path(p).name for p in combined))

    def _clear_attachments(self):
        if self.loading or self.recording:
            return
        self.attachment_paths = []
        self.attachment_label.configure(text="")

    def set_loading(self, loading):
        self.loading = bool(loading)
        self.send_button.configure(
            state="disabled" if self.loading else "normal",
            text="Agente respondendo..." if self.loading else "Enviar",
        )
        self.copy_button.configure(
            state="disabled" if self.loading else "normal"
        )
        self.input.configure(state="disabled" if self.loading else "normal")
        self.voice_button.configure(state="disabled" if self.loading else "normal")
        self.attach_button.configure(state="disabled" if self.loading else "normal")
        self.clear_attachments_button.configure(state="disabled" if self.loading else "normal")
        self.status_label.configure(
            text=(
                "O agente está preparando a resposta..."
                if self.loading
                else "Ctrl + Enter para enviar"
            ),
            text_color=APP_COLORS["text_subtle"],
        )

    def show_reply(self, conversation):
        normalized = normalize_agent_conversation(conversation)
        if normalized is None or not self.is_open():
            return
        self.conversation = normalized
        self.set_loading(False)
        self._clear_attachments()
        self.input.delete("1.0", "end")
        self.status_label.configure(
            text="Resposta pronta. Copie quando estiver satisfeito.",
            text_color=APP_COLORS["success"],
        )
        self._render_messages()

    def show_error(self, message):
        if not self.is_open():
            return
        self.set_loading(False)
        self.status_label.configure(
            text=message,
            text_color=APP_COLORS["danger"],
        )

    def _copy_latest(self):
        if not self.conversation or not self.conversation["messages"]:
            return
        latest = self.conversation["messages"][-1]
        if latest["role"] != "assistant":
            return
        self.on_copy(latest["content"])
        self.status_label.configure(
            text="Resposta copiada.",
            text_color=APP_COLORS["success"],
        )

    def is_open(self):
        if self.closed:
            return False
        try:
            return bool(self.window.winfo_exists())
        except Exception:
            return False

    def close(self):
        if self.closed:
            return
        self.closed = True
        if self.on_close:
            self.on_close()
        try:
            self.window.destroy()
        except Exception:
            pass

    def _toggle_voice(self):
        if self.on_voice and not self.loading:
            self.on_voice()

    def set_recording(self, recording):
        self.recording = bool(recording)
        self.voice_button.configure(text="Parar e enviar" if self.recording else "Falar")
        self.send_button.configure(state="disabled" if self.recording else "normal")
        self.status_label.configure(text="Ouvindo... clique em Parar e enviar." if self.recording else "Ctrl + Enter para enviar")

    def submit_voice(self, text):
        self.set_recording(False)
        existing = self.input.get("1.0", "end-1c").strip()
        self.input.delete("1.0", "end")
        self.input.insert("1.0", (existing + "\n" if existing else "") + text)
        self.submit()
