"""Досье безопасности препарата — интерфейс Streamlit."""

import os
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

# Передаём необязательный ключ openFDA клиенту через окружение.
try:
    if "OPENFDA_API_KEY" in st.secrets and not os.environ.get("OPENFDA_API_KEY"):
        os.environ["OPENFDA_API_KEY"] = str(st.secrets["OPENFDA_API_KEY"])
except Exception:
    pass  # файла секретов нет — работаем без ключа

import orchestrator  # noqa: E402  (после установки ключей)
from agents import literature  # noqa: E402
from agents.label_agent import SECTIONS  # noqa: E402

st.set_page_config(page_title="Досье безопасности препарата", page_icon="💊", layout="wide")
st.html(Path(__file__).with_name("interface.css"))

page = st.sidebar.radio("Раздел", ["Досье", "Вопрос по инструкциям", "MCP-инструменты"])
if page == "Вопрос по инструкциям":
    from rag_screen import render

    render()
    st.stop()
if page == "MCP-инструменты":
    from mcp_tools.screen import render

    render()
    st.stop()

VERDICT_COLORS = {
    "кандидат в сигнал": "#9E3A42",
    "возможная серия дублей": "#775784",
    "выделяется (нет инструкции для сверки)": "#A65031",
    "ожидаемая, подтверждается": "#9B691C",
    "в инструкции, не выделяется": "#49745B",
    "фон": "#7D6E63",
    "служебная запись": "#AE9E92",
}

EXAMPLES = {
    "Варфарин + амиодарон": ("warfarin, amiodarone", "Чем опасно сочетание?"),
    "Варфарин": ("warfarin", ""),
    "Метформин у пожилых": ("metformin", "Пациент 78 лет, сниженная функция почек"),
    "Симвастатин + кларитромицин": ("simvastatin, clarithromycin", ""),
}


@st.cache_data(ttl=6 * 3600, show_spinner=False)
def cached_run(drugs, question):
    return orchestrator.run(list(drugs), question)


def parse_drugs(text):
    for sep in ["+", ";", "\n"]:
        text = text.replace(sep, ",")
    return tuple(d.strip() for d in text.split(",") if d.strip())


# ---------- Боковая панель ----------
with st.sidebar:
    st.divider()
    st.header("О приложении")
    st.write(
        "Досье сопоставляет инструкцию к препарату с сообщениями о нежелательных реакциях."
    )
    st.markdown(
        "**Источники**\n"
        "- [DailyMed](https://dailymed.nlm.nih.gov/) — инструкции FDA\n"
        "- [FAERS](https://open.fda.gov/data/faers/) — сообщения о нежелательных реакциях\n\n"
        "Оба получены через [openFDA API](https://open.fda.gov/apis/)."
    )
    st.caption("Сводка собирается локально по правилам.")
    st.warning(
        "Учебный проект, не медицинская рекомендация. FAERS — спонтанные сообщения: "
        "они не доказывают, что реакцию вызвал препарат. Названия — международные, "
        "как в США (warfarin, acetaminophen)."
    )

# ---------- Ввод ----------
with st.container(key="page_intro"):
    st.title("Досье безопасности препарата", anchor=False)
    st.markdown("Инструкции, сообщения о нежелательных реакциях и публикации по выбранному препарату.")

if "drugs" not in st.session_state:
    st.session_state.drugs, st.session_state.question = EXAMPLES["Варфарин + амиодарон"]

with st.container(key="dossier_form"):
    st.subheader("Запрос к досье", anchor=False)
    st.caption("Готовые примеры")
    with st.container(horizontal=True):
        for title, (d, q) in EXAMPLES.items():
            if st.button(title):
                st.session_state.drugs, st.session_state.question = d, q

    drugs_text = st.text_input(
        "Препарат или сочетание (через запятую или +)", key="drugs",
        help="Международное название латиницей. Частые русские названия тоже понимаются: варфарин, метформин…",
    )
    question = st.text_input("Вопрос или особенности пациента (необязательно)", key="question")
    submitted = st.button("Собрать досье", type="primary")

drugs = parse_drugs(drugs_text)
request = (drugs, question.strip())
if submitted:
    if not drugs:
        st.error("Введите хотя бы один препарат.")
        st.stop()
    with st.spinner("Агенты собирают данные из DailyMed и FAERS…"):
        st.session_state.dossier = (request, cached_run(*request))
    st.session_state.pop("literature", None)
if "dossier" not in st.session_state or st.session_state.dossier[0] != request:
    st.stop()
res = st.session_state.dossier[1]

for err in res["errors"]:
    st.error(err)
if not res.get("labels") and not res.get("faers"):
    st.stop()

