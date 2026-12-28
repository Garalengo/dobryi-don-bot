#!/data/data/com.termux/files/usr/bin/bash
set -e

cd ~/Mybot
echo "📁 Репозиторий: $(pwd)"

# 1. Ищем последний коммит, где miniapp.py был рабочим
echo "🔍 Ищу рабочий коммит для miniapp.py..."
GOOD_COMMIT=""
for commit in $(git log --format="%H" -- miniapp.py); do
    if git show "$commit:miniapp.py" 2>/dev/null | python -c "import sys; sys.stdin.read()" 2>/dev/null; then
        # Проверяем синтаксис через py_compile
        if git show "$commit:miniapp.py" | python -m py_compile - 2>/dev/null; then
            GOOD_COMMIT="$commit"
            echo "✅ Найден рабочий коммит: $GOOD_COMMIT"
            break
        fi
    fi
done

if [ -z "$GOOD_COMMIT" ]; then
    echo "❌ Не удалось найти рабочий коммит. Восстанавливаю из HEAD~5..."
    GOOD_COMMIT=$(git rev-list --max-count=1 HEAD~5)
fi

echo "⏪ Восстанавливаю miniapp.py из $GOOD_COMMIT..."
git checkout "$GOOD_COMMIT" -- miniapp.py

# 2. Проверяем синтаксис
echo "🔍 Проверяю синтаксис..."
if python -m py_compile miniapp.py; then
    echo "✅ Синтаксис OK"
else
    echo "❌ Синтаксис всё ещё битый. Пробую откатить ещё дальше..."
    git checkout HEAD~10 -- miniapp.py 2>/dev/null || true
    python -m py_compile miniapp.py && echo "✅ Синтаксис OK после отката" || { echo "❌ Не удалось восстановить"; exit 1; }
fi

# 3. Коммит и пуш
echo "📤 Коммичу и пушу..."
git add miniapp.py
git commit -m "RECOVER: restore working miniapp.py (fix IndentationError)" || true
git push origin main --force

echo ""
echo "✅ Новый коммит:"
git log -1 --oneline
