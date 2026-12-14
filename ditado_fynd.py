"""Integração opcional com o assistente de voz do Fynd.

Só pedidos com o gatilho do Fynd (ou a continuação de uma conversa do Fynd),
com a conta conectada, saem do computador, e só como texto já transcrito.
Os tokens ficam no Cofre de Credenciais do Windows, nunca em arquivos do app.
"""

import base64
import ctypes
import hashlib
import json
import re
import secrets
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer

from ditado_ai import AGENT_CONVERSATION_VERSION, MAX_CONVERSATION_MESSAGES

FYND_BASE_URL = "https://ops.agencifyapp.com"
FYND_CLIENT_ID = "fynd-desktop"
FYND_DEVICE_NAME = "Ditado Local"
FYND_MAX_TEXT = 2000
FYND_TURN_TIMEOUT = 60
FYND_TOKEN_TIMEOUT = 20
FYND_CONNECT_TIMEOUT = 300
CREDENTIAL_SERVICE = "DitadoLocal"
CREDENTIAL_USER = "fynd"
FYND_SYSTEM_MARKER = "Fynd"


class FyndError(Exception):
    """Erro com mensagem pronta para o usuário (nunca contém token)."""

    def __init__(self, message, code="", retry_after=None):
        super().__init__(message)
        self.code = code
        self.retry_after = retry_after


class FyndNotConnected(FyndError):
    pass


# --------------------------------------------------------------------------
# Gatilho
# --------------------------------------------------------------------------

_STRONG_WAKE = {"fynd", "faind", "fainde", "fynde", "fyn"}
_WEAK_WAKE = {"find", "fin"}
_COMMAND_WORDS = {
    "adiciona", "adicione", "adicionar", "anota", "anote", "anotar", "cria", "crie", "criar",
    "coloca", "coloque", "poe", "bota", "marca", "marque", "conclui", "conclua", "concluir",
    "finaliza", "finalize", "muda", "mude", "mudar", "move", "mova", "adia", "adie", "desfaz",
    "desfaca", "apaga", "apague", "arquiva", "arquive", "lista", "liste", "mostra", "mostre",
    "quais", "qual", "quantas", "quantos", "tenho", "lembra", "lembre", "lembrete", "agenda",
    "agende", "tarefa", "tarefas", "nova", "novo", "sim", "nao", "confirma", "confirmo", "cancela",
    "o", "pra", "para", "hoje", "amanha", "transforma", "transforme",
}
_PHRASE_TRIGGER = re.compile(
    r"^(?:(?:adiciona|adicione|adicionar|anota|anote|cria|crie|criar)\s+(?:uma\s+|a\s+)?(?:nova\s+)?tarefa"
    r"|nova\s+tarefa|minhas\s+tarefas)\b"
)
_WAKE_PATTERN = re.compile(
    r"^\s*(?:(?:ei|hey|oi|ô|o)[\s,]+)?([A-Za-zÀ-ÿ]+)(?P<sep>[\s,.:;!?-]*)(?P<rest>.*)$", re.S
)
_SELECTION_REFERENCE = re.compile(
    r"\b(isso|isto|esse texto|este texto|essa selecao|esta selecao|selecionado|selecao|transforma|transforme)\b"
)


def _fold(text):
    decomposed = unicodedata.normalize("NFKD", text or "")
    return "".join(c for c in decomposed if not unicodedata.combining(c)).lower()


def _clean_rest(rest):
    rest = rest.strip().lstrip(",.:;!?- ").strip()
    if rest:
        rest = rest[0].upper() + rest[1:]
    return rest


def strip_fynd_trigger(text):
    """Devolve o pedido sem a palavra do Fynd, ou None quando não há gatilho.

    O gatilho só vale no começo do pedido. Uma string vazia significa que a
    pessoa disse só "Fynd" e precisa completar o pedido.
    """
    if not isinstance(text, str) or not text.strip():
        return None
    folded = _fold(text.strip())
    match = _WAKE_PATTERN.match(text.strip())
    if match:
        word = _fold(match.group(1))
        rest = match.group("rest")
        separator = match.group("sep")
        if word in _STRONG_WAKE and (separator or not rest):
            return _clean_rest(rest)
        if word in _WEAK_WAKE:
            first = _fold(rest).split(maxsplit=1)
            punctuated = bool(separator.strip())
            if not rest:
                return ""
            if punctuated or (first and first[0].strip(",.:;!?") in _COMMAND_WORDS):
                return _clean_rest(rest)
    if _PHRASE_TRIGGER.match(folded):
        return text.strip()
    return None


# --------------------------------------------------------------------------
# Agente local (Ollama) e tarefas
# --------------------------------------------------------------------------
# O Ollama não grava nada no Fynd. Um pedido de tarefa sem o gatilho fica no
# computador (privacidade), mas o agente local nunca pode dizer que criou,
# concluiu ou mudou uma tarefa: ele orienta a repetir começando com "Fynd".

