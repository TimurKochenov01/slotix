# Slotix v0.1
Windows / PyCharm, Python 3.12. В терминале PowerShell из корня проекта:

```
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
.\.venv\Scripts\python.exe manage.py makemigrations core
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py createsuperuser
.\.venv\Scripts\python.exe manage.py runserver
```
Открой http://127.0.0.1:8000/admin/ и войди, затем http://127.0.0.1:8000/ для теста кабинета. Добавь BOT_TOKEN в .env. Во втором терминале запусти `.\.venv\Scripts\python.exe bot.py`. Для Telegram Mini App нужен публичный HTTPS URL, его надо указать в MINI_APP_URL и добавить хост в ALLOWED_HOSTS. Не публикуй DEBUG=True и не используй демонстрационный SECRET_KEY в продакшене. Для полноценного запуска нужны настройка HTTPS, PostgreSQL, безопасные cookies и проверка конфигурации.

В версии 0.1 есть профиль бизнеса, пробный период как поле данных, серверная проверка Telegram initData, админка. Нет загрузки логотипа в кабинете, клиентской записи, платежей, ограничения по подписке и напоминаний. Один аккаунт — один бизнес. Локальная админская сессия позволяет проверить интерфейс без Telegram.
