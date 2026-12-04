"""Возвращает ID действующих фрагментов, сохраняя порядок выдачи."""

import json
import sys


def main():
    data = json.load(sys.stdin)
    hits = data["hits"]
    if not isinstance(hits, list) or not all(
        isinstance(hit, dict) and isinstance(hit.get("id"), str) and isinstance(hit.get("status"), str)
        for hit in hits
    ):
        raise ValueError("Ожидается список фрагментов с полями id и status.")
    json.dump({"context_ids": [hit["id"] for hit in hits if hit["status"] == "active"]}, sys.stdout)


if __name__ == "__main__":
    try:
        main()
    except (TypeError, ValueError, KeyError) as error:
        sys.exit(str(error))