LOCAL_TASK_NOTICE = (
    "Por aqui não crio, concluo nem mudo tarefas, e nada foi salvo no Fynd. "
    "Repita o pedido começando com \"Fynd\", por exemplo: "
    "\"Fynd, me lembra de ligar pro contador amanhã\"."
)
_TASK_EDIT_VERBS = (
    r"(?:adiciona|adicione|coloca|coloque|inclui|inclua|muda|mude|altera|altere|renomeia|renomeie"
    r"|conclui|conclua|apaga|apague|marca|marque|atualiza|atualize|edita|edite|remove|remova)"
)
LOCAL_ECHO_NOTICE = (
    "Não consegui fazer isso por aqui: o agente local não tem acesso a aplicativos nem "
    "tarefas. Para editar um texto, selecione-o antes de falar. Para tarefas, comece com \"Fynd\"."
)
_TASK_WORD = re.compile(r"\b(?:tarefas?|lembretes?)\b")
_TASK_REQUEST = re.compile(
    r"^\s*(?:(?:por favor|pf|ei|oi)[\s,]+)?(?:"
    r"(?:me\s+)?lembr(?:a|e|ar)(?:-me)?\s+(?:de|da|do|que|disso|dessa|desse|amanha|hoje)\b"
    r"|me\s+lembr(?:a|e)\b"
    r"|(?:adiciona|adicione|anota|anote|cria|crie|registra|registre|agenda|agende|coloca|coloque|bota|bote)"
    r"\s+(?:\w+\s+){0,4}?(?:tarefa|lembrete|to-?do|na\s+(?:minha\s+)?(?:lista|agenda))\b"
    r"|(?:conclui|conclua|finaliza|finalize|marca|marque|arquiva|arquive|apaga|apague|adia|adie|remarca|remarque|move|mova)"
    r"\s+(?:\w+\s+){0,4}?(?:tarefa|tarefas|lembrete|como\s+(?:feit|conclu))"
    r"|o\s+que\s+(?:e\s+que\s+)?(?:eu\s+)?tenho\s+(?:pra|para|de|hoje|amanha|esta|essa|nesta|nessa)\b"
    r"|(?:quais|qual)\s+(?:sao\s+)?(?:as\s+|a\s+)?(?:minhas?\s+)?tarefas?\b"
    r"|(?:mostra|mostre|lista|liste)\s+(?:as\s+)?minhas\s+tarefas\b"
    r"|(?:na|da|pra|para\s+a|nessa|naquela|dessa)\s+tarefa\b"
    r"|.*\b" + _TASK_EDIT_VERBS + r"\b.*\b(?:na|da|a|nessa|naquela)\s+tarefa\b"
    r")"
)
# Só afirmações ligadas a tarefa ou lembrete: um rascunho de e-mail pode dizer
# "concluí o projeto" sem fingir mexer no Fynd.
_TASK_CLAIM = re.compile(
    r"\b(?:(?:anotei|criei|adicionei|registrei|agendei|salvei|marquei|conclui|finalizei|arquivei|apaguei"
    r"|adiei|remarquei|movi|atualizei|mudei|coloquei)\s+(?:\w+\s+){0,3}?(?:tarefas?|lembretes?|no\s+fynd|na\s+(?:sua\s+)?lista)"
    r"|(?:tarefas?|lembretes?)\s+(?:\w+\s+){0,3}?(?:foi|foram|esta|estao|ja\s+esta)?\s*"
    r"(?:criad|adicionad|salv|registrad|agendad|anotad|conclui|concluid|finalizad|marcad|atualizad|arquivad|apagad|movid|adiad)"
    r"|vou\s+te\s+lembrar|te\s+lembro|vou\s+lembrar\s+voce)"
)


def looks_like_task_request(text):
    """Pedido de tarefa (criar, consultar ou mudar) feito sem o gatilho do Fynd."""
    return bool(isinstance(text, str) and _TASK_REQUEST.match(_fold(text)))


# Qualquer afirmação de que algo foi guardado. Vale para respostas que não são
# rascunho de texto: um e-mail redigido pode dizer "anotei seu pedido".
_SAVE_CLAIM = re.compile(
    r"\b(?:anotad[oa]s?|anotei|anotando|registrad[oa]s?|registrei|salv[oa]s?\b|salvei|agendad[oa]s?|agendei"
    r"|adicionad[oa]s?|adicionei|criad[oa]s?|criei|marcad[oa]s?\s+(?:para|pra|como)|marquei|guardad[oa]s?|guardei"
    r"|coloquei\s+na|lembrete\s+(?:criado|definido|configurado)|vou\s+(?:te\s+)?lembrar|te\s+lembr(?:o|arei)"
    r"|lembrarei|vou\s+te\s+avisar|te\s+aviso|pode\s+deixar|deixa\s+comigo|esta\s+(?:anotado|registrado|salvo|agendado)"
    r"|noted|saved|scheduled|i'?ll\s+remind)"
)


_NEGATION_BEFORE = re.compile(r"\b(?:nada|nao|nunca|nenhuma?|sem)\b(?:\W+\w+){0,1}\W*$")


def claims_task_action(reply, writing=False):
    """Resposta que afirma ter anotado, criado, salvo, agendado ou que vai lembrar."""
    if not isinstance(reply, str):
        return False
    folded = _fold(reply)
    if _TASK_CLAIM.search(folded):
        return True
    if writing:
        return False
    for match in _SAVE_CLAIM.finditer(folded):
        # "Nada foi salvo", "não anotei": negação logo antes não é afirmação.
        if not _NEGATION_BEFORE.search(folded[max(0, match.start() - 25):match.start()]):
            return True
    return False