if res.get("missing"):
    st.warning(f"Инструкция не найдена: {', '.join(res['missing'])}. Проверьте название (латиницей, международное).")

faers, rows = res.get("faers"), res.get("rows", [])

# ---------- Метрики ----------
st.subheader("Результаты досье", anchor=False)
m = st.columns(4)
if faers:
    if faers.get("deduplicated"):
        m[0].metric("Уникальных случаев FAERS", f"{faers['n_reports']:,}".replace(",", " "),
                    f"из {faers['n_raw']:,} сообщений, дублей {faers['n_duplicates']:,}".replace(",", " "),
                    delta_color="off", border=True)
    else:
        m[0].metric("Сообщений в FAERS", f"{faers['n_reports']:,}".replace(",", " "), border=True)
    m[1].metric("Серьёзных", f"{faers['n_serious']:,}".replace(",", " "),
                f"{faers['n_serious'] / faers['n_reports']:.0%}", delta_color="off", border=True)
    m[2].metric("С исходом смерть", f"{faers['n_deaths']:,}".replace(",", " "), delta_color="off", border=True)
m[3].metric("Кандидатов в сигнал", sum(r["verdict"] == "кандидат в сигнал" for r in rows), border=True)

tab_sum, tab_sig, tab_label, tab_trace, tab_arch = st.tabs(
    ["Сводка", "Сигналы", "Инструкция", "Трасса агентов", "Как это работает"]
)

# ---------- Сводка ----------
with tab_sum:
    st.caption(f"Сводку написал: {res['summary_by']}. Каждый пункт ссылается на источник.")
    st.markdown(res["summary"])
    for it in res.get("interactions", []):
        with st.expander(f"Цитата: инструкция {it['in_label_of']} о {it['mentions']}"):
            st.write(it["quote"])

# ---------- Сигналы ----------
with tab_sig:
    if not rows:
        st.info("В FAERS нет сообщений по этому запросу.")
    else:
        df = pd.DataFrame(rows)
        if faers.get("deduplicated"):
            st.success(
                f"Дубли удалены: из {faers['n_raw']} сообщений {faers['n_duplicates']} совпали "
                "по ключевым полям (пол, возраст, страна, препараты, реакции) с другими и склеены. "
                "Счёт ниже — по уникальным случаям."
            )
        elif faers.get("n_duplicates") is None:
            st.info("Сообщений больше 2000 — счёт по данным openFDA без склейки дублей.")
        if any(r.get("series") for r in rows):
            st.warning(
                "Несколько реакций встречаются почти одинаковое число раз — похоже на один случай, "
                "присланный многократно. Такие реакции помечены «возможная серия дублей» и в сигналы не входят."
            )
        chart = (
            alt.Chart(df)
            .mark_bar(cornerRadiusEnd=3)
            .encode(
                x=alt.X("reports:Q", title="Сообщений"),
                y=alt.Y("reaction:N", sort="-x", title=None),
                color=alt.Color("verdict:N", title="Итог",
                                scale=alt.Scale(domain=list(VERDICT_COLORS), range=list(VERDICT_COLORS.values()))),
                tooltip=["reaction", "reports", alt.Tooltip("prr:Q", format=".2f"), "verdict"],
            )
            .properties(height=28 * len(df))
        )
        st.altair_chart(chart, width="stretch")

        table = pd.DataFrame({
            "Реакция (MedDRA)": df["reaction"],
            "Сообщений": df["reports"],
            "Доля": (df["share"] * 100).round(1).astype(str) + "%",
            "PRR": df["prr"].round(2),
            "PRR, нижн. 95%": df["prr_low"].round(2),
            "χ²": df["chi2"].round(1),
            "В инструкции": df["in_label"].map({True: "да", False: "не найдено", None: "—"}),
            "Итог": df["verdict"],
        })
        st.dataframe(table, hide_index=True, width="stretch")

        st.subheader("Публикации по реакции")
        ordered_rows = sorted(rows, key=lambda row: row["verdict"] != "кандидат в сигнал")
        reaction = st.selectbox(
            "Реакция FAERS", list(dict.fromkeys(row["reaction"] for row in ordered_rows)),
            format_func=literature.reaction_label,
        )
        try:
            query = literature.pubmed_query(res["drugs"], reaction)
        except ValueError as error:
            st.info(str(error))
        else:
            st.caption(f"Запрос к PubMed через Arca: {query}")
            if st.button("Найти статьи в PubMed"):
                try:
                    with st.spinner("Поиск в PubMed…"):
                        papers = literature.search_pubmed(query)
                    st.session_state.literature = {"query": query, "papers": papers}
                except ValueError as error:
                    st.error(str(error))
            found = st.session_state.get("literature")
            if found and found["query"] == query:
                if not found["papers"]:
                    st.info("По этому запросу публикаций не найдено.")
                for paper in found["papers"]:
                    with st.expander(paper["title"]):
                        st.link_button(f"PubMed · PMID {paper['pmid']}", paper["url"])
                        st.text(paper["abstract"] or "Аннотация недоступна.")
                if any(paper["abstract"] for paper in found["papers"]):
                    if st.button("Объяснить аннотации локально"):
                        try:
                            with st.spinner("Ollama разбирает аннотации…"):
                                found["findings"], _ = literature.explain_papers(found["papers"], query)
                        except ValueError as error:
                            st.error(str(error))
                    if findings := found.get("findings"):
                        st.caption("Объяснение локальной модели. Для проверки откройте аннотацию.")
                        for item in findings:
                            st.text(item["text"])
                            pmid = item["pmid"]
                            st.markdown(f"[Источник · PMID {pmid}](https://pubmed.ncbi.nlm.nih.gov/{pmid}/)")
        with st.expander("Как считается сигнал"):
            st.markdown(
                r"""
По всей базе FAERS строится таблица 2×2: сообщения с препаратом / без,
с реакцией / без. **PRR** (proportional reporting ratio) показывает, во сколько раз реакцию
упоминают с этим препаратом чаще, чем со всеми остальными:

$$PRR = \frac{a/(a+b)}{c/(c+d)}$$

где $a$ — сообщения с препаратом и реакцией, $a+b$ — все сообщения с препаратом,
$c$ — сообщения с реакцией без препарата, $c+d$ — все сообщения без препарата.
Реакция выделяется по критериям Эванса: $a \ge 3$, $PRR \ge 2$, $\chi^2 \ge 4$.
Если она выделяется и при этом не найдена в инструкции — это **кандидат в сигнал**:
повод для проверки, а не доказательство вреда.

Сверка с инструкцией идёт по словам, поэтому синонимы иногда не распознаются —
«не найдено» означает «стоит посмотреть», а не «точно отсутствует».
"""
            )

