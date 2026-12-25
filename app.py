import base64
import re
import socket
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse
import requests
from flask import Flask, render_template_string, request, jsonify

app = Flask(__name__)

# Список ссылок на подписки с GitHub (замените или добавьте свои)
DEFAULT_SUBS = [
    "https://githubusercontent.com",
    "https://githubusercontent.com",
]

HTML_TEMPLATE = """
<!DOCTYPE html>
<html lang="ru">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Чекер подписок GitHub</title>
    <style>
        body { font-family: system-ui, sans-serif; background: #0f172a; color: #f8fafc; max-width: 900px; margin: 0 auto; padding: 20px; }
        h1 { color: #38bdf8; }
        textarea { width: 100%; height: 90px; background: #1e293b; color: #fff; border: 1px solid #334155; border-radius: 8px; padding: 10px; box-sizing: border-box; }
        button { background: #0284c7; color: white; border: none; padding: 12px 24px; border-radius: 8px; cursor: pointer; font-size: 16px; margin-top: 10px; }
        button:hover { background: #0369a1; }
        button:disabled { background: #475569; cursor: not-allowed; }
        .stats { margin: 20px 0; font-weight: bold; color: #94a3b8; }
        .card { background: #1e293b; border: 1px solid #334155; border-radius: 8px; padding: 12px; margin-bottom: 10px; display: flex; justify-content: space-between; align-items: center; gap: 10px; }
        .ping { background: #065f46; color: #34d399; padding: 4px 8px; border-radius: 6px; font-weight: bold; white-space: nowrap; }
        .link-text { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-family: monospace; font-size: 13px; color: #cbd5e1; }
        .copy-btn { background: #334155; padding: 6px 12px; font-size: 13px; margin: 0; }
    </style>
</head>
<body>
    <h1>Проверка бесплатных подписок с GitHub</h1>
    <p>Вставьте ссылки на Raw-файлы подписок с GitHub (по одной на строку):</p>
    <textarea id="urls">{{ default_urls }}</textarea>
    <button id="checkBtn" onclick="startCheck()">Проверить серверы</button>
    <button class="copy-btn" id="copyAllBtn" style="display:none; background:#059669;" onclick="copyAll()">Скопировать все рабочие</button>
    <div class="stats" id="stats"></div>
    <div id="results"></div>

    <script>
        let workingLinks = [];

        async function startCheck() {
            const btn = document.getElementById('checkBtn');
            const stats = document.getElementById('stats');
            const resultsDiv = document.getElementById('results');
            const urls = document.getElementById('urls').value.split('\\n').map(u => u.trim()).filter(Boolean);

            btn.disabled = true;
            stats.innerText = 'Скачиваем подписки и проверяем доступность серверов (это займет 10–20 секунд)...';
            resultsDiv.innerHTML = '';
            workingLinks = [];

            try {
                const res = await fetch('/check', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ urls })
                });
                const data = await res.json();
                workingLinks = data.working.map(item => item.link);

                stats.innerText = `Найдено ключей: ${data.total} | Рабочих: ${data.working.length}`;
                document.getElementById('copyAllBtn').style.display = workingLinks.length ? 'inline-block' : 'none';

                data.working.forEach(item => {
                    const div = document.createElement('div');
                    div.className = 'card';
                    div.innerHTML = `
                        <span class="ping">${item.ping} мс</span>
                        <span class="link-text">${item.link}</span>
                        <button class="copy-btn" onclick="navigator.clipboard.writeText('${item.link}')">Копировать</button>
                    `;
                    resultsDiv.appendChild(div);
                });
            } catch (e) {
                stats.innerText = 'Ошибка при проверке.';
            }
            btn.disabled = false;
        }

        function copyAll() {
            navigator.clipboard.writeText(workingLinks.join('\\n'));
            alert('Все рабочие ключи скопированы в буфер обмена!');
        }
    </script>
</body>
</html>
"""

def parse_host_port(link):
    try:
        if link.startswith("vmess://"):
            raw = base64.b64decode(link[8:] + "==").decode("utf-8", errors="ignore")
            host = re.search(r'"add"\s*:\s*"([^"]+)"', raw)
            port = re.search(r'"port"\s*:\s*"?(\d+)"?', raw)
            if host and port:
                return host.group(1), int(port.group(1))
        else:
            parsed = urlparse(link)
            if parsed.hostname and parsed.port:
                return parsed.hostname, parsed.port
    except Exception:
        pass
    return None, None

def check_tcp(link):
    host, port = parse_host_port(link)
    if not host or not port:
        return None
    start = time.time()
    try:
        with socket.create_connection((host, port), timeout=2.5):
            ping = int((time.time() - start) * 1000)
            return {"link": link, "ping": ping}
    except Exception:
        return None

def fetch_configs(urls):
    configs = set()
    for url in urls:
        try:
            resp = requests.get(url, timeout=10)
            text = resp.text.strip()
            # Пробуем декодировать Base64, если подписка закодирована
            if "://" not in text:
                try:
                    text = base64.b64decode(text + "==").decode("utf-8", errors="ignore")
                except Exception:
                    pass
            for line in text.splitlines():
                line = line.strip()
                if line.startswith(("vless://", "vmess://", "trojan://", "ss://", "hy2://", "hysteria2://")):
                    configs.add(line)
        except Exception:
            continue
    return list(configs)[:150]  # Ограничение до 150 ключей за раз для скорости

@app.route("/")
def index():
    return render_template_string(HTML_TEMPLATE, default_urls="\n".join(DEFAULT_SUBS))

@app.route("/check", methods=["POST"])
def check():
    urls = request.json.get("urls", [])
    configs = fetch_configs(urls)
    working = []
    with ThreadPoolExecutor(max_workers=30) as executor:
        for res in executor.map(check_tcp, configs):
            if res:
                working.append(res)
    working.sort(key=lambda x: x["ping"])
    return jsonify({"total": len(configs), "working": working})

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