def _comparable(text):
    return re.sub(r"[\W_]+", " ", _fold(text or "")).strip()


_TASK_DETAIL_QUESTION = re.compile(
    r"\b(?:nome\s+do\s+(?:evento|compromisso|lembrete)|participantes|pauta|qual\s+(?:o|e\s+o)?\s*(?:titulo|horario|local)"
    r"|que\s+horas|para\s+quando|qual\s+(?:a\s+)?data)\b"
)


def asks_task_details(reply):
    """Ollama pedindo detalhe de tarefa (nome, pauta, participantes)."""
    return bool(isinstance(reply, str) and "?" in reply and _TASK_DETAIL_QUESTION.search(_fold(reply)))


def guard_local_task_reply(request, reply, selection=""):
    """Troca a resposta do agente local quando ela fingiria mexer em tarefa
    ou quando só repetiria o pedido, sem fazer nada."""
    writing = is_writing_request(request, selection)
    if looks_like_task_request(request) or claims_task_action(reply, writing):
        return LOCAL_TASK_NOTICE
    if _comparable(reply) and _comparable(reply) == _comparable(request):
        return LOCAL_TASK_NOTICE if _TASK_WORD.search(_fold(request)) else LOCAL_ECHO_NOTICE
    return reply


def attach_selection(request, selected_text):
    """Inclui a seleção só em pedidos do tipo "transforma isso em tarefa"."""
    selected_text = (selected_text or "").strip()
    if not selected_text or not _SELECTION_REFERENCE.search(_fold(request)):
        return request
    header = "\n\nTexto selecionado:\n"
    room = FYND_MAX_TEXT - len(request) - len(header)
    if room < 40:
        return request
    if len(selected_text) > room:
        selected_text = selected_text[: room - 1].rstrip() + "…"
    return request + header + selected_text


# --------------------------------------------------------------------------
# Roteamento do modo agente: agente local por padrão, Fynd quando é com ele
# --------------------------------------------------------------------------
# Decisão de 14/12/2026 (revista): o modo agente continua sendo o agente geral
# (melhorar texto, perguntar, escrever). Vai ao Fynd, sem precisar dizer
# "Fynd", só o pedido que é claramente de tarefa, reunião, lembrete ou agenda,
# ou que cita o Fynd. O ditado comum não passa por aqui e continua local.

FYND_CONNECT_NOTICE = "Conecte o Fynd nas configurações para eu criar tarefas."

_FYND_ANYWHERE = re.compile(
    r"\b(?:fynd|fynde|faind|fainde)\b"
    r"|\b(?:no|do|pro|para\s+o|pelo|ao|com\s+o|o)\s+(?:find|fin)\b(?!\s+(?:the|a|an|my|out|it|this|that|all)\b)"
)
_TEXT_VERBS = re.compile(
    r"\b(?:reescrev\w*|reescrita|corrij\w*|corrig\w*|traduz\w*|traduc\w*|resum\w*|format\w*|melhor[ae]\w*"
    r"|deix[ae]\w*|encurt\w*|revis[ae]\w*|respond\w*|escrev\w*|redij\w*|redig\w*|parafras\w*|simplific\w*"
    r"|expand\w*|explic\w*|ajust\w*|reformul\w*|reduz\w*|aument\w*"
    r"|converte\w*|transcrev\w*|tom\b|topicos|bullet\w*"
    r"|rewrite|translate|summari[sz]e|fix|shorten|proofread|reply|improve|explain|debug|bug|codigo|code|refator\w*)\b"
)
# Sem seleção, só pedidos de escrita ficam no agente local mesmo citando reunião
# ou tarefa ("escreve um e-mail sobre a reunião de sexta").
_WRITING_VERBS = re.compile(
    r"\b(?:reescrev\w*|corrij\w*|corrig(?:e|ir|ue)\w*|traduz\w*|resum(?:e|a|ir|o)\b|format(?:a|e|ar|em)\b"
    r"|melhor(?:a|e|ar|em)\b|revis(?:a|e|ar|em)\b|respond\w*|escrev\w*|redij\w*|redig\w*|parafras\w*"
    r"|explic(?:a|ar|am)\b|explique\b|rewrite|translate|summari[sz]e|explain)\b"
)
# Sinais fortes de tarefa: palavras que quase só aparecem em pedido para o Fynd.
_TASK_SIGNAL = re.compile(
    r"\b(?:tarefas?|lembretes?|reunio(?:es)?|reuniao|compromissos?|to-?dos?|minhas\s+pendencias"
    r"|minha\s+agenda|na\s+agenda|da\s+agenda|agend(?:a|e|ar|ei)\s+(?:uma|um|pra|para|o|a)\b"
    r"|me\s+lembr\w*|lembr(?:a|e)-me|(?:marca|marque|bota|bote|coloca|coloque)\s+(?:uma|um)\s+(?:call|reuniao|evento|compromisso)"
    r"|o\s+que\s+(?:e\s+que\s+)?(?:eu\s+)?tenho\s+(?:pra|para|de|hoje|amanha|esta|essa|nesta|nessa)"
    r"|(?:tarefas?|coisas)\s+atrasad\w*|o\s+que\s+(?:esta|ta)\s+atrasad\w*)\b"
)
_SELECTION_TO_FYND = re.compile(
    r"\b(?:transforma\w*|vira|virar|anota\w*|anote|cria\w*|crie|adiciona\w*|adicione|salva\w*|salve|coloca\w*|coloque)\b"
    r".*\b(?:tarefas?|lembretes?|reuni\w*|compromissos?|agenda)\b"
)
# Resposta curta numa conversa aberta com o Fynd ("sim", "desfaz", "muda pra 15h").
_FYND_FOLLOW_UP = re.compile(
    r"^\s*(?:sim|nao|ok|pode|confirma\w*|cancela\w*|desfaz\w*|desfaca|isso|essa|esse|muda\w*|mude|troca\w*|troque"
    r"|passa\w*|adia\w*|adie|remarca\w*|apaga\w*|apague|conclui\w*|conclua|tambem|e\s+a|e\s+o|so\s+a|so\s+o)\b"
)


