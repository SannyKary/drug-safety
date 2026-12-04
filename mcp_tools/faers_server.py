"""Локальный MCP-сервер для сохранённой выборки FAERS по варфарину."""

import asyncio
import json
from pathlib import Path

from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from agents.analyst import MIN_CASES, MIN_CHI2, MIN_PRR, prr

SNAPSHOT = Path(__file__).resolve().parents[1] / "rag_data" / "faers_warfarin_2025.json"


class ReactionLookup(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    reaction: str = Field(min_length=1, description="Термин FAERS или ID строки")


class ReportCounts(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    a: int = Field(ge=0, description="Сообщения с препаратом и реакцией")
    n_drug: int = Field(gt=0, description="Все сообщения с препаратом")
    n_reaction: int = Field(gt=0, description="Все сообщения с реакцией")
    n_all: int = Field(gt=0, description="Все сообщения в выборке")


FAERS_TOOL_INPUTS = {"lookup_reaction": ReactionLookup, "calculate_prr": ReportCounts}


def lookup_reaction(query: ReactionLookup):
    """Возвращает точную строку снимка и сведения о её выборке."""
    try:
        snapshot = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError("Не удалось прочитать сохранённую таблицу FAERS.") from exc

    term = query.reaction.strip().casefold()
    for row in snapshot["rows"]:
        if term in (row["reaction_term"].casefold(), row["id"].casefold()):
            return {**row, "drug": snapshot["drug"], "period": snapshot["period"], "source": snapshot["source"]}
    raise ValueError("В сохранённой таблице FAERS такой реакции нет.")


def calculate_prr(counts: ReportCounts):
    """Рассчитывает PRR по тем же правилам, что и основное досье."""
    value, _, chi2 = prr(**counts.model_dump())
    if value is None:
        raise ValueError("PRR не определён для переданных счётчиков. Проверьте исходную строку FAERS.")
    return {
        "prr": value,
        "chi2_yates": chi2,
        "meets_evans_criteria": counts.a >= MIN_CASES and value >= MIN_PRR and chi2 >= MIN_CHI2,
    }


async def list_tools(_context, _params):
    return types.ListToolsResult(tools=[
        types.Tool(
            name="lookup_reaction",
            description="Найти строку со счётчиками по варфарину в сохранённой таблице FAERS за 2025 год.",
            inputSchema=FAERS_TOOL_INPUTS["lookup_reaction"].model_json_schema(),
        ),
        types.Tool(
            name="calculate_prr",
            description="Рассчитать PRR и проверить статистические критерии по четырём счётчикам из строки FAERS.",
            inputSchema=FAERS_TOOL_INPUTS["calculate_prr"].model_json_schema(),
        ),
    ])


async def call_tool(_context, params: types.CallToolRequestParams):
    arguments = params.arguments or {}
    try:
        if params.name == "lookup_reaction":
            data = lookup_reaction(ReactionLookup.model_validate(arguments))
        elif params.name == "calculate_prr":
            data = calculate_prr(ReportCounts.model_validate(arguments))
        else:
            raise ValueError("Неизвестный инструмент FAERS.")
    except ValidationError:
        return types.CallToolResult(isError=True, content=[
            types.TextContent(type="text", text="Аргументы вызова не соответствуют схеме инструмента.")
        ])
    except ValueError as exc:
        return types.CallToolResult(isError=True, content=[types.TextContent(type="text", text=str(exc))])

    return types.CallToolResult(structuredContent=data, content=[
        types.TextContent(type="text", text=json.dumps(data, ensure_ascii=False))
    ])


async def main():
    server = Server("Досье — данные FAERS", on_list_tools=list_tools, on_call_tool=call_tool)
    async with stdio_server() as (reader, writer):
        await server.run(reader, writer, server.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(main())
