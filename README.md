# Практическая работа №3 (Вариант 24)

## 1. Общее описание
Веб-приложение с HTTP API и асинхронным выполнением вычислительных задач минификации JavaScript-кода (вариант №24).

Система реализована на языке Python и состоит из следующих этапов:
* **Этап 1 (Асинхронные вычисления)**:
  * Обработчик `PUT /public/api/command-make/:identifier` сохраняет вычислительную задачу (`Command`) в базу данных SQLite со статусом `waiting` без немедленного запуска минификации.
  * Отдельный фоновый процесс (`src/task_worker.py`) по диаграмме последовательностей (рис. 48) периодически выбирает из БД записи `Command` со статусом `waiting` или `processing`, переводит текущую задачу в `processing`, передаёт JS-код через `stdin` в CLI-утилиту `src/minifier.py` и считывает результат из выходного файла.
  * При успехе создаётся новая запись `Result` и статус `Command` меняется на `done`; при ошибке ошибка сохраняется в `Result` и статус `Command` становится `error`.
  * При пустой очереди процесс ожидает `N` минут, задаваемых в конфигурационном файле `config.json`. Все этапы обработки журналируются в стандартный вывод (`stdout`).
* **Этап 2 (Асинхронный клиент и Server-Sent Events)**:
  * На сервере Bottle добавлен потоковый маршрут `GET /public/api/command-events/:identifier` на базе технологии **Server-Sent Events (SSE)** и многопоточного сервера `ThreadedWSGIServer`.
  * В клиент `HTTPClient` (`src/http_client.py`) добавлен метод `execute_command_async`, который создаёт задачу, подписывается на SSE-поток обновлений статуса, дожидается завершения (`done`/`error`) и возвращает результат выполнения.
* **Этап 3 (Интеграционное тестирование)**:
  * Реализованы интеграционные и Model-Based тесты (`hypothesis.stateful.RuleBasedStateMachine`), использующие `HTTPClient.execute_command_async`, а также сквозной тест с отдельным процессом воркера.
  * Достигнуто **100% покрытие кода тестами на основе ветвей** (отчёт `coverage --branch`).

---

## 2. Описание всех функций и настроек

### Конфигурация приложения (`config.json`, `src/config_loader.py`):
* `host` (`"127.0.0.1"`): адрес HTTP-сервера.
* `port` (`8024`): порт HTTP-сервера.
* `db_filename` (`"lab3.db"`): имя файла базы данных SQLite.
* `poll_interval_minutes` (`0.05`): параметр `N` (в минутах) — период ожидания фонового процесса при пустой очереди (0.05 мин = 3 сек для наглядной демонстрации).
* `task_timeout_seconds` (`10`): таймаут запуска CLI-утилиты минификации.
* `sse_poll_interval_seconds` (`0.05`): интервал проверки изменения статуса в SSE-генераторе.
* `sse_timeout_seconds` (`15`): максимальное время ожидания SSE-потока.
* `load_config(config_path)`: загрузка параметров из `config.json` с валидацией положительности `N`.
* `resolve_db_path(config)`: вычисление абсолютного пути к файлу БД SQLite.

### Утилита командной строки (`src/minifier.py`):
* `parse_output_argument(args)`: разбор аргументов `-o` / `--output`.
* `has_unclosed_block_comment(source_code)`: защита от незакрытых блочных комментариев `/*`.
* `validate_javascript_source(source_code)`: проверка входного JS-кода на пустоту и синтаксические ошибки комментариев.
* `minify_javascript(source_code)`: валидация и минификация через `jsmin`.
* `run_minifier_cli(args)`: чтение JS из `stdin`, минификация, запись результата в файл либо вывод ошибки в `stderr` с кодом возврата `1`.

### Слой хранения данных PonyORM SQLite (`src/pony_storage.py`):
* `Person`, `Command`, `Result`: сущности ER-диаграммы (рис. 47).
* `init_database(filename)`, `clear_all()`: инициализация и очистка таблиц БД.
* `create_person`, `delete_person`, `get_persons`: управление записями `Person`.
* `create_command`, `delete_command`, `get_command_by_id`, `get_commands_by_person`, `get_all_commands`: управление задачами `Command`.
* `get_pending_commands()`: выборка задач `Command` со статусом `waiting` или `processing`.
* `update_command_status(identifier, status)`: смена статуса задачи в БД.
* `create_result`, `get_results_by_command`, `get_all_results`, `select_report_data`: управление результатами и отчёт по формуле (24).