# Intenção de guardar algo que a pessoa vai fazer ou não quer esquecer.
_SAVE_INTENT = re.compile(
    r"^\s*(?:(?:ei|oi|por\s+favor|pf)[\s,]+)?(?:"
    r"(?:anota|anote|anotar|registra|registre|guarda|guarde)(?:\s+(?:ai|la|aqui|pra\s+mim|para\s+mim))?\b"
    r"|(?:coloca|coloque|bota|bote|poe|ponha)\s+(?:ai\s+)?(?:pra|para)\s+(?:eu|mim)\b"
    r"|(?:me\s+)?lembr(?:a|e|ar)\b"
    r"|nao\s+(?:me\s+)?(?:deixa|deixe)\s+(?:eu\s+)?esquecer\b|nao\s+(?:posso|quero)\s+esquecer\b"
    r")"
    r"|[,.;:!]\s*(?:anota|anote|registra|registre|guarda|guarde)(?:\s+(?:ai|la|isso|pra\s+mim))?\s*[.!]*\s*$"
)
# Obrigação com data, sem pedido explícito de anotar: o classificador decide.
_OBLIGATION = re.compile(
    r"^\s*(?:eu\s+)?(?:preciso|tenho\s+(?:que|de)|devo|vou\s+ter\s+que|nao\s+posso\s+esquecer)\b.*"
    r"\b(?:hoje|amanha|depois\s+de\s+amanha|segunda|terca|quarta|quinta|sexta|sabado|domingo|semana|mes"
    r"|noite|manha|tarde|as\s+\d|\d+\s*h\b|dia\s+\d)"
)
CLASSIFIER_TIMEOUT = 1.5
CLASSIFIER_SYSTEM = (
    "Classifique a frase falada. Responda só uma palavra. fynd: a pessoa quer guardar algo que ela "
    "vai fazer ou não quer esquecer (tarefa, compromisso, lembrete). local: qualquer outra coisa "
    "(pergunta, ideia, conversa, pedido de texto)."
)


def has_save_intent(text):
    """Pedido para guardar algo que a pessoa vai fazer ("anota pra eu...")."""
    return bool(isinstance(text, str) and _SAVE_INTENT.search(_fold(text)))


def needs_intent_check(text, selection=""):
    """Frase de obrigação com data que as regras não resolvem."""
    return bool(isinstance(text, str) and not (selection or "").strip() and "?" not in text
                and _OBLIGATION.search(_fold(text)))


def classify_intent(classify, text, timeout=CLASSIFIER_TIMEOUT):
    """Saída fechada: "fynd" só quando o classificador responde fynd a tempo;
    falha ou demora fica no agente local (a trava da resposta continua valendo)."""
    if classify is None:
        return "local"
    result = []

    def run():
        try:
            result.append(classify(text))
        except Exception:
            pass

    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    worker.join(timeout)
    answer = result[0].strip().lower() if result and isinstance(result[0], str) else ""
    return "fynd" if answer.startswith("fynd") or answer == "fynd." else "local"


def is_writing_request(text, selection=""):
    """Pedido de texto: o resultado é um rascunho, não uma ação do agente."""
    folded = _fold(text or "")
    return bool((_TEXT_VERBS if (selection or "").strip() else _WRITING_VERBS).search(folded))


def mentions_fynd(text):
    """"Fynd" em qualquer posição ("anota ... no Fynd")."""
    return bool(isinstance(text, str) and _FYND_ANYWHERE.search(_fold(text)))


def is_task_request(text):
    """Pedido claramente de tarefa, reunião, lembrete ou agenda."""
    return bool(isinstance(text, str) and (looks_like_task_request(text) or has_save_intent(text)
                                          or _TASK_SIGNAL.search(_fold(text))))


def is_fynd_follow_up(text):
    """Resposta curta que continua a conversa aberta com o Fynd."""
    return bool(isinstance(text, str) and len(text.split()) <= 8 and _FYND_FOLLOW_UP.match(_fold(text)))


