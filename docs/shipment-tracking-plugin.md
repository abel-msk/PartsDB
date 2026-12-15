# Как создать плагин отслеживания доставки для PartsDB

[English version](shipment-tracking-plugin.en.md)

PartsDB устанавливает wheel через менеджер плагинов и вызывает `track_shipment()` в отдельном процессе при отслеживании заказа.

## Контракт вызова

Плагин наследуется от общего класса `ElPartsPluginApi.Plugin` и возвращает `PLUGIN_TYPE_SHIPMENT_TRACKING` из `get_plugin_type()`. Для доставки точка вызова — `track_shipment(tracking_number: str)`.

| Аргумент | Тип | Значение |
|---|---|---|
| `tracking_number` | `str` | Непустой трек-номер из существующего поля `orders.tracking_number`. PartsDB убирает пробелы по краям при сохранении поля и передаёт сохранённое значение как текст любого формата. |

Это единственный аргумент операции. Данные заказа, доступ к БД и параметры импорта проектов в контракт отслеживания не входят. Плагин использует собственное подключение к службе доставки и свою сессию, если нужен вход.

Результат — словарь, сериализуемый в JSON:

| Поле | Тип | Значение |
|---|---|---|
| `found` | `bool` | Служба вернула совпадение для номера. `False` означает, что проверка завершилась и совпадений нет. |
| `message` | `str` | Краткий текст для окна PartsDB. Если сервис предоставил статус, его можно включить в текст. |
| `tracking_url` | `str \| None` | Публичная HTTPS-ссылка на страницу отслеживания или `None`, если такой ссылки нет. |

При истёкшей сессии, недоступном сайте или неподдерживаемом формате номера плагин сообщает об ошибке через исключение с понятным текстом. Ответ службы об отсутствии отправления возвращается как `found=False`.

## Пакет плагина

Минимальная структура исходников:

```text
partsdb-example-tracking/
├── partsdb-plugin.json
├── pyproject.toml
└── partsdb_example_tracking/
    ├── __init__.py
    └── plugin.py
```

В `partsdb-plugin.json` укажите собственные идентификатор плагина, идентификатор внешней системы и Python-класс для загрузки:

```json
{
  "id": "org.partsdb.example-tracking",
  "name": "Example Delivery",
  "version": "0.1.0",
  "api_version": 1,
  "description": "Track shipments with Example Delivery",
  "author": "Example",
  "system_id": "example-delivery",
  "system_name": "Example Delivery",
  "capabilities": ["shipment_tracking"],
  "entry_point": "partsdb_example_tracking.plugin:ExampleTracker",
  "plugin_type": "shipment_tracking"
}
```

`api_version` относится к формату манифеста. Минимальный класс ниже возвращает фиксированный результат для демонстрации формы ответа. В рабочем плагине реализуйте проверку номера у перевозчика или на его сайте.

```python
from ElPartsPluginApi import Plugin, PLUGIN_TYPE_SHIPMENT_TRACKING


class ExampleTracker(Plugin):
    """Provide shipment lookups for Example Delivery."""

    def get_plugin_type(self) -> str:
        """Return the manifest's shipment-tracking type."""
        return PLUGIN_TYPE_SHIPMENT_TRACKING

    def track_shipment(self, tracking_number: str) -> dict:
        """Look up one shipment by its carrier tracking number."""
        if not tracking_number.strip():
            raise ValueError("Enter a tracking number.")
        return {"found": False, "message": "Shipment not found.", "tracking_url": None}
```

Минимальный `pyproject.toml`:

```toml
[build-system]
requires = ["setuptools>=61"]
build-backend = "setuptools.build_meta"

[project]
name = "partsdb-example-tracking"
version = "0.1.0"
requires-python = ">=3.9"

[tool.setuptools.packages.find]
include = ["partsdb_example_tracking*"]

[tool.setuptools.data-files]
"share/partsdb/plugins/org.partsdb.example-tracking" = ["partsdb-plugin.json"]
```

## Сборка и подключение

В среде сборки выполните `python -m pip install build`, затем из корня пакета — `python -m build --wheel`. Если нужны сторонние библиотеки, объявите их в `project.dependencies` и положите совместимые wheel всех зависимостей рядом с wheel плагина. Менеджер PartsDB создаёт отдельное виртуальное окружение и устанавливает пакеты локально, в режиме `--no-index`. SDK PartsDB он копирует сам.

1. В **Настройки → Плагины** установите wheel и включите плагин.
2. В деталях заказа откройте поле **Служба доставки** и выберите установленный и включённый плагин отслеживания. По умолчанию выбрано **Нет** (`None`).
3. Заполните трек-номер. Кнопка **Отследить доставку** (`track_order_cmd`) становится доступна, когда выбраны плагин и номер. При нажатии PartsDB передаёт номер выбранному плагину. Если ранее выбранный плагин удалён или отключён, PartsDB показывает сообщение.

Если **ID доставки** пуст, плагин Магнита открывает список заказов и
проверяет поле `.tracking-external-id__text` в каждой карточке до точного
совпадения. PartsDB сохраняет URL найденной карточки в **ID доставки**.
При повторном отслеживании плагин открывает сохранённый URL. Чтобы повторить
поиск в списке, очистите **ID доставки**. Смена трек-номера или плагина очищает поле.

### Магнит

Команда `./build.sh -p` собирает `partsdb_magnit-0.1.4-py3-none-any.whl` в
`dist/plugins/magnit/` без доступа к сети. Для установки через менеджер положите
wheel Playwright и его зависимостей рядом с wheel плагина. Если их ещё нет,
скачайте их интерпретатором той же версии Python, которую использует менеджер:

```bash
venv/bin/python -m pip download --only-binary=:all: --dest dist/plugins/magnit \
  'playwright>=1.51,<2'
```

В **Настройки → Плагины → Magnit Delivery** заполните **Путь к приложению**.
На macOS можно указать, например, `/Applications/Google Chrome.app`.
Подойдут Chromium-совместимый браузер и путь к его исполняемому файлу.

При нажатии **Отследить доставку** плагин запускает выбранный браузер с отдельным
профилем или подключается к уже открытому экземпляру с этим профилем. Он оставляет
браузер открытым. При первом запуске войдите в Магнит в этом окне, затем повторите
отслеживание при необходимости. При ручном вводе капчи плагин ждёт появления заказов до трёх минут. Для стандартного Google Chrome на macOS используется прежний профиль
`~/Library/Application Support/PartsDB/Magnit Chrome`. Если этот профиль открыт
через прежний CLI-скрипт, сначала закройте его окно.

Плагин может принять путь отдельно от трек-номера через необязательный метод
`configure_tracking(*, browser_path: str)`. Worker вызывает его перед
`track_shipment(tracking_number)`, если плагин реализует этот метод.

При поддержке сохранённых карточек плагин получает адрес через необязательный
метод `configure_delivery(*, delivery_id: str)` перед вызовом
`track_shipment(tracking_number)`. Для найденной карточки он может вернуть
дополнительное поле `delivery_id` с HTTPS-ссылкой. PartsDB сохраняет его, если
заказ не изменился во время поиска.
