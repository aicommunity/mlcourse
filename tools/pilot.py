"""Локальная ведомость пробного занятия. Журналы и профили приложения не нужны."""

import argparse
from collections import Counter, defaultdict
import csv
from dataclasses import dataclass
from pathlib import Path
import re
import sys


TASKS = {
    "START": "Выбор старта",
    "MATRIX": "Центрирование 00.03 → 01.02",
    "NUMBER": "Знак и точность доли",
    "LAB": "Возврат к теории из P.02",
    "FORECAST": "Прогноз 04.07",
    "EXPORT": "Выгрузка без личных полей",
    "X02": "X.02 · Окно и соседи",
    "XPAIR": "X.01 · Вес признака и расстояние",
}
WAVES = {"first": "Первая встреча", "followup": "Повторная встреча"}
HINTS = {"none": "Без помощи", "interface": "Интерфейс", "concept": "Идея",
         "python": "Python", "solution": "Решение"}
DIFFICULTIES = {
    "navigation": "Поиск раздела", "python": "Python", "math": "Математика",
    "interpretation": "Интерпретация", "transfer": "Перенос", "interface": "Интерфейс",
    "export": "Выгрузка", "other": "Другое",
}
FIELDS = ("person", "task", "wave", "days", "status", "first", "solved", "self_corrected",
          "hint", "explanation", "minutes", "wait_s", "difficulty")


class SheetError(ValueError):
    """Error messages contain field names and row numbers, never participants' input."""


@dataclass(frozen=True)
class Observation:
    status: str
    days: int | None = None
    first: int | None = None
    solved: int | None = None
    self_corrected: int | None = None
    hint: str = ""
    explanation: int | None = None
    minutes: float | None = None
    wait_s: float | None = None
    difficulty: tuple[str, ...] = ()

    @property
    def independent(self):
        if self.solved is None or not self.hint:
            return None
        return int(self.solved == 1 and self.hint == "none")


def parse_observation(row):
    def score(key, allowed="01"):
        value = row[key]
        if not value:
            return None
        if len(value) != 1 or value not in allowed:
            raise SheetError(f"Недопустимый балл в поле {key}.")
        return int(value)

    def duration(key):
        value = row[key]
        if not value:
            return None
        if not re.fullmatch(r"[0-9]{1,6}(?:[.,][0-9]{1,4})?", value):
            raise SheetError(f"Проверьте время в поле {key}.")
        result = float(value.replace(",", "."))
        if key == "minutes" and result == 0:
            raise SheetError("Активное время должно быть положительным.")
        return result

    status = row["status"]
    if status not in ("", "observed", "missed", "refused"):
        raise SheetError("Неизвестный код status.")
    if row["days"] and not re.fullmatch(r"[0-9]{1,4}", row["days"]):
        raise SheetError("В поле days нужно целое число дней.")
    days = int(row["days"]) if row["days"] else None
    if row["wave"] == "first" and days not in (0, None):
        raise SheetError("Для первой встречи days равно 0.")
    metrics = any(row[key] for key in FIELDS[5:])
    if status != "observed":
        if metrics or (row["wave"] == "followup" and days is not None):
            raise SheetError("Без наблюдения не заполняйте показатели и интервал повтора.")
        return Observation(status)
    if not metrics:
        raise SheetError("У наблюдения нет ни одного показателя.")
    first, solved, corrected = map(score, ("first", "solved", "self_corrected"))
    hint = row["hint"]
    if hint and hint not in HINTS:
        raise SheetError("Неизвестный код hint.")
    if first == 1 and (solved == 0 or hint not in ("", "none")):
        raise SheetError("При верном первом ответе проверьте solved и hint.")
    if corrected is not None:
        if first != 0:
            raise SheetError("Поле self_corrected применимо только при first=0.")
        if corrected == 1 and (solved != 1 or hint != "none"):
            raise SheetError("Самостоятельное исправление требует solved=1 и hint=none.")
        if corrected == 0 and solved == 1 and hint == "none":
            raise SheetError("Исправление без помощи отметьте как self_corrected=1.")
        if corrected == 0 and solved != 0 and hint in ("", "none"):
            raise SheetError("Без известного итога или подтверждённой помощи оставьте self_corrected пустым.")
    difficulty = tuple(row["difficulty"].split("|")) if row["difficulty"] else ()
    if difficulty != ("none",) and (len(set(difficulty)) != len(difficulty)
                                    or any(code not in DIFFICULTIES for code in difficulty)):
        raise SheetError("Проверьте коды difficulty и отсутствие повторов.")
    return Observation(status, days, first, solved, corrected, hint, score("explanation", "012"),
                       duration("minutes"), duration("wait_s"), difficulty)


