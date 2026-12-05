"""Masquage des coordonnées (e-mails, numéros de téléphone) avant toute écriture dans un journal."""
import re

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
# Suite d'au moins 8 chiffres, séparés ou non par espaces, points, tirets, parenthèses, avec « + » ou « 00 » éventuel.
# Ne sont JAMAIS des téléphones, et doivent rester lisibles dans les journaux : une date ISO (« 2026-12-05 », 8 chiffres et
# 2 tirets) et une adresse IPv4 (« 192.168.100.200 », utile à la sécurité).
# - exclues là où la correspondance commencerait, et jamais de départ au milieu d'un nombre ou d'une heure (« 168.100.200 »
#   après « 192. », « 08.884591 » après « 15:51: ») ;
# - cas ambigu tranché en faveur de la protection : quatre groupes de DEUX chiffres (« 70.12.34.56 ») sont à la fois un numéro
#   burkinabè et une adresse IPv4 possible : traités comme un téléphone, donc masqués.
_DATE_ISO = r"\d{4}-\d{2}-\d{2}(?!\d)"
_IPV4 = r"(?!\d{2}(?:\.\d{2}){3}(?![\d.]))\d{1,3}(?:\.\d{1,3}){3}(?![\d.])"
_TELEPHONE = re.compile(rf"(?<![\w])(?<!\d[.\-:])(?!{_DATE_ISO})(?!{_IPV4})(?:\+|00)?\d(?:[\s.\-()]?\d){{7,}}")


def masquer_contacts(texte: str | None) -> str:
    if not texte:
        return ""
    return _TELEPHONE.sub("[téléphone masqué]", _EMAIL.sub("[e-mail masqué]", str(texte)))
