"""Setzt die Anwendung zusammen (Composition Root): hier – und nur hier – entsteht jedes Objekt.

Alle anderen Klassen bekommen ihre Abhängigkeiten übergeben; Tests tauschen so z.B. Datenbank,
Mailversand oder Benachrichtigungen aus.
"""
import logging

import httpx

from openai import AsyncOpenAI

from .agent import ChatAgent, SystemPrompt, ToolRegistry
from .agent.privacy import Pseudonymizer
from .agent.speech import Transcriber
from .config import Settings
from .domain.notifications import Notifier
from .mail import BackgroundMailNotifier, ConsoleTransport, GraphTransport, Mailer, MailTransport, SmtpTransport
from .services import (AdminContact, AdminPolicy, ApiKeyService, EmailDirectory, FamilyService, InvitationService, LoginCodeService,
                       MailRateLimiter, Guardianship, PasskeyService, PersonRemovalService, PersonResolver, Presence, QuestionService, RelationService, RemovalNotices,
                       BirthdayService, WishListByMail,
                       SessionService, WishService)
from .storage import (ApiKeyRepository, ChatRepository, Database, InviteRepository, LoginCodeRepository, MailLog,
                      MessageRepository,
                      PasskeyChallengeRepository, PasskeyRepository, PersonRepository, RelationRepository,
                      SessionRepository, WishRepository)

log = logging.getLogger("uvicorn.error")


class Container:
    def __init__(self, settings: Settings, *, database: Database | None = None, notifier: Notifier | None = None,
                 mail_transport: MailTransport | None = None, llm_client: AsyncOpenAI | None = None,
                 speech_client: httpx.AsyncClient | None = None):
        self.settings = settings
        db = self.database = database or Database(settings.db_path)

        persons = PersonRepository(db)
        wishes = WishRepository(db)
        invites = InviteRepository(db)
        codes = LoginCodeRepository(db)
        mail_log = MailLog(db)
        sessions = SessionRepository(db)
        relations = RelationRepository(db)
        api_keys = ApiKeyRepository(db)
        passkeys = PasskeyRepository(db)
        messages = MessageRepository(db)
        self.chat_history = ChatRepository(db)

        transport = mail_transport or self._mail_transport(settings)
        self.mailer = Mailer(transport, settings.smtp.sender, settings.app_url, settings.admin_email)
        self.notifier = notifier or BackgroundMailNotifier(self.mailer, log)

        emails = EmailDirectory(persons, invites)
        mail_limit = MailRateLimiter(mail_log)
        notices = RemovalNotices(persons, self.notifier)
        self.admins = AdminPolicy(settings.admin_email, persons)
        self.family = FamilyService(persons, emails)
        resolver = PersonResolver(persons, relations)
        self.relations = RelationService(db, persons, relations, resolver)
        guardians = Guardianship(persons, relations)
        self.wishes = WishService(db, resolver, wishes, notices, guardians)
        self.questions = QuestionService(db, persons, wishes, messages, resolver, guardians)
        self.login_codes = LoginCodeService(db, persons, codes, mail_limit, emails, self.notifier,
                                            settings.family_code)
        self.presence = Presence(persons, wishes, self.notifier)
        self.sessions = SessionService(sessions, self.presence)
        self.invitations = InvitationService(db, persons, invites, mail_limit, emails, self.notifier)
        self.removals = PersonRemovalService(db, persons, wishes, invites, codes, mail_log, sessions,
                                             self.chat_history, relations, api_keys, passkeys, messages, notices)

        self.passkeys = PasskeyService(passkeys, PasskeyChallengeRepository(db), persons, settings.app_url)
        self.admin_contact = AdminContact(self.admins, mail_limit, self.notifier)
        self.api_keys = ApiKeyService(api_keys, mail_limit, self.notifier, settings.api_key_days,
                                      self.presence)

        self.list_mail = WishListByMail(self.wishes, mail_limit, self.notifier)
        self.birthdays = BirthdayService(persons, resolver)
        self.tools = ToolRegistry.standard(self.wishes, self.family, self.relations, self.admin_contact,
                                           self.api_keys, self.questions, self.list_mail, self.birthdays)
        self.agent = ChatAgent(llm_client or ChatAgent.client_for(settings.llm), settings.llm, self.tools,
                               self.chat_history, SystemPrompt(self.family, self.relations, self.admins),
                               privacy=lambda: Pseudonymizer(self.family.persons()), questions=self.questions)
        self.speech = Transcriber(speech_client or Transcriber.client_for(settings.llm), settings.llm.speech_models)

    @staticmethod
    def _mail_transport(settings: Settings) -> MailTransport:
        if settings.smtp.debug:
            return ConsoleTransport()
        if settings.smtp.uses_graph:
            return GraphTransport(settings.smtp)
        return SmtpTransport(settings.smtp)