def read_sheet(path, participants):
    records, prefix = {}, None
    intervals = {}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = csv.reader(stream, delimiter=";", strict=True)
        if tuple(next(rows, ())) != FIELDS:
            raise SheetError("Заголовок должен совпадать с шаблоном CSV.")
        for values in rows:
            if not values:
                continue
            try:
                if len(values) != len(FIELDS):
                    raise SheetError("Неверное число полей.")
                row = dict(zip(FIELDS, (v.strip() for v in values)))
                person, task, wave = row["person"], row["task"], row["wave"]
                if not re.fullmatch(r"[PT]0[1-8]", person) or int(person[1:]) > participants:
                    raise SheetError("Код person не входит в запланированную группу.")
                if prefix and prefix != person[0]:
                    raise SheetError("Нельзя смешивать репетицию с наблюдениями.")
                prefix = person[0]
                if task not in TASKS or wave not in WAVES:
                    raise SheetError("Проверьте коды task и wave.")
                key = (person, task, wave)
                if key in records:
                    raise SheetError("Повтор участника, задачи и встречи. Оставьте одну строку.")
                observation = parse_observation(row)
                if wave == "followup" and observation.days is not None:
                    if intervals.setdefault(person, observation.days) != observation.days:
                        raise SheetError("У одного участника указаны разные интервалы между встречами.")
                records[key] = observation
            except SheetError as exc:
                raise SheetError(f"Строка {rows.line_num}. {exc}") from exc
    if not prefix:
        raise SheetError("В ведомости нет строк. Начните с шаблона.")
    return records, prefix


def write_sheet(path, participants, *, synthetic=False):
    """The rehearsal uses a separate code space so that its label survives reanalysis."""
    with path.open("x", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, FIELDS, delimiter=";")
        writer.writeheader()
        for i in range(1, participants + 1):
            for wave in WAVES:
                for j, task in enumerate(TASKS):
                    row = dict(person=f"{'T' if synthetic else 'P'}{i:02}", task=task,
                               wave=wave, days=0 if wave == "first" else "")
                    if synthetic:
                        row.update(rehearsal_values(i, j, wave))
                    writer.writerow(row)


def rehearsal_values(i, j, wave):
    repeat = wave == "followup"
    if repeat and i == 5:
        return {"status": "refused" if j < 4 else "missed"}
    outcome = (i + j + int(repeat)) % 4
    first, solved, corrected, hint = [
        (1, 1, "", "none"), (0, 1, 1, "none"), (0, 1, 0, "concept"), (0, 0, 0, "interface")
    ][outcome]
    return dict(status="observed", days=(15 if i == 4 else 10) if repeat else 0,
                first=first, solved=solved, self_corrected=corrected, hint=hint,
                explanation="" if i == 3 else (i+j) % 3, minutes=i+j+1, wait_s=j,
                difficulty="none" if first else "navigation|interface" if j == 0 else "interpretation")


def ratio(numerator, denominator):
    return f"{numerator}/{denominator}" if denominator else "—"


def fraction(values):
    known = [v for v in values if v is not None]
    return ratio(sum(known), len(known))


def timing(values):
    ordered = sorted(v for v in values if v is not None)
    if not ordered:
        return "—"

    def quantile(p):
        position = p * (len(ordered) - 1)
        index = int(position)
        lo, hi = ordered[index], ordered[min(index+1, len(ordered)-1)]
        return f"{lo + (hi-lo) * (position-index):.6g}".replace(".", ",")

    if len(ordered) == 1:
        return f"{quantile(.5)} · 1"
    return f"{quantile(.5)} [{quantile(.25)}–{quantile(.75)}] · {len(ordered)}"


def table(headers, rows):
    def line(items):
        return "| " + " | ".join(map(str, items)) + " |"
    return [line(headers), line(["---"] * len(headers)), *(line(row) for row in rows), ""]


