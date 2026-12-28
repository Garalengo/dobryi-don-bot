#!/data/data/com.termux/files/usr/bin/bash
set -e

# Переходим в папку с проектом (если скрипт лежит рядом с miniapp.py)
cd "$(dirname "$0")"

python - << 'PY'
import re, pathlib, sys

p = pathlib.Path("miniapp.py")
if not p.exists():
    print("❌ miniapp.py не найден. Перейди в папку с ботом и запусти снова.")
    sys.exit(1)

src = p.read_text(encoding="utf-8")
changed = False

# 1. Безопасное получение path (заменяем все вхождения)
old = "path = request.path"
new = 'path = getattr(request, "path", None) or getattr(getattr(request, "rel_url", None), "path", "")'
if old in src:
    src = src.replace(old, new)
    changed = True
    print("✅ Заменено: request.path → безопасное получение")
else:
    print("ℹ️ Строка 'path = request.path' не найдена")

# 2. Удаляем регистрацию _ext_mw в Dispatcher (aiogram)
lines = src.splitlines()
new_lines = []
removed = 0
for line in lines:
    if re.search(r'(dp|dispatcher)\.middlewares\.append\s*\(\s*_ext_mw\s*\)', line):
        print("🧹 Удалена строка:", line.strip())
        removed += 1
        continue
    new_lines.append(line)
if removed:
    src = "\n".join(new_lines) + "\n"
    changed = True

if changed:
    p.write_text(src, encoding="utf-8")
    print("✅ miniapp.py пропатчен")
else:
    print("ℹ️ Изменений не требуется (возможно, уже исправлено)")
PY

# Показываем, что изменилось
git diff -- miniapp.py

git add miniapp.py
git commit -m "fix: safe request.path + remove _ext_mw from dispatcher" || echo "ℹ️ Нечего коммитить"
git push origin main --force

echo ""
echo "🚀 Готово. Проверь новый деплой на Render (коммит должен отличаться от bc756b1)."
