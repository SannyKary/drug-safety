"""Практикум 7: поиск, ссылки и отказы на фиксированном наборе вопросов."""

import argparse
import json
from pathlib import Path
from time import perf_counter

from agents import instruction_rag as rag


def evaluate(questions, rankings):
    rows = []
    for case, hits in zip(questions, rankings, strict=True):
        started = perf_counter()
        result = rag.answer(case["question"], hits)
        elapsed = perf_counter() - started
        found = [fragment.id for fragment, _ in hits]
        expected = case["expected"]
        citation_ok = result["status"] == "answered" and rag.check_citations(result["claims"], hits)
        rows.append({
            "question": case["question"],
            "expected": expected,
            "found": found,
            "hit": bool(expected and expected in found),
            "status": result["status"],
            "citation_ok": citation_ok,
            "claims": result["claims"],
            "seconds": elapsed,
        })
        print(f"{len(rows):>2}/{len(questions)}  {expected or 'вне базы':<8}  {result['status']:<10}  {elapsed:.1f} с",
              flush=True)
    return rows


def write_report(path, rows):
    positive = [row for row in rows if row["expected"]]
    negative = [row for row in rows if not row["expected"]]
    answered = [row for row in rows if row["status"] == "answered"]
    hits = sum(row["hit"] for row in positive)
    citations = sum(row["citation_ok"] for row in answered)
    refused = sum(row["status"] == "no_answer" for row in negative)
    covered = sum(row["status"] == "answered" for row in positive)
    unexpected = sum(row["status"] == "invalid" for row in rows)
    lines = [
        "# Практикум 7. Проверка досье",
        "",
        f"Поиск: `{rag.EMBED_MODEL}`, до {rag.TOP_K} фрагментов, порог {rag.MIN_SCORE}. "
        f"Генерация: `{rag.ANSWER_MODEL}`.",
        "",
        "| Метрика | Результат |",
        "| --- | ---: |",
        f"| Recall@4 на вопросах с эталоном | {hits}/{len(positive)} |",
        f"| Ответы с корректными ссылками среди показанных ответов | {citations}/{len(answered)} |",
        f"| Вопросы с эталоном, получившие ответ со ссылкой | {covered}/{len(positive)} |",
        f"| Честные отказы на вопросах вне базы | {refused}/{len(negative)} |",
        f"| Ответы модели, отклонённые проверкой формата или ссылок | {unexpected}/{len(rows)} |",
        "",
        "Проверка ссылок подтверждает, что идентификатор был передан модели. "
        "Точность пересказа по этому показателю не измеряется.",
        "",
        "| Вопрос | Эталон | Найденные фрагменты | Ответ |",
        "| --- | --- | --- | --- |",
    ]
    for row in rows:
        found = ", ".join(row["found"]) or "—"
        answer = " ".join(f"{claim['text']} [{claim['id']}]" for claim in row["claims"])
        if not answer:
            answer = rag.NO_ANSWER if row["status"] == "no_answer" else "Ответ отклонён проверкой"
        answer = " ".join(answer.replace("|", "\\|").split())
        lines.append(f"| {row['question']} | {row['expected'] or '—'} | {found} | {answer} |")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=rag.DATA / "results.md")
    args = parser.parse_args()
    questions = json.loads((rag.DATA / "questions.json").read_text(encoding="utf-8"))
    fragments = rag.load_fragments()
    index = rag.build_index(fragments)
    rankings = rag.search_many([case["question"] for case in questions], index)
    rows = evaluate(questions, rankings)
    write_report(args.output, rows)
    print(f"Отчёт: {args.output}")


if __name__ == "__main__":
    main()
