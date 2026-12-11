"""Автоматическая проверка сборки без вопросов о BIOS и списках поддержки.

Числа и признаки берём из каталога. Решения и цепочки доказательства — из engine.py.
Полная поддержка CPU конкретной версией BIOS не подменяется совпадением сокета.
"""
import re
from datetime import datetime
from domain import DATA, PARTS, load_catalog, prepare
from engine import BackwardEngine, load_rules, TRUE, FALSE, UNKNOWN, explain
from prices import quote, money

CHECKS = [
    ('сокет_совместим=да','Сокет процессора и платы'),
    ('память_совместима=да','Тип оперативной памяти'),
    ('корпус_по_описанию=да','Формат платы и корпуса'),
    ('питание_рассчитано=да','Ориентир мощности БП'),
    ('вывод_изображения=да','Возможность вывода изображения'),
    ('кулер_по_сокету=да','Крепление кулера'),
    ('видеокарта_помещается=да','Длина видеокарты'),
    ('кулер_помещается=да','Высота кулера'),
]
LABELS={'процессор':'Процессор','видеокарта':'Видеокарта','плата':'Материнская плата',
        'озу':'Оперативная память','SSD':'SSD','БП':'Блок питания','кулер':'Кулер','корпус':'Корпус'}
STATUS_LABELS={TRUE:'Пройдено',FALSE:'Не подходит',UNKNOWN:'Нет данных'}


def number(pattern,text):
    found=re.search(pattern,text,re.I)
    return float(found[1].replace(',','.')) if found else None


def formats(text):
    """Список именно опубликованных форматов, без догадки по максимальному размеру."""
    result=[]
    if re.search(r'\bE-ATX\b',text,re.I):result.append('E-ATX')
    if re.search(r'(?<![\w-])ATX\b',text,re.I):result.append('ATX')
    if re.search(r'\bmATX\b|Micro.?ATX',text,re.I):result.append('mATX')
    if re.search(r'Mini.?ITX',text,re.I):result.append('ITX')
    return result


def cooling_sockets(text):
    result=re.findall(r'\bAM[45]\b',text,re.I)
    for code in re.findall(r'\b(?:115[0156x]|1200|1700|1851)\b',text,re.I):
        result.append('LGA'+code)
    return [x.upper() for x in result]


def automatic_facts(selection):
    catalog=load_catalog()
    chosen={kind:next(x for x in catalog[kind] if x['model']==model)
            for kind,model in selection.items() if kind in PARTS}
    facts,details={},{}
    cpu,board,ram,gpu,psu,cooler,case=[chosen.get(k) for k in ['процессор','плата','озу','видеокарта','БП','кулер','корпус']]
    def record(key,condition,detail):
        facts[key]='да' if condition else 'нет'
        details[key]=detail
    if cpu and board:
        details['сокет_совместим']=f"CPU: {cpu['сокет']}; плата: {board['сокет']}. Совпадение сокета не проверяет BIOS."
    if ram and board:
        details['память_совместима']=f"Плата: {board['память']}; память: {ram['тип']}, {ram['объём']} ГБ."
    if board and case:
        allowed=formats(case['описание_магазина'])
        if allowed:
            record('формат_из_описания',board['формат'] in allowed,
                   'Плата: '+board['формат']+'; корпус поддерживает: '+', '.join(allowed)+'.')
    if cpu and cooler:
        supported=cooling_sockets(cooler['описание_магазина'])
        if supported:
            record('крепление_из_описания',cpu['сокет'] in supported,
                   'CPU: '+cpu['сокет']+'; крепления кулера: '+', '.join(supported)+'.')
    if gpu:
        if gpu['класс']=='нет':
            facts['длина_проверена']='да'
            details['длина_проверена']='Отдельная видеокарта не устанавливается.'
        elif case:
            length=number(r'длина\s+(\d+(?:[.,]\d+)?)\s*мм',gpu['описание_магазина'])
            limit=number(r'длина видеокарты до\s+(\d+(?:[.,]\d+)?)\s*мм',case['описание_магазина'])
            if length is not None and limit is not None:
                record('длина_проверена',length<=limit,f'Карта: {length:g} мм; предел корпуса: {limit:g} мм.')
    if cooler and case:
        height=number(r'высота\s+(\d+(?:[.,]\d+)?)\s*мм',cooler['описание_магазина'])
        limit=number(r'высота кулера до\s+(\d+(?:[.,]\d+)?)\s*мм',case['описание_магазина'])
        if height is not None and limit is not None:
            record('высота_проверена',height<=limit,f'Кулер: {height:g} мм; предел корпуса: {limit:g} мм.')
    if cpu and gpu:
        details['вывод_изображения']='Используется отдельная видеокарта.' if gpu['класс']!='нет' else ('Встроенная графика CPU: '+cpu['графика']+'.')
    return facts,details


