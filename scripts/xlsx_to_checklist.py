"""
Конвертирует ЧЛ Брифинг.xlsx / ЧЛ КП.xlsx в JSON-чек-листы.
Запуск: python scripts/xlsx_to_checklist.py "ЧЛ Брифинг.xlsx" briefing
        python scripts/xlsx_to_checklist.py "ЧЛ КП.xlsx" kp
"""
import json
import sys
from pathlib import Path

import openpyxl


def convert(xlsx_path: str, name: str) -> None:
    src = Path(xlsx_path)
    if not src.exists():
        print(f"Файл не найден: {src}")
        sys.exit(1)

    try:
        wb = openpyxl.load_workbook(str(src), data_only=True)
    except Exception as e:
        print(f"Не удалось открыть xlsx: {e}")
        sys.exit(1)

    ws = wb.active
    items = [
        str(cell).strip()
        for row in ws.iter_rows(values_only=True)
        for cell in row
        if cell and isinstance(cell, str) and str(cell).strip()
    ]

    out = Path(__file__).parent.parent / "src" / "checklists" / f"{name}.json"
    try:
        out.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError as e:
        print(f"Не удалось записать файл: {e}")
        sys.exit(1)

    print(f"Записано {len(items)} пунктов -> {out}")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print("Usage: xlsx_to_checklist.py <file.xlsx> <name>")
        sys.exit(1)
    convert(sys.argv[1], sys.argv[2])