def route_agent_request(text, selection="", fynd_without_trigger=True, classify=None):
    """Decide o destino de um pedido do modo agente.

    Devolve None quando o pedido fica no agente local (o padrão), ou um dict
    com o texto que vai ao Fynd, se o Fynd foi chamado pelo nome ("explicit")
    e se é pedido de tarefa ("task_like").
    """
    if not isinstance(text, str) or not text.strip():
        return None
    selection = (selection or "").strip()
    task_like = is_task_request(text)

    def to_fynd(request, explicit):
        return {"text": attach_selection(request, selection), "explicit": explicit, "task_like": task_like}

    called = strip_fynd_trigger(text)
    if called is not None:
        return to_fynd(called, True)
    if not fynd_without_trigger:
        return None
    if mentions_fynd(text):
        # No meio da frase, o texto vai como veio: o Fynd entende.
        return to_fynd(text.strip(), True)
    folded = _fold(text)
    if selection and _SELECTION_TO_FYND.search(folded):
        return to_fynd(text.strip(), False)
    if has_save_intent(text):
        return to_fynd(text.strip(), False)
    writing = _TEXT_VERBS if selection else _WRITING_VERBS
    if writing.search(folded) and not looks_like_task_request(text):
        return None
    if task_like:
        return to_fynd(text.strip(), False)
    if needs_intent_check(text, selection) and classify_intent(classify, text) == "fynd":
        return {"text": text.strip(), "explicit": False, "task_like": True}
    return None


# --------------------------------------------------------------------------
# Conversa exibida no mini chat
# --------------------------------------------------------------------------

def is_fynd_conversation(conversation):
    return isinstance(conversation, dict) and conversation.get("kind") == "fynd"


def fynd_conversation(previous, user_text, reply):
    messages = list((previous or {}).get("messages", [])) if is_fynd_conversation(previous) else []
    messages += [{"role": "user", "content": user_text},
                 {"role": "assistant", "content": reply.reply}]
    # O servidor guarda o histórico; aqui só mantemos o que cabe na tela.
    while len(messages) > MAX_CONVERSATION_MESSAGES:
        messages = messages[2:]
    return {
        "kind": "fynd",
        "version": AGENT_CONVERSATION_VERSION,
        "original_text": "",
        "system_prompt": FYND_SYSTEM_MARKER,
        "rules_context": "",
        "fynd": {"awaiting_confirmation": bool(reply.awaiting_confirmation)},
        "messages": messages,
    }


def local_task_notice_conversation(previous, user_text):
    """Conversa local com o aviso de tarefa, sem chamar o Ollama."""
    if isinstance(previous, dict) and not is_fynd_conversation(previous) and previous.get("messages"):
        base = dict(previous)
        messages = [dict(m) for m in previous["messages"]]
    else:
        base = {"kind": "free", "version": AGENT_CONVERSATION_VERSION, "original_text": "",
                "system_prompt": "Agente local", "rules_context": ""}
        messages = []
    messages += [{"role": "user", "content": user_text},
                 {"role": "assistant", "content": LOCAL_TASK_NOTICE}]
    while len(messages) > MAX_CONVERSATION_MESSAGES:
        messages = messages[2:]
    return dict(base, messages=messages)


def awaiting_confirmation(conversation):
    return is_fynd_conversation(conversation) and bool(
        (conversation.get("fynd") or {}).get("awaiting_confirmation"))


# --------------------------------------------------------------------------
# Cofre de credenciais
# --------------------------------------------------------------------------

class MemoryTokenStore:
    def __init__(self, tokens=None):
        self.tokens = dict(tokens) if tokens else None

    def load(self):
        return dict(self.tokens) if self.tokens else None

    def save(self, tokens):
        self.tokens = dict(tokens)

    def clear(self):
        self.tokens = None


class _FILETIME(ctypes.Structure):
    _fields_ = [("dwLowDateTime", ctypes.c_uint32), ("dwHighDateTime", ctypes.c_uint32)]


class _CREDENTIAL(ctypes.Structure):
    _fields_ = [
        ("Flags", ctypes.c_uint32),
        ("Type", ctypes.c_uint32),
        ("TargetName", ctypes.c_wchar_p),
        ("Comment", ctypes.c_wchar_p),
        ("LastWritten", _FILETIME),
        ("CredentialBlobSize", ctypes.c_uint32),
        ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
        ("Persist", ctypes.c_uint32),
        ("AttributeCount", ctypes.c_uint32),
        ("Attributes", ctypes.c_void_p),
        ("TargetAlias", ctypes.c_wchar_p),
        ("UserName", ctypes.c_wchar_p),
    ]


class WindowsCredentialStore:
    """Entrada própria do Ditado no Cofre de Credenciais (não a do app do Fynd)."""

    CRED_TYPE_GENERIC = 1
    CRED_PERSIST_LOCAL_MACHINE = 2
    ERROR_NOT_FOUND = 1168

    def __init__(self, service=CREDENTIAL_SERVICE, user=CREDENTIAL_USER):
        self.target = f"{user}@{service}"
        self.user = user
        self._advapi = ctypes.WinDLL("advapi32", use_last_error=True)

    def load(self):
        pointer = ctypes.POINTER(_CREDENTIAL)()
        if not self._advapi.CredReadW(self.target, self.CRED_TYPE_GENERIC, 0, ctypes.byref(pointer)):
            if ctypes.get_last_error() == self.ERROR_NOT_FOUND:
                return None
            raise FyndError("Não consegui ler a conexão do Fynd no Cofre de Credenciais do Windows.")
        try:
            credential = pointer.contents
            blob = ctypes.string_at(credential.CredentialBlob, credential.CredentialBlobSize)
        finally:
            self._advapi.CredFree(pointer)
        try:
            tokens = json.loads(blob.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return None
        return tokens if isinstance(tokens, dict) else None

    def save(self, tokens):
        blob = json.dumps(tokens, separators=(",", ":")).encode("utf-8")
        buffer = (ctypes.c_ubyte * len(blob)).from_buffer_copy(blob)
        credential = _CREDENTIAL()
        credential.Type = self.CRED_TYPE_GENERIC
        credential.TargetName = self.target
        credential.Comment = "Ditado Local: conexão com o Fynd"
        credential.CredentialBlobSize = len(blob)
        credential.CredentialBlob = ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte))
        credential.Persist = self.CRED_PERSIST_LOCAL_MACHINE
        credential.UserName = self.user
        if not self._advapi.CredWriteW(ctypes.byref(credential), 0):
            raise FyndError("Não consegui gravar a conexão do Fynd no Cofre de Credenciais do Windows.")

    def clear(self):
        if not self._advapi.CredDeleteW(self.target, self.CRED_TYPE_GENERIC, 0):
            if ctypes.get_last_error() != self.ERROR_NOT_FOUND:
                raise FyndError("Não consegui apagar a conexão do Fynd do Cofre de Credenciais.")


