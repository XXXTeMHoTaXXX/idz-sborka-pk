"""Каталог и подготовка измеряемых фактов. Логические заключения делает engine.py."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / 'data'
PARTS = ['процессор', 'видеокарта', 'плата', 'озу', 'SSD', 'БП', 'кулер', 'корпус']


def read_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def load_catalog():
    catalog = read_json(DATA / 'catalog.json')
    for kind in PARTS:
        models = [x['model'] for x in catalog[kind]]
        if len(models) != len(set(models)):
            raise ValueError('Повторы моделей: ' + kind)
        if any('price' in x for x in catalog[kind]):
            raise ValueError('Цены должны храниться только в кэше магазина')
    return catalog


def prepare(selection, budget=None, price_mode="real"):
    if price_mode != "real":
        raise ValueError("Допустимы только реальные цены магазина")
    catalog = load_catalog()
    questions = read_json(DATA / 'questions.json')
    facts = selection.copy()
    for key, value in facts.items():
        if key not in questions or value not in questions[key]['values']:
            raise ValueError('Недопустимый исходный факт: ' + key + '=' + str(value))
    chosen = {}
    for kind in PARTS:
        if kind in facts:
            chosen[kind] = next(x for x in catalog[kind] if x['model'] == facts[kind])
    calculations = []
    if (all(k in chosen for k in ['процессор', 'видеокарта', 'БП'])
            and all('оценка_Вт' in chosen[k] for k in ['процессор','видеокарта'])
            and 'мощность' in chosen['БП']):
        cpu = chosen['процессор']['оценка_Вт']
        gpu = chosen['видеокарта']['оценка_Вт']
        # Учебная оценка: 100 Вт на остальное и 25% запаса, округление вверх.
        required = ((cpu + gpu + 100) * 125 + 99) // 100
        supply = chosen['БП']['мощность']
        facts['питание_по_расчёту'] = 'достаточно' if supply >= required else 'недостаточно'
        calculations.append(f'Питание: ceil(({cpu} + {gpu} + 100) * 1.25) = {required} Вт; БП {supply} Вт.')
    if budget is not None:
        if type(budget) is not int or budget <= 0:
            raise ValueError('Бюджет - положительное целое число')
        if len(chosen) == len(PARTS):
            if price_mode == "real":
                from prices import quote, money
                pricing = quote({k: v['model'] for k,v in chosen.items()})
                calculations.append('РЕАЛЬНЫЕ ЦЕНЫ КАРТОЧЕК: Регард. Срок кэша - 24 часа.')
                for row in pricing['rows']:
                    calculations.append(row['title'] + ': ' + money(row['price_kopecks']) + ' руб.')
                    if row.get('url'):
                        calculations.append(row['url'] + ' | проверено ' + row['fetched_at'])
                if pricing['total_kopecks'] is None:
                    calculations.append('Полная стоимость неизвестна. Обновите цены магазина.')
                    calculations.extend(pricing['problems'])
                else:
                    total = pricing['total_kopecks']
                    facts['в_бюджете'] = 'да' if total <= budget * 100 else 'нет'
                    calculations.append('ИТОГО: ' + money(total) + f' руб.; бюджет: {budget} руб.')
                calculations.append(pricing['availability_note'])
    # Для неполной сборки вопрос о мощности или бюджете не задаётся как готовый ответ.
    # UNKNOWN честнее, чем неподтверждённый расчёт.
    return facts, calculations
