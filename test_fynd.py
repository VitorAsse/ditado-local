import base64
import hashlib
import json
import queue
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import Mock, patch

import ditado_fynd as fynd
from ditado_ai import normalize_agent_conversation


class FakeFynd:
    """Servidor HTTP local que imita os endpoints do Fynd."""

    def __init__(self):
        self.requests = []
        self.turn_responses = []  # fila de (status, payload, headers)
        self.valid_refresh = {"fyr_1"}
        self.valid_access = {"fyv_1"}
        self.issued = 1
        self.revoked = []
        self.codes = {}  # code -> (challenge, redirect_uri)
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def _send(self, status, payload, headers=None):
                body = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                for key, value in (headers or {}).items():
                    self.send_header(key, value)
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):  # noqa: N802
                raw = self.rfile.read(int(self.headers.get("Content-Length", "0")))
                record = {"path": self.path, "headers": dict(self.headers)}
                if self.headers.get("Content-Type", "").startswith("application/json"):
                    record["json"] = json.loads(raw)
                else:
                    record["form"] = {k: v[0] for k, v in urllib.parse.parse_qs(raw.decode()).items()}
                fake.requests.append(record)
                self._send(*fake.handle(record))

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.base_url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    def _issue(self):
        self.issued += 1
        access, refresh = f"fyv_{self.issued}", f"fyr_{self.issued}"
        self.valid_access = {access}
        self.valid_refresh = {refresh}
        return 200, {"access_token": access, "refresh_token": refresh, "expires_in": 3600}, None

    def handle(self, record):
        form = record.get("form", {})
        if record["path"] == "/api/oauth/token":
            if form.get("client_id") != "fynd-desktop":
                return 400, {"error": "invalid_client"}, None
            if form.get("grant_type") == "authorization_code":
                challenge, redirect = self.codes.pop(form.get("code"), (None, None))
                digest = hashlib.sha256(form.get("code_verifier", "").encode()).digest()
                expected = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
                if challenge != expected or redirect != form.get("redirect_uri"):
                    return 400, {"error": "invalid_grant"}, None
                return self._issue()
            if form.get("grant_type") == "refresh_token":
                if form.get("refresh_token") not in self.valid_refresh:
                    # Reuso de refresh antigo derruba a conexão inteira.
                    self.valid_refresh, self.valid_access = set(), set()
                    return 400, {"error": "invalid_grant"}, None
                return self._issue()
        if record["path"] == "/api/oauth/revoke":
            self.revoked.append(form.get("token"))
            return 200, {}, None
        if record["path"] == "/api/voice/v1/turn":
            token = record["headers"].get("Authorization", "").removeprefix("Bearer ")
            if token not in self.valid_access:
                return 401, {"error": "unauthorized"}, None
            if self.turn_responses:
                return self.turn_responses.pop(0)
            return 200, {"turn_id": "t1", "transcript": record["json"]["text"],
                         "reply": "Anotei: ligar pro contador amanhã às 10.", "speech": "Anotei.",
                         "listen_again": False, "awaiting_confirmation": False}, None
        return 404, {"error": "not_found"}, None

    def turns(self):
        return [r for r in self.requests if r["path"] == "/api/voice/v1/turn"]


class FyndTestCase(unittest.TestCase):
    def setUp(self):
        self.server = FakeFynd()
        self.addCleanup(self.server.close)
        self.now = 1_000_000.0
        self.store = fynd.MemoryTokenStore(
            {"access_token": "fyv_1", "refresh_token": "fyr_1", "expires_at": self.now + 3600})
        self.client = fynd.FyndClient(self.store, base_url=self.server.base_url, clock=lambda: self.now)


class PkceTests(unittest.TestCase):
    def test_rfc7636_vector(self):
        verifier = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
        self.assertEqual("E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM", fynd.code_challenge(verifier))

    def test_verifier_and_challenge_shape(self):
        verifier = fynd.make_code_verifier()
        self.assertRegex(verifier, r"^[A-Za-z0-9._~-]{43,128}$")
        challenge = fynd.code_challenge(verifier)
        self.assertEqual(43, len(challenge))
        self.assertNotIn("=", challenge)

    def test_authorize_url(self):
        url = fynd.build_authorize_url("http://127.0.0.1:5123/callback", "c" * 43, "st", "https://x")
        parsed = urllib.parse.urlsplit(url)
        self.assertEqual("/pt-BR/oauth/authorize", parsed.path)
        params = dict(urllib.parse.parse_qsl(parsed.query))
        self.assertEqual("fynd-desktop", params["client_id"])
        self.assertEqual("S256", params["code_challenge_method"])
        self.assertEqual("http://127.0.0.1:5123/callback", params["redirect_uri"])
        self.assertEqual("Ditado Local", params["device_name"])
        self.assertIn("device_name=Ditado%20Local", url)