# --------------------------------------------------------------------------
# OAuth 2.0 com PKCE
# --------------------------------------------------------------------------

def make_code_verifier():
    verifier = secrets.token_urlsafe(48)  # 64 caracteres de [A-Za-z0-9_-]
    assert 43 <= len(verifier) <= 128
    return verifier


def code_challenge(verifier):
    if not re.fullmatch(r"[A-Za-z0-9._~-]{43,128}", verifier or ""):
        raise ValueError("code_verifier inválido")
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def build_authorize_url(redirect_uri, challenge, state, base_url=FYND_BASE_URL):
    query = urllib.parse.urlencode({
        "response_type": "code",
        "client_id": FYND_CLIENT_ID,
        "redirect_uri": redirect_uri,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "state": state,
        "device_name": FYND_DEVICE_NAME,
    }, quote_via=urllib.parse.quote)
    return f"{base_url}/pt-BR/oauth/authorize?{query}"


_CALLBACK_PAGE = (
    "<!doctype html><html lang='pt-BR'><meta charset='utf-8'><title>Ditado Local</title>"
    "<body style='font-family:Segoe UI,sans-serif;padding:48px'><h2>{title}</h2>"
    "<p>{detail}</p></body></html>"
)


class _CallbackServer(HTTPServer):
    def __init__(self, expected_state):
        super().__init__(("127.0.0.1", 0), _CallbackHandler)
        self.expected_state = expected_state
        self.result = None


class _CallbackHandler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        parsed = urllib.parse.urlsplit(self.path)
        if parsed.path != "/callback":
            self.send_error(404)
            return
        params = urllib.parse.parse_qs(parsed.query)
        value = lambda key: (params.get(key) or [""])[0]
        if not secrets.compare_digest(value("state"), self.server.expected_state):
            self.server.result = {"error": "state_mismatch"}
            self._page(400, "Conexão recusada", "A resposta não corresponde ao pedido do Ditado. Tente conectar de novo.")
        elif value("error"):
            self.server.result = {"error": value("error")}
            self._page(200, "Conexão não concluída", "Você pode fechar esta aba e voltar ao Ditado.")
        elif value("code"):
            self.server.result = {"code": value("code")}
            self._page(200, "Fynd conectado ao Ditado", "Pode fechar esta aba e voltar ao Ditado.")
        else:
            self.server.result = {"error": "missing_code"}
            self._page(400, "Conexão não concluída", "O Fynd não devolveu o código de autorização.")

    def _page(self, status, title, detail):
        body = _CALLBACK_PAGE.format(title=title, detail=detail).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args):
        pass  # nada de código ou state em log


def _json_or_empty(raw):
    try:
        value = json.loads(raw.decode("utf-8")) if raw else {}
    except (UnicodeDecodeError, json.JSONDecodeError):
        return {}
    return value if isinstance(value, dict) else {}


class FyndReply:
    def __init__(self, data):
        self.turn_id = data.get("turn_id")
        self.transcript = data.get("transcript") or ""
        self.reply = str(data.get("reply") or "").strip()
        self.speech = data.get("speech") or ""
        self.listen_again = bool(data.get("listen_again"))
        self.awaiting_confirmation = bool(data.get("awaiting_confirmation"))


