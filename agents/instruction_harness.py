"""Управляющий цикл для чата по инструкциям и данным FAERS."""

import json
import re
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from uuid import uuid4

from pydantic import ValidationError

from mcp_tools.client import exchange
from mcp_tools.faers_server import FAERS_TOOL_INPUTS

from . import dailymed_search, instruction_rag as rag
from . import skill_runtime
from .instruction_scope import input_stop

TRACE_DIR = rag.DATA / "traces"
PERMISSIONS_PATH = rag.DATA.parent / "permissions.json"
MAX_STEPS = 14
BLEEDING_QUESTION = "Что в инструкции к варфарину сказано о риске кровотечения?"
LABEL_SKILL = "select-current-labels"
FAERS_SKILL = "prepare-faers-signal"


@dataclass(frozen=True)
class PendingCall:
    tool: str
    arguments: dict


@dataclass
class ChatRun:
    trace_path: Path
    question: str
    permissions_path: Path
    max_steps: int
    min_score: float = rag.MIN_SCORE
    top_k: int = rag.TOP_K
    trace: list = field(default_factory=list)
    next_step: int = 0
    pending: PendingCall | None = None
    skills: dict = field(default_factory=dict)
    instructions: dict = field(default_factory=dict)
    hits: tuple = ()
    context_hits: tuple = ()
    answer: dict | None = None
    reaction: dict | None = None
    prepared_counts: dict | None = None
    calculation: dict | None = None
    error: str | None = None


def validate_tool_arguments(name, arguments):
    """Проверяет вход по той же строгой схеме, что публикует MCP-сервер."""
    model = FAERS_TOOL_INPUTS.get(name)
    if model is None:
        raise ValueError(f"Неизвестный MCP-инструмент: {name}.")
    try:
        model.model_validate(arguments)
    except ValidationError as error:
        raise ValueError(f"Аргументы {name} не соответствуют схеме MCP.") from error


def _call_faers(name, arguments):
    if name not in FAERS_TOOL_INPUTS:
        raise ValueError(f"Неизвестный MCP-инструмент: {name}.")
    result = exchange("faers", {"name": name}, arguments)
    if result["error"]:
        raise ValueError(f"Связь с MCP-сервером FAERS прервалась на вызове {name}.")
    response = result["data"] or {}
    data = response.get("structuredContent")
    if response.get("isError") or not isinstance(data, dict):
        raise ValueError(f"MCP-сервер FAERS не вернул результат вызова {name}.")
    return data


def _permission(path, name):
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ValueError("Не удалось прочитать файл прав MCP.") from error
    if not isinstance(document, dict):
        raise ValueError("Файл прав MCP должен содержать объект JSON.")
    permission = document.get(name, "deny")
    if permission not in ("allow", "ask", "deny"):
        raise ValueError(f"Неизвестное право для инструмента {name}.")
    return permission


def _steps(state):
    normalized = state.question.casefold()
    wants_faers = bool(re.search(r"\b(?:prr|faers)\b", normalized))
    doc_question = BLEEDING_QUESTION if wants_faers else state.question
    online_label = dailymed_search.identify_label(doc_question)

    def check_input(_entry):
        stop = input_stop(state.question)
        if stop is not None:
            reason_code, state.error = stop
            return {"status": "stopped", "reason_code": reason_code}
        if wants_faers:
            warfarin = any(name in normalized for name in ("варфарин", "warfarin", "jantoven"))
            bleeding = any(term in normalized for term in ("кровотеч", "haemorrhage", "hemorrhage"))
            if not (warfarin and bleeding):
                raise ValueError("Этот сценарий FAERS поддерживает вопрос о кровотечении для варфарина.")
        return {"route": "rag_and_faers" if wants_faers else "rag"}

    def discover_skills(_entry):
        state.skills = skill_runtime.scan()
        return {"catalog": skill_runtime.catalog(state.skills)}

    def read_skill(name):
        def load(entry):
            entry["arguments"] = {"skill": name}
            instruction = skill_runtime.read_skill(state.skills[name])
            state.instructions[name] = instruction
            return {"loaded": "SKILL.md", "characters": len(instruction)}
        return load

    def run_skill(entry, name, script, data):
        entry["arguments"] = {"skill": name, "script": f"scripts/{script}"}
        if entry["arguments"]["script"] not in state.instructions[name]:
            raise ValueError(f"Скрипт не указан в инструкции скилла {name}.")
        return skill_runtime.run_script(state.skills[name], script, data)

    def hit_summary(hits):
        # В трассе сохраняем метаданные выдачи, без вопроса и текстов фрагментов.
        return {"hits": [
            {"id": fragment.id, "status": fragment.status, "score": round(score, 4)}
            for fragment, score in hits
        ]}

    def search(entry):
        entry["arguments"] = {"min_score": state.min_score, "top_k": state.top_k}
        index = rag.build_index(rag.load_fragments())
        state.hits = rag.search_many([doc_question], index, state.min_score, top_k=state.top_k)[0]
        return hit_summary(state.hits)

    def search_online(entry):
        entry["arguments"] = {"set_id": online_label.set_id, "min_score": state.min_score, "top_k": state.top_k}
        entry["external_reads"] = []
        online_hits = dailymed_search.search(
            online_label, doc_question, entry["external_reads"].append,
            min_score=state.min_score, top_k=state.top_k,
        )
        state.hits += online_hits
        state.context_hits = online_hits
        return hit_summary(online_hits)

    def select_context(entry):
        data = {"hits": [{"id": fragment.id, "status": fragment.status} for fragment, _ in state.hits]}
        result = run_skill(entry, LABEL_SKILL, "select_active.py", data)
        context_ids = set(result["context_ids"])
        state.context_hits = tuple(hit for hit in state.hits if hit[0].id in context_ids)
        return result

    def lookup(entry):
        state.reaction = _call_faers("lookup_reaction", entry["arguments"])
        return {"id": state.reaction["id"], "counts": state.reaction["counts"]}

    def prepare_counts(entry):
        state.prepared_counts = run_skill(entry, FAERS_SKILL, "prepare_counts.py", state.reaction["counts"])
        return state.prepared_counts

    def calculate(entry):
        calculation = _call_faers("calculate_prr", entry["arguments"])
        if type(calculation.get("prr")) not in (int, float):
            raise ValueError("MCP-сервер FAERS не вернул числовой PRR.")
        state.calculation = calculation
        return calculation

    def answer(entry, *, fallback=False):
        state.answer = rag.answer(doc_question, state.context_hits)
        status = state.answer["status"]
        try_online = fallback and online_label is not None and status == "no_answer"
        if not try_online:
            entry["stop_reason"] = {
                "answered": "Ответ со ссылкой проверен",
                "no_answer": "Нет ответа в выбранных источниках" if not fallback else "Нет ответа в локальной базе",
                "invalid": "Ответ не прошёл проверку формата или ссылок",
            }[status]
        return {"status": status, "context_ids": state.answer["context_ids"], "citations": [
            claim["id"] for claim in state.answer["claims"]
        ]}

    steps = [
        ("check_input", check_input),
        ("skills_catalog", discover_skills),
        ("rag_search", search),
        ("read_skill", read_skill(LABEL_SKILL)),
        ("run_script", select_context),
    ]
    if wants_faers:
        steps.extend((
            ("lookup_reaction", lookup),
            ("read_skill", read_skill(FAERS_SKILL)),
            ("run_script", prepare_counts),
            ("calculate_prr", calculate),
        ))
    steps.append(("rag_answer", lambda entry: answer(entry, fallback=True)))
    if online_label is not None:
        steps.extend((("dailymed_search", search_online), ("dailymed_answer", answer)))
    return steps


