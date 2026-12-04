"""Выбирает разделы инструкции по ключевым словам в вопросе."""

ALWAYS = ["boxed_warning", "contraindications"]

RULES = {
    "drug_interactions": ["взаимодейств", "вместе", "сочетан", "совмест", "+", "interact"],
    "pregnancy": ["беремен", "pregnan"],
    "lactation": ["корм", "лактац", "грудн"],
    "nursing_mothers": ["корм", "лактац", "грудн"],
    "pediatric_use": ["ребён", "ребен", "дет", "подрост", "child"],
    "geriatric_use": ["пожил", "старш", "лет", "elderly"],
    "overdosage": ["передоз", "доз"],
    "dosage_and_administration": ["доз", "как принимать", "схем"],
    "adverse_reactions": ["побоч", "нежелат", "реакц"],
    "warnings_and_cautions": ["предупрежд", "осторож", "риск", "почк", "печен"],
    "warnings": ["предупрежд", "осторож", "риск", "почк", "печен"],
}


def route(question, available_fields, n_drugs):
    """Возвращает доступные разделы инструкции, подходящие под вопрос."""
    q = (question or "").strip().lower()
    chosen = list(ALWAYS)
    if n_drugs > 1:
        chosen.append("drug_interactions")
    for field, keys in RULES.items():
        if any(k in q for k in keys) and field not in chosen:
            chosen.append(field)
    # Если вопрос общий, берём основные разделы безопасности
    if len(chosen) <= len(ALWAYS) + (n_drugs > 1):
        chosen += ["warnings_and_cautions", "warnings", "adverse_reactions"]
    return [field for field in chosen if field in available_fields]