class FyndClient:
    def __init__(self, store, base_url=FYND_BASE_URL, opener=None, clock=time.time,
                 turn_timeout=FYND_TURN_TIMEOUT):
        self.store = store
        self.base_url = base_url.rstrip("/")
        self.opener = opener or urllib.request.build_opener()
        self.clock = clock
        self.turn_timeout = turn_timeout
        self._lock = threading.RLock()

    # ---- HTTP -----------------------------------------------------------
    def _request(self, method, path, *, form=None, body=None, token=None, timeout=FYND_TOKEN_TIMEOUT):
        headers = {"Accept": "application/json", "User-Agent": "DitadoLocal"}
        data = None
        if form is not None:
            data = urllib.parse.urlencode(form).encode("ascii")
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        elif body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        if token:
            headers["Authorization"] = f"Bearer {token}"
        request = urllib.request.Request(self.base_url + path, data=data, headers=headers, method=method)
        try:
            with self.opener.open(request, timeout=timeout) as response:
                return response.status, _json_or_empty(response.read()), response.headers
        except urllib.error.HTTPError as error:
            payload = _json_or_empty(error.read())
            return error.code, payload, error.headers

    # ---- Conta ----------------------------------------------------------
    def is_connected(self):
        try:
            tokens = self.store.load()
        except FyndError:
            return False
        return bool(tokens and tokens.get("refresh_token"))

    def _save_token_response(self, payload, previous_refresh=None):
        access = payload.get("access_token")
        refresh = payload.get("refresh_token") or previous_refresh
        if not isinstance(access, str) or not access or not isinstance(refresh, str) or not refresh:
            raise FyndError("O Fynd devolveu uma resposta de login incompleta.", "bad_token_response")
        try:
            expires_in = max(0, int(payload.get("expires_in", 3600)))
        except (TypeError, ValueError):
            expires_in = 3600
        tokens = {"access_token": access, "refresh_token": refresh,
                  "expires_at": self.clock() + expires_in}
        # O refresh gira: grava o novo antes de usar o access.
        self.store.save(tokens)
        return tokens

    def exchange_code(self, code, redirect_uri, verifier):
        try:
            status, payload, _headers = self._request("POST", "/api/oauth/token", form={
                "grant_type": "authorization_code", "code": code, "redirect_uri": redirect_uri,
                "code_verifier": verifier, "client_id": FYND_CLIENT_ID,
            })
        except (urllib.error.URLError, OSError) as error:
            raise FyndError("Não consegui falar com o Fynd para concluir a conexão.", "network") from error
        if status != 200:
            raise FyndError(f"O Fynd recusou a conexão ({payload.get('error') or status}). Tente de novo.",
                            str(payload.get("error") or status))
        with self._lock:
            return self._save_token_response(payload)

    def connect(self, open_browser=webbrowser.open, timeout=FYND_CONNECT_TIMEOUT, cancel=None):
        verifier = make_code_verifier()
        state = secrets.token_urlsafe(24)
        server = _CallbackServer(state)
        server.timeout = 0.5
        redirect_uri = f"http://127.0.0.1:{server.server_address[1]}/callback"
        try:
            url = build_authorize_url(redirect_uri, code_challenge(verifier), state, self.base_url)
            if not open_browser(url):
                raise FyndError("Não consegui abrir o navegador para conectar o Fynd.", "browser")
            deadline = time.monotonic() + timeout
            while server.result is None:
                if cancel is not None and cancel.is_set():
                    raise FyndError("Conexão com o Fynd cancelada.", "cancelled")
                if time.monotonic() > deadline:
                    raise FyndError("A conexão com o Fynd expirou. Tente de novo.", "timeout")
                server.handle_request()
        finally:
            server.server_close()
        result = server.result
        if result.get("error") == "state_mismatch":
            raise FyndError("A resposta do navegador não corresponde ao pedido. Conexão recusada.", "state_mismatch")
        if result.get("error") == "access_denied":
            raise FyndError("A conexão com o Fynd não foi aprovada.", "access_denied")
        if result.get("error"):
            raise FyndError("O Fynd não concluiu a conexão. Tente de novo.", result["error"])
        self.exchange_code(result["code"], redirect_uri, verifier)

    def disconnect(self):
        with self._lock:
            tokens = self.store.load()
            if tokens and tokens.get("refresh_token"):
                try:
                    self._request("POST", "/api/oauth/revoke", form={
                        "token": tokens["refresh_token"], "client_id": FYND_CLIENT_ID})
                except (urllib.error.URLError, OSError):
                    pass  # o aparelho também pode ser removido nas Configurações do Fynd
            self.store.clear()

    def _refresh(self, tokens):
        try:
            status, payload, _headers = self._request("POST", "/api/oauth/token", form={
                "grant_type": "refresh_token", "refresh_token": tokens["refresh_token"],
                "client_id": FYND_CLIENT_ID,
            })
        except (urllib.error.URLError, OSError) as error:
            raise FyndError("Não consegui falar com o Fynd. Verifique a internet.", "network") from error
        if status in (400, 401):
            self.store.clear()
            raise FyndNotConnected("A conexão com o Fynd expirou. Conecte de novo na aba Agente.", "reconnect")
        if status != 200:
            raise FyndError(f"O Fynd não renovou o acesso ({status}). Tente de novo em instantes.", str(status))
        return self._save_token_response(payload, previous_refresh=None)

    def _access_token(self, force_refresh=False, stale_token=None):
        with self._lock:
            tokens = self.store.load()
            if not tokens or not tokens.get("refresh_token"):
                raise FyndNotConnected("Conecte o Fynd na aba Agente do Ditado.", "not_connected")
            # Outro pedido já renovou depois do 401: usa o token novo.
            if force_refresh and stale_token and tokens.get("access_token") != stale_token:
                force_refresh = False
            if force_refresh or float(tokens.get("expires_at", 0)) - 60 <= self.clock():
                tokens = self._refresh(tokens)
            return tokens["access_token"]

    # ---- Pedido ---------------------------------------------------------
    def turn(self, text, client_turn_id=None):
        text = (text or "").strip()
        if not text:
            raise FyndError("Diga o pedido depois de \"Fynd\".", "empty")
        if len(text) > FYND_MAX_TEXT:
            raise FyndError("O pedido para o Fynd está longo demais (até 2000 caracteres).", "too_long")
        client_turn_id = client_turn_id or str(uuid.uuid4())
        body = {"text": text, "client_turn_id": client_turn_id}
        token = self._access_token()
        refreshed = network_retried = False
        while True:
            try:
                status, payload, headers = self._request(
                    "POST", "/api/voice/v1/turn", body=body, token=token, timeout=self.turn_timeout)
            except (urllib.error.URLError, OSError) as error:
                if not network_retried:
                    network_retried = True  # repete com o mesmo client_turn_id
                    continue
                raise FyndError("O Fynd não respondeu. Tente de novo.", "network") from error
            if status == 200:
                reply = FyndReply(payload)
                if not reply.reply:
                    raise FyndError("O Fynd respondeu sem texto.", "empty_reply")
                return reply
            if status == 401 and not refreshed:
                refreshed = True
                token = self._access_token(force_refresh=True, stale_token=token)
                continue
            raise self._turn_error(status, payload, headers)

    def _turn_error(self, status, payload, headers):
        code = str(payload.get("error") or status)
        if status == 401:
            with self._lock:
                self.store.clear()
            return FyndNotConnected("O Fynd recusou o acesso. Conecte de novo na aba Agente.", code)
        if status == 403:
            return FyndError("O assistente de voz está desligado no Fynd.", code)
        if status == 409:
            return FyndError("O Fynd ainda está cuidando do pedido anterior. Tente de novo em instantes.", code)
        if status == 413:
            return FyndError("O pedido para o Fynd está longo demais.", code)
        if status == 429:
            retry = None
            try:
                retry = max(1, int(float((headers or {}).get("Retry-After", ""))))
            except (TypeError, ValueError):
                pass
            wait = f" Tente de novo em {retry} s." if retry else " Tente de novo em instantes."
            return FyndError("Muitos pedidos ao Fynd." + wait, code, retry_after=retry)
        if status == 503:
            return FyndError("A IA do Fynd está desligada no momento.", code)
        return FyndError(f"O Fynd não conseguiu atender ({status}).", code)