class ConnectTests(FyndTestCase):
    def setUp(self):
        super().setUp()
        self.store.clear()

    def browser(self, *, state=None, error=None):
        def open_browser(url):
            params = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
            redirect = params["redirect_uri"]
            self.assertRegex(redirect, r"^http://127\.0\.0\.1:\d+/callback$")
            self.server.codes["code-1"] = (params["code_challenge"], redirect)
            query = {"state": state if state is not None else params["state"]}
            query.update({"error": error} if error else {"code": "code-1"})

            def hit():
                try:
                    urllib.request.urlopen(redirect + "?" + urllib.parse.urlencode(query), timeout=5).read()
                except urllib.error.HTTPError:
                    pass
            threading.Thread(target=hit, daemon=True).start()
            return True
        return open_browser

    def test_connect_exchanges_code_and_stores_tokens(self):
        self.client.connect(open_browser=self.browser(), timeout=10)
        tokens = self.store.load()
        self.assertEqual("fyv_2", tokens["access_token"])
        self.assertEqual("fyr_2", tokens["refresh_token"])
        form = self.server.requests[0]["form"]
        self.assertEqual("authorization_code", form["grant_type"])
        self.assertRegex(form["code_verifier"], r"^[A-Za-z0-9._~-]{43,128}$")

    def test_wrong_state_is_rejected_without_exchanging(self):
        with self.assertRaises(fynd.FyndError) as caught:
            self.client.connect(open_browser=self.browser(state="forjado"), timeout=10)
        self.assertEqual("state_mismatch", caught.exception.code)
        self.assertEqual([], self.server.requests)
        self.assertIsNone(self.store.load())

    def test_denied_authorization(self):
        with self.assertRaises(fynd.FyndError) as caught:
            self.client.connect(open_browser=self.browser(error="access_denied"), timeout=10)
        self.assertEqual("access_denied", caught.exception.code)
        self.assertIsNone(self.store.load())

    def test_disconnect_revokes_and_clears(self):
        self.store.save({"access_token": "fyv_1", "refresh_token": "fyr_1", "expires_at": self.now + 10})
        self.client.disconnect()
        self.assertEqual(["fyr_1"], self.server.revoked)
        self.assertEqual("fynd-desktop", self.server.requests[0]["form"]["client_id"])
        self.assertIsNone(self.store.load())


class TurnTests(FyndTestCase):
    def test_sends_text_with_uuid(self):
        reply = self.client.turn("adiciona ligar pro contador amanhã às 10")
        self.assertIn("Anotei", reply.reply)
        body = self.server.turns()[0]["json"]
        self.assertEqual("adiciona ligar pro contador amanhã às 10", body["text"])
        self.assertRegex(body["client_turn_id"], r"^[0-9a-f-]{36}$")
        self.assertEqual("Bearer fyv_1", self.server.turns()[0]["headers"]["Authorization"])

    def test_new_turn_id_per_request(self):
        self.client.turn("um")
        self.client.turn("dois")
        ids = [r["json"]["client_turn_id"] for r in self.server.turns()]
        self.assertNotEqual(ids[0], ids[1])

    def test_expired_access_refreshes_with_rotation_before_turn(self):
        saved = []
        original_save = self.store.save
        self.store.save = lambda tokens: (saved.append(dict(tokens)), original_save(tokens))
        self.now += 4000
        self.client.turn("o que eu tenho pra hoje")
        self.assertEqual(["/api/oauth/token", "/api/voice/v1/turn"], [r["path"] for r in self.server.requests])
        self.assertEqual("fyr_1", self.server.requests[0]["form"]["refresh_token"])
        self.assertEqual("fyr_2", saved[0]["refresh_token"])
        self.assertEqual("Bearer fyv_2", self.server.turns()[0]["headers"]["Authorization"])
        # O refresh antigo morreu: reusar derruba a conexão.
        self.assertNotIn("fyr_1", self.server.valid_refresh)

    def test_401_refreshes_once_and_repeats_same_turn_id(self):
        self.server.valid_access = {"outro"}
        self.client.turn("conclui a tarefa do contador")
        paths = [r["path"] for r in self.server.requests]
        self.assertEqual(["/api/voice/v1/turn", "/api/oauth/token", "/api/voice/v1/turn"], paths)
        first, second = [r["json"]["client_turn_id"] for r in self.server.turns()]
        self.assertEqual(first, second)
        self.assertEqual("fyr_2", self.store.load()["refresh_token"])

    def test_second_401_asks_to_reconnect(self):
        self.server.turn_responses = []
        original = self.server.handle

        def always_401(record):
            if record["path"] == "/api/voice/v1/turn":
                return 401, {"error": "unauthorized"}, None
            return original(record)
        self.server.handle = always_401
        with self.assertRaises(fynd.FyndNotConnected):
            self.client.turn("desfaz")
        self.assertIsNone(self.store.load())

    def test_rejected_refresh_requires_reconnect(self):
        self.server.valid_refresh = set()
        self.now += 4000
        with self.assertRaises(fynd.FyndNotConnected):
            self.client.turn("desfaz")
        self.assertIsNone(self.store.load())
        self.assertEqual([], self.server.turns())

    def test_409_busy(self):
        self.server.turn_responses = [(409, {"error": "busy"}, None)]
        with self.assertRaises(fynd.FyndError) as caught:
            self.client.turn("desfaz")
        self.assertEqual("busy", caught.exception.code)
        self.assertIn("pedido anterior", str(caught.exception))

    def test_429_respects_retry_after(self):
        self.server.turn_responses = [(429, {"error": "rate_limited"}, {"Retry-After": "7"})]
        with self.assertRaises(fynd.FyndError) as caught:
            self.client.turn("desfaz")
        self.assertEqual(7, caught.exception.retry_after)
        self.assertIn("7 s", str(caught.exception))
        self.assertEqual(1, len(self.server.turns()))

    def test_503_and_403_messages(self):
        self.server.turn_responses = [(503, {"error": "ai_off"}, None), (403, {"error": "voice_disabled"}, None)]
        with self.assertRaises(fynd.FyndError) as off:
            self.client.turn("a")
        with self.assertRaises(fynd.FyndError) as disabled:
            self.client.turn("b")
        self.assertEqual("ai_off", off.exception.code)
        self.assertEqual("voice_disabled", disabled.exception.code)

    def test_network_retry_reuses_turn_id(self):
        real_open = self.client.opener.open
        calls = []

        def flaky(request, timeout=None):
            calls.append(json.loads(request.data))
            if len(calls) == 1:
                raise urllib.error.URLError("timed out")
            return real_open(request, timeout=timeout)
        self.client.opener = Mock(open=flaky)
        self.client.turn("adiciona algo")
        self.assertEqual(2, len(calls))
        self.assertEqual(calls[0]["client_turn_id"], calls[1]["client_turn_id"])

    def test_explicit_turn_id_is_kept(self):
        self.client.turn("x", client_turn_id="11111111-1111-4111-8111-111111111111")
        self.assertEqual("11111111-1111-4111-8111-111111111111", self.server.turns()[0]["json"]["client_turn_id"])

    def test_no_calls_without_connected_account(self):
        self.store.clear()
        self.assertFalse(self.client.is_connected())
        with self.assertRaises(fynd.FyndNotConnected):
            self.client.turn("adiciona comprar ração")
        self.assertEqual([], self.server.requests)

    def test_rejects_text_over_limit_without_calling(self):
        with self.assertRaises(fynd.FyndError):
            self.client.turn("a" * 2001)
        self.assertEqual([], self.server.requests)


