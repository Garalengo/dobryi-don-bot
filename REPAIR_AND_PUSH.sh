#!/data/data/com.termux/files/usr/bin/bash
set -e

cd ~/Mybot
echo "📁 Репозиторий: $(pwd)"

# 1. Откатываем miniapp.py к коммиту до сломанного sed
echo "⏪ Откатываю miniapp.py к рабочему коммиту..."
git checkout HEAD~1 -- miniapp.py

# 2. Патчим: убираем _ext_mw из dp.middlewares и добавляем в app.middlewares
python - << 'PY'
import pathlib, re

p = pathlib.Path("miniapp.py")
src = p.read_text(encoding="utf-8", errors="ignore")

# Удаляем регистрацию в aiogram Dispatcher
src = re.sub(r'(?m)^[ \t]*.*(?:dp|dispatcher)\.middlewares\.append\s*\(\s*_ext_mw\s*\).*\n?', '', src)

# Добавляем регистрацию в aiohttp Application
lines = src.splitlines()
new_lines = []
inserted = False
for line in lines:
    new_lines.append(line)
    if not inserted and re.search(r'\bapp\s*=\s*web\.Application\s*\(', line):
        indent = re.match(r'^([ \t]*)', line).group(1)
        new_lines.append(f'{indent}app.middlewares.append(_ext_mw)')
        inserted = True
        print("✅ Добавлена регистрация app.middlewares.append(_ext_mw)")

if inserted:
    src = "\n".join(new_lines) + "\n"

# Проверяем сигнатуру _ext_mw
src = re.sub(r'(?m)^([ \t]*)async\s+def\s+_ext_mw\s*\(\s*(?:app|application)\b', r'\1async def _ext_mw(request', src)

p.write_text(src, encoding="utf-8")
print("✅ miniapp.py пропатчен")
PY

# 3. Проверка синтаксиса
python -m py_compile miniapp.py && echo "✅ Синтаксис OK" || { echo "❌ Ошибка синтаксиса!"; exit 1; }

# 4. Коммит и пуш
git add miniapp.py
git commit -m "REPAIR: restore miniapp.py, fix _ext_mw middleware registration"
git push origin main --force

echo "✅ Готово. Новый коммит:"
git log -1 --oneline
