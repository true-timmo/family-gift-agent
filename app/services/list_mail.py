"""Wunschliste per Mail: „Schick mir die Wunschliste von Mama“ – als Tabelle an die eigene Adresse."""
from ..domain.errors import DomainError, PermissionDeniedError
from ..domain.models import Actor, ListedWish, Reservation
from ..domain.notifications import Notifier, WishListMail, WishListRow
from ..domain.values import masked_email
from .directory import MailRateLimiter
from .wishes import WishService


class WishListByMail:
    def __init__(self, wishes: WishService, mail_limit: MailRateLimiter, notifier: Notifier):
        self._wishes = wishes
        self._mail_limit = mail_limit
        self._notifier = notifier

    def send(self, actor: Actor, person_name: str) -> tuple[str, str, int]:
        """Verschickt die Liste so, wie die Person sie auch im Chat sieht (Überraschungsschutz inklusive).
        Zurück: (wessen Liste, maskierte Adresse, Anzahl Wünsche)."""
        if not actor.person.email:
            raise PermissionDeniedError("Per Mail geht das nur mit eigener E-Mail-Adresse.")
        wish_list = self._wishes.list_for(actor, person_name)
        if not wish_list.entries:
            raise DomainError(f"Auf der Liste von {wish_list.person.name} steht noch nichts.")
        self._mail_limit.register_send(f"liste:{actor.name}")
        rows = tuple(_row(entry) for entry in wish_list.entries)
        self._notifier.publish(WishListMail(actor.person.email, actor.name, wish_list.person.name,
                                            wish_list.is_own, rows))
        return wish_list.person.name, masked_email(actor.person.email), len(rows)


def _row(entry: ListedWish) -> WishListRow:
    w, d = entry.wish, entry.wish.details
    match entry.reservation:
        case None:
            status = None
        case Reservation.TAKEN:
            status = f"besorgt {w.reserver_name}"
        case other:
            status = str(other)
    return WishListRow(d.title, d.description, d.shop, d.url, d.price, status,
                       w.creator_name if w.secret else None)
