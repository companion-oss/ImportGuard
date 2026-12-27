# ImportGuard

ImportGuard проверяет, что происходит с данными при импорте CSV. Он запускает
указанную библиотеку чтения и сравнивает результат с исходным файлом.

Успешный импорт не означает, что данные остались прежними: запись может
исчезнуть, идентификатор — потерять ведущие нули, а строка `NA` — стать NULL.

[English](README.md)

## Установка

Требуется Python 3.10 или новее.

```sh
python -m pip install "companion-importguard[pandas]"
```

Выберите нужный движок: `pandas`, `duckdb`, `polars` или `arrow`.
Для установки всех четырёх используйте `companion-importguard[all]`.
Опубликованные версии доступны на [PyPI](https://pypi.org/project/companion-importguard/).

Для запуска примеров клонируйте репозиторий:

```sh
git clone https://github.com/companion-oss/ImportGuard.git
cd ImportGuard
```

## Пример

В [исходном файле](examples/customers.csv) идентификаторы и статусы должны
остаться строками, а суммы — числами.

```sh
importguard audit examples/customers.csv --engine pandas \
  --text id --text state --numeric amount
```

При стандартном импорте pandas 3.1.2 значение `0007` превращается в `7`,
а `NA` — в пропущенное значение. Аудит обнаруживает эти изменения.

С [явной конфигурацией](examples/pandas-safe.json) проверка проходит:

```sh
importguard audit examples/customers.csv --profile examples/pandas-safe.json \
  --text id --text state --numeric amount
```

## Возможности

- Учёт пропущенных, лишних и отклонённых записей (журнал отклонений — DuckDB).
- Проверка заголовков, типов и значений.
- Сравнение записей по ключу или по порядку.
- Аудит нескольких конфигураций одного файла.
- CLI, Python API, JSON-отчёты и коды возврата для CI.

## Документация

- [Использование и настройки](docs/usage.md)
- [Воспроизводимые проблемы импорта](docs/reproductions.md)
- [Устройство и ограничения](docs/limitations.md)

Проект находится на стадии alpha. Обрабатывает локальные CSV с заголовками в
памяти, по умолчанию до 64 МиБ и 250 000 записей. Проверяет результат чтения,
а не все последующие этапы ETL.

Участие в разработке: [CONTRIBUTING.md](CONTRIBUTING.md). Лицензия: [MIT](LICENSE).
