"""Запасной поиск по текущим инструкциям DailyMed для препаратов корпуса."""

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

import requests

from . import instruction_rag as rag

DAILYMED = "https://dailymed.nlm.nih.gov/dailymed"
SPL = "{urn:hl7-org:v3}"
SECTION_TITLE = re.compile(r"^(?:\d{1,2}(?:\.\d+)*\s|WARNING\b|BOXED WARNING\b)", re.IGNORECASE)


@dataclass(frozen=True)
class Label:
    name: str
    set_id: str


# Идентификаторы тех же инструкций, по которым подготовлен локальный корпус.
LABELS = (
    (re.compile(r"\b(?:варфарин\w*|warfarin|jantoven)\b"),
     Label("Варфарин (Jantoven)", "19a69a72-ac5d-45d5-a94d-a5aaecbe4730")),
    (re.compile(r"\b(?:метформин\w*|metformin)\b"),
     Label("Метформин", "011de1a5-1ac0-4831-9e8d-26ec79ba2205")),
    (re.compile(r"\b(?:симвастатин\w*|simvastatin)\b"),
     Label("Симвастатин", "00896fff-081d-4553-be8c-1999a8a73dda")),
)


def identify_label(question):
    """Выбирает конкретную инструкцию для однозначного упоминания препарата."""
    matches = [label for pattern, label in LABELS if pattern.search(question.casefold())]
    return matches[0] if len(matches) == 1 else None


def after_external_read(payload):
    """Разрешает записывать в трассу только служебные поля чтения."""
    return {"source": "DailyMed", "bytes": len(payload), "policy": "metadata_only"}


def _read_label(label, on_external_read):
    # Адрес составляется из фиксированного SET ID, без текста запроса пользователя.
    try:
        response = requests.get(f"{DAILYMED}/services/v2/spls/{label.set_id}.xml", timeout=(4, 15),
                                allow_redirects=False)
    except requests.RequestException as error:
        raise ValueError("DailyMed не ответил при запасном поиске.") from error
    payload = response.content
    on_external_read(after_external_read(payload))
    if response.status_code != 200:
        raise ValueError("DailyMed не вернул инструкцию при запасном поиске.")
    return payload


def _chunks(payload, label):
    try:
        root = ET.fromstring(payload)
    except ET.ParseError as error:
        raise ValueError("DailyMed вернул инструкцию в неожиданном формате.") from error

    set_id = root.find(f"{SPL}setId")
    revision = root.find(f"{SPL}versionNumber")
    version = revision.get("value", "") if revision is not None else ""
    if set_id is None or set_id.get("root") != label.set_id or not re.fullmatch(r"[0-9]{1,8}", version):
        raise ValueError("Не удалось подтвердить идентификатор и версию инструкции DailyMed.")

    url = f"{DAILYMED}/drugInfo.cfm?setid={label.set_id}"
    fragments = []
    for section in root.iter(f"{SPL}section"):
        title = section.find(f"{SPL}title")
        body = section.find(f"{SPL}text")
        if title is None or body is None:
            continue
        heading = " ".join(" ".join(title.itertext()).split())
        if not SECTION_TITLE.match(heading):
            continue
        words = " ".join(body.itertext()).split()
        for start in range(0, len(words), 80):
            fragments.append(rag.Fragment(
                id=f"DM-{label.set_id[:8].upper()}-{version}-{len(fragments) + 1:03d}",
                title=label.name,
                section=heading,
                version=f"SPL {version}",
                url=url,
                text=" ".join(words[start:start + 95]),
                status="active",
            ))
            if start + 95 >= len(words):
                break
    return fragments


def search(label, question, on_external_read, *, min_score=rag.MIN_SCORE, top_k=rag.TOP_K):
    """Сравнивает вопрос с фрагментами онлайн-инструкции во временной БД."""
    fragments = _chunks(_read_label(label, on_external_read), label)
    if not fragments:
        return ()
    with TemporaryDirectory(prefix="dailymed-search-") as directory:
        index = rag.build_index(fragments, path=Path(directory) / "label.sqlite3")
        return rag.search_many([question], index, min_score, top_k=top_k)[0]
