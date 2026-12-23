# JoinFlow — размещение на бесплатном облаке (Telegram Mini App + бот)

## Фактический деплой (Render, 23.12.2026)

- Сервис: **joinflow-bot** (web service, runtime python, plan free, region frankfurt)
- Публичный адрес: **https://joinflow-bot.onrender.com** (Mini App: `/app?tab=wheel`, health: `/health`)
- Service ID: `srv-dcll83jtqb8s73e008r0`, workspace `tea-dcll5s29lscs73c5u5r0`
- Переменные окружения Render: `BOT_TOKEN`, `CRYPTO_PAY_TOKEN`, `WEB_ENABLED=1`, `WEB_TUNNEL_AUTOSTART=0`
  (`RENDER_EXTERNAL_URL` Render подставляет сам, `PORT` тоже)
- Репозиторий `https://github.com/ririrrinrmmr-lgtm/joinflow-bot` сделан **публичным**: без GitHub-авторизации
  Render не может клонировать приватный репозиторий по URL. Секретов в нём нет (`.env`, `data/bot.db`, `accounts/` не входят).
- Render Free засыпает через 15 минут без входящего HTTP-трафика, поэтому добавлен GitHub Actions workflow
  `.github/workflows/keepalive.yml` (cron каждые 5 минут, `curl https://joinflow-bot.onrender.com/health`).
  Он будит сервис и не даёт ему заснуть (публичный репозиторий — Actions бесплатны).
  Если GitHub отключит расписание из-за 60 дней без коммитов, его можно перезапустить вручную (workflow_dispatch).
- Локальный бот остановлен, задачи планировщика `JoinFlowBot` и `JoinFlowBotWatchdog` **отключены** (Disabled), чтобы не было
  `409 Conflict` за один и тот же `BOT_TOKEN`. Включить обратно: `Enable-ScheduledTask -TaskName JoinFlowBot,JoinFlowBotWatchdog`
  (и перед этим остановить/приостановить сервис на Render).
- Ограничения Render Free: эфемерный диск (база `data/bot.db` и папка `accounts/` не сохраняются между деплоями/перезапусками;
  для постоянного диска нужен платный Render Disk), 750 часов инстанса в месяц, холодный старт ~1 минута после сна.
  Рабочая база и Telethon-сессии с ПК в облако не переносились — облачный бот стартовал с чистой базой.

Код залит в репозиторий GitHub: `https://github.com/ririrrinrmmr-lgtm/joinflow-bot`.
Файлы в репозитории: `main.py`, `test_main.py`, `requirements.txt`, `render.yaml`, `Dockerfile`, `Procfile`,
`.env.example`, `README_DEPLOY.md`.

Секреты (`.env`, `data/bot.db`, `accounts/`) в репозиторий **не** попадают.

## Вариант 1. Render.com — бесплатный web service (Blueprint)

Быстрая ссылка (откроет мастер Blueprint для этого репозитория):
https://dashboard.render.com/blueprint/new?repo=https://github.com/ririrrinrmmr-lgtm/joinflow-bot

1. Открой https://dashboard.render.com и войди через GitHub (аккаунт `ririrrinrmmr-lgtm`).
2. Нажми **New → Blueprint** (или **New → Web Service** и подключи репозиторий `joinflow-bot`).
3. Render сам прочитает `render.yaml` и создаст сервис `joinflow-bot` (план **Free**).
4. Впиши значения для секретных переменных:
   - `BOT_TOKEN` — токен бота от @BotFather;
   - `CRYPTO_PAY_TOKEN` — токен Crypto Pay (можно оставить пустым, если оплата не нужна).
5. Нажми **Apply / Deploy**. Через 1–3 минуты сервис поднимется на `https://<имя>.onrender.com`.
6. `RENDER_EXTERNAL_URL` Render подставляет автоматически — бот сам ставит синюю кнопку Mini App
   `https://<имя>.onrender.com/app?tab=wheel` в меню чата.

**Важно о бесплатном тарифе Render:**
- сервис засыпает после 15 минут без HTTP-запросов; первое открытие Mini App «разбудит» его за 30–60 секунд;
- диск эфемерный: `data/bot.db` и `data/assets` сбрасываются при рестарте/деплое. Для сохранения базы нужен платный Render Disk
  (или перенос данных во внешнюю БД);
- 750 бесплатных часов в месяц на аккаунт;
- одновременно может работать только один экземпляр бота с одним `BOT_TOKEN`. Перед запуском облачного бота
  останови локальный (`run_bot_background.bat`), иначе Telegram вернёт `409 Conflict`.

