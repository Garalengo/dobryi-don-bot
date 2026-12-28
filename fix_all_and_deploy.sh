#!/data/data/com.termux/files/usr/bin/bash
set -e

cd "$(dirname "$0")"
REPO_ROOT=$(git rev-parse --show-toplevel 2>/dev/null || pwd)
cd "$REPO_ROOT"

echo "📁 Репозиторий: $REPO_ROOT"

python - << 'PY'
import pathlib, re, sys

root = pathlib.Path(".")
exclude = {".venv", "venv", "site-packages", ".git", "__pycache__"}
py_files = [p for p in root.rglob("*.py") if not any(part in exclude for part in p.parts)]
if not py_files:
    print("❌ .py файлы не найдены")
    sys.exit(1)

changed_files = []

def patch_ext_mw(src):
    changed = False
    m = re.search(r'(?m)^([ \t]*)async\s+def\s+_ext_mw\s*\(\s*([A-Za-z_]\w*)', src)
    if not m:
        return src, False
    indent = m.group(1)
    param = m.group(2)
    start = m.end()
    rest = src[start:]
    lines = rest.splitlines(True)
    block_lines = []
    cur_indent = len(indent.expandtabs(4))
    for line in lines:
        mm = re.match(r'^([ \t]*)(?:async\s+def|def|class|@)', line)
        if mm:
            line_indent = len(mm.group(1).expandtabs(4))
            if line_indent <= cur_indent:
                break
        block_lines.append(line)
    block = "".join(block_lines)
    orig_block = block

    if param != "request":
        block = re.sub(r'\brequest\b', param, block)

    block = re.sub(rf'\b{param}\.path\b', f'getattr({param}, "path", "")', block)
    block = re.sub(rf'\b{param}\.headers\b', f'getattr({param}, "headers", {{}})', block)
    block = re.sub(rf'\b{param}\.query\b', f'getattr({param}, "query", {{}})', block)
    block = re.sub(rf'\b{param}\.method\b', f'getattr({param}, "method", "")', block)

    if block != orig_block:
        src = src[:start] + block + src[start+len(orig_block):]
        changed = True
        print(f"✅ Пропатчен _ext_mw (param={param}) в {p_name}")
    return src, changed

for p in py_files:
    src = p.read_text(encoding="utf-8", errors="ignore")
    p_name = str(p)
    new_src, ch1 = patch_ext_mw(src)

    new_src2, n = re.subn(
        r'(?m)^([ \t]*)path\s*=\s*request\.path\s*$',
        r'\1path = getattr(request, "path", "") or getattr(getattr(request, "rel_url", None), "path", "")',
        new_src
    )
    if n:
        new_src = new_src2
        ch1 = True
        print(f"✅ {p}: заменено path = request.path ({n})")

    if ch1:
        p.write_text(new_src, encoding="utf-8")
        changed_files.append(str(p))

if changed_files:
    print("📝 Изменены файлы:", ", ".join(changed_files))
else:
    print("ℹ️ Ошибок в коде не найдено, создаю коммит для деплоя")
PY

if [ -f "$HOME/.gh_token" ]; then
  GH_TOKEN=$(cat "$HOME/.gh_token")
fi

if [ -n "$GH_TOKEN" ]; then
  GH_USER=$(curl -s -H "Authorization: Bearer $GH_TOKEN" https://api.github.com/user | jq -r '.login // empty')
  if [ -n "$GH_USER" ]; then
    REMOTE_URL=$(git remote get-url origin 2>/dev/null || true)
    GH_REPO=$(basename -s .git "${REMOTE_URL#*github.com/}" 2>/dev/null || basename -s .git "$REMOTE_URL")
    if [ -n "$GH_REPO" ] && [ "$GH_REPO" != "." ]; then
      git remote set-url origin "https://${GH_USER}:${GH_TOKEN}@github.com/${GH_USER}/${GH_REPO}.git"
    fi
  fi
fi

BRANCH=$(git rev-parse --abbrev-ref HEAD)
git add -A
git commit -m "fix: _ext_mw request.path attribute error (auto patch)" || git commit --allow-empty -m "deploy: trigger render"
git push -u origin "$BRANCH" --force

NEW_SHA=$(git rev-parse --short HEAD)
echo ""
echo "✅ Запушен новый коммит: $NEW_SHA"

if [ -f "$HOME/.render_env" ]; then
  source "$HOME/.render_env"
  if [ -n "$RENDER_API_KEY" ] && [ -n "$RENDER_SERVICE_ID" ]; then
    echo "🔄 Триггерю Render API..."
    curl -s -X POST "https://api.render.com/v1/services/${RENDER_SERVICE_ID}/deploys" \
      -H "Authorization: Bearer ${RENDER_API_KEY}" \
      -H "Content-Type: application/json" \
      -d '{"clearCache":"do_not_clear"}' | jq -r '.id // .message' || true
  fi
fi

echo ""
echo "🎉 Готово! На Render теперь должен собираться коммит $NEW_SHA."