### Фоновый процесс (`src/task_worker.py`):
* `StdoutLogHandler`, `create_worker_logger()`: настройка журналирования всех этапов в `sys.stdout`.
* `run_cli_minifier(data, timeout_seconds, cli_path)`: запуск `minifier.py` через `subprocess` с передачей данных в `stdin` и чтением результата из временного файла.
* `TaskWorker`: класс периодического опроса БД (`process_once`, `process_command`, `run_once_or_wait`, `run_forever`, `stop`).
* `main(config_path)`: точка входа для запуска фонового процесса.

### HTTP-сервер Bottle и SSE (`src/http_server.py`):
* `ThreadedWSGIServer`, `QuietRequestHandler`, `create_wsgi_server`: многопоточный WSGI-сервер для одновременной работы HTTP API и потоков SSE.
* `check_request_headers`, `check_sse_accept`, `enforce_headers`: проверка обязательных заголовков (`Content-Type: application/xml`, `Accept: application/xml` / `text/event-stream`) с возвратом кодов `415` и `406`.
* `format_sse_event`, `_build_sse_stream`: формирование событий Server-Sent Events при изменении статуса задачи.
* Маршруты HTTP API:
  * `PUT /public/api/person-make/:identifier`
  * `GET /public/api/person-remove`
  * `POST /public/api/person-scan`
  * `PUT /public/api/command-make/:identifier` (сохраняет задачу без запуска вычислений)
  * `GET /public/api/command-events/:identifier` (SSE-поток статусов задачи)
  * `GET /public/api/command-remove`
  * `POST /public/api/command-scan/:person`
  * `POST /public/api/result-scan/:command`
  * `POST /public/api/report-scan`

### Клиент HTTP API (`src/http_client.py`):
* `HTTPClient`: клиент для работы по сети (`base_url`) и напрямую через WSGI (`app`).
* `subscribe_command_events(identifier)`: чтение потока SSE-событий.
* `wait_for_command_completion(identifier)`: ожидание терминального статуса (`done` / `error`) по SSE.
* `execute_command_async(identifier, data, person, tags, triggered)`: асинхронное выполнение задачи (создание задачи, ожидание завершения по SSE, получение и возврат результата).
* Синхронные методы Table 24: `public_api_person_make`, `public_api_person_remove`, `public_api_person_scan`, `public_api_command_make`, `public_api_command_remove`, `public_api_command_scan`, `public_api_result_scan`, `public_api_report_scan`.

### Вспомогательные функции XML (`src/xml_utils.py`):
* Сериализация и разбор ответов API, ошибок и сущностей в формате XML.

---

## 3. Описание команд для сборки проекта и запуска тестов

### Запуск тестов, проверки покрытия ветвей и линтера PEP8:
В ОС Windows (включая терминал VS Code):
```bat
run.bat
```

В ОС Linux/macOS:
```bash
bash run.sh
```

### Ручной запуск через Python:
```bash
python -m coverage run --source=src --branch -m pytest -v
python -m coverage report -m
python -m flake8 src tests demo_async.py --max-line-length=79 --max-complexity=10
```

Все 22 теста проходят успешно, покрытие кода на основе ветвей (`--branch`) по всем модулям каталога `src` составляет **100%** (799 инструкций, 164 ветви, 0 пропусков).

---

## 4. Примеры использования

### 1. Демонстрация асинхронной работы в VS Code (3 терминала):
1. **Терминал 1 (HTTP + SSE сервер)**:
   ```bash
   python src/http_server.py
   ```
2. **Терминал 2 (Отдельный фоновый процесс-воркер с логами в stdout)**:
   ```bash
   python src/task_worker.py
   ```
3. **Терминал 3 (Демонстрация 2 валидных примеров и 1 примера с ошибкой через SSE-клиент)**:
   ```bash
   python demo_async.py
   ```

### 2. Использование клиента в Python-коде:
```python
from src.http_client import HTTPClient

client = HTTPClient(base_url="http://127.0.0.1:8024")
client.public_api_person_make(1, "127.0.0.1", "Windows", "Client/1.0")

result = client.execute_command_async(
    identifier=1,
    data="/* comment */ function add(a, b) { return a + b; }",
    person=1,
    tags="math",
)
print("SSE events:", result["events"])
print("Minified JS:", result["result"])
```

### 3. Прямой запуск CLI-утилиты минификации:
```bash
python src/minifier.py -o minified.js < examples/input1.js
```