# --------------------------------------------------------------------------
# Resumo curto e abertura no app do Fynd
# --------------------------------------------------------------------------

_URL_PATTERN = re.compile(r"https?://\S+")


def fynd_urls(text, base_url=FYND_BASE_URL):
    """Links do próprio Fynd na resposta, sem pontuação final."""
    prefix = base_url.rstrip("/") + "/"
    urls = []
    for raw in _URL_PATTERN.findall(text or ""):
        url = raw.rstrip(".,;:!?)]}>\"'")
        if url.startswith(prefix) and url not in urls:
            urls.append(url)
    return urls


def latest_fynd_url(conversation):
    """Link de tarefa mais recente nas respostas do Fynd, ou None."""
    for message in reversed((conversation or {}).get("messages", [])):
        if message.get("role") == "assistant":
            urls = fynd_urls(message.get("content", ""))
            if urls:
                return urls[-1]
    return None


def short_summary(text, limit=52):
    """Primeira linha útil da resposta, sem links, cortada em palavra inteira."""
    lines = []
    for line in (text or "").splitlines():
        line = _URL_PATTERN.sub("", line).strip(" \t•-*·")
        if line:
            lines.append(line)
    summary = " ".join(lines[:1]) if lines else ""
    summary = re.sub(r"\s+", " ", summary).strip()
    if len(summary) <= limit:
        return summary
    cut = summary[: limit - 1]
    if " " in cut:
        cut = cut[: cut.rfind(" ")]
    return cut.rstrip(" ,;:(") + "…"


def _fynd_app_shortcut():
    """Atalho do app do Fynd instalado pelo Chrome/Edge (PWA), se houver."""
    import os
    from pathlib import Path

    roots = [Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs",
             Path(os.environ.get("USERPROFILE", "")) / "Desktop"]
    try:
        from comtypes.client import CreateObject
        shell = CreateObject("WScript.Shell", dynamic=True)
    except Exception:
        return None
    for root in roots:
        if not root.is_dir():
            continue
        for link in root.rglob("Fynd*.lnk"):
            try:
                shortcut = shell.CreateShortcut(str(link))
                target, arguments = shortcut.TargetPath, shortcut.Arguments
            except Exception:
                continue
            if target and "--app-id=" in (arguments or "") and Path(target).exists():
                return target, arguments
    return None


def open_in_fynd(url=None, shortcut_finder=_fynd_app_shortcut, launcher=None, browser=webbrowser.open):
    """Abre a tarefa no app do Fynd; sem o app, no navegador.

    Só abre endereços do próprio Fynd, nunca outro link vindo da resposta.
    """
    import shlex
    import subprocess

    prefix = FYND_BASE_URL + "/"
    if not url or not url.startswith(prefix):
        url = FYND_BASE_URL + "/pt-BR"
    shortcut = shortcut_finder()
    if shortcut:
        target, arguments = shortcut
        command = [target] + shlex.split(arguments, posix=False) + [
            f"--app-launch-url-for-shortcuts-menu-item={url}"]
        try:
            (launcher or subprocess.Popen)(command)
            return "app"
        except OSError:
            pass
    browser(url)
    return "browser"