def evaluate(selection,budget=None):
    # Интерфейс передаёт только выбор деталей. Готовые ответы о совместимости не принимаем.
    raw={k:v for k,v in selection.items() if k in PARTS}
    initial,calculations=prepare(raw,budget)
    extra,details=automatic_facts(raw)
    initial.update(extra)
    engine=BackwardEngine(load_rules(DATA/'rules.txt'),initial)
    rows=[]
    detail_keys={'корпус_по_описанию':'формат_из_описания','кулер_по_сокету':'крепление_из_описания',
                 'видеокарта_помещается':'длина_проверена','кулер_помещается':'высота_проверена'}
    goals=list(CHECKS)
    if budget is not None:goals.append(('бюджет_проверен=да','Стоимость и бюджет'))
    pricing=quote(raw)
    for goal,label in goals:
        key,value=goal.split('=',1)
        tree=engine.prove((key,value))
        description=details.get(detail_keys.get(key,key))
        if key=='питание_рассчитано':
            description=next((s for s in calculations if s.startswith('Питание:')),None)
        if key=='бюджет_проверен':
            description=('Сумма '+money(pricing['total_kopecks'])+f' ₽; бюджет {budget:,} ₽.'.replace(',',' ')
                         if pricing['total_kopecks'] is not None else 'Нет полной суммы: обновите цены или выберите все детали.')
        if not description:
            description='Не выбраны необходимые детали или в описании магазина нет нужного признака.'
        rows.append({'goal':goal,'label':label,'status':tree['status'],'detail':description,'tree':tree})
    goal='сборка_по_каталогу=да' if budget is None else 'сборка_по_каталогу_в_бюджете=да'
    tree=engine.prove(tuple(goal.split('=',1)))
    missing=[LABELS[k] for k in PARTS if k not in raw]
    problems=[r for r in rows if r['status']==FALSE]
    unknown=[r for r in rows if r['status']==UNKNOWN]
    if missing:
        headline='Сборка не заполнена'
    elif problems:
        headline=('Проверки пройдены, но бюджет превышен' if len(problems)==1
                  and problems[0]['goal']=='бюджет_проверен=да' and not unknown
                  else 'Обнаружены несовместимости')
    elif unknown:
        headline='Для части проверок не хватает данных'
    else:
        headline='Проверки каталога пройдены' if budget is None else 'Проверки пройдены, бюджет соблюдён'
    notices=[
        'Совпадение сокета и типа DDR не проверяет список поддерживаемых CPU, версию BIOS, максимальный объём и конфигурацию модулей ОЗУ.',
        'Ориентир мощности БП не проверяет его качество, кабели и разъёмы. Крепление кулера не подтверждает достаточность охлаждения.',
        'Интерфейс, длину и протокол SSD (SATA/NVMe), линии M.2, зазоры и выступающие разъёмы нужно сверить по спецификациям. Эти проверки не объявляются выполненными.',
        'Цена карточки относится к региону сайта по умолчанию; доставка и наличие в городе не проверены.',
    ]
    return {'goal':goal,'status':tree['status'],'headline':headline,'selection':raw,'budget':budget,
            'checks':rows,'missing':missing,'pricing':pricing,'calculations':calculations,'notices':notices,
            'tree':tree,'initial':engine.initial,'working_facts':engine.facts,
            'used_rules':sorted(engine.used_rules),'calls':engine.calls,
            'created_at':datetime.now().astimezone().isoformat()}


def report_text(result):
    lines=['ПРОВЕРКА СБОРКИ ПК',result['headline'],'Цель: '+result['goal'],
           'Результат обратного вывода: '+result['status'],'Время: '+result['created_at'],'']
    for kind,model in result['selection'].items():lines.append(LABELS[kind]+': '+model)
    for row in result['checks']:
        lines += ['','['+STATUS_LABELS[row['status']]+'] '+row['label'],row['detail']]
    lines += ['','ЦЕНЫ И ИСТОЧНИКИ']
    for row in result['pricing']['rows']:
        lines.append(row['title']+': '+money(row['price_kopecks'])+' ₽')
        if row.get('url'):lines.append(row['url']+'; получено '+row['fetched_at'])
    lines += result['pricing']['problems']
    lines += ['','Что не подтверждено автоматически:']+result['notices']
    lines += ['','ОБРАТНЫЙ ВЫВОД: ЦЕЛЬ → УСЛОВИЯ']
    for row in result['checks']:
        lines += ['','Проверка: '+row['label']]+explain(row['tree'])
    lines += ['','Итоговая цель']+explain(result['tree'])
    lines += ['','РАБОЧАЯ БАЗА']+[k+'='+v for k,v in result['working_facts'].items()]
    return '\n'.join(lines)
