# API System Business

Backend-приложение для управления командами, участниками, задачами, стадиями рабочего процесса, встречами, комментариями и календарём. API построено на **FastAPI**, использует **PostgreSQL**, **SQLAlchemy 2.x** и **Redis**. Для аутентификации применяются JWT-токены, refresh-токены и HTTP cookies; доступ к операциям ограничивается ролевой моделью RBAC и проверками контекста команды.

> Версия приложения в `src/main.py`: **1.2.0**.

##  Author

- Name: NeroGeer  
- GitHub: https://github.com/NeroGeer  
- Email: nerogeerjob@gmail.com
- License: MIT

## Содержание

- [Возможности](#возможности)
- [Технологии](#технологии)
- [Структура проекта](#структура-проекта)
- [Требования](#требования)
- [Быстрый запуск через Docker Compose](#быстрый-запуск-через-docker-compose)
- [Настройка окружения](#настройка-окружения)
- [Первый администратор](#первый-администратор)
- [Локальный запуск без Docker](#локальный-запуск-без-docker)
- [API и документация](#api-и-документация)
- [Основные маршруты](#основные-маршруты)
- [Аутентификация](#аутентификация)
- [Тестирование](#тестирование)
- [База данных и инициализация](#база-данных-и-инициализация)
- [Конфигурация](#конфигурация)
- [Безопасность перед production](#безопасность-перед-production)


## Возможности

- Регистрация пользователей, вход, выход и обновление access-токена.
- Управление профилем пользователя.
- Создание команд и управление участниками команды.
- Ролевое разграничение доступа к административным и командным операциям.
- Создание, просмотр, изменение и удаление задач.
- Назначение исполнителей задач.
- Настраиваемые стадии задач и разрешённые переходы между ними.
- Получение истории переходов задачи.
- Комментарии к задачам.
- Создание и управление встречами и их участниками.
- Получение календаря и статистики по задачам.
- Административные операции и SQLAdmin.
- Redis для вспомогательного кеширования и хранения временных данных.

## Технологии

| Компонент | Назначение |
|---|---|
| Python 3.12 | Среда выполнения |
| FastAPI | HTTP API |
| Pydantic v2 / pydantic-settings | Схемы и настройки |
| SQLAlchemy 2.x | ORM и асинхронная работа с БД |
| PostgreSQL 16 | Основное хранилище данных |
| asyncpg | Асинхронный драйвер PostgreSQL |
| Redis 7 | Кеш и временные данные |
| JWT / bcrypt | Токены и хеширование паролей |
| SQLAdmin | Административная панель |
| pytest / pytest-asyncio / pytest-cov | Тестирование |

## Структура проекта

```text
api_system_business/
├── src/
│   ├── admin/                 # SQLAdmin: представления и авторизация панели
│   ├── core/
│   │   ├── context/           # Контекст запроса, фильтры и проверки доступа
│   │   └── security/          # JWT, cookies, хеширование паролей и RBAC
│   ├── database/              # Настройки БД, engine, Redis, инициализация
│   ├── exceptions/            # Доменные исключения и обработчики
│   ├── logger/                # Настройка логирования
│   ├── models/                # SQLAlchemy-модели
│   ├── repositories/          # Запросы и операции с хранилищем
│   ├── route/                 # HTTP-маршруты FastAPI
│   ├── scheme/                # Pydantic-схемы запросов и ответов
│   ├── services/              # Бизнес-логика
│   ├── .env.example           # Пример конфигурации
│   └── main.py                # Создание FastAPI-приложения и подключение роутеров
├── tests/
│   ├── api/                   # API/integration тесты
│   ├── core_test/             # Тесты безопасности, моделей и вспомогательной логики
│   ├── unit/                  # Модульные тесты сервисов
│   └── conftest.py            # Фикстуры и тестовая инфраструктура
├── Dockerfile
├── docker-compose.yaml
├── pytest.ini
├── requirements.txt
```

**Где менять логику:**

- Новые HTTP-методы и параметры маршрутов — `src/route/`.
- Бизнес-правила и проверки — `src/services/`.
- SQL-запросы и сохранение данных — `src/repositories/`.
- Таблицы, связи и ограничения — `src/models/`.
- Формат входных и выходных данных — `src/scheme/`.
- Роли, права и контекст пользователя — `src/core/context/` и `src/core/security/`.
- Подключения и настройки инфраструктуры — `src/database/`.

## Требования

Для запуска через Docker:

- Docker Engine;
- Docker Compose v2.

Для локального запуска Python:

- Python 3.12 или новее;
- PostgreSQL 16;
- Redis 7.

## Быстрый запуск через Docker Compose

### 1. Подготовить настройки

Скопируйте пример настроек:

**Linux/macOS**
```bash
cp src/.env.example src/.env
```

**Windows PowerShell**
```powershell
Copy-Item src/.env.example src/.env
```

Откройте `src/.env` и задайте уникальный секрет JWT, а также параметры первого администратора. Подробности — в разделе [Настройка окружения](#настройка-окружения).

### 2. Запустить сервисы

Из корневой директории проекта выполните:

```bash
docker compose up --build -d
```

Compose поднимает следующие контейнеры:

| Сервис | Назначение | Адрес на хосте |
|---|---|---|
| `app` | FastAPI и SQLAdmin | `http://localhost:8000` |
| `pg` | PostgreSQL 16 | `localhost:5432` |
| `redis` | Redis 7 | `localhost:6379` |
| `pgadmin` | Веб-интерфейс PostgreSQL | `http://localhost:5050` |
| `init-db` | Однократная инициализация схемы и RBAC | Выполняется при запуске |

Сервис `app` ожидает успешного завершения `init-db` и готовности Redis. PostgreSQL имеет healthcheck.

### 3. Проверить запуск

```bash
docker compose ps
docker compose logs -f init-db app
```

Остановить контейнеры:

```bash
docker compose down
```

Остановить контейнеры и удалить том PostgreSQL (это удалит данные БД):

```bash
docker compose down -v
```

**Внимание:** команда `docker compose down -v` уничтожает данные в томе `pg_data`. Не используйте её, если данные нужно сохранить.

## Настройка окружения

Основной файл настроек — `src/.env`. Пример — `src/.env.example`.

Параметры приложения используют префикс `APP_CONFIG__`, вложенные поля разделяются двойным подчёркиванием `__`.

| Переменная | Назначение | Пример |
|---|---|---|
| `APP_CONFIG__DB__URL` | DSN PostgreSQL | `postgresql+asyncpg://user:password@pg_api_business:5432/api_business` |
| `APP_CONFIG__REDIS__URL` | Адрес Redis | `redis` в Docker Compose |
| `APP_CONFIG__REDIS__PORT` | Порт Redis | `6379` |
| `APP_CONFIG__JWT__SECRET_KEY` | Секрет подписи JWT | Длинная случайная строка |
| `APP_CONFIG__JWT__ALGORITHM` | Алгоритм подписи JWT | `HS256` |
| `APP_CONFIG__JWT__ACCESS_EXPIRE_MIN` | Время жизни access-токена, минуты | `30` |
| `APP_CONFIG__JWT__REFRESH_EXPIRE_DAYS` | Время жизни refresh-токена, дни | `7` |
| `APP_CONFIG__APP__BASE_USER_ROLE_NAME` | Название базовой роли | `user` |
| `APP_CONFIG__APP__DEFAULT_ROLE_ID` | ID роли по умолчанию | `2` |
| `APP_CONFIG__APP__LOG_LEVEL` | Уровень логирования | `INFO` |
| `APP_CONFIG__APP__DEBUG_MODE_DROP_BASE` | Удалять и пересоздавать таблицы при старте приложения | `False` |
| `APP_CONFIG__APP__COOKIE_SECURE` | Флаг Secure для cookies | `False` локально, `True` за HTTPS |
| `BOOTSTRAP_ADMIN_EMAIL` | Email первого администратора | `admin@example.com` |
| `BOOTSTRAP_ADMIN_PASSWORD` | Пароль первого администратора | Случайный пароль от 12 символов |

В приложенном `src/.env.example` для PostgreSQL указан адрес `pg_api_business`, совпадающий с `container_name` PostgreSQL в `docker-compose.yaml`. Внутри сети Compose также доступно имя сервиса `pg`. Если меняете DSN, используйте имя сервиса `pg` либо заданное имя контейнера `pg_api_business`; при локальном запуске Python вне Docker используйте `localhost`.

## Первый администратор

Начальная инициализация выполняется командой:

```bash
python -m src.database.init_db
```

В Docker Compose эту команду автоматически выполняет сервис `init-db`.

Чтобы создать первого администратора, задайте **обе** переменные:

```dotenv
BOOTSTRAP_ADMIN_EMAIL=admin@example.com
BOOTSTRAP_ADMIN_PASSWORD=replace_with_a_long_unique_password
```

Пароль должен содержать не менее 12 символов. При инициализации создаются таблицы и справочные RBAC-данные. Если обе переменные администратора пустые, пользователь-администратор автоматически не создаётся. Если задана только одна из двух переменных, инициализация завершится ошибкой.

При повторном запуске инициализатора существующий пользователь с указанным email будет повышен до административной роли, если у него её ещё нет.

## Локальный запуск без Docker

1. Установите и запустите PostgreSQL 16 и Redis 7.
2. Создайте отдельную базу приложения.
3. Подготовьте `src/.env` и укажите адреса сервисов через `localhost`.
4. Создайте виртуальное окружение и установите зависимости.

**Windows PowerShell**
```powershell
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

**Linux/macOS**
```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
```

5. Инициализируйте БД:

```bash
python -m src.database.init_db
```

6. Запустите приложение:

```bash
uvicorn src.main:app --host 127.0.0.1 --port 8000 --reload
```

`--reload` предназначен для разработки. Для production используйте процесс-менеджмент и конфигурацию развёртывания, соответствующую вашей инфраструктуре.

## API и документация

После запуска приложения:

- Swagger UI: `http://localhost:8000/docs`
- ReDoc: `http://localhost:8000/redoc`
- OpenAPI JSON: `http://localhost:8000/openapi.json`
- SQLAdmin: `http://localhost:8000/admin`

Интерактивная документация FastAPI — основной источник актуальных параметров запросов, схем и кодов ответов. Часть служебных/совместимых маршрутов в исходном коде исключена из OpenAPI.

## Основные маршруты

Ниже приведены маршруты, объявленные в `src/route/`. Для защищённых операций требуется авторизация и соответствующий доступ к команде/ресурсу.

| Метод | Маршрут | Назначение |
|---|---|---|
| `POST` | `/api/users/register` | Регистрация пользователя |
| `POST` | `/api/users/login` | Вход |
| `POST` | `/api/users/logout` | Выход |
| `POST` | `/api/jwt/refresh` | Обновление токена по refresh cookie |
| `GET` | `/api/users/me` | Получить свой профиль |
| `PATCH` | `/api/users/me` | Изменить свой профиль |
| `DELETE` | `/api/users/me` | Удалить свой профиль |
| `POST` | `/api/users/join-team` | Присоединиться к команде |
| `GET` | `/api/teams/{team_id}/` | Получить команду |
| `GET` | `/api/teams/{team_id}/members` | Получить участников команды |
| `POST` | `/api/teams/{team_id}/members` | Добавить участника |
| `PATCH` | `/api/teams/{team_id}/members/{user_id}` | Изменить роль участника |
| `DELETE` | `/api/teams/{team_id}/members/{user_id}` | Удалить участника |
| `GET` | `/api/teams/{team_id}/tasks` | Получить задачи команды |
| `GET` | `/api/teams/{team_id}/tasks/{task_id}` | Получить задачу |
| `POST` | `/api/teams/{team_id}/tasks/create-task` | Создать задачу |
| `PATCH` | `/api/teams/{team_id}/tasks/update-task/{task_id}` | Изменить задачу |
| `PATCH` | `/api/teams/{team_id}/tasks/update-task/{task_id}/status` | Изменить стадию задачи |
| `PATCH` | `/api/teams/{team_id}/tasks/update-task/{task_id}/executor` | Назначить исполнителя |
| `DELETE` | `/api/teams/{team_id}/tasks/delete-task/{task_id}` | Удалить задачу |
| `GET` | `/api/teams/{team_id}/tasks/{task_id}/transactions` | Получить историю переходов задачи |
| `GET` | `/api/teams/{team_id}/tasks/avg_grade` | Получить статистику средней оценки |
| `GET` | `/api/teams/{team_id}/stage` | Получить стадии команды |
| `GET` | `/api/teams/{team_id}/stage/config` | Получить конфигурацию стадий и переходов |
| `GET` | `/api/teams/{team_id}/stage/transitions` | Получить разрешённые переходы |
| `POST` | `/api/teams/{team_id}/stage/create-stage` | Создать стадию |
| `PATCH` | `/api/teams/{team_id}/stage/update-stage/{stage_id}` | Переименовать стадию |
| `DELETE` | `/api/teams/{team_id}/stage/delete-stage/{stage_id}` | Удалить стадию |
| `PUT` | `/api/teams/{team_id}/stage/transitions` | Полностью заменить набор переходов |
| `GET` | `/api/teams/{team_id}/tasks/{task_id}/comments` | Получить комментарии задачи |
| `POST` | `/api/teams/{team_id}/tasks/{task_id}/comments` | Добавить комментарий |
| `PATCH` | `/api/teams/{team_id}/tasks/{task_id}/comments/{comment_id}` | Изменить комментарий |
| `DELETE` | `/api/teams/{team_id}/tasks/{task_id}/comments/{comment_id}` | Удалить комментарий |
| `GET` | `/api/teams/{team_id}/meeting` | Получить встречи команды |
| `GET` | `/api/teams/{team_id}/meeting/{meeting_id}` | Получить встречу |
| `POST` | `/api/teams/{team_id}/meeting` | Создать встречу |
| `PUT` | `/api/teams/{team_id}/meeting/{meeting_id}` | Изменить встречу |
| `DELETE` | `/api/teams/{team_id}/meeting/{meeting_id}/participants` | Удалить участника встречи |
| `DELETE` | `/api/teams/{team_id}/meeting/{meeting_id}` | Удалить встречу |
| `GET` | `/api/calendar` | Получить календарь |
| `GET` | `/api/admin` | Получить административную информацию |
| `POST` | `/api/admin/create-team` | Создать команду административно |

Параметры фильтрации, тела запросов, точные схемы ответов и допустимые значения смотрите в Swagger UI (`/docs`) и соответствующих Pydantic-схемах в `src/scheme/`.

## Аутентификация

Для входа используется:

```http
POST /api/users/login
Content-Type: application/x-www-form-urlencoded
```

Поля формы соответствуют OAuth2 password form: `username` (в проекте используется email пользователя) и `password`.

При успешном входе API возвращает access-токен и устанавливает cookies. Refresh-токен используется маршрутом:

```http
POST /api/jwt/refresh
```

Refresh-токен передаётся через cookie `refresh_token`. При успешном обновлении сервер выдаёт новый access-токен и обновляет refresh cookie.

Для защищённых API-запросов передавайте access-токен в заголовке:

```http
Authorization: Bearer <access_token>
```

Выход выполняется через `POST /api/users/logout`; сервер удаляет refresh-токен и очищает refresh cookie.

## Тестирование

Тесты используют отдельную PostgreSQL-базу. Фикстуры тестов пересоздают схему; тестовый URL нельзя направлять на рабочую или обычную dev-базу.

### 1. Подготовить тестовую БД

Запустите PostgreSQL:

```bash
docker compose up -d pg
```

Создайте отдельную базу, например `test_db`, либо используйте тестовую конфигурацию с правами на создание БД. Учетная запись из `TEST_DATABASE_URL` должна иметь право создавать тестовую базу, если её ещё нет.

### 2. Установить зависимости

```bash
pip install -r requirements.txt
```

### 3. Указать TEST_DATABASE_URL

**Windows PowerShell**
```powershell
$env:TEST_DATABASE_URL = "postgresql+asyncpg://user:password@localhost:5432/test_db"
```

**Linux/macOS**
```bash
export TEST_DATABASE_URL="postgresql+asyncpg://user:password@localhost:5432/test_db"
```

### 4. Запустить тесты

```bash
pytest -q
```

Построить отчёт покрытия:

```bash
pytest --cov=src --cov-report=term-missing --cov-report=html
```

HTML-отчёт будет доступен в `htmlcov/index.html`.

Основные группы тестов:

- `tests/api/` — API пользователей, команд, задач, стадий, комментариев, встреч, календаря и административных методов.
- `tests/core_test/` — JWT, хеширование паролей, RBAC, ограничения моделей и вспомогательная логика.
- `tests/unit/` — сервисы контекста, управления стадиями и Redis.
- `tests/conftest.py` — тестовая БД, фикстуры, подмена Redis и dependency overrides.

**Предупреждение:** тестовые фикстуры удаляют и создают таблицы в указанной тестовой БД. Ошибка в `TEST_DATABASE_URL` может привести к потере данных. Используйте только отдельную одноразовую БД.

## База данных и инициализация

Основная БД — PostgreSQL. Модели SQLAlchemy находятся в `src/models/`, подключение и фабрика сессий — в `src/database/database.py`.

Начальная инициализация выполняется `src/database/init_db.py`:

1. Регистрирует модели и создаёт отсутствующие таблицы через `Base.metadata.create_all()`.
2. Добавляет базовые роли и разрешения RBAC.
3. При заданных `BOOTSTRAP_ADMIN_EMAIL` и `BOOTSTRAP_ADMIN_PASSWORD` создаёт первого администратора или назначает административную роль существующему пользователю.

### Важное ограничение схемы

`create_all()` создаёт отсутствующие таблицы, но **не изменяет уже существующие таблицы** при изменении моделей. В проекте пока не настроена полноценная система миграций Alembic. Для обновления схемы существующей БД необходимо внедрить миграции и применять их контролируемо. Не рассчитывайте, что повторный запуск `init_db.py` обновит структуру существующих таблиц.

В приложении также присутствует параметр `APP_CONFIG__APP__DEBUG_MODE_DROP_BASE`. При включении приложение при старте удаляет и создаёт таблицы заново. Использовать его можно только на одноразовой dev-базе без ценных данных.

## Конфигурация

Основные файлы:

| Файл | Что настраивает |
|---|---|
| `src/.env` | Фактические переменные окружения приложения |
| `src/.env.example` | Шаблон переменных окружения |
| `src/database/config.py` | Pydantic settings и вложенные настройки |
| `src/database/database.py` | Async SQLAlchemy engine, сессии и Redis client |
| `src/database/init_db.py` | Создание начальной схемы и bootstrap администратора |
| `docker-compose.yaml` | Сервисы, сети, порты, том PostgreSQL и healthchecks |
| `Dockerfile` | Сборка образа приложения |
| `requirements.txt` | Python-зависимости |
| `pytest.ini` | Настройки pytest |

## Безопасность перед production

Перед публикацией сервиса за пределы локальной доверенной сети:

1. Замените `APP_CONFIG__JWT__SECRET_KEY` на длинный случайный секрет. Не храните production-секреты в Git.
2. Измените стандартные пароли PostgreSQL и pgAdmin в `docker-compose.yaml` и согласуйте их с `APP_CONFIG__DB__URL`.
3. Задайте отдельные сильные учетные данные первого администратора.
4. При HTTPS установите `APP_CONFIG__APP__COOKIE_SECURE=True`.
5. Не включайте `APP_CONFIG__APP__DEBUG_MODE_DROP_BASE=True` на базе с реальными данными.
6. Не публикуйте PostgreSQL, Redis и pgAdmin наружу без сетевых ограничений и дополнительной защиты.
7. Настройте резервное копирование PostgreSQL и проверку восстановления.
8. Добавьте и применяйте миграции БД перед обновлением моделей.
9. Убедитесь, что тестовые и production-подключения используют разные базы.
10. Проверьте настройки reverse proxy, HTTPS, CORS (если добавляется), логирования и мониторинга в целевом окружении.

Стандартные логины и пароли, присутствующие в Compose-файле, предназначены только для локальной разработки и не должны использоваться в production.

---