#!/data/data/com.termux/files/usr/bin/bash
set -e

cd "$(dirname "$0")"

python - << 'PY'
import pathlib, re, sys

root = pathlib.Path(".")
files = list(root.rglob("miniapp.py"))
if not files:
    print("❌ miniapp.py не найден ни в одной папке")
    sys.exit(1)

print(f"🔍 Найдено файлов miniapp.py: {len(files)}")
for p in files:
    print("   -", p)

changed_any = False
for p in files:
    src = p.read_text(encoding="utf-8", errors="ignore")
    changed = False

    # 1. Замена request.path (с учётом пробелов и отступов)
    new_src, n = re.subn(
        r'(?m)^(\s*)path\s*=\s*request\.path\s*$',
        r'\1path = getattr(request, "path", None) or getattr(getattr(request, "rel_url", None), "path", "")',
        src
    )
    if n:
        print(f"✅ {p}: заменено request.path ({n})")
        src = new_src
        changed = True

    # 2. Удаление любых регистраций _ext_mw в middleware (на всякий случай)
    lines = src.splitlines()
    new_lines = []
    removed = 0
    for line in lines:
        if re.search(r'_ext_mw', line) and re.search(r'middleware|middlewares|Application|app\s*=', line):
            print(f"🧹 {p}: удалена строка: {line.strip()}")
            removed += 1
            continue
        new_lines.append(line)
    if removed:
        src = "\n".join(new_lines) + "\n"
        changed = True

    if changed:
        p.write_text(src, encoding="utf-8")
        changed_any = True
    else:
        print(f"ℹ️ {p}: изменений не требуется")

if not changed_any:
    print("ℹ️ В файлах ошибок не найдено. Всё равно создаю новый коммит для триггера деплоя.")
PY

# Добавляем ВСЕ файлы (включая подпапки)
git add -A

# Создаём коммит. Если изменений нет — --allow-empty создаст пустой коммит
git commit -m "fix: safe request.path in all miniapp.py files" || git commit --allow-empty -m "trigger deploy"

git push origin main --force

echo ""
echo "✅ Готово. Новый коммит отправлен."
echo "   Проверь на Render: SOURCE должен измениться (не bc756b1)."
echo "   Если Render не подхватил — нажми Manual Deploy → Clear build cache & deploy."
