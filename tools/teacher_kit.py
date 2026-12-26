"""Build the offline facilitator pack. Never include observation files from disk."""
import argparse
from html import escape
from pathlib import Path
import re
import tempfile
from zipfile import ZipFile, ZIP_DEFLATED

import markdown
from markdown.extensions.toc import TocExtension, slugify_unicode

from mlcourse import __version__
from tools.pilot import TASKS, write_sheet

ROOT = Path(__file__).resolve().parents[1]
PAGES = ['PILOT', 'TEACHER', 'PRACTICE_METHODS.ru',
         'pilot/README', 'pilot/SESSION', 'pilot/TASKS', 'pilot/FOLLOWUP', 'pilot/HINTS', 'pilot/PROJECT']
STYLE = """
*{box-sizing:border-box}body{margin:0;color:#16364a;background:#f1f5f5;font:17px/1.6 'Segoe UI',sans-serif}
main{max-width:980px;margin:2em auto;padding:clamp(18px,5vw,62px);background:white;border-top:6px solid #08786d}
header{color:#056859;font-weight:600;letter-spacing:.04em}
h1,h2,h3{line-height:1.23}h1{font-size:clamp(28px,4vw,40px)}
h2{font-size:1.4em;border-top:1px solid #dae5e5;padding-top:1em;margin-top:1.6em}
a{color:#046d65;text-underline-offset:.2em}a:focus-visible{outline:3px solid #a25422}
li{margin:.5em 0}code,pre{background:#edf4f4;overflow-wrap:anywhere;white-space:pre-wrap}pre{padding:1em}
div{overflow:auto}table{border-collapse:collapse;font-size:.95em}th,td{text-align:left;vertical-align:top;
min-width:100px;border-bottom:1px solid #bed4d3;padding:.5em}th{background:#e5efee}
@media print{body{background:white;font-size:11pt}main{margin:0;padding:0;border:0}div{overflow:visible}
h1,h2,h3{break-after:avoid}li,tr,pre{break-inside:avoid}th,td{min-width:0;padding:.24em}
.handout h2{break-before:page;border:0;margin:0;padding:0}.handout h2:first-of-type{break-before:auto}}
"""


def page(source, label, handout=False):
    title = source.splitlines()[0].lstrip('# ')
    contents = markdown.markdown(source, extensions=['tables','fenced_code',
        TocExtension(slugify=slugify_unicode)])
    contents = re.sub(r'href="([^":]+?)\.md(?=[#"])', r'href="\1.html', contents)
    contents = contents.replace('<table>', '<div><table>').replace('</table>', '</table></div>')
    return ('<!doctype html><html lang="ru"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{escape(title)}</title><style>{STYLE}</style></head>'
            f'<body><main class="{"handout" if handout else "guide"}">'
            f'<header>ML Course · {__version__} · {escape(label)}</header>'
            f'{contents}</main></body></html>')


def build(out):
    out.mkdir(exist_ok=True, parents=True)
    kit = out / f'MLCourse-{__version__}-Teacher.zip'
    with tempfile.TemporaryDirectory() as work, ZipFile(kit, 'w', compression=ZIP_DEFLATED) as archive:
        archive.write(ROOT/'tools/pilot.py', 'tools/pilot.py')
        archive.writestr('tools/__init__.py', '')
        for name in PAGES:
            path = ROOT/'docs'/f'{name}.md'
            raw = path.read_text('utf8')
            handout = name in ('pilot/TASKS', 'pilot/FOLLOWUP')
            if handout and re.findall(r'^## (\w+) ·', raw, re.M) != list(TASKS):
                raise ValueError(f'Check task order in {path.name}')
            archive.write(path, f'docs/{name}.md')
            archive.writestr(f'docs/{name}.html', page(raw, 'Раздатка' if handout else 'Ведущему', handout))
        templates = []
        for n in range(5,9):
            sheet = Path(work)/f'group-{n}.csv'
            write_sheet(sheet,n)
            templates.append(f'[{n} участников](sheets/{sheet.name})')
            archive.write(sheet, 'sheets/'+sheet.name)
        guide = f"""# Две встречи со студентами

Этот комплект предназначен ведущему. Не выдавайте весь архив студентам. На каждой встрече откройте нужную раздатку отдельно. При печати каждое задание начнётся с новой страницы.

## Подготовка

1. Прочитайте [протокол и условия участия](docs/PILOT.md). Участие добровольное. Согласуйте сроки хранения записей.
2. Изучите [сценарий и критерии](docs/pilot/SESSION.md). Держите ключи отдельно.
3. Подготовьте пустую ведомость на нужную группу. Сохраните рабочую копию отдельно от материалов. Включение журнала курса не требуется.

{' · '.join(templates)}

## Раздатки

- [Встреча 1 · восемь заданий](docs/pilot/TASKS.md)
- [Встреча 2 · новые задания через 7–14 дней](docs/pilot/FOLLOWUP.md)

## Разбор наблюдений

[Инструкция к ведомости и обработке](docs/pilot/README.md) описывает коды, проверку пропусков и подготовку сводки. Для команд Python перейдите в каталог распакованного архива, где лежит index.html. Репетицию с вымышленными данными храните отдельно.

## Дополнительные материалы

- [Проверка первых подсказок](docs/pilot/HINTS.md)
- [Инженерный мини-проект AI4I](docs/pilot/PROJECT.md)
- [Проведение демонстраций](docs/TEACHER.md)
"""
        archive.writestr('index.html', page(guide,'Комплект преподавателя'))
    return kit


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, default=ROOT/'dist')
    print(build(parser.parse_args().out))