class TriggerTests(unittest.TestCase):
    def test_trigger_at_start_is_stripped(self):
        for spoken in ("Fynd, adiciona ligar pro contador amanhã às 10",
                       "Find, adiciona ligar pro contador amanhã às 10",
                       "Fin. Adiciona ligar pro contador amanhã às 10",
                       "Faind adiciona ligar pro contador amanhã às 10",
                       "Find adiciona ligar pro contador amanhã às 10"):
            self.assertEqual("Adiciona ligar pro contador amanhã às 10", fynd.strip_fynd_trigger(spoken), spoken)

    def test_questions_and_undo(self):
        self.assertEqual("O que eu tenho pra hoje?", fynd.strip_fynd_trigger("Fynd, o que eu tenho pra hoje?"))
        self.assertEqual("Desfaz.", fynd.strip_fynd_trigger("Fynd, desfaz."))

    def test_phrase_triggers_keep_text(self):
        for spoken in ("Adiciona tarefa revisar contrato", "Nova tarefa: pagar boleto",
                       "Anota tarefa comprar pão", "Minhas tarefas de amanhã"):
            self.assertEqual(spoken, fynd.strip_fynd_trigger(spoken))

    def test_trigger_in_the_middle_is_ignored(self):
        for spoken in ("Traduza isso e depois Fynd adiciona", "Use o Fynd para isso",
                       "Resume e adiciona tarefa no final", "Find the bug in this code",
                       "Fine, make it shorter", "Finalize o texto"):
            self.assertIsNone(fynd.strip_fynd_trigger(spoken), spoken)

    def test_bare_trigger_asks_for_request(self):
        self.assertEqual("", fynd.strip_fynd_trigger("Fynd."))

    def test_selection_only_for_this_requests(self):
        self.assertEqual("Adiciona pão", fynd.attach_selection("Adiciona pão", "texto qualquer"))
        combined = fynd.attach_selection("Transforma isso em tarefa", "Revisar contrato da Acme")
        self.assertTrue(combined.endswith("Texto selecionado:\nRevisar contrato da Acme"))
        long_text = fynd.attach_selection("Transforma isso em tarefa", "x" * 5000)
        self.assertLessEqual(len(long_text), fynd.FYND_MAX_TEXT)


class LocalTaskGuardTests(unittest.TestCase):
    def test_task_requests_without_trigger_are_detected(self):
        for spoken in ("me lembra de ligar pro contador amanhã", "Me lembre de pagar o boleto",
                       "Lembra de comprar ração", "O que eu tenho pra hoje?",
                       "o que é que eu tenho amanhã", "Quais são minhas tarefas?",
                       "Conclui a tarefa do contador", "Marca a tarefa do boleto como feita",
                       "Adiciona na minha lista comprar pão", "Cria um lembrete pra sexta",
                       "Adiciona tarefa revisar contrato",
                       "Na tarefa de Feature de Revisar Teste AB de Landing Pages, adicione a instrução de dançar ragatanga.",
                       "Adicione a instrução de dançar ragatanga na tarefa de landing pages"):
            self.assertTrue(fynd.looks_like_task_request(spoken), spoken)

    def test_writing_and_questions_are_not_task_requests(self):
        for spoken in ("Escreva um e-mail dizendo que concluí o projeto", "Traduza para inglês",
                       "Como organizo minhas tarefas?", "O que é um contador?",
                       "Resuma esse texto", "Olá!"):
            self.assertFalse(fynd.looks_like_task_request(spoken), spoken)

    def test_task_claims_are_detected_only_for_tasks(self):
        for reply in ("Pronto, anotei a tarefa.", "Lembrete criado para amanhã às 10.",
                      "Vou te lembrar amanhã.", "Criei a tarefa no Fynd.",
                      "A tarefa foi concluída."):
            self.assertTrue(fynd.claims_task_action(reply), reply)
        for reply in ("Concluí o projeto ontem e mando o relatório.", "Olá! Como posso ajudar?",
                      "Mudei o tom do e-mail para ficar mais formal."):
            self.assertFalse(fynd.claims_task_action(reply), reply)

    def test_echo_is_never_shown_as_an_answer(self):
        self.assertEqual(fynd.LOCAL_ECHO_NOTICE,
                         fynd.guard_local_task_reply("Muda o fundo para azul.", "Muda o fundo para azul"))
        self.assertEqual(fynd.LOCAL_TASK_NOTICE,
                         fynd.guard_local_task_reply("Inclui um lembrete no fim.", "Inclui um lembrete no fim."))
        self.assertEqual("Azul combina.", fynd.guard_local_task_reply("Muda o fundo para azul.", "Azul combina."))

    def test_guard_replaces_with_fynd_hint(self):
        self.assertEqual(fynd.LOCAL_TASK_NOTICE,
                         fynd.guard_local_task_reply("me lembra de ligar pro contador", "Anotado!"))
        self.assertEqual(fynd.LOCAL_TASK_NOTICE,
                         fynd.guard_local_task_reply("Organize meu dia", "Pronto, criei a tarefa."))
        self.assertEqual("Bom dia!", fynd.guard_local_task_reply("Olá", "Bom dia!"))
        self.assertIn('"Fynd', fynd.LOCAL_TASK_NOTICE)
        self.assertNotIn("Telegram", fynd.LOCAL_TASK_NOTICE)


