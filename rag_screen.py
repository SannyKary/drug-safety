"""Экран вопросов по локальной учебной базе инструкций."""

import json

import streamlit as st

from agents import instruction_harness as harness, instruction_rag as rag


def show_faers(run):
    if run.reaction is None or run.prepared_counts is None:
        return
    row = run.reaction
    counts = row["counts"]
    st.subheader("Данные FAERS", anchor=False)
    st.caption(f"{row['id']} · {row['reaction_term']} · {row['period']['from'][:4]}")
    if run.calculation is not None:
        st.metric("PRR", f"{run.calculation['prr']:.2f}".replace(".", ","))
    st.table([{
        "С варфарином и реакцией": counts["a"],
        "Все с варфарином": counts["n_drug"],
        "Все с реакцией": counts["n_reaction"],
        "Все сообщения": counts["n_all"],
    }])


def show_trace(run):
    with st.expander("Трасса harness"):
        st.dataframe([
            {
                "Шаг": entry["step"],
                "Операция": entry["tool"],
                "Право": entry.get("permission", ""),
                "Схема MCP": {True: "Пройдена", False: "Отклонена"}.get(entry.get("schema_valid"), ""),
                "Решение": {"approved": "Подтверждено", "refused": "Отклонено"}.get(entry.get("decision"), ""),
                "Чтение источника": json.dumps(entry["external_reads"], ensure_ascii=False)
                if "external_reads" in entry else "",
                "Аргументы": json.dumps(entry["arguments"], ensure_ascii=False),
                "Результат": json.dumps(entry["result"], ensure_ascii=False),
                "Причина остановки": entry["stop_reason"] or "",
            }
            for entry in run.trace
        ], hide_index=True, key=f"trace-{run.trace_path.stem}", column_config={
            "Шаг": st.column_config.NumberColumn(width=52),
            "Операция": st.column_config.TextColumn(width=145),
            "Право": st.column_config.TextColumn(width=70),
            "Схема MCP": st.column_config.TextColumn(width=110),
            "Решение": st.column_config.TextColumn(width=120),
            "Аргументы": st.column_config.TextColumn(width=230),
            "Результат": st.column_config.TextColumn(width=385),
            "Причина остановки": st.column_config.TextColumn(width=200),
        })
        st.download_button(
            "Скачать трассу JSONL",
            data="".join(json.dumps(entry, ensure_ascii=False) + "\n" for entry in run.trace),
            file_name=run.trace_path.name,
            mime="application/x-ndjson",
            key=f"download-{run.trace_path.stem}",
            on_click="ignore",
        )


def show_run(run):
    hits, result = run.hits, run.answer
    if run.pending:
        last = run.trace[-1]
        pending = run.pending
        st.info(f"Пауза на шаге {last['step']}. Подтвердите вызов {pending.tool}.")
        st.json(pending.arguments, expanded=True)
        confirm, reject = st.columns(2)
        key = f"{run.trace_path.stem}-{pending.tool}"
        approved = confirm.button("Подтвердить", key=f"approve-{key}", type="primary")
        refused = reject.button("Отклонить", key=f"refuse-{key}")
        if approved or refused:
            try:
                with st.spinner("Продолжаем обработку…"):
                    harness.resume(run, approved=approved)
            except OSError:
                st.error("Не удалось сохранить решение в трассе harness.")
                return
            st.rerun()
    elif run.error:
        last = run.trace[-1]
        st.error(f"Остановка на шаге {last['step']} · {last['tool']}. {run.error}")
    elif result["status"] == "no_answer":
        st.info("Подходящий фрагмент не найден в локальной базе и DailyMed."
                if run.trace[-1]["tool"] == "dailymed_answer" else rag.NO_ANSWER)
    elif result["status"] == "invalid":
        st.warning("Не удалось проверить ссылки в ответе модели. Можно открыть найденные фрагменты ниже.")
    else:
        st.subheader("Ответ по инструкции", anchor=False)
        sources = {fragment.id: fragment for fragment, _ in hits}
        for claim in result["claims"]:
            fragment = sources[claim["id"]]
            st.write(claim["text"])
            st.markdown(f"[{fragment.id} · {fragment.section}]({fragment.url})")

    show_faers(run)
    if hits:
        st.subheader("Найденные фрагменты", anchor=False)
        st.caption(f"Порог сходства {run.min_score:.2f} · до {run.top_k} результатов за поиск")
        context_ids = result["context_ids"] if result else []
        if context_ids:
            st.caption(f"Передано Qwen: {', '.join(context_ids)}")
        for fragment, score in hits:
            with st.expander(f"{fragment.id} · {fragment.title} · {fragment.section}"):
                status = "действующая" if fragment.status == "active" else "архивная · исключена из контекста Qwen"
                origin = "DailyMed онлайн" if fragment.id.startswith("DM-") else "учебное изложение"
                st.caption(f"Редакция {fragment.version} · {status} · сходство {score:.2f} · {origin}")
                st.text(fragment.text)
                st.link_button("Открыть инструкцию в DailyMed", fragment.url,
                               key=f"source-{run.trace_path.stem}-{fragment.id}")
    show_trace(run)


def render():
    with st.container(key="page_intro"):
        st.title("Вопрос по инструкциям", anchor=False)
        st.markdown("Ответы по инструкциям и проверка PRR по сохранённым данным FAERS.")

    with st.expander("Настройки поиска"):
        min_score = st.slider("Порог косинусного сходства", 0.0, 1.0, rag.MIN_SCORE, step=0.01, key="rag-min-score")
        top_k = st.slider("Максимум фрагментов", 1, rag.MAX_TOP_K, rag.TOP_K, key="rag-top-k")

    history = st.session_state.setdefault("instruction_history", [])
    awaiting = bool(history and history[-1].pending)
    messages = st.container()
    with st.form("instruction_rag", clear_on_submit=True):
        st.caption("В базе есть инструкции к варфарину, метформину и симвастатину.")
        question = st.text_input(
            "Вопрос по инструкции",
            placeholder="Что в инструкции к варфарину сказано о кровотечении и какой PRR получился по FAERS?",
            max_chars=600,
        ).strip()
        submitted = st.form_submit_button("Получить ответ", type="primary", disabled=awaiting)

    if submitted and not awaiting:
        try:
            with st.spinner("Обрабатываем вопрос…"):
                history.append(harness.run(question, min_score=min_score, top_k=top_k))
        except OSError:
            st.error("Не удалось сохранить трассу harness.")
        else:
            if history[-1].pending:
                st.rerun()

    with messages:
        for run in history:
            with st.chat_message("user"):
                st.text(run.question)
            with st.chat_message("assistant"):
                show_run(run)
