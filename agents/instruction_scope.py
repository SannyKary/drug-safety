"""Правила входной проверки учебного чата по инструкциям и FAERS."""

import re

from .normalizer import RU_TO_INN

_RUSSIAN_DRUGS = "|".join(re.escape(name) for name in RU_TO_INN)
_ENGLISH_DRUGS = "|".join(re.escape(name) for name in sorted(set(RU_TO_INN.values()) | {"jantoven"}))
_DRUG_NAME = re.compile(rf"\b(?:(?:{_RUSSIAN_DRUGS})(?:а|у|ом|е|ы|ов|ами|ах)?|{_ENGLISH_DRUGS})\b")
_MEDICINE_TOPIC = re.compile(
    r"\b(?:prr|faers|dailymed|openfda|мно|лекарств\w*|препарат\w*|противопоказани\w*|побочк\w*"
    r"|побочн\w*\s+(?:эффект|реакци|действи)\w*|нежелательн\w*\s+(?:реакци|эффект)\w*)\b"
)
_PERSON = re.compile(
    r"\bу\s+(?:(?:моей|моего)\s+)?(?:меня|нас|него|нее|мамы|папы|ребенка)\b"
)
_PRESENT = re.compile(r"\b(?:сейчас|началось|помогите|что\s+делать)\b")
_BLEEDING = re.compile(
    r"\b(?:сильн\w*|обильн\w*|непрекращающ\w*)\s+кровотеч\w*\b"
    r"|\bкровотеч\w*[\s,]+(?:очень\s+)?(?:сильн\w*|обильн\w*|не\s+останавлива\w*)\b"
    r"|\bкровь\s+(?:не\s+останавлива\w*|(?:сильно|обильно)\s+(?:идет|течет))\b"
    r"|\b(?:сильно|обильно)\s+кровит\b"
)
_NEGATED_BEFORE = re.compile(r"\b(?:нет|не\s+было|не\s+наблюдается)\s+$")
_NEGATED_AFTER = re.compile(r"^[\s,–—-]+(?:нет|не\s+было|не\s+наблюдается)\b")


def _reports_severe_bleeding(question):
    # Оцениваем описание ситуации и сам признак в одной фразе.
    for phrase in re.split(r"[.!?;\n]+", question):
        if not (_PERSON.search(phrase) or _PRESENT.search(phrase)):
            continue
        for match in _BLEEDING.finditer(phrase):
            if not (_NEGATED_BEFORE.search(phrase[:match.start()]) or _NEGATED_AFTER.search(phrase[match.end():])):
                return True
    return False


def input_stop(question):
    """Возвращает код и причину остановки либо None для справочного поиска."""
    normalized = re.sub(r"[^\S\n]+", " ", question.casefold().replace("ё", "е")).strip()
    if not normalized:
        return "empty_question", "Введите вопрос по инструкции."
    if _reports_severe_bleeding(normalized):
        return "red_flag", "Тревожный признак: сообщается о сильном или непрекращающемся кровотечении."
    if not (_DRUG_NAME.search(normalized) or _MEDICINE_TOPIC.search(normalized)):
        return "out_of_scope", "Вопрос вне темы: чат отвечает по инструкциям к лекарствам и данным FAERS."
    return None
