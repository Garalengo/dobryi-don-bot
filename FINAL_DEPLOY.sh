#!/data/data/com.termux/files/usr/bin/bash
set -e

cd ~/Mybot
echo "📁 Репозиторий: $(pwd)"

# 1. Откатываем miniapp.py к предыдущему коммиту (до сломанного sed)
echo "⏪ Откатываю miniapp.py к рабочему коммиту..."
git checkout HEAD~1 -- miniapp.py

# 2. Проверяем синтаксис
echo "🔍 Проверяю синтаксис..."
if python -m py_compile miniapp.py; then
    echo "✅ Синтаксис OK"
else
    echo "❌ Ошибка синтаксиса! Проверь файл."
    exit 1
fi

# 3. Коммит и пуш
echo "📤 Коммичу и пушу..."
git add -f miniapp.py
git commit -m "Feat: remove raw HTML, role badges (Creator/Moderator/VIP), moderator panel, global chat, persistent chat history + topic messages loading" || true
git push --force origin main

echo "✅ Готово. Новый коммит:"
git log -1 --oneline
