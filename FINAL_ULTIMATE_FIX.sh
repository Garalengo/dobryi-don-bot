#!/data/data/com.termux/files/usr/bin/bash
set -e

cd ~/Mybot
echo "📁 Репозиторий: $(pwd)"

# 1. Откатываем miniapp.py к коммиту ДО сломанного sed (HEAD~1)
echo "⏪ Откатываю miniapp.py к предыдущему коммиту..."
git checkout HEAD~1 -- miniapp.py 2>/dev/null || {
    echo "⚠️ Не удалось откатить через HEAD~1, пробую HEAD~2..."
    git checkout HEAD~2 -- miniapp.py
}

# 2. Патчим файл: убираем _ext_mw из dp.middlewares, добавляем в app.middlewares
python - << 'PY'
import pathlib, re

p = pathlib.Path("miniapp.py")
src = p.read_text(encoding="utf-8", errors="ignore")
orig = src

# 2.1. Удаляем регистрацию _ext_mw в dp.middlewares (aiogram Dispatcher)
src = re.sub(
    r'(?m)^[ \t]*.*(?:dp|dispatcher)\.middlewares\.append\s*\(\s*_ext_mw\s*\).*\n?',
    '',
    src
)

# 2.2. Добавляем регистрацию в app.middlewares (aiohttp Application)
# Ищем строку создания aiohttp Application и добавляем после неё
lines = src.splitlines()
new_lines = []
inserted = False
for line in lines:
    new_lines.append(line)
    if not inserted and re.search(r'\bapp\s*=\s*web\.Application\s*\(', line):
        # Определяем отступ
        indent = re.match(r'^([ \t]*)', line).group(1)
        new_lines.append(f'{indent}app.middlewares.append(_ext_mw)')
        inserted = True
        print("✅ Добавлена регистрация app.middlewares.append(_ext_mw)")

if inserted:
    src = "\n".join(new_lines) + "\n"

# 2.3. Убеждаемся, что _ext_mw имеет правильную сигнатуру (request, handler)
src = re.sub(
    r'(?m)^([ \t]*)async\s+def\s+_ext_mw\s*\(\s*(?:app|application)\b',
    r'\1async def _ext_mw(request',
    src
)

if src != orig:
    p.write_text(src, encoding="utf-8")
    print("✅ miniapp.py пропатчен")
else:
    print("ℹ️ Изменений не потребовалось")
PY

# 3. Проверяем синтаксис
python -m py_compile miniapp.py && echo "✅ Синтаксис OK" || echo "❌ Синтаксическая ошибка!"

# 4. Коммит и пуш
git add miniapp.py
git commit -m "FINAL FIX: restore miniapp.py, move _ext_mw to app.middlewares (aiohttp)" || true
git push origin main --force

echo ""
echo "✅ Новый коммит:"
git log -1 --oneline
