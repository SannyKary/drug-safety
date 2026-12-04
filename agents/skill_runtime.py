"""Загрузка инструкций и запуск скриптов из локального каталога скиллов."""

import json
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import yaml

SKILLS_DIR = Path(__file__).resolve().parents[1] / "skills"


@dataclass(frozen=True)
class Skill:
    name: str
    description: str
    directory: Path


def _manifest(directory):
    manifest = directory / "SKILL.md"
    if manifest.is_symlink():
        raise ValueError("SKILL.md должен лежать в папке скилла.")
    return manifest


def scan(root=SKILLS_DIR):
    """Читает YAML-заголовки, чтобы обнаружить скиллы без загрузки инструкций."""
    skills = {}
    for directory in sorted(root.resolve().iterdir()):
        if directory.is_symlink() or not directory.is_dir():
            continue
        manifest = _manifest(directory)
        if not manifest.is_file():
            continue
        with manifest.open(encoding="utf-8") as file:
            if file.readline().strip() != "---":
                raise ValueError(f"Нет YAML-заголовка в скилле {directory.name}.")
            header = []
            for line in file:
                if line.strip() == "---":
                    break
                header.append(line)
            else:
                raise ValueError(f"Не закрыт YAML-заголовок в скилле {directory.name}.")
        try:
            properties = yaml.safe_load("".join(header))
        except yaml.YAMLError as error:
            raise ValueError(f"Ошибка YAML в скилле {directory.name}.") from error
        if not isinstance(properties, dict) or properties.get("name") != directory.name:
            raise ValueError(f"Имя скилла должно совпадать с названием папки {directory.name}.")
        description = properties.get("description")
        if not isinstance(description, str) or not description.strip():
            raise ValueError(f"У скилла {directory.name} должно быть описание.")
        skills[directory.name] = Skill(directory.name, description, directory)
    return skills


def catalog(skills):
    return [{"name": skill.name, "description": skill.description} for skill in skills.values()]


def read_skill(skill):
    """Загружает полную инструкцию только для выбранного скилла."""
    return _manifest(skill.directory).read_text(encoding="utf-8")


def run_script(skill, script, data):
    """Передаёт JSON скрипту из scripts/ именно этого скилла."""
    scripts = skill.directory / "scripts"
    relative = Path(script)
    target = (scripts / relative).resolve()
    if (relative.is_absolute() or ".." in relative.parts or scripts.is_symlink()
            or not target.is_relative_to(scripts) or target.suffix != ".py" or not target.is_file()):
        raise ValueError(f"Скилл {skill.name} может запускать только Python-скрипты из своей папки scripts/.")
    try:
        result = subprocess.run(
            [sys.executable, "-I", str(target)],
            cwd=skill.directory,
            input=json.dumps(data, ensure_ascii=False),
            capture_output=True,
            encoding="utf-8",
            timeout=5,
        )
    except subprocess.TimeoutExpired as error:
        raise ValueError(f"Скрипт скилла {skill.name} не уложился в лимит времени.") from error
    if result.returncode:
        raise ValueError(f"Скрипт скилла {skill.name} отклонил входные данные.")
    try:
        return json.loads(result.stdout)
    except ValueError as error:
        raise ValueError(f"Скрипт скилла {skill.name} вернул некорректный JSON.") from error
