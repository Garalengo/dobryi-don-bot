#!/data/data/com.termux/files/usr/bin/bash
set -e

if [ -f "$HOME/.gh_token" ]; then
  GH_TOKEN=$(cat "$HOME/.gh_token")
else
  read -sp "Введи GitHub PAT (scope repo): " GH_TOKEN; echo ""
  printf "%s" "$GH_TOKEN" > "$HOME/.gh_token"
  chmod 600 "$HOME/.gh_token"
fi

python - << 'PY'
import os, sys, json, base64, re, urllib.request, urllib.error

token = open(os.path.expanduser("~/.gh_token")).read().strip()
headers = {
    "Authorization": f"Bearer {token}",
    "Accept": "application/vnd.github+json",
    "Content-Type": "application/json",
}

def api(method, url, data=None):
    req = urllib.request.Request(url, headers=headers, method=method)
    if data is not None:
        req.data = json.dumps(data).encode()
    try:
        with urllib.request.urlopen(req) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        print(f"HTTP {e.code}: {e.read().decode()}")
        sys.exit(1)

user = api("GET", "https://api.github.com/user")
username = user["login"]
print(f"👤 GitHub: {username}")

# Определяем репозиторий (ищем по remote или спрашиваем)
remote_url = ""
try:
    remote_url = os.popen("git remote get-url origin 2>/dev/null").read().strip()
except Exception:
    pass

if "github.com" in remote_url:
    m = re.search(r'github\.com[:/]([^/]+)/([^/.]+)', remote_url)
    if m:
        owner, repo = m.groups()
    else:
        owner, repo = username, "dobryi-don-bot"
else:
    owner, repo = username, "dobryi-don-bot"

print(f"📁 Репозиторий: {owner}/{repo}")

# Путь к файлу (по логам Render это src/miniapp.py)
path = "src/miniapp.py"
url = f"https://api.github.com/repos/{owner}/{repo}/contents/{path}"

try:
    file_info = api("GET", url)
except SystemExit:
    print(f"❌ Файл {path} не найден. Проверь путь.")
    sys.exit(1)

content_b64 = file_info["content"]
content = base64.b64decode(content_b64).decode("utf-8", errors="ignore")

changed = False

# 1. Замена path = request.path на безопасное выражение
new_content, n = re.subn(
    r'(?m)^([ \t]*)path\s*=\s*request\.path\s*$',
    r'\1path = getattr(request, "path", None) or getattr(getattr(request, "rel_url", None), "path", "")',
    content
)
if n:
    content = new_content
    changed = True
    print("✅ Заменено: path = request.path")

# 2. Удаление регистрации _ext_mw в Dispatcher (aiogram)
lines = content.splitlines()
new_lines = []
removed = 0
for line in lines:
    if re.search(r'(dp|dispatcher)\.middlewares\.append\s*\(\s*_ext_mw\s*\)', line):
        print(f"🧹 Удалена строка: {line.strip()}")
        removed += 1
        continue
    new_lines.append(line)
if removed:
    content = "\n".join(new_lines) + "\n"
    changed = True

if not changed:
    print("ℹ️ В файле не найдено ошибок для исправления. Возможно, уже исправлено.")
else:
    # Создаём новый коммит через API
    commit_message = "fix: safe request.path in _ext_mw middleware (auto patch)"
    b64_new = base64.b64encode(content.encode("utf-8")).decode("ascii")
    data = {
        "message": commit_message,
        "content": b64_new,
        "sha": file_info["sha"],
        "branch": "main"
    }
    result = api("PUT", url, data)
    print(f"✅ Файл обновлён. Новый коммит: {result['commit']['sha'][:7]}")
    print(f"🔗 {result['commit']['html_url']}")
PY

echo ""
echo "🚀 Готово. Render (Auto-Deploy) должен подхватить новый коммит в течение пары минут."
echo "   Если нет — зайди на Render и нажми Manual Deploy → Clear build cache & deploy."