def wave_tables(records, people, wave):
    progress, support, timing_rows = [], [], []
    for task in TASKS:
        rows = [records.get((person, task, wave), Observation("")) for person in people]
        observed = [r for r in rows if r.status == "observed"]
        statuses = Counter(r.status for r in rows)
        progress.append([task, ratio(len(observed), len(people)), statuses["missed"], statuses["refused"],
                         statuses[""], fraction(r.first for r in observed),
                         fraction(r.solved for r in observed), fraction(r.independent for r in observed),
                         fraction(r.self_corrected for r in observed if r.first == 0)])
        hints = Counter(r.hint for r in observed if r.hint)
        explanations = Counter(r.explanation for r in observed if r.explanation is not None)
        support.append([task, sum(hints.values()), *(hints[h] for h in HINTS),
                        sum(explanations.values()), *(explanations[i] for i in range(3))])
        timing_rows.append([task, timing(r.minutes for r in observed), timing(r.wait_s for r in observed),
                            sum(bool(r.difficulty) for r in observed)])
    return [
        f"## {WAVES[wave]}", "",
        *table(["Задача", "Наблюдений / план", "Пропуск", "Отказ", "Нет записи", "Сразу верно",
                "Решено", "Без помощи решено", "Исправлено самостоятельно"], progress),
        *table(["Задача", "Помощь известна", *HINTS.values(), "Объяснение оценено", "0", "1", "2"], support),
        *table(["Задача", "Активно, мин", "Ожидание, с", "Есть отметка о трудностях"], timing_rows),
    ]


def paired_tables(records, people):
    results, missing = [], []
    for task in TASKS:
        gaps = Counter()
        pairs = []
        for person in people:
            a = records.get((person, task, "first"))
            b = records.get((person, task, "followup"))
            if not a or a.status != "observed":
                gaps["first"] += 1
            elif not b or b.status != "observed":
                gaps["repeat"] += 1
            elif b.days is None:
                gaps["days"] += 1
            elif not 7 <= b.days <= 14:
                gaps["outside"] += 1
            elif a.solved is None or b.solved is None:
                gaps["result"] += 1
            else:
                pairs.append((a, b))
        transitions = Counter((a.solved, b.solved) for a, b in pairs)
        results.append([task, ratio(len(pairs), len(people)),
                        *(transitions[x, y] for x in (0, 1) for y in (0, 1)),
                        fraction(b.solved for _, b in pairs),
                        fraction(b.solved for a, b in pairs if a.solved),
                        fraction(b.independent for a, b in pairs if a.independent == 1)])
        missing.append([task, gaps["first"], gaps["repeat"], gaps["days"], gaps["outside"], gaps["result"]])
    return [
        "## Новый вариант через 7–14 дней", "",
        "Пары образованы по участнику и задаче при двух известных итогах. "
        "В переходах 0 означает нерешённое задание, 1 — решённое. "
        "«Снова решено» учитывает только решивших в первый раз. "
        "«Снова без помощи» учитывает только самостоятельное первое решение и известную помощь при повторе.", "",
        *table(["Задача", "Пар / план", "0→0", "0→1", "1→0", "1→1", "Решено повторно",
                "Снова решено", "Снова без помощи"], results),
        "Причины отсутствия пары учитываются один раз, по первому подходящему столбцу слева.", "",
        *table(["Задача", "Нет первого наблюдения задачи", "Нет повторного наблюдения", "Нет интервала",
                "Вне 7–14 дней", "Неизвестен итог"], missing),
    ]


def compare_topics(records, people):
    rows = []
    for wave, label in WAVES.items():
        counts = Counter()
        for person in people:
            pair = tuple(records.get((person, task, wave), Observation("")).solved
                         for task in ("X02", "XPAIR"))
            if None not in pair:
                counts[pair] += 1
        rows.append([label, ratio(sum(counts.values()), len(people)), counts[1, 1],
                     counts[1, 0], counts[0, 1], counts[0, 0]])
    return [
        "## Две темы X на одной встрече", "",
        "Сопоставлены только участники с известным итогом обеих задач на одной встрече. "
        "По этим числам нельзя установить, какая тема труднее.", "",
        *table(["Встреча", "Пар / план", "Обе решены", "Только X.02", "Только X.01",
                "Обе не решены"], rows),
    ]