class ConversationTests(unittest.TestCase):
    def reply(self, text, confirm=False):
        return fynd.FyndReply({"reply": text, "awaiting_confirmation": confirm})

    def test_conversation_survives_normalization(self):
        conversation = fynd.fynd_conversation(None, "Adiciona pão", self.reply("Anotei.", True))
        normalized = normalize_agent_conversation(conversation)
        self.assertEqual("fynd", normalized["kind"])
        self.assertTrue(fynd.awaiting_confirmation(normalized))
        follow = fynd.fynd_conversation(normalized, "sim", self.reply("Feito."))
        self.assertEqual(4, len(normalize_agent_conversation(follow)["messages"]))
        self.assertFalse(fynd.awaiting_confirmation(follow))

    def test_long_conversation_keeps_latest_turns(self):
        conversation = None
        for index in range(12):
            conversation = fynd.fynd_conversation(conversation, f"p{index}", self.reply(f"r{index}"))
        self.assertIsNotNone(normalize_agent_conversation(conversation))
        self.assertEqual("r11", conversation["messages"][-1]["content"])


class OpenInFyndTests(unittest.TestCase):
    REPLY = ("• Dançar Macarena (criada em Pessoal), dia quarta-feira, 09/12.\n"
             "https://ops.agencifyapp.com/pt-BR/tasks/2978afb7-42d1-431c-adcc-7e53d50473f2")

    def test_summary_has_no_link_and_cuts_on_word(self):
        self.assertEqual("Dançar Macarena (criada em Pessoal), dia quarta-feira, 09/12.",
                         fynd.short_summary(self.REPLY, 80))
        short = fynd.short_summary(self.REPLY, 40)
        self.assertLessEqual(len(short), 40)
        self.assertTrue(short.endswith("…"))
        self.assertNotIn("http", short)
        self.assertEqual("Dançar Macarena (criada em Pessoal), dia…", fynd.short_summary(self.REPLY, 42))

    def test_only_fynd_links_are_used(self):
        text = self.REPLY + "\nVeja https://exemplo.com/tasks/1. e https://ops.agencifyapp.com/pt-BR/tasks/abc."
        self.assertEqual(["https://ops.agencifyapp.com/pt-BR/tasks/2978afb7-42d1-431c-adcc-7e53d50473f2",
                          "https://ops.agencifyapp.com/pt-BR/tasks/abc"], fynd.fynd_urls(text))

    def test_latest_task_link_in_conversation(self):
        conversation = fynd.fynd_conversation(None, "a", fynd.FyndReply({"reply": self.REPLY}))
        conversation = fynd.fynd_conversation(conversation, "b", fynd.FyndReply({"reply": "Feito."}))
        self.assertTrue(fynd.latest_fynd_url(conversation).endswith("7e53d50473f2"))
        self.assertIsNone(fynd.latest_fynd_url(None))

    def test_opens_task_in_installed_app(self):
        launched = []
        result = fynd.open_in_fynd(
            "https://ops.agencifyapp.com/pt-BR/tasks/x",
            shortcut_finder=lambda: ("C:/chrome_proxy.exe", " --profile-directory=Default --app-id=abc"),
            launcher=launched.append, browser=Mock())
        self.assertEqual("app", result)
        self.assertEqual(["C:/chrome_proxy.exe", "--profile-directory=Default", "--app-id=abc",
                          "--app-launch-url-for-shortcuts-menu-item=https://ops.agencifyapp.com/pt-BR/tasks/x"],
                         launched[0])

    def test_without_app_opens_browser_and_never_foreign_links(self):
        browser = Mock()
        self.assertEqual("browser", fynd.open_in_fynd("https://evil.example/x", shortcut_finder=lambda: None,
                                                      browser=browser))
        browser.assert_called_once_with("https://ops.agencifyapp.com/pt-BR")