def _entry(state, tool, arguments=None):
    return {"step": len(state.trace) + 1, "tool": tool, "arguments": arguments or {},
            "result": None, "stop_reason": None}


def _record(state, journal, entry):
    journal.write(json.dumps(entry, ensure_ascii=False) + "\n")
    journal.flush()
    state.trace.append(entry)


def _advance(state, *, confirmed=None):
    steps = _steps(state)
    with state.trace_path.open("a", encoding="utf-8") as journal:
        while state.next_step < len(steps) and len(state.trace) < state.max_steps:
            name, execute = steps[state.next_step]
            entry = _entry(state, name)
            try:
                if name in FAERS_TOOL_INPUTS:
                    arguments = {"reaction": "HAEMORRHAGE"} if name == "lookup_reaction" else state.prepared_counts
                    entry["arguments"] = arguments
                    permission = _permission(state.permissions_path, name)
                    entry["permission"] = permission
                    if permission == "deny":
                        raise ValueError(f"Вызов {name} запрещён файлом прав.")
                    entry["schema_valid"] = False
                    validate_tool_arguments(name, arguments)
                    entry["schema_valid"] = True
                    call = PendingCall(name, arguments.copy())
                    if confirmed is not None:
                        if confirmed != call:
                            raise ValueError("Аргументы ожидающего вызова изменились. Повторите запрос.")
                        entry["decision"] = "approved"
                        confirmed = None
                    elif permission == "ask":
                        state.pending = call
                        entry["stop_reason"] = "Ожидается подтверждение пользователя."
                if state.pending is None:
                    entry["result"] = execute(entry)
                    state.next_step += 1
            except ValueError as error:
                state.error = str(error)
            except (OSError, sqlite3.Error, KeyError, TypeError):
                state.error = "Не удалось завершить шаг обработки. Проверьте локальную базу и сервисы."
            if entry["step"] == state.max_steps and state.next_step < len(steps) and not state.error:
                state.pending = None
                state.error = "Достигнут лимит шагов harness."
            if state.error:
                entry["stop_reason"] = state.error
            _record(state, journal, entry)
            if entry["stop_reason"]:
                break
    return state


def run(question, *, trace_dir=TRACE_DIR, max_steps=MAX_STEPS, permissions_path=PERMISSIONS_PATH,
        min_score=rag.MIN_SCORE, top_k=rag.TOP_K):
    """Выполняет шаги до ответа, отказа или паузы на подтверждение."""
    if max_steps < 1:
        raise ValueError("Лимит шагов должен быть положительным.")
    if not 0 <= min_score <= 1 or type(top_k) is not int or not 1 <= top_k <= rag.MAX_TOP_K:
        raise ValueError("Настройки сходства выходят за допустимые границы.")
    trace_dir.mkdir(parents=True, exist_ok=True)
    state = ChatRun(trace_dir / f"{uuid4().hex}.jsonl", question, permissions_path, max_steps, min_score, top_k)
    state.trace_path.touch(exist_ok=False)
    return _advance(state)


def resume(state, *, approved):
    """Применяет решение один раз к ожидающему вызову в том же прогоне."""
    if state.pending is None:
        return state
    pending = state.pending
    state.pending = None
    if approved:
        return _advance(state, confirmed=pending)

    state.error = f"Пользователь отклонил вызов {pending.tool}."
    entry = _entry(state, pending.tool, pending.arguments)
    entry.update(permission="ask", decision="refused", stop_reason=state.error)
    with state.trace_path.open("a", encoding="utf-8") as journal:
        _record(state, journal, entry)
    return state