def repeated_difficulties(records):
    known = defaultdict(set)
    groups = defaultdict(set)
    for (person, task, _), row in records.items():
        if not row.difficulty:
            continue
        for scope in (task, "Все задачи"):
            known[scope].add(person)
            for code in row.difficulty:
                if code != "none":
                    groups[scope, code].add(person)
    rows = []
    for scope in ["Все задачи", *TASKS]:
        for code in sorted(DIFFICULTIES, key=lambda c: -len(groups[scope, c])):
            count = len(groups[scope, code])
            if count >= 2:
                rows.append([scope, DIFFICULTIES[code], ratio(count, len(known[scope]))])
    return [
        "## Повод для разбора", "",
        "Показаны трудности у двух и более разных участников. Повторы у одного человека считаются один раз. "
        "Знаменатель — участники с известной отметкой хотя бы на одной встрече в указанной группе задач. "
        "При нескольких трудностях доли не складываются.", "",
        *(table(["Задача", "Трудность", "Участников"], rows) if rows else
          ["По доступным отметкам порог не достигнут. При пропусках трудности могут остаться незамеченными.", ""]),
    ]


def report(path, participants):
    records, prefix = read_sheet(path, participants)
    people = [f"{prefix}{i:02}" for i in range(1, participants + 1)]
    title = ("Синтетическая репетиция · данные вымышлены" if prefix == "T" else "Пробное занятие")
    return "\n".join([
        f"# {title}", "",
        f"Запланировано мест в группе — {participants}. Для каждой задачи предусмотрены две встречи. "
        "Это описательная сводка. Она не позволяет оценить общий эффект курса.", "",
        *[f"- **{task}** · {title}" for task, title in TASKS.items()], "",
        "Доли записаны как число успехов / число доступных оценок. Прочерк означает отсутствие знаменателя. "
        "Пустая строка плана и удалённая строка попадают в «Нет записи». "
        "Пропуски и отказы не считаются ошибками. Пропущенные показатели исключены только из своих расчётов.", "",
        "«Без помощи решено» требует известных итога и вида помощи. Исправления учитываются при первой ошибке "
        "и известной отметке об исправлении. Оценки объяснения — 0 за отсутствующее или неверное, "
        "1 за частичное, 2 за верную связь причины и следствия. "
        "Время показано как медиана [первый–третий квартиль] · число замеров. "
        "У единичного замера квартилей нет. "
        "В таблицу повтора входят все наблюдения, включая встречи вне целевого срока.", "",
        *wave_tables(records, people, "first"),
        *wave_tables(records, people, "followup"),
        *paired_tables(records, people),
        *compare_topics(records, people),
        *repeated_difficulties(records),
    ])


def save_report(source, target, participants):
    text = report(source, participants)
    with target.open("x", encoding="utf-8") as stream:
        stream.write(text)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    for name, description in (("template", "Пустая ведомость"), ("report", "Сводка по CSV"),
                              ("rehearse", "Синтетическая репетиция")):
        command = commands.add_parser(name, help=description)
        if name == "report":
            command.add_argument("sheet", type=Path, help="Заполненный CSV")
        if name != "rehearse":
            command.add_argument("--participants", required=True, type=int, choices=range(5, 9))
        command.add_argument("--out", type=Path, required=True, help="Новый файл или каталог репетиции")
    args = parser.parse_args(argv)
    try:
        if args.action == "template":
            write_sheet(args.out, args.participants)
        elif args.action == "report":
            save_report(args.sheet, args.out, args.participants)
        else:
            args.out.mkdir(parents=True, exist_ok=True)
            sheet, target = args.out / "synthetic.csv", args.out / "synthetic.md"
            if target.exists():
                raise FileExistsError
            write_sheet(sheet, 5, synthetic=True)
            save_report(sheet, target, 5)
    except SheetError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except FileExistsError:
        print("Выходной файл уже существует. Выберите другое имя.", file=sys.stderr)
        return 2
    except (UnicodeError, csv.Error):
        print("Проверьте структуру CSV и кодировку UTF-8.", file=sys.stderr)
        return 2
    except OSError:
        print("Не удалось открыть файл. Проверьте каталог и права доступа.", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