class AppRoutingTests(unittest.TestCase):
    def setUp(self):
        from test_ditado_local import DITADO_LOCAL as ui
        self.ui = ui

    def app(self, selection="", chat_conversation=None):
        app = object.__new__(self.ui.DitadoLocalApp)
        app.fynd = Mock()
        app.selection_ready = threading.Event()
        app.selection_ready.set()
        app.agent_selection_cancelled = threading.Event()
        app.agent_selected_text = selection
        app.agent_chat_entry_id = "entry-1"
        app.agent_chat_window = None
        if chat_conversation is not None:
            app.agent_chat_window = Mock(closed=False, conversation=chat_conversation)
        app.events = queue.SimpleQueue()
        app.history = Mock(path="profile-a")
        return app

    def fynd_chat(self, confirm=False):
        return normalize_agent_conversation(fynd.fynd_conversation(
            None, "Adiciona pão", fynd.FyndReply({"reply": "Anotei.", "awaiting_confirmation": confirm})))

    def test_hotkey_without_trigger_stays_local(self):
        app = self.app(selection="texto")
        self.assertIsNone(app._fynd_request_for_agent("Traduza para inglês"))

    def test_hotkey_with_trigger_goes_to_fynd_without_selection(self):
        app = self.app(selection="Contrato Acme")
        request = app._fynd_request_for_agent("Fynd, adiciona comprar ração amanhã no pessoal")
        self.assertEqual("Adiciona comprar ração amanhã no pessoal", request["text"])
        self.assertIsNone(request["conversation"])

    def test_hotkey_sends_selection_for_transform_requests(self):
        app = self.app(selection="Contrato Acme")
        request = app._fynd_request_for_agent("Fynd, transforma isso em tarefa")
        self.assertIn("Contrato Acme", request["text"])

    def test_open_fynd_chat_continues_without_trigger(self):
        app = self.app(chat_conversation=self.fynd_chat())
        request = app._fynd_request_for_agent("desfaz")
        self.assertEqual("desfaz", request["text"])
        self.assertEqual("entry-1", request["entry_id"])

    def test_open_fynd_chat_with_selection_goes_local_unless_confirming(self):
        app = self.app(selection="texto", chat_conversation=self.fynd_chat())
        self.assertIsNone(app._fynd_request_for_agent("Traduza para inglês"))
        app = self.app(selection="texto", chat_conversation=self.fynd_chat(confirm=True))
        self.assertEqual("sim", app._fynd_request_for_agent("sim")["text"])

    def test_chat_routing(self):
        app = self.app()
        self.assertEqual("Adiciona pão", app._fynd_text_for_chat(None, "Fynd, adiciona pão"))
        self.assertIsNone(app._fynd_text_for_chat(None, "Escreva um e-mail"))
        self.assertEqual("sim", app._fynd_text_for_chat(self.fynd_chat(), "sim"))
        ollama = {"kind": "free", "messages": []}
        self.assertEqual("Adiciona pão", app._fynd_text_for_chat(ollama, "Fynd, adiciona pão"))
        self.assertIsNone(app._fynd_text_for_chat(ollama, "Deixa mais curto"))
        prefilled = app._fynd_text_for_chat(None, "Revisar contrato Acme\nFynd, transforma isso em tarefa")
        self.assertTrue(prefilled.startswith("Transforma isso em tarefa"))
        self.assertIn("Revisar contrato Acme", prefilled)

    @staticmethod
    def config(by_default=True):
        config = Mock()
        config.get.side_effect = lambda key, default=None: (
            by_default if key == "fynd_default_agent" else default)
        return config

    def transcribing_app(self, spoken, by_default=True):
        from types import SimpleNamespace
        app = self.app()
        app._ensure_whisper_model = Mock()
        app.config = self.config(by_default)
        app._resample_to_16khz = Mock(return_value=self.ui.np.zeros(16000))
        app.model = Mock()
        app.model.transcribe.return_value = ([SimpleNamespace(text=spoken)], {})
        return app

    def test_agent_prompt_is_kept_before_fynd_fails(self):
        app = self.transcribing_app("Fynd, cria três tarefas e conclui a do contador")
        app.fynd.turn.side_effect = fynd.FyndError("O Fynd não respondeu. Tente de novo.")
        app._transcribe_and_process(self.ui.np.zeros(16000), "agent")
        events = []
        while not app.events.empty():
            events.append(app.events.get())
        names = [name for name, _payload in events]
        self.assertEqual(("agent_prompt", "Fynd, cria três tarefas e conclui a do contador"), events[0])
        self.assertEqual("error", names[-1])

    def test_agent_prompt_is_kept_before_local_agent_fails(self):
        app = self.transcribing_app("Traduza para inglês")
        app._transcribe_and_process(self.ui.np.zeros(16000), "agent")
        first = app.events.get()
        self.assertEqual(("agent_prompt", "Traduza para inglês"), first)

    def test_preserve_agent_prompt_copies_text(self):
        app = self.app()
        app._copy_to_clipboard = Mock()
        app._preserve_agent_prompt("  Fynd, adiciona pão  ")
        app._copy_to_clipboard.assert_called_once_with("Fynd, adiciona pão")
        app._copy_to_clipboard.reset_mock()
        app._preserve_agent_prompt("   ")
        app._copy_to_clipboard.assert_not_called()

    def test_chat_voice_is_copied_even_when_chat_closed(self):
        app = self.app()
        app._copy_to_clipboard = Mock()
        app.overlay = Mock()
        app._finish_chat_voice((("entry-1", "profile-a"), "Fynd, remarca a reunião"))
        app._copy_to_clipboard.assert_called_once_with("Fynd, remarca a reunião")

    def test_chat_turn_posts_reply_event(self):
        app = self.app()
        app.fynd.turn.return_value = fynd.FyndReply({"reply": "Anotei."})
        with patch.object(self.ui.threading, "Thread") as worker:
            app._send_fynd_chat_turn("draft:1", None, "Adiciona pão", "profile-a")
            worker.call_args.kwargs["target"]()
        event, payload = app.events.get_nowait()
        self.assertEqual("agent_chat_reply", event)
        self.assertEqual("fynd", payload[2]["kind"])

    def test_chat_turn_reply_is_shown_exactly_as_received(self):
        app = self.app()
        app.ollama = Mock()
        raw = "Hoje: 2 tarefas — revisar contrato Acme e ligar pro contador."
        app.fynd.turn.return_value = fynd.FyndReply({"reply": raw})
        with patch.object(self.ui.threading, "Thread") as worker:
            app._send_fynd_chat_turn("draft:1", None, "O que eu tenho pra hoje?", "profile-a")
            worker.call_args.kwargs["target"]()
        _event, payload = app.events.get_nowait()
        self.assertEqual(raw, payload[1])
        self.assertEqual(raw, payload[2]["messages"][-1]["content"])
        self.assertEqual([], app.ollama.mock_calls)

    def test_hotkey_reply_is_shown_exactly_as_received(self):
        app = self.transcribing_app("Fynd, o que eu tenho pra hoje?")
        app.ollama = Mock()
        raw = "Hoje: 2 tarefas — revisar contrato Acme e ligar pro contador."
        app.fynd.turn.return_value = fynd.FyndReply({"reply": raw})
        app._transcribe_and_process(self.ui.np.zeros(16000), "agent")
        events = []
        while not app.events.empty():
            events.append(app.events.get())
        name, payload = events[-1]
        self.assertEqual("fynd_hotkey_reply", name)
        self.assertEqual(raw, payload[2])
        self.assertEqual(raw, payload[1]["messages"][-1]["content"])
        app.fynd.turn.assert_called_once_with("O que eu tenho pra hoje?")
        self.assertEqual([], app.ollama.mock_calls)

    def test_confirmation_goes_to_fynd_even_with_selection(self):
        app = self.app(selection="texto selecionado", chat_conversation=self.fynd_chat(confirm=True))
        request = app._fynd_request_for_agent("Sim")
        self.assertEqual("Sim", request["text"])
        self.assertNotIn("texto selecionado", request["text"])
        self.assertEqual("entry-1", request["entry_id"])
        self.assertEqual("sim", app._fynd_text_for_chat(self.fynd_chat(confirm=True), "sim"))

    def test_hotkey_task_request_without_trigger_never_reaches_ollama_or_fynd(self):
        for spoken in ("me lembra de ligar pro contador amanhã", "O que eu tenho pra hoje?"):
            app = self.transcribing_app(spoken, by_default=False)
            app.ollama = Mock()
            app.agent_selected_text = "texto selecionado"
            app._transcribe_and_process(self.ui.np.zeros(16000), "agent")
            events = []
            while not app.events.empty():
                events.append(app.events.get())
            self.assertEqual(("error", fynd.LOCAL_TASK_NOTICE), events[-1], spoken)
            app.fynd.turn.assert_not_called()
            self.assertEqual([], app.ollama.mock_calls)

    def chat_app(self, by_default=True):
        app = self.app()
        app.ollama = Mock()
        app.config = self.config(by_default)
        return app

    def test_chat_task_request_without_trigger_gets_hint_without_ollama(self):
        app = self.chat_app(by_default=False)
        app._send_agent_chat_follow_up("draft:1", None, "me lembra de ligar pro contador amanhã")
        event, payload = app.events.get_nowait()
        self.assertEqual("agent_chat_reply", event)
        self.assertEqual(fynd.LOCAL_TASK_NOTICE, payload[1])
        self.assertEqual("free", payload[2]["kind"])
        self.assertIsNotNone(normalize_agent_conversation(payload[2]))
        app.fynd.turn.assert_not_called()
        self.assertEqual([], app.ollama.mock_calls)

    def test_local_reply_claiming_a_task_is_replaced(self):
        app = self.chat_app(by_default=False)
        conversation = normalize_agent_conversation({
            "kind": "free", "version": fynd.AGENT_CONVERSATION_VERSION, "original_text": "",
            "system_prompt": "Agente local", "rules_context": "",
            "messages": [{"role": "user", "content": "Organize meu dia"},
                         {"role": "assistant", "content": "Pronto, criei a tarefa."}]})
        app.ollama.start_free_conversation.return_value = ("Pronto, criei a tarefa.", conversation)
        with patch.object(self.ui.threading, "Thread") as worker:
            app._send_agent_chat_follow_up("draft:1", None, "Organize meu dia")
            worker.call_args.kwargs["target"]()
        event, payload = app.events.get_nowait()
        self.assertEqual("agent_chat_reply", event)
        notice = "Nada foi salvo. Para guardar no Fynd, comece o pedido com \"Fynd\"."
        self.assertEqual(notice, payload[1])
        self.assertEqual(notice, payload[2]["messages"][-1]["content"])

    # Fynd como destino padrão do modo agente (decisão de 14/12/2026)

    def hotkey_events(self, app):
        app._transcribe_and_process(self.ui.np.zeros(16000), "agent")
        events = []
        while not app.events.empty():
            events.append(app.events.get())
        return events

    def test_default_hotkey_task_goes_to_fynd_with_full_text(self):
        spoken = "Anota as duas reuniões que eu tenho hoje no Fynd, uma às duas pm e outra às três pm"
        app = self.transcribing_app(spoken)
        app.ollama = Mock()
        app.fynd.turn.return_value = fynd.FyndReply({"reply": "Criei Reunião às 14h e Reunião às 15h."})
        events = self.hotkey_events(app)
        app.fynd.turn.assert_called_once_with(spoken)
        self.assertEqual("fynd_hotkey_reply", events[-1][0])
        self.assertEqual("Criei Reunião às 14h e Reunião às 15h.", events[-1][1][2])
        self.assertEqual([], app.ollama.mock_calls)

    def test_default_hotkey_without_trigger_goes_to_fynd(self):
        for spoken in ("me lembra de ligar pro contador amanhã às 10", "o que eu tenho pra hoje?",
                       "conclui a tarefa do contador", "anota duas reuniões hoje, uma às duas e outra às três"):
            app = self.transcribing_app(spoken)
            app.ollama = Mock()
            app.fynd.turn.return_value = fynd.FyndReply({"reply": "Feito."})
            self.hotkey_events(app)
            app.fynd.turn.assert_called_once_with(spoken)
            self.assertEqual([], app.ollama.mock_calls, spoken)

    def test_default_hotkey_text_requests_with_selection_stay_local(self):
        for spoken in ("reescreve isso mais formal", "traduz pro inglês"):
            app = self.app(selection="Oi, tudo bem?")
            app.config = self.config()
            self.assertIsNone(app._fynd_request_for_agent(spoken), spoken)
            app.fynd.turn.assert_not_called()

    def test_default_selection_to_task_goes_with_selection(self):
        app = self.app(selection="Revisar contrato da Acme")
        app.config = self.config()
        request = app._fynd_request_for_agent("transforma isso em tarefa")
        self.assertIn("Revisar contrato da Acme", request["text"])

    def test_weak_trigger_at_start_is_removed(self):
        app = self.app()
        app.config = self.config()
        request = app._fynd_request_for_agent("Find, adiciona comprar ração no pessoal")
        self.assertEqual("Adiciona comprar ração no pessoal", request["text"])

    def test_general_requests_stay_with_the_local_agent(self):
        for spoken in ("qual a capital da Austrália?", "Me dá três ideias de título para um post",
                       "escreve um e-mail chamando o time pra reunião de sexta",
                       "como funciona a fotossíntese?", "explica a conclusão desse artigo"):
            app = self.app()
            app.config = self.config()
            self.assertIsNone(app._fynd_request_for_agent(spoken), spoken)
            self.assertIsNone(fynd.route_agent_request(spoken), spoken)
        for spoken, selection in (("melhora esse texto", "abc"), ("o que você acha disso?", "Proposta")):
            self.assertIsNone(fynd.route_agent_request(spoken, selection), spoken)

    def test_hotkey_general_question_never_calls_fynd(self):
        app = self.transcribing_app("qual a capital da Austrália?")
        app.ollama = Mock()
        app.ollama.start_free_conversation.return_value = ("Canberra.", normalize_agent_conversation({
            "kind": "free", "version": fynd.AGENT_CONVERSATION_VERSION, "original_text": "",
            "system_prompt": "Agente local", "rules_context": "",
            "messages": [{"role": "user", "content": "qual a capital da Austrália?"},
                         {"role": "assistant", "content": "Canberra."}]}))
        app.capture_error = ""
        app.config.get_skills.return_value = []
        app.config.get_rules.return_value = []
        events = self.hotkey_events(app)
        app.fynd.turn.assert_not_called()
        self.assertEqual("free_hotkey_reply", events[-1][0])
        self.assertEqual("Canberra.", events[-1][1][1])

    def test_open_fynd_chat_only_takes_short_follow_ups(self):
        app = self.app(chat_conversation=self.fynd_chat())
        app.config = self.config()
        self.assertIsNone(app._fynd_request_for_agent("qual a capital da Austrália?"))
        self.assertEqual("sim", app._fynd_request_for_agent("sim")["text"])
        self.assertEqual("muda pra 15h", app._fynd_request_for_agent("muda pra 15h")["text"])
        self.assertEqual("o que eu tenho amanhã?", app._fynd_request_for_agent("o que eu tenho amanhã?")["text"])

    def test_not_connected_sends_nothing_and_asks_to_connect(self):
        app = self.transcribing_app("me lembra de ligar pro contador amanhã às 10")
        app.ollama = Mock()
        app.fynd.is_connected.return_value = False
        events = self.hotkey_events(app)
        self.assertEqual(("error", fynd.FYND_CONNECT_NOTICE), events[-1])
        app.fynd.turn.assert_not_called()
        self.assertEqual([], app.ollama.mock_calls)
        chat = self.chat_app()
        chat.fynd.is_connected.return_value = False
        chat._send_agent_chat_follow_up("draft:1", None, "o que eu tenho pra hoje?")
        self.assertEqual(("agent_chat_error", ("draft:1", fynd.FYND_CONNECT_NOTICE)), chat.events.get_nowait())
        chat.fynd.turn.assert_not_called()

    def test_switch_off_keeps_trigger_only_rule(self):
        app = self.app()
        app.config = self.config(by_default=False)
        self.assertIsNone(app._fynd_request_for_agent("o que eu tenho pra hoje?"))
        self.assertIsNone(app._fynd_request_for_agent("Anota a reunião no Fynd"))
        self.assertEqual("O que eu tenho pra hoje?",
                         app._fynd_request_for_agent("Fynd, o que eu tenho pra hoje?")["text"])
        self.assertIsNone(app._fynd_text_for_chat(None, "o que eu tenho pra hoje?"))

    def test_fynd_anywhere_in_chat_goes_to_fynd(self):
        app = self.chat_app()
        self.assertEqual("Anota a reunião das 14h no Fynd",
                         app._fynd_text_for_chat(None, "Anota a reunião das 14h no Fynd"))

    def test_ollama_asking_task_details_is_resent_to_fynd(self):
        app = self.chat_app()
        conversation = normalize_agent_conversation({
            "kind": "free", "version": fynd.AGENT_CONVERSATION_VERSION, "original_text": "",
            "system_prompt": "Agente local", "rules_context": "",
            "messages": [{"role": "user", "content": "Revisa a pauta da reunião"},
                         {"role": "assistant", "content": "Qual o nome do evento e quem são os participantes?"}]})
        app.ollama.start_free_conversation.return_value = (
            "Qual o nome do evento e quem são os participantes?", conversation)
        app.fynd.turn.return_value = fynd.FyndReply({"reply": "Criei Reunião às 14h."})
        with patch.object(self.ui.threading, "Thread") as worker:
            app._send_agent_chat_follow_up("draft:1", None, "Revisa a pauta da reunião")
            worker.call_args.kwargs["target"]()
        event, payload = app.events.get_nowait()
        self.assertEqual("agent_chat_reply", event)
        self.assertEqual("Criei Reunião às 14h.", payload[1])
        self.assertEqual("fynd", payload[2]["kind"])

    # Bug de 14/12/2026: "Anota para eu comer salada hoje de noite." respondeu
    # "Anotado:" pelo Ollama e nada foi gravado no Fynd.

    TO_FYND = ("Anota para eu comer salada hoje de noite.",
               "anota aí que preciso comprar ração",
               "não deixa eu esquecer de pagar o contador sexta",
               "coloca pra eu ligar pro João amanhã")
    STAY_LOCAL = (("me dá ideias de salada para hoje à noite", ""),
                  ("melhora esse texto", "Texto selecionado qualquer"),
                  ("escreve um e-mail chamando o time pra reunião de sexta", ""),
                  ("qual a capital da Austrália?", ""))

    def free_conversation(self, request, reply):
        return normalize_agent_conversation({
            "kind": "free", "version": fynd.AGENT_CONVERSATION_VERSION, "original_text": "",
            "system_prompt": "Agente local", "rules_context": "",
            "messages": [{"role": "user", "content": request},
                         {"role": "assistant", "content": reply}]})

    def test_save_intent_goes_to_fynd_from_hotkey(self):
        for spoken in self.TO_FYND:
            app = self.transcribing_app(spoken)
            app.ollama = Mock()
            app.fynd.turn.return_value = fynd.FyndReply({"reply": "Criei a tarefa."})
            events = self.hotkey_events(app)
            app.fynd.turn.assert_called_once_with(spoken)
            self.assertEqual("fynd_hotkey_reply", events[-1][0], spoken)
            app.ollama.start_free_conversation.assert_not_called()

    def test_save_intent_goes_to_fynd_from_agent_window(self):
        for typed in self.TO_FYND:
            app = self.chat_app()
            with patch.object(self.ui.threading, "Thread") as worker:
                app._send_agent_chat_follow_up("draft:1", None, typed)
                worker.call_args.kwargs["target"]()
            app.fynd.turn.assert_called_once_with(typed)
            app.ollama.start_free_conversation.assert_not_called()

    def test_general_requests_stay_local_from_hotkey_and_window(self):
        for request, selection in self.STAY_LOCAL:
            app = self.app(selection=selection)
            app.config = self.config()
            app.ollama = Mock()
            app.ollama.chat.return_value = "local"
            self.assertIsNone(app._fynd_request_for_agent(request), request)
            if not selection:
                self.assertIsNone(app._fynd_text_for_chat(None, request), request)
            app.fynd.turn.assert_not_called()

    def test_local_anotado_never_reaches_the_screen_hotkey(self):
        app = self.transcribing_app("Organiza meu jantar de hoje")
        app.ollama = Mock()
        app.ollama.chat.return_value = "local"
        app.capture_error = ""
        app.config.get_skills.return_value = []
        app.config.get_rules.return_value = []
        app.ollama.start_free_conversation.return_value = (
            "Anotado: vou comer salada hoje à noite.",
            self.free_conversation("Organiza meu jantar de hoje", "Anotado: vou comer salada hoje à noite."))
        app.fynd.turn.return_value = fynd.FyndReply({"reply": "Criei Comer salada, hoje às 20h."})
        events = self.hotkey_events(app)
        shown = [str(payload) for _event, payload in events]
        self.assertFalse(any("Anotado" in text for text in shown))
        app.fynd.turn.assert_called_once_with("Organiza meu jantar de hoje")
        self.assertEqual("fynd_hotkey_reply", events[-1][0])
        self.assertEqual("Criei Comer salada, hoje às 20h.", events[-1][1][2])

    def test_local_anotado_never_reaches_the_screen_window(self):
        cases = (
            (True, None, "Criei Comer salada, hoje às 20h."),
            (False, None, "Nada foi salvo. " + fynd.FYND_CONNECT_NOTICE),
            (True, fynd.FyndError("O Fynd não respondeu. Tente de novo."),
             "Nada foi salvo: O Fynd não respondeu. Tente de novo."),
        )
        for connected, failure, expected in cases:
            app = self.chat_app()
            app.fynd.is_connected.return_value = connected
            app.ollama.chat.return_value = "local"
            app.ollama.start_free_conversation.return_value = (
                "Anotado: vou comer salada hoje à noite.",
                self.free_conversation("Organiza meu jantar de hoje", "Anotado: vou comer salada hoje à noite."))
            if failure:
                app.fynd.turn.side_effect = failure
            else:
                app.fynd.turn.return_value = fynd.FyndReply({"reply": expected})
            with patch.object(self.ui.threading, "Thread") as worker:
                app._send_agent_chat_follow_up("draft:1", None, "Organiza meu jantar de hoje")
                worker.call_args.kwargs["target"]()
            event, payload = app.events.get_nowait()
            self.assertEqual("agent_chat_reply", event)
            self.assertEqual(expected, payload[1])
            self.assertNotIn("Anotado", str(payload))

    def test_drafts_may_say_anotei(self):
        self.assertFalse(fynd.claims_task_action("Oi Ana, anotei seu pedido e retorno amanhã.", writing=True))
        self.assertTrue(fynd.claims_task_action("Anotado: vou comer salada hoje à noite."))
        self.assertFalse(fynd.claims_task_action("Nada foi salvo. " + fynd.FYND_CONNECT_NOTICE))

    def test_obligation_with_date_uses_closed_classifier(self):
        text = "preciso pagar o boleto amanhã"
        self.assertIsNotNone(fynd.route_agent_request(text, "", True, lambda _t: "fynd"))
        self.assertIsNone(fynd.route_agent_request(text, "", True, lambda _t: "local"))
        def broken(_t):
            raise RuntimeError("ollama fora")
        self.assertIsNone(fynd.route_agent_request(text, "", True, broken))
        self.assertIsNone(fynd.route_agent_request("qual a capital da Austrália?", "", True, lambda _t: "fynd"))

    def test_chat_turn_error_is_shown_verbatim(self):
        app = self.app()
        app.fynd.turn.side_effect = fynd.FyndError("O Fynd ainda está cuidando do pedido anterior.", "busy")
        with patch.object(self.ui.threading, "Thread") as worker:
            app._send_fynd_chat_turn("draft:1", None, "Adiciona pão", "profile-a")
            worker.call_args.kwargs["target"]()
        self.assertEqual(("fynd_chat_error", ("draft:1", "O Fynd ainda está cuidando do pedido anterior.")),
                         app.events.get_nowait())


if __name__ == "__main__":
    unittest.main()
