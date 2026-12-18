"""Check how the RAG document extractor processes local Word and PDF lecture files."""

import argparse
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend" / "src"))

from department_ai.core.config.settings import Settings
from department_ai.modules.knowledge.infrastructure.service import KnowledgeService


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", nargs="?", type=Path, default=Path("row"))
    args = parser.parse_args()
    if not args.folder.is_dir():
        parser.error(f"Папка не найдена: {args.folder}")

    service = KnowledgeService(Settings())
    files = sorted(
        path for path in args.folder.rglob("*")
        if path.is_file() and path.suffix.lower() in {".doc", ".docx", ".pdf"}
        and not path.name.startswith("~$")
        and all(part.lower() != "diploms" for part in path.relative_to(args.folder).parts)
    )
    if not files:
        print(f"Файлы Word и PDF не найдены: {args.folder}")
        return 1

    print(f"Проверка: {args.folder} ({len(files)} документов)")
    print(f"{'Предмет / файл':<65} {'Символов':>10} {'Фрагментов':>12} Статус")
    print("-" * 104)
    errors = 0
    totals: dict[str, list[int]] = {}
    for path in files:
        subject = path.parent.name
        totals.setdefault(subject, [0, 0, 0, 0])
        totals[subject][0] += 1
        try:
            text = service.read_lecture(path.name, path.read_bytes())
            chunks = service.split_text(text)
            status = "OK" if len(text) >= 200 else "ПРОВЕРИТЬ: мало текста"
            totals[subject][1] += len(text)
            totals[subject][2] += len(chunks)
            if not chunks:
                status = "ОШИБКА: пустой текст"
                errors += 1
            label = f"{subject} / {path.name}"
            print(f"{label[:64]:<65} {len(text):>10} {len(chunks):>12} {status}")
        except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as error:
            errors += 1
            totals[subject][3] += 1
            label = f"{subject} / {path.name}"
            print(f"{label[:64]:<65} {'—':>10} {'—':>12} ОШИБКА: {error}")

    print("\nИтоги по предметам:")
    for subject, (documents, characters, chunk_count, failed) in sorted(totals.items()):
        print(
            f"- {subject}: {documents - failed}/{documents} документов, "
            f"{characters} символов, {chunk_count} фрагментов, ошибок: {failed}"
        )
    print(f"\nИтого: {len(files) - errors}/{len(files)} обработано")
    if errors:
        print("Пустые файлы и ошибки проверьте вручную перед загрузкой в базу знаний.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
