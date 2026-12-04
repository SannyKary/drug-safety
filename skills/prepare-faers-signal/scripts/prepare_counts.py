"""Проверяет, что четыре счётчика образуют согласованную таблицу FAERS."""

import json
import sys


def main():
    counts = json.load(sys.stdin)
    fields = ("a", "n_drug", "n_reaction", "n_all")
    if not isinstance(counts, dict) or set(counts) != set(fields):
        raise ValueError("Ожидаются четыре счётчика FAERS: a, n_drug, n_reaction и n_all.")
    if any(type(counts[field]) is not int for field in fields):
        raise ValueError("Счётчики FAERS должны быть целыми числами.")
    a, n_drug, n_reaction, n_all = (counts[field] for field in fields)
    if not (0 <= a <= min(n_drug, n_reaction) and n_drug > 0 and n_reaction > 0
            and n_all >= n_drug + n_reaction - a):
        raise ValueError("Счётчики FAERS противоречат друг другу.")
    json.dump(counts, sys.stdout)


if __name__ == "__main__":
    try:
        main()
    except ValueError as error:
        sys.exit(str(error))