# ---------- Инструкция ----------
with tab_label:
    for label in res.get("labels", []):
        st.subheader(label["generic_name"])
        st.caption(
            f"Торговые названия: {', '.join(label['brand_names']) or '—'} · "
            f"производитель: {label['manufacturer']} · версия {label['effective_time']}"
        )
        if label["url"]:
            st.markdown(f"[Открыть на DailyMed]({label['url']})")
        chosen = res["routed"].get(label["generic_name"], [])
        st.caption("⭐ — разделы, которые маршрутизатор передал синтезатору")
        for field, text in label["sections"].items():
            mark = "⭐ " if field in chosen else ""
            with st.expander(f"{mark}{SECTIONS[field]} ({len(text):,} симв.)".replace(",", " ")):
                st.write(text)

# ---------- Трасса ----------
with tab_trace:
    st.caption("Журнал одного запроса: какой агент что получил и вернул.")
    for i, s in enumerate(res["trace"], 1):
        st.markdown(f"**{i}. {s['agent']}** · _{s['pattern']}_ · {s['seconds']} с")
        st.write(s["result"])

# ---------- Архитектура ----------
with tab_arch:
    st.graphviz_chart(
        """
digraph {
  rankdir=LR; node [shape=box, style="rounded,filled", fillcolor="#faf3ea", fontname="Helvetica"];
  ui [label="Интерфейс\\n(Streamlit)", fillcolor="#f1dfce"];
  orch [label="Оркестратор\\n(порядок шагов в коде)"];
  norm [label="Нормализатор\\nназваний"];
  lab [label="Агент DailyMed\\n(инструкции)"];
  fa [label="Агент FAERS\\n(сообщения)"];
  an [label="Аналитик\\nPRR + сверка"];
  rt [label="Маршрутизатор\\n(выбирает разделы по правилам)", fillcolor="#ecd8c5"];
  syn [label="Синтезатор\\n(собирает сводку из фактов)", fillcolor="#ecd8c5"];
  ui -> orch -> norm;
  norm -> lab [label="параллельно"]; norm -> fa [label="параллельно"];
  lab -> an; fa -> an; an -> rt -> syn;
  syn -> ui [label="сводка"];
}
"""
    )
    st.markdown(
        """
| Паттерн (лекция 3) | Где в приложении |
|---|---|
| Цепочка (конвейер) | нормализация → источники → аналитик → синтез |
| Параллельное выполнение | агенты DailyMed и FAERS работают одновременно |
| Маршрутизация | правила выбирают разделы инструкции под вопрос |
"""
    )
