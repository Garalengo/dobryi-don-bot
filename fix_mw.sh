#!/data/data/com.termux/files/usr/bin/bash
set -e

python - << 'PY'
import re, pathlib

p = pathlib.Path("miniapp.py")
if not p.exists():
    print("❌ miniapp.py не найден в текущей папке")
    raise SystemExit(1)

src = p.read_text(encoding="utf-8")

# 1. Безопасное получение path (убирает AttributeError)
old = "path = request.path"
new = 'path = getattr(request, "path", None) or getattr(getattr(request, "rel_url", None), "path", "")'
if old in src:
    src = src.replace(old, new)
    print("✅ Заменено: request.path → безопасное получение")
else:
    print("ℹ️ Строка 'path = request.path' не найдена (возможно, уже исправлено)")

# 2. Удаляем ошибочную регистрацию _ext_mw в Dispatcher (aiogram), если она есть
lines = []
removed = 0
for line in src.splitlines():
    if re.search(r'\b(dp|dispatcher)\.middlewares\.append\s*\(\s*_ext_mw\s*\)', line):
        print("🧹 Удалена строка:", line.strip())
        removed += 1
        continue
    lines.append(line)
if removed:
    src = "\n".join(lines) + "\n"

p.write_text(src, encoding="utf-8")
print("✅ miniapp.py пропатчен")
PY

git add miniapp.py
git commit -m "fix: middleware path attribute error" || echo "ℹ️ Нечего коммитить"
git push origin main --force

echo "🚀 Изменения запушены. Запусти auto_deploy.sh, если Render не подхватил сам."