## Вариант 2. Koyeb / Railway / Fly.io — Dockerfile или Procfile

- Сборка: `Dockerfile` (в образе Python 3.12 + шрифты DejaVu для картинок).
- Start command: `python main.py` (`Procfile`: `web: python main.py`).
- Переменные окружения:
  - `BOT_TOKEN` — обязательно;
  - `CRYPTO_PAY_TOKEN` — по желанию;
  - `WEB_ENABLED=1`;
  - `WEB_HOST=0.0.0.0`;
  - `WEB_PORT` — обычно платформа сама задаёт `PORT`, код его подхватывает;
  - `WEB_PUBLIC_URL=https://<домен сервиса>` — публичный HTTPS-адрес (если платформа не даёт `RENDER_EXTERNAL_URL`);
  - `WEB_TUNNEL_AUTOSTART=0` — туннели в облаке не нужны.

## Перенос рабочей базы и аккаунтов

- `data/bot.db` — рабочая SQLite-база (пользователи, подписки, рассылки, колесо). В репозиторий не входит.
  Если облако даёт постоянный диск, положи файл в `data/bot.db` (или смонтируй диск в `/app/data`).
- `accounts/` — Telethon-сессии аккаунтов для вступления в чаты (21 МБ). В репозиторий не входят по соображениям
  безопасности; добавь аккаунты через интерфейс бота уже в облаке.
- `data/assets/` — картинки и GIF-колесо. Если папка пустая, бот сгенерирует нужные картинки и GIF при первом запуске
  (в Docker образе установлены шрифты DejaVu для кириллицы).

## Локальный режим (как сейчас на ПК)

- Запуск: `run_bot_background.bat` (или `start.bat`).
- Публичный HTTPS для Mini App даёт бесплатный туннель Tunnelmole (`tools/tunnelmole`, Node.js) —
  адрес вида `https://<случайное-имя>.tunnelmole.net/app?tab=wheel`.
- Адрес туннеля меняется при перезапуске; бот сам обновляет кнопку меню.
- Если туннель упал или перестал отвечать (health-check раз в минуту), супервизор перезапускает его.
- Альтернативные провайдеры: `WEB_TUNNEL_PROVIDER=cloudflare` (`bin/cloudflared.exe`) или `localhostrun` (SSH).
  В `.env`: `WEB_TUNNEL_AUTOSTART=1`, `WEB_TUNNEL_PROVIDER=tunnelmole`.

## Проверка после деплоя

- `GET https://<домен>/health` → `{"ok": true, "service": "joinflow-web", ...}`.
- В Telegram у бота внизу чата синяя кнопка **«🎡 Колесо»** → открывает Mini App внутри Telegram.
- API без Telegram `initData` и без персонального токена отвечает `401`.
- `GET https://api.telegram.org/bot<BOT_TOKEN>/getChatMenuButton` → `type: web_app`, нужный URL.

## Автозапуск бота на ПК (Планировщик задач Windows)

Зарегистрированы две задачи (без прав администратора, от текущего пользователя):

- **`JoinFlowBot`** — запуск через 20 секунд после входа пользователя в Windows (то есть после перезагрузки/входа).
  Окно не появляется: `wscript.exe` → `run_bot_hidden.vbs` → `run_bot_background.bat` → `.venv-win\Scripts\python.exe main.py`.
- **`JoinFlowBotWatchdog`** — каждые 5 минут проверяет, слушается ли порт `8090` и в состоянии ли `Running` задача `JoinFlowBot`.
  Если бот упал или был закрыт, задача запускается заново (в течение ≤5 минут). Повторение бессрочное.

Полезные команды (PowerShell):

```powershell
Get-ScheduledTask -TaskName "JoinFlowBot","JoinFlowBotWatchdog" | Format-Table TaskName,State
Get-ScheduledTaskInfo -TaskName "JoinFlowBot"
Start-ScheduledTask -TaskName "JoinFlowBot"
Stop-ScheduledTask -TaskName "JoinFlowBot"
```

> Полная остановка: останови `JoinFlowBotWatchdog`, затем `JoinFlowBot` и заверши процессы `python.exe`/`node.exe` бота — иначе watchdog запустит его снова в течение 5 минут.

Переустановить задачи: выполнить `install_startup_task.ps1` (PowerShell, без админа).
Логи: `logs/bot_web_stdout.log` и `logs/bot_web_stderr.log`; при размере больше 10 МБ старые файлы
переносятся в `logs/bot_web_*.old.log`. Задача запускается после входа пользователя в Windows
(запуск до экрана входа требует прав администратора).
