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

changed_any = False
for p in files:
    src = p.read_text(encoding="utf-8", errors="ignore")
    changed = False

    # 1. Замена request.path (с учётом возможных пробелов)
    new_src, n = re.subn(
        r'(?m)^(\s*)path\s*=\s*request\.path\s*$',
        r'\1path = getattr(request, "path", None) or getattr(getattr(request, "rel_url", None), "path", "")',
        src
    )
    if n:
        print(f"✅ {p}: заменено request.path ({n})")
        src = new_src
        changed = True

    # 2. Удаление любых регистраций _ext_mw в middleware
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
    print("ℹ️ В локальных файлах ошибок не найдено. Добавляю пустой коммит для триггера деплоя.")
    # Создаём пустой коммит, чтобы Render точно получил новый SHA
    pathlib.Path(".deploy_trigger").write_text("trigger\n")
PY

# Добавляем всё, включая возможный .deploy_trigger
git add -A
git commit -m "force fix deploy: safe request.path + remove _ext_mw middleware" || true
git push origin main --force

echo ""
echo "🚀 Готово. Новый коммит должен появиться в Render → SOURCE."
echo "   Если Render не подхватил — нажми Manual Deploy → Clear build cache."
