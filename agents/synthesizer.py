"""Сборка сводки по результатам агентов."""

from .label_agent import SECTIONS

FAERS_TAG = "[FAERS]"
ANALYSIS_TAG = "[Анализ]"


def _fmt(n):
    return f"{n:,}".replace(",", " ")


def summarize(labels, routed, faers, rows, interactions):
    """Собирает сводку из инструкции, сообщений FAERS и результатов анализа."""
    out = []
    for label in labels:
        for field in ("boxed_warning", "contraindications"):
            if field in routed.get(label["generic_name"], []):
                text = label["sections"][field]
                out.append(f"- {label['generic_name']}: {text[:260]}… [Инструкция: {SECTIONS[field]}]")
    for it in interactions:
        out.append(f"- Инструкция {it['in_label_of']} упоминает {it['mentions']} в разделе взаимодействий. [Инструкция: Взаимодействия]")
    if faers:
        out.append(
            f"- В FAERS {_fmt(faers['n_reports'])} {'уникальных случаев' if faers.get('deduplicated') else 'сообщений'}, из них серьёзных {_fmt(faers['n_serious'])}. {FAERS_TAG}"
        )
        series = [r["reaction"] for r in rows if r["verdict"] == "возможная серия дублей"]
        if series:
            out.append(f"- Похоже на серию дублей, в сигналы не включены: {', '.join(series)}. {ANALYSIS_TAG}")
        cands = [r["reaction"] for r in rows if r["verdict"] == "кандидат в сигнал"]
        if cands:
            out.append(f"- Кандидаты в сигнал (часто сообщают, в инструкции не найдено): {', '.join(cands)}. {ANALYSIS_TAG}")
        else:
            out.append(f"- Среди частых реакций кандидатов в сигнал нет. {ANALYSIS_TAG}")
    return "\n".join(out)
